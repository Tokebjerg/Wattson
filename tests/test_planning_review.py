"""Regression coverage for the December planning review."""
from dataclasses import replace
from datetime import timedelta
import importlib
from types import SimpleNamespace
import unittest

from tests.test_battery_peak_goal import fixture, independent_replay, planned
from tests.test_ev_winter import ws

horizon = importlib.import_module("wattson.horizon")
optimizer = importlib.import_module("wattson.optimizer")
energy = importlib.import_module("wattson.ev_schedule")
shadow = importlib.import_module("wattson.forecast_shadow")
validation = importlib.import_module("wattson.load_validation")
joint = importlib.import_module("wattson.joint_dispatch")
meter = importlib.import_module("wattson.ev_energy")


class PlanningReviewTests(unittest.TestCase):
    def test_load_validation_is_as_issued_and_only_grades_complete_hours(self):
        state, _ = fixture()
        start = state.timestamp + timedelta(hours=1)
        key = start.isoformat()
        journal = validation.LoadValidation()
        journal.issue(state.timestamp, {key: 700}, {key: 1000}, lambda _: 500)
        journal.issue(state.timestamp, {key: 900}, {key: 1100}, lambda _: 800)
        restored = validation.LoadValidation(journal.as_list())
        restored.observe([(start, 900)], start + timedelta(minutes=59))
        self.assertEqual({}, restored.status())
        restored.observe([(start, 900)], start + timedelta(hours=2))
        self.assertEqual(200, restored.status()["all"]["mae_w"])
        self.assertEqual(400, restored.status()["all"]["baseline_mae_w"])
        self.assertEqual(1, restored.status()["all"]["p90_coverage"])

    def test_ev_observed_ac_budget_persists_without_second_loss_factor(self):
        model = meter.EvEnergyMeter(ac_kwh_per_pct=.75, learned=True,
                                    ac_rate_samples=[.74, .75, .77, .78])
        restored = meter.EvEnergyMeter.restore(model.as_dict())
        self.assertAlmostEqual(.78 * 1.03, restored.coverage_rate)
        state, _ = fixture()
        state = replace(state, ev_soc_pct=60, ev_ac_kwh_per_pct=.75,
                        ev_coverage_kwh_per_pct=restored.coverage_rate)
        plan = energy.energy_schedule(state, ev_target_soc=70, ev_ready_hour=10)
        self.assertAlmostEqual(10 * restored.coverage_rate, plan["required_kwh"], delta=.001)

    def test_joint_optimizer_does_not_authorize_estimated_price_or_gap(self):
        state, _ = fixture(count=5)
        state = replace(state, price_slots=[
            replace(state.price_slots[0], estimated=True, total_import_price=-3),
            *state.price_slots[2:]])
        plan = joint.build_joint_plan(state, target_pct=100, capacity_kwh=10,
                                     min_soc=15, max_soc=100)
        self.assertEqual(1, len(plan.slots))
        self.assertFalse(plan.slots[0].grid_charge)
        self.assertFalse(plan.peak_charge_goals)

    def test_contiguous_peak_starts_before_noon_and_stays_released(self):
        state, base = fixture(soc=28)
        prices = [replace(p, total_import_price=4 if 7 <= p.start.hour <= 20 else 1)
                  for p in state.price_slots]
        base = replace(base, tasks=tuple(replace(t, total_import_price=p.total_import_price)
                                         for t, p in zip(base.tasks, prices)))
        state = replace(state, price_slots=prices)
        plan = planned(state, base, grid_charge_rate_kwh=3.45)
        self.assertEqual(prices[7].start.isoformat(), plan.peak_charge_goals[0]["deadline"])
        self.assertAlmostEqual(100, independent_replay(state, plan, grid_kw=3.45)[6]["soc"])
        for slot in plan.slots[7:21]:
            self.assertFalse(slot.grid_charge)
            self.assertEqual(15, slot.tou_floor_pct)
        midday = replace(state, timestamp=prices[12].start, battery_soc_pct=55)
        later = planned(midday, replace(base, tasks=base.tasks[12:], slots=base.slots[12:]))
        self.assertFalse(later.peak_charge_goals)
        self.assertFalse(later.slots[0].grid_charge)
        self.assertEqual(15, later.slots[0].tou_floor_pct)

    def test_temporary_floor_does_not_change_terminal_value(self):
        common = dict(action="IDLE", start_soc_pct=90, pv_kwh=0, load_kwh=0, ev_kwh=0,
                      duration_hours=.25, import_price=3, export_price=0, replacement_price=2,
                      capacity_kwh=10, min_soc=15, max_soc=100, battery_care_soc=98,
                      charge_rate_kwh_h=3.57, discharge_rate_kwh_h=3.57, grid_charge_rate_kwh_h=3.45)
        self.assertEqual(optimizer.score_realized_interval(**common, tou_floor_pct=15),
                         optimizer.score_realized_interval(**common, tou_floor_pct=85))

    def test_dp_cannot_discharge_house_when_shared_bus_is_protected(self):
        state, _ = fixture(soc=80, count=2)
        prices = [replace(p, total_import_price=price) for p, price in zip(state.price_slots, (5, 1))]
        state = replace(state, price_slots=prices)
        tasks, _, _ = ws.planner.dp_schedule(state, ws.planner.profile_for("hybrid"),
            {0: 1000, 1: 1000}, ev_load_by_start={p.start: 2 for p in prices},
            ev_battery_protected=True, allow_grid_charge=False)
        self.assertEqual([80, 80], [t.projected_soc_pct for t in tasks])

    def test_quarter_price_gap_is_not_an_authorization_window(self):
        state, _ = fixture()
        start = state.timestamp
        rows = [{"hour": start + timedelta(minutes=m), "price": 1}
                for m in (0, 15, 30, 60, 75, 90, 105)]
        hass = SimpleNamespace(states=SimpleNamespace(get=lambda _: SimpleNamespace(
            attributes={"raw_today": rows})))
        prices = horizon.build_price_slots(hass, "buy", None)
        self.assertIsNone(horizon.current_price_slot(prices, start + timedelta(minutes=45)))
        self.assertEqual(15, prices[0].duration_minutes)
        state = replace(state, timestamp=start + timedelta(minutes=7, seconds=30),
                        price_slots=prices[:1], ev_soc_pct=40, ev_full_power_kw=11.04,
                        easee_online=True, easee_status="awaiting_start")
        schedule = energy.energy_schedule(state, ev_ready_hour=1, ev_target_soc=100)
        self.assertAlmostEqual(schedule["planning_power_kw"] / 8,
                               schedule["hours"][0]["planned_kwh"], delta=.001)
        self.assertFalse(schedule["feasible"])

    def test_forecast_revisions_do_not_inflate_sample_count(self):
        state, _ = fixture()
        now = state.timestamp
        future = replace(state.price_slots[0], start=now + timedelta(hours=36), estimated=True)
        journal = shadow.ForecastShadow()
        journal.observe(now, [future], [])
        journal.observe(now + timedelta(minutes=1), [replace(future, total_import_price=8)], [])
        self.assertEqual(1, len(journal.rows))
        journal.observe(now + timedelta(hours=24), [future], [])
        self.assertEqual(2, len(journal.rows))
        journal.observe(now + timedelta(hours=25), [], [replace(future, estimated=False)])
        self.assertEqual(2, journal.status()["evaluated"])
