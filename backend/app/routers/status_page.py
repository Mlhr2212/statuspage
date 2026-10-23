from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import get_current_user
from app.models import Monitor, StatusPage, StatusPageMonitor, User
from app.schemas import StatusPageIn, StatusPageOut
from app.services.ratelimit import user_rate_limit

router = APIRouter(prefix="/status-page", tags=["status-page"])

_write_limit = user_rate_limit("status_page_write", 30, 60)


async def _get_page(db: AsyncSession, user_id) -> StatusPage | None:
    return (await db.execute(select(StatusPage).where(StatusPage.user_id == user_id))).scalar_one_or_none()


@router.get("")
async def get_my_status_page(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> StatusPageOut | None:
    page = await _get_page(db, user.id)
    if page is None:
        return None
    ids = (
        (
            await db.execute(
                select(StatusPageMonitor.monitor_id)
                .where(StatusPageMonitor.page_id == page.id)
                .order_by(StatusPageMonitor.position)
            )
        )
        .scalars()
        .all()
    )
    out = StatusPageOut.model_validate(page)
    out.monitor_ids = list(ids)
    return out


@router.put("")
async def upsert_status_page(
    body: StatusPageIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StatusPageOut:
    await _write_limit(str(user.id))

    # Every selected monitor must belong to this user. A foreign ID is a
    # validation error, never silently ignored — it indicates a bad client.
    if body.monitor_ids:
        owned = set(
            (
                await db.execute(
                    select(Monitor.id).where(
                        Monitor.user_id == user.id,
                        Monitor.id.in_(body.monitor_ids),
                        Monitor.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        if set(body.monitor_ids) - owned:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "One or more monitors are invalid",
            )

    page = await _get_page(db, user.id)
    slug_owner = (await db.execute(select(StatusPage.user_id).where(StatusPage.slug == body.slug))).scalar_one_or_none()
    if slug_owner is not None and (page is None or slug_owner != user.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "That slug is already taken")

    if page is None:
        page = StatusPage(user_id=user.id, slug=body.slug, title=body.title.strip())
        db.add(page)
        await db.flush()
    page.slug = body.slug
    page.title = body.title.strip()
    page.description = body.description.strip()
    page.is_enabled = body.is_enabled

    await db.execute(delete(StatusPageMonitor).where(StatusPageMonitor.page_id == page.id))
    for pos, mid in enumerate(dict.fromkeys(body.monitor_ids)):  # dedupe, keep order
        db.add(StatusPageMonitor(page_id=page.id, monitor_id=mid, position=pos))
    await db.commit()

    out = StatusPageOut.model_validate(page)
    out.monitor_ids = list(body.monitor_ids)
    return out
