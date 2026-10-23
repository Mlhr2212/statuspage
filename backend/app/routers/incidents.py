from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_db
from app.deps import get_current_user
from app.models import Incident, IncidentEvent, Monitor, User
from app.schemas import IncidentEventOut, IncidentOut

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("")
async def list_incidents(
    monitor_id: UUID | None = Query(default=None),
    open_only: bool = Query(default=False),
    before: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[IncidentOut]:
    stmt = (
        select(Incident)
        .join(Monitor, Incident.monitor_id == Monitor.id)
        .where(Monitor.user_id == user.id)
        .options(selectinload(Incident.events))
        .order_by(Incident.opened_at.desc())
        .limit(limit)
    )
    if monitor_id is not None:
        stmt = stmt.where(Incident.monitor_id == monitor_id)
    if open_only:
        stmt = stmt.where(Incident.resolved_at.is_(None))
    if before is not None:
        stmt = stmt.where(Incident.opened_at < before)
    rows = (await db.execute(stmt)).scalars().all()
    return [
        IncidentOut(
            **{k: getattr(i, k) for k in ("id", "monitor_id", "opened_at", "resolved_at", "summary")},
            events=[IncidentEventOut.model_validate(e) for e in sorted(i.events, key=lambda e: e.created_at)],
        )
        for i in rows
    ]


@router.get("/{incident_id}")
async def get_incident(
    incident_id: UUID, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> IncidentOut:
    incident = (
        await db.execute(
            select(Incident)
            .join(Monitor, Incident.monitor_id == Monitor.id)
            .where(Incident.id == incident_id, Monitor.user_id == user.id)
        )
    ).scalar_one_or_none()
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident not found")
    events = (
        (
            await db.execute(
                select(IncidentEvent).where(IncidentEvent.incident_id == incident.id).order_by(IncidentEvent.created_at)
            )
        )
        .scalars()
        .all()
    )
    return IncidentOut(
        **{k: getattr(incident, k) for k in ("id", "monitor_id", "opened_at", "resolved_at", "summary")},
        events=[IncidentEventOut.model_validate(e) for e in events],
    )
