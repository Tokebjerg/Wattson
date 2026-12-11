"""Bounded rolling search over executable Deye policies, with peak constraints."""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

from .const import BATTERY_WEAR_COST
from .horizon import overlap_hours, price_horizon, remaining_price_slots, solar_for_price_slot, utc_instant
from .models import DayPlan, PlanTask, SlotPlan
from .physics import DEFAULT_PHYSICS, battery_rate_kwh
from .planner import load_forecast_w
from .reserve import published_peak_periods


@dataclass(frozen=True)
class Path:
    median: float
    downside: float
    cost: float
    parent: Path | None = None
    slot: SlotPlan | None = None


def build_joint_plan(state, *, target_pct, capacity_kwh, min_soc, max_soc,
                     charge_current_a=70, discharge_current_a=70,
                     grid_charge_rate_kwh=1.15, battery_care_soc=98,
                     physical_charge_rate_kw=None, physical_discharge_rate_kw=None,
                     reserve_hold_margin=.15, load_hourly_w=None,
                     reserve_load_by_start_w=None, ev_load_by_start=None,
                     ev_battery_protected=True, allow_grid_charge=True,
                     battery_mode="hybrid", **_unused):
    """Search the whole known horizon without rewriting the chosen policy.

    The lattice only prunes paths; it does not round stored energy. At each
    deadline minimize downside shortfall first. Over the surviving paths,
    minimize median import less export revenue, wear and terminal value.
    """
    if battery_mode == "protect":
        return None
    prices = price_horizon(remaining_price_slots(state.price_slots, state.timestamp), 48)
    if not prices:
        return None
    capacity = max(.1, capacity_kwh)
    charge_kw = min(battery_rate_kwh(charge_current_a),
                    physical_charge_rate_kw if physical_charge_rate_kw is not None else math.inf)
    discharge_kw = min(battery_rate_kwh(discharge_current_a),
                       physical_discharge_rate_kw if physical_discharge_rate_kw is not None else math.inf)
    grid_kw = grid_charge_rate_kwh if grid_charge_rate_kwh is not None else 1.15
    starts = {p.start.timestamp() for p in prices}
    periods = published_peak_periods(state.price_slots, state.timestamp.tzinfo, margin=reserve_hold_margin)
    peaks = {p.start.timestamp() for period in periods for p in period}
    by_day = {}
    for period in periods:
        for price in period:
            if 12 <= price.start.hour < 22:
                by_day.setdefault(price.start.date(), period[0].start)
    deadlines = {d.timestamp(): d for d in by_day.values()
                 if d.timestamp() > state.timestamp.timestamp()} if target_pct is not None else {}
    ends = {p.start.timestamp() + p.duration_minutes * 60 for p in prices}
    deadlines = {stamp: at for stamp, at in deadlines.items() if stamp in ends}
    last_goal = max(deadlines, default=0)
    pv_by_start = {utc_instant(p.start): p for p in state.solar_slots}
    ev_by_start = {utc_instant(k): v for k, v in (ev_load_by_start or {}).items()}
    initial = min(max_soc, max(0, state.battery_soc_pct)) * capacity / 100
    nodes = [Path(initial, initial, 0)]
    inputs = []
    goals = []
    for price in prices:
        stamp = price.start.timestamp()
        end = stamp + price.duration_minutes * 60
        duration = price.duration_minutes / 60
        remaining = overlap_hours(price.start, price.duration_minutes, state.timestamp)
        fraction = remaining / duration
        pv = solar_for_price_slot(pv_by_start, price)
        median_pv = pv.pv_estimate_kwh if pv else 0
        low_pv = min(median_pv, pv.pv_estimate10_kwh) if pv and pv.pv_estimate10_kwh is not None else median_pv * .6
        ev = ev_by_start.get(utc_instant(price.start), 0)
        house_w = load_forecast_w(load_hourly_w, price.start, max(0, state.load_power_w -
            ((state.easee_power_w or 0) if state.load_includes_ev else 0)))
        load = house_w * duration / 1000 + ev
        high_load = max(house_w, load_forecast_w(reserve_load_by_start_w, price.start, house_w)) * duration / 1000 + ev
        peak = stamp in peaks
        before_goal = stamp < last_goal
        limit = max_soc if before_goal or price.total_import_price < 0 else min(max_soc, battery_care_soc)
        export = price.export_value is None or price.export_value > 0
        base = SlotPlan(price.start, "SELF_CONSUME", export, False, min_soc,
                        charge_current_a, price.total_import_price, price.export_value,
                        duration_minutes=price.duration_minutes, peak_charge_goal=before_goal or peak,
                        reason="Published peak: battery released" if peak else "Joint dispatch")
        # A missing-price interval has no grid authority and imposes no force hold.
        can_charge = allow_grid_charge and not price.estimated and not peak
        floors = [min_soc] if peak else [min_soc, *range(math.ceil(min_soc / 5) * 5 + 5, int(max_soc)+1, 5)]
        alternatives = [replace(base, tou_floor_pct=float(f)) for f in floors]
        if can_charge:
            alternatives.extend(replace(base, intent="GRID_CHARGE", sell=False,
                grid_charge=True, grid_charge_target_soc_pct=float(t))
                for t in range(math.ceil(min_soc / 5) * 5 + 5, int(limit)+1, 5))
        shared = dict(ev_kwh=ev * fraction, protect_ev=ev_battery_protected,
                      capacity_kwh=capacity, max_soc=max_soc, charge_rate_kw=charge_kw,
                      discharge_rate_kw=discharge_kw, grid_charge_rate_kw=grid_kw,
                      duration_hours=remaining)
        bins = {}
        for node in nodes:
            seen = set()
            for slot in alternatives:
                control = dict(floor_pct=slot.tou_floor_pct, target_pct=slot.grid_charge_target_soc_pct or limit,
                               grid_charge=slot.grid_charge, sell=slot.sell)
                typical = DEFAULT_PHYSICS.policy_flow(stored_kwh=node.median, pv_kwh=median_pv * fraction,
                                                      load_kwh=load * fraction, **control, **shared)
                low = (typical if node.median == node.downside and median_pv == low_pv and load == high_load
                       else DEFAULT_PHYSICS.policy_flow(stored_kwh=node.downside, pv_kwh=low_pv * fraction,
                                                       load_kwh=high_load * fraction, **control, **shared))
                identity = (round(typical.stored_kwh, 7), round(low.stored_kwh, 7),
                            round(typical.import_kwh, 7), slot.grid_charge)
                if identity in seen:
                    continue
                seen.add(identity)
                cost = (node.cost + typical.import_kwh * price.total_import_price -
                        typical.export_kwh * max(0, price.export_value or 0) +
                        typical.drawn_kwh * BATTERY_WEAR_COST +
                        (.002 if node.slot and (slot.grid_charge != node.slot.grid_charge or
                         slot.tou_floor_pct != node.slot.tou_floor_pct) else 0))
                projected = round(100 * typical.stored_kwh / capacity, 3)
                path = Path(typical.stored_kwh, low.stored_kwh, cost, node,
                            replace(slot, projected_soc_pct=projected))
                key = (int(low.stored_kwh / capacity * 40 + 1e-8),
                       int(typical.stored_kwh / capacity * 20 + 1e-8))
                old = bins.get(key)
                if old is None or (path.cost, -path.downside) < (old.cost, -old.downside):
                    bins[key] = path
                best_energy = bins.get(None)
                if best_energy is None or (path.downside, -path.cost) > (best_energy.downside, -best_energy.cost):
                    bins[None] = path
        full = bins.pop(None)
        nodes = sorted(bins.values(), key=lambda n: n.cost - n.median * max(0, price.total_import_price))[:48]
        if all(full is not node for node in nodes):
            nodes.append(full)
        if end in deadlines:
            required = capacity * min(target_pct, max_soc) / 100
            feasible = [n for n in nodes if n.downside + 1e-7 >= required]
            nodes = feasible or [full]
            reachable = max(n.downside for n in nodes)
            goals.append(dict(deadline=deadlines[end].isoformat(), target_soc_pct=target_pct,
                expected_soc_pct=round(100 * reachable / capacity, 3),
                feasible=bool(feasible) and max_soc >= target_pct,
                shortfall_kwh=round(max(0, capacity * target_pct / 100 - reachable), 3),
                forecast_basis="p10_solar_p90_house",
                shortfall_reason=None if feasible and max_soc >= target_pct else
                "configured_soc_limit" if max_soc < target_pct else
                "grid_charge_blocked" if not allow_grid_charge else "insufficient_pre_peak_energy"))
        inputs.append((median_pv, load, ev, end))
        # Discontinuities are not modeled as free battery energy. The candidate
        # stops at a real gap instead of promising a later deadline across it.
        if end not in starts:
            break
    terminal = max(0, min((p.total_import_price for p in prices if not p.estimated), default=0))
    path = min(nodes, key=lambda n: n.cost - terminal * n.median)
    chosen = []
    while path.slot is not None:
        chosen.append(path)
        path = path.parent
    slots, tasks = [], []
    goals_by_end = {goal["deadline"]: goal for goal in goals}
    for node, (pv, load, ev, end) in zip(reversed(chosen), inputs):
        slot = node.slot
        slots.append(slot)
        delta = node.median - node.parent.median
        tasks.append(PlanTask(slot.start, "GRID_CHARGE" if slot.grid_charge else
            "DISCHARGE" if delta < -.001 else "SOLAR_CHARGE" if delta > .001 else "IDLE",
            slot.total_import_price, pv, load, ev, projected_soc_pct=slot.projected_soc_pct,
            grid_charge_target_soc_pct=slot.grid_charge_target_soc_pct,
            tou_floor_pct=slot.tou_floor_pct, intent=slot.intent, sell=slot.sell,
            charge_current_a=slot.charge_current_a, reason=slot.reason,
            duration_minutes=slot.duration_minutes, peak_charge_goal=slot.peak_charge_goal))
        if end in deadlines:
            goal = goals_by_end[deadlines[end].isoformat()]
            goal["expected_soc_pct"] = round(100 * node.downside / capacity, 3)
            goal["shortfall_kwh"] = round(max(0, capacity * target_pct / 100 - node.downside), 3)
    return DayPlan(state.timestamp, state.timestamp.date(), tuple(slots), tuple(tasks),
                   state.battery_soc_pct, tuple(goals))
