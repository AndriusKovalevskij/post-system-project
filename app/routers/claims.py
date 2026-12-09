from fastapi import APIRouter, Depends, HTTPException, Query

from app.db.mongo import get_db
from app.deps import rate_limit, require_roles
from app.models.claim import ClaimCreate, ClaimDecision, ClaimNoteCreate, ClaimOut, ClaimStatus, ClaimType
from app.models.user import Role
from app.services import claims, parcels

router = APIRouter(prefix="/claims", tags=["claims"])

any_claim_user = require_roles(Role.client, Role.courier, Role.operator, Role.admin)


@router.post("", response_model=ClaimOut, status_code=201,
             dependencies=[Depends(rate_limit(20, 60))])
async def create_claim(data: ClaimCreate, user: dict = Depends(require_roles(Role.client))):
    """A client (the sender or the recipient) files a claim: late, damaged or lost."""
    parcel = await parcels.find_parcel(data.tracking_number)
    if not parcels.is_party(parcel, user):
        raise HTTPException(404, "Parcel not found")
    doc = await claims.create_claim(user, parcel, data.type, data.description)
    return claims.present(doc, user)


@router.get("", response_model=list[ClaimOut])
async def list_claims(
    status: ClaimStatus | None = None,
    type: ClaimType | None = None,
    tracking_number: str | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    user: dict = Depends(any_claim_user),
):
    """Clients see their own claims, couriers the claims about parcels they handled,
    operators and admins all of them."""
    query = await claims.build_query(user, status, type, tracking_number)
    if query is None:
        return []
    cursor = get_db().claims.find(query).sort("created_at", -1).skip(skip).limit(limit)
    return [claims.present(d, user) async for d in cursor]


@router.get("/{claim_id}", response_model=ClaimOut)
async def get_claim(claim_id: str, user: dict = Depends(any_claim_user)):
    return claims.present(await claims.get_claim(claim_id, user), user)


@router.post("/{claim_id}/notes", response_model=ClaimOut, status_code=201)
async def add_note(claim_id: str, data: ClaimNoteCreate,
                   user: dict = Depends(require_roles(Role.courier, Role.operator, Role.admin))):
    """A courier explains what happened to the parcel. Operators may add notes too."""
    claim = await claims.get_claim(claim_id, user)
    return claims.present(await claims.add_note(claim, user, data.text), user)


@router.patch("/{claim_id}/status", response_model=ClaimOut)
async def decide(claim_id: str, data: ClaimDecision,
                 user: dict = Depends(require_roles(Role.operator, Role.admin))):
    """Operator: submitted -> confirmed | rejected, confirmed -> resolved."""
    claim = await claims.get_claim(claim_id, user)
    updated = await claims.decide(claim, user, data.status, data.note, data.compensation_eur)
    return claims.present(updated, user)
