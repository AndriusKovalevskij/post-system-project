from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.parcel import Size

# active    = compartment is held for the parcel, parcel not inside yet
# occupied  = the parcel is inside the compartment
# released  = parcel picked up / delivered / returned, compartment is free again
# cancelled = the sender cancelled the reservation
# expired   = nobody used it in time, another parcel took the compartment
ReservationStatus = Literal["active", "occupied", "released", "cancelled", "expired"]


class ReservationCreate(BaseModel):
    locker_id: str | None = None  # default: the locker already chosen for the parcel
    compartment: int | None = Field(default=None, ge=1)  # default: first free one of the right size


class LockerRef(BaseModel):
    id: str
    city: str
    address: str


class ReservationOut(BaseModel):
    id: str
    tracking_number: str
    locker: LockerRef
    compartment: int
    size: Size
    status: ReservationStatus
    created_at: datetime
    expires_at: datetime
    released_at: datetime | None = None


class CompartmentState(BaseModel):
    number: int
    size: Size
    state: Literal["free", "reserved", "occupied"]
    tracking_number: str | None = None  # shown to staff only


class AvailabilityOut(BaseModel):
    locker: LockerRef
    public: bool
    free: dict[str, int]  # free compartments per size
    compartments: list[CompartmentState]
