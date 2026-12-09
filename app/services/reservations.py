"""
Step 6 - locker compartment reservations (FR3).

Data lives here:
  Redis    lock:locker:{id}   short lock around "find a free compartment + insert". Needed because
                              the decision (which compartment is free?) reads many documents and
                              then writes one - two requests could pick the same compartment.
  MongoDB  reservations       one document per reservation; the source of truth.
                              `live: true` while the compartment is held (active / occupied).
                              Two UNIQUE indexes with partialFilterExpression {live: true}:
                                (locker_id, compartment)  one parcel per compartment at a time
                                (tracking_number)         one compartment per parcel at a time
                              So even if the lock failed (Redis down, lock expired) the database
                              still refuses a double booking.
  MongoDB  parcels            parcel.locker_id = the locker chosen for the parcel (Step 4)

Expiry is lazy: a reservation whose expires_at has passed is flipped to `expired` when somebody
asks for that locker again (inside the lock), so no background job is needed.
"""
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.db.mongo import get_db
from app.models.reservation import (AvailabilityOut, CompartmentState, LockerRef,
                                    ReservationCreate, ReservationOut)
from app.services.events import log_event
from app.services.locks import redis_lock

GRACE_HOURS = 24  # a reservation lives until the parcel's ETA + this many hours
RESERVABLE = {"created", "accepted", "in_transit", "at_sorting_center", "arrived_at_terminal"}


