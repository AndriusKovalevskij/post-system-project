"""Claims (FR8).

Where the data lives:
  MongoDB `claims`  one document per claim. History (status changes) and notes (courier
                    explanations) are EMBEDDED: they are always read together with the claim and
                    appended atomically with $push.
                    The parcel is only REFERENCED by tracking_number (it changes on its own), but
                    a small snapshot (status, ETA, price) is copied in, so the claim still shows
                    what was true when it was filed.
  Mongo unique partial index  one live (submitted/confirmed) claim per parcel, type and user.
  Redis             rate limit on filing claims (router).
  `events`          claim_created / claim_status_changed / claim_note_added (reports, Step 9).
"""
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.db.mongo import get_db
from app.models.claim import ClaimOut
from app.services import parcels
from app.services.events import log_event

# State machine, like the parcels. Rejected and resolved are final.
CLAIM_TRANSITIONS = {
    "submitted": {"confirmed", "rejected"},
    "confirmed": {"resolved"},
    "rejected": set(),
    "resolved": set(),
}
LIVE = {"submitted", "confirmed"}


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


# ---------- access ----------

async def courier_handled(user: dict, tracking_number: str) -> bool:
    """A courier works on claims only for parcels that appear in their own handling history."""
    return await get_db().parcels.count_documents(
        {"tracking_number": tracking_number, "history.by": str(user["_id"])}) > 0


async def can_view(claim: dict, user: dict) -> bool:
    role = user["role"]
    if role in ("operator", "admin"):
        return True
    if role == "client":
        return claim["user_id"] == str(user["_id"])
    if role == "courier":
        return await courier_handled(user, claim["tracking_number"])
    return False


def present(doc: dict, user: dict) -> ClaimOut:
    out = ClaimOut.model_validate({**doc, "id": str(doc["_id"])})
    if user["role"] == "client":  # clients see roles, never staff ids
        out.history = [h.model_copy(update={"by": None}) for h in out.history]
        out.notes = [n.model_copy(update={"by": None}) for n in out.notes]
    return out


async def get_claim(claim_id: str, user: dict) -> dict:
    """404 for unknown ids AND for claims the user may not see (no information leak)."""
    if not ObjectId.is_valid(claim_id):
        raise HTTPException(404, "Claim not found")
    doc = await get_db().claims.find_one({"_id": ObjectId(claim_id)})
    if not doc or not await can_view(doc, user):
        raise HTTPException(404, "Claim not found")
    return doc


# ---------- create ----------

def check_eligibility(parcel: dict, claim_type: str, now: datetime) -> None:
    """A claim must make sense for the parcel. Everything here is a 409 (state conflict)."""
    if parcel["status"] == "created":
        raise HTTPException(409, "The parcel has not been handed over yet, nothing to claim")
    eta = _aware(parcel["eta"])
    if claim_type == "late":
        reference = _aware(parcel.get("delivered_at")) or now
        if reference <= eta:
            raise HTTPException(409, f"The parcel is not late: it is expected by {eta:%Y-%m-%d %H:%M} UTC")
    elif claim_type == "lost":
        if parcel["status"] in ("delivered", "returned"):
            raise HTTPException(409, f"The parcel is {parcel['status']}, it cannot be lost")
        if now <= eta:
            raise HTTPException(409, f"A parcel counts as lost only after its ETA "
                                     f"({eta:%Y-%m-%d %H:%M} UTC)")
    # "damaged": any parcel that has left the sender can be damaged, also after delivery


