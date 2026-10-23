"""Scheduler: enqueues due monitor checks into Redis (arq).

Dedup layers (all three required — see README):
1. `FOR UPDATE SKIP LOCKED` makes concurrent scheduler instances take
   disjoint rows.
2. Redis `SET NX` slot claim (scheduler:slot:{monitor}:{slot}) throttles
   re-enqueue of the same scheduled slot if this process crashes between
   enqueue and advancing next_due_at.
3. arq job_id `check:{monitor}:{slot}` dedups while the job exists in
   Redis; the DB unique key (monitor_id, scheduled_at) is the final guard.

next_due_at advances from the *scheduled* slot (not now) so cadence
doesn't drift; a backlog of missed slots remains due and is worked off.
"""

import asyncio
import logging
import signal
from datetime import UTC, datetime, timedelta

import arq
from arq.connections import ArqRedis, RedisSettings
from sqlalchemy import select

from app.config import get_settings
from app.db import dispose_engine, get_sessionmaker
from app.logging_config import configure_logging
from app.models import Monitor
from app.services import close_redis, get_redis

logger = logging.getLogger("scheduler")

_shutdown = asyncio.Event()


_arq_pool: ArqRedis | None = None


async def _pool() -> ArqRedis:
    global _arq_pool
    if _arq_pool is None:
        _arq_pool = await arq.create_pool(RedisSettings.from_dsn(get_settings().redis_url))
    return _arq_pool


async def enqueue_due() -> int:
    settings = get_settings()
    redis = get_redis()
    arq_pool = await _pool()
    now = datetime.now(UTC)
    enqueued = 0

    async with get_sessionmaker()() as db:
        async with db.begin():
            rows = (
                (
                    await db.execute(
                        select(Monitor)
                        .where(
                            Monitor.deleted_at.is_(None),
                            Monitor.is_paused.is_(False),
                            Monitor.next_due_at <= now,
                        )
                        .order_by(Monitor.next_due_at)
                        .limit(settings.scheduler_batch_size)
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )

            for m in rows:
                slot = m.next_due_at
                slot_key = int(slot.timestamp())
                claim_key = f"scheduler:slot:{m.id}:{slot_key}"
                claimed = await redis.set(claim_key, "1", nx=True, ex=settings.scheduler_slot_claim_ttl)
                if claimed:
                    job_id = f"check:{m.id}:{slot_key}"
                    try:
                        await arq_pool.enqueue_job(
                            "run_check",
                            str(m.id),
                            slot.isoformat(),
                            _job_id=job_id,
                        )
                        enqueued += 1
                    except Exception:
                        logger.warning(
                            "enqueue failed",
                            exc_info=True,
                            extra={"monitor_id": str(m.id), "job_id": job_id},
                        )
                        # Leave next_due_at unchanged → retried next tick.
                        continue
                # Advance from the scheduled slot, not now → no drift.
                m.next_due_at = slot + timedelta(seconds=m.interval_seconds)

    return enqueued


async def main() -> None:
    settings = get_settings()
    configure_logging("scheduler")
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown.set)
    logger.info("scheduler started", extra={"event": "startup"})

    while not _shutdown.is_set():
        try:
            n = await enqueue_due()
            if n:
                logger.info("enqueued due checks", extra={"event": "enqueued", "count": n})
        except Exception:
            logger.exception("scheduler tick failed", extra={"event": "tick_error"})
        try:
            await asyncio.wait_for(_shutdown.wait(), timeout=settings.scheduler_tick_seconds)
        except TimeoutError:
            pass

    await close_redis()
    await dispose_engine()
    logger.info("scheduler stopped", extra={"event": "shutdown"})


if __name__ == "__main__":
    asyncio.run(main())
