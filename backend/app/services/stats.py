"""Uptime windows, latency percentiles, and chart series.

Uptime definition: successes / total completed scheduled checks in the
window. Windows with zero samples return uptime=None — the UI renders
"no data" rather than an invented percentage.

Percentiles: exact `percentile_cont` over successful checks in the window.
At MVP scale this is cheap and precise; the rollup path (hourly buckets)
is documented in README for when raw history grows.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CheckResult, Monitor
from app.schemas import LatencyPoint, WindowStat

WINDOWS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}

# Bucket sizing keeps series legible (~300 points) regardless of range.
BUCKETS = {"24h": 300, "7d": 1800, "30d": 7200}  # seconds

STALE_MULTIPLIER = 3  # stale when no check for 3x the interval


async def window_stats(db: AsyncSession, monitor_id: UUID) -> dict[str, WindowStat]:
    now = datetime.now(UTC)
    cols = []
    for label, delta in WINDOWS.items():
        cutoff = now - delta
        in_window = CheckResult.checked_at >= cutoff
        cols += [
            func.count().filter(in_window).label(f"{label}_samples"),
            func.count().filter(in_window & CheckResult.success).label(f"{label}_ok"),
            func.percentile_cont(0.5)
            .within_group(CheckResult.latency_ms)
            .filter(in_window & CheckResult.success)
            .label(f"{label}_p50"),
            func.percentile_cont(0.95)
            .within_group(CheckResult.latency_ms)
            .filter(in_window & CheckResult.success)
            .label(f"{label}_p95"),
        ]
    row = (await db.execute(select(*cols).where(CheckResult.monitor_id == monitor_id))).one()
    out: dict[str, WindowStat] = {}
    for i, label in enumerate(WINDOWS):
        samples, ok = int(row[i * 4]), int(row[i * 4 + 1])
        out[label] = WindowStat(
            samples=samples,
            successes=ok,
            uptime_pct=round(ok / samples * 100, 3) if samples else None,
            p50_ms=_r(row[i * 4 + 2]),
            p95_ms=_r(row[i * 4 + 3]),
        )
    return out


def _r(v) -> float | None:
    return round(float(v), 1) if v is not None else None


def is_stale(monitor: Monitor, now: datetime | None = None) -> bool:
    """A monitor is stale (unknown) when it should have been checked but
    wasn't — never conflated with 'down'."""
    now = now or datetime.now(UTC)
    if monitor.is_paused or monitor.last_checked_at is None:
        return False
    horizon = monitor.last_checked_at + timedelta(seconds=monitor.interval_seconds * STALE_MULTIPLIER)
    return horizon < now


async def latency_series(db: AsyncSession, monitor_id: UUID, range_key: str) -> tuple[int, list[LatencyPoint]]:
    if range_key not in BUCKETS:
        raise ValueError("range must be one of 24h, 7d, 30d")
    bucket = BUCKETS[range_key]
    cutoff = datetime.now(UTC) - WINDOWS[range_key]
    stmt = (
        select(
            func.date_bin(text(f"'{bucket} seconds'"), CheckResult.checked_at, text("'2000-01-01'")).label("ts"),
            func.avg(case((CheckResult.success, CheckResult.latency_ms), else_=None)).label("avg_lat"),
            func.avg(case((CheckResult.success, 1.0), else_=0.0)).label("rate"),
            func.count().label("n"),
        )
        .where(CheckResult.monitor_id == monitor_id, CheckResult.checked_at >= cutoff)
        .group_by("ts")
        .order_by("ts")
    )
    rows = (await db.execute(stmt)).all()
    points = [
        LatencyPoint(
            ts=row.ts,
            latency_ms=round(float(row.avg_lat), 1) if row.avg_lat is not None else None,
            success_rate=round(float(row.rate), 4),
        )
        for row in rows
    ]
    return bucket, points