async def create_claim(user: dict, parcel: dict, claim_type: str, description: str) -> dict:
    now = datetime.now(timezone.utc)
    check_eligibility(parcel, claim_type, now)
    uid = str(user["_id"])
    doc = {
        "tracking_number": parcel["tracking_number"],
        "type": claim_type,
        "description": description,
        "status": "submitted",
        "live": True,  # unique-index helper: see db/mongo.py
        "user_id": uid,
        "claimant_name": f"{user['first_name']} {user['last_name']}",
        "parcel": {
            "status": parcel["status"], "eta": parcel["eta"], "price": parcel["price"],
            "currency": parcel["currency"], "delivered_at": parcel.get("delivered_at"),
        },
        "compensation_eur": None,
        "history": [{"status": "submitted", "at": now, "by_role": user["role"], "by": uid,
                     "note": None}],
        "notes": [],
        "created_at": now,
        "updated_at": now,
    }
    try:
        result = await get_db().claims.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, f"You already have an open '{claim_type}' claim for this parcel")
    doc["_id"] = result.inserted_id
    await log_event("claim_created", uid, claim_id=str(doc["_id"]),
                    tracking_number=doc["tracking_number"], claim_type=claim_type)
    return doc


# ---------- staff actions ----------

async def add_note(claim: dict, user: dict, text: str) -> dict:
    if claim["status"] not in LIVE:
        raise HTTPException(409, f"The claim is {claim['status']}, notes can no longer be added")
    now = datetime.now(timezone.utc)
    note = {"at": now, "by_role": user["role"], "by": str(user["_id"]), "text": text}
    updated = await get_db().claims.find_one_and_update(
        {"_id": claim["_id"], "status": {"$in": list(LIVE)}},  # still open
        {"$push": {"notes": note}, "$set": {"updated_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(409, "The claim was closed by someone else")
    await log_event("claim_note_added", str(user["_id"]), claim_id=str(claim["_id"]),
                    tracking_number=claim["tracking_number"], role=user["role"])
    return updated


async def decide(claim: dict, user: dict, new_status: str, note: str | None,
                 compensation: float | None) -> dict:
    current = claim["status"]
    allowed = CLAIM_TRANSITIONS[current]
    if new_status not in allowed:
        raise HTTPException(
            409, f"Transition {current} -> {new_status} is not allowed. "
                 f"Allowed from {current}: {sorted(allowed) or 'none (final status)'}")
    if new_status == "rejected" and not (note and len(note.strip()) >= 3):
        raise HTTPException(422, "A reason (note) is required when rejecting a claim")
    if compensation is not None:
        if new_status == "rejected":
            raise HTTPException(422, "A rejected claim has no compensation")
        if compensation > claim["parcel"]["price"]:
            raise HTTPException(422, f"Compensation cannot exceed the parcel price "
                                     f"({claim['parcel']['price']} {claim['parcel']['currency']})")

    now = datetime.now(timezone.utc)
    entry = {"status": new_status, "at": now, "by_role": user["role"],
             "by": str(user["_id"]), "note": note}
    changes = {"status": new_status, "updated_at": now, "live": new_status in LIVE}
    if compensation is not None:
        changes["compensation_eur"] = round(compensation, 2)
    # Optimistic concurrency, same idea as parcels.change_status: applies only if the status
    # is still the one we validated against.
    updated = await get_db().claims.find_one_and_update(
        {"_id": claim["_id"], "status": current},
        {"$set": changes, "$push": {"history": entry}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(409, "The claim was changed by someone else. Reload and retry")
    await log_event("claim_status_changed", str(user["_id"]), claim_id=str(claim["_id"]),
                    tracking_number=claim["tracking_number"], claim_type=claim["type"],
                    from_status=current, to_status=new_status)
    return updated


# ---------- list ----------

async def build_query(user: dict, status: str | None, claim_type: str | None,
                      tracking_number: str | None) -> dict | None:
    """None means 'this user can see nothing'."""
    query: dict = {}
    role = user["role"]
    if role == "client":
        query["user_id"] = str(user["_id"])
    elif role == "courier":
        handled = await get_db().parcels.distinct("tracking_number",
                                                  {"history.by": str(user["_id"])})
        if not handled:
            return None
        query["tracking_number"] = {"$in": handled}
    if status:
        query["status"] = status
    if claim_type:
        query["type"] = claim_type
    if tracking_number:
        tn = tracking_number.upper()
        if "tracking_number" in query:  # courier: intersect with their own parcels
            if tn not in query["tracking_number"]["$in"]:
                return None
        query["tracking_number"] = tn
    return query
