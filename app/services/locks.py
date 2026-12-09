"""Redis distributed lock (SET NX EX + safe release)."""
import asyncio
import secrets
from contextlib import asynccontextmanager

from fastapi import HTTPException

from app.db.redis_db import get_redis

# Delete the key only if it still holds OUR token (the lock may have expired and been taken
# by someone else; deleting blindly would release their lock).
_RELEASE = ("if redis.call('get', KEYS[1]) == ARGV[1] then "
            "return redis.call('del', KEYS[1]) else return 0 end")


@asynccontextmanager
async def redis_lock(name: str, ttl_seconds: int = 10, wait_seconds: float = 3.0):
    """
    Only one holder of `name` at a time, across all requests and server processes.
    SET key token NX EX ttl is atomic: it succeeds for exactly one caller. The TTL means
    a crashed request cannot block the resource forever.
    """
    redis = get_redis()
    key = f"lock:{name}"
    token = secrets.token_hex(8)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_seconds
    while not await redis.set(key, token, nx=True, ex=ttl_seconds):
        if loop.time() >= deadline:
            raise HTTPException(409, "This locker is busy right now, please try again")
        await asyncio.sleep(0.05)
    try:
        yield
    finally:
        await redis.eval(_RELEASE, 1, key, token)
