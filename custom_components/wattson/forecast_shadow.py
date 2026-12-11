"""Bounded issued-price archive. Never authorizes physical energy commands."""
from datetime import datetime, timedelta, timezone
from math import isfinite

LEAD_BANDS_HOURS = (24, 48, 72, 96, 120, 144, 168, float("inf"))
MAX_OBSERVATIONS = 30 * 100 * len(LEAD_BANDS_HOURS)


def _lead_band(start, observed):
    hours = (start.timestamp() - observed.timestamp()) / 3600
    return next(i for i, limit in enumerate(LEAD_BANDS_HOURS) if hours < limit)


class ForecastShadow:
    def __init__(self, rows=None):
        self.rows = []
        for row in rows[-MAX_OBSERVATIONS:] if isinstance(rows, list) else []:
            try:
                if not isinstance(row, dict):
                    continue
                for name in ("start", "observed_at"):
                    if datetime.fromisoformat(row[name]).tzinfo is None:
                        raise ValueError("naive forecast timestamp")
                if not all(isfinite(float(row[name])) for name in ("predicted",)):
                    continue
                self.rows.append(dict(row))
            except (ValueError, TypeError, KeyError):
                continue

    def observe(self, now, forecasts, published):
        real = {p.start.astimezone(timezone.utc).isoformat(): p.total_import_price for p in published if not p.estimated}
        for row in self.rows:
            if row["start"] in real and row.get("actual") is None:
                row["actual"] = real[row["start"]]
        cutoff = (now - timedelta(days=30)).timestamp()
        self.rows = [r for r in self.rows if datetime.fromisoformat(r["observed_at"]).timestamp() >= cutoff]
        known = {(r["start"], _lead_band(datetime.fromisoformat(r["start"]),
                                        datetime.fromisoformat(r["observed_at"]))) for r in self.rows}
        latest = {}
        for q in sorted(published, key=lambda x: x.start.timestamp()):
            if not q.estimated and q.start.timestamp() <= now.timestamp():
                latest[(q.start.hour, q.start.minute)] = q.total_import_price
        for p in forecasts:
            key = p.start.astimezone(timezone.utc).isoformat()
            identity = (key, _lead_band(p.start, now))
            if p.start.timestamp() <= now.timestamp() or key in real or identity in known:
                continue
            known.add(identity)
            previous = latest.get((p.start.hour, p.start.minute))
            self.rows.append({"start": key, "predicted": p.total_import_price,
                              "observed_at": now.isoformat(), "provider_issued_at": None,
                              "copy_day_baseline": previous, "actual": None})
        self.rows = self.rows[-MAX_OBSERVATIONS:]

    def status(self):
        unique = {}
        for r in self.rows:
            if r.get("actual") is not None:
                # Legacy rows lacked fixed issue buckets. Use the first
                # observation per delivery and lead band after restoring them.
                band = _lead_band(datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["observed_at"]))
                unique.setdefault((r["start"], band), r)
        evaluated = list(unique.values())
        errors = sorted(r["actual"] - r["predicted"] for r in evaluated)
        groups = {}
        for (_, band), row in unique.items():
            groups.setdefault(band, []).append(row)
        paired = [r for r in evaluated if r.get("copy_day_baseline") is not None]
        def paired_score(rows):
            return {"paired": len(rows),
                    "mae": sum(abs(r["actual"]-r["predicted"]) for r in rows) / len(rows) if rows else None,
                    "baseline_mae": sum(abs(r["actual"]-r["copy_day_baseline"]) for r in rows) / len(rows) if rows else None}
        def cheap_window_score(rows):
            days = {}
            for row in rows:
                date = row["start"][:10]
                days.setdefault(date, []).append(row)
            results = []
            for day in days.values():
                if len(day) < 12:
                    continue
                count = max(1, len(day) // 4)
                best = sum(r["actual"] for r in sorted(day, key=lambda r: r["actual"])[:count])
                predicted = sum(r["actual"] for r in sorted(day, key=lambda r: r["predicted"])[:count])
                baseline = sum(r["actual"] for r in sorted(day, key=lambda r: r["copy_day_baseline"])[:count])
                results.append(((predicted-best)/count, (baseline-best)/count))
            return {"delivery_days": len(results),
                    "selection_regret_kr_per_kwh": sum(a for a, _ in results) / len(results) if results else None,
                    "baseline_regret_kr_per_kwh": sum(b for _, b in results) / len(results) if results else None}
        return {"mode": "observe_only", "observations": len(self.rows), "evaluated": len(evaluated),
                "uncertainty": "empirical" if len(errors) >= 20 else "uncalibrated",
                "error_p10": errors[int((len(errors)-1)*.1)] if len(errors) >= 20 else None,
                "error_p90": errors[int((len(errors)-1)*.9)] if len(errors) >= 20 else None,
                "mae": sum(abs(e) for e in errors) / len(errors) if errors else None,
                "paired_mae": paired_score(paired)["mae"],
                "baseline_mae": paired_score(paired)["baseline_mae"],
                "paired": len(paired),
                "by_lead_hours": {str(LEAD_BANDS_HOURS[band]): paired_score(rows) | cheap_window_score(rows)
                    for band, group in groups.items()
                    if (rows := [r for r in group if r.get("copy_day_baseline") is not None])}}
