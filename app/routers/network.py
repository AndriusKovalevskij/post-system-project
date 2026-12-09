import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException

from app.db.redis_db import get_redis
from app.deps import get_current_user, require_roles
from app.models.network import (FacilityCreate, FacilityOut, GraphOut, PathOut,
                                RouteCreate, RouteOut)
from app.models.user import Role
from app.services import network, search

router = APIRouter(tags=["network"])
manager = require_roles(Role.operator, Role.admin)
internal = require_roles(Role.operator, Role.admin, Role.courier, Role.sorter)


async def invalidate_route_cache():
    """Any change in the network makes cached routes wrong."""
    r = get_redis()
    keys = [k async for k in r.scan_iter("route:*")]
    if keys:
        await r.delete(*keys)


# ---------- facilities (terminals and sorting centres) ----------

@router.post("/facilities", response_model=FacilityOut, status_code=201)
async def create_facility(data: FacilityCreate, user: dict = Depends(manager)):
    f = await network.create_facility(data.name, data.city, data.address,
                                      data.type, data.processing_minutes)
    await search.index_facility(f)  # Step 7
    return f


@router.get("/facilities", response_model=list[FacilityOut])
async def list_facilities(city: str | None = None, type: str | None = None,
                          status: str | None = None,
                          user: dict = Depends(get_current_user)):
    if user["role"] == "client":
        type = "terminal"  # sorting centres are internal
    return await network.list_facilities(city, type, status)


@router.get("/facilities/{facility_id}", response_model=FacilityOut)
async def get_facility(facility_id: str, user: dict = Depends(get_current_user)):
    f = await network.get_facility(facility_id)
    if not f or (user["role"] == "client" and f["type"] != "terminal"):
        raise HTTPException(404, "Facility not found")
    return f


@router.patch("/facilities/{facility_id}/close", response_model=FacilityOut)
async def close_facility(facility_id: str, user: dict = Depends(manager)):
    f = await network.set_status(facility_id, "closed")
    if not f:
        raise HTTPException(404, "Facility not found")
    await invalidate_route_cache()
    await search.index_facility(f)  # Step 7
    return f


@router.patch("/facilities/{facility_id}/open", response_model=FacilityOut)
async def open_facility(facility_id: str, user: dict = Depends(manager)):
    f = await network.set_status(facility_id, "open")
    if not f:
        raise HTTPException(404, "Facility not found")
    await invalidate_route_cache()
    await search.index_facility(f)  # Step 7
    return f


# ---------- routes ----------

@router.post("/routes", response_model=RouteOut, status_code=201)
async def create_route(data: RouteCreate, user: dict = Depends(manager)):
    a = await network.get_facility(data.from_id)
    b = await network.get_facility(data.to_id)
    if not a or not b:
        raise HTTPException(404, "One of the facilities was not found")
    if a["id"] == b["id"]:
        raise HTTPException(422, "A route must connect two different facilities")
    if a["type"] == "terminal" and b["type"] == "terminal":
        raise HTTPException(422, "Terminals connect only through a sorting centre")

    if a["type"] == "sorting_center" and b["type"] == "sorting_center":
        kind = "trunk"
    else:
        kind = "local"
        terminal, centre = (a, b) if a["type"] == "terminal" else (b, a)
        # A terminal belongs to exactly one sorting centre
        if await network.other_neighbours(terminal["id"], centre["id"]) > 0:
            raise HTTPException(409, f"{terminal['name']} is already assigned to a sorting centre")

    await network.create_route(data.from_id, data.to_id, data.distance_km,
                               data.travel_minutes, kind)
    await invalidate_route_cache()
    return RouteOut(**data.model_dump(), kind=kind)


@router.delete("/routes", status_code=204)
async def delete_route(from_id: str, to_id: str, user: dict = Depends(manager)):
    if await network.delete_route(from_id, to_id) == 0:
        raise HTTPException(404, "Route not found")
    await invalidate_route_cache()


@router.get("/routes/fastest", response_model=PathOut)
async def fastest_route(from_id: str, to_id: str, user: dict = Depends(internal)):
    for fid in (from_id, to_id):
        f = await network.get_facility(fid)
        if not f:
            raise HTTPException(404, f"Facility {fid} not found")
        if f["status"] != "open":
            raise HTTPException(409, f"{f['name']} is closed")

    redis = get_redis()
    key = f"route:{from_id}:{to_id}"
    cached = await redis.get(key)
    if cached:
        data, from_cache = json.loads(cached), True
    else:
        data = await network.fastest_path(from_id, to_id)
        if not data:
            raise HTTPException(404, "No route between these facilities")
        await redis.setex(key, 300, json.dumps(data))  # cache for 5 minutes
        from_cache = False

    eta = datetime.now(timezone.utc) + timedelta(minutes=data["total_minutes"])
    return PathOut(**data, eta=eta, cached=from_cache)


@router.get("/network/graph", response_model=GraphOut)
async def network_graph(user: dict = Depends(internal)):
    return await network.graph()