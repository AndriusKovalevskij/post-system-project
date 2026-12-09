"""Reports (FR7).

Where the data comes from:
  MongoDB `users`, `parcels`, `reservations`, `sorting_events`  the source collections
  MongoDB `events`        append-only log of everything people and the system do. Events carry the
                          facts reports group by (viewer age group, sends/receives), see
                          services/events.py
  Neo4j (via network)     only to turn terminal ids into names in a few reports
  Redis                   `report:<name>:<hash>` cache, TTL 5 minutes (cache-aside)

Every report is one or two MongoDB aggregation pipelines. Time buckets are in UTC.
"""
import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone

from bson import ObjectId

from app.db.mongo import get_db
from app.db.redis_db import get_redis
from app.services import network

CACHE_SECONDS = 300
PERIOD_FORMAT = {"day": "%Y-%m-%d", "week": "%G-W%V", "month": "%Y-%m"}  # ISO weeks
LIVE_END = ["delivered", "returned"]


# ---------- helpers ----------

def _range(field: str, date_from: date | None, date_to: date | None) -> dict:
    """date_to is inclusive: the whole last day counts."""
    cond: dict = {}
    if date_from:
        cond["$gte"] = datetime.combine(date_from, time.min, tzinfo=timezone.utc)
    if date_to:
        cond["$lt"] = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
    return {field: cond} if cond else {}


def _bucket(field: str, period: str) -> dict:
    return {"$dateToString": {"format": PERIOD_FORMAT[period], "date": field}}


async def _run(collection: str, pipeline: list[dict]) -> list[dict]:
    cursor = await getattr(get_db(), collection).aggregate(pipeline)
    return [d async for d in cursor]


async def _facility_names() -> dict[str, dict]:
    return {f["id"]: f for f in await network.list_facilities()}  # Neo4j: names live there


def _round(x: float | None, digits: int = 2) -> float | None:
    return None if x is None else round(x, digits)


# ---------- cache-aside ----------

async def cached(name: str, params: dict, compute, refresh: bool = False) -> dict:
    """Returns the report envelope. `compute` is only called on a cache miss."""
    redis = get_redis()
    digest = hashlib.sha1(json.dumps(params, sort_keys=True, default=str).encode()).hexdigest()[:16]
    key = f"report:{name}:{digest}"
    if not refresh:
        hit = await redis.get(key)
        if hit:
            envelope = json.loads(hit)
            envelope["cached"] = True
            envelope["cache_ttl_seconds"] = max(await redis.ttl(key), 0)
            return envelope
    summary, rows = await compute()
    envelope = {
        "report": name, "params": params,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": summary, "rows": rows,
    }
    await redis.setex(key, CACHE_SECONDS, json.dumps(envelope, default=str))
    return {**envelope, "cached": False, "cache_ttl_seconds": CACHE_SECONDS}


# ---------- reports ----------

async def registrations(period: str, date_from, date_to):
    """Clients who registered per day, week or month."""
    match = {"role": "client", **_range("created_at", date_from, date_to)}
    rows = await _run("users", [
        {"$match": match},
        {"$group": {"_id": _bucket("$created_at", period), "count": {"$sum": 1}}},
        {"$sort": {"_id": 1}},
        {"$project": {"_id": 0, "period": "$_id", "count": 1}},
    ])
    return {"total": sum(r["count"] for r in rows)}, rows


async def parcels_created(period: str, date_from, date_to):
    rows = await _run("parcels", [
        {"$match": _range("created_at", date_from, date_to)},
        {"$group": {"_id": _bucket("$created_at", period), "count": {"$sum": 1},
                    "price_sum": {"$sum": "$price"}}},
        {"$sort": {"_id": 1}},
        {"$project": {"_id": 0, "period": "$_id", "count": 1, "price_sum": 1}},
    ])
    for r in rows:
        r["price_sum"] = _round(r["price_sum"])
    return {"total": sum(r["count"] for r in rows),
            "price_sum": _round(sum(r["price_sum"] for r in rows))}, rows


