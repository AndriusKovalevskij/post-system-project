from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

FacilityType = Literal["terminal", "sorting_center"]


class FacilityCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    city: str = Field(min_length=2, max_length=60)
    address: str = Field(min_length=2, max_length=120)
    type: FacilityType = "terminal"
    processing_minutes: int | None = Field(
        default=None, ge=0, le=600,
        description="Sorting time. Default: 60 for sorting centres, 0 for terminals",
    )


class FacilityOut(BaseModel):
    id: str
    name: str
    city: str
    address: str
    type: FacilityType
    status: Literal["open", "closed"]
    processing_minutes: int


class RouteCreate(BaseModel):
    from_id: str
    to_id: str
    distance_km: float = Field(gt=0)
    travel_minutes: int = Field(gt=0)


class RouteOut(RouteCreate):
    kind: Literal["local", "trunk"]


class PathOut(BaseModel):
    path: list[FacilityOut]
    total_km: float
    total_minutes: int  # travel time + sorting time at every transit sorting centre
    eta: datetime
    cached: bool


class GraphOut(BaseModel):
    nodes: list[FacilityOut]
    edges: list[RouteOut]


class LockerCreate(BaseModel):
    terminal_id: str
    city: str = Field(min_length=2, max_length=60)
    address: str = Field(min_length=2, max_length=120)
    public: bool = True  # False = technical locker, hidden from clients
    compartments: dict[Literal["S", "M", "L"], int] = Field(
        default={"S": 10, "M": 5, "L": 2},
        description="How many compartments of each size",
    )


class Compartment(BaseModel):
    number: int
    size: Literal["S", "M", "L"]


class LockerOut(BaseModel):
    id: str
    terminal_id: str
    city: str
    address: str
    public: bool
    compartments: list[Compartment]
    created_at: datetime


def locker_out(doc: dict) -> LockerOut:
    return LockerOut(
        id=str(doc["_id"]),
        terminal_id=doc["terminal_id"],
        city=doc["city"],
        address=doc["address"],
        public=doc["public"],
        compartments=doc["compartments"],
        created_at=doc["created_at"],
    )