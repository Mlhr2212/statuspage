from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.models import Session, User
from app.security import hash_token

SESSION_TOUCH_INTERVAL = timedelta(minutes=5)


async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    """Resolve the opaque session cookie to a user.

    The browser-supplied value is only a lookup key; all authorization is
    derived from the session's server-side user_id.
    """
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")

    session = (await db.execute(select(Session).where(Session.token_hash == hash_token(token)))).scalar_one_or_none()
    now = datetime.now(UTC)
    if session is None or session.expires_at <= now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")

    if now - session.last_seen_at.replace(tzinfo=UTC) > SESSION_TOUCH_INTERVAL:
        session.last_seen_at = now
        await db.commit()

    user = await db.get(User, session.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    request.state.user_id = user.id
    return user


def set_session_cookie(response: Response, token: str, expires_at: datetime) -> None:
    settings = get_settings()
    max_age = int((expires_at - datetime.now(UTC)).total_seconds())
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    get_settings()
    response.delete_cookie(get_settings().session_cookie_name, path="/")


async def create_session(db: AsyncSession, user_id: UUID, user_agent: str = "") -> tuple[str, datetime]:
    settings = get_settings()
    from app.security import new_session_token

    token = new_session_token()
    expires_at = datetime.now(UTC) + timedelta(days=settings.session_ttl_days)
    db.add(
        Session(
            user_id=user_id,
            token_hash=hash_token(token),
            expires_at=expires_at,
            user_agent=user_agent[:512],
        )
    )
    await db.commit()
    return token, expires_at
