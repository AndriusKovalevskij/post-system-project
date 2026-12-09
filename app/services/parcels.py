import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.db.mongo import get_db
from app.db.redis_db import get_redis
from app.models.parcel import ParcelCreate, ParcelOut
from app.services import reservations, search
from app.services.events import log_event
from app.services.pricing import calculate_price

STAFF = {"courier", "operator", "admin", "sorter"}
CACHE_SECONDS = 120

# Allowed status transitions (the state machine)
TRANSITIONS = {
    "created": {"accepted", "returned"},
    "accepted": {"in_transit", "returned"},
    "in_transit": {"at_sorting_center", "arrived_at_terminal", "returned"},
    "at_sorting_center": {"in_transit", "returned"},
    "arrived_at_terminal": {"out_for_delivery", "in_locker", "returned"},
    "out_for_delivery": {"delivered", "arrived_at_terminal", "returned"},
    "in_locker": {"delivered", "returned"},
    "delivered": set(),
    "returned": set(),
}


def phone_key(phone: str) -> str:
    """Last 8 digits, so +37060000000 and 860000000 count as the same number."""
    digits = "".join(c for c in phone if c.isdigit())
    return digits[-8:]


def new_tracking_number() -> str:
    return "PS" + "".join(secrets.choice("0123456789") for _ in range(10))


# ---------- access rules ----------

def is_party(doc: dict, user: dict) -> bool:
    """Staff, the sender, or the recipient."""
    return (user["role"] in STAFF
            or doc["sender_id"] == str(user["_id"])
            or doc["recipient"]["phone_normalized"] == phone_key(user["phone"]))


def can_see_history(visibility: str, sender_id: str, recipient_phone: str,
                    user: dict | None) -> bool:
    if user is None:
        return visibility == "anyone"
    if user["role"] in STAFF or str(user["_id"]) == sender_id:
        return True
    if visibility == "anyone":
        return True
    if visibility == "sender_recipient":
        return phone_key(user["phone"]) == recipient_phone
    return False  # sender_only


def present(doc: dict, user: dict) -> ParcelOut:
    out = ParcelOut.model_validate(doc)
    if user["role"] == "client":
        allowed = can_see_history(doc["visibility"], doc["sender_id"],
                                  doc["recipient"]["phone_normalized"], user)
        # clients never see internal staff ids
        out.history = [h.model_copy(update={"by": None}) for h in out.history] if allowed else []
    return out


async def find_parcel(tracking_number: str) -> dict:
    doc = await get_db().parcels.find_one({"tracking_number": tracking_number.upper()})
    if not doc:
        raise HTTPException(404, "Parcel not found")
    return doc


# ---------- create ----------

async def create_parcel(sender: dict, data: ParcelCreate, origin: dict, dest: dict,
                        route: dict) -> dict:
    now = datetime.now(timezone.utc)
    doc = {
        "sender_id": str(sender["_id"]),
        "recipient": {
            "name": data.recipient.name,
            "phone": data.recipient.phone,
            "phone_normalized": phone_key(data.recipient.phone),
            "address": data.recipient.address,
        },
        "size": data.size,
        "weight_kg": data.weight_kg,
        "origin_terminal_id": origin["id"],
        "destination_terminal_id": dest["id"],
        "locker_id": data.locker_id,
        "price": calculate_price(data.size, data.weight_kg, route["total_km"]),
        "currency": "EUR",
        # Snapshot of the planned route: tracking never needs Neo4j
        "route": {
            "path": [{k: n[k] for k in ("id", "name", "city", "type")} for n in route["path"]],
            "total_km": route["total_km"],
            "total_minutes": route["total_minutes"],
        },
        "eta": now + timedelta(minutes=route["total_minutes"]),
        "status": "created",
        "current_hop": 0,  # index in route.path of the facility the parcel last reached
        "visibility": data.visibility,
        "history": [{
            "status": "created", "at": now, "facility_id": origin["id"],
            "facility_name": origin["name"], "by": str(sender["_id"]),
            "note": "Parcel registered",
        }],
        "created_at": now,
        "updated_at": now,
    }
    for _ in range(5):  # the unique index on tracking_number guarantees no duplicates
        doc["tracking_number"] = new_tracking_number()
        try:
            result = await get_db().parcels.insert_one(doc)
            doc["_id"] = result.inserted_id
            await search.index_parcel(doc)  # Step 7: keep the search copy fresh
            await log_event("parcel_created", doc["sender_id"],
                            tracking_number=doc["tracking_number"], size=data.size,
                            origin=origin["id"], destination=dest["id"], price=doc["price"])
            return doc
        except DuplicateKeyError:
            continue
    raise HTTPException(500, "Could not generate a tracking number")


