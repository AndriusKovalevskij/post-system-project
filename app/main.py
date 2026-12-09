from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.db import mongo, neo4j_db, redis_db, elastic
from app.services.bootstrap import ensure_admin
from app.routers import (auth, users, network, lockers, parcels, logistics, reservations,
                         search, claims, reports)
from app.services import search as search_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    await mongo.connect()
    await neo4j_db.connect()
    await redis_db.connect()
    await elastic.connect()
    await search_service.backfill_if_empty()  # Step 7: fill empty search indexes
    await ensure_admin()
    yield
    await elastic.close()
    await redis_db.close()
    await neo4j_db.close()
    await mongo.close()


app = FastAPI(title="Post System API", version="0.9.0", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(network.router)
app.include_router(lockers.router)
app.include_router(parcels.router)
app.include_router(logistics.router)
app.include_router(reservations.router)
app.include_router(search.router)
app.include_router(claims.router)
app.include_router(reports.router)

@app.get("/health", tags=["system"])
async def health():
    status = {}
    try:
        await mongo.client.admin.command("ping")
        status["mongo"] = "ok"
    except Exception as e:
        status["mongo"] = f"error: {e}"
    try:
        await neo4j_db.get_driver().verify_connectivity()
        status["neo4j"] = "ok"
    except Exception as e:
        status["neo4j"] = f"error: {e}"
    try:
        await redis_db.get_redis().ping()
        status["redis"] = "ok"
    except Exception as e:
        status["redis"] = f"error: {e}"
    try:
        await elastic.get_es().info()
        status["elasticsearch"] = "ok"
    except Exception as e:
        status["elasticsearch"] = f"error: {e}"
    return status