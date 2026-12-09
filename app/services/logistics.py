"""
Step 5 - logistics.

Data lives here:
  MongoDB  dispatches      one document per batch of parcels travelling between two facilities
  MongoDB  sorting_events  append-only log: one record per parcel scanned at a sorting centre
  MongoDB  parcels         still the source of truth for status/history (written ONLY through
                           parcels.change_status); a temporary `dispatch_id` field marks a parcel
                           that is currently inside a batch
  Neo4j    (via get_route) re-planning when the planned next facility is closed
  Redis    (via get_route) cached routes, tracking cache is cleared by change_status
"""
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import HTTPException
from pymongo import ReturnDocument

from app.db.mongo import get_db
from app.db.redis_db import get_redis
from app.models.logistics import DispatchCreate, DispatchOut, FacilityRef
from app.services import network, parcels
from app.services.events import log_event
from app.services.routing import get_route

# A parcel can be loaded into a dispatch only while it waits at a facility
DISPATCHABLE = ["created", "accepted", "at_sorting_center"]
# These statuses are owned by dispatches; couriers cannot set them by hand any more
LOGISTICS_STATUSES = {"accepted", "in_transit", "at_sorting_center", "arrived_at_terminal"}


def ref(f: dict) -> dict:
    return {"id": f["id"], "name": f["name"], "type": f["type"]}


def to_out(d: dict) -> DispatchOut:
    return DispatchOut(
        id=str(d["_id"]), kind=d["kind"], status=d["status"],
        from_facility=d["from_facility"], to_facility=d["to_facility"],
        tracking_numbers=d["tracking_numbers"], rerouted=d.get("rerouted", []),
        note=d.get("note"), created_by=d["created_by"], created_at=d["created_at"],
        received_by=d.get("received_by"), received_at=d.get("received_at"),
    )


def dispatch_kind(frm: dict, to: dict) -> str:
    if frm["type"] == "terminal" and to["type"] == "sorting_center":
        return "pickup"
    if frm["type"] == "sorting_center" and to["type"] == "sorting_center":
        return "trunk"
    if frm["type"] == "sorting_center" and to["type"] == "terminal":
        return "delivery"
    raise HTTPException(422, "Terminals connect only to a sorting centre "
                             "(no terminal-to-terminal dispatches)")


# ---------- next stop and re-planning ----------

async def plan_next_hop(parcel: dict) -> tuple[dict, dict | None, str | None]:
    """
    Where does this parcel go next? Returns (next node, new_route, closed_name).
    Normally the next node of the route snapshot stored in the parcel (no Neo4j needed).
    If that facility is closed now, ask Neo4j for a new fastest route from where the
    parcel is and return it as new_route (it is NOT saved here, see apply_reroute).
    Raises 409 if there is no way forward.
    """
    path = parcel["route"]["path"]
    hop = parcel["current_hop"]
    if hop + 1 >= len(path):
        raise HTTPException(409, "The parcel is already at its destination")
    planned = path[hop + 1]

    live = await network.get_facility(planned["id"])
    if live and live["status"] == "open":
        return planned, None, None

    try:
        new_route, _ = await get_route(path[hop]["id"], path[-1]["id"])
    except HTTPException:
        raise HTTPException(
            409, f"Next stop {planned['name']} is closed and there is no alternative route")
    return new_route["path"][1], new_route, planned["name"]


async def apply_reroute(parcel: dict, new_route: dict, closed_name: str, actor_id: str) -> dict:
    """Save a new route into the parcel: keep what is behind it, replace what is ahead."""
    hop = parcel["current_hop"]
    old_path = parcel["route"]["path"]
    here = old_path[hop]
    new_nodes = [{k: n[k] for k in ("id", "name", "city", "type")} for n in new_route["path"]]
    now = datetime.now(timezone.utc)
    entry = {
        "status": parcel["status"], "at": now,
        "facility_id": here["id"], "facility_name": here["name"], "by": actor_id,
        "note": f"Route re-planned: {closed_name} is closed, next stop is {new_nodes[1]['name']}",
    }
    updated = await get_db().parcels.find_one_and_update(
        # same optimistic-concurrency idea as change_status
        {"_id": parcel["_id"], "status": parcel["status"], "current_hop": hop},
        {"$set": {"route.path": old_path[:hop] + new_nodes,
                  "eta": now + timedelta(minutes=new_route["total_minutes"]),
                  "updated_at": now},
         "$push": {"history": entry}},
        return_document=ReturnDocument.AFTER,
    )
    if not updated:
        raise HTTPException(409, "The parcel was changed by someone else. Reload and retry")
    await get_redis().delete(f"tracking:{parcel['tracking_number']}")
    await log_event("parcel_rerouted", actor_id, tracking_number=parcel["tracking_number"],
                    at_facility=here["id"], closed_facility=closed_name,
                    new_next_stop=new_nodes[1]["id"])
    return updated


