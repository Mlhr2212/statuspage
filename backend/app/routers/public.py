"""Public status page API — no authentication required.

Deliberately returns a narrow projection: monitor display names, states,
uptime windows, and incident timestamps. Target URLs, internal IDs tied to
other tables, account data, and raw errors are never exposed.
"""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Incident, Monitor, StatusPage, StatusPageMonitor
from app.schemas import PublicIncidentOut, PublicMonitorOut, PublicStatusPageOut
from app.services import stats as stats_svc
from app.services.ratelimit import hit

router = APIRouter(prefix="/public", tags=["public"])

PUBLIC_INCIDENT_WINDOW = timedelta(days=30)


@router.get("/status-pages/{slug}")
async def get_public_status_page(
    slug: str, request: Request, db: AsyncSession = Depends(get_db)
) -> PublicStatusPageOut:
    ip = request.client.host if request.client else "unknown"
    if not await hit(f"rl:public:ip:{ip}", 120, 60):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests")

    page = (
        await db.execute(select(StatusPage).where(StatusPage.slug == slug.lower(), StatusPage.is_enabled.is_(True)))
    ).scalar_one_or_none()
    if page is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Status page not found")

    rows = (
        (
            await db.execute(
                select(Monitor)
                .join(StatusPageMonitor, StatusPageMonitor.monitor_id == Monitor.id)
                .where(StatusPageMonitor.page_id == page.id, Monitor.deleted_at.is_(None))
                .order_by(StatusPageMonitor.position)
            )
        )
        .scalars()
        .all()
    )

    monitors: list[PublicMonitorOut] = []
    incidents: dict[str, list[PublicIncidentOut]] = {}
    any_down = any_unknown = False

    for m in rows:
        windows = await stats_svc.window_stats(db, m.id)
        stale = stats_svc.is_stale(m)
        state = "paused" if m.is_paused else ("unknown" if stale else m.state)
        any_down = any_down or state == "down"
        any_unknown = any_unknown or state in {"unknown", "pending", "paused"}
        monitors.append(
            PublicMonitorOut(
                id=m.id,
                name=m.name,
                state=state,
                uptime={k: w.uptime_pct for k, w in windows.items()},
                ongoing_incident_since=None,
            )
        )
        recent = (
            (
                await db.execute(
                    select(Incident)
                    .where(
                        Incident.monitor_id == m.id,
                        Incident.opened_at >= datetime.now(UTC) - PUBLIC_INCIDENT_WINDOW,
                    )
                    .order_by(Incident.opened_at.desc())
                    .limit(20)
                )
            )
            .scalars()
            .all()
        )
        incidents[str(m.id)] = [
            PublicIncidentOut(
                opened_at=i.opened_at,
                resolved_at=i.resolved_at,
                summary=i.summary,
                duration_seconds=((i.resolved_at or datetime.now(UTC)) - i.opened_at).total_seconds(),
            )
            for i in recent
        ]
        for i in recent:
            if i.resolved_at is None:
                monitors[-1].ongoing_incident_since = i.opened_at
                any_down = True
                break

    if not monitors:
        overall = "unknown"
    elif any_down:
        overall = "outage" if all(m.state == "down" for m in monitors) else "degraded"
    elif any_unknown:
        overall = "unknown"
    else:
        overall = "operational"

    return PublicStatusPageOut(
        slug=page.slug,
        title=page.title,
        description=page.description,
        overall_state=overall,
        monitors=monitors,
        incidents=incidents,
    )
