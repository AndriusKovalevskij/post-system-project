"""
Step 7 - search (FR6).

Elasticsearch is a SEARCH COPY of data that lives elsewhere:
  parcels      <- MongoDB   (source of truth)
  lockers      <- MongoDB
  facilities   <- Neo4j     (terminals and sorting centres)
It answers "which documents match these words?" (typos, Lithuanian letters, relevance), which
MongoDB and Neo4j are not built for. It never decides who may see what: the permission filter
is added to every query here, based on the logged-in user.

Keeping the copy fresh: write-through. After every change the service calls index_*(), which
NEVER raises (a search outage must not break creating a parcel). If a write is missed, or the
indexes are new, `python -m app.reindex` rebuilds everything, and at startup an EMPTY index is
filled automatically (backfill_if_empty).
"""
import re
from datetime import datetime

from fastapi import HTTPException

from app.db import elastic
from app.db.mongo import get_db
from app.services import network


def _digits8(text: str) -> str:
    return re.sub(r"\D", "", text)[-8:]


def _warn(what: str, e: Exception) -> None:
    print(f"search indexing failed ({what}): {e}")


# ---------- documents ----------

def parcel_doc(p: dict) -> dict:
    return {
        "tracking_number": p["tracking_number"], "sender_id": p["sender_id"],
        "recipient_phone": p["recipient"]["phone_normalized"],
        "recipient_name": p["recipient"]["name"],
        "recipient_address": p["recipient"]["address"],
        "origin": p["route"]["path"][0]["name"],
        "destination": p["route"]["path"][-1]["name"],
        "status": p["status"], "size": p["size"], "created_at": p["created_at"],
    }


def locker_doc(l: dict, terminal_name: str | None) -> dict:
    return {"terminal_id": l["terminal_id"], "terminal_name": terminal_name,
            "city": l["city"], "address": l["address"], "public": l["public"],
            "created_at": l["created_at"]}


def facility_doc(f: dict) -> dict:
    return {k: f[k] for k in ("name", "city", "address", "type", "status")}


# ---------- write-through (never raise) ----------

async def index_parcel(p: dict) -> None:
    try:
        await elastic.get_es().index(index=elastic.PARCELS, id=p["tracking_number"],
                                     document=parcel_doc(p))
    except Exception as e:
        _warn("parcel", e)


async def index_locker(l: dict, terminal_name: str | None = None) -> None:
    try:
        if terminal_name is None:
            t = await network.get_facility(l["terminal_id"])
            terminal_name = t["name"] if t else None
        await elastic.get_es().index(index=elastic.LOCKERS, id=str(l["_id"]),
                                     document=locker_doc(l, terminal_name))
    except Exception as e:
        _warn("locker", e)


async def delete_locker(locker_id: str) -> None:
    try:
        await elastic.get_es().delete(index=elastic.LOCKERS, id=locker_id)
    except Exception as e:
        _warn("locker delete", e)


async def index_facility(f: dict) -> None:
    try:
        await elastic.get_es().index(index=elastic.FACILITIES, id=f["id"],
                                     document=facility_doc(f))
    except Exception as e:
        _warn("facility", e)


# ---------- (re)building the indexes ----------

async def _bulk(index: str, docs: list[tuple[str, dict]]) -> int:
    es = elastic.get_es()
    for i in range(0, len(docs), 500):
        ops = []
        for _id, doc in docs[i:i + 500]:
            ops += [{"index": {"_index": index, "_id": _id}}, doc]
        res = await es.bulk(operations=ops, refresh=True)
        if res["errors"]:  # (ES response objects support res["x"], not res.get("x"))
            print(f"search: some documents were rejected while indexing {index}")
    return len(docs)


async def _fill(which: set[str]) -> dict[str, int]:
    done = {}
    facilities = await network.list_facilities()
    if elastic.FACILITIES in which:
        done["facilities"] = await _bulk(
            elastic.FACILITIES, [(f["id"], facility_doc(f)) for f in facilities])
    if elastic.PARCELS in which:
        docs = [(p["tracking_number"], parcel_doc(p)) async for p in get_db().parcels.find({})]
        done["parcels"] = await _bulk(elastic.PARCELS, docs)
    if elastic.LOCKERS in which:
        names = {f["id"]: f["name"] for f in facilities}
        docs = [(str(l["_id"]), locker_doc(l, names.get(l["terminal_id"])))
                async for l in get_db().lockers.find({})]
        done["lockers"] = await _bulk(elastic.LOCKERS, docs)
    return done


