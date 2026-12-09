from typing import Literal

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query

from app.db.mongo import get_db
from app.deps import get_current_user, get_optional_user, rate_limit, require_roles
from app.models.parcel import (ParcelCreate, ParcelOut, ParcelStatus, StatusChange,
                               TrackingOut, VisibilityChange)
from app.models.user import Role
from app.services import network, parcels
from app.services.events import log_event, viewer_dimensions
from app.services.logistics import LOGISTICS_STATUSES
from app.services.pricing import MAX_WEIGHT
from app.services.routing import get_route

router = APIRouter(tags=["parcels"])
courier_staff = require_roles(Role.courier, Role.operator, Role.admin)


@router.post("/parcels", response_model=ParcelOut, status_code=201)
async def create_parcel(data: ParcelCreate, user: dict = Depends(require_roles(Role.client))):
    if data.origin_terminal_id == data.destination_terminal_id:
        raise HTTPException(422, "Origin and destination must be different terminals")
    if data.weight_kg > MAX_WEIGHT[data.size]:
        raise HTTPException(422, f"Size {data.size} allows at most {MAX_WEIGHT[data.size]} kg")

    facilities = {}
    for label, fid in (("Origin", data.origin_terminal_id),
                       ("Destination", data.destination_terminal_id)):
        f = await network.get_facility(fid)
        if not f or f["type"] != "terminal":
            raise HTTPException(404, f"{label} terminal not found")
        if f["status"] != "open":
            raise HTTPException(409, f"{label} terminal {f['name']} is closed")
        facilities[label] = f
    origin, dest = facilities["Origin"], facilities["Destination"]

    if data.locker_id:
        if not ObjectId.is_valid(data.locker_id):
            raise HTTPException(422, "Invalid locker id")
        locker = await get_db().lockers.find_one({"_id": ObjectId(data.locker_id)})
        if (not locker or not locker["public"]
                or locker["terminal_id"] != dest["id"]):
            raise HTTPException(422, "Locker must be a public locker at the destination terminal")
        if not any(c["size"] == data.size for c in locker["compartments"]):
            raise HTTPException(422, f"This locker has no size {data.size} compartments")

    route, _ = await get_route(origin["id"], dest["id"])  # Neo4j (+ Redis cache)
    doc = await parcels.create_parcel(user, data, origin, dest, route)
    return parcels.present(doc, user)


@router.get("/parcels", response_model=list[ParcelOut])
async def list_parcels(
    box: Literal["all", "sent", "received"] = "all",
    status: ParcelStatus | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    query: dict = {}
    if user["role"] == "client":  # clients see only their own parcels
        sent = {"sender_id": str(user["_id"])}
        received = {"recipient.phone_normalized": parcels.phone_key(user["phone"])}
        query["$or"] = [sent] if box == "sent" else [received] if box == "received" else [sent, received]
    if status:
        query["status"] = status.value
    cursor = get_db().parcels.find(query).sort("created_at", -1).skip(skip).limit(limit)
    return [parcels.present(d, user) async for d in cursor]


@router.get("/parcels/{tracking_number}", response_model=ParcelOut)
async def get_parcel(tracking_number: str, user: dict = Depends(get_current_user)):
    doc = await parcels.find_parcel(tracking_number)
    if not parcels.is_party(doc, user):
        raise HTTPException(404, "Parcel not found")
    return parcels.present(doc, user)


@router.patch("/parcels/{tracking_number}/status", response_model=ParcelOut)
async def change_status(tracking_number: str, data: StatusChange,
                        user: dict = Depends(courier_staff)):
    # Step 5: batches own these statuses. Couriers use dispatches; operators and admins
    # may still correct a status by hand.
    if data.status.value in LOGISTICS_STATUSES and user["role"] == "courier":
        raise HTTPException(409, "Use dispatches (POST /dispatches) for this status")
    doc = await parcels.find_parcel(tracking_number)
    facility = None
    if data.facility_id:
        facility = await network.get_facility(data.facility_id)
        if not facility:
            raise HTTPException(404, "Facility not found")
    updated = await parcels.change_status(doc, data.status.value, str(user["_id"]),
                                          facility, data.note)
    return parcels.present(updated, user)


@router.patch("/parcels/{tracking_number}/visibility", response_model=ParcelOut)
async def change_visibility(tracking_number: str, data: VisibilityChange,
                            user: dict = Depends(require_roles(Role.client))):
    doc = await parcels.find_parcel(tracking_number)
    if doc["sender_id"] != str(user["_id"]):
        raise HTTPException(404, "Parcel not found")  # only the sender decides
    updated = await get_db().parcels.find_one_and_update(
        {"_id": doc["_id"]}, {"$set": {"visibility": data.visibility}},
        return_document=True,
    )
    from app.db.redis_db import get_redis
    await get_redis().delete(f"tracking:{doc['tracking_number']}")
    return parcels.present(updated, user)


@router.get("/tracking/{tracking_number}", response_model=TrackingOut,
            dependencies=[Depends(rate_limit(30, 60))])
async def track(tracking_number: str, user: dict | None = Depends(get_optional_user)):
    """Works without login. The history is shown only if the sender's visibility allows it."""
    result = await parcels.get_tracking_view(tracking_number.upper())
    if not result:
        raise HTTPException(404, "Parcel not found")
    view, from_cache = result

    allowed = parcels.can_see_history(view["visibility"], view["sender_id"],
                                      view["recipient_phone"], user)
    await log_event("tracking_viewed", str(user["_id"]) if user else None,
                    tracking_number=view["tracking_number"], history_visible=allowed,
                    **await viewer_dimensions(user))  # Step 9: age group + sends/receives
    return TrackingOut(
        tracking_number=view["tracking_number"],
        status=view["status"],
        current_location=view["current_location"],
        origin=view["origin"],
        destination=view["destination"],
        eta=view["eta"],
        history_visible=allowed,
        history=view["history"] if allowed else None,
        cached=from_cache,
    )