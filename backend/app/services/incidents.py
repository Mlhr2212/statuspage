"""Incident lifecycle.

Policy (documented in README):
- An incident OPENS after 2 consecutive failed *scheduled* checks.
- An incident RESOLVES after 2 consecutive successful checks.
- A single failure/success moves counters but never flips state — this
  absorbs transient blips and prevents flapping.
- At most one open incident per monitor (enforced by a partial unique index).
- Transitions happen inside the same transaction as the check_result insert;
  the (monitor_id, scheduled_at) unique key means a retried/duplicated job
  can never re-apply a transition.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CheckResult,
    Incident,
    IncidentEvent,
    Monitor,
    NotificationChannel,
    NotificationDelivery,
)
from app.services.checker import CheckOutcome

logger = logging.getLogger(__name__)

FAILURE_THRESHOLD = 2
RECOVERY_THRESHOLD = 2


@dataclass
class RecordOutcome:
    result: CheckResult | None  # None when the slot was already recorded
    event: str | None = None  # "opened" | "resolved" | None
    delivery_ids: list[UUID] = field(default_factory=list)


async def record_check_result(
    db: AsyncSession,
    monitor: Monitor,
    scheduled_at: datetime,
    outcome: CheckOutcome,
) -> RecordOutcome:
    """Persist a check result and advance the incident state machine.

    result=None means the slot was already recorded (idempotent skip — no
    transitions re-applied). delivery_ids are pending NotificationDelivery
    rows the caller should enqueue after commit.
    """
    out = RecordOutcome(result=None)
    now = datetime.now(UTC)
    stmt = (
        pg_insert(CheckResult)
        .values(
            monitor_id=monitor.id,
            scheduled_at=scheduled_at,
            checked_at=now,
            success=outcome.success,
            http_status=outcome.http_status,
            error_category=outcome.error_category,
            latency_ms=outcome.latency_ms,
        )
        .on_conflict_do_nothing(constraint="uq_check_results_slot")
        .returning(CheckResult.id)
    )
    row_id = (await db.execute(stmt)).scalar_one_or_none()
    if row_id is None:
        logger.info("duplicate check slot skipped", extra={"monitor_id": str(monitor.id)})
        return out
    result = await db.get(CheckResult, row_id)
    assert result is not None
    out.result = result

    monitor.last_checked_at = now
    open_incident = (
        await db.execute(select(Incident).where(Incident.monitor_id == monitor.id, Incident.resolved_at.is_(None)))
    ).scalar_one_or_none()

    if outcome.success:
        monitor.consecutive_successes += 1
        monitor.consecutive_failures = 0
        if open_incident is not None:
            if monitor.consecutive_successes >= RECOVERY_THRESHOLD:
                open_incident.resolved_at = now
                db.add(
                    IncidentEvent(
                        incident_id=open_incident.id,
                        event_type="resolved",
                        message="Service recovered — 2 consecutive successful checks",
                        check_result_id=result.id,
                    )
                )
                monitor.state = "up"
                out.event = "resolved"
                out.delivery_ids = await _queue_notifications(db, monitor, open_incident, "resolved")
            # else: still recovering; incident remains open
        else:
            monitor.state = "up"
    else:
        monitor.consecutive_failures += 1
        monitor.consecutive_successes = 0
        if open_incident is None and monitor.consecutive_failures >= FAILURE_THRESHOLD:
            open_incident = Incident(
                monitor_id=monitor.id,
                opened_at=now,
                summary=_failure_summary(outcome),
            )
            db.add(open_incident)
            await db.flush()  # assign incident id
            db.add(
                IncidentEvent(
                    incident_id=open_incident.id,
                    event_type="opened",
                    message=f"Incident opened — 2 consecutive failed checks ({_failure_summary(outcome)})",
                    check_result_id=result.id,
                )
            )
            monitor.state = "down"
            out.event = "opened"
            out.delivery_ids = await _queue_notifications(db, monitor, open_incident, "opened")
        elif open_incident is None and monitor.state == "up":
            # Keep confirmed state; a single blip does not flip it.
            pass
        elif open_incident is None and monitor.state == "pending":
            pass  # remains pending until confirmed up or incident opens

    await db.commit()
    return out


def _failure_summary(outcome: CheckOutcome) -> str:
    if outcome.error_category == "http_status":
        return outcome.message or f"Unexpected HTTP status {outcome.http_status}"
    return outcome.message or "Check failed"


async def _queue_notifications(
    db: AsyncSession,
    monitor: Monitor,
    incident: Incident,
    event: str,
) -> list[UUID]:
    """Create pending delivery rows for every verified channel owned by the
    monitor's user. The unique (incident, channel, event) key suppresses
    duplicates; the worker enqueues send jobs after commit."""
    channels = (
        (
            await db.execute(
                select(NotificationChannel).where(
                    NotificationChannel.user_id == monitor.user_id,
                    NotificationChannel.verified.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    ids: list[UUID] = []
    for ch in channels:
        stmt = (
            pg_insert(NotificationDelivery)
            .values(incident_id=incident.id, channel_id=ch.id, event=event, status="pending")
            .on_conflict_do_nothing(constraint="uq_delivery_once")
            .returning(NotificationDelivery.id)
        )
        row_id = (await db.execute(stmt)).scalar_one_or_none()
        if row_id is not None:
            ids.append(row_id)
    return ids
