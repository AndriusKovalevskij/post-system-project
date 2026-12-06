import uuid

from app.db.neo4j_db import get_driver

F = "f {.id, .name, .city, .address, .type, .status, .processing_minutes} AS facility"


async def create_facility(name: str, city: str, address: str, type_: str,
                          processing_minutes: int | None) -> dict:
    if processing_minutes is None:
        processing_minutes = 60 if type_ == "sorting_center" else 0
    async with get_driver().session() as s:
        res = await s.run(
            "CREATE (f:Facility {id: $id, name: $name, city: $city, address: $address, "
            "type: $type, status: 'open', processing_minutes: $pm}) RETURN " + F,
            id=uuid.uuid4().hex, name=name, city=city, address=address,
            type=type_, pm=processing_minutes,
        )
        rec = await res.single()
    return rec["facility"]


async def get_facility(facility_id: str) -> dict | None:
    async with get_driver().session() as s:
        res = await s.run("MATCH (f:Facility {id: $id}) RETURN " + F, id=facility_id)
        rec = await res.single()
    return rec["facility"] if rec else None


async def list_facilities(city: str | None = None, type_: str | None = None,
                          status: str | None = None) -> list[dict]:
    async with get_driver().session() as s:
        res = await s.run(
            "MATCH (f:Facility) "
            "WHERE ($city IS NULL OR toLower(f.city) = toLower($city)) "
            "AND ($type IS NULL OR f.type = $type) "
            "AND ($status IS NULL OR f.status = $status) "
            "RETURN " + F + " ORDER BY f.city, f.type, f.name",
            city=city, type=type_, status=status,
        )
        return [r["facility"] async for r in res]


async def set_status(facility_id: str, status: str) -> dict | None:
    async with get_driver().session() as s:
        res = await s.run(
            "MATCH (f:Facility {id: $id}) SET f.status = $status RETURN " + F,
            id=facility_id, status=status,
        )
        rec = await res.single()
    return rec["facility"] if rec else None


async def other_neighbours(facility_id: str, except_id: str) -> int:
    """How many connections a facility has to nodes other than `except_id`."""
    async with get_driver().session() as s:
        res = await s.run(
            "MATCH (f:Facility {id: $id})-[:ROUTE]-(o:Facility) "
            "WHERE o.id <> $other RETURN count(o) AS n",
            id=facility_id, other=except_id,
        )
        rec = await res.single()
    return rec["n"]


async def create_route(a: str, b: str, km: float, minutes: int, kind: str) -> None:
    # One ROUTE relationship per pair. MERGE updates it if it already exists.
    async with get_driver().session() as s:
        await s.run(
            "MATCH (a:Facility {id: $a}), (b:Facility {id: $b}) "
            "MERGE (a)-[r:ROUTE]-(b) "
            "SET r.distance_km = $km, r.travel_minutes = $mins, r.kind = $kind",
            a=a, b=b, km=km, mins=minutes, kind=kind,
        )


async def delete_route(a: str, b: str) -> int:
    async with get_driver().session() as s:
        res = await s.run(
            "MATCH (:Facility {id: $a})-[r:ROUTE]-(:Facility {id: $b}) "
            "DELETE r RETURN count(r) AS n",
            a=a, b=b,
        )
        rec = await res.single()
    return rec["n"]


async def graph() -> dict:
    async with get_driver().session() as s:
        res = await s.run("MATCH (f:Facility) RETURN " + F)
        nodes = [r["facility"] async for r in res]
        res = await s.run(
            "MATCH (a:Facility)-[r:ROUTE]->(b:Facility) "
            "RETURN a.id AS from_id, b.id AS to_id, r.distance_km AS distance_km, "
            "r.travel_minutes AS travel_minutes, r.kind AS kind"
        )
        edges = [dict(r) async for r in res]
    return {"nodes": nodes, "edges": edges}


async def fastest_path(from_id: str, to_id: str) -> dict | None:
    """
    Fastest path by total time = travel time + processing time of every transit node.
    Rules: every node must be open, and only sorting centres may be transit nodes
    (nodes(p)[1..-1] = everything between start and end).
    """
    if from_id == to_id:
        f = await get_facility(from_id)
        return {"path": [f], "total_km": 0.0, "total_minutes": 0}

    async with get_driver().session() as s:
        res = await s.run(
            "MATCH (a:Facility {id: $a}), (b:Facility {id: $b}) "
            "MATCH p = (a)-[:ROUTE*1..8]-(b) "
            "WHERE all(n IN nodes(p) WHERE n.status = 'open') "
            "  AND all(n IN nodes(p)[1..-1] WHERE n.type = 'sorting_center') "
            "WITH p, "
            "  reduce(m = 0, r IN relationships(p) | m + r.travel_minutes) "
            "  + reduce(m = 0, n IN nodes(p)[1..-1] | m + n.processing_minutes) AS minutes, "
            "  reduce(k = 0.0, r IN relationships(p) | k + r.distance_km) AS km "
            "ORDER BY minutes ASC LIMIT 1 "
            "RETURN [n IN nodes(p) | n {.id, .name, .city, .address, .type, .status, "
            "  .processing_minutes}] AS path, minutes, km",
            a=from_id, b=to_id,
        )
        rec = await res.single()
    if not rec:
        return None
    return {"path": rec["path"], "total_km": round(rec["km"], 1),
            "total_minutes": rec["minutes"]}