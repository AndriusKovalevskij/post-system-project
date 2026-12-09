from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_current_user, require_roles
from app.models.parcel import ParcelOut
from app.models.reservation import (AvailabilityOut, ReservationCreate, ReservationOut)
from app.models.user import Role
from app.services import parcels, reservations

router = APIRouter(tags=["lockers"])


async def _own_parcel(tracking_number: str, user: dict) -> dict:
    """The sender, or an operator/admin acting for the sender. Everybody else gets 404."""
    parcel = await parcels.find_parcel(tracking_number)
    if user["role"] in ("operator", "admin") or parcel["sender_id"] == str(user["_id"]):
        return parcel
    raise HTTPException(404, "Parcel not found")


@router.post("/parcels/{tracking_number}/reservation", response_model=ReservationOut,
             status_code=201)
async def reserve(tracking_number: str, data: ReservationCreate | None = None,
                  user: dict = Depends(require_roles(Role.client, Role.operator, Role.admin))):
    """Hold one compartment for this parcel. Leave the body empty to take the first free one."""
    parcel = await _own_parcel(tracking_number, user)
    return await reservations.reserve(user, parcel, data or ReservationCreate())


@router.get("/parcels/{tracking_number}/reservation", response_model=ReservationOut)
async def get_reservation(tracking_number: str, user: dict = Depends(get_current_user)):
    """Sender, recipient and staff can see which compartment is held."""
    parcel = await parcels.find_parcel(tracking_number)
    if not parcels.is_party(parcel, user):
        raise HTTPException(404, "Parcel not found")
    return await reservations.current(parcel)


@router.delete("/parcels/{tracking_number}/reservation", response_model=ReservationOut)
async def cancel_reservation(tracking_number: str,
                             user: dict = Depends(require_roles(Role.client, Role.operator,
                                                                Role.admin))):
    parcel = await _own_parcel(tracking_number, user)
    return await reservations.cancel(user, parcel)


@router.post("/parcels/{tracking_number}/pickup", response_model=ParcelOut)
async def pickup(tracking_number: str, user: dict = Depends(require_roles(Role.client))):
    """The recipient takes the parcel out of the locker: status becomes delivered."""
    parcel = await parcels.find_parcel(tracking_number)
    if parcel["recipient"]["phone_normalized"] != parcels.phone_key(user["phone"]):
        raise HTTPException(404, "Parcel not found")
    if parcel["status"] != "in_locker":
        raise HTTPException(409, f"The parcel is not in a locker (status: {parcel['status']})")
    updated = await parcels.change_status(parcel, "delivered", str(user["_id"]), None,
                                          "Picked up from the locker")
    return parcels.present(updated, user)


@router.get("/lockers/{locker_id}/availability", response_model=AvailabilityOut)
async def availability(locker_id: str, user: dict = Depends(get_current_user)):
    """Which compartments of a locker are free, reserved or occupied."""
    locker = await reservations.get_locker(locker_id, user)
    return await reservations.availability(locker, user)