async def reindex_all() -> dict[str, int]:
    """Delete the indexes and rebuild them from MongoDB and Neo4j."""
    await elastic.create_indexes(drop=True)
    return await _fill({elastic.PARCELS, elastic.LOCKERS, elastic.FACILITIES})


async def backfill_if_empty() -> None:
    """At startup: data that existed before Step 7 becomes searchable without any manual step."""
    try:
        es = elastic.get_es()
        empty = {name for name in (elastic.PARCELS, elastic.LOCKERS, elastic.FACILITIES)
                 if (await es.count(index=name))["count"] == 0}
        if empty:
            print("search: filling empty indexes", await _fill(empty))
    except Exception as e:
        _warn("backfill", e)


# ---------- queries ----------

async def _run(index: str, query: dict, skip: int, limit: int, newest_first: bool = False):
    try:
        res = await elastic.get_es().search(
            index=index, query=query, from_=skip, size=limit, track_total_hits=True,
            sort=[{"created_at": "desc"}] if newest_first else None)
    except Exception:
        raise HTTPException(503, "Search is temporarily unavailable")
    return res["hits"]["total"]["value"], res["hits"]["hits"]


def _text_clause(q: str, fields: list[str], extra: list[dict] | None = None) -> dict:
    should = [{"multi_match": {"query": q, "fields": fields, "fuzziness": "AUTO"}}]
    should += extra or []
    return {"bool": {"should": should, "minimum_should_match": 1}}


def _query(filters: list[dict], text: dict | None) -> dict:
    return {"bool": {"filter": filters, **({"must": [text]} if text else {})}}


async def search_parcels(user: dict, q: str, status: str | None, skip: int, limit: int) -> dict:
    filters = []
    if user["role"] == "client":  # clients find only parcels they sent or will receive
        filters.append({"bool": {"should": [
            {"term": {"sender_id": str(user["_id"])}},
            {"term": {"recipient_phone": _digits8(user["phone"])}}], "minimum_should_match": 1}})
    if status:
        filters.append({"term": {"status": status}})
    q = q.strip()
    text = None
    if q:
        extra = [{"prefix": {"tracking_number": q.upper()}}]  # tracking number, even partial
        if len(re.sub(r"\D", "", q)) >= 6:  # looks like a phone number
            extra.append({"term": {"recipient_phone": _digits8(q)}})
        text = _text_clause(q, ["recipient_name^3", "recipient_address^2", "origin", "destination"],
                            extra)
    total, hits = await _run(elastic.PARCELS, _query(filters, text), skip, limit,
                             newest_first=not q)
    return {"total": total, "hits": [{
        **{k: h["_source"].get(k) for k in ("tracking_number", "status", "recipient_name",
                                            "recipient_address", "origin", "destination",
                                            "size", "created_at")},
        "score": h["_score"]} for h in hits]}


async def search_lockers(user: dict, q: str, city: str | None, skip: int, limit: int) -> dict:
    filters = []
    if user["role"] == "client":  # technical lockers are hidden from clients
        filters.append({"term": {"public": True}})
    if city and city.strip():
        filters.append({"match": {"city": {"query": city.strip(), "operator": "and"}}})
    q = q.strip()
    text = _text_clause(q, ["city^3", "address^2", "terminal_name"]) if q else None
    total, hits = await _run(elastic.LOCKERS, _query(filters, text), skip, limit)
    return {"total": total, "hits": [{
        "id": h["_id"], **{k: h["_source"].get(k) for k in ("city", "address", "public",
                                                            "terminal_name")},
        "score": h["_score"]} for h in hits]}


async def search_terminals(user: dict, q: str, type_: str | None, skip: int, limit: int) -> dict:
    filters = []
    if user["role"] == "client":  # sorting centres are internal
        type_ = "terminal"
    if type_:
        filters.append({"term": {"type": type_}})
    q = q.strip()
    text = _text_clause(q, ["name^3", "city^2", "address"]) if q else None
    total, hits = await _run(elastic.FACILITIES, _query(filters, text), skip, limit)
    return {"total": total, "hits": [{
        "id": h["_id"], **{k: h["_source"].get(k) for k in ("name", "city", "address", "type",
                                                            "status")},
        "score": h["_score"]} for h in hits]}
