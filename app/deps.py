import jwt
from bson import ObjectId
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db.mongo import get_db
from app.db.redis_db import get_redis
from app.models.user import Role
from app.security import decode_token

bearer = HTTPBearer()


async def get_current_user(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    unauthorized = HTTPException(status_code=401, detail="Invalid or expired token")
    try:
        payload = decode_token(creds.credentials)
    except jwt.PyJWTError:
        raise unauthorized

    # Logged-out tokens are in the Redis blacklist
    if await get_redis().exists(f"blacklist:{payload['jti']}"):
        raise unauthorized

    user = await get_db().users.find_one({"_id": ObjectId(payload["sub"])})
    if not user:
        raise unauthorized
    return user


optional_bearer = HTTPBearer(auto_error=False)

async def get_optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(optional_bearer),
) -> dict | None:
    if creds is None:
        return None
    return await get_current_user(creds)


def require_roles(*roles: Role):
    async def checker(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] not in [r.value for r in roles]:
            raise HTTPException(status_code=403, detail="Not enough permissions")
        return user

    return checker


def rate_limit(limit: int, seconds: int):
    """Allow at most `limit` requests per `seconds` from one IP to one path."""

    async def checker(request: Request):
        ip = request.client.host if request.client else "unknown"
        route = request.scope.get("route")
        path = route.path if route else request.url.path  # "/tracking/{tracking_number}"
        key = f"ratelimit:{path}:{ip}"
        r = get_redis()
        count = await r.incr(key)
        if count == 1:
            await r.expire(key, seconds)
        if count > limit:
            ttl = await r.ttl(key)
            raise HTTPException(
                status_code=429,
                detail="Too many requests, try again later",
                headers={"Retry-After": str(max(ttl, 1))},
            )

    return checker