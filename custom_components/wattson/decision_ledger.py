"""Restart-safe decision ledger, replay scorecard and staged optimizer rollout."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math
from statistics import mean, pstdev
from typing import Any
from .serialization import json_safe
from .physics import DEFAULT_PHYSICS

from .models import PlanTask, SiteState
from .optimizer import ScheduleScore


# A fixed record count silently becomes less than a week when forecast/SOC
# events cause extra replans.  Keep a real time window instead, with a generous
# hard cap as protection against corrupt persisted data.
LEDGER_RETENTION_DAYS = 90
LEDGER_MAX_RECORDS = LEDGER_RETENTION_DAYS * 24 * 12
HOT_REPLAY_RECORDS = 96
PROMOTION_MIN_EVALUATIONS = 96
PROMOTION_MIN_DAYS = 7
PROMOTION_MIN_MEAN_ADVANTAGE_KR = 0.05
PROMOTION_MIN_WIN_RATE = 0.60
PROMOTION_MAX_WORST_REGRET_KR = 0.75
PROMOTION_DECISIVE_EPSILON_KR = 0.005
PROMOTION_MIN_DECISIVE_EVALUATIONS = 24
PROMOTION_MIN_CUMULATIVE_ADVANTAGE_KR = 1.00
PROMOTION_CONFIDENCE_Z = 1.645
CANARY_MIN_DAYS = 2
CANARY_MIN_USES = 16
ROLLBACK_REGRET_KR = 1.0
ROLLBACK_COOLDOWN_DAYS = 7


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _retain_recent(rows: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Retain a calendar window even when replan frequency changes."""
    timestamps = [
        timestamp
        for row in rows
        if (timestamp := _parse_time(str(row.get("at", "")))) is not None
    ]
    reference = now or max(timestamps, default=None)
    if reference is None:
        return rows[-LEDGER_MAX_RECORDS:]
    cutoff = reference - timedelta(days=LEDGER_RETENTION_DAYS)
    return [
        row for row in rows
        if (_parse_time(str(row.get("at", ""))) or reference) >= cutoff
    ][-LEDGER_MAX_RECORDS:]


def _promotion_statistics(rows: list[dict[str, Any]]) -> dict[str, float | int]:
    advantages = [float(row.get("advantage_kr", 0.0)) for row in rows]
    decisive = [
        value for value in advantages
        if abs(value) >= PROMOTION_DECISIVE_EPSILON_KR
    ]
    daily: dict[str, float] = {}
    daily_counts: dict[str, int] = {}
    for row, value in zip(rows, advantages):
        day = str(row.get("at", ""))[:10]
        if day and abs(value) >= PROMOTION_DECISIVE_EPSILON_KR:
            daily[day] = daily.get(day, 0.0) + value
            daily_counts[day] = daily_counts.get(day, 0) + 1
    decisive_mean = mean(decisive) if decisive else 0.0
    # Fifteen-minute intervals on the same day are strongly correlated.  A
    # confidence bound based on them as independent observations promotes a
    # noisy candidate too early; calculate uncertainty from daily outcomes.
    daily_values = [value / daily_counts[day] for day, value in daily.items()]
    standard_error = (
        pstdev(daily_values) / math.sqrt(len(daily_values))
        if len(daily_values) > 1
        else 0.0
    )
    return {
        "decisive": len(decisive),
        "calibrated_days": len(daily_values),
        "neutral": len(advantages) - len(decisive),
        "win_rate": (
            sum(value > 0.0 for value in decisive) / len(decisive)
            if decisive else 0.0
        ),
        "decisive_mean": decisive_mean,
        "cumulative": sum(advantages),
        "lower_confidence_bound": decisive_mean - PROMOTION_CONFIDENCE_Z * standard_error,
        "worst_daily_regret": max((max(0.0, -value) for value in daily.values()), default=0.0),
    }