async def parcels_per_client(date_from, date_to):
    """Average number of parcels per client, plus how many clients sent 0, 1, 2... parcels."""
    clients = await get_db().users.count_documents({"role": "client"})
    per_sender = await _run("parcels", [
        {"$match": _range("created_at", date_from, date_to)},
        {"$group": {"_id": "$sender_id", "n": {"$sum": 1}}},
        {"$group": {"_id": "$n", "clients": {"$sum": 1}}},  # how many senders sent n parcels
        {"$sort": {"_id": 1}},
        {"$project": {"_id": 0, "parcels_sent": "$_id", "clients": 1}},
    ])
    parcels = sum(r["parcels_sent"] * r["clients"] for r in per_sender)
    senders = sum(r["clients"] for r in per_sender)
    rows = ([{"parcels_sent": 0, "clients": clients - senders}] if clients > senders else []) + per_sender
    return {
        "clients": clients, "clients_who_sent": senders, "parcels": parcels,
        "avg_per_client": _round(parcels / clients) if clients else None,
        "avg_per_sending_client": _round(parcels / senders) if senders else None,
    }, rows


async def delivery_time(group_by: str, date_from, date_to):
    """Average hours from creation to delivery, over delivered parcels."""
    key = {"overall": None, "size": "$size",
           "route": {"o": "$origin_terminal_id", "d": "$destination_terminal_id"}}[group_by]
    rows = await _run("parcels", [
        {"$match": {"delivered_at": {"$ne": None}, **_range("created_at", date_from, date_to)}},
        {"$project": {"size": 1, "origin_terminal_id": 1, "destination_terminal_id": 1,
                      "hours": {"$divide": [{"$subtract": ["$delivered_at", "$created_at"]},
                                            3600000]}}},
        {"$group": {"_id": key, "parcels": {"$sum": 1}, "avg_hours": {"$avg": "$hours"},
                    "min_hours": {"$min": "$hours"}, "max_hours": {"$max": "$hours"}}},
        {"$sort": {"avg_hours": -1}},
    ])
    names = await _facility_names() if group_by == "route" else {}
    out = []
    for r in rows:
        label = "all delivered parcels"
        if group_by == "size":
            label = r["_id"]
        elif group_by == "route":
            o, d = r["_id"]["o"], r["_id"]["d"]
            label = f"{names.get(o, {}).get('name', o)} -> {names.get(d, {}).get('name', d)}"
        out.append({"group": label, "parcels": r["parcels"], "avg_hours": _round(r["avg_hours"]),
                    "min_hours": _round(r["min_hours"]), "max_hours": _round(r["max_hours"])})
    total = sum(r["parcels"] for r in out)
    overall = (sum(r["avg_hours"] * r["parcels"] for r in out) / total) if total else None
    return {"delivered_parcels": total, "avg_hours": _round(overall)}, out


async def late_parcels(group_by: str, date_from, date_to):
    """Share of delivered parcels that arrived after their ETA, and parcels overdue right now."""
    key = "$destination_terminal_id" if group_by == "terminal" else None
    delivered = await _run("parcels", [
        {"$match": {"delivered_at": {"$ne": None}, **_range("created_at", date_from, date_to)}},
        {"$group": {"_id": key, "delivered": {"$sum": 1},
                    "late": {"$sum": {"$cond": [{"$gt": ["$delivered_at", "$eta"]}, 1, 0]}}}},
    ])
    now = datetime.now(timezone.utc)
    overdue = await _run("parcels", [  # still on the way and already past the ETA
        {"$match": {"status": {"$nin": LIVE_END}, "eta": {"$lt": now},
                    **_range("created_at", date_from, date_to)}},
        {"$group": {"_id": key, "overdue_now": {"$sum": 1}}},
    ])
    merged: dict = {}
    for r in delivered:
        merged[r["_id"]] = {"delivered": r["delivered"], "late": r["late"], "overdue_now": 0}
    for r in overdue:
        merged.setdefault(r["_id"], {"delivered": 0, "late": 0, "overdue_now": 0})
        merged[r["_id"]]["overdue_now"] = r["overdue_now"]
    names = await _facility_names() if group_by == "terminal" else {}
    rows = []
    for k, v in merged.items():
        share = v["late"] / v["delivered"] if v["delivered"] else None
        rows.append({"group": names.get(k, {}).get("name", k) if group_by == "terminal" else "all parcels",
                     **v, "late_share": _round(share, 4)})
    rows.sort(key=lambda r: (r["late_share"] is None, -(r["late_share"] or 0), -r["overdue_now"]))
    delivered_n = sum(v["delivered"] for v in merged.values())
    late_n = sum(v["late"] for v in merged.values())
    return {"delivered": delivered_n, "late": late_n,
            "late_share": _round(late_n / delivered_n, 4) if delivered_n else None,
            "overdue_now": sum(v["overdue_now"] for v in merged.values())}, rows


