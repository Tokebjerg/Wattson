"""Coordinator for Wattson."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from types import SimpleNamespace

from bisect import bisect_left
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial
import logging
from math import isfinite
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .config import entry_value, merged_entry_config, update_entry_options
from .ev_performance import missing_phase, tn_phase_currents
from .site_supervision import SiteSupervisionMixin
from .const import (
    BATTERY_MIN_CHARGE_TEMP_C,
    EV_SOAK_BATTERY_DRAW_W,
    EV_SOAK_IMPORT_HOLD_SECONDS,
    EV_SOAK_IMPORT_W,
    EV_SOAK_MIN_PV_W,
    EV_SOAK_NEAR_FULL_MARGIN_PCT,
    EV_SOAK_START_A,
    EV_SOAK_STEP_A,
    EV_SOAK_STEP_SECONDS,
    EV_STALE_POWER_BOOTSTRAP_A,
    EV_START_CONFIRMED_POWER_W,
    EV_START_FAILED_ATTEMPTS,
    EV_START_RECOVERY_RETRY_SECONDS,
    EV_START_VERIFY_SECONDS,
    EV_PHASE_TRANSITION_MAX_ATTEMPTS,
    EV_PHASE_TRANSITION_PAUSE_SECONDS,
    EV_PHASE_TRANSITION_POWER_RATIO,
    EV_PHASE_TRANSITION_VERIFY_SECONDS,
    EV_TRANSPORT_RELOAD_COOLDOWN_SECONDS,
    EV_TRANSPORT_RELOAD_GRACE_SECONDS,
    EV_WAITING_TO_START_STATUSES,
    CONF_ALLOW_GRID_CHARGE,
    CONF_ALLOW_NEGATIVE_EXPORT,
    CONF_AUTOMATION_ENABLED,
    CONF_BATTERY_CONTROL_ENABLED,
    CONF_BATTERY_MAX_SOC,
    CONF_BATTERY_CARE_MAX_SOC,
    CONF_RESERVE_HOLD_MARGIN,
    CONF_EV_FULL_RELEASE_MARGIN_PCT,
    CONF_GRID_CHARGE_RATE_KWH,
    CONF_EV_RETUNE_SECONDS,
    CONF_BATTERY_CAPACITY_KWH,
    CONF_BATTERY_DISCHARGE_CURRENT_A,
    DEFAULT_BATTERY_DISCHARGE_CURRENT_A,
    CONF_BATTERY_CHARGE_CURRENT_A,
    DEFAULT_BATTERY_CHARGE_CURRENT_A,
    CONF_BATTERY_MIN_SOC,
    CONF_BATTERY_MODE_DEFAULT,
    CONF_CHEAP_PRICE_THRESHOLD,
    CONF_EV_CONTROL_ENABLED,
    CONF_EV_MAX_AMPS,
    CONF_EV_MODE_DEFAULT,
    CONF_EV_SOLAR_MIN_SURPLUS_W,
    CONF_EV_SOLAR_BATTERY_THRESHOLD,
    CONF_EV_SOLAR_BATTERY_PRIORITY,
    CONF_EV_REQUIRED_HOURS,
    CONF_EV_CHARGE_UNTIL_COMPLETE,
    CONF_EV_READY_HOUR,
    CONF_EV_TARGET_SOC,
    CONF_EV_MIN_SOC,
    CONF_EV_CHARGE_SPEED_PCT_H,
    DEFAULT_EV_CHARGE_SPEED_PCT_H,
    CONF_PRICE_VAT_MULTIPLIER,
    DEFAULT_PRICE_VAT_MULTIPLIER,
    CONF_SOLAR_CHARGE_PRIORITY_SOC,
    DEFAULT_SOLAR_CHARGE_PRIORITY_SOC,
    CONF_SOLAR_BIAS_HISTORY,
    SOLAR_BIAS_MIN_DAYS,
    SOLAR_BIAS_MIN_FACTOR,
    SOLAR_BIAS_MAX_FACTOR,
    LOAD_SMOOTH_SECONDS,
    DERIVED_LOAD_MAX_W,
    CONF_EV_WINDOW_START,
    CONF_EV_WINDOW_END,
    CONF_EXPENSIVE_PRICE_THRESHOLD,
    CONF_INVERT_BATTERY_POWER_SIGN,
    CONF_INVERT_GRID_POWER_SIGN,
    CONF_SHADOW_MODE,
    CONF_STALE_SECONDS,
    DEFAULT_ALLOW_GRID_CHARGE,
    DEFAULT_ALLOW_NEGATIVE_EXPORT,
    DEFAULT_AUTOMATION_ENABLED,
    BATTERY_NEAR_FULL_MARGIN_PCT,
    BATTERY_FULL_RELEASE_MARGIN_PCT,
    DEFAULT_BATTERY_MAX_SOC,
    DEFAULT_BATTERY_CARE_MAX_SOC,
    DEFAULT_BATTERY_CAPACITY_KWH,
    LEARNING_WINDOW_DAYS,
    SEASONAL_LEARNING_WINDOW_DAYS,
    LEARNING_MIN_DAYS,
    LEARNING_RESERVE_HOURS,
    LEARNING_RESERVE_MAX_PCT,
    LEARNING_REBUILD_SECONDS,
    CONF_BATTERY_OVERRIDE_PERSIST,
    CONF_EV_OVERRIDE_PERSIST,
    CONF_PAUSE_UNTIL_PERSIST,
    VALUE_MAX_TICK_SECONDS,
    DEFAULT_BATTERY_MIN_SOC,
    DEFAULT_CHEAP_PRICE_THRESHOLD,
    DEFAULT_EV_MAX_AMPS,
    DEFAULT_EV_SOLAR_MIN_SURPLUS_W,
    DEFAULT_EV_REQUIRED_HOURS,
    DEFAULT_EV_SOC_ENTITY,
    EV_SURPLUS_AVERAGE_SECONDS,
    DEFAULT_EXPENSIVE_PRICE_THRESHOLD,
    DEFAULT_INVERT_BATTERY_POWER_SIGN,
    DEFAULT_INVERT_GRID_POWER_SIGN,
    DEFAULT_NAME,
    DEFAULT_STALE_SECONDS,
    DOMAIN,
    INTEGRATION_VERSION,
    EV_MODE_SOLAR_ONLY,
    EV_MODE_FULL_SPEED,
    EV_MODE_SCHEDULED,
    EV_MODE_SCHEDULED_CHEAPEST,
    EV_MODES,
    BATTERY_MODES,
    BATTERY_OVERRIDE_AUTO,
    BATTERY_OVERRIDE_OPTIONS,
    EV_OVERRIDE_AUTO,
    EV_OVERRIDE_OPTIONS,
    CONF_OVERRIDE_MINUTES,
    DEFAULT_OVERRIDE_MINUTES,
    OVERRIDE_MIN_MINUTES,
    OVERRIDE_MAX_MINUTES,
    CONF_MASTER_LOCK_ENABLED,
    INVERTER_WRITE_COOLDOWN_SECONDS,
    BATTERY_MODE_DWELL_SECONDS,
    DEFAULT_EXPORT_LIMIT_W,
    EV_WRITE_COOLDOWN_SECONDS,
    EV_CIRCUIT_LIMIT_REFRESH_SECONDS,
    EV_SUPPORT_BACKOFF_HOLD_SECONDS,
    EV_SUPPORT_GRID_IMPORT_W,
    EV_SUPPORT_BATTERY_DRAW_W,
    EV_SOLAR_STOP_DEFICIT_SECONDS,
    EV_SOLAR_RESTART_SURPLUS_SECONDS,
    EV_SOLAR_GRID_BUDGET_KWH,
    EV_ACTIVE_HOLD_SECONDS,
    EV_CURRENT_DEADBAND_A,
    EV_CURRENT_RETUNE_SECONDS,
    PLAN_REPLAN_INTERVAL_SECONDS,
    PLAN_SOC_DEVIATION_PCT,
    AVOIDABLE_IMPORT_WATCHDOG_BATTERY_IDLE_W,
    AVOIDABLE_IMPORT_WATCHDOG_GRID_W,
    AVOIDABLE_IMPORT_WATCHDOG_HOLD_SECONDS,
    AVOIDABLE_IMPORT_WATCHDOG_SECONDS,
    AVOIDABLE_IMPORT_WATCHDOG_SOC_TOLERANCE_PCT,
    SELF_CONSUMPTION_WATCHDOG_SECONDS,
    SELF_CONSUMPTION_WATCHDOG_SURPLUS_W,
    MASTER_LOCK_BACKOFF_SECONDS,
    UPDATE_INTERVAL,
    TELEMETRY_INTERVAL_SECONDS,
    BATTERY_MODEL_INTERVAL_SECONDS,
    EV_SESSION_PERSIST_INTERVAL_SECONDS,
    EV_SINGLE_PHASE_OBSERVED_CEILING_W,
    TICK_DURATION_WARNING_MS,
)
from .battery_model import (
    BatteryModelState,
    effective_capacity_kwh,
    effective_discharge_rate_kwh,
    effective_grid_rate_kwh,
    effective_pv_charge_rate_kwh,
    observe_capacity,
    observe_discharge_rate,
    observe_grid_rate,
    observe_pv_charge_rate,
)
from .control import EaseeController, KlatremisController
from .deye_contract import floor_sell_safe, force_discharge_register_open
from .ev_session import EvPhaseCapability, EvSessionContext
from .ev_schedule import energy_schedule
from .execution import ExecutionResult, capture_execution
from .ev_recovery import (
    MINIMUM_RECOVERY_PERSIST_STEP_KWH,
    EvMinimumRecovery,
    advance_minimum_recovery,
)
from .telemetry import TelemetryMixin
from .trace import DecisionTraceBuffer
from .safety import write_allowed
from .mapping import build_entity_mapping
from .models import (
    BatteryPlan,
    Capabilities,
    ControlPlan,
    EntityMapping,
    EvPlan,
    PlanTask,
    SiteState,
    SlotPlan,
    SolarSlot,
)
from .horizon import (
    current_price_slot,
    hourly_utc_instants,
    unique_utc_instants,
    utc_instant,
)
from .learning import (
    build_load_profile,
    forecast_load_w,
    solar_bias_factor,
)
from .models import LoadProfile
from .planning_engine import PlanningEngine, PlanningRequest
from .decision_ledger import DecisionLedger, build_decision_record
from .optimizer import (
    build_scenario_plan,
    score_realized_interval,
    score_schedule,
)
from .runtime import ActuatorRuntime, BackgroundWork, CadenceGate, TickContext, TickMetrics
from .settings import WattsonConfig
from .snapshot import SnapshotBuilder
from .ev_actuation import runtime_field
from .accounting import AccountingState
from .commands import CommandActions, CommandFailure
from .decision_archive import DecisionArchive
from .load_validation import LoadValidation
from .reserve import expensive_peak, resolve_reserve
from .deye_compiler import compile_battery_plan
from .observations import power_factor, raw_load_includes_ev
from .planner import (
    MORNING_BRIDGE_LIVE_UPLIFT_MAX_W,
    NEGATIVE_IMPORT_ABSORB_THRESHOLD,
    RESERVE_HOLD_MARGIN,
    RESERVE_HOLD_MIN_VALUE_KR,
    SELL_SAFE_CHARGE_A,
    apply_mode_dwell,
    battery_rate_kwh,
    load_forecast_w,
    execute_slot,
    mode_dwell_exempt,
    apply_cold_guard,
    apply_ev_battery_protect,
    apply_sell_throttle,
    preserve_routine_discharge_commitments,
    near_full_buffer_active,
    SCHEDULE_GRID_CHARGE_RATE_KWH,
    peak_reserve_pct,
    solar_aware_reserve_pct,
    build_override_battery_plan,
    build_override_ev_plan,
    effective_solar_surplus_w,
    ev_current_within_deadband,
    ev_covers_dips_from_battery,
    ev_curtailment_soak_gate,
    ev_drawing_real_power,
    ev_soak_next_amps,
    ev_runtime_state,
    projected_ev_load_by_start,
    profile_for,
    should_prioritize_ev_solar,
    tou_setpoint,
)

_LOGGER = logging.getLogger(__name__)


def _live_reserve_step_counterfactual(
    tasks: tuple[PlanTask, ...] | list[PlanTask],
    *,
    now: datetime,
    current_price: float,
    hold_margin: float,
    step_kwh: float,
    available_above_base_kwh: float = 0.0,
    protected_reserve_kwh: float = 0.0,
    estimated_starts: set[datetime] | None = None,
) -> tuple[bool, float, datetime | None, float | None]:
    """Value one native SOC step from raw future deficits, not reserve output."""
    obligations: list[tuple[float, float, datetime, float]] = []
    estimated_starts = estimated_starts or set()
    for task in tasks:
        if task.start <= now or task.start in estimated_starts:
            continue
        premium = float(task.total_import_price) - float(current_price)
        if premium <= hold_margin + 1e-9:
            continue
        house_load_kwh = max(
            0.0,
            float(task.load_estimate_kwh or 0.0)
            - float(task.ev_load_estimate_kwh or 0.0),
        )
        deficit_kwh = max(
            0.0,
            house_load_kwh - float(task.pv_estimate_kwh or 0.0),
        )
        if deficit_kwh > 0.01:
            obligations.append((premium, deficit_kwh, task.start, task.total_import_price))
    # A valuable future deficit is not enough reason to hold this step when
    # the measured pack already contains that reserve plus the step.  This is
    # intentionally independent of the planner's action label: it compares
    # the physical energy alternatives the watchdog can actually choose.
    spare = max(0.0, float(available_above_base_kwh) - float(protected_reserve_kwh))
    if spare + 1e-9 >= float(step_kwh):
        return False, 0.0, None, None
    remaining = max(0.0, float(step_kwh) - spare)
    value_kr = 0.0
    selected_at = None
    selected_price = None
    for premium, deficit_kwh, destination_at, destination_price in sorted(
        obligations,
        key=lambda item: (-item[0], item[2]),
    ):
        allocated = min(remaining, deficit_kwh)
        if allocated <= 0.0:
            continue
        value_kr += allocated * premium
        remaining -= allocated
        if selected_at is None or destination_at < selected_at:
            selected_at = destination_at
            selected_price = destination_price
        if remaining <= 0.01:
            break
    return (
        value_kr + 1e-9 >= RESERVE_HOLD_MIN_VALUE_KR,
        value_kr,
        selected_at,
        selected_price,
    )


def _canonical_load_forecast(
    profile: LoadProfile | None,
    instants: tuple[datetime, ...],
    *,
    outdoor_temperature_c: float | None,
    outdoor_temperature_by_start_c: dict[datetime, float] | None = None,
    conservative: bool,
    quarter_hour: bool = False,
) -> dict[str, float] | None:
    """Build a UTC-keyed forecast while evaluating learned buckets locally."""
    if profile is None:
        return None
    return {
        instant.isoformat(): forecast_load_w(
            profile,
            dt_util.as_local(instant),
            outdoor_temperature_c=(outdoor_temperature_by_start_c or {}).get(
                utc_instant(instant).replace(minute=0, second=0, microsecond=0), outdoor_temperature_c
            ),
            conservative=conservative,
            quarter_hour=quarter_hour,
        )
        for instant in instants
    }


def _ev_solar_effective_battery_threshold(
    *, priority_enabled: bool, user_threshold: float, negative_price_active: bool
) -> float:
    """Threshold passed to EV solar charging; the UI number owns this gate."""
    # Negative price blocks export, so let the EV soak surplus that would
    # otherwise be curtailed even below the normal house-battery threshold.
    if negative_price_active:
        return 0.0
    if not priority_enabled:
        return 0.0
    return max(0.0, float(user_threshold))


def _rolling_replan_reason(
    *,
    pending_reason: str | None,
    plan_missing: bool,
    slot_missing: bool,
    config_changed: bool,
    horizon_grew: bool,
    forecast_changed: bool,
    previous_ev_connected: bool | None,
    ev_connected: bool,
    soc_deviation_pct: float | None,
    interval_elapsed: bool,
    soc_deviation_threshold_pct: float = PLAN_SOC_DEVIATION_PCT,
) -> str | None:
    """Choose one stable, auditable reason for rebuilding the rolling plan."""
    if pending_reason:
        return pending_reason
    if plan_missing:
        return "plan_missing"
    if slot_missing:
        return "slot_expired"
    if config_changed:
        return "configuration_changed"
    if horizon_grew:
        return "price_horizon_changed"
    if forecast_changed:
        return "solar_forecast_changed"
    if previous_ev_connected is not None and previous_ev_connected != ev_connected:
        return "ev_connected" if ev_connected else "ev_disconnected"
    if (
        soc_deviation_pct is not None
        and abs(soc_deviation_pct) >= max(0.5, soc_deviation_threshold_pct)
    ):
        return f"soc_deviation:{soc_deviation_pct:+.1f}pp"
    if interval_elapsed:
        return "rolling_15m"
    return None


LIVE_LOAD_UPLIFT_WINDOW_SECONDS = 20 * 60
LIVE_LOAD_UPLIFT_MIN_SPAN_SECONDS = 5 * 60
LIVE_LOAD_UPLIFT_STEP_W = 250.0
LIVE_LOAD_UPLIFT_FULL_HOURS = 2.0
LIVE_LOAD_UPLIFT_END_HOURS = 6.0
DISCHARGE_BUDGET_IMPORT_SECONDS = 30
DISCHARGE_BUDGET_STEP_SECONDS = 5 * 60
DISCHARGE_BUDGET_NATIVE_STEP_PCT = 5.0
EV_COMPLETE_STABLE_SECONDS = 2 * 60


def _sustained_load_uplift(
    samples: list[tuple[datetime, float]],
    *,
    now: datetime,
    measured_house_load_w: float,
    p90_house_load_w: float,
) -> tuple[list[tuple[datetime, float]], float]:
    """Track a sustained positive P90 miss without reacting to short spikes."""
    cutoff = now - timedelta(seconds=LIVE_LOAD_UPLIFT_WINDOW_SECONDS)
    retained = [(at, error) for at, error in samples if at >= cutoff]
    retained.append((now, max(0.0, measured_house_load_w - p90_house_load_w)))
    if (
        len(retained) < 3
        or (retained[-1][0] - retained[0][0]).total_seconds()
        < LIVE_LOAD_UPLIFT_MIN_SPAN_SECONDS
    ):
        return retained, 0.0
    errors = sorted(error for _at, error in retained)
    middle = len(errors) // 2
    median = (
        errors[middle]
        if len(errors) % 2
        else (errors[middle - 1] + errors[middle]) / 2.0
    )
    uplift = (
        int(max(0.0, median) // LIVE_LOAD_UPLIFT_STEP_W)
        * LIVE_LOAD_UPLIFT_STEP_W
    )
    return retained, min(MORNING_BRIDGE_LIVE_UPLIFT_MAX_W, uplift)


def _sustained_morning_load_uplift(
    samples: list[tuple[datetime, float]],
    *,
    now: datetime,
    local_hour: int,
    measured_house_load_w: float,
    p90_house_load_w: float,
) -> tuple[list[tuple[datetime, float]], float]:
    """Compatibility wrapper for simulations written before v0.27.2."""
    if not 0 <= local_hour < 9:
        return [], 0.0
    return _sustained_load_uplift(
        samples,
        now=now,
        measured_house_load_w=measured_house_load_w,
        p90_house_load_w=p90_house_load_w,
    )


def _apply_live_load_uplift(
    forecast: dict[str, float] | None,
    instants: tuple[datetime, ...],
    *,
    now: datetime,
    uplift_w: float,
    strength: float,
) -> dict[str, float] | None:
    """Apply a decaying sustained-load correction to a canonical forecast."""
    if forecast is None or uplift_w <= 0.0 or strength <= 0.0:
        return forecast
    corrected = dict(forecast)
    for instant in instants:
        hours = max(0.0, (instant - now).total_seconds() / 3600.0)
        if hours <= LIVE_LOAD_UPLIFT_FULL_HOURS:
            factor = 1.0
        elif hours >= LIVE_LOAD_UPLIFT_END_HOURS:
            factor = 0.0
        else:
            factor = (
                LIVE_LOAD_UPLIFT_END_HOURS - hours
            ) / (
                LIVE_LOAD_UPLIFT_END_HOURS - LIVE_LOAD_UPLIFT_FULL_HOURS
            )
        if factor <= 0.0:
            continue
        key = instant.isoformat()
        corrected[key] = max(
            0.0,
            float(corrected.get(key, 0.0))
            + uplift_w * strength * factor,
        )
    return corrected


def _price_horizon_changed(
    previous: tuple[Any, ...] | None,
    current: tuple[Any, ...],
) -> bool:
    """Return whether the semantic price horizon changed.

    The committed plan is intentionally capped at 24 hours while price ingestion
    may expose 48 hours.  Comparing their end timestamps made every coordinator
    tick look like a newly-grown horizon.  The normalized price fingerprint is
    the complete contract: identical tuples must never trigger a replan.
    """
    if previous is None:
        return False
    if previous == current:
        return False

    previous_by_start = {row[0]: row[1:] for row in previous}
    current_by_start = {row[0]: row[1:] for row in current}
    common = previous_by_start.keys() & current_by_start.keys()
    if any(previous_by_start[start] != current_by_start[start] for start in common):
        return True

    # Removing elapsed prefix slots at an hour boundary is normal horizon
    # progression, not a price update. A genuinely new future slot still grows
    # the horizon and must trigger an immediate replan.
    return any(start not in previous_by_start for start in current_by_start)


def _ev_solar_session_action(
    *,
    base_wants_charge: bool,
    physically_charging: bool,
    deficit_elapsed_seconds: float | None,
    surplus_elapsed_seconds: float | None,
    grid_budget_exhausted: bool,
) -> str:
    """Solar-only session hysteresis: fast current reductions, slow start/stop."""
    if grid_budget_exhausted:
        return "pause"
    if physically_charging:
        if base_wants_charge:
            return "resume"
        if (
            deficit_elapsed_seconds is None
            or deficit_elapsed_seconds < EV_SOLAR_STOP_DEFICIT_SECONDS
        ):
            return "hold"
        return "pause"
    if not base_wants_charge:
        return "pause"
    if (
        surplus_elapsed_seconds is not None
        and surplus_elapsed_seconds >= EV_SOLAR_RESTART_SURPLUS_SECONDS
    ):
        return "resume"
    return "wait"


def _conservative_current_solar_w(state: SiteState) -> float:
    """Bias-corrected P10 power for the current hour, with a safe fallback."""
    now = state.timestamp
    for slot in state.solar_slots:
        if slot.start.timestamp() <= now.timestamp() < slot.start.timestamp() + 3600:
            estimate = (
                slot.pv_estimate10_kwh
                if slot.pv_estimate10_kwh is not None
                else slot.pv_estimate_kwh * 0.6
            )
            return max(0.0, estimate * 1000.0)
    return 0.0


def _ev_offer_is_lower(
    old_amps: int | None,
    old_currents: tuple[int, int, int] | None,
    new_amps: int | None,
    new_currents: tuple[int, int, int] | None,
) -> bool:
    """Compare total offered phase-current for asymmetric EV retuning."""
    old_offer = sum(old_currents) if old_currents is not None else old_amps
    new_offer = sum(new_currents) if new_currents is not None else new_amps
    return old_offer is not None and new_offer is not None and new_offer < old_offer


def _controlled_ev_surplus(
    averaged_surplus_w: float,
    instantaneous_surplus_w: float,
    support_elapsed_seconds: float | None,
) -> tuple[float, bool]:
    """Slow upward signal, fast downward signal after persistent support."""
    backoff = bool(
        support_elapsed_seconds is not None
        and support_elapsed_seconds >= EV_SUPPORT_BACKOFF_HOLD_SECONDS
    )
    return (
        min(averaged_surplus_w, instantaneous_surplus_w) if backoff else averaged_surplus_w,
        backoff,
    )


def _ev_staleness_blocks_control(
    stale_entities: list[str],
    mapping: EntityMapping | None,
    *,
    easee_status: str,
    ev_plan: EvPlan,
) -> bool:
    """Block stale power telemetry except for a safe waiting-state bootstrap.

    Easee status and phase entities commonly keep the same HA timestamp for an
    entire session.  Its power entity also stays unchanged at 0 kW while paused,
    which used to deadlock resume: stale power blocked the write that would make
    power non-zero and fresh again.  A connected waiting charger may therefore
    receive a minimum-current resume offer; active-session regulation still
    requires fresh power telemetry.
    """
    power_stale = bool(
        mapping
        and mapping.easee_power_entity
        and mapping.easee_power_entity in stale_entities
    )
    if not power_stale:
        return False
    if ev_plan.desired_action == "pause" or ev_plan.desired_enabled is False:
        return False
    has_offer = bool(
        ev_plan.desired_amps is not None
        and ev_plan.desired_amps >= EV_STALE_POWER_BOOTSTRAP_A
        and ev_plan.desired_circuit_currents is not None
        and any(current >= EV_STALE_POWER_BOOTSTRAP_A for current in ev_plan.desired_circuit_currents)
    )
    bootstrap_allowed = bool(
        (easee_status in EV_WAITING_TO_START_STATUSES or (
            easee_status == "charging" and ev_plan.mode != EV_MODE_SOLAR_ONLY and not ev_plan.solar_opportunity))
        and ev_plan.desired_enabled is True
        and ev_plan.desired_action == "resume"
        and has_offer
    )
    return not bootstrap_allowed


def _ev_stale_power_bootstrap_plan(ev_plan: EvPlan) -> EvPlan:
    """Clamp a stale-power resume to Easee's minimum current offer."""
    if (ev_plan.desired_action != "resume" or ev_plan.desired_enabled is not True
            or ev_plan.desired_circuit_currents is None):
        return ev_plan
    currents = tuple(
        EV_STALE_POWER_BOOTSTRAP_A if current > 0 else 0
        for current in ev_plan.desired_circuit_currents
    )
    return replace(
        ev_plan,
        desired_amps=EV_STALE_POWER_BOOTSTRAP_A,
        desired_circuit_currents=currents,
    )


def _clamp_battery_min_soc(value: float, max_soc: float) -> float:
    return max(0.0, min(float(value), float(max_soc) - 1.0))


def _clamp_battery_max_soc(value: float, min_soc: float) -> float:
    return min(100.0, max(float(value), float(min_soc) + 1.0))


def _clamp_ev_min_soc(value: float, target_soc: float) -> float:
    return max(0.0, min(float(value), float(target_soc)))


def _clamp_ev_target_soc(value: float, min_soc: float) -> float:
    return min(100.0, max(float(value), float(min_soc)))


def _manual_overflow_export_allowed(
    state: SiteState,
    *,
    export_value: float | None,
    max_soc_pct: float,
    min_overflow_w: float = 150.0,
) -> bool:
    """Allow a manual charge override to export only true, measured overflow."""
    measured_overflow_w = max(
        state.grid_export_power_w,
        state.pv_power_w - state.load_power_w,
    )
    return bool(
        export_value is not None
        and export_value > 0.0
        and state.battery_soc_pct >= max_soc_pct - BATTERY_NEAR_FULL_MARGIN_PCT
        and measured_overflow_w >= min_overflow_w
    )


def _build_guarded_manual_battery_plan(
    action: str,
    *,
    export_limit_default_w: float | None,
    charge_current_a: float,
    discharge_current_a: float,
    allow_overflow_export: bool,
    battery_temperature_c: float | None,
) -> BatteryPlan | None:
    """Build the final manual plan with firmware and cell-safety guards applied."""
    forced = build_override_battery_plan(
        action,
        export_limit_default_w=export_limit_default_w,
        default_charge_current_a=charge_current_a,
        default_discharge_current_a=discharge_current_a,
        export_pays=allow_overflow_export,
    )
    if forced is None:
        return None
    forced = floor_sell_safe(forced)
    return apply_cold_guard(
        forced,
        battery_temperature_c,
        min_charge_temp_c=BATTERY_MIN_CHARGE_TEMP_C,
    )


def _control_safe_reasons(
    state: SiteState,
    *,
    automation_enabled: bool,
    pause_until: datetime | None,
    now: datetime,
) -> list[str]:
    """Global Deye safety blockers; Easee faults stay in the EV fault domain."""
    reasons: list[str] = []
    if state.missing_entities:
        reasons.append("Missing required entities")
    if state.stale_required_entities:
        reasons.append("Stale required entities")
    reasons.extend(issue for issue in state.issues if issue not in state.ev_issues)
    if not automation_enabled:
        reasons.append("Automation disabled")
    if pause_until is not None and now < pause_until:
        reasons.append(f"Paused until {pause_until.isoformat()}")
    return reasons


