import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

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


# Windows can map .js to text/plain, which browsers refuse for modules
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Post System API", version="1.0.0", lifespan=lifespan)
# The web UI is served by this same server (http://localhost:8000/), so it needs no CORS.
# This is only for opening a copy of the UI from another local port during development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://localhost:5500",
                   "http://127.0.0.1:5500"],
    allow_methods=["*"], allow_headers=["*"],
)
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

@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/ui/")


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


# Step 10: the web interface (plain HTML, CSS and JavaScript, no build step)
if FRONTEND.is_dir():
    app.mount("/ui", StaticFiles(directory=FRONTEND, html=True), name="ui")
