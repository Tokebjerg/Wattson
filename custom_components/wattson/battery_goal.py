"""Explicit pre-evening charge deadline, applied after economic reserve overlays."""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

from .models import DayPlan, SiteState, SlotPlan
from .const import BATTERY_WEAR_COST
from .horizon import solar_for_price_slot, utc_instant
from .physics import BatteryFlow, DEFAULT_PHYSICS, battery_rate_kwh
from .reserve import published_peak_periods


@dataclass(frozen=True)
class _Node:
    stored: float
    cost: float
    typical: float
    previous: _Node | None = None
    slot: SlotPlan | None = None


def apply_peak_charge_goal(plan: DayPlan, state: SiteState, *, target_pct: float,
                           capacity_kwh: float, min_soc: float, max_soc: float,
                           charge_current_a: float = 70, discharge_current_a: float = 70,
                           grid_charge_rate_kwh: float | None = None,
                           allow_grid_charge: bool = True, ev_battery_protected: bool = False,
                           battery_mode: str = "hybrid", reserve_hold_margin: float = .15,
                           battery_care_soc: float = 100.0,
                           physical_charge_rate_kw: float | None = None,
                           physical_discharge_rate_kw: float | None = None,
                           **_unused) -> DayPlan:
    """Minimize pre-deadline cost subject to a real, unrounded energy target.

    The state lattice only prunes alternatives; it NEVER rounds stored energy up.
    Retaining both cheapest and fullest paths per bin preserves a maximum-charge
    fallback when the deadline is physically unreachable. Native 5% charge targets
    and continuous PV absorption are simulated before any action is committed.
    """
    if battery_mode == "protect" or not plan.slots or len(plan.slots) != len(plan.tasks):
        return plan
    capacity = max(.1, float(capacity_kwh))
    ceiling = capacity * max_soc / 100
    requested = min(100.0, max(0.0, float(target_pct)))
    target = capacity * min(requested, max_soc) / 100
    charge_kw = battery_rate_kwh(charge_current_a)
    discharge_kw = battery_rate_kwh(discharge_current_a)
    charge_kw = min(charge_kw, physical_charge_rate_kw if physical_charge_rate_kw is not None else charge_kw)
    discharge_kw = min(discharge_kw, physical_discharge_rate_kw if physical_discharge_rate_kw is not None else discharge_kw)
    grid_kw = max(0.0, grid_charge_rate_kwh if grid_charge_rate_kwh is not None else 1.15)
    price_by_stamp = {p.start.timestamp(): p for p in state.price_slots}
    solar_by_start = {utc_instant(s.start): s for s in state.solar_slots}
    solar_by_stamp = {p.start.timestamp(): solar_for_price_slot(solar_by_start, p)
                      for p in state.price_slots}
    periods = published_peak_periods(state.price_slots, state.timestamp.tzinfo,
                                     margin=reserve_hold_margin)
    peaks = {p.start.timestamp() for period in periods for p in period}
    deadlines = {}
    for period in periods:
        for price in period:
            if 12 <= price.start.hour < 22:
                deadlines.setdefault(price.start.date(), period[0].start)
    goal_starts = {d.timestamp(): d for d in deadlines.values()}
    # A horizon can end exactly at the deadline, before it contains a peak slot.
    boundaries = {}
    for stamp, deadline in goal_starts.items():
        if stamp <= state.timestamp.timestamp():
            continue
        for i, slot in enumerate(plan.slots, 1):
            if slot.start.timestamp() + slot.duration_minutes * 60 == stamp:
                boundaries[i] = deadline
                break
    if not boundaries and not any(s.start.timestamp() in peaks for s in plan.slots):
        return plan

    def flow(stored, slot, task, *, conservative=False):
        duration = max(1, slot.duration_minutes) / 60
        remaining = max(0.0, min(duration, (slot.start.timestamp() + duration * 3600
                                           - state.timestamp.timestamp()) / 3600))
        imported = exported = drawn = 0.0
        solar = solar_by_stamp.get(slot.start.timestamp())
        solar_factor = 1.0
        if conservative and solar and solar.pv_estimate10_kwh is not None and solar.pv_estimate_kwh > 0:
            solar_factor = max(0.0, min(1.0, solar.pv_estimate10_kwh / solar.pv_estimate_kwh))
        while remaining > 1e-9:
            interval = min(.25, remaining)
            fraction = interval / duration
            result = DEFAULT_PHYSICS.flow(stored_kwh=stored,
                pv_kwh=max(0.0, task.pv_estimate_kwh or 0) * fraction * solar_factor,
                load_kwh=max(0.0, task.load_estimate_kwh or 0) * fraction,
                ev_kwh=max(0.0, task.ev_load_estimate_kwh or 0) * fraction,
                protect_ev=ev_battery_protected,
                floor_kwh=capacity * slot.tou_floor_pct / 100,
                ceiling_kwh=ceiling,
                charge_rate_kw=min(charge_kw, battery_rate_kwh(slot.charge_current_a)
                                   if slot.charge_current_a is not None else charge_kw),
                discharge_rate_kw=discharge_kw, grid_charge_rate_kw=grid_kw,
                duration_hours=interval, grid_charge=slot.grid_charge,
                charge_target_kwh=capacity * min(slot.grid_charge_target_soc_pct or max_soc,
                    max_soc if slot.peak_charge_goal or task.total_import_price < 0 else battery_care_soc) / 100,
                sell=slot.sell)
            stored = result.stored_kwh
            imported += result.import_kwh
            exported += result.export_kwh
            drawn += result.drawn_kwh
            remaining -= interval
        return BatteryFlow(stored, imported, exported, drawn)

    def policy(slot, *, intent, floor, charge_target=None):
        price = price_by_stamp.get(slot.start.timestamp())
        return replace(slot, intent=intent, grid_charge=intent == "GRID_CHARGE",
            sell=bool(price and (price.export_value is None or price.export_value > 0)
                      and intent == "SELF_CONSUME"),
            tou_floor_pct=floor, grid_charge_target_soc_pct=charge_target,
            charge_current_a=charge_current_a, peak_charge_goal=True,
            reserve_floor_cap_pct=floor, reserve_economically_valid=False,
            reserve_protected_kwh=0, reserve_protected_value_kr=0, reserve_buffer_kwh=0,
            reserve_hard_floor_pct=min_soc, reserve_learned_floor_pct=min_soc,
            reserve_economic_floor_pct=min_soc, reserve_uncertainty_floor_pct=min_soc,
            reserve_destination_at=None, reserve_destination_price=None,
            reserve_marginal_value_kr=0, reserve_confidence="pre_evening_target",
            discharge_extension_allowed=False, discharge_budget_kwh=0,
            reason=("Peak self consumption; pre-evening target released"
                    if slot.start.timestamp() in peaks else "Pre-evening charge goal"))

    stored = min(ceiling, max(0.0, state.battery_soc_pct * capacity / 100))
    conservative_stored = stored
    slots, tasks, goals = [], [], []
    cursor = 0
    for boundary, deadline in sorted(boundaries.items()):
        nodes = [_Node(conservative_stored, 0, stored)]
        for index in range(cursor, boundary):
            original, task = plan.slots[index], plan.tasks[index]
            price = price_by_stamp.get(original.start.timestamp())
            is_peak = original.start.timestamp() in peaks
            bins: dict[int, list[_Node]] = {}
            for node in nodes:
                if is_peak:
                    actions = [policy(original, intent="SELF_CONSUME", floor=min_soc)]
                else:
                    actions = [policy(original, intent="SELF_CONSUME", floor=min_soc),
                               policy(original, intent="RESERVE_HOLD",
                                      floor=max(min_soc, min(max_soc,
                                          math.ceil(max(node.stored, node.typical) / capacity * 20 - 1e-9) * 5)))]
                    if allow_grid_charge and price and not price.estimated:
                        for pct in range(5, int(max_soc) + 1, 5):
                            if pct > node.stored / capacity * 100 + 1e-6:
                                actions.append(policy(original, intent="GRID_CHARGE", floor=min_soc,
                                                      charge_target=float(pct)))
                for action in actions:
                    result = flow(node.stored, action, task, conservative=True)
                    typical = flow(node.typical, action, task) if node.typical != node.stored or (
                        (solar := solar_by_stamp.get(original.start.timestamp())) is not None
                        and solar.pv_estimate10_kwh is not None
                        and solar.pv_estimate10_kwh < solar.pv_estimate_kwh) else result
                    # Tiny holding cost breaks equal-price ties in favour of late
                    # filling; it cannot outweigh a meaningful price difference.
                    cost = (node.cost + typical.import_kwh * task.total_import_price
                            - typical.export_kwh * max(0.0, original.export_value or 0)
                            + typical.drawn_kwh * BATTERY_WEAR_COST + typical.stored_kwh * .000001)
                    candidate = _Node(result.stored_kwh, cost, typical.stored_kwh, node, action)
                    key = int(result.stored_kwh / capacity * 400 + 1e-8)
                    kept = bins.setdefault(key, [])
                    cheapest = min([*kept, candidate], key=lambda n: (n.cost, -n.stored))
                    fullest = min([*kept, candidate], key=lambda n: (-n.stored, n.cost))
                    bins[key] = [cheapest] if cheapest is fullest else [cheapest, fullest]
            nodes = [node for kept in bins.values() for node in kept]
        feasible = [node for node in nodes if node.stored >= target - 1e-7]
        selected = (min(feasible, key=lambda node: node.cost) if feasible
                    else min(nodes, key=lambda node: (-node.stored, node.cost)))
        expected = selected.stored / capacity * 100
        goals.append({"deadline": deadline.isoformat(), "target_soc_pct": requested,
                      "expected_soc_pct": round(expected, 3),
                      "feasible": bool(feasible) and max_soc >= requested,
                      "shortfall_kwh": round(max(0.0, capacity * requested / 100 - selected.stored), 3),
                      "forecast_basis": "rolling_p10_when_available", "max_soc_pct": max_soc,
                      "shortfall_reason": (None if feasible and max_soc >= requested else
                          "configured_soc_limit" if max_soc < requested else
                          "grid_charge_blocked" if not allow_grid_charge else
                          "insufficient_pre_peak_energy")})
        chosen = []
        while selected.slot is not None:
            action = selected.slot
            chosen.append(action)
            selected = selected.previous
        for slot in reversed(chosen):
            task = plan.tasks[len(tasks)]
            conservative_stored = flow(conservative_stored, slot, task,
                                       conservative=True).stored_kwh
            result = flow(stored, slot, task)
            projected = round(result.stored_kwh / capacity * 100, 3)
            action = ("GRID_CHARGE" if slot.grid_charge else "DISCHARGE" if result.drawn_kwh > .001
                      else "SOLAR_CHARGE" if result.stored_kwh > stored + .001
                      else "EXPORT" if result.export_kwh > .001 else "IDLE")
            slots.append(replace(slot, projected_soc_pct=projected))
            tasks.append(replace(task, action=action, projected_soc_pct=projected,
                intent=slot.intent, sell=slot.sell, tou_floor_pct=slot.tou_floor_pct,
                grid_charge_target_soc_pct=slot.grid_charge_target_soc_pct,
                charge_current_a=slot.charge_current_a, peak_charge_goal=True,
                reserve_floor_cap_pct=slot.tou_floor_pct, reserve_economically_valid=False,
                reserve_hard_floor_pct=min_soc, reserve_learned_floor_pct=min_soc,
                reserve_economic_floor_pct=min_soc, reserve_uncertainty_floor_pct=min_soc,
                reserve_destination_at=None, reserve_destination_price=None,
                reserve_marginal_value_kr=0, reserve_confidence="pre_evening_target",
                discharge_extension_allowed=False, discharge_budget_kwh=0, reason=slot.reason))
            stored = result.stored_kwh
        cursor = boundary
    # The target expires AT the deadline. It is not a permanent 100% floor.
    for index in range(cursor, len(plan.slots)):
        slot, task = plan.slots[index], plan.tasks[index]
        if slot.start.timestamp() in peaks:
            slot = policy(slot, intent="SELF_CONSUME", floor=min_soc)
        result = flow(stored, slot, task)
        projected = round(result.stored_kwh / capacity * 100, 3)
        slots.append(replace(slot, projected_soc_pct=projected))
        tasks.append(replace(task, projected_soc_pct=projected, intent=slot.intent,
            action=("DISCHARGE" if result.drawn_kwh > .001 else
                    "SOLAR_CHARGE" if result.stored_kwh > stored + .001 else
                    "EXPORT" if result.export_kwh > .001 else "IDLE") if slot.peak_charge_goal else task.action,
            tou_floor_pct=slot.tou_floor_pct, grid_charge_target_soc_pct=slot.grid_charge_target_soc_pct,
            sell=slot.sell, charge_current_a=slot.charge_current_a, peak_charge_goal=slot.peak_charge_goal))
        stored = result.stored_kwh
    return replace(plan, slots=tuple(slots), tasks=tuple(tasks), peak_charge_goals=tuple(goals))