def _aware(dt: datetime) -> datetime:
    """Mongo returns naive datetimes unless the client is created with tz_aware=True."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def locker_ref(locker: dict) -> LockerRef:
    return LockerRef(id=str(locker["_id"]), city=locker["city"], address=locker["address"])


def to_out(res: dict, locker: dict) -> ReservationOut:
    return ReservationOut(
        id=str(res["_id"]), tracking_number=res["tracking_number"], locker=locker_ref(locker),
        compartment=res["compartment"], size=res["size"], status=res["status"],
        created_at=res["created_at"], expires_at=res["expires_at"],
        released_at=res.get("released_at"),
    )


async def get_locker(locker_id: str, user: dict) -> dict:
    if not ObjectId.is_valid(locker_id):
        raise HTTPException(404, "Locker not found")
    locker = await get_db().lockers.find_one({"_id": ObjectId(locker_id)})
    if not locker or (user["role"] == "client" and not locker["public"]):
        raise HTTPException(404, "Locker not found")  # technical lockers are hidden from clients
    return locker


async def _expire_stale(locker_id: str) -> None:
    now = datetime.now(timezone.utc)
    stale = [r async for r in get_db().reservations.find(
        {"locker_id": locker_id, "live": True, "status": "active", "expires_at": {"$lt": now}})]
    for r in stale:
        done = await get_db().reservations.update_one(
            {"_id": r["_id"], "live": True, "status": "active"},
            {"$set": {"status": "expired", "live": False, "released_at": now}})
        if done.modified_count:
            await log_event("reservation_expired", None, tracking_number=r["tracking_number"],
                            locker_id=locker_id, compartment=r["compartment"])


async def live_reservation(tracking_number: str) -> dict | None:
    return await get_db().reservations.find_one({"tracking_number": tracking_number, "live": True})


async def reserve(user: dict, parcel: dict, data: ReservationCreate) -> ReservationOut:
    db = get_db()
    if parcel["status"] not in RESERVABLE:
        raise HTTPException(409, f"Parcel status is {parcel['status']}: "
                                 "a compartment can no longer be reserved")
    chosen = parcel.get("locker_id")
    if chosen and data.locker_id and data.locker_id != chosen:
        raise HTTPException(422, "This parcel is already addressed to another locker")
    locker_id = data.locker_id or chosen
    if not locker_id:
        raise HTTPException(422, "Choose a locker (locker_id)")
    locker = await get_locker(locker_id, user)
    if locker["terminal_id"] != parcel["destination_terminal_id"]:
        raise HTTPException(422, "The locker must be at the parcel's destination terminal")
    sizes = [c for c in locker["compartments"] if c["size"] == parcel["size"]]
    if not sizes:
        raise HTTPException(422, f"This locker has no size {parcel['size']} compartments")
    if data.compartment and data.compartment not in {c["number"] for c in sizes}:
        raise HTTPException(422, f"Compartment {data.compartment} does not exist "
                                 f"or is not size {parcel['size']}")

    tn = parcel["tracking_number"]
    now = datetime.now(timezone.utc)
    async with redis_lock(f"locker:{locker_id}"):  # <- the critical section
        await _expire_stale(locker_id)
        if await live_reservation(tn):
            raise HTTPException(409, "This parcel already has a reservation")
        taken = {r["compartment"] async for r in db.reservations.find(
            {"locker_id": locker_id, "live": True})}
        free = sorted(c["number"] for c in sizes if c["number"] not in taken)
        if data.compartment:
            if data.compartment in taken:
                raise HTTPException(409, f"Compartment {data.compartment} is already reserved")
            number = data.compartment
        elif free:
            number = free[0]
        else:
            raise HTTPException(409, f"No free size {parcel['size']} compartment in this locker")
        doc = {
            "tracking_number": tn, "locker_id": locker_id, "compartment": number,
            "size": parcel["size"], "status": "active", "live": True,
            "reserved_by": str(user["_id"]), "created_at": now,
            "expires_at": max(_aware(parcel["eta"]), now) + timedelta(hours=GRACE_HOURS),
            "released_at": None,
        }
        try:
            result = await db.reservations.insert_one(doc)  # unique partial indexes: last guard
        except DuplicateKeyError:
            raise HTTPException(409, "That compartment or parcel was just reserved by another "
                                     "request, please try again")
        doc["_id"] = result.inserted_id
        if not chosen:
            await db.parcels.update_one({"_id": parcel["_id"]}, {"$set": {"locker_id": locker_id}})

    await log_event("locker_reserved", str(user["_id"]), tracking_number=tn,
                    locker_id=locker_id, compartment=number)
    return to_out(doc, locker)


async def cancel(user: dict, parcel: dict) -> ReservationOut:
    now = datetime.now(timezone.utc)
    # One atomic update: it only matches while the reservation is still `active`, so it cannot
    # race with the courier putting the parcel into the compartment.
    res = await get_db().reservations.find_one_and_update(
        {"tracking_number": parcel["tracking_number"], "live": True, "status": "active"},
        {"$set": {"status": "cancelled", "live": False, "released_at": now}},
        return_document=ReturnDocument.AFTER)
    if not res:
        if await live_reservation(parcel["tracking_number"]):
            raise HTTPException(409, "The parcel is already inside the compartment")
        raise HTTPException(404, "This parcel has no active reservation")
    locker = await get_db().lockers.find_one({"_id": ObjectId(res["locker_id"])})
    await log_event("reservation_cancelled", str(user["_id"]),
                    tracking_number=res["tracking_number"], locker_id=res["locker_id"],
                    compartment=res["compartment"])
    return to_out(res, locker)


async def current(parcel: dict) -> ReservationOut:
    res = await get_db().reservations.find_one({"tracking_number": parcel["tracking_number"]},
                                               sort=[("created_at", -1)])
    if not res:
        raise HTTPException(404, "This parcel has no reservation")
    locker = await get_db().lockers.find_one({"_id": ObjectId(res["locker_id"])})
    return to_out(res, locker)


async def require_active(parcel: dict) -> None:
    """The courier may put a parcel into a locker only if a compartment is held for it."""
    if not await live_reservation(parcel["tracking_number"]):
        raise HTTPException(409, "No compartment is reserved for this parcel. Reserve one first "
                                 f"(POST /parcels/{parcel['tracking_number']}/reservation)")


async def sync_with_status(parcel: dict, new_status: str, actor_id: str) -> None:
    """Called by parcels.change_status after a successful change."""
    now = datetime.now(timezone.utc)
    tn = parcel["tracking_number"]
    if new_status == "in_locker":
        r = await get_db().reservations.find_one_and_update(
            {"tracking_number": tn, "live": True, "status": "active"},
            {"$set": {"status": "occupied", "stored_at": now}})
        if r:
            await log_event("locker_stored", actor_id, tracking_number=tn,
                            locker_id=r["locker_id"], compartment=r["compartment"])
    elif new_status in ("delivered", "returned"):
        r = await get_db().reservations.find_one_and_update(
            {"tracking_number": tn, "live": True},
            {"$set": {"status": "released", "live": False, "released_at": now}})
        if r:
            await log_event("locker_released", actor_id, tracking_number=tn,
                            locker_id=r["locker_id"], compartment=r["compartment"])


async def availability(locker: dict, user: dict) -> AvailabilityOut:
    now = datetime.now(timezone.utc)
    live = {r["compartment"]: r async for r in get_db().reservations.find(
        {"locker_id": str(locker["_id"]), "live": True})}
    staff = user["role"] != "client"
    states, free = [], {"S": 0, "M": 0, "L": 0}
    for c in locker["compartments"]:
        r = live.get(c["number"])
        if r and r["status"] == "active" and _aware(r["expires_at"]) < now:
            r = None  # expired and will be reclaimed on the next reservation
        state = "free" if not r else "occupied" if r["status"] == "occupied" else "reserved"
        if state == "free":
            free[c["size"]] += 1
        states.append(CompartmentState(number=c["number"], size=c["size"], state=state,
                                       tracking_number=r["tracking_number"] if r and staff else None))
    return AvailabilityOut(locker=locker_ref(locker), public=locker["public"],
                           free=free, compartments=states)
