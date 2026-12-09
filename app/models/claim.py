from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ClaimType = Literal["late", "damaged", "lost"]
# submitted = waiting for an operator
# confirmed = the operator accepts the claim as justified
# rejected  = the operator turned it down (final, a reason is required)
# resolved  = compensated / closed (final)
ClaimStatus = Literal["submitted", "confirmed", "rejected", "resolved"]
DecisionStatus = Literal["confirmed", "rejected", "resolved"]


class ClaimCreate(BaseModel):
    tracking_number: str = Field(min_length=4, max_length=20)
    type: ClaimType
    description: str = Field(min_length=10, max_length=1000)


class ClaimDecision(BaseModel):
    status: DecisionStatus
    note: str | None = Field(default=None, max_length=500)  # required when rejecting
    compensation_eur: float | None = Field(default=None, ge=0, le=1000)


class ClaimNoteCreate(BaseModel):
    text: str = Field(min_length=3, max_length=500)


class ParcelSnapshot(BaseModel):
    """Facts about the parcel at the moment the claim was filed (the parcel keeps changing)."""
    status: str
    eta: datetime
    price: float
    currency: str
    delivered_at: datetime | None = None


class ClaimHistoryEntry(BaseModel):
    status: ClaimStatus
    at: datetime
    by_role: str
    by: str | None = None  # staff id, hidden from clients
    note: str | None = None


class ClaimNote(BaseModel):
    at: datetime
    by_role: str
    by: str | None = None  # hidden from clients
    text: str


class ClaimOut(BaseModel):
    id: str
    tracking_number: str
    type: ClaimType
    description: str
    status: ClaimStatus
    user_id: str
    claimant_name: str
    parcel: ParcelSnapshot
    compensation_eur: float | None = None
    history: list[ClaimHistoryEntry]
    notes: list[ClaimNote]
    created_at: datetime
    updated_at: datetime
