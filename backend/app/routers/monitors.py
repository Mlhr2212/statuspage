from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import CheckResult, Incident, IncidentEvent, Monitor, User
from app.schemas import (
    CheckResultOut,
    LatencySeries,
    MonitorIn,
    MonitorOut,
    MonitorPatch,
    MonitorStats,
    PreviewCheckIn,
    PreviewCheckOut,
)
from app.services import stats as stats_svc
from app.services.checker import perform_check
from app.services.ratelimit import user_rate_limit
from app.services.ssrf import SSRFError, parse_and_validate_url

router = APIRouter(prefix="/monitors", tags=["monitors"])

_write_limit = user_rate_limit("monitor_write", 60, 60)
_preview_limit = user_rate_limit("preview_check", 10, 60)


async def _get_owned(monitor_id: UUID, user: User, db: AsyncSession) -> Monitor:
    """404 for missing OR foreign monitors — never reveal existence."""
    monitor = (
        await db.execute(
            select(Monitor).where(
                Monitor.id == monitor_id,
                Monitor.user_id == user.id,
                Monitor.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if monitor is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Monitor not found")
    return monitor


@router.post("", status_code=201)
async def create_monitor(
    body: MonitorIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> MonitorOut:
    await _write_limit(str(user.id))
    # Fail fast on obviously invalid/unroutable destinations. DNS is only
    # checked at run time; here we validate scheme/shape/port.
    try:
        parse_and_validate_url(body.url, allow_private=get_settings().check_allow_private_networks)
    except SSRFError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    monitor = Monitor(
        user_id=user.id,
        name=body.name.strip(),
        url=body.url.strip(),
        expected_status=body.expected_status,
        interval_seconds=body.interval_seconds,
        timeout_seconds=body.timeout_seconds,
        next_due_at=datetime.now(UTC),  # first check on next scheduler tick
    )
    db.add(monitor)
    await db.commit()
    await db.refresh(monitor)
    return MonitorOut.model_validate(monitor)


class MonitorListItem(MonitorOut):
    uptime_24h: float | None
    open_incident: bool
    stale: bool


@router.get("")
async def list_monitors(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[MonitorListItem]:
    """Dashboard list: each monitor with 24h uptime and open-incident flag
    in one grouped query."""
    monitors = (
        (
            await db.execute(
                select(Monitor)
                .where(Monitor.user_id == user.id, Monitor.deleted_at.is_(None))
                .order_by(Monitor.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    if not monitors:
        return []

    cutoff = datetime.now(UTC) - timedelta(hours=24)
    ids = [m.id for m in monitors]
    uptime_rows = (
        await db.execute(
            select(
                CheckResult.monitor_id,
                func.count().label("samples"),
                func.count().filter(CheckResult.success).label("ok"),
            )
            .where(CheckResult.monitor_id.in_(ids), CheckResult.checked_at >= cutoff)
            .group_by(CheckResult.monitor_id)
        )
    ).all()
    uptime: dict = {r.monitor_id: (r.ok / r.samples * 100 if r.samples else None) for r in uptime_rows}
    open_ids = set(
        (
            await db.execute(
                select(Incident.monitor_id).where(Incident.monitor_id.in_(ids), Incident.resolved_at.is_(None))
            )
        )
        .scalars()
        .all()
    )

    return [
        MonitorListItem(
            **MonitorOut.model_validate(m).model_dump(),
            uptime_24h=round(uptime[m.id], 2) if uptime.get(m.id) is not None else None,
            open_incident=m.id in open_ids,
            stale=stats_svc.is_stale(m),
        )
        for m in monitors
    ]


@router.post("/preview-check")
async def preview_check(body: PreviewCheckIn, user: User = Depends(get_current_user)) -> PreviewCheckOut:
    """Live connection test used by the create-monitor form. Runs the same
    SSRF-guarded path as the worker; nothing is persisted."""
    await _preview_limit(str(user.id))
    outcome = await perform_check(body.url, expected_status=body.expected_status, timeout_seconds=body.timeout_seconds)
    return PreviewCheckOut(
        success=outcome.success,
        http_status=outcome.http_status,
        latency_ms=outcome.latency_ms,
        error_category=outcome.error_category,
        message=outcome.message,
    )


@router.get("/{monitor_id}")
async def get_monitor(
    monitor_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> MonitorOut:
    return MonitorOut.model_validate(await _get_owned(monitor_id, user, db))


@router.patch("/{monitor_id}")
async def update_monitor(
    monitor_id: UUID,
    body: MonitorPatch,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MonitorOut:
    await _write_limit(str(user.id))
    monitor = await _get_owned(monitor_id, user, db)
    data = body.model_dump(exclude_unset=True)
    if not data:
        return MonitorOut.model_validate(monitor)

    new_interval = data.get("interval_seconds", monitor.interval_seconds)
    new_timeout = data.get("timeout_seconds", monitor.timeout_seconds)
    if new_timeout >= new_interval:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "timeout_seconds must be less than interval_seconds",
        )
    if "url" in data:
        try:
            parse_and_validate_url(data["url"], allow_private=get_settings().check_allow_private_networks)
        except SSRFError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    for field, value in data.items():
        setattr(monitor, field, value.strip() if isinstance(value, str) else value)

    # A changed target or cadence invalidates the failure counters and the
    # schedule — re-check promptly, do not reset history or open incidents.
    if {"url", "expected_status", "interval_seconds"} & set(data):
        monitor.consecutive_failures = 0
        monitor.consecutive_successes = 0
        if not monitor.is_paused:
            monitor.state = "pending"
            monitor.next_due_at = datetime.now(UTC)

    await db.commit()
    await db.refresh(monitor)
    return MonitorOut.model_validate(monitor)


@router.post("/{monitor_id}/pause")
async def pause_monitor(
    monitor_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> MonitorOut:
    monitor = await _get_owned(monitor_id, user, db)
    monitor.is_paused = True
    monitor.state = "paused"
    # Queued-but-unrun slots are dropped by the worker when it sees
    # is_paused; history and open incidents are untouched.
    await db.commit()
    await db.refresh(monitor)
    return MonitorOut.model_validate(monitor)


@router.post("/{monitor_id}/resume")
async def resume_monitor(
    monitor_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> MonitorOut:
    monitor = await _get_owned(monitor_id, user, db)
    monitor.is_paused = False
    monitor.state = "pending"
    monitor.consecutive_failures = 0
    monitor.consecutive_successes = 0
    monitor.next_due_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(monitor)
    return MonitorOut.model_validate(monitor)


@router.delete("/{monitor_id}", status_code=204)
async def delete_monitor(
    monitor_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> None:
    """Soft delete: history and incidents are preserved for timelines.
    The scheduler stops enqueueing (deleted_at filter); any queued slot is
    dropped by the worker. An open incident is resolved with a marker event
    so timelines stay coherent."""
    monitor = await _get_owned(monitor_id, user, db)
    now = datetime.now(UTC)
    monitor.deleted_at = now
    monitor.is_paused = True
    open_incident = (
        await db.execute(select(Incident).where(Incident.monitor_id == monitor.id, Incident.resolved_at.is_(None)))
    ).scalar_one_or_none()
    if open_incident is not None:
        open_incident.resolved_at = now
        db.add(
            IncidentEvent(
                incident_id=open_incident.id,
                event_type="resolved",
                message="Resolved automatically — monitor deleted",
            )
        )
    await db.commit()


@router.get("/{monitor_id}/stats")
async def monitor_stats(
    monitor_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> MonitorStats:
    monitor = await _get_owned(monitor_id, user, db)
    windows = await stats_svc.window_stats(db, monitor.id)
    return MonitorStats(
        monitor_id=monitor.id,
        state=monitor.state,
        stale=stats_svc.is_stale(monitor),
        last_checked_at=monitor.last_checked_at,
        windows=windows,
    )


@router.get("/{monitor_id}/latency")
async def monitor_latency(
    monitor_id: UUID,
    range: str = Query(default="24h", pattern="^(24h|7d|30d)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> LatencySeries:
    monitor = await _get_owned(monitor_id, user, db)
    bucket, points = await stats_svc.latency_series(db, monitor.id, range)
    return LatencySeries(range=range, bucket_seconds=bucket, points=points)


@router.get("/{monitor_id}/checks")
async def monitor_checks(
    monitor_id: UUID,
    before: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CheckResultOut]:
    """Keyset-paginated raw check history (newest first)."""
    monitor = await _get_owned(monitor_id, user, db)
    stmt = (
        select(CheckResult)
        .where(CheckResult.monitor_id == monitor.id)
        .order_by(CheckResult.checked_at.desc())
        .limit(limit)
    )
    if before is not None:
        stmt = stmt.where(CheckResult.checked_at < before)
    return [CheckResultOut.model_validate(r) for r in (await db.execute(stmt)).scalars().all()]
