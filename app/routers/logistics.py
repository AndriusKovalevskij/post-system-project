from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query

from app.db.mongo import get_db
from app.deps import require_roles
from app.models.logistics import (DispatchCreate, DispatchOut, DispatchStatus, ReceiveOut,
                                  SortingEventOut, WaitingOut)
from app.models.user import Role
from app.services import logistics, network

router = APIRouter(tags=["logistics"])
staff = require_roles(Role.courier, Role.sorter, Role.operator, Role.admin)
control = require_roles(Role.sorter, Role.operator, Role.admin)


def _touches(facility_id: str) -> dict:
    return {"$or": [{"from_facility.id": facility_id}, {"to_facility.id": facility_id}]}


@router.post("/dispatches", response_model=DispatchOut, status_code=201)
async def create_dispatch(data: DispatchCreate, user: dict = Depends(staff)):
    """Load parcels into a batch that travels from one facility to the next one."""
    return logistics.to_out(await logistics.create_dispatch(user, data))


@router.get("/dispatches", response_model=list[DispatchOut])
async def list_dispatches(
    status: DispatchStatus | None = None,
    facility_id: str | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    user: dict = Depends(staff),
):
    query: dict = {}
    if user["role"] == "sorter":  # a sorter sees only batches that touch their own centre
        query.update(_touches(user.get("facility_id") or ""))
    elif facility_id:
        query.update(_touches(facility_id))
    if status:
        query["status"] = status
    cursor = get_db().dispatches.find(query).sort("created_at", -1).skip(skip).limit(limit)
    return [logistics.to_out(d) async for d in cursor]


@router.get("/dispatches/{dispatch_id}", response_model=DispatchOut)
async def get_dispatch(dispatch_id: str, user: dict = Depends(staff)):
    d = await get_db().dispatches.find_one(
        {"_id": ObjectId(dispatch_id)} if ObjectId.is_valid(dispatch_id) else {"_id": None})
    if d and user["role"] == "sorter" and user.get("facility_id") not in (
            d["from_facility"]["id"], d["to_facility"]["id"]):
        d = None
    if not d:
        raise HTTPException(404, "Dispatch not found")
    return logistics.to_out(d)


@router.post("/dispatches/{dispatch_id}/receive", response_model=ReceiveOut)
async def receive_dispatch(dispatch_id: str, user: dict = Depends(staff)):
    """
    A sorter receives at a sorting centre (every parcel is scanned and gets its next stop),
    a courier or operator receives at the destination terminal.
    """
    d, results = await logistics.receive_dispatch(user, dispatch_id)
    return ReceiveOut(dispatch=logistics.to_out(d), parcels=results)


@router.get("/facilities/{facility_id}/waiting", response_model=WaitingOut)
async def waiting(facility_id: str, user: dict = Depends(staff)):
    """Parcels waiting at a facility, grouped by next stop (one group = one outgoing batch)."""
    if user["role"] == "sorter" and user.get("facility_id") != facility_id:
        raise HTTPException(403, "A sorter sees only their own sorting centre")
    facility = await network.get_facility(facility_id)
    if not facility:
        raise HTTPException(404, "Facility not found")
    return await logistics.waiting_at(facility)


@router.get("/sorting-events", response_model=list[SortingEventOut])
async def sorting_events(
    facility_id: str | None = None,
    tracking_number: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    user: dict = Depends(control),
):
    query: dict = {}
    if user["role"] == "sorter":
        query["facility_id"] = user.get("facility_id")
    elif facility_id:
        query["facility_id"] = facility_id
    if tracking_number:
        query["tracking_number"] = tracking_number.upper()
    cursor = get_db().sorting_events.find(query).sort("at", -1).limit(limit)
    return [SortingEventOut(
        id=str(e["_id"]), tracking_number=e["tracking_number"],
        facility={"id": e["facility_id"], "name": e["facility_name"], "type": "sorting_center"},
        dispatch_id=e["dispatch_id"], sorter_id=e["sorter_id"],
        next_stop=({"id": e["next_stop_id"], "name": e["next_stop_name"],
                    "type": e["next_stop_type"]} if e["next_stop_id"] else None),
        rerouted=e["rerouted"], at=e["at"]) async for e in cursor]
