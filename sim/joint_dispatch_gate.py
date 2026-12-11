"""Repeatable offline release gate; compare settled costs under an independent plant."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import importlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_battery_peak_goal import TZ, fixture, planned
from wattson.const import BATTERY_WEAR_COST
from wattson.joint_dispatch import build_joint_plan
from wattson.reserve import published_peak_periods

planner = importlib.import_module("wattson.planner")


def settle(plan, state, actual, *, capacity, grid_kw, same_terminal_price):
    """Run native TOU policies on measured or held-out load, not projected SOC."""
    stored = state.battery_soc_pct * capacity / 100
    eta = math.sqrt(.90)
    cost = imported = exported = drawn = charged = 0.0
    end_soc = {}
    gaps = 0
    last_end = None
    price_index = {p.start.timestamp(): p for p in state.price_slots}
    for slot in plan.slots:
        stamp = slot.start.timestamp()
        start = max(stamp, state.timestamp.timestamp())
        end = stamp + slot.duration_minutes * 60
        if last_end is not None and start > last_end:
            gaps += 1
        last_end = end
        price = price_index[stamp]
        pv_kw, demand_kw, ev_kw = actual[stamp]
        assert pv_kw >= 0 and demand_kw >= 0 and 0 <= ev_kw <= demand_kw + .01
        while start < end - 1e-8:
            dt = min(900, end - start) / 3600
            net = (pv_kw - demand_kw) * dt
            surplus = max(0, net)
            deficit = max(0, -net)
            limit = (slot.charge_current_a or 70) * 51 / 1000 * dt
            pv_ac = min(surplus, limit, (capacity-stored)/eta)
            stored += pv_ac * eta
            grid_ac = dc_draw = 0.0
            if slot.grid_charge:
                assert not price.estimated
                target = slot.grid_charge_target_soc_pct
                if target is None:
                    target = 100 if slot.peak_charge_goal or price.total_import_price < 0 else 98
                target = math.floor(target / 5 + 1e-8) * 5
                grid_ac = min(grid_kw * dt, max(0, limit - pv_ac),
                              max(0, target * capacity / 100 - stored) / eta)
                stored += grid_ac * eta
            elif ev_kw <= 0:
                floor = math.ceil(slot.tou_floor_pct / 5 - 1e-8) * 5 * capacity / 100
                ac_out = min(deficit, 70 * 51 / 1000 * dt, max(0, stored - floor) * eta)
                dc_draw = ac_out / eta
                deficit -= ac_out
                stored -= dc_draw
            sold = surplus - pv_ac if slot.sell else 0
            bought = deficit + grid_ac
            charged += (pv_ac + grid_ac) * eta
            drawn += dc_draw
            imported += bought
            exported += sold
            cost += bought * price.total_import_price - sold * (price.export_value or 0)
            assert .15 * capacity - 1e-7 <= stored <= capacity + 1e-7
            start += dt * 3600
        end_soc[end] = stored * 100 / capacity
    assert abs(stored - (state.battery_soc_pct * capacity/100 + charged - drawn)) < 1e-7
    goals_met = sum(end_soc.get(datetime.fromisoformat(g["deadline"]).timestamp(), 0) >= 99.9
                    for g in plan.peak_charge_goals)
    return dict(import_kwh=imported, export_kwh=exported, cost_kr=cost,
                settled_kr=cost - same_terminal_price * stored + BATTERY_WEAR_COST * drawn,
                end_soc=stored * 100 / capacity, goals_met=goals_met, gaps=gaps)


def run():
    measured = json.loads((ROOT / "tests/fixtures/december_peak_load_price.json").read_text())
    scenarios = []
    for day, rows in measured.items():
        now = datetime.fromisoformat(day).replace(tzinfo=TZ)
        state, _ = fixture(now, soc=15)
        scenarios.append((day, state, [(load/1000, pv/1000, ev, price)
                                       for load, pv, ev, price in rows], 9.718, 3.458, True))
    for day in range(20):
        state, _ = fixture(datetime(2026, 11, 1, tzinfo=TZ) + timedelta(days=day),
                           soc=15 + 3*day)
        series = [(0.8 + (day % 5) * .15 + (0.9 if 16 <= h <= 20 else 0),
                   (day % 4) * .28 if 10 <= h <= 14 else 0,
                   7.2 if day % 4 == 0 and 1 <= h <= 3 else 0,
                   p.total_import_price)
                  for h, p in enumerate(state.price_slots)]
        series = [(house + ev, pv, ev, price) for house, pv, ev, price in series]
        scenarios.append((f"winter_{day+1}", state, series, 10, 3.45, False))
    outcomes = []
    for name, state, rows, capacity, grid_kw, recorded in scenarios:
        prices = [replace(p, total_import_price=r[3], export_value=None if recorded else .15)
                  for p, r in zip(state.price_slots, rows)]
        solar = [replace(p, pv_estimate_kwh=r[1], pv_estimate10_kwh=.65*r[1])
                 for p, r in zip(state.solar_slots, rows)]
        state = replace(state, price_slots=prices, solar_slots=solar)
        load = {p.start.isoformat(): max(0, r[0] - r[2]) * 1000 for p, r in zip(prices, rows)}
        ev = {p.start: r[2] for p, r in zip(prices, rows)}
        options = dict(battery_mode="hybrid", capacity_kwh=capacity, min_soc=15, max_soc=100,
                       grid_charge_rate_kwh=grid_kw, battery_care_soc=98, load_hourly_w=load,
                       reserve_load_by_start_w={k: v*1.12 for k,v in load.items()},
                       ev_load_by_start=ev, ev_battery_protected=True)
        incumbent = planned(state, planner.build_day_plan(state, **options), **options)
        candidate = build_joint_plan(state, target_pct=100, **options)
        physical = {p.start.timestamp(): (r[1] * (1 if recorded else .8),
                    r[0] if recorded else r[2] + (r[0] - r[2]) * 1.08, r[2])
                    for p, r in zip(prices, rows)}
        kwargs = dict(capacity=capacity, grid_kw=grid_kw,
                      same_terminal_price=max(0, min(p.total_import_price for p in prices)))
        old, new = (settle(p, state, physical, **kwargs) for p in (incumbent, candidate))
        assert len(incumbent.slots) == len(candidate.slots) == 24
        assert not old["gaps"] and not new["gaps"]
        if recorded:
            assert new["goals_met"] == old["goals_met"] == 1, (name, old, new)
        peaks = {s.start.timestamp() for period in published_peak_periods(prices, TZ, margin=.15) for s in period}
        assert all(not s.grid_charge and s.tou_floor_pct == 15 for s in candidate.slots
                   if s.start.timestamp() in peaks)
        outcomes.append(dict(case=name, incumbent=old, joint=new))
    gain = sum(x["incumbent"]["settled_kr"] - x["joint"]["settled_kr"] for x in outcomes)
    misses = sum(x["incumbent"]["goals_met"] > x["joint"]["goals_met"] for x in outcomes)
    worst = max(x["joint"]["settled_kr"] - x["incumbent"]["settled_kr"] for x in outcomes)
    return dict(days=len(outcomes), settled_advantage_kr=round(gain, 3),
                worst_regression_kr=round(max(0, worst), 3), additional_missed_days=misses,
                shadow_only=True, replay_promotion_gate=gain > 0 and worst <= .75 and not misses,
                outcomes=outcomes)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
