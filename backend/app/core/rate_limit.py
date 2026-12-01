import os
import redis.asyncio as aioredis
from fastapi import Depends, HTTPException, Request
from app.core.auth import current_owner

_r = aioredis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)


async def _hit(key: str, limit: int, window_s: int) -> None:
    n = int(await _r.incr(key))
    if n == 1:
        await _r.expire(key, window_s)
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