# ---------- create a dispatch ----------

async def _check_parcels(tracking_numbers: list[str], frm: dict, to: dict):
    """Read-only validation. Returns (ok, problems); nothing is changed here."""
    found = {d["tracking_number"]: d async for d in
             get_db().parcels.find({"tracking_number": {"$in": tracking_numbers}})}
    ok, problems = [], []
    for tn in tracking_numbers:
        p = found.get(tn)
        if not p:
            problems.append({"tracking_number": tn, "reason": "Parcel not found"})
            continue
        if p["status"] not in DISPATCHABLE:
            problems.append({"tracking_number": tn, "reason":
                             f"Status is {p['status']}; only {DISPATCHABLE} can be dispatched"})
            continue
        if p.get("dispatch_id") is not None:
            problems.append({"tracking_number": tn, "reason": "Already in another dispatch"})
            continue
        here = p["route"]["path"][p["current_hop"]]
        if here["id"] != frm["id"]:
            problems.append({"tracking_number": tn, "reason":
                             f"The parcel is at {here['name']}, not at {frm['name']}"})
            continue
        try:
            nxt, new_route, closed = await plan_next_hop(p)
        except HTTPException as e:
            problems.append({"tracking_number": tn, "reason": e.detail})
            continue
        if nxt["id"] != to["id"]:
            problems.append({"tracking_number": tn, "reason":
                             f"Next stop for this parcel is {nxt['name']}, not {to['name']}"})
            continue
        ok.append({"doc": p, "new_route": new_route, "closed": closed})
    return ok, problems


async def create_dispatch(user: dict, data: DispatchCreate) -> dict:
    uid = str(user["_id"])
    if data.from_facility_id == data.to_facility_id:
        raise HTTPException(422, "From and to must be different facilities")
    frm = await network.get_facility(data.from_facility_id)
    to = await network.get_facility(data.to_facility_id)
    if not frm or not to:
        raise HTTPException(404, "Facility not found")
    if user["role"] == "sorter" and user.get("facility_id") != frm["id"]:
        raise HTTPException(403, "A sorter can dispatch only from their own sorting centre")
    kind = dispatch_kind(frm, to)
    # Parcels may leave a closed facility, but nothing may be sent to a closed one
    if to["status"] != "open":
        raise HTTPException(409, f"{to['name']} is closed")

    tns = list(dict.fromkeys(t.strip().upper() for t in data.tracking_numbers))
    ok, problems = await _check_parcels(tns, frm, to)
    if problems:
        raise HTTPException(409, {"message": "Some parcels cannot be dispatched; "
                                             "nothing was changed", "problems": problems})

    # Step 1: atomically CLAIM the parcels. Only parcels that are still free and still waiting
    # match, so two couriers can never load the same parcel into two batches.
    db = get_db()
    dispatch_id = ObjectId()
    claim = await db.parcels.update_many(
        {"_id": {"$in": [p["doc"]["_id"] for p in ok]}, "dispatch_id": None,
         "status": {"$in": DISPATCHABLE}},
        {"$set": {"dispatch_id": dispatch_id}},
    )
    if claim.modified_count != len(ok):
        await db.parcels.update_many({"dispatch_id": dispatch_id},
                                     {"$unset": {"dispatch_id": ""}})  # release
        raise HTTPException(409, "Some parcels were taken by another dispatch just now. "
                                 "Reload the waiting list and try again")

    # Step 2: the batch document
    now = datetime.now(timezone.utc)
    dispatch = {
        "_id": dispatch_id, "kind": kind, "status": "in_transit",
        "from_facility": ref(frm), "to_facility": ref(to),
        "tracking_numbers": tns,
        "rerouted": [p["doc"]["tracking_number"] for p in ok if p["new_route"]],
        "note": data.note, "created_by": uid, "created_at": now,
        "received_by": None, "received_at": None,
    }
    await db.dispatches.insert_one(dispatch)

    # Step 3: statuses, always through the single write path (state machine + history)
    for p in ok:
        doc = p["doc"]
        if p["new_route"]:
            doc = await apply_reroute(doc, p["new_route"], p["closed"], uid)
        if doc["status"] == "created":  # the courier collects it at the origin terminal
            doc = await parcels.change_status(doc, "accepted", uid, frm,
                                              "Collected from the terminal")
        await parcels.change_status(doc, "in_transit", uid, frm,
                                    f"Dispatched to {to['name']} (batch {dispatch_id})")

    await log_event("dispatch_created", uid, dispatch_id=str(dispatch_id), kind=kind,
                    from_facility=frm["id"], to_facility=to["id"], parcels=len(tns))
    return dispatch


