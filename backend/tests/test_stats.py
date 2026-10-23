"""Uptime windows, percentiles, and missing-data behavior."""

from datetime import UTC, datetime, timedelta

from app.models import CheckResult, Monitor
from app.services.stats import is_stale, latency_series, window_stats
from tests.conftest import make_user


async def _monitor(db) -> Monitor:
    user = await make_user(db)
    m = Monitor(user_id=user.id, name="s", url="https://x.example/", next_due_at=datetime.now(UTC))
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return m


def _result(m, ago: timedelta, success=True, latency=100):
    return CheckResult(
        monitor_id=m.id,
        scheduled_at=datetime.now(UTC) - ago,
        checked_at=datetime.now(UTC) - ago,
        success=success,
        http_status=200 if success else 500,
        latency_ms=latency,
    )


async def test_no_data_returns_none_not_invented(db):
    m = await _monitor(db)
    stats = await window_stats(db, m.id)
    for w in stats.values():
        assert w.samples == 0
        assert w.uptime_pct is None
        assert w.p50_ms is None and w.p95_ms is None


async def test_window_boundaries(db):
    m = await _monitor(db)
    # inside 24h: 3 ok, 1 fail; also one sample just outside 24h but inside 7d
    db.add_all(
        [
            _result(m, timedelta(hours=1), True, 100),
            _result(m, timedelta(hours=2), True, 200),
            _result(m, timedelta(hours=3), True, 300),
            _result(m, timedelta(hours=4), False, 0),
            _result(m, timedelta(hours=25), True, 50),
            _result(m, timedelta(days=8), True, 50),  # only in 30d
        ]
    )
    await db.commit()
    stats = await window_stats(db, m.id)
    assert stats["24h"].samples == 4
    assert stats["24h"].uptime_pct == 75.0
    assert stats["7d"].samples == 5
    assert stats["7d"].uptime_pct == 80.0
    assert stats["30d"].samples == 6
    # 24h p50 of [100,200,300] (successes only) = 200
    assert stats["24h"].p50_ms == 200.0


async def test_percentiles_exclude_failures(db):
    m = await _monitor(db)
    db.add_all([_result(m, timedelta(minutes=i), i < 9, 10 * (i + 1)) for i in range(10)])
    await db.commit()
    stats = await window_stats(db, m.id)
    # 9 successes with latencies 10..90
    assert stats["24h"].p50_ms == 50.0
    assert stats["24h"].p95_ms is not None and stats["24h"].p95_ms > 50


async def test_latency_series_buckets(db):
    m = await _monitor(db)
    db.add_all([_result(m, timedelta(minutes=i * 4), True, 100 + i) for i in range(10)])
    await db.commit()
    bucket, points = await latency_series(db, m.id, "24h")
    assert bucket == 300
    assert points and all(p.latency_ms is not None for p in points)


async def test_stale_flag():
    user_now = datetime.now(UTC)
    m = Monitor(
        user_id=__import__("uuid").uuid4(),
        name="s",
        url="https://x/",
        interval_seconds=30,
        next_due_at=user_now,
        last_checked_at=user_now - timedelta(seconds=100),  # > 3*30=90
    )
    assert is_stale(m, user_now)
    m.last_checked_at = user_now - timedelta(seconds=30)
    assert not is_stale(m, user_now)