@dataclass
class OptimizerLifecycle:
    phase: str = "shadow"
    phase_started_at: str | None = None
    candidate_version: str = ""
    comparisons: list[dict[str, Any]] = field(default_factory=list)
    canary_uses: int = 0
    rollback_reason: str | None = None

    @classmethod
    def from_dict(cls, raw: Any) -> "OptimizerLifecycle":
        if not isinstance(raw, dict):
            return cls()
        phase = str(raw.get("phase", "shadow"))
        if phase not in {"shadow", "canary", "active", "rollback"}:
            phase = "shadow"
        return cls(
            phase=phase,
            phase_started_at=raw.get("phase_started_at"),
            candidate_version=str(raw.get("candidate_version", "")),
            comparisons=_retain_recent(list(raw.get("comparisons", []))),
            canary_uses=max(0, int(raw.get("canary_uses", 0))),
            rollback_reason=raw.get("rollback_reason"),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "phase_started_at": self.phase_started_at,
            "candidate_version": self.candidate_version,
            "comparisons": _retain_recent(self.comparisons),
            "canary_uses": self.canary_uses,
            "rollback_reason": self.rollback_reason,
        }

    def _set_phase(self, phase: str, now: datetime, reason: str | None = None) -> None:
        self.phase = phase
        self.phase_started_at = now.isoformat()
        self.rollback_reason = reason
        if phase == "canary":
            self.canary_uses = 0

    def ensure_version(self, *, now: datetime, version: str) -> None:
        if self.candidate_version == version:
            return
        self.phase = "shadow"
        self.phase_started_at = now.isoformat()
        self.candidate_version = version
        self.comparisons = []
        self.canary_uses = 0
        self.rollback_reason = None

    def observe(
        self,
        *,
        now: datetime,
        version: str,
        advantage_kr: float,
        valid: bool,
        live_fault: str | None,
        allow_promotion: bool = True,
    ) -> None:
        self.ensure_version(now=now, version=version)
        self.comparisons.append(
            {
                "at": now.isoformat(),
                "advantage_kr": round(float(advantage_kr), 4),
                "valid": bool(valid),
                "live_fault": live_fault,
            }
        )
        self.comparisons = _retain_recent(self.comparisons, now)

        if self.phase in {"canary", "active"}:
            if live_fault:
                self._set_phase("rollback", now, live_fault)
                return
            if not valid:
                self._set_phase("rollback", now, "candidate_invariant_failed")
                return
            if advantage_kr < -ROLLBACK_REGRET_KR:
                self._set_phase("rollback", now, "candidate_model_regret")
                return

        if self.phase == "rollback":
            started = _parse_time(self.phase_started_at)
            if started is not None and now - started >= timedelta(days=ROLLBACK_COOLDOWN_DAYS):
                self._set_phase("shadow", now)
                self.comparisons = []
            return

        valid_rows = [row for row in self.comparisons if row.get("valid")]
        if not allow_promotion:
            if self.phase != "shadow":
                self._set_phase("shadow", now, "promotion_requires_validated_replay")
            return
        if self.phase == "shadow" and len(valid_rows) >= PROMOTION_MIN_EVALUATIONS:
            days = {str(row.get("at", ""))[:10] for row in valid_rows if row.get("at")}
            stats = _promotion_statistics(valid_rows)
            if (
                len(days) >= PROMOTION_MIN_DAYS
                and stats["calibrated_days"] >= PROMOTION_MIN_DAYS
                and stats["decisive"] >= PROMOTION_MIN_DECISIVE_EVALUATIONS
                and stats["decisive_mean"] >= PROMOTION_MIN_MEAN_ADVANTAGE_KR
                and stats["win_rate"] >= PROMOTION_MIN_WIN_RATE
                and stats["cumulative"] >= PROMOTION_MIN_CUMULATIVE_ADVANTAGE_KR
                and stats["lower_confidence_bound"] > 0.0
                and stats["worst_daily_regret"] <= PROMOTION_MAX_WORST_REGRET_KR
            ):
                self._set_phase("canary", now)
        elif self.phase == "canary":
            started = _parse_time(self.phase_started_at)
            if (
                started is not None
                and now - started >= timedelta(days=CANARY_MIN_DAYS)
                and self.canary_uses >= CANARY_MIN_USES
            ):
                self._set_phase("active", now)

    def mark_candidate_used(self) -> None:
        if self.phase in {"canary", "active"}:
            self.canary_uses += 1

    @property
    def status(self) -> dict[str, Any]:
        valid = [row for row in self.comparisons if row.get("valid")]
        advantages = [float(row.get("advantage_kr", 0.0)) for row in valid]
        stats = _promotion_statistics(valid)
        return {
            "phase": self.phase,
            "phase_started_at": self.phase_started_at,
            "candidate_version": self.candidate_version,
            "evaluations": len(valid),
            "days_observed": len({str(row.get("at", ""))[:10] for row in valid}),
            "mean_advantage_kr": round(mean(advantages), 4) if advantages else 0.0,
            "decisive_evaluations": stats["decisive"],
            "neutral_evaluations": stats["neutral"],
            "decisive_mean_advantage_kr": round(float(stats["decisive_mean"]), 4),
            "cumulative_advantage_kr": round(float(stats["cumulative"]), 4),
            "advantage_basis": "overlapping_model_comparisons_not_cash_savings",
            "lower_confidence_bound_kr": round(float(stats["lower_confidence_bound"]), 4),
            "win_rate": round(float(stats["win_rate"]), 3),
            "worst_regret_kr": round(max((max(0.0, -value) for value in advantages), default=0.0), 4),
            "worst_daily_regret_kr": round(float(stats["worst_daily_regret"]), 4),
            "canary_uses": self.canary_uses,
            "rollback_reason": self.rollback_reason,
        }