# ---------- receive a dispatch ----------

def _can_receive(user: dict, to: dict) -> bool:
    role = user["role"]
    if role in ("operator", "admin"):
        return True
    if role == "sorter":
        return to["type"] == "sorting_center" and user.get("facility_id") == to["id"]
    if role == "courier":
        return to["type"] == "terminal"
    return False


async def receive_dispatch(user: dict, dispatch_id: str) -> tuple[dict, list[dict]]:
    if not ObjectId.is_valid(dispatch_id):
        raise HTTPException(404, "Dispatch not found")
    db = get_db()
    d = await db.dispatches.find_one({"_id": ObjectId(dispatch_id)})
    if not d:
        raise HTTPException(404, "Dispatch not found")
    to = await network.get_facility(d["to_facility"]["id"])
    if not to:
        raise HTTPException(404, "Destination facility not found")
    if not _can_receive(user, to):
        raise HTTPException(403, "You cannot receive a dispatch at this facility")

    uid = str(user["_id"])
    now = datetime.now(timezone.utc)
    # Flip the batch to `received` first; a second receive attempt gets 409
    d = await db.dispatches.find_one_and_update(
        {"_id": d["_id"], "status": "in_transit"},
        {"$set": {"status": "received", "received_by": uid, "received_at": now}},
        return_document=ReturnDocument.AFTER,
    )
    if not d:
        raise HTTPException(409, "This dispatch was already received")

    at_centre = to["type"] == "sorting_center"
    new_status = "at_sorting_center" if at_centre else "arrived_at_terminal"
    results = []
    for tn in d["tracking_numbers"]:
        p = await db.parcels.find_one({"tracking_number": tn})
        if not p or p["status"] != "in_transit" or p.get("dispatch_id") != d["_id"]:
            results.append({"tracking_number": tn, "status": p["status"] if p else "unknown",
                            "note": "Not in transit in this dispatch, skipped"})
            continue
        try:
            p = await parcels.change_status(p, new_status, uid, to,
                                            f"Received (batch {d['_id']})",
                                            unset_fields=["dispatch_id"])
        except HTTPException as e:
            results.append({"tracking_number": tn, "status": p["status"], "note": str(e.detail)})
            continue
        item = {"tracking_number": tn, "status": new_status}

        if at_centre:
            # The "scan": decide the next stop now, re-plan if it is closed, log a sorting event
            nxt, rerouted, note = None, False, None
            try:
                nxt, new_route, closed = await plan_next_hop(p)
                if new_route:
                    p = await apply_reroute(p, new_route, closed, uid)
                    rerouted = True
            except HTTPException as e:
                note = f"Held at the centre: {e.detail}"
            await db.sorting_events.insert_one({
                "tracking_number": tn, "facility_id": to["id"], "facility_name": to["name"],
                "dispatch_id": str(d["_id"]), "sorter_id": uid,
                "next_stop_id": nxt["id"] if nxt else None,
                "next_stop_name": nxt["name"] if nxt else None,
                "next_stop_type": nxt["type"] if nxt else None,
                "rerouted": rerouted, "at": datetime.now(timezone.utc),
            })
            item.update(next_stop=ref(nxt) if nxt else None, rerouted=rerouted, note=note)
        results.append(item)

    await log_event("dispatch_received", uid, dispatch_id=str(d["_id"]),
                    facility_id=to["id"], parcels=len(results))
    return d, results


# ---------- what is waiting here? (Mongo aggregation) ----------

async def waiting_at(facility: dict) -> dict:
    """Parcels waiting at a facility, grouped by their next stop."""
    pipeline = [
        {"$match": {"status": {"$in": DISPATCHABLE}, "dispatch_id": None}},
        {"$addFields": {
            "here": {"$arrayElemAt": ["$route.path", "$current_hop"]},
            "next": {"$arrayElemAt": ["$route.path", {"$add": ["$current_hop", 1]}]},
        }},
        {"$match": {"here.id": facility["id"]}},
        {"$group": {
            "_id": {"id": "$next.id", "name": "$next.name", "type": "$next.type"},
            "count": {"$sum": 1},
            "tracking_numbers": {"$push": "$tracking_number"},
        }},
        {"$sort": {"count": -1, "_id.name": 1}},
    ]
    groups, total = [], 0
    async for g in await get_db().parcels.aggregate(pipeline):
        live = await network.get_facility(g["_id"]["id"])  # is the next stop still open?
        groups.append({
            "next_stop": g["_id"], "next_stop_open": bool(live and live["status"] == "open"),
            "count": g["count"], "tracking_numbers": sorted(g["tracking_numbers"]),
        })
        total += g["count"]
    return {"facility": ref(facility), "total": total, "groups": groups}
