"""Core datamodels for Wattson."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta


@dataclass(frozen=True)
class EntityMapping:
    pv_power_entities: list[str]
    load_power_entity: str
    grid_power_entity: str
    battery_soc_entity: str
    battery_power_entity: str
    inverter_online_entity: str
    inverter_status_entity: str | None
    grid_charge_switch: str | None
    solar_sell_switch: str | None
    energy_priority_select: str | None
    limit_control_mode_select: str | None
    battery_charge_current_number: str | None
    battery_discharge_current_number: str | None
    battery_grid_charge_current_number: str | None
    export_limit_number: str | None
    tou_enable_switch: str | None
    easee_device_id: str | None
    easee_enable_switch: str | None
    easee_status_entity: str | None
    easee_power_entity: str | None
    easee_session_entity: str | None
    easee_phase_mode_entity: str | None
    easee_online_entity: str | None
    buy_price_entity: str | None
    sell_price_entity: str | None
    forecast_today_entity: str | None
    # Car SOC sensor for target-SOC charging (scheduled_cheapest ONLY; the other
    # EV modes are car-agnostic). Optional — missing/unavailable degrades to the
    # fixed required-hours behaviour.
    ev_soc_entity: str | None = None
    # Deye TOU time-point registers Wattson manages (all kept identical so the
    # active slot always reflects current intent). Empty = feature inactive.
    tou_capacity_numbers: tuple[str, ...] = ()
    tou_charge_enable_switches: tuple[str, ...] = ()
    # Optional outdoor temperature used to weather-normalise the learned house
    # load. Missing/unavailable keeps the existing history-only forecast.
    outdoor_temperature_entity: str | None = None
    raw_load_includes_ev: bool = False


@dataclass(frozen=True)
class Capabilities:
    can_observe: bool
    can_charge_battery_from_grid: bool
    can_limit_export: bool
    can_change_energy_priority: bool
    can_change_limit_mode: bool
    can_set_charge_current: bool
    can_set_discharge_current: bool
    can_enable_ev: bool
    can_set_ev_dynamic_limit: bool
    can_set_ev_phase_mode: bool
    can_schedule_ev: bool


@dataclass(frozen=True)
class LoadProfile:
    """Phase D: learned house-load profile by hour-of-day (local time).

    ``hourly_w`` maps hour 0-23 to the median house load in W observed at that
    hour over the learning window (across ALL days); ``confidence`` ramps 0->1 as
    more days are observed (full after ~4 weeks, like SunMate's 3-4 week ramp).
    ``weekday_hourly_w`` / ``weekend_hourly_w`` hold the same medians split
    by day type, so planning a Saturday uses the weekend pattern.
    """

    hourly_w: dict[int, float]
    days_observed: int
    confidence: float
    weekday_hourly_w: dict[int, float] = field(default_factory=dict)
    weekend_hourly_w: dict[int, float] = field(default_factory=dict)
    # Conservative per-hour demand bands. The planner uses the median maps above
    # for economics and these weighted P90 maps for reserve/feasibility.
    hourly_p90_w: dict[int, float] = field(default_factory=dict)
    weekday_p90_w: dict[int, float] = field(default_factory=dict)
    weekend_p90_w: dict[int, float] = field(default_factory=dict)
    # 15-minute load shape (index 0-95). The hourly maps remain the stable
    # public/fallback contract; the quarter-hour maps let the scenario engine
    # evaluate short cooking/heating peaks without pretending the whole hour
    # has the same demand.
    quarter_hourly_w: dict[int, float] = field(default_factory=dict)
    weekday_quarter_hourly_w: dict[int, float] = field(default_factory=dict)
    weekend_quarter_hourly_w: dict[int, float] = field(default_factory=dict)
    quarter_hourly_p90_w: dict[int, float] = field(default_factory=dict)
    weekday_quarter_hourly_p90_w: dict[int, float] = field(default_factory=dict)
    weekend_quarter_hourly_p90_w: dict[int, float] = field(default_factory=dict)
    # Long-horizon hourly profiles retain seasonal demand without expanding the
    # high-resolution 5-minute Recorder query. Keys are winter/spring/summer/
    # autumn; weekday/weekend maps preserve the established day-type split.
    seasonal_hourly_w: dict[str, dict[int, float]] = field(default_factory=dict)
    seasonal_weekday_hourly_w: dict[str, dict[int, float]] = field(default_factory=dict)
    seasonal_weekend_hourly_w: dict[str, dict[int, float]] = field(default_factory=dict)
    seasonal_hourly_p90_w: dict[str, dict[int, float]] = field(default_factory=dict)
    seasonal_weekday_hourly_p90_w: dict[str, dict[int, float]] = field(default_factory=dict)
    seasonal_weekend_hourly_p90_w: dict[str, dict[int, float]] = field(default_factory=dict)
    seasonal_days_observed: dict[str, int] = field(default_factory=dict)
    # Robust cold-load model: extra house demand per degree below the reference
    # temperature. Zero samples/slope means weather correction is inactive.
    temperature_reference_c: float | None = None
    temperature_slope_w_per_c: float = 0.0
    temperature_samples: int = 0

    @staticmethod
    def season_for(day: "datetime | date") -> str:
        month = day.month
        if month in (12, 1, 2):
            return "winter"
        if month in (3, 4, 5):
            return "spring"
        if month in (6, 7, 8):
            return "summer"
        return "autumn"

    def _seasonal_hourly_for(
        self,
        day: "datetime | date | None",
        *,
        conservative: bool,
    ) -> dict[int, float]:
        if day is None:
            return {}
        season = self.season_for(day)
        if self.seasonal_days_observed.get(season, 0) < 7:
            return {}
        if conservative:
            combined = self.seasonal_hourly_p90_w
            weekday = self.seasonal_weekday_hourly_p90_w
            weekend = self.seasonal_weekend_hourly_p90_w
        else:
            combined = self.seasonal_hourly_w
            weekday = self.seasonal_weekday_hourly_w
            weekend = self.seasonal_weekend_hourly_w
        day_bucket = weekend if day.weekday() >= 5 else weekday
        return day_bucket.get(season) or combined.get(season, {})

    def hourly_for(self, day: "datetime | date | None") -> dict[int, float]:
        """Per-hour load map for the given day, falling back to the all-days mean.

        Saturdays/Sundays use the weekend pattern when learned; weekdays use the
        weekday pattern. Either falls back to the combined ``hourly_w`` when its
        bucket has not been observed yet, so behaviour degrades safely.
        """
        if day is None:
            return self.hourly_w
        seasonal = self._seasonal_hourly_for(day, conservative=False)
        if seasonal:
            return seasonal
        weekday = day.weekday()
        bucket = self.weekend_hourly_w if weekday >= 5 else self.weekday_hourly_w
        return bucket or self.hourly_w

    def conservative_hourly_for(self, day: "datetime | date | None") -> dict[int, float]:
        """P90 map for ``day``, falling back conservatively to the median map."""
        if day is None:
            return self.hourly_p90_w or self.hourly_w
        seasonal = self._seasonal_hourly_for(day, conservative=True)
        if seasonal:
            return seasonal
        bucket = self.weekend_p90_w if day.weekday() >= 5 else self.weekday_p90_w
        return bucket or self.hourly_p90_w or self.hourly_for(day)

    def quarter_hourly_for(
        self,
        day: "datetime | date | None",
        *,
        conservative: bool = False,
    ) -> dict[int, float]:
        """15-minute table for ``day``, falling back to the hourly profile."""
        if conservative:
            if day is None:
                return self.quarter_hourly_p90_w
            bucket = (
                self.weekend_quarter_hourly_p90_w
                if day.weekday() >= 5
                else self.weekday_quarter_hourly_p90_w
            )
            return bucket or self.quarter_hourly_p90_w
        if day is None:
            return self.quarter_hourly_w
        bucket = (
            self.weekend_quarter_hourly_w
            if day.weekday() >= 5
            else self.weekday_quarter_hourly_w
        )
        return bucket or self.quarter_hourly_w


@dataclass(frozen=True)
class ProfileWeights:
    """Phase B: how an AI profile (Rød/Blå/Grøn) shapes the shared planner.

    A profile is a weight-set, not a separate code path: it tunes how many hours
    count as cheap/expensive, the profit margin required before cycling the
    battery, how much reserve to hold back for self-use, and the export policy.
    """

    name: str
    reserve_soc_offset: float       # extra SOC held above min before discharging
    cheap_hours: int                # cheapest N remaining hours = charge candidates
    expensive_hours: int            # most expensive N remaining hours = discharge candidates
    profit_margin: float            # DKK/kWh value-add required (wear cost added on top)
    sell_at_peak: bool              # sell to grid during expensive hours
    self_consumption_first: bool    # hold PV/battery for own load; minimise export
    sell_solar_at_peak: bool = False  # in above-average-price sunny hours, sell the
                                    # solar surplus and only trickle-charge the battery,
                                    # saving the bulk charge for cheap midday sun


@dataclass(frozen=True)
class PriceSlot:
    """One hourly price slot in the planning horizon.

    Prices are in DKK/kWh. ``total_import_price`` is the economically relevant
    buy price (spot + grid tariff + additional tariffs); ``export_value`` is the
    value of exporting one kWh in this hour.
    """

    start: datetime
    spot_price: float
    tariff: float
    total_import_price: float
    export_value: float | None = None
    # True for synthesized lookahead slots (tomorrow's day-ahead prices are
    # published ~13:00; before that the horizon is extended with today's price
    # SHAPE so evening/overnight planning isn't blind). Estimated slots inform
    # lookahead (reserve, refill, ranking) but are never COMMITTED to
    # grid-charge/absorb actions — by the time such an hour executes, the real
    # day-ahead price has long replaced the estimate.
    estimated: bool = False
    duration_minutes: int = 60


@dataclass(frozen=True)
class SolarSlot:
    """One hourly solar-forecast slot. Energy in kWh expected within the hour."""

    start: datetime
    pv_estimate_kwh: float
    pv_estimate10_kwh: float | None = None
    pv_estimate90_kwh: float | None = None


@dataclass(frozen=True)
class SiteState:
    timestamp: datetime
    pv_power_w: float
    load_power_w: float
    load_includes_ev: bool
    grid_power_w: float
    grid_import_power_w: float
    grid_export_power_w: float
    battery_soc_pct: float
    battery_power_w: float
    inverter_online: bool
    inverter_status: str
    easee_online: bool | None
    easee_status: str | None
    easee_power_w: float | None
    easee_session_kwh: float | None
    easee_phase_mode: str | None
    current_buy_price: float | None
    current_sell_price: float | None
    forecast_today_kwh: float | None
    ev_soc_pct: float | None = None
    ev_raw_soc_pct: float | None = None
    ev_soc_sample_at: datetime | None = None
    ev_soc_source: str = "unavailable"
    ev_soc_data_reason: str | None = None
    ev_ac_kwh_per_pct: float | None = None
    ev_energy_rate_learned: bool = False
    ev_coverage_kwh_per_pct: float | None = None
    ev_taper_power_kw: float | None = None
    ev_full_power_kw: float | None = None
    ev_session_delivered_kwh: float = 0.0
    ev_unknown_budget_kwh: float | None = None
    ev_full_goal_limit_kwh: float | None = None
    ev_full_goal_confirmed: bool = False
    ev_deadline: datetime | None = None
    # #5: battery pack temperature (°C) if the inverter exposes it — used ONLY as a
    # cold-charge safety guard. None (not available) leaves every decision unchanged.
    battery_temperature_c: float | None = None
    stale_entities: list[str] = field(default_factory=list)
    stale_required_entities: list[str] = field(default_factory=list)
    missing_entities: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    # EV telemetry faults are tracked separately so an unavailable Easee charger
    # can block EV writes without disabling healthy Deye/battery control.
    ev_stale_entities: list[str] = field(default_factory=list)
    ev_missing_entities: list[str] = field(default_factory=list)
    ev_issues: list[str] = field(default_factory=list)
    # Phase A planning horizon (empty until the price/forecast entities expose
    # hourly data). The reactive planner does not consume these yet — they are
    # ingested in trin A1 and used by the 24h planner in trin A2.
    price_slots: list[PriceSlot] = field(default_factory=list)
    solar_slots: list[SolarSlot] = field(default_factory=list)
    outdoor_temperature_c: float | None = None
    # Optional hourly weather forecast, keyed by the provider's timestamp.  The
    # current temperature remains the safe fallback when a sensor exposes no
    # forecast attribute.
    outdoor_temperature_by_start_c: dict[datetime, float] = field(default_factory=dict)
    # Coordinator-debounced completion evidence. Raw ``completed`` alone can be
    # transient while Easee closes a session and must not clear a live EV budget.
    easee_completed_stable: bool = False
    observations: dict[str, dict[str, object]] = field(default_factory=dict)

    @property
    def solar_surplus_w(self) -> float:
        return max(0.0, max(self.grid_export_power_w, self.pv_power_w - self.load_power_w))


@dataclass(frozen=True)
class BatteryPlan:
    strategy: str
    reason: str
    desired_grid_charge: bool | None = None
    desired_solar_sell: bool | None = None
    desired_energy_priority: str | None = None
    desired_limit_control_mode: str | None = None
    desired_export_limit_w: float | None = None
    desired_charge_current_a: float | None = None
    desired_discharge_current_a: float | None = None
    desired_max_charge_current_a: float | None = None
    # Deye Time-of-Use management: the SOC% the inverter may discharge down to in
    # the current slot (Wattson's effective floor), applied to all TOU time-points,
    # plus whether to grid-charge in them. None = leave TOU untouched.
    desired_tou_capacity_pct: float | None = None
    desired_tou_charge_enable: bool | None = None
    # Battery care: an explicit charge TARGET for grid-charging plans (LFP ages
    # fastest held at 100 %). None = charge to max_soc. Plain cheap-hour grid
    # charging caps at the care SOC; paid negative-price absorption and explicit
    # user force-charge keep the full max. (Solar charging cannot be capped on
    # this firmware — see deye_contract.py: "Load first" fills the pack before
    # any export, and a low charge register stalls the sell path.)
    charge_target_soc_pct: float | None = None
    discharge_intent: str = "allow"

    def __post_init__(self) -> None:
        if self.discharge_intent not in {"allow", "hold"}:
            raise ValueError("invalid battery discharge intent")
        # Older callers use 0 A as an intent. Preserve that input contract while
        # new planning code uses a field that cannot be confused with hardware.
        if self.desired_discharge_current_a == 0.0 and not self.desired_solar_sell:
            object.__setattr__(self, "discharge_intent", "hold")


@dataclass(frozen=True)
class EvPlan:
    mode: str
    reason: str
    desired_enabled: bool | None = None
    desired_amps: int | None = None
    desired_circuit_currents: tuple[int, int, int] | None = None
    desired_phase_mode: str | None = None
    desired_action: str | None = None
    battery_first_spillover: bool = False
    solar_opportunity: bool = False


@dataclass(frozen=True)
class PlanTask:
    """One hour of the forward-looking plan ("Automatiseringsopgaver")."""

    start: datetime
    action: str  # SOLAR_CHARGE | GRID_CHARGE | DISCHARGE | EXPORT | LIMIT_EXPORT | IDLE
    total_import_price: float
    pv_estimate_kwh: float | None = None
    load_estimate_kwh: float | None = None  # expected total consumption incl. EV
    ev_load_estimate_kwh: float | None = None
    projected_soc_pct: float | None = None
    grid_charge_target_soc_pct: float | None = None
    reason: str = ""
    # Physical Deye discharge floor committed for this hour.  Keeping it on the
    # public task makes the dashboard SOC curve auditable against the inverter.
    tou_floor_pct: float | None = None
    # Exact physical setpoint used by replay/shadow scoring. Older callers may
    # omit these and retain the action-based fallback.
    intent: str | None = None
    sell: bool | None = None
    charge_current_a: float | None = None
    reserve_floor_cap_pct: float | None = None
    reserve_hard_floor_pct: float | None = None
    reserve_learned_floor_pct: float | None = None
    reserve_economic_floor_pct: float | None = None
    reserve_uncertainty_floor_pct: float | None = None
    reserve_destination_at: datetime | None = None
    reserve_destination_price: float | None = None
    reserve_marginal_value_kr: float = 0.0
    reserve_confidence: str | None = None
    reserve_economically_valid: bool = False
    discharge_budget_kwh: float = 0.0
    discharge_extension_allowed: bool = False
    duration_minutes: int = 60
    allocation_soc_pct: float | None = None
    peak_charge_goal: bool = False


@dataclass(frozen=True)
class SlotPlan:
    """One hour of the COMMITTED day plan (Fase A plan engine).

    Unlike PlanTask (informational), SlotPlan is what the executor actually runs:
    the inverter mode is derived from this and stays CONSTANT within the slot, so
    instantaneous PV/load wiggles can no longer flip export modes (the root cause
    of the hunting/curtailment bug class).
    """

    start: datetime
    intent: str  # SELF_CONSUME | SELL_SURPLUS | GRID_CHARGE | ABSORB_NEGATIVE | BLOCK_EXPORT
    sell: bool                      # Selling first + solar_sell vs Zero export
    grid_charge: bool
    tou_floor_pct: float            # discharge floor (incl. peak reserve) for this slot
    charge_current_a: float | None  # None = configured ceiling; trickle while selling
    total_import_price: float
    export_value: float | None = None
    projected_soc_pct: float | None = None
    ev_load_estimate_kwh: float | None = None
    # Explicit native Deye target for a grid-charge slot.  The economic SOC
    # projection may use finer buckets; this target is the least 5%-register
    # step that physically supplies the required stored energy.
    grid_charge_target_soc_pct: float | None = None
    reason: str = ""
    # Absolute reserve cap derived from concrete, materially valuable future
    # demand.  The coordinator watchdog may fall back to this floor if another
    # overlay ever re-introduces an unbacked hold while the house imports.
    reserve_floor_cap_pct: float | None = None
    reserve_protected_kwh: float = 0.0
    reserve_protected_value_kr: float = 0.0
    reserve_buffer_kwh: float = 0.0
    reserve_hard_floor_pct: float | None = None
    reserve_learned_floor_pct: float | None = None
    reserve_economic_floor_pct: float | None = None
    reserve_uncertainty_floor_pct: float | None = None
    reserve_destination_at: datetime | None = None
    reserve_destination_price: float | None = None
    reserve_marginal_value_kr: float = 0.0
    reserve_confidence: str | None = None
    reserve_economically_valid: bool = False
    # Live controller may spend at most one additional native 5%-SOC step when
    # measured demand exhausts this plan budget and no dearer reserve is at risk.
    discharge_budget_kwh: float = 0.0
    discharge_extension_allowed: bool = False
    duration_minutes: int = 60
    allocation_soc_pct: float | None = None
    peak_charge_goal: bool = False


@dataclass(frozen=True)
class DayPlan:
    """The committed rolling plan, rebuilt on cadence and material events."""

    built_at: datetime
    day: object  # datetime.date of the plan's first slot
    slots: tuple[SlotPlan, ...] = ()
    tasks: tuple[PlanTask, ...] = ()
    initial_soc_pct: float | None = None
    peak_charge_goals: tuple[dict, ...] = ()

    def slot_for(self, now: datetime) -> SlotPlan | None:
        instant = now.timestamp()
        current = None
        for slot in self.slots:
            if slot.start.timestamp() <= instant:
                current = slot
            else:
                break
        if current is not None and instant - current.start.timestamp() < max(1, current.duration_minutes) * 60:
            return current
        return None

    def expected_soc_at(self, now: datetime) -> float | None:
        """Interpolate the committed SOC curve at ``now`` for drift detection."""
        if self.initial_soc_pct is None or not self.slots:
            return None
        for index, slot in enumerate(self.slots):
            slot_end = slot.start.timestamp() + max(1, slot.duration_minutes) * 60
            if not (slot.start.timestamp() <= now.timestamp() < slot_end):
                continue
            end_soc = slot.projected_soc_pct
            if end_soc is None:
                return None
            start_soc = (
                self.initial_soc_pct
                if index == 0
                else self.slots[index - 1].projected_soc_pct
            )
            if start_soc is None:
                return None
            effective_start = max(slot.start.timestamp(), self.built_at.timestamp()) if index == 0 else slot.start.timestamp()
            duration = max(1.0, slot_end - effective_start)
            progress = max(0.0, min(1.0, (now.timestamp() - effective_start) / duration))
            return float(start_soc) + (float(end_soc) - float(start_soc)) * progress
        return None


@dataclass(frozen=True)
class ControlPlan:
    battery: BatteryPlan
    ev: EvPlan
    safe_mode: bool
    safe_reasons: list[str]
    negative_price_active: bool
    next_action: str
    last_decision_reason: str
    # Phase A trin A2: forward-looking 24h plan and the next price windows.
    schedule: list[PlanTask] = field(default_factory=list)
    next_cheap_window: str | None = None
    next_expensive_window: str | None = None
    version: str = ""
    decision_code: str = ""
    replan_reason: str | None = None
    ev_runtime_state: str = "disconnected"
    # Winter/long-peak diagnostics. These describe physical coverage, not a new
    # control mode: how much expensive-period load the current plan can cover.
    peak_required_kwh: float = 0.0
    peak_covered_kwh: float = 0.0
    peak_uncovered_kwh: float = 0.0
    peak_target_soc_pct: float | None = None
    peak_exhaustion_at: str | None = None
    effective_capacity_kwh: float | None = None
    effective_grid_charge_rate_kwh: float | None = None
