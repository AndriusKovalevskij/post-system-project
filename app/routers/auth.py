from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pymongo.errors import DuplicateKeyError

from app.db.mongo import get_db
from app.db.redis_db import get_redis
from app.deps import bearer, get_current_user, rate_limit
from app.models.user import LoginRequest, UserCreate, UserOut, to_out
from app.services.events import log_event
from app.security import create_token, decode_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=201,
             dependencies=[Depends(rate_limit(10, 60))])
async def register(data: UserCreate):
    doc = {
        "first_name": data.first_name,
        "last_name": data.last_name,
        "birth_year": data.birth_year,
        "email": data.email.lower(),
        "phone": data.phone,
        "password_hash": await hash_password(data.password),
        "role": "client",  # self-registration always creates a client
        "created_at": datetime.now(timezone.utc),
    }
    try:
        result = await get_db().users.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Email already registered")
    doc["_id"] = result.inserted_id
    await log_event("user_registered", str(doc["_id"]), role="client",
                    birth_year=data.birth_year)  # Step 9: reports
    return to_out(doc)


@router.post("/login", dependencies=[Depends(rate_limit(5, 60))])
async def login(data: LoginRequest):
    user = await get_db().users.find_one({"email": data.email.lower()})
    # Same error for unknown email and wrong password
    if not user or not await verify_password(data.password, user["password_hash"]):
        # the e-mail itself is not stored, only whether it belonged to a known account
        await log_event("login_failed", str(user["_id"]) if user else None,
                        known_account=user is not None)
        raise HTTPException(status_code=401, detail="Wrong email or password")
    token = create_token(str(user["_id"]), user["role"])
    await log_event("user_login", str(user["_id"]), role=user["role"])
    return {"access_token": token, "token_type": "bearer"}


@router.post("/logout")
async def logout(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    user: dict = Depends(get_current_user),
):
    payload = decode_token(creds.credentials)
    ttl = int(payload["exp"] - datetime.now(timezone.utc).timestamp())
    if ttl > 0:
        # The key disappears from Redis when the token would have expired anyway
        await get_redis().setex(f"blacklist:{payload['jti']}", ttl, "1")
    return {"detail": "Logged out"}


@router.get("/me", response_model=UserOut)
async def me(user: dict = Depends(get_current_user)):
    return to_out(user)