class WattsonCoordinator(SiteSupervisionMixin, TelemetryMixin, DataUpdateCoordinator[ControlPlan]):
    @property
    def background(self) -> BackgroundWork:
        if "_background_work" not in self.__dict__:
            self.__dict__["_background_work"] = BackgroundWork()
        return self.__dict__["_background_work"]

    async def _async_evaluate_plan(self, request: PlanningRequest):
        return await asyncio.wait_for(
            self.hass.async_add_executor_job(self._planning_engine.evaluate, request), 120)

    async def _async_evaluate_price_preview(self, request: PlanningRequest):
        return await asyncio.wait_for(
            self.hass.async_add_executor_job(self._planning_engine.preview, request), 90)

    async def async_shutdown(self, _event=None) -> None:
        if getattr(self, "_shutting_down", False):
            return
        self._shutting_down = True
        self._klatremis.commands.invalidate()
        self._easee.commands.invalidate()
        await self._actuator_runtime.close()
        await self.background.finish("decision_archive", 15)
        await self.background.close()
        operations = (
            self.async_save_ev_state(),
            self._accounting_store.async_save(self.accounting.as_dict()),
            self._decision_ledger_store.async_save(self._decision_ledger.as_dict()),
            self._decision_archive.flush(),
            self._async_save_site_supervision(),
            self._forecast_shadow_store.async_save(self._snapshot_builder.forecast_shadow.rows),
            self._load_validation_store.async_save(self._load_validation.as_list()),
        )
        results = await asyncio.gather(*(asyncio.wait_for(operation, 15) for operation in operations),
                                       return_exceptions=True)
        for name, result in zip(("ev", "accounting", "decision_ledger", "replay_archive", "supervision",
                                 "price_forecast_shadow", "load_validation"), results):
            if isinstance(result, Exception):
                _LOGGER.error("Wattson could not flush %s on shutdown: %s", name, result)

    _last_ev_fp = runtime_field("last_fp")
    _last_ev_amps = runtime_field("last_amps")
    _last_ev_currents = runtime_field("last_currents")
    _last_ev_current_change_at = runtime_field("current_changed_at")
    _last_ev_circuit_refresh_at = runtime_field("circuit_refreshed_at")
    _last_ev_write_at = runtime_field("written_at")
    _ev_start_wait_since = runtime_field("start_wait_since")
    _last_ev_start_recovery_at = runtime_field("start_retried_at")
    _ev_start_recovery_attempts = runtime_field("start_attempts", 0)
    _ev_start_status = runtime_field("start_status", "idle")
    _ev_stop_wait_since = runtime_field("stop_wait_since")
    _last_ev_stop_recovery_at = runtime_field("stop_retried_at")
    _ev_stop_recovery_attempts = runtime_field("stop_attempts", 0)
    _last_ev_offer_repair_at = runtime_field("offer_repaired_at")
    _ev_offer_repair_attempts = runtime_field("offer_attempts", 0)
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=UPDATE_INTERVAL)
        self.hass = hass
        self.config_entry = entry
        self.settings = WattsonConfig.from_entry(entry)
        self._snapshot_builder = SnapshotBuilder(hass)
        self._planning_engine = PlanningEngine()
        self._cadence = CadenceGate()
        self._tick_metrics = TickMetrics()
        self._execution_results: dict[str, ExecutionResult] = {}
        self._actuator_runtime = ActuatorRuntime(capture_execution)
        self._decision_traces = DecisionTraceBuffer()
        self.site_state: SiteState | None = None
        self.control_plan: ControlPlan | None = None
        self.mapping: EntityMapping | None = None
        self.capabilities: Capabilities | None = None
        self.last_actions: list[str] = []
        self.pause_until: datetime | None = None
        # Phase E: timed manual override. Persisted WITH its expiry so a restart
        # mid-window resumes the user's explicit instruction; the expiry stamp
        # still guarantees it can never silently outlive its window.
        self.battery_override: str = BATTERY_OVERRIDE_AUTO
        self.battery_override_until: datetime | None = None
        self.ev_override: str = EV_OVERRIDE_AUTO
        self.ev_override_until: datetime | None = None
        self._restore_override_state(entry)
        self.override_minutes = self.settings.override_minutes
        self.shadow_mode = self.settings.shadow_mode
        self.automation_enabled = self.settings.automation_enabled
        self.battery_control_enabled = self.settings.battery_control_enabled
        self.ev_control_enabled = self.settings.ev_control_enabled
        self.ev_mode = self.settings.ev_mode
        self.battery_mode = self.settings.battery_mode
        self._klatremis = KlatremisController(hass)
        self._easee = EaseeController(hass)
        # EV writes are not idempotent, so they are still gated on the plan
        # changing. The battery plan is re-asserted continuously (idempotent).
        # _last_ev_fp holds the STRUCTURAL EV state (mode/enabled/phase/action);
        # the charging current is gated separately by a deadband so small solar
        # wiggles don't make the charger renegotiate.
        self._last_ev_fp: tuple[Any, ...] | None = None
        self._last_ev_amps: int | None = None
        self._last_ev_currents: tuple[int, int, int] | None = None
        self._last_ev_current_change_at: datetime | None = None
        self._last_ev_circuit_refresh_at: datetime | None = None
        self._ev_control_blocked_reason: str | None = None
        self._ev_supervision_status: dict[str, Any] = {"state": "pending", "checks": 0}
        self._ev_charger_disabled_alert_at: datetime | None = None
        self._ev_start_wait_since: datetime | None = None
        self._last_ev_start_recovery_at: datetime | None = None
        self._last_ev_offer_repair_at: datetime | None = None
        self._ev_offer_repair_attempts = 0
        self._ev_start_recovery_attempts: int = 0
        self._ev_start_status: str = "idle"
        self._last_ev_transport_reload_at: datetime | None = None
        self._ev_transport_reload_grace_until: datetime | None = None
        self._ev_transport_reload_count: int = 0
        self._ev_transport_recovery_status: str = "idle"
        self._ev_phase_transition_state: str = "idle"
        self._ev_phase_transition_started_at: datetime | None = None
        self._ev_phase_transition_pause_at: datetime | None = None
        self._ev_phase_transition_failures: int = 0
        self._ev_phase_transition_cooldown_until: datetime | None = None
        self._ev_single_phase_session_locked: bool = False
        self._ev_phase_session_last_kwh: float | None = None
        self._ev_session = EvSessionContext()
        self._ev_applied_vehicle_profile = self.ev_vehicle_profile
        self._ev_applied_energy_request_kwh = self.ev_energy_request_kwh
        # Phase E part 2: per-device write cooldowns + master-controller lock.
        self._last_battery_write_at: datetime | None = None
        self._last_ev_write_at: datetime | None = None
        # Anti-hunt: the last APPLIED battery inverter-mode tuple + when it changed,
        # plus the strategy label that produced it (so the sensor stays coherent
        # while a rapid flip is held). See planner.apply_mode_dwell.
        self._battery_mode_applied: tuple[Any, ...] | None = None
        self._battery_mode_at: datetime | None = None
        self._battery_mode_strategy: str | None = None
        # Fase A plan engine: the committed day plan + its rebuild fingerprint.
        self._day_plan = None
        self._day_plan_fp: tuple[Any, ...] | None = None
        self._last_replan_at: datetime | None = None
        self._last_replan_reason: str = "startup"
        self._pending_replan_reason: str | None = None
        self._last_solar_forecast_fp: tuple[Any, ...] | None = None
        self._last_price_horizon_fp: tuple[Any, ...] | None = None
        self._last_ev_connected: bool | None = None
        self.replan_count_today: int = 0
        self._replan_count_day = None
        self._battery_contended_until: datetime | None = None
        self.battery_contended = False
        self.contended_entities: list[str] = []
        self.master_lock_enabled = self.settings.master_lock_enabled
        self._default_export_limit_w: float | None = None
        self._ev_solar_surplus_since: datetime | None = None
        self._ev_solar_deficit_since: datetime | None = None
        self._ev_solar_grid_budget_hour: datetime | None = None
        self._ev_solar_grid_budget_kwh: float = 0.0
        self._ev_solar_grid_budget_last_tick: datetime | None = None
        self._self_consumption_watchdog_since: datetime | None = None
        self._self_consumption_watchdog_active: bool = False
        self._avoidable_import_watchdog_since: datetime | None = None
        self._avoidable_import_watchdog_active_until: datetime | None = None
        self._avoidable_import_watchdog_active: bool = False
        self._avoidable_import_watchdog_reason: str = "inactive"
        self._avoidable_import_watchdog_counterfactual_value_kr: float = 0.0
        self._avoidable_import_watchdog_destination_at: datetime | None = None
        self._battery_feedback_since: datetime | None = None
        self.battery_feedback: dict[str, Any] = {"state": "pending", "problem": False}
        self._battery_goal_alert_key: tuple | None = None
        # Keeps EV-solar priority engaged through brief charger dips so the battery
        # strategy doesn't flip (and churn the inverter settings) every few seconds.
        self._ev_active_until: datetime | None = None
        # Sticky hysteresis for the EV-solar near-full buffer: once the pack is
        # near-full we OPEN discharge + sell the surplus, which lets it drain a few %
        # below the engage point — so we hold that state until SOC falls past the
        # (deeper) release band, instead of flapping the registers at the boundary.
        self._ev_full_buffer_active: bool = False
        # EV curtailment-soak (v0.24.41): hill-climb state for using the car as a dump-load
        # for solar the inverter curtails at negative export + full battery. Volatile by
        # design (re-derives within a couple of minutes; a restart just re-starts at 6 A).
        self._ev_curtailment_soak_active: bool = False
        self._ev_soak_amps: int = EV_SOAK_START_A
        self._ev_soak_last_step_at: datetime | None = None
        self._ev_soak_import_since: datetime | None = None
        # S2: sticky sell-ceiling for the reactive path — latch the full-battery sell
        # flag on at >=max_soc, release only below max_soc-NEAR_FULL, so the overnight
        # 99<->100 SOC tick doesn't flap the solar_sell switch.
        self._sell_ceiling_active: bool = False
        self._surplus_samples: list[tuple[datetime, float]] = []
        self._ev_support_since: datetime | None = None
        self._ev_support_backoff_active: bool = False
        self._physical_writes_day = None
        self.load_profile: LoadProfile | None = None
        self._profile_built_at: datetime | None = None
        self._telemetry_init(entry)
        self.ev_window_start = self.settings.ev_window_start
        self.ev_window_end = self.settings.ev_window_end
        self.ev_ready_hour = self.settings.ev_ready_hour
        self.ev_target_soc = self.settings.ev_target_soc
        self.ev_min_soc = self.settings.ev_min_soc
        self.ev_charge_until_complete = self.settings.ev_charge_until_complete
        self.ev_solar_battery_priority = self.settings.ev_solar_battery_priority
        self.ev_solar_battery_threshold = self.settings.ev_solar_battery_threshold
        self._ev_minimum_recovery_store = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.ev_minimum_recovery"
        )
        self._battery_model_store = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.battery_model"
        )
        self._ev_session_store = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.ev_session"
        )
        self._site_supervision_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.site_supervision")
        self._accounting_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.accounting")
        self._forecast_shadow_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.price_forecast_shadow")
        self._load_validation_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.load_validation")
        self._load_validation = LoadValidation()
        self._decision_ledger_store = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.decision_ledger"
        )
        self._decision_ledger = DecisionLedger()
        self._decision_archive = DecisionArchive(
            lambda day: Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.replay.{day}"))
        self._optimizer_selected_engine = "incumbent"
        self._optimizer_candidate_source: str | None = None
        self._optimizer_active_score = None
        self._optimizer_candidate_score = None
        self._optimizer_interval: dict[str, Any] | None = None
        self._forecast_preview = None
        self._battery_model = BatteryModelState()
        self._battery_model_last_tick: datetime | None = None
        self._battery_model_capacity_day = None
        self._battery_model_grid_hours = 0.0
        self._battery_model_grid_kwh = 0.0
        self._battery_model_pv_hours = 0.0
        self._battery_model_pv_kwh = 0.0
        self._battery_model_discharge_hours = 0.0
        self._battery_model_discharge_kwh = 0.0
        self._discharge_budget_slot_start: datetime | None = None
        self._discharge_budget_floor_pct: float | None = None
        self._discharge_budget_import_since: datetime | None = None
        self._discharge_budget_last_step_at: datetime | None = None
        self._ev_completed_since: datetime | None = None
        self._ev_completed_session_kwh: float | None = None
        self._ev_minimum_recovery: EvMinimumRecovery | None = None
        self._ev_minimum_recovery_last_saved_kwh = 0.0
        self._load_samples: list[tuple[datetime, float]] = []
        self._live_load_error_samples: list[tuple[datetime, float]] = []
        self._live_load_uplift_w: float = 0.0
        # Compatibility attributes retained for existing diagnostics consumers.
        self._morning_load_error_samples: list[tuple[datetime, float]] = []
        self._morning_load_uplift_w: float = 0.0
        self._repairs_state: dict[str, list] = {}
        # #6 heartbeat: the last successful tick + the gap before it, so a stall or
        # restart leaves a visible trace on site_status (a big gap in history). The
        # coordinator can't alarm on its OWN freeze, but the gap is recorded the tick
        # AFTER recovery, and DataUpdateCoordinator marks entities unavailable on a
        # failing update. Volatile by design (a restart is exactly what it surfaces).
        self._last_tick_at: datetime | None = None
        self._prev_tick_gap_s: float = 0.0
        # ---- #4 restart-audit: state below _restore_override_state is INTENTIONALLY
        # volatile (re-derives within seconds/minutes, so persisting it adds risk for
        # no gain): EV sticky holds (_ev_active_until and solar session timers), the
        # near-full + sell-ceiling hysteresis latches (_ev_full_buffer_active,
        # _sell_ceiling_active), dwell timers, contention windows, surplus/load
        # sample buffers, the anomaly-fired set + digest day (both re-cleared/re-sent
        # via the issue registry / a fresh 07:00 pass). PERSISTED state (must survive a
        # restart) lives in config-entry options, HA Store, or RestoreSensor: overrides
        # (+expiry), EV minimum recovery, savings/cycle/curtailment/grid-charge totals,
        # and the solar-bias history. ----

    async def async_startup(self) -> None:
        self.config_entry.async_on_unload(self.hass.bus.async_listen_once("homeassistant_stop", self.async_shutdown))
        await self._async_restore_site_supervision()
        try:
            self._load_validation = LoadValidation(await self._load_validation_store.async_load())
        except Exception as err:
            _LOGGER.warning("Cannot restore Wattson load validation: %s", err)
        try:
            rows = await self._forecast_shadow_store.async_load()
            if isinstance(rows, list):
                self._snapshot_builder.forecast_shadow = type(self._snapshot_builder.forecast_shadow)(rows)
        except Exception as err:
            _LOGGER.warning("Cannot restore shadow price observations: %s", err)
        try:
            self._accounting_state = AccountingState.restore(await self._accounting_store.async_load())
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson could not restore accounting ledger: %s", err)
        try:
            self._ev_session = EvSessionContext.from_storage_dict(
                await self._ev_session_store.async_load()
            )
            self._sync_ev_session_compatibility_fields()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson could not restore EV session state: %s", err)
        try:
            self._battery_model = BatteryModelState.from_dict(
                await self._battery_model_store.async_load()
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson could not restore battery model: %s", err)
        try:
            saved = await self._ev_minimum_recovery_store.async_load()
            self._ev_minimum_recovery = EvMinimumRecovery.from_storage_dict(saved)
            if self._ev_minimum_recovery is not None:
                self._ev_minimum_recovery_last_saved_kwh = (
                    self._ev_minimum_recovery.delivered_kwh
                )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson could not restore EV minimum recovery: %s", err)
        try:
            self._decision_ledger = DecisionLedger.from_dict(
                await self._decision_ledger_store.async_load()
            )
            self._decision_ledger.lifecycle.ensure_version(
                now=dt_util.utcnow(),
                version=INTEGRATION_VERSION,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson could not restore decision ledger: %s", err)
        self.background.submit("load_profile", "current", self._async_update_load_profile)

    def _apply_runtime_settings(self, settings: WattsonConfig) -> None:
        """Apply options atomically without forcing a config-entry reload."""
        self.settings = settings
        self.shadow_mode = settings.shadow_mode
        self.automation_enabled = settings.automation_enabled
        self.battery_control_enabled = settings.battery_control_enabled
        self.ev_control_enabled = settings.ev_control_enabled
        self.ev_mode = settings.ev_mode
        self.battery_mode = settings.battery_mode
        self.master_lock_enabled = settings.master_lock_enabled
        self.override_minutes = settings.override_minutes
        self.ev_window_start = settings.ev_window_start
        self.ev_window_end = settings.ev_window_end
        self.ev_ready_hour = settings.ev_ready_hour
        self.ev_target_soc = settings.ev_target_soc
        self.ev_min_soc = settings.ev_min_soc
        self.ev_charge_until_complete = settings.ev_charge_until_complete
        self.ev_solar_battery_priority = settings.ev_solar_battery_priority
        self.ev_solar_battery_threshold = settings.ev_solar_battery_threshold

    async def _async_transition_runtime_settings(self, settings: WattsonConfig) -> None:
        """Neutralize affected hardware before applying a disabling option change."""
        neutralize_battery = bool(
            (settings.shadow_mode and not self.shadow_mode)
            or (not settings.automation_enabled and self.automation_enabled)
            or (not settings.battery_control_enabled and self.battery_control_enabled)
        )
        neutralize_ev = bool(
            (settings.shadow_mode and not self.shadow_mode)
            or (not settings.automation_enabled and self.automation_enabled)
            or (not settings.ev_control_enabled and self.ev_control_enabled)
        )
        if neutralize_battery or neutralize_ev:
            await self._actuator_runtime.close()
            await self._async_neutralize_control(
                battery=neutralize_battery,
                ev=neutralize_ev,
                reason="options updated",
            )
        self._apply_runtime_settings(settings)
        self._reset_control_fingerprints()

    async def async_options_updated(self) -> None:
        settings = WattsonConfig.from_entry(self.config_entry)
        if settings != self.settings:
            await self._async_transition_runtime_settings(settings)
            self._pending_replan_reason = "options_updated"
        await self.async_request_refresh()

    def _sync_ev_session_compatibility_fields(self) -> None:
        self._ev_single_phase_session_locked = self._ev_session.single_phase_locked
        self._ev_phase_session_last_kwh = self._ev_session.last_session_kwh

    def _request_niro_soc_refresh_for_session(self, now: datetime) -> None:
        """Queue one targeted Kia refresh for a new Niro cheapest-hours session."""
        session = self._ev_session
        if (not session.connected or session.soc_refresh_requested
                or self.ev_mode != EV_MODE_SCHEDULED_CHEAPEST
                or self.ev_vehicle_profile not in {"auto", "niro"}
                or self.mapping.ev_soc_entity != DEFAULT_EV_SOC_ENTITY
                or not self.site_state or not self.site_state.easee_online):
            return
        # Set and persist the one-shot guard before the remote request starts. This
        # prevents a HA restart or repeated coordinator tick from spamming Kia.
        session.soc_refresh_requested = True
        session.dirty = True
        if not self.background.submit(
            "niro_soc_refresh", session.session_id,
            lambda: self._async_force_niro_soc_refresh(session.session_id, now),
        ):
            _LOGGER.warning("Wattson could not queue Kia SOC refresh for session %s", session.session_id)

    async def _async_force_niro_soc_refresh(self, session_id: str | None, requested_at: datetime) -> None:
        """Persist the one-shot guard, then ask only the configured Niro to refresh."""
        try:
            await self._ev_session_store.async_save(self._ev_session.to_storage_dict())
            from homeassistant.helpers import entity_registry as er

            entity = er.async_get(self.hass).async_get(DEFAULT_EV_SOC_ENTITY)
            if entity is None or entity.platform != "kia_uvo" or not entity.device_id:
                raise RuntimeError("Niro SOC entity is not registered to a Kia UVO device")
            await self.hass.services.async_call(
                "kia_uvo", "force_update", {"device_id": entity.device_id}, blocking=True,
            )
            _LOGGER.info(
                "Wattson requested one Kia SOC refresh for EV session %s at %s",
                session_id, requested_at.isoformat(),
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson Kia SOC refresh failed for session %s: %s", session_id, err)
            if self._ev_session.session_id == session_id:
                await self._async_send_ev_alert(
                    "niro_soc_refresh_failed",
                    "Wattson kunne ikke hente en frisk Niro-batteristatus ved tilslutning. "
                    "Planlagt opladning afventer stadig valide bildata; kontrollér Kia-forbindelsen.",
                )

    def _reset_ev_phase_transition_state(self) -> None:
        self._ev_phase_transition_state = "idle"
        self._ev_phase_transition_started_at = None
        self._ev_phase_transition_pause_at = None
        self._ev_phase_transition_failures = 0
        self._ev_phase_transition_cooldown_until = None

    async def _async_persist_ev_session(self, now: datetime) -> None:
        if not self._ev_session.dirty:
            return
        if not self._cadence.due(
            "ev_session_store",
            now,
            timedelta(seconds=EV_SESSION_PERSIST_INTERVAL_SECONDS),
        ):
            return
        payload = self._ev_session.to_storage_dict()
        await self._ev_session_store.async_save(payload)
        if payload == self._ev_session.to_storage_dict():
            self._ev_session.mark_persisted()

    async def async_save_ev_state(self, _event=None) -> None:
        """Flush the meter and absolute deadline before reload/shutdown."""
        try:
            await self._ev_session_store.async_save(self._ev_session.to_storage_dict())
            if self._ev_minimum_recovery is not None:
                await self._ev_minimum_recovery_store.async_save(self._ev_minimum_recovery.as_storage_dict())
            else:
                await self._ev_minimum_recovery_store.async_remove()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson could not flush EV state: %s", err)

    async def _async_update_load_profile(self) -> None:
        """Build 15-minute and hourly house-load profiles from Recorder history.

        Defensive: any failure (no recorder, no statistics, API change) leaves the
        profile unchanged/None so the planner simply runs without a learned reserve.
        """
        mapping = self.mapping or build_entity_mapping(merged_entry_config(self.config_entry))
        load_entity = mapping.load_power_entity
        if not load_entity:
            return
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period

            end = dt_util.utcnow()
            start = end - timedelta(days=LEARNING_WINDOW_DAYS)
            # EV exclusion: when the whole-site load includes the EV charger, the
            # car's 5-11 kW sessions would poison the HOUSE profile (the planner
            # handles the EV separately). Fetch the charger's 5-minute statistics
            # too and subtract them. NOTE the Easee power sensor reports kW
            # (unit lesson learned 2026-06-09) — statistics keep the entity unit.
            ev_entity = (
                mapping.easee_power_entity
                if raw_load_includes_ev(mapping)
                else None
            )
            temp_entity = mapping.outdoor_temperature_entity
            def _power_scale(entity_id):
                entity_state = self.hass.states.get(entity_id) if entity_id else None
                return power_factor(entity_state.attributes.get("unit_of_measurement")
                                    if entity_state else None)
            ev_scale, load_scale = _power_scale(ev_entity), _power_scale(load_entity)
            wanted = (
                {load_entity}
                | ({ev_entity} if ev_entity else set())
                | ({temp_entity} if temp_entity else set())
            )
            stats = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, start, end, wanted, "5minute", None, {"mean"}
            )
            try:
                seasonal_stats = await get_instance(self.hass).async_add_executor_job(
                    statistics_during_period,
                    self.hass,
                    end - timedelta(days=SEASONAL_LEARNING_WINDOW_DAYS),
                    end,
                    wanted,
                    "hour",
                    None,
                    {"mean"},
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug(
                    "Wattson could not read seasonal hourly statistics; "
                    "using recent profile only: %s",
                    err,
                )
                seasonal_stats = {}
            rows = stats.get(load_entity, []) if stats else []

            def _row_ts(row):
                raw_start = row.get("start")
                if isinstance(raw_start, (int, float)):
                    return dt_util.utc_from_timestamp(raw_start)
                if isinstance(raw_start, datetime):
                    return raw_start
                return None

            ev_by_period: dict[datetime, float] = {}
            for row in (stats.get(ev_entity, []) if (stats and ev_entity) else []):
                ts = _row_ts(row)
                mean = row.get("mean")
                if ts is None or mean is None:
                    continue
                try:
                    ev_by_period[ts] = float(mean) * ev_scale
                except (TypeError, ValueError):
                    continue

            def _period_lookup(values: dict[datetime, float]):
                timestamps = sorted(values)

                def _nearest(
                    timestamp: datetime,
                    *,
                    tolerance_seconds: float,
                ) -> float | None:
                    direct = values.get(timestamp)
                    if direct is not None:
                        return direct
                    index = bisect_left(timestamps, timestamp)
                    candidates = timestamps[max(0, index - 1) : index + 1]
                    if not candidates:
                        return None
                    nearest = min(
                        candidates,
                        key=lambda candidate: abs(
                            (candidate - timestamp).total_seconds()
                        ),
                    )
                    if abs((nearest - timestamp).total_seconds()) > tolerance_seconds:
                        return None
                    return values[nearest]

                return _nearest

            ev_period_value = _period_lookup(ev_by_period)
            temperature_samples: list[tuple[datetime, float | None]] = []
            for row in (stats.get(temp_entity, []) if (stats and temp_entity) else []):
                ts = _row_ts(row)
                mean = row.get("mean")
                if ts is not None:
                    temperature_samples.append((dt_util.as_local(ts), mean))
            for row in (
                seasonal_stats.get(temp_entity, [])
                if (seasonal_stats and temp_entity)
                else []
            ):
                ts = _row_ts(row)
                mean = row.get("mean")
                if ts is not None:
                    temperature_samples.append((dt_util.as_local(ts), mean))
            # Template/weather-derived temperature sensors often have Recorder
            # history but no long-term-statistics metadata. Fall back to raw state
            # history so weather learning is not silently disabled for those
            # perfectly valid sensors.
            if temp_entity and not temperature_samples:
                from homeassistant.components.recorder.history import get_significant_states

                history = await get_instance(self.hass).async_add_executor_job(
                    partial(
                        get_significant_states,
                        self.hass,
                        start,
                        end,
                        entity_ids=[temp_entity],
                        include_start_time_state=True,
                        significant_changes_only=True,
                        minimal_response=False,
                        no_attributes=True,
                    )
                )
                for historic_state in history.get(temp_entity, []):
                    ts = getattr(historic_state, "last_updated", None)
                    value = getattr(historic_state, "state", None)
                    if isinstance(historic_state, dict):
                        ts = historic_state.get("last_updated")
                        value = historic_state.get("state")
                    if isinstance(ts, str):
                        ts = dt_util.parse_datetime(ts)
                    if isinstance(ts, datetime):
                        temperature_samples.append((dt_util.as_local(ts), value))
            samples: list[tuple[datetime, float | None]] = []
            for row in rows:
                ts = _row_ts(row)
                mean = row.get("mean")
                if ts is None:
                    continue
                ev_value = (
                    ev_period_value(
                        ts,
                        tolerance_seconds=3 * 60,
                    )
                    if ev_entity
                    else 0.0
                )
                # When whole-site load contains EV power, an unmatched Easee row
                # is ambiguous. Excluding it is safer than teaching the P90 model
                # that a 5-11 kW charging session belongs to the house.
                if ev_entity and ev_value is None:
                    continue
                if mean is not None and ev_value is not None:
                    try:
                        raw = float(mean) * load_scale
                        mean = max(0.0, raw - ev_value)
                        # F5: a partial-hour EV session (or an over-counted Easee row)
                        # can subtract MORE than the hour's metered load, clamping the
                        # house bucket to 0 and dropping a real load sample. The F3
                        # median shrugs off one such sample, but log it so a recurring
                        # gap is visible.
                        if mean == 0.0 and raw > 300.0:
                            _LOGGER.debug(
                                "Wattson load-learn: EV subtraction zeroed period %s (house %.0fW - EV %.0fW)",
                                ts, raw, ev_value,
                            )
                    except (TypeError, ValueError):
                        pass
                samples.append((dt_util.as_local(ts), mean))
            seasonal_ev_by_period: dict[datetime, float] = {}
            for row in (
                seasonal_stats.get(ev_entity, [])
                if (seasonal_stats and ev_entity)
                else []
            ):
                ts = _row_ts(row)
                mean = row.get("mean")
                if ts is None or mean is None:
                    continue
                try:
                    seasonal_ev_by_period[ts] = float(mean) * ev_scale
                except (TypeError, ValueError):
                    continue
            seasonal_ev_period_value = _period_lookup(seasonal_ev_by_period)
            seasonal_samples: list[tuple[datetime, float | None]] = []
            for row in (
                seasonal_stats.get(load_entity, [])
                if seasonal_stats
                else []
            ):
                ts = _row_ts(row)
                mean = row.get("mean")
                if ts is None:
                    continue
                ev_value = (
                    seasonal_ev_period_value(
                        ts,
                        tolerance_seconds=30 * 60,
                    )
                    if ev_entity
                    else 0.0
                )
                if ev_entity and ev_value is None:
                    continue
                if mean is not None and ev_value is not None:
                    try:
                        mean = max(
                            0.0,
                            float(mean) * load_scale - ev_value,
                        )
                    except (TypeError, ValueError):
                        pass
                seasonal_samples.append((dt_util.as_local(ts), mean))
            if hasattr(self, "_load_validation"):
                self._load_validation.observe(seasonal_samples, end)
                self._load_validation_store.async_delay_save(self._load_validation.as_list, 5)
            profile = build_load_profile(
                samples,
                seasonal_samples=seasonal_samples or None,
                temperature_samples=temperature_samples,
            )
            if profile is not None:
                self.load_profile = profile
            self._profile_built_at = dt_util.utcnow()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Wattson could not build load profile (learning inactive): %s", err)
            self._profile_built_at = dt_util.utcnow()

    def _learned_reserve_pct(self, at: datetime | None = None) -> float:
        """SOC (%) to hold back for predicted self-use over the next reserve window."""
        profile = self.load_profile
        if profile is None or profile.days_observed < LEARNING_MIN_DAYS:
            return 0.0
        capacity_kwh = self.effective_battery_capacity_kwh
        if capacity_kwh <= 0:
            return 0.0
        # F2: size the reserve from the SAME weekday/weekend hourly profile the
        # planner uses (hourly_for(today)), not the all-days mean — the two halves
        # otherwise disagree about the very same day's load.
        reserve_kwh = sum(
            forecast_load_w(
                profile,
                # Add elapsed hours in UTC, then choose the learned bucket in
                # Home Assistant's local timezone. Spring never invents 02:00;
                # autumn counts both physical 02:00 hours.
                dt_util.as_local(instant),
                outdoor_temperature_c=(
                    self.site_state.outdoor_temperature_c if self.site_state else None
                ),
                conservative=True,
            )
            / 1000.0
            for instant in hourly_utc_instants(
                at or dt_util.now(), LEARNING_RESERVE_HOURS
            )
        )
        base = min(LEARNING_RESERVE_MAX_PCT, reserve_kwh / capacity_kwh * 100.0)
        # Apply the learning confidence ramp (0->1 over the learning window) the
        # models docstring promises, instead of jumping to full strength at the
        # day-7 cliff. Floored at 0.4 so morning-shoulder protection still
        # contributes early; only ever LOWERS the reserve (safe direction).
        return base * max(0.4, getattr(profile, "confidence", 1.0))

    @property
    def effective_battery_capacity_kwh(self) -> float:
        configured = float(entry_value(
            self.config_entry,
            CONF_BATTERY_CAPACITY_KWH,
            DEFAULT_BATTERY_CAPACITY_KWH,
        ))
        return effective_capacity_kwh(self._battery_model, configured)

    @property
    def effective_grid_charge_rate_kwh(self) -> float:
        configured = float(entry_value(
            self.config_entry,
            CONF_GRID_CHARGE_RATE_KWH,
            SCHEDULE_GRID_CHARGE_RATE_KWH,
        ))
        return effective_grid_rate_kwh(self._battery_model, configured)

    @property
    def effective_pv_charge_rate_kwh(self) -> float:
        return effective_pv_charge_rate_kwh(
            self._battery_model,
            battery_rate_kwh(self.battery_charge_current),
        )

    @property
    def effective_discharge_rate_kwh(self) -> float:
        return effective_discharge_rate_kwh(
            self._battery_model,
            battery_rate_kwh(self.battery_discharge_current),
        )

    async def _async_update_battery_model(self) -> None:
        """Learn effective capacity/rate from clean physical segments."""
        state = self.site_state
        if state is None:
            return
        now = dt_util.utcnow()
        previous = self._battery_model

        # At most one capacity observation per day, and only after a real >=15 pp
        # discharge span accumulated in telemetry.
        today = dt_util.now().date()
        if self._battery_model_capacity_day != today and self._cap_soc_drop >= 15.0:
            observed = self._cap_dis_wh / 1000.0 / (self._cap_soc_drop / 100.0)
            configured = float(entry_value(
                self.config_entry,
                CONF_BATTERY_CAPACITY_KWH,
                DEFAULT_BATTERY_CAPACITY_KWH,
            ))
            updated = observe_capacity(
                self._battery_model,
                observed,
                configured_kwh=configured,
                updated_at=now.isoformat(),
            )
            if updated != self._battery_model:
                self._battery_model = updated
                self._battery_model_capacity_day = today

        # The previous tick's committed plan identifies grid charging. Restrict
        # samples to the pack's broad linear SOC band and cap gaps like telemetry.
        dt_hours = 0.0
        if self._battery_model_last_tick is not None:
            dt_hours = (now - self._battery_model_last_tick).total_seconds() / 3600.0
        self._battery_model_last_tick = now
        previous_plan = getattr(self, "control_plan", None)
        grid_commanded = bool(
            previous_plan is not None
            and getattr(previous_plan.battery, "desired_grid_charge", False)
        )
        valid_tick = 0.0 < dt_hours <= VALUE_MAX_TICK_SECONDS / 3600.0
        charging = bool(
            grid_commanded
            and valid_tick
            and 10.0 <= state.battery_soc_pct <= 98.0
            and state.battery_power_w < -100.0
            and state.grid_import_power_w > 100.0
            and state.pv_power_w < 100.0
        )
        if charging:
            charge_kw = min(-state.battery_power_w, state.grid_import_power_w) / 1000.0
            self._battery_model_grid_hours += dt_hours
            self._battery_model_grid_kwh += charge_kw * dt_hours
        if self._battery_model_grid_hours > 0.0 and (
            not charging or self._battery_model_grid_hours >= 0.25
        ):
            if self._battery_model_grid_hours >= 0.25 and self._battery_model_grid_kwh >= 0.2:
                configured_rate = float(entry_value(
                    self.config_entry,
                    CONF_GRID_CHARGE_RATE_KWH,
                    SCHEDULE_GRID_CHARGE_RATE_KWH,
                ))
                self._battery_model = observe_grid_rate(
                    self._battery_model,
                    self._battery_model_grid_kwh / self._battery_model_grid_hours,
                    configured_kwh_h=configured_rate,
                    physical_limit_kw=battery_rate_kwh(self.battery_charge_current) * 1.10,
                    updated_at=now.isoformat(),
                )
            self._battery_model_grid_hours = 0.0
            self._battery_model_grid_kwh = 0.0

        configured_pv_rate = battery_rate_kwh(self.battery_charge_current)
        configured_pv_w = configured_pv_rate * 1000.0
        observed_pv_w = max(0.0, -state.battery_power_w)
        available_pv_w = max(
            0.0,
            state.pv_power_w - state.load_power_w,
            observed_pv_w + state.grid_export_power_w,
        )
        pv_saturated = bool(
            not grid_commanded
            and valid_tick
            and 10.0 <= state.battery_soc_pct <= 98.0
            and observed_pv_w >= configured_pv_w * 0.35
            and (
                observed_pv_w >= configured_pv_w * 0.85
                or (
                    available_pv_w >= configured_pv_w * 0.85
                    and state.grid_export_power_w >= 100.0
                )
            )
        )
        if pv_saturated:
            self._battery_model_pv_hours += dt_hours
            self._battery_model_pv_kwh += (observed_pv_w / 1000.0) * dt_hours
        elif self._battery_model_pv_hours > 0.0:
            if self._battery_model_pv_hours >= 0.25 and self._battery_model_pv_kwh >= 0.2:
                self._battery_model = observe_pv_charge_rate(
                    self._battery_model,
                    self._battery_model_pv_kwh / self._battery_model_pv_hours,
                    configured_kwh_h=configured_pv_rate,
                    saturated=True,
                    updated_at=now.isoformat(),
                )
            self._battery_model_pv_hours = 0.0
            self._battery_model_pv_kwh = 0.0

        configured_discharge_rate = battery_rate_kwh(self.battery_discharge_current)
        configured_discharge_w = configured_discharge_rate * 1000.0
        observed_discharge_w = max(0.0, state.battery_power_w)
        previous_floor = (
            getattr(previous_plan.battery, "desired_tou_capacity_pct", None)
            if previous_plan is not None
            else None
        )
        discharge_commanded = bool(
            previous_plan is not None
            and previous_plan.battery.discharge_intent == "allow"
            and (
                previous_floor is None
                or state.battery_soc_pct > float(previous_floor) + 1.0
            )
        )
        physical_deficit_w = max(0.0, state.load_power_w - state.pv_power_w)
        discharge_saturated = bool(
            valid_tick
            and discharge_commanded
            and state.battery_soc_pct > self.battery_min_soc + 2.0
            and observed_discharge_w >= configured_discharge_w * 0.35
            and (
                observed_discharge_w >= configured_discharge_w * 0.85
                or (
                    state.grid_import_power_w >= 150.0
                    and physical_deficit_w >= observed_discharge_w + 100.0
                )
            )
        )
        if discharge_saturated:
            self._battery_model_discharge_hours += dt_hours
            self._battery_model_discharge_kwh += (observed_discharge_w / 1000.0) * dt_hours
        elif self._battery_model_discharge_hours > 0.0:
            if (
                self._battery_model_discharge_hours >= 0.25
                and self._battery_model_discharge_kwh >= 0.2
            ):
                self._battery_model = observe_discharge_rate(
                    self._battery_model,
                    self._battery_model_discharge_kwh
                    / self._battery_model_discharge_hours,
                    configured_kwh_h=configured_discharge_rate,
                    saturated=True,
                    updated_at=now.isoformat(),
                )
            self._battery_model_discharge_hours = 0.0
            self._battery_model_discharge_kwh = 0.0

        if self._battery_model != previous:
            await self._battery_model_store.async_save(self._battery_model.as_dict())

    def _accumulate_optimizer_interval(self, now: datetime) -> None:
        """Accumulate measured exogenous energy for shadow counterfactual replay."""
        interval = self._optimizer_interval
        state = self.site_state
        if interval is None or state is None:
            return
        last = interval.get("last_tick")
        interval["last_tick"] = now
        if not isinstance(last, datetime):
            return
        dt_hours = (now - last).total_seconds() / 3600.0
        if dt_hours <= 0.0 or dt_hours > VALUE_MAX_TICK_SECONDS / 3600.0:
            return
        slot = current_price_slot(state.price_slots, state.timestamp)
        if (state.stale_required_entities or slot is None or slot.estimated
                or getattr(state, "ev_stale_entities", ()) and getattr(self._ev_session, "connected", False)):
            interval["invalid_feedback"] = True
            return
        import_price = (
            slot.total_import_price
            if slot is not None
            else float(state.current_buy_price or 0.0)
        )
        export_price = (
            slot.export_value
            if slot is not None and slot.export_value is not None
            else float(state.current_sell_price or 0.0)
        )
        interval["duration_hours"] += dt_hours
        interval["pv_kwh"] += max(0.0, state.pv_power_w) / 1000.0 * dt_hours
        ev_w = max(0.0, state.easee_power_w or 0.0)
        interval["load_kwh"] += (max(0.0, state.load_power_w) +
                                  (0 if state.load_includes_ev else ev_w)) / 1000.0 * dt_hours
        interval["ev_kwh"] += ev_w / 1000.0 * dt_hours
        interval["import_price_hours"] += import_price * dt_hours
        interval["export_price_hours"] += export_price * dt_hours

    def _finish_optimizer_interval(self) -> dict[str, Any] | None:
        interval = self._optimizer_interval
        self._optimizer_interval = None
        if interval is None or interval.get("invalid_feedback") or interval.get("duration_hours", 0.0) < 0.10:
            return None
        duration = float(interval["duration_hours"])
        common = {
            "start_soc_pct": interval["start_soc_pct"],
            "pv_kwh": interval["pv_kwh"],
            "load_kwh": interval["load_kwh"],
            "ev_kwh": interval["ev_kwh"],
            "duration_hours": duration,
            "import_price": interval["import_price_hours"] / duration,
            "export_price": interval["export_price_hours"] / duration,
            "replacement_price": interval["replacement_price"],
            "capacity_kwh": interval["capacity_kwh"],
            "min_soc": interval["min_soc"],
            "max_soc": interval["max_soc"],
            "battery_care_soc": interval["battery_care_soc"],
            "charge_rate_kwh_h": interval["charge_rate_kwh_h"],
            "discharge_rate_kwh_h": interval["discharge_rate_kwh_h"],
            "grid_charge_rate_kwh_h": interval["grid_charge_rate_kwh_h"],
            "ev_battery_protected": True,
        }
        active = score_realized_interval(**interval["active_setpoint"], **common)
        candidate = score_realized_interval(**interval["candidate_setpoint"], **common)
        return {
            "started_at": interval["started_at"],
            "duration_hours": round(duration, 4),
            "pv_kwh": round(interval["pv_kwh"], 4),
            "load_kwh": round(interval["load_kwh"], 4),
            "ev_kwh": round(interval["ev_kwh"], 4),
            "active": active.__dict__,
            "candidate": candidate.__dict__,
            "advantage_kr": round(active.cost_kr - candidate.cost_kr, 5),
            "candidate_valid": bool(interval["candidate_valid"]),
        }

    def _start_optimizer_interval(
        self,
        *,
        now: datetime,
        active_task: PlanTask,
        candidate_task: PlanTask,
        candidate_valid: bool,
        capacity_kwh: float,
        min_soc: float,
        max_soc: float,
        grid_charge_rate_kwh_h: float,
    ) -> None:
        future_prices = [
            slot.total_import_price
            for slot in (self.site_state.price_slots if self.site_state else [])
            if slot.start >= now and not slot.estimated
        ]
        replacement_price = max(0.0, min(future_prices, default=0.0))
        def _setpoint(task: PlanTask) -> dict[str, Any]:
            return {
                "action": task.action,
                "tou_floor_pct": task.tou_floor_pct,
                "grid_charge_target_soc_pct": task.grid_charge_target_soc_pct,
                "sell": task.sell,
                "charge_current_a": task.charge_current_a,
                "intent": task.intent,
                "peak_charge_goal": task.peak_charge_goal,
            }

        self._optimizer_interval = {
            "started_at": now.isoformat(),
            "last_tick": now,
            "duration_hours": 0.0,
            "pv_kwh": 0.0,
            "load_kwh": 0.0,
            "ev_kwh": 0.0,
            "import_price_hours": 0.0,
            "export_price_hours": 0.0,
            "start_soc_pct": self.site_state.battery_soc_pct if self.site_state else min_soc,
            "active_setpoint": _setpoint(active_task),
            "candidate_setpoint": _setpoint(candidate_task),
            "candidate_valid": candidate_valid,
            "replacement_price": replacement_price,
            "capacity_kwh": capacity_kwh,
            "min_soc": min_soc,
            "max_soc": max_soc,
            "battery_care_soc": self.battery_care_soc,
            "charge_rate_kwh_h": self.effective_pv_charge_rate_kwh,
            "discharge_rate_kwh_h": self.effective_discharge_rate_kwh,
            "grid_charge_rate_kwh_h": grid_charge_rate_kwh_h,
        }

    async def _async_update_ev_minimum_recovery(
        self,
        *,
        ev_runtime: str,
        ev_max_amps: int,
        ev_charge_speed_pct_h: float,
    ) -> None:
        """Meter immediate minimum-SOC charging independently of car API cadence."""
        if self.site_state is None:
            return
        previous = self._ev_minimum_recovery
        accepted_kwh = self._ev_session.energy.delivered_kwh
        if previous and previous.meter_source != "validated_energy":
            previous = replace(previous, session_baseline_kwh=accepted_kwh,
                session_last_kwh=accepted_kwh, session_offset_kwh=previous.delivered_kwh,
                last_tick_at=dt_util.utcnow(), meter_source="validated_energy")
        current = advance_minimum_recovery(
            previous,
            now=dt_util.utcnow(),
            connected=self._ev_session.connected,
            minimum_mode_enabled=self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST,
            soc_pct=self.site_state.ev_soc_pct,
            minimum_soc_pct=self.ev_min_soc,
            charge_speed_pct_h=(ev_max_amps * 0.69 / (
                self.site_state.ev_coverage_kwh_per_pct or self.site_state.ev_ac_kwh_per_pct * 1.1)
                if self.site_state.ev_ac_kwh_per_pct else ev_charge_speed_pct_h),
            max_amps=ev_max_amps,
            power_w=(self.site_state.easee_power_w if self.mapping.easee_power_entity
                     not in self.site_state.ev_stale_entities else None),
            session_kwh=accepted_kwh,
        )
        if current:
            current = replace(current, meter_source="validated_energy")
        self._ev_minimum_recovery = current

        transition = (
            (previous is None) != (current is None)
            or (
                previous is not None
                and current is not None
                and (
                    previous.complete != current.complete
                    or abs(previous.anchor_soc_pct - current.anchor_soc_pct) >= 0.01
                    or abs(previous.target_soc_pct - current.target_soc_pct) >= 0.01
                    or abs(previous.required_kwh - current.required_kwh) >= 0.01
                )
            )
        )
        progress_due = bool(
            current is not None
            and abs(
                current.delivered_kwh
                - self._ev_minimum_recovery_last_saved_kwh
            ) >= MINIMUM_RECOVERY_PERSIST_STEP_KWH
        )
        if not transition and not progress_due:
            return
        self.background.poll("minimum_recovery_store", "current")
        self.background.submit("minimum_recovery_store", "current", self._async_persist_minimum_recovery)

    async def _async_persist_minimum_recovery(self) -> None:
        current = self._ev_minimum_recovery
        if current is None:
            await self._ev_minimum_recovery_store.async_remove()
        else:
            await self._ev_minimum_recovery_store.async_save(current.as_storage_dict())
        if current is self._ev_minimum_recovery:
            self._ev_minimum_recovery_last_saved_kwh = current.delivered_kwh if current else 0.0

    @property
    def ev_minimum_recovery_complete(self) -> bool:
        recovery = self._ev_minimum_recovery
        soc = self.site_state.ev_soc_pct if self.site_state is not None else None
        return bool(
            recovery is not None
            and recovery.complete
            and soc is not None
            and soc < self.ev_min_soc
            and abs(self.ev_min_soc - recovery.target_soc_pct) < 0.01
        )

    @property
    def ev_minimum_recovery_status(self) -> dict[str, Any]:
        recovery = self._ev_minimum_recovery
        if recovery is None:
            return {"state": "idle"}
        if recovery.complete:
            recovery_state = "complete"
        elif self._ev_start_status in {"pending_start", "recovering", "start_failed"}:
            recovery_state = self._ev_start_status
        else:
            recovery_state = "charging" if self.site_state and (self.site_state.easee_power_w or 0) >= EV_START_CONFIRMED_POWER_W else "waiting"
        return {
            "state": recovery_state,
            "anchor_soc_pct": round(recovery.anchor_soc_pct, 2),
            "target_soc_pct": round(recovery.target_soc_pct, 2),
            "estimated_soc_pct": round(recovery.estimated_soc_pct, 2),
            "required_kwh": round(recovery.required_kwh, 3),
            "delivered_kwh": round(recovery.delivered_kwh, 3),
            "remaining_kwh": round(recovery.remaining_kwh, 3),
            "started_at": recovery.started_at.isoformat(),
            "completed_at": (
                recovery.completed_at.isoformat()
                if recovery.completed_at is not None else None
            ),
            "latched_for_stale_soc": self.ev_minimum_recovery_complete,
        }

    @property
    def ev_start_status(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        wait_seconds = (
            max(0.0, (now - self._ev_start_wait_since).total_seconds())
            if self._ev_start_wait_since is not None
            else 0.0
        )
        return {
            "state": self._ev_start_status,
            "observed_offer": self._ev_observed_offer(now),
            "wait_seconds": round(wait_seconds),
            "recovery_attempts": self._ev_start_recovery_attempts,
            "last_recovery_at": (
                self._last_ev_start_recovery_at.isoformat()
                if self._last_ev_start_recovery_at is not None
                else None
            ),
        }

    @property
    def ev_transport_recovery_status(self) -> dict[str, Any]:
        """Expose automatic Easee transport recovery for live diagnosis."""
        now = dt_util.utcnow()
        cooldown_remaining = 0
        if self._last_ev_transport_reload_at is not None:
            cooldown_remaining = max(
                0,
                round(
                    EV_TRANSPORT_RELOAD_COOLDOWN_SECONDS
                    - (now - self._last_ev_transport_reload_at).total_seconds()
                ),
            )
        return {
            "state": self._ev_transport_recovery_status,
            "reloads": self._ev_transport_reload_count,
            "telemetry_wait_since": (
                self._ev_actuation.telemetry_wait_since.isoformat()
                if self._ev_actuation.telemetry_wait_since is not None else None
            ),
            "telemetry_reload_attempts": self._ev_actuation.telemetry_reload_attempts,
            "last_reload_at": (
                self._last_ev_transport_reload_at.isoformat()
                if self._last_ev_transport_reload_at is not None
                else None
            ),
            "cooldown_remaining_seconds": cooldown_remaining,
        }

    @property
    def ev_phase_transition_status(self) -> dict[str, Any]:
        """Expose verified solar 1-to-3-phase transitions for diagnosis."""
        now = dt_util.utcnow()
        cooldown_remaining = (
            max(0, round((self._ev_phase_transition_cooldown_until - now).total_seconds()))
            if self._ev_phase_transition_cooldown_until is not None
            else 0
        )
        return {
            "state": self._ev_phase_transition_state,
            "failed_attempts": self._ev_phase_transition_failures,
            "started_at": (
                self._ev_phase_transition_started_at.isoformat()
                if self._ev_phase_transition_started_at is not None
                else None
            ),
            "cooldown_remaining_seconds": cooldown_remaining,
            "single_phase_session_locked": self._ev_session.single_phase_locked,
            "session": self._ev_session.as_dict(),
        }

    @property
    def execution_status(self) -> dict[str, Any]:
        """Expose the latest independent actuator results."""
        return {
            subsystem: result.as_dict()
            for subsystem, result in sorted(self._execution_results.items())
        }

    @property
    def tick_metrics(self) -> dict[str, object]:
        """Expose coordinator duration metrics without coupling entities to internals."""
        return self._tick_metrics.as_dict()

    @property
    def decision_view(self) -> dict[str, Any]:
        """Read-only distinction between desired, accepted and physical state."""
        plan, state = self.control_plan, self.site_state
        return {"version": INTEGRATION_VERSION,
            "built_at": state.timestamp.isoformat() if state else None,
            "plan_built_at": self._day_plan.built_at.isoformat() if self._day_plan else None,
            "replan_reason": self._last_replan_reason,
            "desired_ev_action": plan.ev.desired_action if plan else None,
            "desired_ev_amps": plan.ev.desired_amps if plan else None,
            "physical_ev_power_w": state.easee_power_w if state else None,
            "physical_ev_evidence": self._ev_charging_evidence(state.timestamp) if state else "unknown",
            "pending_devices": self._actuator_runtime.status(),
            "last_command_status": {name: controller.commands.history[-1]["status"]
                if controller.commands.history else "none"
                for name, controller in (("deye", self._klatremis), ("easee", self._easee))}}

    def _restore_override_state(self, entry) -> None:
        """Resume persisted manual control windows that have not yet expired."""
        now = dt_util.utcnow()
        pause_raw = entry_value(entry, CONF_PAUSE_UNTIL_PERSIST, None)
        pause_until = dt_util.parse_datetime(pause_raw) if isinstance(pause_raw, str) else None
        if pause_until is not None and pause_until > now:
            self.pause_until = pause_until
        for conf, action_attr, until_attr in (
            (CONF_BATTERY_OVERRIDE_PERSIST, "battery_override", "battery_override_until"),
            (CONF_EV_OVERRIDE_PERSIST, "ev_override", "ev_override_until"),
        ):
            saved = entry_value(entry, conf, None)
            if not isinstance(saved, dict) or not saved.get("action"):
                continue
            until_raw = saved.get("until")
            until = dt_util.parse_datetime(until_raw) if isinstance(until_raw, str) else None
            if until is None or until <= now:
                continue  # expired (or unbounded-corrupt) — never resume those
            setattr(self, action_attr, str(saved["action"]))
            setattr(self, until_attr, until)

    def _persist_override_state(self) -> None:
        update_entry_options(self.hass, self.config_entry, **{
            CONF_PAUSE_UNTIL_PERSIST: self.pause_until.isoformat() if self.pause_until else None,
            CONF_BATTERY_OVERRIDE_PERSIST: (
                {"action": self.battery_override, "until": self.battery_override_until.isoformat()}
                if self.battery_override != BATTERY_OVERRIDE_AUTO and self.battery_override_until
                else None
            ),
            CONF_EV_OVERRIDE_PERSIST: (
                {"action": self.ev_override, "until": self.ev_override_until.isoformat()}
                if self.ev_override != EV_OVERRIDE_AUTO and self.ev_override_until
                else None
            ),
        })

    def _despike_derived_load(self) -> None:
        """Median-filter the derived whole-site load so a single bad tick (the
        pv+grid+battery balance spikes during fast transients) doesn't distort the
        planner's deficit/surplus maths. Only touches the derived-load case; a
        steady reading passes through unchanged."""
        state = self.site_state
        if state is None or not state.load_includes_ev:
            return
        now = dt_util.utcnow()
        self._load_samples.append((now, state.load_power_w))
        cutoff = now - timedelta(seconds=LOAD_SMOOTH_SECONDS)
        self._load_samples = [(t, v) for (t, v) in self._load_samples if t >= cutoff]
        values = sorted(v for _, v in self._load_samples)
        n = len(values)
        median = values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2.0
        smoothed = min(max(0.0, median), DERIVED_LOAD_MAX_W)
        if smoothed != state.load_power_w:
            self.site_state = replace(self.site_state, load_power_w=smoothed)

    def _apply_price_vat(self) -> None:
        """Scale horizon + current prices by the configured VAT multiplier (1.0 =
        off). Uniform scaling preserves all rankings, so decisions are unchanged;
        only the savings/price figures match a VAT-inclusive bill."""
        vat = float(entry_value(self.config_entry, CONF_PRICE_VAT_MULTIPLIER, DEFAULT_PRICE_VAT_MULTIPLIER))
        state = self.site_state
        if state is None or vat == 1.0:
            return
        self.site_state = replace(
            state,
            current_buy_price=state.current_buy_price * vat if state.current_buy_price is not None else None,
            current_sell_price=state.current_sell_price * vat if state.current_sell_price is not None else None,
            price_slots=[
                replace(
                    p,
                    spot_price=p.spot_price * vat,
                    tariff=p.tariff * vat,
                    total_import_price=p.total_import_price * vat,
                    export_value=p.export_value * vat if p.export_value is not None else None,
                )
                for p in state.price_slots
            ],
        )

    def _apply_solar_fallback(self) -> None:
        """#3 robustness: if Solcast goes dark (empty forecast) reuse the last good
        hour-of-day PV profile instead of planning as if the sun will never shine —
        which over-sizes the reserve and buys grid overnight. Learns the profile from
        every non-empty forecast and substitutes a date-stamped copy for today+tomorrow
        when the live one is empty. In-memory: after a RESTART during an outage there is
        nothing to fall back on until the next good forecast (acceptable edge). Sets
        ``_solar_forecast_degraded`` for the site_status data-sources attribute. Runs
        BEFORE the bias correction so the fallback is bias-corrected like a live forecast."""
        state = self.site_state
        if state is None:
            return
        if state.solar_slots:
            prof: dict[int, float] = {}
            for s in state.solar_slots:
                prof[dt_util.as_local(s.start).hour] = s.pv_estimate_kwh
            if prof:
                self._last_solar_profile = prof
            self._solar_forecast_degraded = False
            return
        prof = getattr(self, "_last_solar_profile", {})
        if not prof:
            self._solar_forecast_degraded = False
            return
        midnight = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0)
        fallback = [
            SolarSlot(start=midnight + timedelta(days=day, hours=hour), pv_estimate_kwh=prof[hour])
            for day in range(2)
            for hour in range(24)
            if prof.get(hour, 0.0) > 0.0
        ]
        if fallback:
            self.site_state = replace(state, solar_slots=fallback)
            self._solar_forecast_degraded = True

    def _apply_solar_bias(self) -> None:
        """Apply calibrated morning/midday/evening Solcast correction factors."""
        state = self.site_state
        if state is None or not state.solar_slots:
            return

        def _factor(slot: SolarSlot) -> float:
            hour = dt_util.as_local(slot.start).hour
            bucket = "morning" if hour < 11 else ("midday" if hour < 16 else "evening")
            history = getattr(self, "_solar_bias_bucket_history", {}).get(bucket, [])
            if len(history) < SOLAR_BIAS_MIN_DAYS:
                return self._solar_bias_factor
            return solar_bias_factor(
                history,
                min_days=SOLAR_BIAS_MIN_DAYS,
                lo=SOLAR_BIAS_MIN_FACTOR,
                hi=SOLAR_BIAS_MAX_FACTOR,
            )

        self.site_state = replace(
            state,
            solar_slots=[
                replace(
                    s,
                    pv_estimate_kwh=s.pv_estimate_kwh * _factor(s),
                    pv_estimate10_kwh=(s.pv_estimate10_kwh * _factor(s) if s.pv_estimate10_kwh is not None else None),
                    pv_estimate90_kwh=(s.pv_estimate90_kwh * _factor(s) if s.pv_estimate90_kwh is not None else None),
                )
                for s in state.solar_slots
            ],
        )

    def _update_battery_feedback(self, now: datetime) -> None:
        """Separate discharge intent from register readback and physical response."""
        state, plan = self.site_state, self.control_plan
        enabled = bool(state and plan and self.battery_control_enabled
            and self.automation_enabled and not self.shadow_mode
            and not (self.pause_until and now < self.pause_until)
            and not plan.safe_mode and state.inverter_online
            and not state.stale_required_entities
            and plan.battery.discharge_intent == "allow"
            and plan.battery.desired_tou_capacity_pct is not None)
        feedback: dict[str, Any] = {"state": "inactive", "problem": False}
        stalled = False
        if enabled:
            floor = plan.battery.desired_tou_capacity_pct
            ev_w = max(0.0, state.easee_power_w or 0.0)
            house_w = max(0.0, state.load_power_w - (ev_w if state.load_includes_ev else 0.0))
            demand_w = max(0.0, house_w - state.pv_power_w)
            expected_w = min(demand_w, battery_rate_kwh(self.battery_discharge_current) * 1000)
            house_import_w = max(0.0, state.grid_import_power_w - ev_w)
            battery_w = max(0.0, state.battery_power_w)
            registers = self._klatremis.battery_plan_converged(self.mapping, plan.battery)
            stalled = bool(state.battery_soc_pct > floor + 2.5 and expected_w >= 300
                and house_import_w >= 200
                and battery_w < expected_w - max(200, expected_w * .25))
            feedback.update(state="discharging" if battery_w >= 100 else "waiting_for_load",
                registers_verified=registers, requested_floor_pct=floor,
                battery_power_w=battery_w, house_grid_import_w=house_import_w,
                expected_discharge_w=round(expected_w, 1))
            if stalled:
                if self._battery_feedback_since is None:
                    self._battery_feedback_since = now
                blocked = (now - self._battery_feedback_since).total_seconds() >= 90
                feedback.update(state="discharge_blocked" if blocked else "awaiting_discharge",
                    problem=blocked, since=self._battery_feedback_since.isoformat(),
                    reason=("Inverterens registre matcher ikke afladeplanen" if not registers
                            else "Inverteren aflader ikke som forventet trods korrekte registre"))
        if not stalled:
            self._battery_feedback_since = None
        self.battery_feedback = feedback

    @property
    def battery_peak_charge_goals(self) -> list[dict]:
        plan = getattr(self, "_day_plan", None)
        return list(plan.peak_charge_goals) if plan else []

    def _update_battery_goal_alert(self, now: datetime) -> None:
        """Surface infeasible deadlines without blocking the physical control tick."""
        if (not self.automation_enabled or not self.battery_control_enabled or self.shadow_mode
                or self.battery_override != BATTERY_OVERRIDE_AUTO
                or (self.pause_until and now < self.pause_until)):
            return
        failed = next((goal for goal in self.battery_peak_charge_goals
                       if not goal["feasible"]
                       and datetime.fromisoformat(goal["deadline"]).timestamp() > now.timestamp()), None)
        key = (failed["deadline"], int(now.timestamp() // 3600)) if failed else None
        if key == getattr(self, "_battery_goal_alert_key", None):
            return
        self._battery_goal_alert_key = key
        self.background.poll("battery_goal_alert", "current")
        self.background.submit("battery_goal_alert", "current",
            lambda: self._async_send_battery_goal_alert(failed))

    async def _async_send_battery_goal_alert(self, failed: dict | None) -> None:
        nid = f"wattson_battery_goal_{self.config_entry.entry_id}"
        try:
            if failed is None:
                await self.hass.services.async_call("persistent_notification", "dismiss",
                    {"notification_id": nid}, blocking=True)
                return
            deadline = datetime.fromisoformat(failed["deadline"])
            cause = {
                "configured_soc_limit": "batteriets indstillede SOC-maksimum",
                "grid_charge_blocked": "netladning er blokeret",
                "insufficient_pre_peak_energy": "ikke nok ladekapacitet før prisperioden",
            }.get(failed.get("shortfall_reason"), "utilstrækkelig energi inden fristen")
            message = (f"Husbatteriet forventes kun at nå {failed['expected_soc_pct']:.1f}% "
                f"før de dyre timer {deadline:%d/%m kl. %H:%M}, mod målet på "
                f"{failed['target_soc_pct']:.0f}%. Der mangler {failed['shortfall_kwh']:.2f} kWh. "
                f"Årsag: {cause}. "
                "Wattson køber ikke dyr strøm for at indhente et udløbet mål.")
            await self.hass.services.async_call("persistent_notification", "create",
                {"notification_id": nid, "title": "Wattson: batterimål kan ikke nås", "message": message},
                blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson battery-goal notification failed: %s", err)

    def _sync_repairs(self) -> None:
        """Phase F: surface Wattson problems in Settings → Repairs and clear them
        when resolved. Only fires create/delete on a transition to avoid churn."""
        try:
            from homeassistant.helpers import issue_registry as ir
        except Exception:  # noqa: BLE001
            return
        state = self.site_state
        conditions: dict[str, list] = {
            "missing_entities": sorted(state.missing_entities) if state else [],
            "controller_contention": sorted(self.contended_entities or []),
            "degraded_writes": sorted(getattr(self._klatremis, "degraded_entities", []) or []),
            "battery_discharge_blocked": ([self.battery_feedback["reason"]]
                if self.battery_feedback.get("problem") else []),
        }
        severities = {
            "missing_entities": ir.IssueSeverity.ERROR,
            "controller_contention": ir.IssueSeverity.WARNING,
            # O6: a stuck write path can cement a bad register (e.g. discharge=0 at a
            # full pack → stall/curtail), so it is ERROR (a prominent Repair + the push
            # notification below), not a quiet WARNING. NOT CRITICAL — that severity is
            # reserved for HA core and renders as un-ignorable.
            "degraded_writes": ir.IssueSeverity.ERROR,
            "battery_discharge_blocked": ir.IssueSeverity.ERROR,
        }
        for key, entities in conditions.items():
            issue_id = f"{key}_{self.config_entry.entry_id}"
            if entities:
                if self._repairs_state.get(key) != entities:
                    ir.async_create_issue(
                        self.hass, DOMAIN, issue_id,
                        is_fixable=False, severity=severities[key], translation_key=key,
                        translation_placeholders={"entities": ", ".join(entities)},
                    )
                    self._repairs_state[key] = entities
                    if key == "degraded_writes":
                        self._notify_degraded_writes(entities)
                    if key == "battery_discharge_blocked":
                        self._notify_battery_feedback(True)
            else:
                # Clear UNCONDITIONALLY (delete/dismiss are cheap no-ops when absent).
                # The issue registry persists across a restart but self._repairs_state
                # does not, so a guard on "key in self._repairs_state" would strand a
                # pre-restart Repair/notification forever once the condition resolves.
                self._repairs_state.pop(key, None)
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
                if key == "degraded_writes":
                    self._notify_degraded_writes(None)
                if key == "battery_discharge_blocked":
                    self._notify_battery_feedback(False)

    def _notify_battery_feedback(self, blocked: bool) -> None:
        try:
            from homeassistant.components import persistent_notification
            nid = f"wattson_battery_feedback_{self.config_entry.entry_id}"
            if blocked:
                persistent_notification.async_create(self.hass,
                    "Batteriet dækker ikke huset som planlagt. "
                    f"{self.battery_feedback['reason']}. "
                    "Wattson genforsøger TOU-styringen med begrænset frekvens; "
                    "70 A-grænsen og den planlagte SOC-reserve bevares.",
                    title="Wattson: afladning blokeret", notification_id=nid)
            else:
                persistent_notification.async_dismiss(self.hass, nid)
        except Exception:  # noqa: BLE001 - observability must not interrupt control
            pass

    def _notify_degraded_writes(self, entities: list[str] | None) -> None:
        """O6: a persistent notification (the bell, not just the Repairs page) when an
        inverter control register won't accept writes — the same write reissues forever,
        so a stuck discharge=0 / sell-pair could quietly cement a stall. ``entities=None``
        dismisses it once the write path recovers. Best-effort; never breaks the update."""
        try:
            from homeassistant.components import persistent_notification
        except Exception:  # noqa: BLE001
            return
        nid = f"wattson_degraded_writes_{self.config_entry.entry_id}"
        if not entities:
            persistent_notification.async_dismiss(self.hass, nid)
            return
        persistent_notification.async_create(
            self.hass,
            "Wattson kan ikke skrive til inverter-registre, der bliver ved at afvise "
            f"værdien: {', '.join(entities)}. Et fastlåst register kan låse batteriet i "
            "en dårlig tilstand (fx udladning=0 ved fuldt batteri → stall/spildt sol). "
            "Tjek klatremis/Modbus-forbindelsen.",
            title="Wattson: skrivefejl på inverter",
            notification_id=nid,
        )

    def _check_anomalies(self) -> None:
        """Self-diagnosis: surface (once per day, on the transition to tripped) the patterns
        the user kept catching by hand — avoidable grid imports, a register limit cycle,
        unintended curtailment, and stale Deye data — so Wattson EXPLAINS itself via a
        notification instead of the user having to dig. Pure observability; best-effort."""
        today = dt_util.now().date()
        if getattr(self, "_anomaly_day", None) != today:
            self._anomaly_day = today
            self._anomalies_fired: set[str] = set()
            # New day: clear yesterday's anomaly Repairs unconditionally (cheap no-ops when
            # absent; the registry persists across restarts while _anomalies_fired does not,
            # so a guard on the in-memory set would strand a pre-restart issue forever).
            try:
                from homeassistant.helpers import issue_registry as ir
                for k in ("stale", "avoidable_grid", "limit_cycle", "curtailment", "cold"):
                    ir.async_delete_issue(self.hass, DOMAIN, f"anomaly_{k}_{self.config_entry.entry_id}")
            except Exception:  # noqa: BLE001
                pass

        def alert(key: str, title: str, msg: str) -> None:
            if key in self._anomalies_fired:
                return
            self._anomalies_fired.add(key)
            try:
                from homeassistant.components import persistent_notification
                persistent_notification.async_create(
                    self.hass, msg, title=title,
                    notification_id=f"wattson_anomaly_{key}_{self.config_entry.entry_id}",
                )
            except Exception:  # noqa: BLE001
                pass
            # #16: also surface it in Settings → Repairs so anomalies collect in one
            # place with a dismiss flow (the notification alone is easy to swipe away).
            try:
                from homeassistant.helpers import issue_registry as ir
                ir.async_create_issue(
                    self.hass, DOMAIN, f"anomaly_{key}_{self.config_entry.entry_id}",
                    is_fixable=False, severity=ir.IssueSeverity.WARNING,
                    translation_key=f"anomaly_{key}",
                    translation_placeholders={"details": msg},
                )
            except Exception:  # noqa: BLE001
                pass

        st = self.site_state
        if st is not None and getattr(st, "stale_required_entities", None):
            alert("stale", "Wattson: inverter-data forældet",
                  "Deye-sensorerne er ikke opdateret for nylig — Wattson holder sidste-sikre "
                  "tilstand og styrer ikke før data er friske igen. Tjek klatremis/Modbus-forbindelsen.")
        if self.avoidable_grid_kwh_today >= 1.0:
            alert("avoidable_grid", "Wattson: købte strøm trods ladning på batteriet",
                  f"~{self.avoidable_grid_kwh_today:.1f} kWh er hentet fra nettet i dag, som Wattsons "
                  "årsagsmåling vurderer, at batteriet kunne have dækket uden at bryde en gyldig reserve, "
                  "manuel styring eller en fysisk effektgrænse. Import-vagten frigiver automatisk et "
                  "eventuelt ubeskyttet TOU-gulv efter 90 sekunders vedvarende mønster.")
        if self.register_writes_today >= 2000 and self.register_tuple_changes_today <= 60:
            alert("limit_cycle", "Wattson: mistanke om register-limit-cycle",
                  f"{self.register_writes_today} register-skrivninger i dag, men kun "
                  f"{self.register_tuple_changes_today} reelle beslutnings-skift — et register konvergerer "
                  "måske ikke (skriver samme værdi hver tick mod et kvantiseret read-back).")
        unintended = max(0.0, self.curtailed_today_kwh - self.curtailed_negative_kwh)
        if unintended >= 1.5:
            alert("curtailment", "Wattson: uventet sol-curtailment",
                  f"~{unintended:.1f} kWh sol ser ud til at være tabt i dag (ud over bevidst negativ-pris-"
                  "curtailment) — en mulig MPPT-stall / over-produktions-regression. Tjek PV-strenge + solar_sell.")
        temp = getattr(st, "battery_temperature_c", None) if st is not None else None
        if temp is not None and temp < BATTERY_MIN_CHARGE_TEMP_C:
            alert("cold", "Wattson: batteriet er for koldt til opladning",
                  f"Batteri-temperatur {temp:.0f} °C er under {BATTERY_MIN_CHARGE_TEMP_C:.0f} °C — Wattson blokerer "
                  "grid-opladning for at beskytte LFP-cellerne (lithium-plating ved ladning under frysepunktet). "
                  "Sol-opladning styres af inverterens BMS; afladning er upåvirket.")

    def _maybe_daily_digest(self) -> None:
        """#14: ONE morning notification (first tick after 07:00 local) with the night's
        facts and today's plan — turns the "user notices something and asks" loop into
        Wattson reporting itself. Pure observability; the caller exception-isolates it.
        In-memory day flag: a restart after 07 re-sends, replacing the same notification."""
        now_local = dt_util.now()
        if now_local.hour < 7:
            return
        today = now_local.date()
        if getattr(self, "_digest_day", None) == today:
            return
        self._digest_day = today
        lines: list[str] = []
        y = getattr(self, "value_yesterday_kr", 0.0)
        if y:
            lines.append(f"**I går:** {y:.2f} kr tjent/sparet.")
        gc = self.grid_charge_kwh_today
        if gc >= 0.05:
            avg = self.grid_charge_cost_today_kr / gc
            lines.append(f"**I nat:** ladede {gc:.1f} kWh fra nettet til snit {avg:.2f} kr/kWh (planlagt billig-ladning).")
        else:
            lines.append("**I nat:** ingen net-ladning — batteriet/solen dækkede huset.")
        av = getattr(self, "avoidable_grid_kwh_today", 0.0)
        if av >= 0.3:
            lines.append(
                f"⚠️ {av:.1f} kWh vurderet undgåelig net-import efter fradrag af "
                "EV, fysisk afladningsgrænse, sikkerhed og gyldig reserve."
            )
        st = self.site_state
        if st is not None and st.battery_soc_pct is not None:
            lines.append(f"**Batteri nu:** {st.battery_soc_pct:.0f} %.")
        if st is not None and st.solar_slots:
            kwh = sum(
                s.pv_estimate_kwh for s in st.solar_slots
                if s.start.astimezone(now_local.tzinfo).date() == today
            )
            conf = getattr(self, "_forecast_confidence", 1.0)
            lines.append(f"**Solprognose i dag:** ~{kwh:.0f} kWh (tillid {conf:.2f}).")
        plan = self.control_plan
        if plan is not None and plan.schedule:
            counts: dict[str, int] = {}
            for t in plan.schedule:
                counts[t.action] = counts.get(t.action, 0) + 1
            bits = [f"{counts[a]} t {label}" for a, label in
                    (("GRID_CHARGE", "net-ladning"), ("SOLAR_CHARGE", "sol-ladning"),
                     ("EXPORT", "salg"), ("DISCHARGE", "afladning")) if counts.get(a)]
            if bits:
                lines.append("**Plan i dag:** " + ", ".join(bits) + ".")
        try:
            from homeassistant.components import persistent_notification
            persistent_notification.async_create(
                self.hass, "\n\n".join(lines) or "Ingen data endnu.",
                title="Wattson morgen-status",
                notification_id=f"wattson_digest_{self.config_entry.entry_id}",
            )
        except Exception:  # noqa: BLE001
            pass

    def _ev_soak_ramp_step(self, now, *, was_active: bool, grid_import_w, battery_power_w, ev_max_amps: int) -> int:
        """One hill-climb step of the EV curtailment-soak offered current (called only while
        the gate is open). ``was_active`` = the soak ran last tick; on the engage EDGE
        (was_active False) it starts fresh at 6 A, otherwise it ramps against the OVERSHOOT
        signal: +2 A once the step interval elapses while there is no overshoot, -2 A when
        overshoot persists past the debounce, floored at 6 A, capped at ``ev_max_amps``.

        OVERSHOOT = grid import > EV_SOAK_IMPORT_W OR battery DISCHARGE > EV_SOAK_BATTERY_DRAW_W
        (battery_power_w > 0 == discharging). The battery term is CRITICAL (v0.24.43): in
        solar_only the discharge register is OPEN, so an over-offered car is covered by the
        PACK, not the grid — a grid-only climb never sees it and drains the pack to empty.
        With the battery term the loop settles at car ~= PV (battery ~0, grid ~0). Extracted
        so the coordinator harness can drive it over a controlled clock (also the v0.24.41
        wiring-bug guard: re-init at 6 A every tick meant it never ramped)."""
        if not was_active:
            self._ev_soak_amps = EV_SOAK_START_A
            self._ev_soak_last_step_at = now
            self._ev_soak_import_since = None
        overshoot = (
            max(0.0, grid_import_w or 0.0) > EV_SOAK_IMPORT_W
            or (battery_power_w or 0.0) > EV_SOAK_BATTERY_DRAW_W
        )
        if overshoot:
            if self._ev_soak_import_since is None:
                self._ev_soak_import_since = now
        else:
            self._ev_soak_import_since = None
        import_persistent = (
            self._ev_soak_import_since is not None
            and (now - self._ev_soak_import_since).total_seconds() >= EV_SOAK_IMPORT_HOLD_SECONDS
        )
        step_due = (
            self._ev_soak_last_step_at is None
            or (now - self._ev_soak_last_step_at).total_seconds() >= EV_SOAK_STEP_SECONDS
        )
        new_amps = ev_soak_next_amps(
            self._ev_soak_amps, importing=overshoot, import_persistent=import_persistent,
            step_due=step_due, start_a=EV_SOAK_START_A, step_a=EV_SOAK_STEP_A, max_a=ev_max_amps,
        )
        if new_amps != self._ev_soak_amps:
            self._ev_soak_amps = new_amps
            self._ev_soak_last_step_at = now
            self._ev_soak_import_since = None  # settle after any step
        return self._ev_soak_amps

    def _ev_one_phase_fallback_plan(
        self,
        ev_plan: EvPlan,
        *,
        ev_max_amps: int,
        reason: str,
    ) -> EvPlan:
        """Keep the same solar power budget while safely falling back to one phase."""
        currents = ev_plan.desired_circuit_currents or (0, 0, 0)
        one_phase_amps = max(6, min(int(ev_max_amps), sum(max(0, int(a)) for a in currents)))
        return replace(
            ev_plan,
            reason=f"{ev_plan.reason} | {reason}",
            desired_enabled=True,
            desired_amps=one_phase_amps,
            desired_circuit_currents=(one_phase_amps, 0, 0),
            desired_phase_mode="auto_phase",
            desired_action="resume",
        )

    def _apply_ev_phase_transition(
        self,
        ev_plan: EvPlan,
        *,
        now: datetime,
        ev_max_amps: int,
    ) -> EvPlan:
        """Verify a solar 1-to-3-phase change once per physical EV session."""
        status = (self.site_state.easee_status or "").lower()
        session = getattr(self, "_ev_session", None)
        if session is None:
            session = EvSessionContext(
                connected=status not in {"", "disconnected", "unknown", "unavailable"},
                phase_capability=(
                    EvPhaseCapability.SINGLE_PHASE
                    if getattr(self, "_ev_single_phase_session_locked", False)
                    else EvPhaseCapability.UNKNOWN
                ),
                last_session_kwh=getattr(self, "_ev_phase_session_last_kwh", None),
            )
            self._ev_session = session
        new_session = session.observe(
            status=status,
            session_kwh=self.site_state.easee_session_kwh,
            power_w=self.site_state.easee_power_w,
            now=now,
            one_phase_ceiling_w=EV_SINGLE_PHASE_OBSERVED_CEILING_W,
        )
        self._sync_ev_session_compatibility_fields()
        if new_session:
            self._reset_ev_phase_transition_state()
        if status == "disconnected":
            self._reset_ev_phase_transition_state()
            return ev_plan

        wants_charge = bool(
            ev_plan.desired_enabled is True
            and ev_plan.desired_action == "resume"
            and ev_plan.desired_circuit_currents is not None
        )
        if ev_plan.mode != EV_MODE_SOLAR_ONLY and not ev_plan.solar_opportunity:
            self._ev_phase_transition_state = "idle"
            self._ev_phase_transition_started_at = None
            self._ev_phase_transition_pause_at = None
            self._ev_phase_transition_failures = 0
            self._ev_phase_transition_cooldown_until = None
            return self._apply_ev_full_power_recovery(ev_plan, now=now, ev_max_amps=ev_max_amps)
        if not wants_charge:
            self._ev_phase_transition_state = (
                "session_single_phase" if session.single_phase_locked else "idle"
            )
            self._ev_phase_transition_started_at = None
            self._ev_phase_transition_pause_at = None
            if not session.single_phase_locked:
                self._ev_phase_transition_failures = 0
            return ev_plan

        currents = ev_plan.desired_circuit_currents or (0, 0, 0)
        wants_three_phase = currents[1] > 0 and currents[2] > 0
        if not wants_three_phase:
            self._ev_phase_transition_started_at = None
            self._ev_phase_transition_pause_at = None
            self._ev_phase_transition_state = (
                "session_single_phase" if session.single_phase_locked else "single_phase"
            )
            if not session.single_phase_locked:
                self._ev_phase_transition_failures = 0
            return ev_plan
        if session.single_phase_locked:
            self._ev_phase_transition_state = "session_single_phase"
            self._ev_phase_transition_started_at = None
            self._ev_phase_transition_pause_at = None
            return self._ev_one_phase_fallback_plan(
                ev_plan,
                ev_max_amps=ev_max_amps,
                reason="three-phase unsupported for current EV session; using one-phase fallback",
            )

        desired_amps = max(1, int(ev_plan.desired_amps or min(currents)))
        expected_three_phase_w = desired_amps * 3 * 230.0
        measured_power_w = max(0.0, self.site_state.easee_power_w or 0.0)
        power_stale = bool(
            self.mapping
            and self.mapping.easee_power_entity
            and self.mapping.easee_power_entity in self.site_state.ev_stale_entities
        )
        three_phase_confirmed = bool(
            not power_stale
            and measured_power_w
            >= expected_three_phase_w * EV_PHASE_TRANSITION_POWER_RATIO
        )
        if three_phase_confirmed:
            session.mark_three_phase(now)
            self._sync_ev_session_compatibility_fields()
            self._ev_phase_transition_state = "three_phase"
            self._ev_phase_transition_started_at = None
            self._ev_phase_transition_pause_at = None
            self._ev_phase_transition_failures = 0
            return ev_plan
        if self._ev_phase_transition_state == "three_phase":
            # Once physically proved, ordinary solar/current transients must not
            # start a new pause cycle. A real one-phase plan or disconnect resets it.
            return ev_plan

        if self._ev_phase_transition_state == "restart_pause":
            pause_at = self._ev_phase_transition_pause_at or now
            if (now - pause_at).total_seconds() < EV_PHASE_TRANSITION_PAUSE_SECONDS:
                return replace(
                    ev_plan,
                    reason=f"{ev_plan.reason} | controlled pause before three-phase retry",
                    desired_enabled=None,
                    desired_action="pause",
                )
            self._ev_phase_transition_state = "retrying_three_phase"
            self._ev_phase_transition_started_at = now
            self._ev_phase_transition_pause_at = None
            return replace(
                ev_plan,
                reason=f"{ev_plan.reason} | retrying verified three-phase transition",
            )

        if self._ev_phase_transition_state not in {
            "requesting_three_phase",
            "retrying_three_phase",
        }:
            self._ev_phase_transition_state = "requesting_three_phase"
            self._ev_phase_transition_started_at = now
            self._ev_phase_transition_failures = 0
            return replace(
                ev_plan,
                reason=f"{ev_plan.reason} | requesting verified three-phase transition",
            )

        started_at = self._ev_phase_transition_started_at or now
        if power_stale:
            return replace(
                ev_plan,
                reason=f"{ev_plan.reason} | holding three-phase offer for fresh power telemetry",
            )
        if (now - started_at).total_seconds() < EV_PHASE_TRANSITION_VERIFY_SECONDS:
            return replace(
                ev_plan,
                reason=f"{ev_plan.reason} | verifying three-phase response",
            )

        self._ev_phase_transition_failures += 1
        if self._ev_phase_transition_failures < EV_PHASE_TRANSITION_MAX_ATTEMPTS:
            self._ev_phase_transition_state = "restart_pause"
            self._ev_phase_transition_started_at = None
            self._ev_phase_transition_pause_at = now
            return replace(
                ev_plan,
                reason=f"{ev_plan.reason} | first three-phase response failed; controlled retry",
                desired_enabled=None,
                desired_action="pause",
            )

        session.mark_single_phase(now)
        self._sync_ev_session_compatibility_fields()
        self._ev_phase_transition_state = "session_single_phase"
        self._ev_phase_transition_started_at = None
        self._ev_phase_transition_pause_at = None
        self._ev_phase_transition_cooldown_until = None
        return self._ev_one_phase_fallback_plan(
            ev_plan,
            ev_max_amps=ev_max_amps,
            reason="two verified three-phase attempts failed; current EV session locked to one phase",
        )

    def _ev_tn_phase_currents(self, now: datetime) -> tuple[float, float, float] | None:
        entity = getattr(self.mapping, "easee_power_entity", None)
        states = getattr(self.hass, "states", None)
        if not entity or not entity.endswith("_power") or states is None:
            return None
        prefix = entity[:-6]
        status = states.get(f"{prefix}_status")
        current = states.get(f"{prefix}_current")
        if status is None or current is None or str(status.attributes.get("state_outputPhase")) != "30":
            return None
        reported = getattr(current, "last_reported", None) or current.last_updated
        # Easee emits unchanged RMS currents roughly every fifteen minutes.
        if not 0 <= now.timestamp() - reported.timestamp() <= 1200:
            return None
        recovery = self._ev_session.full_power_recovery
        if recovery.resumed_at and reported.timestamp() < datetime.fromisoformat(recovery.resumed_at).timestamp():
            return None
        return tn_phase_currents(current.attributes)

    def _apply_ev_full_power_recovery(self, ev: EvPlan, *, now: datetime, ev_max_amps: int) -> EvPlan:
        session = self._ev_session
        recovery = session.full_power_recovery
        previous = recovery.as_dict()
        paused_until = getattr(self, "pause_until", None)
        active_control = bool(getattr(self, "ev_control_enabled", True)
            and getattr(self, "automation_enabled", True)
            and not getattr(self, "shadow_mode", False)
            and not (paused_until and paused_until.timestamp() > now.timestamp()))
        eligible = bool(ev.mode == EV_MODE_SCHEDULED_CHEAPEST and session.vehicle == "niro"
                        and active_control and session.connected and not session.single_phase_locked
                        and not ev.solar_opportunity
                        and ev.desired_circuit_currents == (ev_max_amps,) * 3
                        and getattr(self, "ev_override", EV_OVERRIDE_AUTO) == EV_OVERRIDE_AUTO)
        state = self.site_state
        fresh = bool(state.easee_online and not state.ev_issues and not state.ev_missing_entities
                     and self.mapping.easee_power_entity not in state.ev_stale_entities)
        adjusted = recovery.adjust(ev, now=now, eligible=eligible,
            power_w=state.easee_power_w, fresh=fresh, currents=self._ev_tn_phase_currents(now),
            amps=ev_max_amps, soc=state.ev_soc_pct)
        if previous != recovery.as_dict():
            session.dirty = True
            if recovery.state == "recovered":
                session.energy.full_power_kw = max(session.energy.full_power_kw, (state.easee_power_w or 0) / 1000)
                self._pending_replan_reason = "ev_full_power_restored"
            elif recovery.state in {"failed", "pause_failed", "power_limited"}:
                self._pending_replan_reason = "ev_full_power_degraded"
        return adjusted

    def _update_ev_solar_grid_budget(self, now: datetime) -> bool:
        """Integrate grid-backed solar-EV energy and enforce an hourly cap."""
        local_hour = dt_util.as_local(now).replace(minute=0, second=0, microsecond=0)
        if self._ev_solar_grid_budget_hour != local_hour:
            self._ev_solar_grid_budget_hour = local_hour
            self._ev_solar_grid_budget_kwh = 0.0
            self._ev_solar_grid_budget_last_tick = now
        last = self._ev_solar_grid_budget_last_tick
        self._ev_solar_grid_budget_last_tick = now
        if last is None:
            return False
        dt_hours = (now - last).total_seconds() / 3600.0
        if dt_hours <= 0.0 or dt_hours > VALUE_MAX_TICK_SECONDS / 3600.0:
            return self._ev_solar_grid_budget_kwh >= EV_SOLAR_GRID_BUDGET_KWH
        if (
            self.ev_mode == EV_MODE_SOLAR_ONLY
            and (self.site_state.easee_power_w or 0.0) >= 500.0
        ):
            grid_backed_w = min(
                max(0.0, self.site_state.easee_power_w or 0.0),
                max(0.0, self.site_state.grid_import_power_w or 0.0),
            )
            self._ev_solar_grid_budget_kwh += grid_backed_w * dt_hours / 1000.0
        return self._ev_solar_grid_budget_kwh >= EV_SOLAR_GRID_BUDGET_KWH

    def _apply_ev_solar_session_hysteresis(
        self,
        ev_plan: EvPlan,
        *,
        now: datetime,
        runtime_state: str,
        grid_budget_exhausted: bool,
    ) -> EvPlan:
        """Keep cloud dips, stop sustained support, and require stable restart sun."""
        if self.ev_mode != EV_MODE_SOLAR_ONLY and not ev_plan.solar_opportunity:
            self._ev_solar_surplus_since = None
            self._ev_solar_deficit_since = None
            return ev_plan
        if runtime_state == "disconnected":
            # A controlled Easee config-entry reload makes its entities briefly
            # unavailable. Preserve already-proven solar surplus through that
            # short recovery window so transport repair cannot impose a fresh
            # three-minute solar wait after the charger comes back.
            in_reload_grace = bool(
                self._ev_transport_reload_grace_until is not None
                and now < self._ev_transport_reload_grace_until
            )
            if not in_reload_grace:
                self._ev_solar_surplus_since = None
                self._ev_solar_deficit_since = None
            return ev_plan

        base_wants_charge = bool(
            ev_plan.desired_enabled is True and ev_plan.desired_action == "resume"
        )
        physically_charging = bool(
            runtime_state == "charging"
            or (self.site_state.easee_power_w or 0.0) >= 500.0
        )
        if base_wants_charge:
            self._ev_solar_deficit_since = None
            if self._ev_solar_surplus_since is None:
                self._ev_solar_surplus_since = now
        else:
            self._ev_solar_surplus_since = None
            if physically_charging and self._ev_solar_deficit_since is None:
                self._ev_solar_deficit_since = now

        deficit_elapsed = (
            (now - self._ev_solar_deficit_since).total_seconds()
            if self._ev_solar_deficit_since is not None
            else None
        )
        surplus_elapsed = (
            (now - self._ev_solar_surplus_since).total_seconds()
            if self._ev_solar_surplus_since is not None
            else None
        )
        if grid_budget_exhausted and self._ev_solar_budget_recovery_ready(
            ev_plan,
            surplus_elapsed_seconds=surplus_elapsed,
        ):
            # The hourly budget protects against real grid-backed EV charging; it
            # must not keep the car stopped after clean PV export has recovered.
            self._ev_solar_grid_budget_kwh = 0.0
            self._ev_solar_grid_budget_last_tick = now
            grid_budget_exhausted = False
        action = _ev_solar_session_action(
            base_wants_charge=base_wants_charge,
            physically_charging=physically_charging,
            deficit_elapsed_seconds=deficit_elapsed,
            surplus_elapsed_seconds=surplus_elapsed,
            grid_budget_exhausted=grid_budget_exhausted,
        )
        if ev_plan.solar_opportunity and action == "hold":
            # Opportunistic charging must back off without borrowing the house
            # battery; cloud bridging remains exclusive to pure-solar mode.
            action = "pause"
        if action == "resume":
            return ev_plan
        if action == "hold":
            if self._last_ev_amps is None:
                return replace(
                    ev_plan,
                    reason=f"{ev_plan.reason} | Holder session gennem kort soldyk",
                    desired_enabled=None,
                    desired_amps=None,
                    desired_circuit_currents=None,
                    desired_phase_mode=None,
                    desired_action=None,
                )
            return replace(
                ev_plan,
                reason=f"{ev_plan.reason} | Holder session gennem kort soldyk",
                desired_enabled=True,
                desired_amps=self._last_ev_amps,
                desired_circuit_currents=self._last_ev_currents,
                desired_phase_mode="auto_phase",
                desired_action="resume",
            )
        if grid_budget_exhausted:
            reason = (
                f"Ren sol netbudget {self._ev_solar_grid_budget_kwh:.2f}/"
                f"{EV_SOLAR_GRID_BUDGET_KWH:.2f} kWh brugt; pauser til næste time"
            )
        elif action == "wait":
            reason = (
                f"{ev_plan.reason} | Afventer "
                f"{EV_SOLAR_RESTART_SURPLUS_SECONDS // 60} min stabilt soloverskud"
            )
        else:
            reason = (
                f"{ev_plan.reason} | Vedvarende underskud i "
                f"{EV_SOLAR_STOP_DEFICIT_SECONDS // 60} min; pauser ren-sol-ladning"
            )
        return replace(
            ev_plan,
            reason=reason,
            desired_enabled=None,
            desired_amps=None,
            desired_circuit_currents=None,
            desired_phase_mode=None,
            desired_action="pause",
        )

    def _ev_solar_budget_recovery_ready(
        self,
        ev_plan: EvPlan,
        *,
        surplus_elapsed_seconds: float | None,
    ) -> bool:
        """Release a tripped solar-only grid budget only on independently measured PV.

        A stable planner surplus alone is insufficient: require fresh grid and
        battery telemetry, near-zero grid import, no battery discharge, and net
        export sufficient for the actual per-phase EV offer.
        """
        if (
            ev_plan.desired_enabled is not True
            or ev_plan.desired_action != "resume"
            or surplus_elapsed_seconds is None
            or surplus_elapsed_seconds < EV_SOLAR_RESTART_SURPLUS_SECONDS
            or self.mapping is None
        ):
            return False
        stale = set(self.site_state.ev_stale_entities)
        grid_entity = self.mapping.grid_power_entity
        battery_entity = self.mapping.battery_power_entity
        if not grid_entity or not battery_entity or grid_entity in stale or battery_entity in stale:
            return False
        if self.site_state.grid_import_power_w > EV_SUPPORT_GRID_IMPORT_W:
            return False
        if max(0.0, self.site_state.battery_power_w) > EV_SUPPORT_BATTERY_DRAW_W:
            return False
        currents = ev_plan.desired_circuit_currents
        if currents is None:
            return False
        offered_power_w = sum(max(0, int(current)) for current in currents) * 230.0
        return offered_power_w > 0 and self.site_state.grid_export_power_w >= offered_power_w

    def _update_self_consumption_watchdog(
        self,
        battery_plan: BatteryPlan,
        *,
        now: datetime,
    ) -> bool:
        """Latch recovery from full-pack curtailment until the export block ends."""
        conservative_pv_w = _conservative_current_solar_w(self.site_state)
        sunny_enough = conservative_pv_w >= (
            max(0.0, self.site_state.load_power_w)
            + SELF_CONSUMPTION_WATCHDOG_SURPLUS_W
        )
        export_blocked = battery_plan.strategy == "BLOCK_NEGATIVE_EXPORT"
        if not export_blocked or not sunny_enough:
            self._self_consumption_watchdog_since = None
            self._self_consumption_watchdog_active = False
            return False
        if self._self_consumption_watchdog_active:
            return True
        stalled = bool(
            self.site_state.grid_import_power_w >= 300.0
            and abs(self.site_state.battery_power_w or 0.0) < 200.0
        )
        if not stalled:
            self._self_consumption_watchdog_since = None
            return False
        if self._self_consumption_watchdog_since is None:
            self._self_consumption_watchdog_since = now
            return False
        if (
            now - self._self_consumption_watchdog_since
        ).total_seconds() >= SELF_CONSUMPTION_WATCHDOG_SECONDS:
            self._self_consumption_watchdog_active = True
        return self._self_consumption_watchdog_active

    def _update_avoidable_import_watchdog(
        self,
        battery_plan: BatteryPlan,
        *,
        slot: SlotPlan | None,
        safe_reasons: list[str],
        now: datetime,
    ) -> float | None:
        """Independently release one native step when holding is not valuable."""
        recovery_floor = getattr(slot, "reserve_floor_cap_pct", None)
        planned_floor = getattr(slot, "tou_floor_pct", None)
        hard_floor = getattr(slot, "reserve_hard_floor_pct", None)
        learned_floor = getattr(slot, "reserve_learned_floor_pct", None)
        base_floor = max(
            float(hard_floor or 0.0),
            float(learned_floor or recovery_floor or hard_floor or 0.0),
        )
        excluded_strategies = {
            "GRID_CHARGE",
            "ABSORB_NEGATIVE",
            "OVERRIDE_CHARGE",
            "OVERRIDE_SOLAR_CHARGE",
            "OVERRIDE_HOLD",
            "HOLD",
            "HOLD_FULL",
            "PROTECT",
        }
        excluded = bool(
            slot is None
            or getattr(slot, "peak_charge_goal", False)
            or self.site_state is None
            or planned_floor is None
            or safe_reasons
            or float(getattr(slot, "total_import_price", 0.0) or 0.0) <= 0.0
            or max(0.0, self.site_state.easee_power_w or 0.0) >= 200.0
            or battery_plan.strategy in excluded_strategies
        )
        estimated_starts = {
            price_slot.start
            for price_slot in (self.site_state.price_slots if self.site_state else [])
            if price_slot.estimated
        }
        step_kwh = (
            max(0.1, float(self.effective_battery_capacity_kwh)) * 0.05
            if hasattr(self, "_battery_model")
            else 0.5
        )
        watchdog_capacity_kwh = (
            float(self.effective_battery_capacity_kwh)
            if hasattr(self, "_battery_model")
            else 10.0
        )
        keep_step, counterfactual_value_kr, destination_at, _destination_price = (
            _live_reserve_step_counterfactual(
                tuple(self._day_plan.tasks) if getattr(self, "_day_plan", None) else (),
                now=now,
                current_price=float(getattr(slot, "total_import_price", 0.0) or 0.0),
                hold_margin=float(getattr(self, "reserve_hold_margin", RESERVE_HOLD_MARGIN)),
                step_kwh=step_kwh,
                available_above_base_kwh=max(
                    0.0,
                    (float(self.site_state.battery_soc_pct) - base_floor)
                    / 100.0 * watchdog_capacity_kwh,
                ),
                protected_reserve_kwh=max(
                    0.0,
                    (float(planned_floor) - base_floor)
                    / 100.0 * watchdog_capacity_kwh,
                ),
                estimated_starts=estimated_starts,
            )
            if not excluded
            else (False, 0.0, None, None)
        )
        self._avoidable_import_watchdog_counterfactual_value_kr = counterfactual_value_kr
        self._avoidable_import_watchdog_destination_at = destination_at
        release_candidate = bool(
            not excluded
            and float(planned_floor) > base_floor + 0.1
            and not keep_step
        )
        if not release_candidate:
            self._avoidable_import_watchdog_since = None
            self._avoidable_import_watchdog_active_until = None
            self._avoidable_import_watchdog_active = False
            self._avoidable_import_watchdog_reason = (
                "economically_valid_future_deficit" if keep_step else "inactive"
            )
            return None

        release_floor = max(
            base_floor,
            float(planned_floor) - 5.0,
        )

        if (
            self._avoidable_import_watchdog_active_until is not None
            and now < self._avoidable_import_watchdog_active_until
        ):
            self._avoidable_import_watchdog_active = True
            self._avoidable_import_watchdog_reason = "released_one_native_step"
            return release_floor

        # Never restore a released floor above the SOC already reached. Doing
        # so would recreate the import merely to "catch up" to the old reserve.
        if (
            self._avoidable_import_watchdog_active_until is not None
            and self.site_state.battery_soc_pct
            < float(planned_floor) - AVOIDABLE_IMPORT_WATCHDOG_SOC_TOLERANCE_PCT
        ):
            self._avoidable_import_watchdog_active_until = now + timedelta(
                seconds=AVOIDABLE_IMPORT_WATCHDOG_HOLD_SECONDS
            )
            self._avoidable_import_watchdog_active = True
            self._avoidable_import_watchdog_reason = "released_one_native_step_no_catchup"
            return release_floor

        self._avoidable_import_watchdog_active_until = None
        self._avoidable_import_watchdog_active = False
        stalled = bool(
            self.site_state.grid_import_power_w >= AVOIDABLE_IMPORT_WATCHDOG_GRID_W
            and abs(self.site_state.battery_power_w or 0.0)
            < AVOIDABLE_IMPORT_WATCHDOG_BATTERY_IDLE_W
            and self.site_state.battery_soc_pct
            > base_floor + AVOIDABLE_IMPORT_WATCHDOG_SOC_TOLERANCE_PCT
        )
        if not stalled:
            self._avoidable_import_watchdog_since = None
            self._avoidable_import_watchdog_reason = "waiting_for_import_stall"
            return None
        if self._avoidable_import_watchdog_since is None:
            self._avoidable_import_watchdog_since = now
            self._avoidable_import_watchdog_reason = "timing_import_stall"
            return None
        if (
            now - self._avoidable_import_watchdog_since
        ).total_seconds() < AVOIDABLE_IMPORT_WATCHDOG_SECONDS:
            return None
        self._avoidable_import_watchdog_active = True
        self._avoidable_import_watchdog_active_until = now + timedelta(
            seconds=AVOIDABLE_IMPORT_WATCHDOG_HOLD_SECONDS
        )
        self._avoidable_import_watchdog_reason = "released_one_native_step"
        return release_floor

    def _update_discharge_budget_floor(
        self,
        battery_plan: BatteryPlan,
        *,
        slot: SlotPlan | None,
        safe_reasons: list[str],
        now: datetime,
        min_soc: float,
    ) -> float | None:
        """Open one measured, value-safe native step when a slot budget runs out."""
        excluded_strategies = {
            "GRID_CHARGE",
            "ABSORB_NEGATIVE",
            "OVERRIDE_CHARGE",
            "OVERRIDE_SOLAR_CHARGE",
            "OVERRIDE_HOLD",
            "HOLD",
            "HOLD_FULL",
            "PROTECT",
        }
        eligible = bool(
            slot is not None
            and self.site_state is not None
            and slot.discharge_extension_allowed
            and not safe_reasons
            and battery_plan.strategy not in excluded_strategies
            and max(0.0, self.site_state.easee_power_w or 0.0) < 200.0
            and slot.total_import_price > 0.0
        )
        if not eligible:
            self._discharge_budget_slot_start = None
            self._discharge_budget_floor_pct = None
            self._discharge_budget_import_since = None
            self._discharge_budget_last_step_at = None
            return None

        if self._discharge_budget_slot_start != slot.start:
            self._discharge_budget_slot_start = slot.start
            self._discharge_budget_floor_pct = float(slot.tou_floor_pct)
            self._discharge_budget_import_since = None
            self._discharge_budget_last_step_at = None

        current_floor = float(self._discharge_budget_floor_pct or slot.tou_floor_pct)
        protected_floor = max(
            float(min_soc),
            float(slot.reserve_floor_cap_pct or min_soc),
            float(slot.tou_floor_pct) - DISCHARGE_BUDGET_NATIVE_STEP_PCT,
        )
        if current_floor < float(slot.tou_floor_pct) - 0.1:
            # Never raise a released floor again within the same physical slot.
            return current_floor

        stalled_at_budget = bool(
            self.site_state.grid_import_power_w >= AVOIDABLE_IMPORT_WATCHDOG_GRID_W
            and abs(self.site_state.battery_power_w or 0.0)
            < AVOIDABLE_IMPORT_WATCHDOG_BATTERY_IDLE_W
            and self.site_state.battery_soc_pct
            <= current_floor + AVOIDABLE_IMPORT_WATCHDOG_SOC_TOLERANCE_PCT
            and current_floor > protected_floor + 0.1
        )
        if not stalled_at_budget:
            self._discharge_budget_import_since = None
            return None
        if self._discharge_budget_import_since is None:
            self._discharge_budget_import_since = now
            return None
        if (
            now - self._discharge_budget_import_since
        ).total_seconds() < DISCHARGE_BUDGET_IMPORT_SECONDS:
            return None
        if (
            self._discharge_budget_last_step_at is not None
            and (now - self._discharge_budget_last_step_at).total_seconds()
            < DISCHARGE_BUDGET_STEP_SECONDS
        ):
            return None
        self._discharge_budget_floor_pct = max(
            protected_floor,
            current_floor - DISCHARGE_BUDGET_NATIVE_STEP_PCT,
        )
        self._discharge_budget_last_step_at = now
        self._discharge_budget_import_since = None
        return self._discharge_budget_floor_pct

    def _reset_control_fingerprints(self) -> None:
        """Force the next active tick to re-assert both physical plans."""
        self._last_ev_fp = None
        self._last_ev_amps = None
        self._last_ev_currents = None
        self._battery_mode_applied = None
        self._battery_mode_at = None
        self._battery_mode_strategy = None

    async def _async_neutralize_control(
        self,
        *,
        battery: bool,
        ev: bool,
        reason: str,
    ) -> None:
        """Put controlled hardware in a deterministic neutral state before stopping writes."""
        runtime = getattr(self, "_actuator_runtime", None)
        if runtime is not None:
            for enabled, device, controller in (
                (battery, "battery", self._klatremis), (ev, "ev", self._easee)):
                if enabled:
                    controller.commands.invalidate()
                    await runtime.close(device)
        mapping = self.mapping or build_entity_mapping(merged_entry_config(self.config_entry))
        now = dt_util.utcnow()
        actions: list[str] = []
        if battery:
            neutral = BatteryPlan(
                strategy="NEUTRAL",
                reason=f"Neutralized before {reason}",
                desired_grid_charge=False,
                desired_solar_sell=False,
                desired_energy_priority="Load first",
                desired_limit_control_mode="Zero export to CT",
                desired_export_limit_w=self._default_export_limit_w or DEFAULT_EXPORT_LIMIT_W,
                desired_charge_current_a=self.battery_charge_current,
                desired_max_charge_current_a=self.battery_charge_current,
                desired_discharge_current_a=self.battery_discharge_current,
            )
            tou_cap, tou_charge = tou_setpoint(
                neutral,
                soc_pct=self.site_state.battery_soc_pct if self.site_state else self.battery_min_soc,
                min_soc=self.battery_min_soc,
                discharge_floor=self.battery_min_soc,
                max_soc=self.battery_max_soc,
            )
            neutral = replace(
                neutral,
                desired_tou_capacity_pct=tou_cap,
                desired_tou_charge_enable=tou_charge,
            )
            try:
                actions.extend(await self._klatremis.apply_battery_plan(mapping, neutral, now))
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("Could not neutralize Deye before %s: %s", reason, err)
        if ev and self.site_state is not None:
            neutral_ev = EvPlan(
                mode="neutral",
                reason=f"Neutralized before {reason}",
                desired_enabled=False,
                desired_action="pause",
            )
            try:
                actions.extend(await self._easee.apply_ev_plan(mapping, self.site_state, neutral_ev))
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("Could not neutralize Easee before %s: %s", reason, err)
        self.last_actions = actions
        self._reset_control_fingerprints()

    async def async_pause(self, minutes: int = 60) -> None:
        clamped = max(OVERRIDE_MIN_MINUTES, min(OVERRIDE_MAX_MINUTES, int(minutes)))
        await self._async_neutralize_control(battery=True, ev=True, reason="pause")
        self.pause_until = dt_util.utcnow() + timedelta(minutes=clamped)
        self._persist_override_state()
        await self.async_request_refresh()

    async def async_resume(self) -> None:
        # Resume = back to the AI plan: clear the pause and any manual override.
        self.pause_until = None
        self.battery_override = BATTERY_OVERRIDE_AUTO
        self.battery_override_until = None
        self.ev_override = EV_OVERRIDE_AUTO
        self.ev_override_until = None
        self._reset_control_fingerprints()
        self._persist_override_state()
        await self.async_request_refresh()

    def _override_remaining_minutes(self, until: datetime | None) -> int | None:
        if until is None:
            return None
        remaining = (until - dt_util.utcnow()).total_seconds()
        return max(0, int(round(remaining / 60.0)))

    @property
    def battery_override_remaining_minutes(self) -> int | None:
        return self._override_remaining_minutes(self.battery_override_until)

    @property
    def ev_override_remaining_minutes(self) -> int | None:
        return self._override_remaining_minutes(self.ev_override_until)

    def _override_execution_state(self, subsystem: str) -> dict[str, Any]:
        action = self.battery_override if subsystem == "battery" else self.ev_override
        until = self.battery_override_until if subsystem == "battery" else self.ev_override_until
        if action == (BATTERY_OVERRIDE_AUTO if subsystem == "battery" else EV_OVERRIDE_AUTO):
            return {"execution_status": "inactive", "blocked_by": [], "until": None}

        blocked_by: list[str] = []
        now = dt_util.utcnow()
        if self.shadow_mode:
            blocked_by.append("shadow_mode")
        if not self.automation_enabled:
            blocked_by.append("automation_disabled")
        if self.pause_until is not None and now < self.pause_until:
            blocked_by.append("paused")
        if subsystem == "battery" and not self.battery_control_enabled:
            blocked_by.append("battery_control_disabled")
        if subsystem == "ev" and not self.ev_control_enabled:
            blocked_by.append("ev_control_disabled")
        if self.control_plan is not None and self.control_plan.safe_mode:
            blocked_by.extend(
                f"safe_mode:{reason}" for reason in self.control_plan.safe_reasons
                if reason not in {"Automation disabled"}
                and not reason.startswith("Paused until ")
            )
        if subsystem == "ev" and self.site_state is not None:
            status = (self.site_state.easee_status or "").strip().lower()
            if self.site_state.easee_online is False:
                blocked_by.append("easee_offline")
            if status in {"", "disconnected", "unknown", "unavailable"}:
                blocked_by.append("ev_disconnected")
            if (
                self.site_state.ev_issues
                or self.site_state.ev_missing_entities
                or self.site_state.ev_stale_entities
            ):
                blocked_by.append("ev_telemetry_unavailable")
        blocked_by = list(dict.fromkeys(blocked_by))
        if blocked_by:
            execution_status = "blocked"
        elif self.control_plan is None:
            execution_status = "pending"
        elif subsystem == "battery":
            expected = {
                "force_charge": "OVERRIDE_CHARGE",
                "force_charge_solar": "OVERRIDE_SOLAR_CHARGE",
                "force_discharge": "OVERRIDE_DISCHARGE",
                "force_hold": "OVERRIDE_HOLD",
            }.get(action)
            execution_status = "applied" if self.control_plan.battery.strategy == expected else "pending"
        else:
            expected = {"force_charge": "override_charge", "force_stop": "override_stop"}.get(action)
            execution_status = "applied" if self.control_plan.ev.mode == expected else "pending"
        if execution_status == "applied":
            result = self._execution_results.get(subsystem)
            if not result or result.intent_key != self._execution_intent_key(self.control_plan, subsystem):
                execution_status = "pending"
            elif not result.success:
                execution_status = "failed"
            elif subsystem == "battery":
                execution_status = ("applied" if result.physically_verified else
                                    "accepted" if result.actions or result.events else "pending")
            else:
                evidence = self._ev_charging_evidence(now)
                expected_evidence = "not_charging" if action == "force_stop" else "charging"
                execution_status = ("applied" if evidence == expected_evidence else
                                    "accepted" if result.actions or result.events else "pending")
        return {
            "execution_status": execution_status,
            "blocked_by": blocked_by,
            "until": until.isoformat() if until else None,
        }

    @property
    def battery_override_execution(self) -> dict[str, Any]:
        return self._override_execution_state("battery")

    @property
    def ev_override_execution(self) -> dict[str, Any]:
        return self._override_execution_state("ev")

    def _expire_overrides(self, now: datetime) -> None:
        """Phase E auto-resume: drop overrides whose window has elapsed."""
        expired = False
        if self.pause_until is not None and now >= self.pause_until:
            self.pause_until = None
            self._reset_control_fingerprints()
            expired = True
        if self.battery_override != BATTERY_OVERRIDE_AUTO and self.battery_override_until and now >= self.battery_override_until:
            self.battery_override = BATTERY_OVERRIDE_AUTO
            self.battery_override_until = None
            self._reset_control_fingerprints()
            expired = True
        if self.ev_override != EV_OVERRIDE_AUTO and self.ev_override_until and now >= self.ev_override_until:
            self.ev_override = EV_OVERRIDE_AUTO
            self.ev_override_until = None
            self._reset_control_fingerprints()
            expired = True
        if expired:
            self._persist_override_state()

    async def async_set_battery_override(self, action: str) -> None:
        if action not in BATTERY_OVERRIDE_OPTIONS:
            return
        self.battery_override = action
        if action == BATTERY_OVERRIDE_AUTO:
            self.battery_override_until = None
        else:
            # Setting an override is an explicit "do this now" intent; clear any
            # passive pause AND any master-lock back-off so the forced action is
            # actually applied immediately.
            self.pause_until = None
            self._battery_contended_until = None
            self.battery_contended = False
            self.contended_entities = []
            self._klatremis.reset_write_history()
            self.battery_override_until = dt_util.utcnow() + timedelta(minutes=self.override_minutes)
        self._reset_control_fingerprints()
        self._persist_override_state()
        await self.async_request_refresh()

    async def async_set_ev_override(self, action: str) -> None:
        if action not in EV_OVERRIDE_OPTIONS:
            return
        self.ev_override = action
        if action == EV_OVERRIDE_AUTO:
            self.ev_override_until = None
        else:
            self.pause_until = None
            self.ev_override_until = dt_util.utcnow() + timedelta(minutes=self.override_minutes)
        self._reset_control_fingerprints()
        self._persist_override_state()
        await self.async_request_refresh()

    async def async_set_override_minutes(self, minutes: int) -> None:
        clamped = max(OVERRIDE_MIN_MINUTES, min(OVERRIDE_MAX_MINUTES, int(minutes)))
        self.override_minutes = clamped
        now = dt_util.utcnow()
        if self.battery_override != BATTERY_OVERRIDE_AUTO:
            self.battery_override_until = now + timedelta(minutes=clamped)
        if self.ev_override != EV_OVERRIDE_AUTO:
            self.ev_override_until = now + timedelta(minutes=clamped)
        update_entry_options(self.hass, self.config_entry, **{CONF_OVERRIDE_MINUTES: clamped})
        self._persist_override_state()
        await self.async_request_refresh()

    @property
    def battery_min_soc(self) -> float:
        return float(entry_value(self.config_entry, CONF_BATTERY_MIN_SOC, DEFAULT_BATTERY_MIN_SOC))

    @property
    def battery_max_soc(self) -> float:
        return float(entry_value(self.config_entry, CONF_BATTERY_MAX_SOC, DEFAULT_BATTERY_MAX_SOC))

    @property
    def battery_care_soc(self) -> float:
        return float(entry_value(self.config_entry, CONF_BATTERY_CARE_MAX_SOC, DEFAULT_BATTERY_CARE_MAX_SOC))

    @property
    def reserve_hold_margin(self) -> float:
        return float(entry_value(self.config_entry, CONF_RESERVE_HOLD_MARGIN, RESERVE_HOLD_MARGIN))

    @property
    def ev_retune_seconds(self) -> float:
        return float(entry_value(self.config_entry, CONF_EV_RETUNE_SECONDS, EV_CURRENT_RETUNE_SECONDS))

    async def async_set_battery_min_soc(self, value: float) -> None:
        clamped = _clamp_battery_min_soc(value, self.battery_max_soc)
        update_entry_options(self.hass, self.config_entry, **{CONF_BATTERY_MIN_SOC: clamped})
        await self.async_request_refresh()

    async def async_set_battery_max_soc(self, value: float) -> None:
        clamped = _clamp_battery_max_soc(value, self.battery_min_soc)
        update_entry_options(self.hass, self.config_entry, **{CONF_BATTERY_MAX_SOC: clamped})
        await self.async_request_refresh()

    @property
    def battery_discharge_current(self) -> float:
        # Installation invariant: the physical maximum-discharge register is
        # never used as a mode switch. TOU SOC floors express hold/protect intent.
        return float(DEFAULT_BATTERY_DISCHARGE_CURRENT_A)

    async def async_set_battery_discharge_current(self, value: float) -> None:
        # Keep the legacy number entity compatible, but reject attempts to lower
        # the hard 70 A register invariant.
        update_entry_options(
            self.hass,
            self.config_entry,
            **{CONF_BATTERY_DISCHARGE_CURRENT_A: float(DEFAULT_BATTERY_DISCHARGE_CURRENT_A)},
        )
        await self.async_request_refresh()

    @property
    def battery_charge_current(self) -> float:
        return float(entry_value(self.config_entry, CONF_BATTERY_CHARGE_CURRENT_A, DEFAULT_BATTERY_CHARGE_CURRENT_A))

    async def async_set_battery_charge_current(self, value: float) -> None:
        update_entry_options(self.hass, self.config_entry, **{CONF_BATTERY_CHARGE_CURRENT_A: float(value)})
        await self.async_request_refresh()

    async def async_set_master_lock_enabled(self, enabled: bool) -> None:
        self.master_lock_enabled = bool(enabled)
        if not enabled:
            # Turning the lock off lifts any active back-off and re-probes.
            self._battery_contended_until = None
            self.battery_contended = False
            self.contended_entities = []
            self._klatremis.reset_write_history()
        update_entry_options(self.hass, self.config_entry, **{CONF_MASTER_LOCK_ENABLED: bool(enabled)})
        await self.async_request_refresh()

    async def async_set_ev_mode(self, mode: str) -> None:
        if mode not in EV_MODES:
            return
        if mode != self.ev_mode and mode == EV_MODE_SCHEDULED_CHEAPEST:
            now = dt_util.now()
            deadline = self._ev_session.deadline_at
            if deadline is None or deadline.timestamp() <= now.timestamp():
                self._ev_session.set_deadline(now, self.ev_ready_hour, rearm=True)
        self._pending_replan_reason = "ev_mode_changed"
        self.ev_mode = mode
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_MODE_DEFAULT: mode})
        await self.async_request_refresh()

    async def async_set_ev_window_start(self, hour: int) -> None:
        self.ev_window_start = int(hour)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_WINDOW_START: int(hour)})
        await self.async_request_refresh()

    async def async_set_ev_window_end(self, hour: int) -> None:
        self.ev_window_end = int(hour)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_WINDOW_END: int(hour)})
        await self.async_request_refresh()

    async def async_set_ev_ready_hour(self, hour: int) -> None:
        self.ev_ready_hour = int(hour)
        self._ev_session.set_deadline(dt_util.now(), int(hour), rearm=True)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_READY_HOUR: int(hour)})
        await self.async_request_refresh()

    @property
    def ev_vehicle_profile(self) -> str:
        return str(entry_value(self.config_entry, "ev_vehicle_profile", "auto"))

    async def async_set_ev_vehicle_profile(self, profile: str) -> None:
        if profile not in {"auto", "niro", "other"}:
            return
        if profile != self.ev_vehicle_profile:
            self._ev_session.reset_vehicle_energy(
                counter_kwh=self.site_state.easee_session_kwh if self.site_state else None,
                now=dt_util.now())
            self._ev_minimum_recovery = None
            await self._ev_minimum_recovery_store.async_remove()
            self._ev_session.notifications = []
            self._ev_session.dirty = True
        self._ev_applied_vehicle_profile = profile
        update_entry_options(self.hass, self.config_entry, ev_vehicle_profile=profile)
        self._last_ev_fp = None
        await self.async_request_refresh()

    @property
    def ev_energy_request_kwh(self) -> float:
        nominal = int(entry_value(self.config_entry, CONF_EV_MAX_AMPS, DEFAULT_EV_MAX_AMPS)) * 0.69
        hours = int(entry_value(self.config_entry, CONF_EV_REQUIRED_HOURS, DEFAULT_EV_REQUIRED_HOURS))
        return float(entry_value(self.config_entry, "ev_energy_request_kwh", nominal * hours))

    async def async_set_ev_energy_request_kwh(self, value: float) -> None:
        update_entry_options(self.hass, self.config_entry, ev_energy_request_kwh=max(0.0, min(100.0, value)))
        await self.async_request_refresh()

    def _update_ev_energy_state(self, now: datetime) -> None:
        session, state = self._ev_session, self.site_state
        session.set_deadline(now, self.ev_ready_hour)
        sample_at = state.ev_soc_sample_at
        if self.mapping.ev_soc_entity == DEFAULT_EV_SOC_ENTITY:
            # The backend timestamp describes the car observation; HA's entity
            # timestamp can merely describe restoration or attribute changes.
            backend = self.hass.states.get("sensor.niro_last_updated_at")
            sample_at = None
            if backend and backend.state not in {"unknown", "unavailable"}:
                try:
                    parsed = dt_util.parse_datetime(backend.state)
                except (TypeError, ValueError):
                    parsed = None
                if parsed is not None and parsed.tzinfo is not None:
                    sample_at = parsed
        profile = self.ev_vehicle_profile
        if profile != getattr(self, "_ev_applied_vehicle_profile", profile):
            session.reset_vehicle_energy(counter_kwh=state.easee_session_kwh, now=now)
            self._ev_minimum_recovery = None
            self._last_ev_fp = None
            self._pending_replan_reason = "ev_vehicle_changed"
        self._ev_applied_vehicle_profile = profile
        requested_energy = self.ev_energy_request_kwh
        if requested_energy != getattr(self, "_ev_applied_energy_request_kwh", requested_energy):
            self._pending_replan_reason = "ev_energy_request_changed"
        self._ev_applied_energy_request_kwh = requested_energy
        fresh_sample = sample_at is not None and 0 <= now.timestamp() - sample_at.timestamp() <= 12000
        anchor_at = (datetime.fromisoformat(session.energy.anchor_at)
                     if session.energy.has_soc_anchor else None)
        retained_anchor = bool(anchor_at and anchor_at.timestamp() <= now.timestamp())
        scheduled_cheapest = self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST
        plug = self.hass.states.get("binary_sensor.niro_ev_battery_plug")
        plug_reported_at = (getattr(plug, "last_reported", None)
                            or getattr(plug, "last_updated", None)) if plug else None
        plug_fresh = bool(
            plug and plug.state in {"on", "off"} and plug_reported_at
            and 0 <= now.timestamp() - plug_reported_at.timestamp() <= 12000
        )
        niro_plugged = bool(plug_fresh and plug.state == "on")
        if profile == "niro":
            session.vehicle = "niro" if self.mapping.ev_soc_entity == DEFAULT_EV_SOC_ENTITY else "configured"
        elif profile == "other":
            session.vehicle = "other"
        elif scheduled_cheapest and session.connected:
            # Scheduled-cheapest explicitly targets the Niro SOC. The Kia
            # integration's plug/GPS signals can lag or be wrong, so the
            # connected Easee session plus a valid SOC anchor is the authority.
            # Freshness governs new API samples, never expiry of this session's
            # previously accepted anchor and metered energy projection.
            if (fresh_sample or retained_anchor) and self.mapping.ev_soc_entity == DEFAULT_EV_SOC_ENTITY:
                session.vehicle = "niro"
            elif not fresh_sample and not retained_anchor:
                session.vehicle = "unknown"
        elif session.vehicle == "unknown" and session.connected:
            if niro_plugged and fresh_sample:
                session.vehicle = "niro"
        trusted = (scheduled_cheapest and session.connected
                   and session.allows_vehicle_soc(self.mapping.ev_soc_entity, DEFAULT_EV_SOC_ENTITY))
        # An old sample may remain an anchor once identified, but must not become
        # a fresh anchor merely because HA restarted.
        max_amps = int(entry_value(self.config_entry, CONF_EV_MAX_AMPS, DEFAULT_EV_MAX_AMPS))
        speed = float(entry_value(self.config_entry, CONF_EV_CHARGE_SPEED_PCT_H, DEFAULT_EV_CHARGE_SPEED_PCT_H))
        power_fresh = bool(state.easee_online and not state.ev_issues and
                           self.mapping.easee_power_entity not in state.ev_stale_entities)
        counter_fresh = bool(state.easee_online and not state.ev_issues and
                             self.mapping.easee_session_entity not in state.ev_stale_entities)
        before = session.energy.as_dict()
        niro_capacity = trusted and session.vehicle == "niro"
        phase_fault = niro_capacity and missing_phase(self._ev_tn_phase_currents(now), max_amps)
        capacity_soc = session.energy.estimated_soc if niro_capacity else None
        capacity_learning = not phase_fault and (capacity_soc is None or capacity_soc < 90)
        if niro_capacity and not session.single_phase_locked:
            capacity_learning &= bool(state.easee_power_w is not None
                                      and state.easee_power_w >= max_amps * 690 * .85)
        taper_learning = bool(niro_capacity and fresh_sample and not phase_fault
                              and capacity_soc is not None and capacity_soc >= 93
                              and not session.single_phase_locked)
        session.energy.observe(now=now, counter_kwh=state.easee_session_kwh,
            power_w=state.easee_power_w, telemetry_fresh=power_fresh,
            counter_fresh=counter_fresh,
            soc=state.ev_raw_soc_pct, soc_at=sample_at, soc_trusted=trusted and fresh_sample,
            nominal_kwh_per_pct=max_amps * 0.69 / max(1.0, speed),
            max_power_kw=max_amps * 0.69,
            session_started_at=session.started_at,
            full_offer=((capacity_learning or taper_learning)
                        and self.ev_mode in {EV_MODE_FULL_SPEED, EV_MODE_SCHEDULED_CHEAPEST, EV_MODE_SCHEDULED}
                        and self._last_ev_amps == max_amps
                        and self._last_ev_currents == (max_amps,) * 3
                        and self.control_plan is not None
                        and self.control_plan.ev.desired_action == "resume"
                        and not self.control_plan.ev.solar_opportunity))
        if session.energy.as_dict() != before:
            session.dirty = True
        if (before["anchor_at"] and session.energy.anchor_at != before["anchor_at"]
                and before["anchor_soc"] is not None
                and abs(session.energy.anchor_soc - before["anchor_soc"]) >= 5):
            self._pending_replan_reason = "ev_soc_corrected"
        estimate = session.energy.conservative_soc if trusted else None
        previous_valid = getattr(self, "_ev_vehicle_data_valid", None)
        self._ev_vehicle_data_valid = estimate is not None
        if previous_valid is False and self._ev_vehicle_data_valid:
            self._pending_replan_reason = "ev_vehicle_data_recovered"
            session.notifications = [code for code in session.notifications if code != "unknown_soc"]
            session.dirty = True
        data_reason = None
        other_vehicle = (not scheduled_cheapest or profile == "other"
                         or (profile == "auto" and session.vehicle == "other"))
        if estimate is None and not other_vehicle:
            if sample_at is None:
                data_reason = "vehicle_sample_missing"
            elif not fresh_sample:
                data_reason = "vehicle_sample_stale"
            elif not trusted:
                data_reason = "vehicle_not_identified"
            else:
                data_reason = "vehicle_soc_missing"
        session.update_full_goal(
            enabled=self.ev_target_soc >= 100 or self.ev_charge_until_complete,
            soc=estimate, nominal_kw=max_amps * 0.69)
        phases = 1 if session.single_phase_locked else 3
        full_power_kw = min(session.energy.full_power_kw, max_amps * 230 * phases / 1000)
        if session.full_power_recovery.limited_power_kw is not None:
            # A real unresolved fault must not promise nominal deadline capacity.
            full_power_kw = min(full_power_kw, session.full_power_recovery.limited_power_kw)
        accepted_sample_at = (datetime.fromisoformat(session.energy.anchor_at)
                              if estimate is not None and session.energy.has_soc_anchor else sample_at)
        self.site_state = replace(state, ev_soc_pct=estimate,
            ev_soc_sample_at=accepted_sample_at, ev_soc_data_reason=data_reason,
            ev_soc_source=("metered" if estimate is not None else
                           "energy_budget" if other_vehicle else "awaiting_vehicle_data"),
            ev_ac_kwh_per_pct=session.energy.ac_kwh_per_pct,
            ev_energy_rate_learned=session.energy.learned,
            ev_coverage_kwh_per_pct=session.energy.coverage_rate,
            ev_taper_power_kw=session.energy.taper_power_kw if session.energy.taper_samples >= 3 else None,
            ev_full_power_kw=full_power_kw,
            ev_session_delivered_kwh=session.energy.delivered_kwh,
            ev_unknown_budget_kwh=self.ev_energy_request_kwh,
            ev_full_goal_limit_kwh=session.full_goal_limit_kwh,
            ev_full_goal_confirmed=bool(trusted and session.energy.anchor_soc == 100),
            ev_deadline=session.deadline_at)

    @property
    def ev_charge_schedule(self) -> dict[str, Any]:
        if self.site_state is None:
            return {"hours": [], "intervals": [], "feasible": True}
        key = (self.ev_ready_hour, self.ev_target_soc, self.ev_min_soc,
               self.ev_charge_until_complete, self.ev_minimum_recovery_complete,
               repr(self.config_entry.options), repr(self.config_entry.data))
        if (getattr(self, "_ev_schedule_view_state", None) is not self.site_state
                or getattr(self, "_ev_schedule_view_key", None) != key):
            self._ev_schedule_view = self._build_ev_charge_schedule()
            self._ev_schedule_view_state = self.site_state
            self._ev_schedule_view_key = key
        view = deepcopy(self._ev_schedule_view)
        if self.site_supervisor.emergency:
            view.update(active=False, preview=True, plan_kind="blocked_preview",
                        control_blocked_by="ev_emergency_locked",
                        note="EV safety lock: manual acknowledgement required. " + view.get("note", ""))
        return view

    def _build_ev_charge_schedule(self) -> dict[str, Any]:
        state = self.site_state
        preview_soc = None
        preview_age = None
        if (self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST
                and not self._ev_session.connected
                and self.ev_vehicle_profile in {"auto", "niro"}
                and self.mapping.ev_soc_entity == DEFAULT_EV_SOC_ENTITY):
            raw_soc = state.ev_raw_soc_pct
            sample_at = state.ev_soc_sample_at
            if (isinstance(raw_soc, (int, float)) and isfinite(raw_soc)
                    and sample_at is not None and sample_at.tzinfo is not None
                    and 0 <= raw_soc <= 100):
                age = self.site_state.timestamp.timestamp() - sample_at.timestamp()
                if age >= 0:
                    preview_soc = float(raw_soc)
                    preview_age = int(age)
                    state = replace(state, ev_soc_pct=preview_soc,
                                    ev_soc_sample_at=sample_at,
                                    ev_soc_source="niro_preview")
        schedule = energy_schedule(state,
            ev_required_hours=int(entry_value(self.config_entry, CONF_EV_REQUIRED_HOURS, DEFAULT_EV_REQUIRED_HOURS)),
            ev_ready_hour=self.ev_ready_hour, ev_target_soc=self.ev_target_soc,
            ev_charge_speed_pct_h=float(entry_value(self.config_entry, CONF_EV_CHARGE_SPEED_PCT_H, DEFAULT_EV_CHARGE_SPEED_PCT_H)),
            ev_min_soc=self.ev_min_soc, ev_charge_until_complete=self.ev_charge_until_complete,
            ev_minimum_recovery_complete=self.ev_minimum_recovery_complete,
            ev_max_amps=int(entry_value(self.config_entry, CONF_EV_MAX_AMPS, DEFAULT_EV_MAX_AMPS)))
        if self._ev_session.full_power_recovery.state == "pause_failed":
            schedule.update({"active": False, "feasible": False,
                "remaining_unserved_kwh": schedule.get("required_kwh"),
                "expected_departure_soc": state.ev_soc_pct,
                "control_blocked_by": "easee_phase_pause_failed"})
        if preview_soc is not None and schedule.get("preview"):
            stale = preview_age > 12000
            schedule.update({"preview_soc_source": self.mapping.ev_soc_entity,
                             "preview_soc_age_seconds": preview_age,
                             "preview_soc_stale": stale,
                             "preview_soc_status": "stale_preview" if stale else "fresh_preview"})
            if stale:
                schedule["note"] = f"Forhåndsplan med forældet Niro-SOC ({preview_soc:.1f} %, {preview_age // 3600} t gammel); kræver frisk SOC før start. " + schedule.get("note", "")
        return schedule

    @property
    def ev_supervision_status(self) -> dict[str, Any]:
        return dict(getattr(self, "_ev_supervision_status", {"state": "pending", "checks": 0}))

    async def _async_supervise_ev(self, now: datetime) -> None:
        """Reconcile the physical charger and its plan every fifteen minutes."""
        if not self._cadence.due("ev_supervision", now.astimezone(timezone.utc), timedelta(minutes=15)):
            return
        previous = self.ev_supervision_status
        session = self._ev_session
        check = {"state": "waiting", "checks": previous.get("checks", 0) + 1,
                 "checked_at": now.isoformat(),
                 "next_check_at": datetime.fromtimestamp(now.timestamp() + 900, now.tzinfo).isoformat(),
                 "session_id": session.session_id, "mode": self.ev_mode,
                 "delivered_kwh": round(session.energy.delivered_kwh, 3),
                 "corrections": []}
        self._ev_supervision_status = check
        if (not self.ev_control_enabled or not self.automation_enabled or self.shadow_mode
                or (self.pause_until and now < self.pause_until)):
            check["state"] = "suspended"
            return
        if not session.connected or self.site_state is None or self.control_plan is None:
            check["state"] = "disconnected" if not session.connected else "initializing"
            return
        if self.control_plan.safe_mode:
            check["state"] = "site_data_unavailable"
            if previous.get("checks", 0):
                await self._async_ev_alert("plan_not_followed",
                    "Wattsons kvarterskontrol: opladning afventer valide anlægsdata. Kontroller Home Assistant og Easee.")
            return
        overview = self.ev_charge_schedule if self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST else {}
        if overview.get("waiting_for_vehicle_data") and session.energy.has_soc_anchor:
            self._update_ev_energy_state(now)
            overview = self.ev_charge_schedule
            if not overview.get("waiting_for_vehicle_data"):
                self._pending_replan_reason = "ev_supervision_soc_recovered"
                check["corrections"].append("restored_session_soc")
        check.update({"soc_source": self.site_state.ev_soc_source,
                      "deadline": overview.get("deadline"), "feasible": overview.get("feasible"),
                      "required_kwh": overview.get("required_kwh")})
        if overview.get("waiting_for_vehicle_data"):
            check["state"] = "waiting_for_vehicle_data"
            if previous.get("checks", 0):
                await self._async_ev_alert("unknown_soc",
                    "Wattsons kvarterskontrol finder intet gyldigt SOC-grundlag til ladeplanen. "
                    "Kontroller bilens login og data. Automatisk netladning afventer brugbare data.")
            return
        if self.site_state.easee_completed_stable:
            check["state"] = "complete_soc_unverified" if overview.get("goal_unverified") else "complete"
            if overview.get("goal_unverified"):
                await self._async_ev_alert("full_goal_unverified",
                    "Laderen melder opladning færdig, men bilens API har endnu ikke bekræftet 100 %. "
                    "Kontroller bilens SOC og dens egen ladegrænse.")
            return
        if overview.get("feasible") is False:
            self._pending_replan_reason = "ev_supervision_deadline_shortfall"
            check["corrections"].append("replan_requested")
            await self._async_ev_alert("deadline_shortfall",
                f"Wattsons kvarterskontrol finder, at lademålet ikke kan nås inden {overview.get('deadline')}. "
                f"Der mangler plads til {overview.get('remaining_unserved_kwh', 0):.1f} kWh. Kontroller bil og frist.")
        evidence = self._ev_charging_evidence(now)
        action = self.control_plan.ev.desired_action
        check.update({"expected_action": action, "charging_evidence": evidence})
        if previous.get("session_id") == session.session_id and previous.get("checked_at"):
            check["energy_since_check_kwh"] = round(
                max(0.0, session.energy.delivered_kwh - previous["delivered_kwh"]), 3)
        no_progress = bool(action == "resume" and previous.get("expected_action") == "resume"
                           and check.get("energy_since_check_kwh") is not None
                           and check["energy_since_check_kwh"] <= 0.01)
        check["energy_progress_missing"] = no_progress
        performance = session.full_power_recovery.as_dict()
        check["full_power_recovery"] = performance
        if performance["state"] in {"degraded", "pausing", "verifying", "failed", "pause_failed", "power_limited"}:
            check["state"] = "phase_degraded"
            check["corrections"].append("bounded_three_phase_recovery")
            if performance["state"] in {"failed", "pause_failed"}:
                await self._async_ev_alert("phase_degraded",
                    "Wattson kan ikke genoprette fuld trefaset ladning efter begrænsede genforsøg. "
                    "Ladeplanen tager højde for den lavere effekt. Kontroller Easee, kabel og bil.")
            elif performance["state"] == "power_limited":
                await self._async_ev_alert("phase_degraded",
                    "Bilen tager vedvarende mindre effekt end den fulde ladeplan tilbyder. "
                    "Wattson har tilpasset planen til den målte effekt. Kontroller bilens AC-ladestrøm og Easee.")
            return
        mismatch = (action == "resume" and evidence != "charging"
                    or action == "pause" and evidence == "charging" or no_progress)
        if not mismatch:
            check["state"] = "charging" if evidence == "charging" else "planned_wait"
            if evidence == "charging" and session.notifications:
                self.background.poll("ev_recovery_notice", session.session_id)
                self.background.submit("ev_recovery_notice", session.session_id,
                    lambda: self._async_send_ev_recovery_notice())
            return
        enable_entity = getattr(self.mapping, "easee_enable_switch", None)
        enabled = self.hass.states.get(enable_entity) if enable_entity else None
        charger_disabled = bool(enabled and enabled.state == "off")
        waiting_since = self._ev_actuation.start_wait_since
        if (action == "resume" and evidence == "not_charging" and not no_progress
                and not charger_disabled and (waiting_since is None
                    or (now - waiting_since).total_seconds() < EV_START_VERIFY_SECONDS)):
            check["state"] = "starting"
            return
        check["state"] = "plan_not_followed"
        self._pending_replan_reason = "ev_supervision_plan_not_followed"
        check["corrections"].append("replan_requested")
        if charger_disabled:
            check["state"] = "charger_disabled"
        elif evidence in {"charging", "not_charging"} and self._ev_actuation.request_reassert(now, action):
            check["corrections"].append("charger_offer_reassert_requested")
        else:
            check["state"] = "recovery_pending" if evidence in {"charging", "not_charging"} else "telemetry_unverified"
        await self._async_ev_alert("plan_not_followed",
            f"Wattsons kvarterskontrol: ladeplanen følges ikke ({check['state']}). "
            "Planen genberegnes, og laderen genforsøges inden for de normale grænser. "
            "Kontroller Easee og bilens egen ladeplan, hvis opladningen fortsat udebliver.")

    @property
    def ev_health(self) -> dict[str, Any]:
        if self.site_supervisor.emergency:
            return {"state": "emergency_locked", "problem": True,
                    "blocked_reason": "ev_emergency_locked",
                    "emergency": self.site_supervisor.emergency}
        if not self.ev_control_enabled:
            return {"state": "disabled", "problem": False}
        if self._ev_control_blocked_reason == "easee_charger_disabled":
            return {"state": "charger_disabled", "problem": True,
                    "blocked_reason": self._ev_control_blocked_reason}
        if not self._ev_session.connected:
            return {"state": "disconnected", "problem": False}
        blocked = self._ev_control_blocked_reason
        overview = self.ev_charge_schedule if self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST else {}
        evidence = self._ev_charging_evidence(self.site_state.timestamp) if self.site_state else "unknown"
        actual = evidence == "charging"
        failure = self._ev_start_status == "start_failed" and not actual
        supervision = self.ev_supervision_status
        performance = self._ev_session.full_power_recovery.as_dict()
        phase_problem = performance["state"] in {"degraded", "pausing", "verifying", "failed", "pause_failed", "power_limited"}
        supervised_action = supervision.get("expected_action")
        current_action = self.control_plan.ev.desired_action if self.control_plan else None
        supervision_problem = bool(supervision.get("state") in {"plan_not_followed", "recovery_pending", "telemetry_unverified"}
            and supervised_action == current_action and (
                supervised_action == "resume" and not actual
                or supervised_action == "pause" and actual
                or supervision.get("energy_progress_missing")
                    and self._ev_session.energy.delivered_kwh <= supervision.get("delivered_kwh", 0) + 0.01))
        state = "complete" if self.site_state and self.site_state.easee_completed_stable else (
            "waiting_for_vehicle_data" if overview.get("waiting_for_vehicle_data") else
            "charging" if actual else "telemetry_unknown" if evidence == "unknown" else
            "start_failed" if failure else "blocked" if blocked else "waiting")
        if supervision_problem and state in {"charging", "waiting"}:
            state = "plan_not_followed"
        return {"state": state, "problem": bool(failure or blocked or supervision_problem or phase_problem or overview.get("feasible") is False or overview.get("goal_unverified")),
                "blocked_reason": blocked, "session_id": self._ev_session.session_id,
                "vehicle": self._ev_session.vehicle,
                "soc_source": self.site_state.ev_soc_source if self.site_state else "unavailable",
                "data_reason": overview.get("data_reason"),
                "soc_sample_at": overview.get("soc_sample_at"),
                "charging_evidence": evidence,
                "estimated_soc": self._ev_session.energy.estimated_soc,
                "conservative_soc": self._ev_session.energy.conservative_soc,
                "delivered_kwh": round(self._ev_session.energy.delivered_kwh, 3),
                "deadline": overview.get("deadline"), "feasible": overview.get("feasible"),
                "expected_departure_soc": overview.get("expected_departure_soc"),
                "remaining_unserved_kwh": overview.get("remaining_unserved_kwh"),
                "goal_status": overview.get("goal_status"),
                "goal_label": overview.get("goal_label"),
                "goal_confirmed": overview.get("goal_confirmed"),
                "supervision": supervision,
                "full_power_recovery": performance,
                "start": self.ev_start_status}

    async def _async_ev_alert(self, code: str, message: str) -> None:
        session = getattr(self, "_ev_session", None)
        if session is None or not session.connected:
            return
        now = dt_util.now()
        last_raw = session.notification_times.get(code)
        if code in session.notifications:
            if last_raw is None:
                # Legacy sessions lacked timestamps; grant one quiet hour after upgrade.
                session.notification_times[code] = now.isoformat()
                session.dirty = True
                return
            try:
                last = datetime.fromisoformat(last_raw)
            except (TypeError, ValueError):
                last = now
            if last.tzinfo is None or (now - last).total_seconds() < 3600:
                return
        key = f"ev_alert_{code}"
        self.background.poll(key, session.session_id)
        self.background.submit(key, session.session_id,
                               lambda: self._async_send_ev_alert(code, message, now))

    async def _async_send_ev_charger_disabled_alert(self) -> None:
        message = (
            "Wattson eksporterer soloverskud, men Easee-ladeboksen er deaktiveret. "
            "Opladning er blokeret. Ladeboksen forbliver slukket, indtil den "
            "aktiveres igen i Home Assistant eller Easee."
        )
        service = str(entry_value(self.config_entry, "ev_notify_service", ""))
        try:
            await self.hass.services.async_call(
                "persistent_notification", "create",
                {"notification_id": "wattson_ev_charger_disabled",
                 "title": "Wattson: EV-opladning", "message": message},
                blocking=True,
            )
            if service.startswith("notify.") and self.hass.services.has_service("notify", service[7:]):
                await self.hass.services.async_call(
                    "notify", service[7:],
                    {"title": "Wattson: EV-opladning", "message": message,
                     "data": {"tag": "wattson_ev_charger_disabled"}},
                    blocking=True,
                )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson disabled-charger notification failed: %s", err)

    async def _async_send_ev_alert(self, code: str, message: str, sent_at: datetime | None = None) -> None:
        session = getattr(self, "_ev_session", None)
        if session is None or not session.connected:
            return
        sent_at = sent_at or dt_util.now()
        last_raw = session.notification_times.get(code)
        if code in session.notifications and last_raw:
            try:
                last = datetime.fromisoformat(last_raw)
            except (TypeError, ValueError):
                last = sent_at
            if last.tzinfo is None or (sent_at - last).total_seconds() < 3600:
                return
        service = str(entry_value(self.config_entry, "ev_notify_service", ""))
        try:
            await self.hass.services.async_call("persistent_notification", "create",
                {"notification_id": f"wattson_ev_{code}", "title": "Wattson: EV-opladning", "message": message}, blocking=True)
            if service.startswith("notify.") and self.hass.services.has_service("notify", service[7:]):
                await self.hass.services.async_call("notify", service[7:],
                    {"title": "Wattson: EV-opladning", "message": message,
                     "data": {"tag": f"wattson_ev_{code}"}}, blocking=True)
            if code not in session.notifications:
                session.notifications.append(code)
            session.notification_times[code] = sent_at.isoformat()
            session.dirty = True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson EV notification failed: %s", err)

    async def _async_send_ev_recovery_notice(self) -> None:
        session = getattr(self, "_ev_session", None)
        if session is None or not session.connected or not session.notifications:
            return
        codes = list(session.notifications)
        message = "Wattson har genoptaget normal EV-opladning, og Easee bekræfter fysisk ladeeffekt."
        service = str(entry_value(self.config_entry, "ev_notify_service", ""))
        try:
            for code in codes:
                await self.hass.services.async_call("persistent_notification", "dismiss",
                    {"notification_id": f"wattson_ev_{code}"}, blocking=True)
            await self.hass.services.async_call("persistent_notification", "create",
                {"notification_id": "wattson_ev_recovered", "title": "Wattson: EV-opladning", "message": message}, blocking=True)
            if service.startswith("notify.") and self.hass.services.has_service("notify", service[7:]):
                await self.hass.services.async_call("notify", service[7:],
                    {"title": "Wattson: EV-opladning", "message": message,
                     "data": {"tag": "wattson_ev_recovered"}}, blocking=True)
            session.notifications = [code for code in session.notifications if code not in codes]
            session.notification_times = {code: stamp for code, stamp in session.notification_times.items() if code not in codes}
            session.dirty = True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Wattson EV recovery notification failed: %s", err)

    async def async_set_ev_solar_battery_priority(self, enabled: bool) -> None:
        self.ev_solar_battery_priority = bool(enabled)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_SOLAR_BATTERY_PRIORITY: bool(enabled)})
        await self.async_request_refresh()

    async def async_set_ev_min_soc(self, percent: float) -> None:
        self.ev_min_soc = _clamp_ev_min_soc(percent, self.ev_target_soc)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_MIN_SOC: self.ev_min_soc})
        await self.async_request_refresh()

    async def async_set_ev_charge_until_complete(self, enabled: bool) -> None:
        self.ev_charge_until_complete = bool(enabled)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_CHARGE_UNTIL_COMPLETE: bool(enabled)})
        await self.async_request_refresh()

    async def async_set_ev_target_soc(self, percent: float) -> None:
        self.ev_target_soc = _clamp_ev_target_soc(percent, self.ev_min_soc)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_TARGET_SOC: self.ev_target_soc})
        await self.async_request_refresh()

    async def async_set_ev_solar_battery_threshold(self, percent: float) -> None:
        self.ev_solar_battery_threshold = float(percent)
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_SOLAR_BATTERY_THRESHOLD: float(percent)})
        await self.async_request_refresh()

    async def async_set_battery_mode(self, mode: str) -> None:
        if mode not in BATTERY_MODES:
            return
        self.battery_mode = mode
        self._last_ev_fp = None
        update_entry_options(self.hass, self.config_entry, **{CONF_BATTERY_MODE_DEFAULT: mode})
        await self.async_request_refresh()

    async def async_set_shadow_mode(self, enabled: bool) -> None:
        if enabled and not self.shadow_mode:
            await self._async_neutralize_control(battery=True, ev=True, reason="shadow mode")
        self.shadow_mode = enabled
        self._reset_control_fingerprints()
        update_entry_options(self.hass, self.config_entry, **{CONF_SHADOW_MODE: enabled})
        await self.async_request_refresh()

    async def async_set_control_enabled(self, enabled: bool) -> None:
        if not enabled and self.automation_enabled:
            await self._async_neutralize_control(battery=True, ev=True, reason="automation disabled")
        self.automation_enabled = enabled
        self._reset_control_fingerprints()
        update_entry_options(self.hass, self.config_entry, **{CONF_AUTOMATION_ENABLED: enabled})
        await self.async_request_refresh()

    async def async_set_battery_control_enabled(self, enabled: bool) -> None:
        if not enabled and self.battery_control_enabled:
            await self._async_neutralize_control(battery=True, ev=False, reason="battery control disabled")
        self.battery_control_enabled = enabled
        self._reset_control_fingerprints()
        update_entry_options(self.hass, self.config_entry, **{CONF_BATTERY_CONTROL_ENABLED: enabled})
        await self.async_request_refresh()

    async def async_set_ev_control_enabled(self, enabled: bool) -> None:
        if not enabled and self.ev_control_enabled:
            await self._async_neutralize_control(battery=False, ev=True, reason="EV control disabled")
        self.ev_control_enabled = enabled
        self._reset_control_fingerprints()
        update_entry_options(self.hass, self.config_entry, **{CONF_EV_CONTROL_ENABLED: enabled})
        await self.async_request_refresh()

    async def async_sync_value_sensors(self) -> None:
        self._sync_value_sensor_baseline()
        self.async_update_listeners()

    async def async_replan(self, reason: str = "manual") -> None:
        """Invalidate the committed rolling plan and rebuild it on the next tick."""
        self._pending_replan_reason = reason
        await self.async_request_refresh()

    def _reset_physical_write_counts_if_new_day(self) -> None:
        today = dt_util.now().date()
        if self._physical_writes_day == today:
            return
        self._physical_writes_day = today
        self._klatremis.write_counts.clear()
        self._easee.write_counts.clear()

    @property
    def physical_write_counts(self) -> dict[str, Any]:
        by_entity = {
            **dict(sorted(self._klatremis.write_counts.items())),
            **dict(sorted(self._easee.write_counts.items())),
        }
        return {
            "count_semantics": "accepted service calls, not verified physical register writes",
            "physical_units": {
                "deye_inverter": sum(self._klatremis.write_counts.values()),
                "easee_charger": sum(self._easee.write_counts.values()),
            },
            "by_entity": by_entity,
        }

    async def _async_update_data(self) -> ControlPlan:
        if getattr(self, "_shutting_down", False):
            return self.control_plan
        tick = TickContext(now=dt_util.utcnow(), local_now=dt_util.now())
        self.background.poll("weather_forecast", "current")
        preview = self.background.poll("price_preview", "current")
        if preview is not None:
            self._forecast_preview = preview
        if self._cadence.due("forecast_shadow_save", tick.now, timedelta(minutes=5)):
            self._forecast_shadow_store.async_delay_save(lambda: self._snapshot_builder.forecast_shadow.rows, 5)
        if self._cadence.due("weather_forecast", tick.now, timedelta(minutes=1)):
            self.background.submit("weather_forecast", "current", self._snapshot_builder.refresh_weather)
        # Phase E: auto-resume — drop any manual override whose window elapsed.
        self._expire_overrides(tick.now)
        self._reset_physical_write_counts_if_new_day()
        config = merged_entry_config(self.config_entry)
        current_settings = WattsonConfig.from_entry(self.config_entry)
        if current_settings != self.settings:
            key = repr(current_settings)
            self.background.poll("runtime_settings", key)
            self.background.submit("runtime_settings", key,
                                   lambda: self._async_transition_runtime_settings(current_settings))
            self._last_tick_at = tick.now
            self._tick_metrics.record(tick.elapsed_ms())
            return self.control_plan
        # The export limit (Deye "max solar sell power") is an EXPLICIT constant —
        # NEVER cached from the live inverter value. Third strike of the same bug
        # class (discharge current v0.8.2, charge current v0.12.1): a negative-price
        # BLOCK sets the register to 0 W; a restart while it is 0 made the old cache
        # adopt 0 as "the default", and every plan then *restored* 0 — silently
        # curtailing the panels all morning (sell switch on, but sell LIMIT 0).
        if self._default_export_limit_w is None:
            self._default_export_limit_w = DEFAULT_EXPORT_LIMIT_W
        # NB: the normal/bulk charge current is a configured value
        # (self.battery_charge_current), NOT cached from the live inverter — caching
        # it let a transient "trickle" (10 A peak-sell) contaminate it and stick,
        # which curtailed PV. Mirrors the discharge-current fix.
        self.mapping, self.capabilities, self.site_state = self._snapshot_builder.build(
            config,
            local_date=tick.local_now.date(),
            stale_seconds=int(entry_value(self.config_entry, CONF_STALE_SECONDS, DEFAULT_STALE_SECONDS)),
            invert_grid_power_sign=self._grid_power_sign_should_be_inverted(),
            invert_battery_power_sign=bool(entry_value(self.config_entry, CONF_INVERT_BATTERY_POWER_SIGN, DEFAULT_INVERT_BATTERY_POWER_SIGN)),
        )
        new_ev_session = self._ev_session.observe(
            status=self.site_state.easee_status,
            session_kwh=self.site_state.easee_session_kwh,
            power_w=self.site_state.easee_power_w,
            now=tick.now,
            one_phase_ceiling_w=EV_SINGLE_PHASE_OBSERVED_CEILING_W,
        )
        self._sync_ev_session_compatibility_fields()
        _raw_ev_status = (self.site_state.easee_status or "").strip().lower()
        _raw_ev_completed = bool(
            _raw_ev_status in {"completed", "complete", "finished"}
            and max(0.0, self.site_state.easee_power_w or 0.0) < 200.0
        )
        _session_kwh = self.site_state.easee_session_kwh
        if not _raw_ev_completed:
            self._ev_completed_since = None
            self._ev_completed_session_kwh = None
        elif (
            self._ev_completed_since is None
            or (
                (_session_kwh is None)
                != (self._ev_completed_session_kwh is None)
            )
            or (
                _session_kwh is not None
                and self._ev_completed_session_kwh is not None
                and abs(_session_kwh - self._ev_completed_session_kwh) > 0.01
            )
        ):
            self._ev_completed_since = tick.now
            self._ev_completed_session_kwh = _session_kwh
        _ev_completed_stable = bool(
            _raw_ev_completed
            and self._ev_completed_since is not None
            and (tick.now - self._ev_completed_since).total_seconds()
            >= EV_COMPLETE_STABLE_SECONDS
        )
        self.site_state = replace(
            self.site_state,
            easee_completed_stable=_ev_completed_stable,
        )
        if new_ev_session:
            self._reset_ev_phase_transition_state()
            self._ev_offer_repair_attempts = 0
            self._ev_minimum_recovery = None
            self._request_niro_soc_refresh_for_session(tick.now)
        self._update_ev_energy_state(tick.local_now)

        # Telemetry/price corrections before anything consumes the state.
        self._despike_derived_load()
        self._apply_price_vat()
        accounting_due = self._cadence.due(
            "accounting",
            tick.now,
            timedelta(seconds=TELEMETRY_INTERVAL_SECONDS),
        )
        if accounting_due:
            self._accumulate_value()
            self._accumulate_import_savings()
            self._accumulate_grid_import()
            self._accumulate_export_revenue()
            self._accumulate_counterfactual()
            self._accumulate_battery_health()
            self._accumulate_optimizer_interval(tick.now)
            if ((self.accounting.started or self.accounting.durable)
                    and self._cadence.due("accounting_save", tick.now, timedelta(minutes=5))):
                self._accounting_store.async_delay_save(self.accounting.as_dict, 5)
        if self._cadence.due(
            "battery_model",
            tick.now,
            timedelta(seconds=BATTERY_MODEL_INTERVAL_SECONDS),
        ):
            self.background.poll("battery_model", "current")
            self.background.submit("battery_model", "current", self._async_update_battery_model)
        # Learn the solar bias from the RAW forecast, then apply the correction
        # so the planner/schedule see bias-corrected production.
        if accounting_due:
            self._accumulate_solar_bias()
            self._accumulate_curtailment()
        # #3: substitute the last-good forecast if Solcast is dark — AFTER the bias/
        # curtailment accumulators (they must see the real, empty forecast and skip),
        # BEFORE the bias scaling + planner (which get the bias-corrected fallback).
        self._apply_solar_fallback()
        self._apply_solar_bias()

        # Phase D: refresh the learned load profile at most every few hours and
        # derive how much SOC to reserve for predicted self-use.
        profile_age = tick.now - self._profile_built_at if self._profile_built_at else None
        if profile_age is None or profile_age >= timedelta(seconds=LEARNING_REBUILD_SECONDS):
            self.background.poll("load_profile", "current")
            self.background.submit("load_profile", "current", self._async_update_load_profile)
        solar_charge_priority = float(entry_value(self.config_entry, CONF_SOLAR_CHARGE_PRIORITY_SOC, DEFAULT_SOLAR_CHARGE_PRIORITY_SOC))

        _min_soc = float(entry_value(self.config_entry, CONF_BATTERY_MIN_SOC, DEFAULT_BATTERY_MIN_SOC))
        _max_soc = float(entry_value(self.config_entry, CONF_BATTERY_MAX_SOC, DEFAULT_BATTERY_MAX_SOC))
        _capacity = self.effective_battery_capacity_kwh
        _allow_grid_charge = bool(entry_value(self.config_entry, CONF_ALLOW_GRID_CHARGE, DEFAULT_ALLOW_GRID_CHARGE))
        _allow_neg_export = bool(entry_value(self.config_entry, CONF_ALLOW_NEGATIVE_EXPORT, DEFAULT_ALLOW_NEGATIVE_EXPORT))
        # Canonical physical instants preserve both 02:00 hours on the autumn
        # DST fold. Python considers two local ZoneInfo datetimes with different
        # ``fold`` values equal, so a local set/dict silently loses one of them.
        _hourly_forecast_instants = unique_utc_instants((
            *(slot.start for slot in self.site_state.price_slots),
            *(slot.start for slot in self.site_state.solar_slots),
            *(slot.start for slot in self._snapshot_builder.forecast_price_slots
              if 0 <= slot.start.timestamp() - tick.local_now.timestamp() < 72 * 3600),
        ))
        _forecast_instants = _hourly_forecast_instants
        _scenario_instants = unique_utc_instants(
            instant + timedelta(minutes=offset)
            for instant in _hourly_forecast_instants
            for offset in (0, 15, 30, 45)
        )
        # Keep lookup keys in canonical UTC. Providers are free to expose the
        # same physical slot as UTC or local time; the planner canonicalises the
        # lookup while the learned profile is still evaluated in local time.
        _load_hourly = _canonical_load_forecast(
            self.load_profile,
            _forecast_instants,
            outdoor_temperature_c=self.site_state.outdoor_temperature_c,
            outdoor_temperature_by_start_c=self.site_state.outdoor_temperature_by_start_c,
            conservative=False,
        )
        _reserve_load = _canonical_load_forecast(
            self.load_profile,
            _forecast_instants,
            outdoor_temperature_c=self.site_state.outdoor_temperature_c,
            outdoor_temperature_by_start_c=self.site_state.outdoor_temperature_by_start_c,
            conservative=True,
        )
        _scenario_load = _canonical_load_forecast(
            self.load_profile,
            _scenario_instants,
            outdoor_temperature_c=self.site_state.outdoor_temperature_c,
            outdoor_temperature_by_start_c=self.site_state.outdoor_temperature_by_start_c,
            conservative=False,
            quarter_hour=True,
        )
        _scenario_reserve_load = _canonical_load_forecast(
            self.load_profile,
            _scenario_instants,
            outdoor_temperature_c=self.site_state.outdoor_temperature_c,
            outdoor_temperature_by_start_c=self.site_state.outdoor_temperature_by_start_c,
            conservative=True,
            quarter_hour=True,
        )
        _current_forecast_hour = utc_instant(self.site_state.timestamp).replace(
            minute=0,
            second=0,
            microsecond=0,
        )
        _measured_house_load_w = max(
            0.0,
            self.site_state.load_power_w
            - (
                max(0.0, self.site_state.easee_power_w or 0.0)
                if self.site_state.load_includes_ev
                else 0.0
            ),
        )
        _p90_house_load_w = load_forecast_w(
            _reserve_load,
            _current_forecast_hour,
            _measured_house_load_w,
        )
        (
            self._live_load_error_samples,
            self._live_load_uplift_w,
        ) = _sustained_load_uplift(
            self._live_load_error_samples,
            now=utc_instant(self.site_state.timestamp),
            measured_house_load_w=_measured_house_load_w,
            p90_house_load_w=_p90_house_load_w,
        )
        self._morning_load_error_samples = list(self._live_load_error_samples)
        self._morning_load_uplift_w = self._live_load_uplift_w
        _load_hourly = _apply_live_load_uplift(
            _load_hourly,
            _forecast_instants,
            now=utc_instant(self.site_state.timestamp),
            uplift_w=self._live_load_uplift_w,
            strength=0.5,
        )
        _reserve_load = _apply_live_load_uplift(
            _reserve_load,
            _forecast_instants,
            now=utc_instant(self.site_state.timestamp),
            uplift_w=self._live_load_uplift_w,
            strength=1.0,
        )
        _scenario_load = _apply_live_load_uplift(
            _scenario_load,
            _scenario_instants,
            now=utc_instant(self.site_state.timestamp),
            uplift_w=self._live_load_uplift_w,
            strength=0.5,
        )
        _scenario_reserve_load = _apply_live_load_uplift(
            _scenario_reserve_load,
            _scenario_instants,
            now=utc_instant(self.site_state.timestamp),
            uplift_w=self._live_load_uplift_w,
            strength=1.0,
        )
        raw_learned_reserve_pct = self._learned_reserve_pct()
        learned_reserve_pct = raw_learned_reserve_pct
        ev_windows = f"{self.ev_window_start:02d}:00-{self.ev_window_end:02d}:00"
        ev_max_amps = int(entry_value(self.config_entry, CONF_EV_MAX_AMPS, DEFAULT_EV_MAX_AMPS))
        ev_solar_min_surplus_w = float(entry_value(
            self.config_entry,
            CONF_EV_SOLAR_MIN_SURPLUS_W,
            DEFAULT_EV_SOLAR_MIN_SURPLUS_W,
        ))
        ev_required_hours = int(entry_value(
            self.config_entry,
            CONF_EV_REQUIRED_HOURS,
            DEFAULT_EV_REQUIRED_HOURS,
        ))
        ev_charge_speed_pct_h = float(entry_value(
            self.config_entry,
            CONF_EV_CHARGE_SPEED_PCT_H,
            DEFAULT_EV_CHARGE_SPEED_PCT_H,
        ))
        _ev_runtime = ev_runtime_state(self.site_state)
        # For planning, a completed session is inactive even though the cable is
        # still connected. This transition triggers the same immediate rolling
        # replan as a disconnect and clears phantom EV demand from the horizon.
        _ev_connected = _ev_runtime not in {"disconnected", "complete"}
        await self._async_update_ev_minimum_recovery(
            ev_runtime=_ev_runtime,
            ev_max_amps=ev_max_amps,
            ev_charge_speed_pct_h=ev_charge_speed_pct_h,
        )
        _ev_minimum_recovery_complete = self.ev_minimum_recovery_complete
        _ev_load_by_start = projected_ev_load_by_start(
            self.site_state,
            ev_mode=self.ev_mode,
            ev_max_amps=ev_max_amps,
            ev_windows=ev_windows,
            load_hourly_w=_load_hourly,
            ev_solar_min_surplus_w=ev_solar_min_surplus_w,
            ev_required_hours=ev_required_hours,
            ev_ready_hour=self.ev_ready_hour,
            ev_target_soc=self.ev_target_soc,
            ev_charge_speed_pct_h=ev_charge_speed_pct_h,
            ev_min_soc=self.ev_min_soc,
            ev_charge_until_complete=self.ev_charge_until_complete,
            ev_minimum_recovery_complete=_ev_minimum_recovery_complete,
            ev_phase_capability=self._ev_session.phase_capability.value,
        )
        # Forward planning never budgets stored house-battery energy for the EV.
        # Solar-only may use the pack for short runtime dips, but its committed EV
        # load is P10 solar allocation; non-solar modes remain grid-protected.
        _ev_battery_protected = True

        # Solar-aware reserve release (v0.24.14): when enough high-confidence
        # forecast solar is coming to refill the whole usable band, drop the learned
        # self-use reserve so the pack can run down to the hard min on the cheap
        # overnight/evening hours and refill for free from the sun — instead of
        # carrying the reserve dead to a near-certain refill. solar_slots are already
        # bias-corrected here (_apply_solar_bias above). Only the LEARNED reserve is
        # released; a Grøn profile self-sufficiency offset stays (it's the planner's
        # max()). Mirrors the peak_reserve cheap-refill credit (A1).
        learned_reserve_pct = solar_aware_reserve_pct(
            learned_reserve_pct,
            solar_slots=self.site_state.solar_slots,
            # P10 already makes the refill supply conservative. The separate peak
            # reserve holds the P90-P50 demand tail; subtracting P90 here as well
            # double-counts the same uncertainty and recreates the sunny-day hold.
            load_hourly_w=_load_hourly,
            now=utc_instant(self.site_state.timestamp),
            capacity_kwh=_capacity,
            min_soc=_min_soc,
            current_soc_pct=self.site_state.battery_soc_pct,
            confidence=self._forecast_confidence,
            ev_load_by_start=_ev_load_by_start,
            forecast_usable=not getattr(self, "_solar_forecast_degraded", True),
        )
        self._raw_learned_reserve_pct = raw_learned_reserve_pct
        self._effective_learned_reserve_pct = learned_reserve_pct
        self._released_learned_reserve_pct = max(
            0.0, raw_learned_reserve_pct - learned_reserve_pct
        )

        # Project the learned reserve at every future slot instead of freezing
        # today's effective floor across the whole 24-hour display.  Each point
        # uses the correct weekday/weekend P90 load window and the existing P10
        # refill gate.  Missing/degraded solar fails closed; build_day_plan also
        # caps every projected reserve to SOC expected to exist at that slot.
        _forecast_usable = not getattr(self, "_solar_forecast_degraded", True)
        _current_hour = utc_instant(self.site_state.timestamp).replace(
            minute=0, second=0, microsecond=0
        )
        _learned_reserve_by_start: dict[datetime, float] = {}
        for instant in _forecast_instants:
            local_start = dt_util.as_local(instant)
            if instant <= _current_hour:
                effective_future_reserve = learned_reserve_pct
            else:
                raw_future_reserve = self._learned_reserve_pct(local_start)
                effective_future_reserve = solar_aware_reserve_pct(
                    raw_future_reserve,
                    solar_slots=self.site_state.solar_slots,
                    load_hourly_w=_load_hourly,
                    now=instant,
                    capacity_kwh=_capacity,
                    min_soc=_min_soc,
                    current_soc_pct=None,
                    confidence=self._forecast_confidence,
                    ev_load_by_start=_ev_load_by_start,
                    forecast_usable=_forecast_usable,
                )
            _learned_reserve_by_start[instant] = effective_future_reserve

        # Rolling plan: rebuild every 15 minutes and immediately on a new solar
        # forecast, EV connect/disconnect, material SOC drift, horizon, or config.
        _now_local = self.site_state.timestamp
        _grid_charge_rate = self.effective_grid_charge_rate_kwh
        _cold_grid_charge_blocked = bool(
            self.site_state.battery_temperature_c is not None
            and self.site_state.battery_temperature_c < BATTERY_MIN_CHARGE_TEMP_C
        )
        _policy_fp = (
            self.battery_mode, _min_soc, _max_soc, _capacity,
            _allow_grid_charge, _cold_grid_charge_blocked,
            round(self.reserve_hold_margin, 2),
            round(solar_charge_priority, 1), round(self.battery_charge_current, 1),
            round(self.battery_discharge_current, 1), round(self.battery_care_soc, 1),
            self.ev_mode, ev_max_amps, ev_windows, ev_required_hours,
            self.ev_ready_hour, round(self.ev_target_soc, 1),
            round(ev_charge_speed_pct_h, 1), self.ev_charge_until_complete,
            round(ev_solar_min_surplus_w), round(self.ev_solar_battery_threshold, 1),
        )
        _plan_fp = _policy_fp
        _live_grid_price = current_price_slot(self.site_state.price_slots, _now_local)
        _live_peak = expensive_peak(_now_local, self.site_state.price_slots,
                                    margin=self.reserve_hold_margin)
        _solar_fp = tuple(
            (
                slot.start.isoformat(),
                round(slot.pv_estimate_kwh, 1),
                round(slot.pv_estimate10_kwh, 1) if slot.pv_estimate10_kwh is not None else None,
                round(slot.pv_estimate90_kwh, 1) if slot.pv_estimate90_kwh is not None else None,
            )
            for slot in self.site_state.solar_slots
            if slot.start >= _now_local.replace(minute=0, second=0, microsecond=0)
        )
        _price_fp = tuple(
            (
                slot.start.isoformat(),
                round(slot.total_import_price, 4),
                round(slot.export_value, 4) if slot.export_value is not None else None,
                bool(slot.estimated),
                slot.duration_minutes,
            )
            for slot in self.site_state.price_slots
            if slot.start >= _now_local.replace(minute=0, second=0, microsecond=0)
        )
        _slot = self._day_plan.slot_for(_now_local) if self._day_plan else None
        _grid_charge_target_reached = bool(
            _slot is not None
            and _slot.grid_charge
            and _slot.grid_charge_target_soc_pct is not None
            and self.site_state.battery_soc_pct
            >= float(_slot.grid_charge_target_soc_pct) - 0.5
        )
        if (
            _grid_charge_target_reached
            and self._pending_replan_reason is None
            and self._last_replan_reason != "grid_charge_target_reached"
        ):
            self._pending_replan_reason = "grid_charge_target_reached"
        _expected_soc = self._day_plan.expected_soc_at(_now_local) if self._day_plan else None
        _soc_deviation = (
            self.site_state.battery_soc_pct - _expected_soc
            if _expected_soc is not None
            else None
        )
        _scarcity_guard_active = bool(
            self._live_load_uplift_w > 0.0
            or (
                _slot is not None
                and "scarcity bridge" in _slot.reason
            )
        )
        _horizon_grew = _price_horizon_changed(
            self._last_price_horizon_fp,
            _price_fp,
        )
        _replan_reason = _rolling_replan_reason(
            pending_reason=self._pending_replan_reason,
            plan_missing=self._day_plan is None,
            slot_missing=self._day_plan is not None and _slot is None,
            config_changed=self._day_plan is not None and self._day_plan_fp != _policy_fp,
            horizon_grew=_horizon_grew,
            forecast_changed=(
                self._last_solar_forecast_fp is not None
                and _price_horizon_changed(self._last_solar_forecast_fp, _solar_fp)
                and (self._last_replan_at is None or
                     (_now_local - self._last_replan_at).total_seconds() >= 60)
            ),
            previous_ev_connected=self._last_ev_connected,
            ev_connected=_ev_connected,
            soc_deviation_pct=_soc_deviation,
            soc_deviation_threshold_pct=(
                2.5 if _scarcity_guard_active else PLAN_SOC_DEVIATION_PCT
            ),
            interval_elapsed=(
                self._last_replan_at is None
                or (_now_local - self._last_replan_at).total_seconds() >= PLAN_REPLAN_INTERVAL_SECONDS
            ),
        )
        _critical_plan_pending = False
        if _replan_reason is not None and self.site_state.price_slots:
            _battery_options = dict(
                battery_mode=self.battery_mode, min_soc=_min_soc, max_soc=_max_soc,
                capacity_kwh=_capacity, load_hourly_w=_load_hourly,
                reserve_load_by_start_w=_reserve_load, learned_reserve_pct=learned_reserve_pct,
                learned_reserve_by_start_pct=_learned_reserve_by_start,
                reserve_hold_margin=self.reserve_hold_margin,
                solar_charge_priority_soc=solar_charge_priority,
                charge_current_a=self.battery_charge_current,
                discharge_current_a=self.battery_discharge_current,
                battery_care_soc=self.battery_care_soc, grid_charge_rate_kwh=_grid_charge_rate,
                physical_charge_rate_kw=min(self.effective_pv_charge_rate_kwh,
                                            battery_rate_kwh(self.battery_charge_current)),
                physical_discharge_rate_kw=min(self.effective_discharge_rate_kwh,
                                               battery_rate_kwh(self.battery_discharge_current)),
                forecast_confidence=self._forecast_confidence,
                ev_load_by_start=_ev_load_by_start, ev_battery_protected=_ev_battery_protected,
                morning_load_uplift_w=0.0,
                allow_grid_charge=_allow_grid_charge and not _cold_grid_charge_blocked,
            )
            _score_options = dict(
                load_p50_by_start=_scenario_load, load_p90_by_start=_scenario_reserve_load,
                ev_load_by_start=_ev_load_by_start, capacity_kwh=_capacity,
                min_soc=_min_soc, max_soc=_max_soc,
                charge_rate_kwh_h=_battery_options["physical_charge_rate_kw"],
                discharge_rate_kwh_h=_battery_options["physical_discharge_rate_kw"],
                grid_charge_rate_kwh_h=_grid_charge_rate, battery_care_soc=self.battery_care_soc,
                ev_battery_protected=_ev_battery_protected,
            )
            _scenario_options = dict(_score_options,
                battery_mode=self.battery_mode, learned_reserve_pct=learned_reserve_pct,
                load_p50_by_start=_load_hourly, load_p90_by_start=_reserve_load,
                evaluation_load_p50_by_start=_scenario_load,
                evaluation_load_p90_by_start=_scenario_reserve_load,
                allow_grid_charge=_allow_grid_charge and not _cold_grid_charge_blocked,
            )
            _job_key = (_policy_fp, _price_fp, _ev_connected,
                        self._pending_replan_reason,
                        round(self.site_state.battery_soc_pct / 5),
                        _live_grid_price.start.timestamp() if _live_grid_price else None)
            _bundle = self.background.poll("planning", _job_key)
            if _bundle is None:
                _critical_plan_pending = _replan_reason in {"configuration_changed", "options_updated"}
                _request = PlanningRequest(deepcopy(self.site_state), deepcopy(_battery_options),
                                           deepcopy(_scenario_options), deepcopy(_score_options),
                                           self._day_plan, _replan_reason == "rolling_15m",
                                           peak_charge_target_pct=100.0,
                                           forecast_slots=tuple(self._snapshot_builder.forecast_price_slots),
                                           solar_fingerprint=_solar_fp)
                self.background.submit("planning", _job_key,
                                       lambda: self._async_evaluate_plan(_request))
            if _bundle is not None:
                if _bundle.request.forecast_slots:
                    self.background.submit("price_preview", "current",
                        lambda request=_bundle.request: self._async_evaluate_price_preview(request))
                _realized_outcome = self._finish_optimizer_interval()
                if _realized_outcome is not None:
                    self._decision_ledger.attach_outcome(_realized_outcome)
                    if self._decision_ledger.records:
                        self._decision_archive.enqueue(self._decision_ledger.records[-1])
                _active_day_plan, _candidate_day_plan = _bundle.active, _bundle.candidate
                _active_score, _candidate_score = _bundle.active_score, _bundle.candidate_score
                _candidate = SimpleNamespace(source=_bundle.candidate_source) if _bundle.candidate_source else None
                _live_fault = None
                if (
                    self.site_state.stale_required_entities
                    or self.site_state.missing_entities
                    or self.site_state.issues
                ):
                    _live_fault = "degraded_required_input"
                elif self.site_state.battery_soc_pct < _min_soc - 0.5:
                    _live_fault = "battery_soc_below_hard_floor"
                elif self._avoidable_import_watchdog_active:
                    _live_fault = "avoidable_import_watchdog"

                self._optimizer_selected_engine = "incumbent"
                self._optimizer_candidate_source = _candidate.source if _candidate else None
                self._joint_plan_shadow = _candidate_day_plan if _bundle.candidate_source == "joint_dispatch" else None
                self._optimizer_active_score = _active_score
                self._optimizer_candidate_score = _candidate_score
                if _candidate_score is not None:
                    _advantage = (
                        _active_score.risk_adjusted_cost_kr
                        - _candidate_score.risk_adjusted_cost_kr
                    )
                    if _advantage < -1.0:
                        _live_fault = _live_fault or "candidate_model_regret"
                    if _realized_outcome is not None:
                        self._decision_ledger.lifecycle.observe(
                            now=_now_local,
                            version=INTEGRATION_VERSION,
                            advantage_kr=float(_realized_outcome["advantage_kr"]),
                            valid=bool(_realized_outcome["candidate_valid"]),
                            live_fault=_live_fault,
                            allow_promotion=False,
                        )
                    elif (
                        _live_fault is not None
                        and self._decision_ledger.lifecycle.phase in {"canary", "active"}
                    ):
                        self._decision_ledger.lifecycle.observe(
                            now=_now_local,
                            version=INTEGRATION_VERSION,
                            advantage_kr=_advantage,
                            valid=_candidate_score.valid,
                            live_fault=_live_fault,
                            allow_promotion=False,
                        )
                    self._decision_ledger.append(
                        build_decision_record(
                            now=_now_local,
                            version=INTEGRATION_VERSION,
                            replan_reason=_replan_reason,
                            state=_bundle.request.state,
                            active_tasks=tuple(_active_day_plan.tasks),
                            candidate_tasks=tuple(_candidate_day_plan.tasks),
                            active_score=_active_score,
                            candidate_score=_candidate_score,
                            selected_engine=self._optimizer_selected_engine,
                            candidate_source=_candidate.source if _candidate else "none",
                            load_p50_by_start=_scenario_load or _load_hourly or {},
                            load_p90_by_start=_scenario_reserve_load or _reserve_load or {},
                            ev_load_by_start=_ev_load_by_start,
                            config={
                                "planning_options": _bundle.request.battery_options,
                                "scenario_options": _bundle.request.scenario_options,
                                "scoring_options": _bundle.request.score_options,
                                "previous_plan": _bundle.request.previous,
                                "routine": _bundle.request.routine,
                                "peak_charge_target_pct": _bundle.request.peak_charge_target_pct,
                                "incumbent_goals": _active_day_plan.peak_charge_goals,
                                "candidate_goals": _candidate_day_plan.peak_charge_goals,
                                "battery_mode": self.battery_mode,
                                "min_soc": _min_soc,
                                "max_soc": _max_soc,
                                "capacity_kwh": _capacity,
                                "battery_care_soc": self.battery_care_soc,
                                "charge_rate_kwh_h": self.effective_pv_charge_rate_kwh,
                                "discharge_rate_kwh_h": self.effective_discharge_rate_kwh,
                                "grid_charge_rate_kwh_h": _grid_charge_rate,
                                "learned_reserve_pct": learned_reserve_pct,
                                "allow_grid_charge": _allow_grid_charge and not _cold_grid_charge_blocked,
                            },
                        )
                    )
                    self._decision_ledger_store.async_delay_save(self._decision_ledger.as_dict, 5)
                    self._decision_archive.enqueue(self._decision_ledger.records[-1])
                    self.background.poll("decision_archive", "current")
                    self.background.submit("decision_archive", "current", self._decision_archive.drain)
                    self._start_optimizer_interval(
                        now=_now_local,
                        active_task=_active_day_plan.tasks[0],
                        candidate_task=_candidate_day_plan.tasks[0],
                        candidate_valid=_candidate_score.valid,
                        capacity_kwh=_capacity,
                        min_soc=_min_soc,
                        max_soc=_max_soc,
                        grid_charge_rate_kwh_h=_grid_charge_rate,
                    )
                elif self._decision_ledger.lifecycle.phase in {"canary", "active"}:
                    self._decision_ledger.lifecycle.observe(
                        now=_now_local,
                        version=INTEGRATION_VERSION,
                        advantage_kr=0.0,
                        valid=False,
                        live_fault="candidate_unavailable",
                    )
                    self._decision_ledger_store.async_delay_save(self._decision_ledger.as_dict, 5)

                self._day_plan = _active_day_plan
                if self.load_profile and hasattr(self, "_load_validation"):
                    baseline = self.load_profile.hourly_w
                    self._load_validation.issue(_bundle.request.state.timestamp,
                        _bundle.request.battery_options.get("load_hourly_w"),
                        _bundle.request.battery_options.get("reserve_load_by_start_w"),
                        lambda local: baseline.get(local.hour, 0.0))
                    self._load_validation_store.async_delay_save(self._load_validation.as_list, 5)
                self._day_plan_fp = _plan_fp
                self._last_replan_at = _now_local
                self._last_replan_reason = _replan_reason
                self._last_solar_forecast_fp = _bundle.request.solar_fingerprint or _solar_fp
                self._last_price_horizon_fp = _price_fp
                self._last_ev_connected = _ev_connected
                self._pending_replan_reason = None
                _today = _now_local.date()
                if self._replan_count_day != _today:
                    self._replan_count_day = _today
                    self.replan_count_today = 0
                self.replan_count_today += 1
            _slot = self._day_plan.slot_for(_now_local) if self._day_plan else None
        elif not self.site_state.price_slots:
            self._last_replan_reason = "no_price_horizon"
            _slot = None

        _automatic_grid_allowed = bool(_allow_grid_charge and not _critical_plan_pending
                                      and not _cold_grid_charge_blocked
                                      and not _live_peak
                                      and _live_grid_price and not _live_grid_price.estimated
                                      and (_slot is None or not _slot.grid_charge or abs(
                                          _slot.total_import_price - _live_grid_price.total_import_price) < .001))
        if _slot and _live_peak and self.battery_mode != "protect":
            _slot = replace(_slot, grid_charge=False, intent="SELF_CONSUME",
                sell=bool(_live_grid_price and (_live_grid_price.export_value is None
                                                or _live_grid_price.export_value > 0)),
                tou_floor_pct=_min_soc, grid_charge_target_soc_pct=None,
                peak_charge_goal=True, reserve_floor_cap_pct=_min_soc,
                reserve_economically_valid=False, discharge_extension_allowed=False,
                reason="Peak self consumption; battery released to house")
        elif _slot and _slot.grid_charge and not _automatic_grid_allowed:
            _slot = replace(_slot, grid_charge=False, intent="SELF_CONSUME",
                tou_floor_pct=_min_soc, grid_charge_target_soc_pct=None,
                reason="Grid-charge commitment suspended until current inputs are replanned")

        if _slot is not None:
            # The inverter mode is CONSTANT (Zero export to CT + Load first — the
            # user's hard rule, the battery always covers the house first), so no
            # intra-slot sell correction is needed: solar_sell=on during a deficit is
            # harmless (no surplus to export), and sell is only off at non-positive
            # prices where exporting is undesired anyway.
            battery_plan, negative_price_active = execute_slot(
                _slot,
                self.site_state,
                battery_mode=self.battery_mode,
                min_soc=_min_soc,
                max_soc=_max_soc,
                allow_grid_charge=_automatic_grid_allowed,
                allow_negative_export=_allow_neg_export,
                export_limit_default_w=self._default_export_limit_w,
                learned_reserve_pct=learned_reserve_pct,
                battery_care_soc=self.battery_care_soc,
            )
        else:
            # Legacy reactive fallback (no price horizon): unchanged behaviour.
            peak_reserve = peak_reserve_pct(
                self.site_state.price_slots, self.site_state.timestamp, self.site_state.solar_slots,
                _reserve_load or _load_hourly,
                capacity_kwh=_capacity, min_soc=_min_soc, max_soc=_max_soc,
                margin=self.reserve_hold_margin,
                discharge_rate_kwh=battery_rate_kwh(self.battery_discharge_current),
                ev_load_by_start=_ev_load_by_start,
                ev_battery_protected=_ev_battery_protected,
            )
            # S2: latch the sell-ceiling with hysteresis (engage at max_soc, release
            # only below max_soc-NEAR_FULL) so the reactive sell flag doesn't flap on
            # the 99<->100 overnight SOC tick.
            self._sell_ceiling_active = near_full_buffer_active(
                self._sell_ceiling_active,
                self.site_state.battery_soc_pct,
                _max_soc,
                engage_margin=0.0,
                release_margin=BATTERY_NEAR_FULL_MARGIN_PCT,
            )
            battery_plan, negative_price_active = self._planning_engine.battery.build_plan(
                self.site_state,
                battery_mode=self.battery_mode,
                min_soc=_min_soc,
                max_soc=_max_soc,
                sell_full_sticky=self._sell_ceiling_active,
                cheap_threshold=float(entry_value(self.config_entry, CONF_CHEAP_PRICE_THRESHOLD, DEFAULT_CHEAP_PRICE_THRESHOLD)),
                expensive_threshold=float(entry_value(self.config_entry, CONF_EXPENSIVE_PRICE_THRESHOLD, DEFAULT_EXPENSIVE_PRICE_THRESHOLD)),
                allow_grid_charge=_automatic_grid_allowed,
                allow_negative_export=_allow_neg_export,
                export_limit_default_w=self._default_export_limit_w,
                learned_reserve_pct=learned_reserve_pct,
                capacity_kwh=_capacity,
                load_hourly_w=_load_hourly,
                solar_charge_priority_soc=solar_charge_priority,
                peak_reserve=peak_reserve,
                battery_care_soc=self.battery_care_soc,
            )
        # Asymmetric EV control: increases use the slow two-minute average;
        # sustained grid/battery support switches decreases to instantaneous
        # surplus after a 45-second cloud-dip allowance.
        sample_now = dt_util.utcnow()
        instantaneous_surplus = effective_solar_surplus_w(
            self.site_state,
            self.battery_control_enabled,
        )
        self._surplus_samples.append((sample_now, instantaneous_surplus))
        cutoff = sample_now - timedelta(seconds=EV_SURPLUS_AVERAGE_SECONDS)
        self._surplus_samples = [(t, v) for (t, v) in self._surplus_samples if t >= cutoff]
        averaged_surplus = sum(v for _, v in self._surplus_samples) / len(self._surplus_samples)
        _ev_supported = bool(
            self.ev_mode == EV_MODE_SOLAR_ONLY
            and _ev_runtime == "charging"
            and (
                self.site_state.grid_import_power_w >= EV_SUPPORT_GRID_IMPORT_W
                or self.site_state.battery_power_w >= EV_SUPPORT_BATTERY_DRAW_W
            )
        )
        if _ev_supported:
            if self._ev_support_since is None:
                self._ev_support_since = sample_now
        else:
            self._ev_support_since = None
        _support_elapsed = (
            (sample_now - self._ev_support_since).total_seconds()
            if self._ev_support_since is not None
            else None
        )
        controlled_surplus, self._ev_support_backoff_active = _controlled_ev_surplus(
            averaged_surplus,
            instantaneous_surplus,
            _support_elapsed,
        )

        # EV solar charging is gated by the user's EV house-battery threshold.
        # The global solar charge-priority SOC still shapes the battery plan,
        # but it must not silently override this UI number.
        effective_battery_threshold = _ev_solar_effective_battery_threshold(
            priority_enabled=self.ev_solar_battery_priority,
            user_threshold=self.ev_solar_battery_threshold,
            negative_price_active=negative_price_active,
        )

        ev_plan = self._planning_engine.ev.build_plan(
            self.site_state,
            ev_mode=self.ev_mode,
            ev_max_amps=ev_max_amps,
            ev_solar_min_surplus_w=ev_solar_min_surplus_w,
            ev_windows=ev_windows,
            can_reclaim_battery_charge=self.battery_control_enabled,
            ev_solar_battery_threshold=effective_battery_threshold,
            ev_required_hours=ev_required_hours,
            ev_ready_hour=self.ev_ready_hour,
            solar_surplus_override=controlled_surplus,
            ev_target_soc=self.ev_target_soc,
            ev_charge_speed_pct_h=ev_charge_speed_pct_h,
            ev_min_soc=self.ev_min_soc,
            ev_charge_until_complete=self.ev_charge_until_complete,
            ev_minimum_recovery_complete=_ev_minimum_recovery_complete,
            ev_phase_capability=self._ev_session.phase_capability.value,
        )

        _minimum_recovery = self._ev_minimum_recovery
        if (
            self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST
            and _minimum_recovery is not None
            and not _minimum_recovery.complete
            and ev_plan.desired_action == "resume"
        ):
            ev_plan = replace(
                ev_plan,
                reason=(
                    f"Car {_minimum_recovery.anchor_soc_pct:.0f}% below minimum "
                    f"{_minimum_recovery.target_soc_pct:.0f}% — metered recovery "
                    f"{_minimum_recovery.delivered_kwh:.2f}/"
                    f"{_minimum_recovery.required_kwh:.2f} kWh, charging regardless of price"
                ),
            )

        # Phase E: a manual EV override is an explicit user action and wins over
        # the AI plan (and suppresses the solar-only auto-adjustments below).
        ev_override_active = self.ev_override != EV_OVERRIDE_AUTO
        if ev_override_active:
            forced_ev = build_override_ev_plan(self.ev_override, ev_max_amps=ev_max_amps)
            if forced_ev is not None:
                ev_plan = forced_ev

        _ev_grid_budget_exhausted = self._update_ev_solar_grid_budget(dt_util.utcnow())
        if not ev_override_active:
            ev_plan = self._apply_ev_solar_session_hysteresis(
                ev_plan,
                now=dt_util.utcnow(),
                runtime_state=_ev_runtime,
                grid_budget_exhausted=_ev_grid_budget_exhausted,
            )

        # Save last tick's soak state BEFORE resetting, so the engage-edge check below
        # (init amps only on the FIRST tick the gate opens) survives the per-tick reset.
        # Resetting the live flag every tick is what makes it False whenever the gate is
        # not met OR this block isn't entered (non-solar-only / manual override).
        _soak_was_active = self._ev_curtailment_soak_active
        self._ev_curtailment_soak_active = False
        if ev_override_active or self.ev_mode != EV_MODE_SOLAR_ONLY:
            ev_plan = self._apply_ev_phase_transition(
                ev_plan,
                now=dt_util.utcnow(),
                ev_max_amps=ev_max_amps,
            )
        if not ev_override_active and self.ev_mode == EV_MODE_SOLAR_ONLY:
            now = dt_util.utcnow()
            ev_is_connected = _ev_runtime != "disconnected"

            # EV curtailment-soak (v0.24.41): when export is blocked/<=0 AND the battery is
            # full/near-full, the inverter CURTAILS PV, so the measured surplus that normally
            # sizes the offer is artificially low and starves the car while free solar is
            # thrown away. Use the car as a controlled dump-load: OVERRIDE the offer with a
            # hill-climb on GRID IMPORT — ramp up while grid ~0 (the extra draw is covered by
            # previously-curtailed PV), back off when grid import persists. Pure EV-offer
            # override; the battery/inverter registers (sell OFF, Zero export to CT, Load
            # first) are untouched by this — the EV_SOLAR_PRIORITY block below still runs.
            _soak_slot = (
                current_price_slot(self.site_state.price_slots, self.site_state.timestamp)
                if self.site_state.price_slots else None
            )
            _soak_export_blocked = negative_price_active or (
                _soak_slot is not None and _soak_slot.export_value is not None
                and _soak_slot.export_value <= 0.0
            )
            _soak_max_soc = float(entry_value(self.config_entry, CONF_BATTERY_MAX_SOC, DEFAULT_BATTERY_MAX_SOC))
            if ev_curtailment_soak_gate(
                ev_mode=self.ev_mode,
                ev_connected=ev_is_connected,
                export_blocked=bool(_soak_export_blocked),
                soc_pct=self.site_state.battery_soc_pct,
                max_soc_pct=_soak_max_soc,
                pv_power_w=self.site_state.pv_power_w,
                near_full_margin_pct=EV_SOAK_NEAR_FULL_MARGIN_PCT,
                min_pv_w=EV_SOAK_MIN_PV_W,
            ):
                self._ev_curtailment_soak_active = True
                _soak_amps = self._ev_soak_ramp_step(
                    now, was_active=_soak_was_active,
                    grid_import_w=self.site_state.grid_import_power_w,
                    battery_power_w=self.site_state.battery_power_w, ev_max_amps=ev_max_amps,
                )
                ev_plan = replace(
                    ev_plan,
                    reason=f"Negative export: using EV as solar curtailment soak ({_soak_amps} A)",
                    desired_enabled=True,
                    desired_amps=_soak_amps,
                    desired_circuit_currents=(_soak_amps, _soak_amps, _soak_amps),
                    desired_phase_mode="auto_phase",
                    desired_action="resume",
                )
            ev_plan = self._apply_ev_phase_transition(
                ev_plan,
                now=now,
                ev_max_amps=ev_max_amps,
            )
            # Sticky: keep EV-solar priority through brief charger dips so the
            # battery strategy doesn't flip every few seconds and churn the
            # inverter settings.
            if ev_drawing_real_power(self.site_state):
                self._ev_active_until = now + timedelta(seconds=EV_ACTIVE_HOLD_SECONDS)
            ev_recently_active = self._ev_active_until is not None and now < self._ev_active_until

            if should_prioritize_ev_solar(
                ev_plan,
                battery_control_enabled=self.battery_control_enabled,
                ev_recently_active=ev_recently_active,
            ):
                # The car is actively charging on solar ("Ren sol"): PV goes to the
                # car, and the house battery is NEITHER drained into the car NOR
                # sold-from. This is "pure solar" the way it ran well last week — the
                # history (2026-06-17) showed the discharge register lay rock-stable
                # before the broken-cloud days exposed the stall below.
                # A FULL pack can't absorb the PV surplus, so with discharge=0 it is a
                # completely closed buffer (can't charge, can't discharge, sell off) —
                # the Deye MPPT then can't hold a stable point against the bare house+EV
                # load and parks/cycles, importing from grid in full sun (the documented
                # full-battery curtailment; live-proven 2026-06-20: manual discharge
                # 0->70 recovered PV instantly). Only OPEN the discharge when near-full.
                #
                # HYSTERESIS (v0.24.21): opening the discharge lets the full pack cover
                # house/EV dips, so it drains a few % BELOW the engage point. A stateless
                # threshold then flips discharge 70->0 and sell ON->off the instant SOC
                # dips past it, refills, and flips back — a register flap (live 2026-06-22:
                # SOC 100->97% in 4 min crossed the 98% line and discharge dropped to 0).
                # So the near-full state is STICKY: engage at (max_soc - NEAR_FULL), and
                # only release once SOC falls past the deeper (max_soc - RELEASE) band, so
                # a normal near-full micro-dip rides through without flapping.
                _max_soc = float(entry_value(self.config_entry, CONF_BATTERY_MAX_SOC, DEFAULT_BATTERY_MAX_SOC))
                self._ev_full_buffer_active = near_full_buffer_active(
                    self._ev_full_buffer_active,
                    self.site_state.battery_soc_pct,
                    _max_soc,
                    engage_margin=BATTERY_NEAR_FULL_MARGIN_PCT,
                    # Clamp so the option can never collapse the hysteresis deadband:
                    # release must stay clear of the engage margin, else
                    # near_full_buffer_active degenerates to a stateless threshold and the
                    # v0.24.21 full-pack discharge/sell flap returns. Floor = engage + 2%.
                    release_margin=max(
                        BATTERY_NEAR_FULL_MARGIN_PCT + 2.0,
                        float(entry_value(self.config_entry, CONF_EV_FULL_RELEASE_MARGIN_PCT, BATTERY_FULL_RELEASE_MARGIN_PCT)),
                    ),
                )
                _ev_pack_full = self._ev_full_buffer_active
                # A FULL pack can't soak the whole PV surplus, and with sell OFF the
                # leftover is CURTAILED, not exported (live-proven 2026-06-22: pack hit
                # 100% at 13:51 -> PV1 string current collapsed 21 A -> 4 A while the
                # voltage rose 300 -> 360 V toward Voc, ~4 kWh clipped that afternoon
                # at a +0.30 kr/kWh export price). With "Load first" the car is still
                # served BEFORE any export, so selling that leftover doesn't touch the
                # car's "Ren sol" — it just monetises what would be thrown away. Only
                # when export actually pays (>0); at zero/negative prices curtailing is
                # correct. None export_value (no price data) -> don't sell blind.
                _cur_slot = (
                    current_price_slot(self.site_state.price_slots, self.site_state.timestamp)
                    if self.site_state.price_slots
                    else None
                )
                _export_pays = (
                    _cur_slot is not None
                    and _cur_slot.export_value is not None
                    and _cur_slot.export_value > 0.0
                )
                _sell_full_surplus = _ev_pack_full and _export_pays
                # The open-discharge "cover dips from the battery" behaviour is ONLY for
                # solar-only ("Ren sol"), where the car is capped at the PV surplus so the
                # pack net-charges and only brief dips drain it (user pref 2026-06-24). In
                # full-speed / scheduled the car pulls FAR more than the PV (e.g. 11 kW),
                # and with load_includes_ev the battery would "cover the house" straight
                # into the car — draining the pack (user report 2026-07-02: "full hastighed
                # trak også fra batteriet"). So OUTSIDE solar-only the pack is PROTECTED:
                # discharge=0 (never fed the car) + sell OFF (so discharge=0 never rides
                # with sell=ON, the stall pair). PV can still CHARGE it; the car takes grid.
                _is_solar_ev = ev_covers_dips_from_battery(ev_plan.mode)
                battery_plan = replace(
                    battery_plan,
                    strategy="EV_SOLAR_PRIORITY",
                    reason=(
                        f"{battery_plan.reason} | " + (
                            (
                                "EV solar-only: PV to the car first; the house battery covers "
                                "cloud dips (from battery, not grid)"
                                + (
                                    f"; pack full + export pays {_cur_slot.export_value:.2f} kr "
                                    "-> selling the surplus the car can't absorb (else curtailed)"
                                    if _sell_full_surplus
                                    else ""
                                )
                            )
                            if _is_solar_ev
                            else "EV full-speed/planlagt: bilen tager nettet; husbatteriet "
                            "beskyttes via TOU-hold (det fysiske afladningsregister forbliver 70 A)"
                        )
                    ),
                    desired_grid_charge=False,
                    # solar_sell: OFF while the car charges on solar, EXCEPT when the
                    # pack is FULL and export pays (_sell_full_surplus) — then we sell
                    # the leftover the car can't absorb instead of curtailing it. The
                    # PV/MPPT stall on this Deye firmware is the REGISTER PAIR
                    # solar_sell=ON + discharge=0 (the v0.23.0 quirk family; live-proven
                    # 2026-06-17: discharge 0 A -> PV 276 W, 70 A -> PV 3218 W same
                    # instant — but ONLY while sell was on). solar_sell stays OFF below
                    # near-full and only switches ON at a full pack with a positive export
                    # (sell the surplus the car can't absorb). The discharge is OPEN both
                    # below and at full (see below), so sell=ON never rides with
                    # discharge=0. "Load first" + the CT clamp (v0.24.2) serve car/house
                    # first and block battery->grid; only true PV surplus is exported.
                    desired_solar_sell=(_sell_full_surplus if _is_solar_ev else False),
                    desired_energy_priority="Load first",
                    desired_limit_control_mode="Zero export to CT",
                    # Full-rate charge register: the battery absorbs whatever surplus
                    # the car doesn't take (until full), never a trickle inherited
                    # from an earlier SELL slot.
                    desired_max_charge_current_a=float(SELL_SAFE_CHARGE_A),
                    # Discharge: OPEN (full rate) ALWAYS in EV-solar (user pref 2026-06-24:
                    # "Ren sol shouldn't buy grid — cover the dips from the battery"). On a
                    # cloud dip the car draws more than the (reduced) PV; with the discharge
                    # OPEN the deficit is covered from the BATTERY (down to its TOU floor),
                    # not the GRID. On a sunny day the car ~= the surplus so the pack net-
                    # charges; only dips drain it. Stall-safe: the stall is sell=ON +
                    # discharge=0 — here discharge is always OPEN (sell rides with it at a
                    # full pack), and the CT clamp still blocks battery->grid (an open
                    # discharge only covers the load). Also removes the old 98% discharge
                    # flap entirely (the register is now a constant 70A, never toggled).
                    # Outside solar-only the TOU hold protects the shared pack;
                    # the physical discharge register still stays open at 70 A.
                    desired_discharge_current_a=self.battery_discharge_current,
                    discharge_intent="allow" if _is_solar_ev else "hold",
                )

        # Negative TOTAL import price (spot + tariff): you are PAID to import, so
        # force the EV to charge at max — it's the biggest controllable load and soaks
        # up the paid energy (the battery plan already grid-charges in parallel). Uses
        # the slot's TOTAL price, not spot. Respects a manual EV override and only acts
        # when the charger is connected. Applies in every EV mode.
        _neg_slot = (
            current_price_slot(self.site_state.price_slots, self.site_state.timestamp)
            if self.site_state.price_slots
            else None
        )
        negative_import_active = (
            _neg_slot is not None and _neg_slot.total_import_price < NEGATIVE_IMPORT_ABSORB_THRESHOLD
        )
        if (
            negative_import_active
            and ev_plan.mode != EV_MODE_SOLAR_ONLY
            and ev_plan.desired_action == "resume"
            and not ev_override_active
            and self.ev_control_enabled
            and (self.site_state.easee_status or "").lower()
            not in ("disconnected", "", "unknown", "unavailable")
        ):
            # A COMPLETE full-power plan with CONSTANT max values on every axis:
            # max charger amps AND max per-phase circuit currents (clearing any
            # stale solar circuit cap that would otherwise throttle the forced
            # charge to e.g. 8 A) AND a fixed phase mode. Constants don't vary, so
            # unlike the cloud-varying solar values they inherit, they can't flap
            # the apply gate (the v0.22.1 bounce: 22 changes in 40 min).
            ev_plan = replace(
                ev_plan,
                reason=f"paid to import (total {_neg_slot.total_import_price:.2f} kr/kWh < 0) — force-charging the EV to absorb it",
                desired_enabled=True,
                desired_amps=ev_max_amps,
                desired_circuit_currents=(ev_max_amps, ev_max_amps, ev_max_amps),
                desired_phase_mode="auto_phase",
                desired_action="resume",
            )

        # Set a healthy discharge-current limit whenever the plan didn't explicitly
        # set one, so "Aflad til hus" actually discharges the battery to cover the
        # house instead of importing from the grid. Hold intent is resolved into
        # a TOU floor by the compiler; the physical current register stays open.
        # The configured value is a
        # LIMIT, not a setpoint — the battery only delivers what the house needs.
        if battery_plan.desired_discharge_current_a is None:
            battery_plan = replace(
                battery_plan,
                desired_discharge_current_a=self.battery_discharge_current,
            )
        # Set the full/bulk charge-current limit whenever the plan didn't set one,
        # so the battery can absorb the solar surplus (otherwise PV is curtailed
        # when export is blocked). This is the configured ceiling, not a setpoint.
        if battery_plan.desired_max_charge_current_a is None:
            battery_plan = replace(
                battery_plan,
                desired_max_charge_current_a=self.battery_charge_current,
            )
        # Firmware-contract backstop (deye_contract): solar_sell=ON must never
        # ride with a sub-sell-safe charge register (the trickle+sell stall).
        battery_plan = floor_sell_safe(battery_plan)

        # Sell-throttle (v0.24.15): while SELLING surplus with a cheaper same-day
        # refill window ahead, drop the charge register to 10 A so the surplus EXPORTS
        # now (high price) and the pack refills later from the cheaper/negative-priced
        # sun. Price-based (any "high now, cheaper sun later" shape), self-releasing at
        # the day's cheapest hours. Runs AFTER floor_sell_safe and intentionally
        # overrides it. GATED ON LIVE PV (pv_power_w): a stable 10A+sell setpoint is NOT
        # universally safe — at night (PV≈0) it forms the v0.23.0 stall pair and parks the
        # battery→house discharge onto the grid (confirmed live 2026-06-25). With no PV
        # there is nothing to "sell now" anyway, so the throttle simply does not fire and
        # the charge register stays at the full sell-safe rate (open buffer).
        battery_plan = apply_sell_throttle(
            battery_plan,
            price_slots=self.site_state.price_slots,
            solar_slots=self.site_state.solar_slots,
            load_hourly_w=_load_hourly,
            now=self.site_state.timestamp,
            soc_pct=self.site_state.battery_soc_pct,
            max_soc_pct=_max_soc,
            capacity_kwh=_capacity,
            pv_power_w=self.site_state.pv_power_w,
            load_power_w=self.site_state.load_power_w,
            peak_charge_goal=bool(_slot and _slot.peak_charge_goal),
        )
        # Phase E: a manual battery override is an explicit user action and wins
        # over the AI plan, EV-solar priority and the current restoration above.
        if self.battery_override != BATTERY_OVERRIDE_AUTO:
            _ov_slot = (
                current_price_slot(self.site_state.price_slots, self.site_state.timestamp)
                if self.site_state.price_slots else None
            )
            _ov_export_pays = _manual_overflow_export_allowed(
                self.site_state,
                export_value=_ov_slot.export_value if _ov_slot is not None else None,
                max_soc_pct=_max_soc,
            )
            forced_battery = _build_guarded_manual_battery_plan(
                self.battery_override,
                export_limit_default_w=self._default_export_limit_w,
                charge_current_a=self.battery_charge_current,
                discharge_current_a=self.battery_discharge_current,
                allow_overflow_export=_ov_export_pays,
                battery_temperature_c=self.site_state.battery_temperature_c,
            )
            if forced_battery is not None:
                battery_plan = forced_battery

        # #5: LFP cold-charge guard — never command grid-charging a freezing pack,
        # including an explicit force-charge override. It runs after every planner
        # and override transformation so manual intent cannot bypass the cell guard.
        battery_plan = apply_cold_guard(
            battery_plan, self.site_state.battery_temperature_c,
            min_charge_temp_c=BATTERY_MIN_CHARGE_TEMP_C,
        )

        # Anti-hunt mode dwell: a plan that flips strategy every tick (IDLE<->DISCHARGE
        # at a full battery) would toggle the inverter mode fast enough to make the Deye
        # physically hunt (battery swinging +/-4kW charge<->discharge). Rate-limit changes
        # INTO a sell/charge/idle mode to one per BATTERY_MODE_DWELL_SECONDS: when one
        # comes too soon, hold the previous mode (and its strategy label) so control
        # writes nothing new and the inverter settles. Covering the house
        # (DISCHARGE_TO_LOAD), EV-solar priority, safety and override strategies are
        # exempt and apply immediately — the battery must never be stranded in a sell
        # mode while the house draws (no grid import on a sudden deficit).
        _exempt_dwell = mode_dwell_exempt(battery_plan.strategy)
        _desired_mode = (
            battery_plan.desired_solar_sell,
            battery_plan.desired_limit_control_mode,
            battery_plan.desired_energy_priority,
            battery_plan.desired_discharge_current_a,
            battery_plan.desired_max_charge_current_a,
            battery_plan.desired_grid_charge,
            battery_plan.discharge_intent,
        )
        _apply_mode, self._battery_mode_applied, self._battery_mode_at = apply_mode_dwell(
            self._battery_mode_applied,
            self._battery_mode_at,
            _desired_mode,
            dt_util.utcnow(),
            BATTERY_MODE_DWELL_SECONDS,
            exempt=_exempt_dwell,
        )
        if _apply_mode == _desired_mode:
            self._battery_mode_strategy = battery_plan.strategy
        else:
            battery_plan = replace(
                battery_plan,
                strategy=self._battery_mode_strategy or battery_plan.strategy,
                desired_solar_sell=_apply_mode[0],
                desired_limit_control_mode=_apply_mode[1],
                desired_energy_priority=_apply_mode[2],
                desired_discharge_current_a=_apply_mode[3],
                desired_max_charge_current_a=_apply_mode[4],
                desired_grid_charge=_apply_mode[5],
                discharge_intent=_apply_mode[6],
                reason=f"{battery_plan.reason} | inverter-mode held {BATTERY_MODE_DWELL_SECONDS}s (anti-hunt)",
            )

        safe_reasons = _control_safe_reasons(
            self.site_state,
            automation_enabled=self.automation_enabled,
            pause_until=self.pause_until,
            now=dt_util.utcnow(),
        )
        # Deye TOU management: align the inverter's per-slot SOC floors with the
        # plan's intent so a stale TOU target can't silently block discharge (or
        # leak the battery during a price-rationed hold). Only the discharge floor
        # is profile-shaped; the capacity tracks current SOC when holding.
        min_soc = float(entry_value(self.config_entry, CONF_BATTERY_MIN_SOC, DEFAULT_BATTERY_MIN_SOC))
        max_soc = float(entry_value(self.config_entry, CONF_BATTERY_MAX_SOC, DEFAULT_BATTERY_MAX_SOC))
        # The TOU floor follows the CURRENT PLAN SLOT (incl. its peak reserve), so the
        # inverter itself holds the reserve pre-peak and releases it at the peak. The
        # legacy fallback derives the same floor reactively.
        base_discharge_floor = min_soc + max(
            profile_for(self.battery_mode).reserve_soc_offset,
            learned_reserve_pct,
        )
        if _slot is not None:
            discharge_floor = _slot.tou_floor_pct
        else:
            discharge_floor = min_soc + max(profile_for(self.battery_mode).reserve_soc_offset, learned_reserve_pct, peak_reserve)
        avoidable_import_floor = self._update_avoidable_import_watchdog(
            battery_plan,
            slot=_slot,
            safe_reasons=safe_reasons,
            now=dt_util.utcnow(),
        )
        if avoidable_import_floor is not None:
            battery_plan = replace(
                battery_plan,
                discharge_intent="allow" if battery_plan.strategy == "RESERVE_HOLD" else battery_plan.discharge_intent,
                desired_discharge_current_a=(
                    self.battery_discharge_current
                    if battery_plan.strategy == "RESERVE_HOLD"
                    else battery_plan.desired_discharge_current_a
                ),
                reason=(
                    f"{battery_plan.reason} | import-vagt: frigiver ubeskyttet "
                    f"TOU-reserve til {avoidable_import_floor:.0f}%"
                ),
            )
        discharge_budget_floor = self._update_discharge_budget_floor(
            battery_plan,
            slot=_slot,
            safe_reasons=safe_reasons,
            now=dt_util.utcnow(),
            min_soc=min_soc,
        )
        if discharge_budget_floor is not None:
            battery_plan = replace(
                battery_plan,
                reason=(
                    f"{battery_plan.reason} | afladningsbudget: målt merforbrug "
                    f"åbner ét ekstra TOU-trin til {discharge_budget_floor:.0f}%"
                ),
            )
        self_consumption_release = self._update_self_consumption_watchdog(
            battery_plan,
            now=dt_util.utcnow(),
        )
        if self_consumption_release:
            battery_plan = replace(
                battery_plan,
                reason=(
                    f"{battery_plan.reason} | selvforbrugs-vagt: konservativ sol kan "
                    "dække huset, frigiver fastlåst TOU-reserve"
                ),
            )
        reserve = resolve_reserve(
            hard_floor=min_soc, max_soc=max_soc,
            committed_floor=_slot.tou_floor_pct if _slot else None,
            fallback_floor=discharge_floor,
            releases=(("avoidable_import", avoidable_import_floor),
                      ("discharge_budget", discharge_budget_floor),
                      ("self_consumption", base_discharge_floor if self_consumption_release else None)),
            peak=_live_peak,
            protected=(bool(safe_reasons) or self.battery_override != BATTERY_OVERRIDE_AUTO
                       or bool(_slot and _slot.peak_charge_goal and _slot.intent == "RESERVE_HOLD")
                       or battery_plan.desired_grid_charge
                       or battery_plan.discharge_intent == "hold"
                       or battery_plan.strategy in {"HOLD", "PROTECT"}),
        )
        discharge_floor = reserve.floor_pct
        self._reserve_decision = reserve
        # EV-BATTERY PROTECT (v0.24.46, user rule 2026-07-06): the house battery must NEVER
        # be discharged to charge the car — except solar_only, which covers dips. The per-mode
        # EV_SOLAR_PRIORITY block only runs for solar_only, so full_speed / scheduled / a
        # MANUAL EV OVERRIDE never reached its protection and the pack drained into the car.
        # This GLOBAL guard runs on the FINAL battery plan (AI or override), so every EV path
        # is covered. ``ev_covers_dips_from_battery`` is True only for solar_only.
        _ev_wants_charge = bool(
            (self.site_state.easee_power_w or 0.0) >= EV_START_CONFIRMED_POWER_W
            and self.mapping.easee_power_entity not in self.site_state.ev_stale_entities
        )
        _ev_covers_dips = (
            ev_covers_dips_from_battery(ev_plan.mode)
            and not getattr(ev_plan, "battery_first_spillover", False)
        )
        battery_plan = apply_ev_battery_protect(
            battery_plan,
            ev_charging=_ev_wants_charge,
            ev_covers_dips=_ev_covers_dips,
        )
        battery_plan = compile_battery_plan(
            battery_plan, soc_pct=self.site_state.battery_soc_pct,
            min_soc=min_soc, discharge_floor=discharge_floor, max_soc=max_soc,
        )

        self.control_plan = self._planning_engine.build_control_plan(
            self.site_state,
            battery_plan=battery_plan,
            ev_plan=ev_plan,
            safe_reasons=safe_reasons,
            negative_price_active=negative_price_active,
            battery_mode=self.battery_mode,
            load_hourly_w=_load_hourly,
            capacity_kwh=_capacity,
            min_soc=float(entry_value(self.config_entry, CONF_BATTERY_MIN_SOC, DEFAULT_BATTERY_MIN_SOC)),
            max_soc=float(entry_value(self.config_entry, CONF_BATTERY_MAX_SOC, DEFAULT_BATTERY_MAX_SOC)),
            learned_reserve_pct=learned_reserve_pct,
            reserve_hold_margin=self.reserve_hold_margin,
            solar_charge_priority_soc=solar_charge_priority,
            charge_current_a=self.battery_charge_current,
            discharge_current_a=self.battery_discharge_current,
            battery_care_soc=self.battery_care_soc,
            grid_charge_rate_kwh=_grid_charge_rate,
            ev_load_by_start=_ev_load_by_start,
            ev_battery_protected=_ev_battery_protected,
            schedule_override=(
                tuple(
                    task for task in self._day_plan.tasks
                    if task.start.timestamp() + max(1, task.duration_minutes) * 60
                    > self.site_state.timestamp.timestamp()
                )
                if self._day_plan else ()
            ),
            replan_reason=self._last_replan_reason,
            allow_grid_charge=_allow_grid_charge and not _cold_grid_charge_blocked,
        )

        self.control_plan = self._supervision_contract_plan(self.control_plan)
        self._update_battery_feedback(tick.now)
        try:
            self._supervise_site(tick.now)
            self._site_supervision_error = None
        except Exception as err:  # noqa: BLE001 - monitoring must not freeze physical protection
            self._site_supervision_error = type(err).__name__
            _LOGGER.exception("Wattson site supervision failed; continuing normal control")
        try:
            await self._async_supervise_ev(tick.local_now)
        except Exception as err:  # noqa: BLE001
            self._ev_supervision_status = {"state": "check_failed", "checked_at": tick.local_now.isoformat(),
                                          "error": type(err).__name__}
            _LOGGER.exception("Wattson EV supervision failed; continuing normal control")
        if not self.shadow_mode and self.automation_enabled and not (
            self.pause_until and tick.now < self.pause_until
        ):
            execution_plan = self.control_plan
            if execution_plan.safe_mode:
                execution_plan = replace(execution_plan, ev=replace(execution_plan.ev,
                    desired_enabled=False, desired_action="pause", desired_amps=None,
                    desired_circuit_currents=None,
                    reason="Required site data unavailable; pause EV independently"))
            self._schedule_execution(execution_plan, tick.now)
        else:
            # A user disabling control also invalidates already queued writes.
            self._klatremis.commands.invalidate()
            self._easee.commands.invalidate()
            await self._actuator_runtime.close()
            self.last_actions = []
            self._execution_results = {}
        if (accounting_due and self._ev_session.connected and self.ev_control_enabled
                and self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST
                and self._ev_session.started_at
                and tick.now.timestamp() - self._ev_session.started_at.timestamp() > 120):
            overview = self.ev_charge_schedule
            waiting_for_data = overview.get("waiting_for_vehicle_data", False)
            if waiting_for_data:
                await self._async_ev_alert("unknown_soc",
                    "Wattson afventer valide bildata og har sat automatisk netladning på pause. "
                    "Bilens SOC eller identitet kunne ikke valideres. Kontroller login og bilens datatidsstempel. "
                    "100 % inden fristen kan ikke garanteres, før der er et pålideligt energigrundlag.")
            elif overview.get("goal_unverified"):
                await self._async_ev_alert("full_goal_unverified",
                    "Wattson kan ikke bekræfte 100 %. Bilen har meldt færdig, eller den sikre energi-grænse er nået. "
                    "Kontroller bilens SOC og dens egen AC-ladegrænse. Wattson kalder ikke et beregnet estimat for et fuldt batteri.")
            if not waiting_for_data and not overview["feasible"]:
                await self._async_ev_alert("deadline_shortfall",
                    ("Bilen melder opladning færdig før Wattsons beregnede SOC-mål. Kontroller bilens egen ladegrænse og SOC-data."
                     if overview["completed_before_goal"] else
                     f"Lademålet kan ikke nås inden fristen {overview['deadline']}. "
                     f"Der mangler plads til {overview['remaining_unserved_kwh']:.1f} kWh. "
                     "Tilpas frist eller mål, og kontroller at bilen accepterer ladning."))
            if not waiting_for_data and self.site_state.ev_soc_pct is None and self._ev_session.deadline_at:
                left = self._ev_session.deadline_at.timestamp() - tick.now.timestamp()
                if left < 4 * 3600:
                    await self._async_ev_alert("unknown_soc",
                        "Wattson bruger et begrænset energibudget for den valgte anden bil. " +
                        "Bilens SOC/identitet er ukendt. Opdater bilens data, eller vælg Niro hvis den er tilsluttet. "
                        "Et bestemt SOC-mål kan ikke garanteres uden bilens data.")
            if self._ev_control_blocked_reason and self._ev_session.deadline_at:
                left = self._ev_session.deadline_at.timestamp() - tick.now.timestamp()
                if left < 3600 and overview["required_kwh"] > 0.1:
                    await self._async_ev_alert("deadline_blocked",
                        f"EV-opladning er blokeret ({self._ev_control_blocked_reason}), og fristen nærmer sig. Kontroller bilen og Easee.")
        self._update_battery_goal_alert(tick.now)
        self._sync_repairs()
        # Self-diagnosis runs AFTER control is applied and must NEVER be able to break the
        # control loop — it is pure observability. Swallow + log any error here.
        if accounting_due:
            try:
                self._accumulate_grid_import_causes(
                    self.control_plan,
                    slot=_slot,
                    base_floor_pct=base_discharge_floor,
                    max_discharge_w=battery_rate_kwh(
                        self.battery_discharge_current
                    ) * 1000.0,
                )
                self._accumulate_ev_shadow(self.control_plan)
                self._check_anomalies()
                self._maybe_daily_digest()
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("Wattson self-diagnosis failed (non-fatal): %s", err)
        self.background.poll("ev_persist", "current")
        self.background.submit("ev_persist", "current",
                               lambda: self._async_persist_ev_session(tick.now))
        self._decision_traces.append(
            now=tick.now,
            plan=self.control_plan,
            state=self.site_state,
            execution=self.execution_status,
        )
        # #6 heartbeat: record this tick + the gap since the previous one.
        _tick_now = tick.now
        if self._last_tick_at is not None:
            self._prev_tick_gap_s = (_tick_now - self._last_tick_at).total_seconds()
        self._last_tick_at = _tick_now
        duration_ms = tick.elapsed_ms()
        self._tick_metrics.record(duration_ms)
        if duration_ms >= TICK_DURATION_WARNING_MS:
            _LOGGER.warning("Wattson coordinator tick took %.0f ms", duration_ms)
        return self.control_plan

    async def _async_apply_plan(self, plan: ControlPlan, now: datetime) -> None:
        if self.mapping is None or self.site_state is None:
            return

        battery_result, ev_result = await asyncio.gather(
            capture_execution("battery", lambda: self._async_apply_battery(plan, now)),
            capture_execution("ev", lambda: self._async_apply_ev(plan, now)),
        )
        self._execution_results = {
            "battery": battery_result,
            "ev": ev_result,
        }

        actions = [*battery_result.actions, *ev_result.actions]
        if battery_result.error:
            _LOGGER.error("Wattson battery execution failed: %s", battery_result.error)
            actions.append(f"Battery execution error: {battery_result.error}")
        if ev_result.error:
            _LOGGER.error("Wattson EV execution failed: %s", ev_result.error)
            actions.append(f"EV execution error: {ev_result.error}")
            self._last_ev_fp = None

        self.last_actions = actions
        self._accumulate_churn(actions, plan)
        self._accumulate_grid_charge(plan)

    def _schedule_execution(self, plan: ControlPlan, now: datetime) -> None:
        for result in self._actuator_runtime.collect():
            previous = self._execution_results.get(result.subsystem)
            has_evidence = bool(result.actions or result.events or result.error or result.physically_verified)
            if has_evidence or previous is None or previous.intent_key != result.intent_key:
                self._execution_results[result.subsystem] = result
            if result.error:
                _LOGGER.error("Wattson %s execution failed: %s", result.subsystem, result.error)
            self._accumulate_churn(list(result.actions), plan)
        self.last_actions = [action for result in self._execution_results.values() for action in result.actions]
        battery_key = self._execution_intent_key(plan, "battery")
        ev_key = self._execution_intent_key(plan, "ev")
        self._actuator_runtime.request("battery", battery_key,
            lambda: self._async_apply_battery(plan, now), self._klatremis.commands.invalidate)
        self._actuator_runtime.request("ev", ev_key,
            lambda: self._async_apply_ev(plan, now), self._easee.commands.invalidate)
        self._accumulate_grid_charge(plan)

    @staticmethod
    def _execution_intent_key(plan: ControlPlan, subsystem: str) -> tuple:
        if subsystem == "ev":
            return (plan.ev.mode, plan.ev.desired_enabled, plan.ev.desired_action,
                    plan.ev.desired_amps, plan.ev.desired_circuit_currents, plan.ev.desired_phase_mode)
        return tuple(getattr(plan.battery, field) for field in (
            "desired_grid_charge", "desired_solar_sell", "desired_energy_priority",
            "desired_limit_control_mode", "desired_export_limit_w", "desired_charge_current_a",
            "desired_discharge_current_a", "desired_max_charge_current_a",
            "desired_tou_capacity_pct", "desired_tou_charge_enable")) + (plan.safe_mode,)

    async def _async_apply_battery(self, plan: ControlPlan, now: datetime) -> list[str]:
        """Continuously re-assert the battery plan (idempotent writes), bounded by
        the inverter cooldown, with master-controller-lock back-off."""
        actions = CommandActions()
        if plan.safe_mode:
            return actions
        # Expire an elapsed contention back-off and re-probe from a clean slate.
        if self._battery_contended_until is not None and now >= self._battery_contended_until:
            self._battery_contended_until = None
            self.contended_entities = []
            self._klatremis.reset_write_history()

        # A manual override is an explicit user action and must always be applied,
        # even if the master lock is in back-off.
        override_active = self.battery_override != BATTERY_OVERRIDE_AUTO
        backed_off = self.master_lock_enabled and self._battery_contended_until is not None and not override_active
        if self.battery_control_enabled and not backed_off:
            if write_allowed(self._last_battery_write_at, INVERTER_WRITE_COOLDOWN_SECONDS, now):
                acts = await self._klatremis.apply_battery_plan(self.mapping, plan.battery, now)
                if acts:
                    self._last_battery_write_at = now
                actions.extend(acts)
                # A competing controller shows up as repeated re-asserts of the SAME
                # value. Don't arm the lock from a forced override's own writes.
                if not override_active:
                    contended = self._klatremis.contended_entities(now)
                    if contended:
                        self.contended_entities = contended
                        self._battery_contended_until = now + timedelta(seconds=MASTER_LOCK_BACKOFF_SECONDS)
                        _LOGGER.warning(
                            "Wattson suspects a competing controller writing %s; backing off battery control",
                            ", ".join(contended),
                        )
            else:
                actions.verified = self._klatremis.battery_plan_converged(self.mapping, plan.battery)
        elif backed_off:
            actions.append(
                f"battery control backed off — competing controller suspected on {', '.join(self.contended_entities)}"
            )

        self.battery_contended = self._battery_contended_until is not None
        return actions

    def _easee_transport_is_stale(self) -> bool:
        """Return whether Easee claims online but its heartbeat has stopped."""
        if self.mapping is None or self.site_state is None:
            return False
        online_entity = getattr(self.mapping, "easee_online_entity", None)
        return bool(
            self.site_state.easee_online is True
            and online_entity
            and online_entity in self.site_state.ev_stale_entities
        )

    async def _async_recover_easee_transport(
        self, now: datetime, *, pause_unverified: EvPlan | None = None,
    ) -> list[str]:
        """Reload a stalled Easee config entry and re-arm EV convergence."""
        if self.mapping is None:
            return []
        target_entity = (
            getattr(self.mapping, "easee_status_entity", None)
            or getattr(self.mapping, "easee_online_entity", None)
            or getattr(self.mapping, "easee_enable_switch", None)
        )
        if not target_entity:
            return []
        if not write_allowed(
            self._last_ev_transport_reload_at,
            EV_TRANSPORT_RELOAD_COOLDOWN_SECONDS,
            now,
        ):
            self._ev_transport_recovery_status = "cooldown"
            return []

        if not self.site_supervisor.transport_reload_allowed(now):
            self._ev_transport_recovery_status = "supervision_cooldown"
            return []

        actions = CommandActions()
        self._last_ev_transport_reload_at = now
        if pause_unverified is not None:
            # A stale power reading cannot authorize an open-ended offer while
            # reconnecting. A failed cloud pause must not block the local reload.
            try:
                actions.extend(await self._easee.apply_ev_plan(
                    self.mapping, self.site_state,
                    replace(pause_unverified, desired_enabled=None,
                            desired_action="pause", desired_amps=0,
                            desired_circuit_currents=(0, 0, 0), desired_phase_mode=None),
                ))
            except CommandFailure as err:
                actions.extend(CommandActions(err.actions, err.events))
                _LOGGER.warning("Wattson could not pause unverified Easee before reconnecting: %s", err)
        self.site_supervisor.record_transport_reload(now)
        await self._async_save_site_supervision()
        # The HA reload service is local, not an Easee cloud command. Discard
        # cloud transport backoff so it cannot prevent its own recovery.
        self._easee.commands.invalidate()
        try:
            await self._easee.commands.call(
                "homeassistant",
                "reload_config_entry",
                {"entity_id": target_entity},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001
            self._ev_transport_recovery_status = "reload_failed"
            _LOGGER.warning("Wattson could not reload stalled Easee transport: %s", err)
            return actions

        self._last_ev_transport_reload_at = now
        self._ev_transport_reload_grace_until = now + timedelta(
            seconds=EV_TRANSPORT_RELOAD_GRACE_SECONDS
        )
        self._ev_transport_reload_count += 1
        self._ev_transport_recovery_status = "reloading"
        self._ev_control_blocked_reason = "easee_transport_recovery"
        self._ev_start_status = "transport_recovering"
        self._ev_start_wait_since = now
        self._last_ev_start_recovery_at = now
        self._ev_start_recovery_attempts = 0
        # The Easee controller cache has been replaced. Re-publish the complete
        # offer after its entities return instead of trusting pre-reload state.
        self._last_ev_fp = None
        self._last_ev_amps = None
        self._last_ev_currents = None
        self._last_ev_current_change_at = None
        self._last_ev_circuit_refresh_at = None
        self._last_ev_write_at = None
        actions.append("easee config entry reloaded after stale start transport")
        return actions

    async def _async_apply_ev(self, plan: ControlPlan, now: datetime) -> list[str]:
        try:
            actions = await self._async_converge_ev(plan, now)
        except CommandFailure:
            self._ev_actuation.command_failed(now)
            self._ev_control_blocked_reason = "easee_command_failed"
            raise
        if actions:
            self._ev_actuation.command_accepted()
        return actions

    async def _async_converge_ev(self, plan: ControlPlan, now: datetime) -> list[str]:
        """Apply EV changes and keep Easee's temporary circuit limit alive.

        Full plan writes remain gated by the cooldown/current deadband. A stable
        charging plan only renews the circuit limit, so its TTL cannot expire and
        expose Easee's higher offline current limit.
        """
        if not self.ev_control_enabled:
            self._ev_control_blocked_reason = "ev_control_disabled"
            return []
        if self.site_supervisor.emergency:
            return await self._async_enforce_ev_emergency(now)
        enable_entity = getattr(self.mapping, "easee_enable_switch", None)
        states = getattr(getattr(self, "hass", None), "states", None)
        enable_state = states.get(enable_entity) if enable_entity and states else None
        charger_disabled = enable_state is not None and enable_state.state == "off"
        grid_entity = getattr(self.mapping, "grid_power_entity", None)
        grid_fresh = bool(
            self.site_state is not None
            and grid_entity
            and grid_entity not in self.site_state.stale_entities
        )
        if (
            self.ev_mode == EV_MODE_SOLAR_ONLY
            and charger_disabled
            and self.site_state is not None
            and grid_fresh
            and self.site_state.grid_export_power_w >= 500.0
        ):
            self._ev_control_blocked_reason = "easee_charger_disabled"
            self._last_ev_fp = None
            last_alert = getattr(self, "_ev_charger_disabled_alert_at", None)
            if last_alert is None or (now - last_alert).total_seconds() >= 1800:
                self._ev_charger_disabled_alert_at = now
                self.background.submit(
                    "ev_charger_disabled_alert", "solar_export",
                    self._async_send_ev_charger_disabled_alert,
                )
            return []
        if not charger_disabled:
            self._ev_charger_disabled_alert_at = None
        else:
            self._ev_control_blocked_reason = "easee_charger_disabled"
            self._last_ev_fp = None
            return []
        easee_status = (self.site_state.easee_status or "").strip().lower()
        requested_ev = plan.ev
        ev = requested_ev
        stale_power_blocks = _ev_staleness_blocks_control(
            self.site_state.ev_stale_entities,
            self.mapping,
            easee_status=easee_status,
            ev_plan=ev,
        )
        blocked_reason = None
        stopping = ev.desired_action == "pause" or ev.desired_enabled is False
        if self.site_state.easee_online is False and not stopping:
            blocked_reason = "easee_offline"
        elif easee_status == "disconnected" or (easee_status in {"", "unknown", "unavailable"} and not stopping):
            blocked_reason = "easee_status_unavailable"
        elif self.site_state.ev_issues and ev.desired_action != "pause":
            blocked_reason = "ev_telemetry_issue"
        elif self.site_state.ev_missing_entities and ev.desired_action != "pause":
            blocked_reason = "ev_telemetry_missing"
        elif stale_power_blocks and not stopping:
            blocked_reason = "ev_power_stale"
        self._ev_control_blocked_reason = blocked_reason
        evidence = self._ev_charging_evidence(now)
        if getattr(self, "_site_ev_reload_requested", False):
            self._site_ev_reload_requested = False
            return await self._async_recover_easee_transport(now, pause_unverified=ev)
        online_entity = getattr(self.mapping, "easee_online_entity", None)
        session = getattr(self, "_ev_session", None)
        # Easee can poll status/power while its stream-only online entity remains
        # unknown. Probe that connection, but never turn unknown into "online"
        # for planning, physical evidence or charger commands.
        transport_blocked = bool(
            self.site_state.easee_online is None and online_entity
            and online_entity in self.site_state.ev_missing_entities
            and not (set(self.site_state.ev_missing_entities) - {online_entity})
            and not self.site_state.ev_issues
            and session is not None and session.connected
            and easee_status in EV_WAITING_TO_START_STATUSES | {"charging"}
            and ev.desired_action is None and ev.desired_enabled is None
            and not getattr(plan, "safe_mode", False)
        )
        probe_due = self._ev_actuation.telemetry_recovery_due(
            ev, now=now, status=easee_status,
            evidence="unknown" if transport_blocked else evidence,
            online=transport_blocked or bool(self.site_state.easee_online
                        and not self.site_state.ev_issues
                        and not self.site_state.ev_missing_entities),
            transport_blocked=transport_blocked,
        )
        if probe_due and write_allowed(
            getattr(self, "_last_ev_transport_reload_at", None),
            EV_TRANSPORT_RELOAD_COOLDOWN_SECONDS, now,
        ):
            self._ev_actuation.telemetry_recovery_attempted(now)
            return await self._async_recover_easee_transport(
                now, pause_unverified=None if transport_blocked else ev,
            )
        if (evidence == "unknown" or transport_blocked) and self._ev_actuation.telemetry_reloaded_at is not None:
            self._ev_control_blocked_reason = "ev_telemetry_unverified"
            self._ev_start_status = "telemetry_unknown"
            if ((now - self._ev_actuation.telemetry_reloaded_at).total_seconds()
                    >= EV_TRANSPORT_RELOAD_GRACE_SECONDS):
                await self._async_ev_alert(
                    "telemetry_unverified",
                    ("Easees online-status er stadig ukendt efter automatisk genforbindelse. "
                     "Wattson starter ikke bilen på ukendte forbindelsesdata. "
                     "Kontroller Easee-forbindelsen." if transport_blocked else
                    "Wattson vil lade bilen, men Easee giver ingen valide effekt- eller "
                    "energimålinger efter automatisk genforbindelse. Pause er forsøgt, "
                    "men kan ikke bekræftes fysisk. Wattson afventer valide data før "
                    "nye startforsøg. Kontroller Easee-forbindelsen."),
                )
            return []
        if blocked_reason:
            # EV is an independent fault domain: skip only Easee writes. Healthy
            # battery control continues and the manual override exposes "blocked".
            self._last_ev_fp = None
            self._ev_start_status = "blocked"
            return []
        power_stale = bool(
            self.mapping
            and self.mapping.easee_power_entity
            and self.mapping.easee_power_entity in self.site_state.ev_stale_entities
        )
        minimum_recovery_active = bool(
            self.ev_mode == EV_MODE_SCHEDULED_CHEAPEST
            and self._ev_minimum_recovery is not None
            and not self._ev_minimum_recovery.complete
        )
        # The hard minimum is explicitly allowed to use grid power and requests a
        # fixed, installation-safe max offer.  Clamping it to 6 A because an idle
        # 0 W sensor has not changed can deadlock cars that need a stronger pilot
        # signal to wake up.
        if power_stale and not minimum_recovery_active and (ev.mode == EV_MODE_SOLAR_ONLY or ev.solar_opportunity):
            ev = _ev_stale_power_bootstrap_plan(ev)
        physically_charging = evidence == "charging"
        self._easee.commands.confirm_action("resume" if physically_charging else "pause"
                                           if evidence == "not_charging" else None)
        wants_charging = ev.desired_action == "resume" or ev.desired_enabled is True
        observed_offer = self._ev_observed_offer(now)
        transition = self._ev_actuation.decide(
            ev, now=now, status=easee_status, evidence=evidence,
            online=bool(self.site_state.easee_online), retune_seconds=self.ev_retune_seconds,
            effective_amps=observed_offer.get("effective_amps"),
            charger_limit_amps=observed_offer.get("dynamic_charger_limit_amps"),
        )
        structural = transition.structural
        within_deadband = transition.within_deadband
        start_recovery_due, stop_recovery_due = transition.start_retry, transition.stop_retry
        offer_repair_due = transition.offer_repair
        if self._ev_start_status == "telemetry_unknown":
            self._ev_control_blocked_reason = "ev_telemetry_unverified"
        elif self._ev_start_status == "start_failed":
            self._ev_control_blocked_reason = "easee_start_failed"
        elif self._ev_start_status == "recovering":
            self._ev_control_blocked_reason = "easee_start_recovery"
        if self._ev_actuation.stop_attempts >= 3:
            self._ev_control_blocked_reason = "easee_stop_failed"
        if physically_charging and self._ev_transport_recovery_status in {"reloading", "verifying"}:
            self._ev_transport_recovery_status = "recovered"
            self._ev_transport_reload_grace_until = None
        if start_recovery_due:
            # A recovery attempt must use the requested offer, not the stale-power
            # 6 A bootstrap that failed to establish a physical session.
            ev = requested_ev
        transport_reload_candidate = bool(
            start_recovery_due and self._easee_transport_is_stale()
        )
        # The initial structural write is followed by the verified start-recovery
        # state machine.  A second independent 60-second nudge used to resend the
        # same charger/circuit tuple throughout Easee's transition states.
        circuit_refresh_due = transition.circuit_refresh
        full_apply = transition.full_apply
        if not full_apply and not circuit_refresh_due:
            return []
        if not write_allowed(self._last_ev_write_at, EV_WRITE_COOLDOWN_SECONDS, now):
            # Cooldown active: leave state unchanged so we retry next tick.
            return []
        if not full_apply:
            acts = await self._easee.refresh_circuit_limit(
                self.mapping,
                ev.desired_circuit_currents,
            )
            if acts:
                self._last_ev_write_at = now
                self._last_ev_circuit_refresh_at = now
            return acts
        acts = await self._easee.apply_ev_plan(
            self.mapping,
            self.site_state,
            ev,
            force_enable=start_recovery_due or (
                self._ev_transport_recovery_status == "reloading" and evidence == "not_charging"
            ),
            override_schedule=start_recovery_due or (
                self._ev_transport_recovery_status == "reloading" and evidence == "not_charging"
            ),
        )
        if acts:
            if self._ev_transport_recovery_status == "reloading" and evidence == "not_charging":
                self._ev_transport_recovery_status = "verifying"
            self._last_ev_write_at = now
            if ev.desired_circuit_currents is not None:
                self._last_ev_circuit_refresh_at = now
        if stop_recovery_due:
            self._last_ev_stop_recovery_at = now
            self._ev_stop_recovery_attempts = getattr(self, "_ev_stop_recovery_attempts", 0) + 1
            if self._ev_stop_recovery_attempts == 3:
                self._ev_control_blocked_reason = "easee_stop_failed"
                await self._async_ev_alert("stop_failed",
                    "Stop er ikke fysisk bekræftet trods pause og 0 A-strømtilbud. "
                    "Wattson fortsætter stopforsøg med begrænset frekvens. "
                    "Kontroller Easee og eventuel ekstern styring; fysisk stop er ikke bekræftet.")
        if start_recovery_due:
            self._last_ev_start_recovery_at = now
            self._ev_start_recovery_attempts += 1
            if self._ev_start_recovery_attempts >= EV_START_FAILED_ATTEMPTS:
                self._ev_start_status = "start_failed"
                self._ev_control_blocked_reason = "easee_start_failed"
                await self._async_ev_alert("start_failed", "Laderen reagerer ikke på Wattsons startforsøg. Der forsøges igen med længere mellemrum. Kontroller bilens og laderens egne tidsplaner og ladetilladelse.")
            else:
                self._ev_start_status = "recovering"
                self._ev_control_blocked_reason = "easee_start_recovery"
        self._last_ev_fp = structural
        if offer_repair_due and acts:
            self._last_ev_offer_repair_at = now
            self._ev_offer_repair_attempts = getattr(self, "_ev_offer_repair_attempts", 0) + 1
        if not within_deadband:
            self._last_ev_amps = ev.desired_amps
            self._last_ev_currents = ev.desired_circuit_currents
            self._last_ev_current_change_at = now
        if transport_reload_candidate:
            acts.extend(await self._async_recover_easee_transport(now))
        return acts

    def _ev_charging_evidence(self, now: datetime) -> str:
        """Missing power is not proof of a failed start; accepted energy is evidence."""
        state = self.site_state
        if not state or not state.easee_online:
            return "offline"
        if state.ev_issues or state.ev_missing_entities:
            return "unknown"
        mapping = self.mapping
        power_stale = bool(mapping and mapping.easee_power_entity in state.ev_stale_entities)
        if not power_stale and state.easee_power_w is not None:
            return "charging" if state.easee_power_w >= EV_START_CONFIRMED_POWER_W else "not_charging"
        session = getattr(self, "_ev_session", None)
        progress = session.energy.counter_progress_at if session else None
        counter_entity = getattr(mapping, "easee_session_entity", None)
        counter_fresh = bool(counter_entity and counter_entity not in state.ev_stale_entities)
        if progress and counter_fresh:
            age = now.timestamp() - datetime.fromisoformat(progress).timestamp()
            if 0 <= age <= 600:
                return "charging"
        return "unknown"

    def _ev_observed_offer(self, now: datetime) -> dict[str, Any]:
        mapping = self.mapping
        entity = mapping.easee_power_entity if mapping else None
        if not entity or not entity.endswith("_power") or not hasattr(self.hass, "states"):
            return {}
        prefix = entity[:-6]
        result = {}
        for name in ("dynamic_charger_limit", "dynamic_circuit_limit", "reason_for_no_current"):
            state = self.hass.states.get(f"{prefix}_{name}")
            if state is None or state.state in {"unknown", "unavailable"}:
                continue
            result[name] = state.state
            if name != "reason_for_no_current":
                reported = getattr(state, "last_reported", state.last_updated)
                try:
                    amps = float(state.state)
                except ValueError:
                    continue
                if name == "dynamic_charger_limit":
                    # A charger limit can remain unchanged (and therefore not
                    # be re-reported) while Easee is online. Keep this distinct
                    # from the circuit limit: the latter is the physical cap.
                    result["dynamic_charger_limit_amps"] = amps
                if 0 <= now.timestamp() - reported.timestamp() <= 180:
                    result["effective_amps"] = min(result.get("effective_amps", amps), amps)
        return result

    def _grid_power_sign_should_be_inverted(self) -> bool:
        configured = bool(entry_value(self.config_entry, CONF_INVERT_GRID_POWER_SIGN, DEFAULT_INVERT_GRID_POWER_SIGN))
        if self.mapping and self.mapping.grid_power_entity == "sensor.klatremishw_deye_total_grid_power":
            return True
        return configured

    @property
    def display_name(self) -> str:
        return str(entry_value(self.config_entry, "name", DEFAULT_NAME))

    @property
    def solar_bias_factor(self) -> float:
        return self._solar_bias_factor

    @property
    def solar_bias_history(self) -> list:
        return list(entry_value(self.config_entry, CONF_SOLAR_BIAS_HISTORY, []) or [])