@dataclass
class DecisionLedger:
    records: list[dict[str, Any]] = field(default_factory=list)
    lifecycle: OptimizerLifecycle = field(default_factory=OptimizerLifecycle)

    @classmethod
    def from_dict(cls, raw: Any) -> "DecisionLedger":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            records=_retain_recent(list(raw.get("records", [])))[-HOT_REPLAY_RECORDS:],
            lifecycle=OptimizerLifecycle.from_dict(raw.get("lifecycle")),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": 2,
            "records": _retain_recent(self.records)[-HOT_REPLAY_RECORDS:],
            "lifecycle": self.lifecycle.as_dict(),
        }

    def append(self, record: dict[str, Any]) -> None:
        self.records.append(record)
        self.records = _retain_recent(self.records)[-HOT_REPLAY_RECORDS:]

    def attach_outcome(self, outcome: dict[str, Any]) -> None:
        if self.records:
            self.records[-1]["realized_outcome"] = outcome

    @property
    def replay_status(self) -> dict[str, Any]:
        rows = [record.get("comparison", {}) for record in self.records]
        valid = [row for row in rows if row.get("candidate_valid")]
        advantages = [float(row.get("advantage_kr", 0.0)) for row in valid]
        outcomes = [
            record.get("realized_outcome", {})
            for record in self.records
            if record.get("realized_outcome", {}).get("candidate_valid")
        ]
        realized = [float(row.get("advantage_kr", 0.0)) for row in outcomes]
        return {
            "exact_records": sum(record.get("schema") == 2 for record in self.records),
            "incomplete_legacy_records": sum(record.get("schema") != 2 for record in self.records),
            "full_replay_archive": "daily_partitions_90_days",
            "oldest_record": self.records[0].get("at") if self.records else None,
            "newest_record": self.records[-1].get("at") if self.records else None,
            "replay_mean_advantage_kr": round(mean(advantages), 4) if advantages else 0.0,
            "replay_wins": sum(value > 0.0 for value in advantages),
            "replay_losses": sum(value < 0.0 for value in advantages),
            "realized_intervals": len(realized),
            "realized_mean_advantage_kr": round(mean(realized), 5) if realized else 0.0,
            "realized_wins": sum(value > 0.0 for value in realized),
            "realized_losses": sum(value < 0.0 for value in realized),
        }


def _tasks(tasks: tuple[PlanTask, ...] | list[PlanTask]) -> list[dict[str, Any]]:
    return json_safe(tasks)


def _score(score: ScheduleScore) -> dict[str, Any]:
    return {
        "expected_cost_kr": score.expected_cost_kr,
        "risk_adjusted_cost_kr": score.risk_adjusted_cost_kr,
        "worst_cost_kr": score.worst_cost_kr,
        "valid": score.valid,
        "violations": list(score.violations),
        "scenarios": [
            {
                "name": item.name,
                "cost_kr": item.cost_kr,
                "import_kwh": item.import_kwh,
                "export_kwh": item.export_kwh,
                "end_soc_pct": item.end_soc_pct,
                "min_soc_pct": item.min_soc_pct,
            }
            for item in score.scenarios
        ],
    }


def build_decision_record(
    *,
    now: datetime,
    version: str,
    replan_reason: str,
    state: SiteState,
    active_tasks: tuple[PlanTask, ...],
    candidate_tasks: tuple[PlanTask, ...],
    active_score: ScheduleScore,
    candidate_score: ScheduleScore,
    selected_engine: str,
    candidate_source: str,
    load_p50_by_start: dict,
    load_p90_by_start: dict,
    ev_load_by_start: dict,
    config: dict[str, Any],
) -> dict[str, Any]:
    """Compact exact input/output snapshot for deterministic replay."""
    return {
        "schema": 2,
        "local_timezone": getattr(state.timestamp.tzinfo, "key", None),
        "physics": json_safe(DEFAULT_PHYSICS),
        "normalized_input": json_safe(state),
        "at": now.isoformat(),
        "version": version,
        "replan_reason": replan_reason,
        "selected_engine": selected_engine,
        "candidate_source": candidate_source,
        "state": {
            "soc_pct": round(state.battery_soc_pct, 3),
            "battery_temperature_c": state.battery_temperature_c,
            "ev_runtime": state.easee_status,
            "ev_soc_pct": state.ev_soc_pct,
        },
        "prices": [
            [
                slot.start.isoformat(),
                slot.spot_price,
                slot.tariff,
                slot.total_import_price,
                slot.export_value,
                slot.estimated,
            ]
            for slot in state.price_slots[:48]
        ],
        "solar": [
            [
                slot.start.isoformat(),
                slot.pv_estimate_kwh,
                slot.pv_estimate10_kwh,
                slot.pv_estimate90_kwh,
            ]
            for slot in state.solar_slots[:48]
        ],
        "load_p50": [[str(key), value] for key, value in load_p50_by_start.items()],
        "load_p90": [[str(key), value] for key, value in load_p90_by_start.items()],
        "ev_load": [[key.isoformat(), value] for key, value in ev_load_by_start.items()],
        "config": json_safe(config),
        "active_tasks": _tasks(active_tasks),
        "candidate_tasks": _tasks(candidate_tasks),
        "comparison": {
            "advantage_kr": round(
                active_score.risk_adjusted_cost_kr
                - candidate_score.risk_adjusted_cost_kr,
                4,
            ),
            "candidate_valid": candidate_score.valid,
            "active": _score(active_score),
            "candidate": _score(candidate_score),
        },
    }
