from fastapi import APIRouter, Depends, Query

from app.deps import get_current_user
from app.models.parcel import ParcelStatus
from app.models.search import AllResults, FacilityResults, LockerResults, ParcelResults
from app.services import search

router = APIRouter(prefix="/search", tags=["search"])
QText = Query("", max_length=100, description="Words to look for; typos and missing "
                                              "Lithuanian letters are fine")


@router.get("/parcels", response_model=ParcelResults)
async def search_parcels(q: str = QText, status: ParcelStatus | None = None,
                         skip: int = Query(0, ge=0, le=1000), limit: int = Query(10, ge=1, le=50),
                         user: dict = Depends(get_current_user)):
    """Find parcels by tracking number, recipient name or phone, or address.
    Clients get only their own parcels (sent or addressed to their phone); staff get all."""
    return await search.search_parcels(user, q, status.value if status else None, skip, limit)


@router.get("/lockers", response_model=LockerResults)
async def search_lockers(q: str = QText, city: str | None = Query(None, max_length=60),
                         skip: int = Query(0, ge=0, le=1000), limit: int = Query(10, ge=1, le=50),
                         user: dict = Depends(get_current_user)):
    """Find parcel lockers by city or address. Clients see public lockers only."""
    return await search.search_lockers(user, q, city, skip, limit)


@router.get("/terminals", response_model=FacilityResults)
async def search_terminals(q: str = QText, type: str | None = Query(None, pattern="^(terminal|sorting_center)$"),
                           skip: int = Query(0, ge=0, le=1000), limit: int = Query(10, ge=1, le=50),
                           user: dict = Depends(get_current_user)):
    """Find terminals by name or city. Clients see terminals only; staff may also ask
    for sorting centres (type=sorting_center)."""
    return await search.search_terminals(user, q, type, skip, limit)


@router.get("", response_model=AllResults)
async def search_everything(q: str = QText, user: dict = Depends(get_current_user)):
    """One box for everything: the best 5 parcels, lockers and terminals."""
    return {
        "parcels": await search.search_parcels(user, q, None, 0, 5),
        "lockers": await search.search_lockers(user, q, None, 0, 5),
        "terminals": await search.search_terminals(user, q, None, 0, 5),
    }