# ---------- status change ----------

async def change_status(parcel: dict, new_status: str, actor_id: str,
                        facility: dict | None, note: str | None,
                        unset_fields: list[str] | None = None) -> dict:
    current = parcel["status"]
    allowed = TRANSITIONS[current]
    if new_status not in allowed:
        raise HTTPException(
            409,
            f"Transition {current} -> {new_status} is not allowed. "
            f"Allowed from {current}: {sorted(allowed) or 'none (final status)'}",
        )

    path_ids = [n["id"] for n in parcel["route"]["path"]]
    hop = parcel["current_hop"]

    if facility:
        if facility["id"] not in path_ids:
            raise HTTPException(422, "This facility is not on the parcel's route")
        if path_ids.index(facility["id"]) < hop:
            raise HTTPException(409, "The parcel has already passed this facility")
        hop = path_ids.index(facility["id"])

    if new_status == "at_sorting_center":
        if not facility or facility["type"] != "sorting_center":
            raise HTTPException(422, "facility_id of a sorting centre on the route is required")
    if new_status == "arrived_at_terminal":
        if not facility or facility["id"] != parcel["destination_terminal_id"]:
            raise HTTPException(422, "facility_id must be the destination terminal")
    if new_status == "in_locker":
        if not parcel.get("locker_id"):
            raise HTTPException(409, "This parcel has no locker selected")
        await reservations.require_active(parcel)  # Step 6: a compartment must be held

    now = datetime.now(timezone.utc)
    entry = {
        "status": new_status, "at": now,
        "facility_id": facility["id"] if facility else None,
        "facility_name": facility["name"] if facility else None,
        "by": actor_id, "note": note,
    }
    changes = {"status": new_status, "current_hop": hop, "updated_at": now}
    if new_status == "delivered":
        changes["delivered_at"] = now  # used for delivery time and lateness reports

    # Optimistic concurrency: the update only applies if the status is still the one we
    # validated against. If two couriers act at once, the second gets a 409.
    update = {"$set": changes, "$push": {"history": entry}}
    if unset_fields:  # e.g. dispatch_id when a parcel leaves a batch (Step 5)
        update["$unset"] = {f: "" for f in unset_fields}
    updated = await get_db().parcels.find_one_and_update(
        {"_id": parcel["_id"], "status": current},
        update,
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(409, "The parcel status was changed by someone else. Reload and retry")

    await get_redis().delete(f"tracking:{parcel['tracking_number']}")  # invalidate cache
    await reservations.sync_with_status(updated, new_status, actor_id)  # Step 6: compartment
    await search.index_parcel(updated)  # Step 7: the status is searchable
    await log_event("status_changed", actor_id, tracking_number=parcel["tracking_number"],
                    from_status=current, to_status=new_status,
                    facility_id=facility["id"] if facility else None)
    return updated


# ---------- tracking (Redis cache-aside) ----------

async def get_tracking_view(tracking_number: str) -> tuple[dict, bool] | None:
    redis = get_redis()
    key = f"tracking:{tracking_number}"
    cached = await redis.get(key)
    if cached:
        return json.loads(cached), True

    parcel = await get_db().parcels.find_one({"tracking_number": tracking_number})
    if not parcel:
        return None
    view = {
        "tracking_number": parcel["tracking_number"],
        "status": parcel["status"],
        "current_location": parcel["history"][-1].get("facility_name"),
        "origin": parcel["route"]["path"][0]["name"],
        "destination": parcel["route"]["path"][-1]["name"],
        "eta": parcel["eta"],
        # staff ids are removed from the public view
        "history": [{k: v for k, v in h.items() if k != "by"} for h in parcel["history"]],
        # needed for the permission check on every request
        "visibility": parcel["visibility"],
        "sender_id": parcel["sender_id"],
        "recipient_phone": parcel["recipient"]["phone_normalized"],
    }
    await redis.setex(key, CACHE_SECONDS, json.dumps(jsonable_encoder(view)))
    return view, False