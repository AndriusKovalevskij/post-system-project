from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

DispatchStatus = Literal["in_transit", "received"]
# pickup = terminal -> sorting centre, trunk = sorting centre -> sorting centre,
# delivery = sorting centre -> destination terminal
DispatchKind = Literal["pickup", "trunk", "delivery"]


class FacilityRef(BaseModel):
    id: str
    name: str
    type: str


class DispatchCreate(BaseModel):
    from_facility_id: str
    to_facility_id: str
    tracking_numbers: list[str] = Field(min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=300)


class DispatchOut(BaseModel):
    id: str
    kind: DispatchKind
    status: DispatchStatus
    from_facility: FacilityRef
    to_facility: FacilityRef
    tracking_numbers: list[str]
    rerouted: list[str] = []  # parcels whose route was re-planned while loading this batch
    note: str | None = None
    created_by: str
    created_at: datetime
    received_by: str | None = None
    received_at: datetime | None = None


class ReceivedParcel(BaseModel):
    tracking_number: str
    status: str
    next_stop: FacilityRef | None = None  # set when received at a sorting centre
    rerouted: bool = False
    note: str | None = None


class ReceiveOut(BaseModel):
    dispatch: DispatchOut
    parcels: list[ReceivedParcel]


class WaitingGroup(BaseModel):
    next_stop: FacilityRef
    next_stop_open: bool  # false = the parcels will be re-planned when dispatched
    count: int
    tracking_numbers: list[str]


class WaitingOut(BaseModel):
    facility: FacilityRef
    total: int
    groups: list[WaitingGroup]


class SortingEventOut(BaseModel):
    id: str
    tracking_number: str
    facility: FacilityRef
    dispatch_id: str
    sorter_id: str
    next_stop: FacilityRef | None = None  # None = no route found, parcel is held
    rerouted: bool
    at: datetime
