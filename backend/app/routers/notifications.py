import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import get_current_user
from app.models import NotificationChannel, NotificationDelivery, User
from app.schemas import NotificationChannelIn, NotificationChannelOut
from app.security import new_verify_token
from app.services.notifications import send_verification
from app.services.ratelimit import user_rate_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notification-channels", tags=["notifications"])

_write_limit = user_rate_limit("notify_write", 30, 60)


@router.get("")
async def list_channels(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[NotificationChannelOut]:
    rows = (await db.execute(select(NotificationChannel).where(NotificationChannel.user_id == user.id))).scalars().all()
    return [NotificationChannelOut.model_validate(c) for c in rows]


@router.post("", status_code=201)
async def create_channel(
    body: NotificationChannelIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotificationChannelOut:
    await _write_limit(str(user.id))
    if body.type == "slack" and not body.target.startswith("https://hooks.slack.com/"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Slack target must be an https://hooks.slack.com/ webhook URL",
        )
    ch = NotificationChannel(
        user_id=user.id,
        type=body.type,
        target=body.target.strip(),
        # Email channels are verified by token delivery; Slack webhooks are
        # verified by sending a test post.
        verified=False,
        verify_token=new_verify_token(),
    )
    db.add(ch)
    await db.commit()
    await db.refresh(ch)
    # Best-effort: the channel exists even if delivery fails (e.g. SMTP not
    # configured) — the user can retry via the resend endpoint.
    try:
        await send_verification(None, ch)
    except Exception:
        logger.warning("verification send failed", extra={"channel_id": str(ch.id)})
    return NotificationChannelOut.model_validate(ch)


@router.post("/{channel_id}/resend-verification")
async def resend_verification(
    channel_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotificationChannelOut:
    await _write_limit(str(user.id))
    ch = (
        await db.execute(
            select(NotificationChannel).where(
                NotificationChannel.id == channel_id,
                NotificationChannel.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    if ch.verified:
        return NotificationChannelOut.model_validate(ch)
    if not ch.verify_token:
        ch.verify_token = new_verify_token()
        await db.commit()
    try:
        await send_verification(None, ch)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Could not deliver verification — check channel configuration or try later",
        ) from exc
    return NotificationChannelOut.model_validate(ch)


@router.post("/{channel_id}/verify")
async def verify_channel(
    channel_id: UUID,
    token: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NotificationChannelOut:
    ch = (
        await db.execute(
            select(NotificationChannel).where(
                NotificationChannel.id == channel_id,
                NotificationChannel.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    if ch.verified:
        return NotificationChannelOut.model_validate(ch)
    if not token or not ch.verify_token or token != ch.verify_token:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid verification token")
    ch.verified = True
    ch.verify_token = None
    await db.commit()
    return NotificationChannelOut.model_validate(ch)


@router.delete("/{channel_id}", status_code=204)
async def delete_channel(
    channel_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    ch = (
        await db.execute(
            select(NotificationChannel).where(
                NotificationChannel.id == channel_id,
                NotificationChannel.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if ch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    await db.execute(
        delete(NotificationDelivery).where(
            NotificationDelivery.channel_id == ch.id,
            NotificationDelivery.status == "pending",
        )
    )
    await db.delete(ch)
    await db.commit()
