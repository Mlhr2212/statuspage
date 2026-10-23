from fastapi import HTTPException, Request, status
from redis.asyncio import Redis

from app.services import get_redis

LUA_FIXED_WINDOW = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
  redis.call("EXPIRE", KEYS[1], ARGV[1])
end
return current
"""


async def hit(key: str, limit: int, window_seconds: int, redis: Redis | None = None) -> bool:
    """Fixed-window counter. Returns True if the request is within the limit."""
    r = redis or get_redis()
    current = await r.eval(LUA_FIXED_WINDOW, 1, key, window_seconds)  # type: ignore[misc]
    return int(current) <= limit


def rate_limit(scope: str, limit: int, window_seconds: int):
    """FastAPI dependency applying a per-IP fixed-window rate limit."""

    async def _dep(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        allowed = await hit(f"rl:{scope}:ip:{ip}", limit, window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down.",
            )

    return _dep


def user_rate_limit(scope: str, limit: int, window_seconds: int):
    """Rate limit keyed on an identifier resolved inside the handler is not
    possible in a dependency, so this helper is called directly."""

    async def check(identifier: str) -> None:
        allowed = await hit(f"rl:{scope}:id:{identifier}", limit, window_seconds)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down.",
            )

    return check
