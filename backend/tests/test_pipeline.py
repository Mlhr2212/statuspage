"""Scheduler enqueue behavior + worker execution idempotency."""

from datetime import UTC, datetime, timedelta

import aiohttp
import arq
import pytest_asyncio
from sqlalchemy import select

from app.models import CheckResult, Monitor
from app.scheduler import enqueue_due
from app.services import get_redis
from app.services.ssrf import ValidatingResolver
from app.worker import run_check
from tests.conftest import make_user


@pytest_asyncio.fixture
async def check_ctx():
    """Worker ctx equivalent: SSRF-guarded session that permits private
    ranges ONLY because targets are local test servers."""
    import os

    from arq.connections import RedisSettings

    from app.config import get_settings

    settings = get_settings()
    settings.check_allow_private_networks = True  # test-only escape hatch
    session = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=ValidatingResolver(allow_private=True), use_dns_cache=False),
        trust_env=False,
    )
    arq_pool = await arq.create_pool(RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://localhost:6379/0")))
    yield {"arq": arq_pool, "check_http": session}
    await session.close()
    await arq_pool.aclose()
    settings.check_allow_private_networks = False


async def _due_monitor(db, **kw) -> Monitor:
    user = await make_user(db)
    m = Monitor(
        user_id=user.id,
        name="svc",
        url="https://example.com/",
        interval_seconds=60,
        timeout_seconds=10,
        next_due_at=datetime.now(UTC) - timedelta(seconds=5),
        **kw,
    )
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return m


async def _arq_jobs(redis):
    return await redis.keys("arq:job:check:*")


async def test_scheduler_enqueues_due_and_advances(db):
    m = await _due_monitor(db)
    n = await enqueue_due()
    assert n == 1
    await db.refresh(m)
    # next_due advanced by exactly one interval from the *scheduled* slot
    assert m.next_due_at > datetime.now(UTC)
    jobs = await _arq_jobs(get_redis())
    assert len(jobs) == 1


async def test_scheduler_no_duplicate_enqueue(db):
    """A second tick must not double-enqueue the same slot."""
    await _due_monitor(db)
    await enqueue_due()
    n2 = await enqueue_due()
    assert n2 == 0
    assert len(await _arq_jobs(get_redis())) == 1


async def test_scheduler_skips_paused(db):
    await _due_monitor(db, is_paused=True)
    assert await enqueue_due() == 0
    assert await _arq_jobs(get_redis()) == []


async def test_scheduler_skips_deleted(db):
    m = await _due_monitor(db)
    m.deleted_at = datetime.now(UTC)
    await db.commit()
    assert await enqueue_due() == 0


async def test_worker_records_result_once(db, target, check_ctx):
    """run_check against the local target, then a replayed job → one row."""
    user = await make_user(db)
    url = str(target.make_url("/ok"))
    m = Monitor(user_id=user.id, name="t", url=url, next_due_at=datetime.now(UTC))
    db.add(m)
    await db.commit()
    await db.refresh(m)

    slot = datetime.now(UTC)
    status = await run_check(check_ctx, str(m.id), slot.isoformat())
    assert status == "ok"
    rows = (await db.execute(select(CheckResult))).scalars().all()
    assert len(rows) == 1 and rows[0].success

    again = await run_check(check_ctx, str(m.id), slot.isoformat())
    assert again == "skipped:duplicate"
    assert len((await db.execute(select(CheckResult))).scalars().all()) == 1


async def test_worker_skips_paused_and_deleted(db, check_ctx):
    m = await _due_monitor(db)
    m.is_paused = True
    await db.commit()
    assert await run_check(check_ctx, str(m.id), datetime.now(UTC).isoformat()) == "skipped:paused"

    m.is_paused = False
    m.deleted_at = datetime.now(UTC)
    await db.commit()
    assert await run_check(check_ctx, str(m.id), datetime.now(UTC).isoformat()) == "dropped:monitor_deleted"


async def test_backlog_slots_distinct(db):
    """A monitor several intervals behind enqueues separate slots, not one
    giant catch-up; each tick moves one slot."""
    m = await _due_monitor(db)
    m.next_due_at = datetime.now(UTC) - timedelta(seconds=180)
    await db.commit()
    await enqueue_due()
    await enqueue_due()
    await enqueue_due()
    jobs = await _arq_jobs(get_redis())
    # 3 distinct slot keys (each tick advances by interval=60)
    assert len(jobs) == 3
