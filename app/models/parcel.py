from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class ParcelStatus(str, Enum):
    created = "created"
    accepted = "accepted"
    in_transit = "in_transit"
    at_sorting_center = "at_sorting_center"
    arrived_at_terminal = "arrived_at_terminal"
    out_for_delivery = "out_for_delivery"
    in_locker = "in_locker"
    delivered = "delivered"
    returned = "returned"


Size = Literal["S", "M", "L"]
# anyone = everyone who has the number, sender_recipient = only these two,
# sender_only = nobody else (not even the recipient)
Visibility = Literal["anyone", "sender_recipient", "sender_only"]


class Recipient(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^\+?[0-9 ]{6,20}$")
    address: str = Field(min_length=2, max_length=200)


class ParcelCreate(BaseModel):
    recipient: Recipient
    size: Size
    weight_kg: float = Field(gt=0, le=30)
    origin_terminal_id: str
    destination_terminal_id: str
    locker_id: str | None = None  # optional: deliver to a locker at the destination terminal
    visibility: Visibility = "sender_recipient"


class StatusChange(BaseModel):
    status: ParcelStatus
    facility_id: str | None = None
    note: str | None = Field(default=None, max_length=300)


class VisibilityChange(BaseModel):
    visibility: Visibility


class PathNode(BaseModel):
    id: str
    name: str
    city: str
    type: str


class RouteInfo(BaseModel):
    path: list[PathNode]
    total_km: float
    total_minutes: int


class HistoryEntry(BaseModel):
    status: ParcelStatus
    at: datetime
    facility_id: str | None = None
    facility_name: str | None = None
    by: str | None = None
    note: str | None = None


class ParcelOut(BaseModel):
    tracking_number: str
    sender_id: str
    recipient: Recipient
    size: Size
    weight_kg: float
    origin_terminal_id: str
    destination_terminal_id: str
    locker_id: str | None = None
    price: float
    currency: str
    route: RouteInfo
    eta: datetime
    status: ParcelStatus
    current_hop: int
    visibility: Visibility
    history: list[HistoryEntry]
    created_at: datetime
    updated_at: datetime
    delivered_at: datetime | None = None


class TrackingOut(BaseModel):
    tracking_number: str
    status: ParcelStatus
    current_location: str | None  # None = on the road
    origin: str
    destination: str
    eta: datetime
    history_visible: bool
    history: list[HistoryEntry] | None
    cached: bool