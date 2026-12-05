import redis.asyncio as redis
from app.config import settings

client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    return client


async def connect():
    global client
    client = redis.from_url(settings.redis_url, decode_responses=True)
    await client.ping()


async def close():
    if client:
        await client.aclose()