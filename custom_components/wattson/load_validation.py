"""Compare saved, time-stamped forecasts with completed Recorder intervals."""
from datetime import datetime
from math import isfinite


class LoadValidation:
    def __init__(self, rows=None):
        self.rows = {}
        for row in rows[-768:] if isinstance(rows, list) else []:
            if (isinstance(row, dict) and isinstance(row.get("start"), (int, float))
                    and isfinite(row["start"]) and isinstance(row.get("hour"), int)
                    and all(isinstance(row.get(k), (int, float)) and isfinite(row[k])
                            for k in ("p50", "p90", "baseline"))):
                clean = dict(row)
                actual = clean.get("actual")
                if not isinstance(actual, (int, float)) or not isfinite(actual) or actual < 0:
                    clean.pop("actual", None)
                self.rows[row["start"]] = clean

    def issue(self, now, median, upper, baseline_for):
        # Fixed lead time and one forecast per delivery hour. Later revisions
        # cannot improve the historical score by seeing part of the outcome.
        for key, p50 in (median or {}).items():
            at = datetime.fromisoformat(key)
            stamp = at.timestamp()
            if at.minute != 0 or not 3600 <= stamp - now.timestamp() < 7200:
                continue
            if key not in (upper or {}):
                continue
            local = at.astimezone(now.tzinfo)
            self.rows.setdefault(stamp, dict(start=stamp, issued=now.timestamp(),
                hour=local.hour, p50=p50, p90=max(p50, upper[key]), baseline=baseline_for(local)))
        cutoff = now.timestamp() - 30 * 86400
        self.rows = {k: v for k, v in self.rows.items() if k >= cutoff}

    def observe(self, stats, now):
        for at, watts in stats:
            stamp = at.timestamp()
            row = self.rows.get(stamp)
            if (row is not None and "actual" not in row and stamp + 3600 <= now.timestamp()
                    and isinstance(watts, (int, float)) and isfinite(watts) and watts >= 0):
                row["actual"] = watts

    def as_list(self):
        return list(self.rows.values())[-768:]

    def status(self):
        groups = {}
        for row in self.rows.values():
            actual = row.get("actual")
            if actual is None:
                continue
            hour = row["hour"]
            period = "morning" if 5 <= hour < 11 else "midday" if 11 <= hour < 16 else "evening" if 16 <= hour < 23 else "night"
            for name in ("all", period):
                groups.setdefault(name, []).append(row)
        return {name: {"samples": len(rows),
                       "delivery_days": len({int(r["start"] // 86400) for r in rows}),
                       "mae_w": round(sum(abs(r["actual"] - r["p50"]) for r in rows) / len(rows), 1),
                       "baseline_mae_w": round(sum(abs(r["actual"] - r["baseline"]) for r in rows) / len(rows), 1),
                       "p90_coverage": round(sum(r["actual"] <= r["p90"] for r in rows) / len(rows), 3)}
                for name, rows in groups.items()}
