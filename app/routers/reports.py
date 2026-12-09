from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import require_roles
from app.models.report import ReportOut
from app.models.user import Role
from app.services import reports

router = APIRouter(prefix="/reports", tags=["reports"],
                   dependencies=[Depends(require_roles(Role.operator, Role.admin))])

Period = Literal["day", "week", "month"]


class Range:
    """Shared query parameters: optional date range (inclusive) and a cache bypass."""

    def __init__(self,
                 date_from: date | None = Query(None, description="First day, e.g. 2026-12-01"),
                 date_to: date | None = Query(None, description="Last day (included)"),
                 refresh: bool = Query(False, description="Skip the Redis cache and recompute")):
        if date_from and date_to and date_from > date_to:
            raise HTTPException(422, "date_from must not be after date_to")
        self.date_from, self.date_to, self.refresh = date_from, date_to, refresh

    def params(self, **extra) -> dict:
        return {"date_from": self.date_from, "date_to": self.date_to, **extra}


@router.get("/registrations", response_model=ReportOut)
async def registrations(period: Period = "day", r: Range = Depends()):
    """Clients who registered per day, week or month."""
    return await reports.cached(
        "registrations", r.params(period=period),
        lambda: reports.registrations(period, r.date_from, r.date_to), r.refresh)


@router.get("/parcels-created", response_model=ReportOut)
async def parcels_created(period: Period = "day", r: Range = Depends()):
    """Parcels created per day, week or month (with the total price)."""
    return await reports.cached(
        "parcels-created", r.params(period=period),
        lambda: reports.parcels_created(period, r.date_from, r.date_to), r.refresh)


@router.get("/parcels-per-client", response_model=ReportOut)
async def parcels_per_client(r: Range = Depends()):
    """Average number of parcels per client, and how many clients sent 0, 1, 2... parcels."""
    return await reports.cached(
        "parcels-per-client", r.params(),
        lambda: reports.parcels_per_client(r.date_from, r.date_to), r.refresh)


@router.get("/delivery-time", response_model=ReportOut)
async def delivery_time(group_by: Literal["overall", "route", "size"] = "overall",
                        r: Range = Depends()):
    """Average delivery time in hours, overall, per route or per parcel size."""
    return await reports.cached(
        "delivery-time", r.params(group_by=group_by),
        lambda: reports.delivery_time(group_by, r.date_from, r.date_to), r.refresh)


@router.get("/late-parcels", response_model=ReportOut)
async def late_parcels(group_by: Literal["overall", "terminal"] = "overall",
                       r: Range = Depends()):
    """Share of parcels delivered after their ETA, overall or per destination terminal."""
    return await reports.cached(
        "late-parcels", r.params(group_by=group_by),
        lambda: reports.late_parcels(group_by, r.date_from, r.date_to), r.refresh)


@router.get("/busiest", response_model=ReportOut)
async def busiest(top: int = Query(5, ge=1, le=50), r: Range = Depends()):
    """The busiest terminals, sorting centres and lockers."""
    return await reports.cached(
        "busiest", r.params(top=top),
        lambda: reports.busiest(top, r.date_from, r.date_to), r.refresh)


@router.get("/tracking-views", response_model=ReportOut)
async def tracking_views(period: Period = "day",
                         by: Literal["age_group", "profile"] = "age_group",
                         r: Range = Depends()):
    """Tracking views per period, by viewer age group or by whether the viewer mostly sends or
    receives parcels."""
    return await reports.cached(
        "tracking-views", r.params(period=period, by=by),
        lambda: reports.tracking_views(period, by, r.date_from, r.date_to), r.refresh)


@router.get("/activity", response_model=ReportOut)
async def activity(period: Period = "day", r: Range = Depends()):
    """All logged events (logins, registrations, parcels, status changes, tracking views,
    reservations, claims...) counted per period and type."""
    return await reports.cached(
        "activity", r.params(period=period),
        lambda: reports.activity(period, r.date_from, r.date_to), r.refresh)
