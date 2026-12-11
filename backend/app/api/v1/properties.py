"""
Properties/locations endpoints.

Section 6: Admin has full society access.
Section 7: Sub-admin is scope-restricted. Creating Wings/Rows/Flats is NOT
done here at all any more (2026-12-11, user-requested): property mapping is
Platform Owner only, through /societies/{id}/... (society_service). Read
access is open to Admin/Sub-admin/Resident/Manager since
none of those roles' read scope is explicitly restricted for this
catalog-like data (house_number/floor/type only — no financial or
personal data), the same "visible to every Resident in the society"
pattern already used for GET /notices and GET /amenities. Sub-admin scope
enforcement proper — filtering to their assigned wing/row — applies to the
resident/payment/complaint endpoints in later modules, not to this general
property directory. GET /properties is also how a Resident's own dashboard
resolves house_number/floor labels for the properties they're linked to
(see frontend hooks/useActiveProperty.ts) — Resident must stay on this
list. Manager needs it to pick which property to view maintenance dues
for (GET /payments/maintenance-dues/by-property/{id}) on their Dues page —
their finance visibility is otherwise limited to exactly that endpoint,
never the society's account-entries/balance ledger.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, require_role
from app.models.enums import Role
from app.schemas.property import (
    PropertyDeleteDecisionIn,
    PropertyDeleteRequestOut,
    PropertyOut,
    PropertyStatusUpdateIn,
    SocietyLocationOut,
)
from app.services import property_delete_service, property_service

router = APIRouter(prefix="/properties", tags=["properties"])


@router.get("/locations", response_model=list[SocietyLocationOut])
async def list_locations(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[
        CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.RESIDENT, Role.MANAGER))
    ],
) -> list[SocietyLocationOut]:
    """Widened alongside GET /properties (same catalog-data reasoning in
    this file's docstring) — the Structure Overview diagram needs Wing/Row
    names to group a Resident's or Manager's own society's properties by."""
    locations = await property_service.list_locations(db, current.society_id)
    return [SocietyLocationOut.model_validate(loc) for loc in locations]


@router.get("", response_model=list[PropertyOut])
async def list_properties(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[
        CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.RESIDENT, Role.MANAGER))
    ],
) -> list[PropertyOut]:
    properties = await property_service.list_properties(db, current.society_id)
    return [property_service.property_out(p, occupied) for p, occupied in properties]


@router.patch("/{property_id}/status", response_model=PropertyOut)
async def update_property_status(
    property_id: uuid.UUID,
    body: PropertyStatusUpdateIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> PropertyOut:
    """Audit fix: there was no way to mark a property INACTIVE at all,
    despite the model supporting it and resident_owns_or_rents_property()
    (scope_service) checking it on every Resident-facing action."""
    prop = await property_service.update_property_status(
        db, current.society_id, property_id, body.status.value
    )
    return PropertyOut.model_validate(prop)


@router.get("/delete-requests/pending", response_model=list[PropertyDeleteRequestOut])
async def list_pending_property_delete_requests_for_admin(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> list[PropertyDeleteRequestOut]:
    """Platform-Owner-initiated Bungalow house/floor deletions awaiting
    this Admin's sign-off — see PropertyDeleteRequest's own docstring."""
    reqs = await property_delete_service.list_pending_for_admin(db, current.society_id)
    return [PropertyDeleteRequestOut.model_validate(r) for r in reqs]


@router.post("/delete-requests/{request_id}/decision", response_model=PropertyDeleteRequestOut)
async def decide_property_delete_request_as_admin(
    request_id: uuid.UUID,
    body: PropertyDeleteDecisionIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> PropertyDeleteRequestOut:
    req = await property_delete_service.decide_property_deletion_as_admin(
        db, current.society_id, current.user_id, request_id, body.approve, body.decision_reason
    )
    return PropertyDeleteRequestOut.model_validate(req)


@router.get("/delete-requests/pending/mine", response_model=list[PropertyDeleteRequestOut])
async def list_pending_property_delete_requests_for_sub_admin(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SUB_ADMIN))],
) -> list[PropertyDeleteRequestOut]:
    """Scoped to just this Sub-admin's own assigned Row(s) — see
    PropertyDeleteRequest.sub_admin_id."""
    reqs = await property_delete_service.list_pending_for_sub_admin(db, current.user_id)
    return [PropertyDeleteRequestOut.model_validate(r) for r in reqs]


@router.post("/delete-requests/{request_id}/decision/mine", response_model=PropertyDeleteRequestOut)
async def decide_property_delete_request_as_sub_admin(
    request_id: uuid.UUID,
    body: PropertyDeleteDecisionIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SUB_ADMIN))],
) -> PropertyDeleteRequestOut:
    req = await property_delete_service.decide_property_deletion_as_sub_admin(
        db, current.society_id, current.user_id, request_id, body.approve, body.decision_reason
    )
    return PropertyDeleteRequestOut.model_validate(req)
