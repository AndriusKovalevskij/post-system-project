import json

from fastapi import HTTPException

from app.db.redis_db import get_redis
from app.services import network


async def get_route(from_id: str, to_id: str) -> tuple[dict, bool]:
    r = get_redis()
    key = f"route:{from_id}:{to_id}"
    cached = await r.get(key)
    if cached:
        return json.loads(cached), True
    data = await network.fastest_path(from_id, to_id)
    if not data:
        raise HTTPException(404, "No route between these terminals (network closed or disconnected)")
    await r.setex(key, 300, json.dumps(data))
    return data, False