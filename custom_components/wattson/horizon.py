"""Planning-horizon ingestion for Wattson (Phase A, trin A1).

Builds an hourly price and solar-forecast horizon from the configured Home
Assistant entities, so the 24h planner (trin A2) can reason over the day rather
than only the current instant.

Data sources for this installation:
- buy price  : Energi Data Service ``raw_today`` / ``raw_tomorrow`` (already
               including its configured tariffs and VAT)
- sell price : Energi Data Service (export) ``raw_today`` / ``raw_tomorrow``
- solar      : Solcast ``detailedHourly`` (pv_estimate kWh per hour, with 10/90)

Everything here is defensive: a missing attribute yields an empty horizon
rather than raising, so the reactive planner keeps working unchanged.
"""
from __future__ import annotations

import math
from dataclasses import replace
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from .models import PriceSlot, SolarSlot
from .observations import finite_number


def utc_instant(value: datetime) -> datetime:
    """Canonical UTC identity for one timezone-aware planning timestamp."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("planning timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def unique_utc_instants(values: Iterable[datetime]) -> tuple[datetime, ...]:
    """Sorted physical instants without collapsing the two autumn fold hours."""
    return tuple(sorted({utc_instant(value) for value in values}))


def hourly_utc_instants(start: datetime, hours: int) -> tuple[datetime, ...]:
    """Elapsed hourly instants from the containing hour, DST gaps/folds included."""
    local_hour = start.replace(minute=0, second=0, microsecond=0)
    anchor = utc_instant(local_hour)
    return tuple(anchor + timedelta(hours=offset) for offset in range(max(0, hours)))


def _parse_dt(value: Any) -> datetime | None:
    # Energi Data Service and Solcast expose the per-hour timestamp as a real
    # datetime object in the in-memory state (it only looks like an ISO string
    # once serialized to JSON), so accept both forms.
    if isinstance(value, datetime):
        return value if value.tzinfo is not None and value.utcoffset() is not None else None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None
        except ValueError:
            return None
    return None


def _attrs(hass: Any, entity_id: str | None) -> dict[str, Any]:
    if not entity_id:
        return {}
    state = hass.states.get(entity_id)
    if state is None:
        return {}
    return dict(getattr(state, "attributes", None) or {})


def build_temperature_forecast(hass: Any, entity_id: str | None) -> dict[datetime, float]:
    """Read an optional hourly temperature forecast from the configured sensor.

    Weather integrations use slightly different names, so this deliberately
    accepts the common list and timestamp/value spellings.  An absent or
    malformed forecast is harmless: callers retain the current-temperature
    model rather than inventing weather data.
    """
    attrs = _attrs(hass, entity_id)
    rows = next(
        (attrs[key] for key in ("forecast", "hourly_forecast", "forecast_hourly")
         if isinstance(attrs.get(key), list)),
        [],
    )
    result: dict[datetime, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        start = _parse_dt(row.get("datetime") or row.get("time") or row.get("start"))
        value = row.get("temperature", row.get("temp", row.get("temperature_c")))
        try:
            temperature = float(value)
        except (TypeError, ValueError):
            continue
        if start is not None and math.isfinite(temperature) and -50 <= temperature <= 60:
            result[utc_instant(start)] = temperature
    return result


def _flat_tariff_total(tariffs_attr: Any) -> float:
    """Sum of the flat additional tariffs (transmission, system, tax)."""
    if not isinstance(tariffs_attr, dict):
        return 0.0
    additional = tariffs_attr.get("additional_tariffs")
    if not isinstance(additional, dict):
        return 0.0
    total = 0.0
    for value in additional.values():
        try:
            total += finite_number(value) or 0.0
        except (TypeError, ValueError):
            continue
    return total


def _hourly_tariff(tariffs_attr: Any, hour: int) -> float:
    if not isinstance(tariffs_attr, dict):
        return 0.0
    hourly = tariffs_attr.get("tariffs")
    if not isinstance(hourly, dict):
        return 0.0
    value = hourly.get(str(hour))
    try:
        return finite_number(value) or 0.0
    except (TypeError, ValueError):
        return 0.0


def _raw_points(attrs: dict[str, Any]) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for key in ("raw_today", "raw_tomorrow"):
        value = attrs.get(key)
        if isinstance(value, list):
            points.extend(item for item in value if isinstance(item, dict))
    return points


def _price_duration(row, start):
    duration = row.get("duration_minutes")
    end = _parse_dt(row.get("end"))
    if end is not None:
        duration = (end.timestamp() - start.timestamp()) / 60
    if duration in (15, 30, 60):
        return int(duration)
    return min(60, 60 - start.minute)


def _price_rows(rows):
    """Infer a uniform sub-hour provider cadence within each delivery day."""
    parsed = [(row, start) for row in rows if isinstance(row, dict)
              and (start := _parse_dt(row.get("hour"))) is not None]
    samples = {}
    for _, start in parsed:
        samples.setdefault(start.date(), set()).add(start.timestamp())
    cadence = {}
    for day, stamps in samples.items():
        ordered = sorted(stamps)
        gaps = [b - a for a, b in zip(ordered, ordered[1:])]
        cadence[day] = next((seconds // 60 for seconds in (900, 1800)
                             if gaps.count(seconds) > len(gaps) / 2), 60)
    for row, start in parsed:
        duration = _price_duration(row, start)
        if row.get("duration_minutes") is None and row.get("end") is None:
            duration = min(duration, cadence[start.date()])
        yield row, start, int(duration)


def _normalize_price_intervals(slots):
    unique = {}
    for slot in slots:
        stamp = slot.start.timestamp()
        if stamp not in unique or not slot.estimated:
            unique[stamp] = slot
    result = [unique[stamp] for stamp in sorted(unique)]
    for i, (slot, following) in enumerate(zip(result, result[1:])):
        minutes = (following.start.timestamp() - slot.start.timestamp()) / 60
        if 0 < minutes < slot.duration_minutes:
            result[i] = replace(slot, duration_minutes=int(minutes))
    return result


def build_forecast_price_slots(hass: Any, buy_entity: str | None) -> list[PriceSlot]:
    """Provider forecasts are shadow-only; published prices always win."""
    attrs = _attrs(hass, buy_entity)
    published = {p.timestamp() for row in _raw_points(attrs)
                 if (p := _parse_dt(row.get("hour"))) is not None}
    result = {}
    rows = attrs.get("forecast")
    for row, start, duration in _price_rows(rows if isinstance(rows, list) else []):
        price = finite_number(row.get("price"))
        if start.timestamp() in published or price is None:
            continue
        tariff = _hourly_tariff(attrs.get("tariffs"), start.hour) + _flat_tariff_total(attrs.get("tariffs"))
        total = price if _raw_prices_include_tariffs(attrs) else price + tariff
        result[utc_instant(start)] = PriceSlot(start, total - tariff, tariff, total,
                                              export_value=None, estimated=True,
                                              duration_minutes=duration)
    return _normalize_price_intervals(result.values())[:672]


def _raw_prices_include_tariffs(attrs: dict[str, Any]) -> bool:
    """Return whether raw hourly prices are already all-in import prices.

    Explicit provider metadata wins. Energi Data Service currently exposes no
    such flag, so recognise its tariff-enabled attribute contract instead.
    """
    for key in (
        "raw_prices_include_tariffs",
        "price_includes_tariffs",
        "prices_include_tariffs",
    ):
        if key not in attrs:
            continue
        value = attrs[key]
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    attribution = str(attrs.get("attribution") or "").lower()
    return (
        "energi data service" in attribution
        and isinstance(attrs.get("tariffs"), dict)
        and bool(attrs.get("net_operator"))
    )


def _export_value_index(sell_attrs: dict[str, Any]) -> dict[datetime, float]:
    index: dict[datetime, float] = {}
    for item in _raw_points(sell_attrs):
        start = _parse_dt(item.get("hour"))
        if start is None:
            continue
        try:
            index[utc_instant(start)] = float(item["price"])
        except (TypeError, ValueError, KeyError):
            continue
    return index


def build_price_slots(hass: Any, buy_entity: str | None, sell_entity: str | None) -> list[PriceSlot]:
    """Build hourly price slots with total import price and export value."""
    buy_attrs = _attrs(hass, buy_entity)
    points = _raw_points(buy_attrs)
    if not points:
        return []

    tariffs_attr = buy_attrs.get("tariffs")
    prices_include_tariffs = _raw_prices_include_tariffs(buy_attrs)
    flat_total = _flat_tariff_total(tariffs_attr)
    export_index = _export_value_index(_attrs(hass, sell_entity))

    slots: list[PriceSlot] = []
    for item, start, duration in _price_rows(points):
        try:
            provider_price = float(item["price"])
        except (TypeError, ValueError, KeyError):
            continue
        # float("nan")/float("inf") do NOT raise, so a price entity publishing a
        # non-finite value leaks straight into total_import_price and silently
        # poisons every downstream comparison (mean_price -> NaN, peak_reserve_pct
        # collapses to 0%) with no error and no log. Drop the slot like an
        # unavailable one. Use isfinite, never "spot < 0" — that would wrongly
        # discard legitimate negative (ABSORB) prices.
        if not math.isfinite(provider_price):
            continue
        tariff = _hourly_tariff(tariffs_attr, start.hour) + flat_total
        if prices_include_tariffs:
            total_import_price = provider_price
            spot = provider_price - tariff
        else:
            spot = provider_price
            total_import_price = spot + tariff
        export_value = export_index.get(utc_instant(start))
        if export_value is not None and not math.isfinite(export_value):
            export_value = None
        slots.append(
            PriceSlot(
                start=start,
                spot_price=spot,
                tariff=tariff,
                total_import_price=total_import_price,
                export_value=export_value,
                duration_minutes=duration,
            )
        )
    return _extend_with_estimated_tomorrow(_normalize_price_intervals(slots))


def _extend_with_estimated_tomorrow(slots: list[PriceSlot]) -> list[PriceSlot]:
    """Extend a today-only horizon with ESTIMATED tomorrow slots.

    Day-ahead prices publish ~13:00, so until then the horizon ends at
    midnight — evening/overnight decisions (reserve sizing, refill lookahead,
    end-of-day battery valuation) were planning against a wall. DK1 day-to-day
    price SHAPES are similar enough that today's price at the same hour is a
    far better estimate than nothing, so copy today's shape 24 h forward,
    flagged ``estimated=True``. Estimated slots are LOOKAHEAD ONLY — the
    day-plan builder never commits grid-charge/absorb on them, and by the time
    such an hour would execute, the real day-ahead price has replaced it.
    """
    if not slots:
        return slots
    by_start = {slot.start for slot in slots}
    horizon_hours = (slots[-1].start - slots[0].start).total_seconds() / 3600.0
    if horizon_hours >= 30:  # tomorrow already (mostly) present
        return slots
    estimated = []
    for slot in slots:
        shifted = slot.start + timedelta(hours=24)
        if shifted in by_start:
            continue
        estimated.append(
            PriceSlot(
                start=shifted,
                spot_price=slot.spot_price,
                tariff=slot.tariff,
                total_import_price=slot.total_import_price,
                # Export value deliberately UNKNOWN (None): an estimated slot may
                # still sell (None = sellable, never curtail on missing data) but
                # must never PROMISE revenue — today's morning export prices are a
                # poor guess for tomorrow's, and a guessed 0.7 kr/kWh made the DP
                # hoard the pack overnight "for tomorrow's exports" (2026-06-12).
                # Import-side estimates stay: over-cautious reserve sizing is
                # cheap; speculative hold-for-export is not.
                export_value=None,
                estimated=True,
                duration_minutes=slot.duration_minutes,
            )
        )
    return _normalize_price_intervals(slots + estimated)


def _solar_slots_from(hass: Any, entity_id: str | None) -> list[SolarSlot]:
    hourly = _attrs(hass, entity_id).get("detailedHourly")
    if not isinstance(hourly, list):
        return []
    slots: list[SolarSlot] = []
    for item in hourly:
        if not isinstance(item, dict):
            continue
        start = _parse_dt(item.get("period_start"))
        if start is None:
            continue
        estimate = finite_number(item.get("pv_estimate"))
        if estimate is None or estimate < 0:
            continue

        def _opt(key: str) -> float | None:
            try:
                value = finite_number(item[key])
                return value if value is not None and value >= 0 else None
            except (TypeError, ValueError, KeyError):
                return None

        slots.append(
            SolarSlot(
                start=start,
                pv_estimate_kwh=estimate,
                pv_estimate10_kwh=_opt("pv_estimate10"),
                pv_estimate90_kwh=_opt("pv_estimate90"),
            )
        )
    return slots


def build_solar_slots(hass: Any, forecast_entity: str | None) -> list[SolarSlot]:
    """Build hourly solar-forecast slots for today AND tomorrow.

    Solcast exposes today and tomorrow as separate entities; derive the tomorrow
    entity from the configured today entity (``_today`` -> ``_tomorrow``) so the
    24-48h plan has solar data for both days.
    """
    slots = _solar_slots_from(hass, forecast_entity)
    if forecast_entity and "_today" in forecast_entity:
        slots += _solar_slots_from(hass, forecast_entity.replace("_today", "_tomorrow"))
    slots.sort(key=lambda slot: slot.start)
    return slots


def current_price_slot(slots: list[PriceSlot], now: datetime) -> PriceSlot | None:
    """Only a containing interval is a current price; expired prices are unknown."""
    candidate: PriceSlot | None = None
    for slot in slots:
        if utc_instant(slot.start) <= utc_instant(now) < (
            utc_instant(slot.start) + timedelta(minutes=slot.duration_minutes)
        ):
            candidate = slot
    return candidate


def remaining_price_slots(slots: list[PriceSlot], now: datetime) -> list[PriceSlot]:
    """Slots from the current hour onward (the part of the horizon we can still act on)."""
    current = current_price_slot(slots, now)
    if current is None:
        return [slot for slot in slots if slot.start.timestamp() >= now.timestamp()]
    return [slot for slot in slots if slot.start.timestamp() >= current.start.timestamp()]


def price_horizon(slots, hours):
    if not slots:
        return []
    end = slots[0].start.timestamp() + hours * 3600
    return [slot for slot in slots if slot.start.timestamp() < end]


def overlap_hours(start, duration_minutes, now):
    return max(0.0, start.timestamp() + duration_minutes * 60 -
               max(start.timestamp(), now.timestamp())) / 3600


def solar_for_price_slot(solar_by_start, price):
    """Split an hourly forecast across native price intervals."""
    at = utc_instant(price.start)
    solar = solar_by_start.get(at.replace(minute=0, second=0, microsecond=0))
    if solar is None:
        return None
    fraction = price.duration_minutes / 60
    return replace(solar, start=price.start,
                   pv_estimate_kwh=solar.pv_estimate_kwh * fraction,
                   pv_estimate10_kwh=None if solar.pv_estimate10_kwh is None else solar.pv_estimate10_kwh * fraction,
                   pv_estimate90_kwh=None if solar.pv_estimate90_kwh is None else solar.pv_estimate90_kwh * fraction)
