from datetime import datetime, timezone

from app.db.mongo import get_db


async def log_event(type_: str, user_id: str | None = None, **data) -> None:
    """Never let logging break the real request."""
    try:
        await get_db().events.insert_one({
            "type": type_,
            "user_id": user_id,
            "data": data,
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as e:
        print(f"event logging failed: {e}")

# ---------- viewer dimensions for analytics (FR7) ----------
# Each event is stored together with the facts the reports group by. That is the usual pattern for
# an analytical event log: reports then scan ONE collection with a simple $group, and the facts
# are frozen as they were at the moment of the event (a client's age group or habits later change).

def age_group(birth_year: int | None) -> str:
    if not birth_year:
        return "unknown"
    age = datetime.now(timezone.utc).year - birth_year
    if age < 18:
        return "under 18"
    if age <= 25:
        return "18-25"
    if age <= 35:
        return "26-35"
    if age <= 50:
        return "36-50"
    return "51+"


async def viewer_dimensions(user: dict | None) -> dict:
    """Age group and 'mostly sends / mostly receives' of the person who looked at a parcel."""
    if user is None:
        return {"viewer_age_group": "anonymous", "viewer_profile": "anonymous"}
    if user["role"] != "client":
        return {"viewer_age_group": age_group(user.get("birth_year")), "viewer_profile": "staff"}
    digits = "".join(c for c in user["phone"] if c.isdigit())[-8:]  # same rule as parcels.phone_key
    db = get_db()
    sent = await db.parcels.count_documents({"sender_id": str(user["_id"])})
    received = await db.parcels.count_documents({"recipient.phone_normalized": digits})
    if sent == received == 0:
        profile = "no parcels"
    elif sent > received:
        profile = "mostly sends"
    elif received > sent:
        profile = "mostly receives"
    else:
        profile = "sends and receives equally"
    return {"viewer_age_group": age_group(user.get("birth_year")), "viewer_profile": profile}
