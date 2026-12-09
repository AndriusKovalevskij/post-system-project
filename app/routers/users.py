from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pymongo.errors import DuplicateKeyError

from app.db.mongo import get_db
from app.deps import require_roles
from app.models.user import Role, StaffCreate, UserOut, to_out
from app.security import hash_password
from app.services import network
from app.services.events import log_event

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=UserOut, status_code=201)
async def create_staff(data: StaffCreate, admin: dict = Depends(require_roles(Role.admin))):
    facility = None
    if data.facility_id:
        facility = await network.get_facility(data.facility_id)
        if not facility:
            raise HTTPException(422, "Facility not found")
    if data.role == "sorter" and (not facility or facility["type"] != "sorting_center"):
        raise HTTPException(422, "A sorter must be assigned to a sorting centre")

    doc = {
        "first_name": data.first_name,
        "last_name": data.last_name,
        "birth_year": data.birth_year,
        "email": data.email.lower(),
        "phone": data.phone,
        "password_hash": await hash_password(data.password),
        "role": data.role,
        "facility_id": data.facility_id,
        "created_at": datetime.now(timezone.utc),
    }
    try:
        result = await get_db().users.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Email already registered")
    doc["_id"] = result.inserted_id
    await log_event("staff_created", str(admin["_id"]), role=data.role, created_user_id=str(doc["_id"]))
    return to_out(doc)


@router.get("", response_model=list[UserOut])
async def list_users(role: Role | None = None,
                     admin: dict = Depends(require_roles(Role.admin))):
    query = {"role": role.value} if role else {}
    cursor = get_db().users.find(query).limit(200)
    return [to_out(d) async for d in cursor]