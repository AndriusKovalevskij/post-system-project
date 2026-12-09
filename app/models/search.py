from datetime import datetime

from pydantic import BaseModel


class ParcelHit(BaseModel):
    tracking_number: str
    status: str
    recipient_name: str
    recipient_address: str
    origin: str
    destination: str
    size: str
    created_at: datetime | None = None
    score: float | None = None


class LockerHit(BaseModel):
    id: str
    city: str
    address: str
    public: bool
    terminal_name: str | None = None
    score: float | None = None


class FacilityHit(BaseModel):
    id: str
    name: str
    city: str
    address: str
    type: str
    status: str
    score: float | None = None


class ParcelResults(BaseModel):
    total: int
    hits: list[ParcelHit]


class LockerResults(BaseModel):
    total: int
    hits: list[LockerHit]


class FacilityResults(BaseModel):
    total: int
    hits: list[FacilityHit]


class AllResults(BaseModel):
    parcels: ParcelResults
    lockers: LockerResults
    terminals: FacilityResults
