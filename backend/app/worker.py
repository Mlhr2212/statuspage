"""arq worker: executes scheduled checks and notification deliveries.

Run with: arq app.worker.WorkerSettings
"""

import logging
from datetime import UTC, datetime
from typing import ClassVar
from uuid import UUID

import aiohttp
from arq.connections import RedisSettings

from app.config import get_settings
from app.db import dispose_engine, get_sessionmaker
from app.logging_config import configure_logging
from app.models import (
    Incident,
    Monitor,
    NotificationChannel,
    NotificationDelivery,
)
from app.services.checker import perform_check
from app.services.incidents import record_check_result
from app.services.notifications import send_delivery

logger = logging.getLogger("worker")


async def run_check(ctx: dict, monitor_id: str, scheduled_at_iso: str) -> str:
    scheduled_at = datetime.fromisoformat(scheduled_at_iso)
    async with get_sessionmaker()() as db:
        monitor = await db.get(Monitor, UUID(monitor_id))
        if monitor is None or monitor.deleted_at is not None:
            return "dropped:monitor_deleted"
        if monitor.is_paused:
            return "skipped:paused"

        outcome = await perform_check(
            monitor.url,
            expected_status=monitor.expected_status,
            timeout_seconds=monitor.timeout_seconds,
            session=ctx["check_http"],  # SSRF-validating session
        )
        record = await record_check_result(db, monitor, scheduled_at, outcome)
        if record.result is None:
            return "skipped:duplicate"

        for delivery_id in record.delivery_ids:
            await ctx["arq"].enqueue_job(
                "deliver_notification",
                str(delivery_id),
                _job_id=f"notify:{delivery_id}:1",
            )
        logger.info(
            "check recorded",
            extra={
                "monitor_id": monitor_id,
                "event": "check_recorded",
                "success": outcome.success,
            },
        )
        return "ok"


async def deliver_notification(ctx: dict, delivery_id: str, attempt: int = 1) -> str:
    async with get_sessionmaker()() as db:
        delivery = await db.get(NotificationDelivery, UUID(delivery_id))
        if delivery is None or delivery.status != "pending":
            return "skipped"
        channel = await db.get(NotificationChannel, delivery.channel_id)
        incident = await db.get(Incident, delivery.incident_id)
        monitor = await db.get(Monitor, incident.monitor_id) if incident else None
        if channel is None or incident is None or monitor is None:
            delivery.status = "failed"
            delivery.last_error = "missing channel/incident/monitor"
            await db.commit()
            return "failed"

        delivery.attempts += 1
        try:
            await send_delivery(ctx.get("http"), channel, monitor, incident, delivery.event)
        except Exception as exc:
            delivery.last_error = str(exc)[:512]
            if attempt < 3:
                await db.commit()
                await ctx["arq"].enqueue_job(
                    "deliver_notification",
                    delivery_id,
                    attempt + 1,
                    _job_id=f"notify:{delivery_id}:{attempt + 1}",
                    _defer_seconds=60,
                )
                return "retrying"
            delivery.status = "failed"
            await db.commit()
            logger.warning(
                "notification delivery failed permanently",
                extra={"incident_id": str(incident.id), "event": "delivery_failed"},
            )
            return "failed"
        delivery.status = "sent"
        delivery.sent_at = datetime.now(UTC)
        await db.commit()
        return "sent"


async def startup(ctx: dict) -> None:
    from app.services.ssrf import ValidatingResolver

    settings = get_settings()
    # Monitor checks: DNS-validating resolver, no proxy env, fresh DNS.
    ctx["check_http"] = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(
            resolver=ValidatingResolver(allow_private=settings.check_allow_private_networks),
            use_dns_cache=False,
            limit=50,
        ),
        trust_env=False,
        headers={"User-Agent": settings.check_user_agent},
    )
    # Notifications (Slack webhooks / etc.): ordinary session, no proxy env.
    ctx["http"] = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(limit=10),
        trust_env=False,
        headers={"User-Agent": settings.check_user_agent},
    )
    ctx["arq"] = ctx["redis"]  # arq passes an ArqRedis in ctx["redis"]


async def shutdown(ctx: dict) -> None:
    for key in ("check_http", "http"):
        if ctx.get(key):
            await ctx[key].close()
    await dispose_engine()


settings = get_settings()
redis_settings = RedisSettings.from_dsn(settings.redis_url)


class WorkerSettings:
    functions: ClassVar = [run_check, deliver_notification]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = redis_settings
    max_jobs = 20
    job_timeout = 90
    max_tries = 2
    health_check_interval = 30


configure_logging("worker")
