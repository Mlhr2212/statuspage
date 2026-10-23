import os
from collections.abc import AsyncGenerator

import aiohttp
import arq
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer
from arq.connections import RedisSettings
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.db import get_db
from app.main import app
from app.models import User
from app.security import hash_password
from app.services import get_redis
from app.services.ssrf import ValidatingResolver

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or os.environ["DATABASE_URL"]

engine = create_async_engine(TEST_DATABASE_URL)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

TABLES = [
    "notification_deliveries",
    "notification_channels",
    "status_page_monitors",
    "status_pages",
    "incident_events",
    "incidents",
    "check_results",
    "monitors",
    "sessions",
    "users",
]


@pytest_asyncio.fixture(autouse=True)
async def clean_state():
    r = get_redis()
    try:
        await r.flushdb()
    except Exception:
        pass
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
    yield


@pytest_asyncio.fixture
async def db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def client_factory():
    """Creates independent AsyncClients (separate cookie jars) sharing the
    test DB override."""

    async def _override() -> AsyncGenerator[AsyncSession, None]:
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = _override
    clients: list[AsyncClient] = []

    async def make() -> AsyncClient:
        c = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        clients.append(c)
        return c

    yield make
    for c in clients:
        await c.aclose()
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client(client_factory) -> AsyncGenerator[AsyncClient, None]:
    yield await client_factory()


async def make_user(db: AsyncSession, email: str = "a@example.com", password: str = "password-long-enough") -> User:
    user = User(email=email, name=email.split("@")[0], password_hash=hash_password(password))
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@pytest_asyncio.fixture
async def user(db):
    return await make_user(db)


async def signup_and_login(client: AsyncClient, email: str, password: str = "password-long-enough") -> AsyncClient:
    r = await client.post("/auth/signup", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return client


@pytest_asyncio.fixture
async def authed(client):
    await signup_and_login(client, "owner@example.com")
    return client


@pytest_asyncio.fixture
async def check_ctx():
    """Worker ctx equivalent: SSRF-guarded session that permits private
    ranges ONLY because targets are local test servers."""
    settings = get_settings()
    settings.check_allow_private_networks = True  # test-only escape hatch
    session = aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(resolver=ValidatingResolver(allow_private=True), use_dns_cache=False),
        trust_env=False,
    )
    arq_pool = await arq.create_pool(RedisSettings.from_dsn(os.environ.get("REDIS_URL", "redis://localhost:6379/0")))
    yield {"arq": arq_pool, "check_http": session}
    await session.close()
    await arq_pool.aclose()
    settings.check_allow_private_networks = False


# ---- local target server for checker tests ----


async def _ok(request: web.Request) -> web.Response:
    return web.Response(text="ok")


async def _fail500(request: web.Request) -> web.Response:
    return web.Response(status=500, text="boom")


async def _slow(request: web.Request) -> web.Response:
    import asyncio

    await asyncio.sleep(5)
    return web.Response(text="slow")


async def _redirect(request: web.Request) -> web.Response:
    raise web.HTTPFound("/ok")


async def _redirect_meta(request: web.Request) -> web.Response:
    raise web.HTTPFound("http://169.254.169.254/latest/meta-data")


async def _redirect_bad_scheme(request: web.Request) -> web.Response:
    raise web.HTTPFound("gopher://evil.internal/")


async def _redirect_loop(request: web.Request) -> web.Response:
    raise web.HTTPFound("/redirect-loop")


async def _big(request: web.Request) -> web.Response:
    return web.Response(body=b"x" * 600_000)


@pytest_asyncio.fixture
async def target() -> AsyncGenerator[TestServer, None]:
    app = web.Application()
    app.add_routes(
        [
            web.get("/ok", _ok),
            web.get("/fail500", _fail500),
            web.get("/slow", _slow),
            web.get("/redirect", _redirect),
            web.get("/redirect-meta", _redirect_meta),
            web.get("/redirect-bad-scheme", _redirect_bad_scheme),
            web.get("/redirect-loop", _redirect_loop),
            web.get("/big", _big),
        ]
    )
    server = TestServer(app)
    await server.start_server()
    yield server
    await server.close()
