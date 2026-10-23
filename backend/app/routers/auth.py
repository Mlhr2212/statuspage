from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import (
    clear_session_cookie,
    create_session,
    get_current_user,
    set_session_cookie,
)
from app.models import Session, User
from app.schemas import LoginIn, SignupIn, UserOut
from app.security import hash_password, hash_token, verify_password
from app.services.ratelimit import rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])

# Auth endpoints get a tight per-IP limit; login adds a per-email limit
# inside the handler to blunt credential stuffing of a single account.
_auth_ip_limit = Depends(rate_limit("auth", 10, 60))


@router.post("/signup", status_code=201, dependencies=[_auth_ip_limit])
async def signup(body: SignupIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> UserOut:
    email = body.email.lower()
    exists = (await db.execute(select(User.id).where(func.lower(User.email) == email))).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    await db.commit()
    token, expires_at = await create_session(db, user.id, request.headers.get("user-agent", ""))
    set_session_cookie(response, token, expires_at)
    return UserOut.model_validate(user)


@router.post("/login", dependencies=[_auth_ip_limit])
async def login(body: LoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> UserOut:
    from app.services.ratelimit import hit

    # Per-account throttle: 20 attempts/hour regardless of source IP.
    if not await hit(f"rl:login:email:{body.email.lower()}", 20, 3600):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts")

    user = (await db.execute(select(User).where(func.lower(User.email) == body.email.lower()))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    token, expires_at = await create_session(db, user.id, request.headers.get("user-agent", ""))
    set_session_cookie(response, token, expires_at)
    return UserOut.model_validate(user)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> Response:
    from app.config import get_settings

    token = request.cookies.get(get_settings().session_cookie_name)
    if token:
        session = (
            await db.execute(select(Session).where(Session.token_hash == hash_token(token)))
        ).scalar_one_or_none()
        if session is not None:
            await db.delete(session)
            await db.commit()
    clear_session_cookie(response)
    return Response(status_code=204)


@router.get("/me")
async def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)