async def busiest(top: int, date_from, date_to):
    """Terminals (parcels sent from / to them), sorting centres (parcels sorted there) and
    lockers (reservations), most used first."""
    terminals = await _run("parcels", [
        {"$match": _range("created_at", date_from, date_to)},
        {"$unwind": "$route.path"},
        {"$match": {"route.path.type": "terminal"}},
        {"$group": {"_id": "$route.path.id", "name": {"$first": "$route.path.name"},
                    "city": {"$first": "$route.path.city"},
                    "parcels": {"$sum": 1},
                    "sent": {"$sum": {"$cond": [{"$eq": ["$route.path.id", "$origin_terminal_id"]}, 1, 0]}},
                    "received": {"$sum": {"$cond": [{"$eq": ["$route.path.id",
                                                             "$destination_terminal_id"]}, 1, 0]}}}},
        {"$sort": {"parcels": -1, "name": 1}}, {"$limit": top},
        {"$project": {"_id": 0, "id": "$_id", "name": 1, "city": 1, "parcels": 1,
                      "sent": 1, "received": 1}},
    ])
    centres = await _run("sorting_events", [
        {"$match": _range("at", date_from, date_to)},
        {"$group": {"_id": "$facility_id", "name": {"$first": "$facility_name"},
                    "parcels_sorted": {"$sum": 1}}},
        {"$sort": {"parcels_sorted": -1, "name": 1}}, {"$limit": top},
        {"$project": {"_id": 0, "id": "$_id", "name": 1, "parcels_sorted": 1}},
    ])
    by_locker = await _run("reservations", [
        {"$match": _range("created_at", date_from, date_to)},
        {"$group": {"_id": "$locker_id", "reservations": {"$sum": 1}}},
        {"$sort": {"reservations": -1}}, {"$limit": top},
    ])
    info = {}
    ids = [ObjectId(r["_id"]) for r in by_locker if ObjectId.is_valid(r["_id"])]
    if ids:
        info = {str(d["_id"]): d async for d in get_db().lockers.find({"_id": {"$in": ids}})}
    lockers = []
    for r in by_locker:
        d = info.get(r["_id"], {})
        lockers.append({"id": r["_id"], "city": d.get("city"), "address": d.get("address"),
                        "compartments": len(d.get("compartments", [])),
                        "reservations": r["reservations"]})
    return ({"terminals": len(terminals), "sorting_centers": len(centres), "lockers": len(lockers)},
            [{"kind": "terminal", **t} for t in terminals]
            + [{"kind": "sorting_center", **c} for c in centres]
            + [{"kind": "locker", **l} for l in lockers])


async def tracking_views(period: str, by: str, date_from, date_to):
    """Tracking views per day/week/month, split by viewer age group or by whether the viewer
    mostly sends or mostly receives parcels. The split was stored with every view event."""
    field = "$data.viewer_age_group" if by == "age_group" else "$data.viewer_profile"
    rows = await _run("events", [
        {"$match": {"type": "tracking_viewed", **_range("created_at", date_from, date_to)}},
        {"$group": {"_id": {"period": _bucket("$created_at", period),
                            "group": {"$ifNull": [field, "unknown"]}},
                    "views": {"$sum": 1}}},
        {"$sort": {"_id.period": 1, "_id.group": 1}},
        {"$project": {"_id": 0, "period": "$_id.period", "group": "$_id.group", "views": 1}},
    ])
    totals: dict[str, int] = {}
    for r in rows:
        totals[r["group"]] = totals.get(r["group"], 0) + r["views"]
    return {"total_views": sum(totals.values()), "by_group": dict(sorted(totals.items()))}, rows


async def activity(period: str, date_from, date_to):
    """Everything that was logged, counted per period and event type."""
    rows = await _run("events", [
        {"$match": _range("created_at", date_from, date_to)},
        {"$group": {"_id": {"period": _bucket("$created_at", period), "type": "$type"},
                    "count": {"$sum": 1}}},
        {"$sort": {"_id.period": 1, "_id.type": 1}},
        {"$project": {"_id": 0, "period": "$_id.period", "type": "$_id.type", "count": 1}},
    ])
    totals: dict[str, int] = {}
    for r in rows:
        totals[r["type"]] = totals.get(r["type"], 0) + r["count"]
    return {"total_events": sum(totals.values()), "by_type": dict(sorted(totals.items()))}, rows
