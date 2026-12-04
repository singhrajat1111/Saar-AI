import os
import redis.asyncio as aioredis
from redis.exceptions import RedisError
import structlog
from fastapi import Depends, HTTPException, Request
from app.core.auth import current_owner

logger = structlog.get_logger()
_r = aioredis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


async def _hit(key: str, limit: int, window_s: int) -> None:
    try:
        await _r.set(key, 0, ex=window_s, nx=True)
        n = int(await _r.incr(key))
    except (RedisError, OSError) as e:
        logger.error("rate_limit_backend_unavailable", error=repr(e))
        raise HTTPException(
            503,
            "Service temporarily unavailable",
            headers={"Retry-After": "5"},
        )
    if n > limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests",
            headers={"Retry-After": str(window_s)},
        )


def per_owner(bucket: str, limit: int, window_s: int):
    """Rate limit dependency keyed by authenticated session owner."""
    async def dep(owner: str = Depends(current_owner)):
        await _hit(f"rl:{bucket}:{owner}", limit, window_s)
    return dep


def per_ip(bucket: str, limit: int, window_s: int):
    """Rate limit dependency keyed by client IP address."""
    async def dep(request: Request):
        ip = request.client.host if request.client else "unknown"
        await _hit(f"rl:{bucket}:ip:{ip}", limit, window_s)
    return dep
