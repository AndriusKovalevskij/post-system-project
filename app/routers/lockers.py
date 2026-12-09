import re
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, HTTPException

from app.db.mongo import get_db
from app.deps import get_current_user, require_roles
from app.models.network import LockerCreate, LockerOut, locker_out
from app.models.user import Role
from app.services import network, search

router = APIRouter(prefix="/lockers", tags=["lockers"])
manager = require_roles(Role.operator, Role.admin)


def parse_id(value: str) -> ObjectId:
    try:
        return ObjectId(value)
    except InvalidId:
        raise HTTPException(404, "Locker not found")


@router.post("", response_model=LockerOut, status_code=201)
async def create_locker(data: LockerCreate, user: dict = Depends(manager)):
    terminal = await network.get_facility(data.terminal_id)
    if not terminal:
        raise HTTPException(404, "Terminal not found")
    if terminal["type"] != "terminal":
        raise HTTPException(422, "Lockers belong to terminals, not sorting centres")
    if terminal["status"] != "open":
        raise HTTPException(409, "Terminal is closed")

    # Compartments are embedded in the locker document
    compartments, number = [], 1
    for size in ("S", "M", "L"):
        for _ in range(data.compartments.get(size, 0)):
            compartments.append({"number": number, "size": size})
            number += 1
    if not compartments:
        raise HTTPException(422, "A locker needs at least one compartment")

    doc = {
        "terminal_id": data.terminal_id,
        "city": data.city,
        "address": data.address,
        "public": data.public,
        "compartments": compartments,
        "created_at": datetime.now(timezone.utc),
    }
    result = await get_db().lockers.insert_one(doc)
    doc["_id"] = result.inserted_id
    await search.index_locker(doc, terminal["name"])  # Step 7
    return locker_out(doc)


@router.get("", response_model=list[LockerOut])
async def list_lockers(city: str | None = None, user: dict = Depends(get_current_user)):
    query: dict = {}
    if user["role"] == "client":
        query["public"] = True  # technical lockers are hidden from clients
    if city:
        query["city"] = {"$regex": f"^{re.escape(city)}$", "$options": "i"}
    cursor = get_db().lockers.find(query).limit(200)
    return [locker_out(d) async for d in cursor]


@router.get("/{locker_id}", response_model=LockerOut)
async def get_locker(locker_id: str, user: dict = Depends(get_current_user)):
    doc = await get_db().lockers.find_one({"_id": parse_id(locker_id)})
    if not doc or (user["role"] == "client" and not doc["public"]):
        raise HTTPException(404, "Locker not found")
    return locker_out(doc)


@router.delete("/{locker_id}", status_code=204)
async def delete_locker(locker_id: str, user: dict = Depends(manager)):
    oid = parse_id(locker_id)
    # Step 6: a locker with held or occupied compartments cannot be removed
    if await get_db().reservations.find_one({"locker_id": locker_id, "live": True}):
        raise HTTPException(409, "This locker has active reservations or parcels inside")
    result = await get_db().lockers.delete_one({"_id": oid})
    if result.deleted_count == 0:
        raise HTTPException(404, "Locker not found")
    await search.delete_locker(locker_id)  # Step 7