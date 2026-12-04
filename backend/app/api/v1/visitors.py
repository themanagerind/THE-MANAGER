"""Visitors endpoints — Section 18/21 (Guard data boundary)."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, require_role
from app.models.enums import Role, VisitorStatus
from app.schemas.pagination import Page, Pagination, pagination_params
from app.schemas.visitor import (
    GuardVisitorOut,
    VisitorOut,
    VisitorPreApproveIn,
    WalkInRequestIn,
    WalkInRequestOut,
    WalkInRespondIn,
    WalkInRespondViaTokenIn,
)
from app.services import visitor_service
from app.services.scope_service import subadmin_has_scope_over_property

router = APIRouter(prefix="/visitors", tags=["visitors"])


@router.get("", response_model=Page[VisitorOut])
async def list_all(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN))],
    pagination: Annotated[Pagination, Depends(pagination_params)],
) -> Page[VisitorOut]:
    """Admin/Sub-admin view of every visitor in the society — was missing
    entirely; only Resident's-own and Guard's restricted projection
    existed before this."""
    if current.active_role == Role.SUB_ADMIN:
        all_visitors = await visitor_service.list_all_visitors_for_society(db, current.society_id)
        scoped = [
            v for v in all_visitors
            if await subadmin_has_scope_over_property(db, current.user_id, v.property_id, current.society_id)
        ]
        total = len(scoped)
        visitors = scoped[pagination.skip : pagination.skip + pagination.limit]
    else:
        visitors, total = await visitor_service.list_visitors_for_society(
            db, current.society_id, pagination.skip, pagination.limit
        )
    return Page(items=[VisitorOut.model_validate(v) for v in visitors], total=total, skip=pagination.skip, limit=pagination.limit)


@router.post("", response_model=VisitorOut)
async def pre_approve(
    body: VisitorPreApproveIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT))],
) -> VisitorOut:
    visitor = await visitor_service.pre_approve(
        db, current.society_id, current.user_id, body.property_id, body.visitor_name,
        body.visitor_mobile, body.visit_date, body.purpose, body.approval_type,
    )
    return VisitorOut.model_validate(visitor)


@router.get("/mine", response_model=Page[VisitorOut])
async def my_visitors(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT))],
    pagination: Annotated[Pagination, Depends(pagination_params)],
) -> Page[VisitorOut]:
    visitors, total = await visitor_service.list_visitors_for_resident(
        db, current.society_id, current.user_id, pagination.skip, pagination.limit
    )
    return Page(items=[VisitorOut.model_validate(v) for v in visitors], total=total, skip=pagination.skip, limit=pagination.limit)


@router.patch("/{visitor_id}/status", response_model=VisitorOut)
async def resident_update_status(
    visitor_id: uuid.UUID,
    new_status: VisitorStatus,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT))],
) -> VisitorOut:
    visitor = await visitor_service.resident_update_status(
        db, current.society_id, current.user_id, visitor_id, new_status
    )
    return VisitorOut.model_validate(visitor)


@router.get("/guard-view", response_model=list[GuardVisitorOut])
async def guard_view(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
) -> list[GuardVisitorOut]:
    """Restricted projection only — Section 21 (no financial/resident data)."""
    rows = await visitor_service.list_visitors_for_guard(db, current.society_id)
    return [
        GuardVisitorOut(
            id=v.id, property_house_number=house_number, visitor_name=v.visitor_name,
            visitor_mobile=v.visitor_mobile, visit_date=v.visit_date, status=v.status,
            approval_type=v.approval_type, currently_inside=currently_inside,
        )
        for v, house_number, currently_inside in rows
    ]


@router.post("/{visitor_id}/entry", response_model=GuardVisitorOut)
async def guard_mark_entry(
    visitor_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
) -> GuardVisitorOut:
    visitor = await visitor_service.guard_mark_entry(db, current.society_id, visitor_id, current.user_id)
    currently_inside = await visitor_service.is_currently_inside(db, visitor.id)
    return GuardVisitorOut(
        id=visitor.id, property_house_number="", visitor_name=visitor.visitor_name,
        visitor_mobile=visitor.visitor_mobile, visit_date=visitor.visit_date, status=visitor.status,
        approval_type=visitor.approval_type, currently_inside=currently_inside,
    )


@router.post("/{visitor_id}/exit", response_model=GuardVisitorOut)
async def guard_mark_exit(
    visitor_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
) -> GuardVisitorOut:
    visitor = await visitor_service.guard_mark_exit(db, current.society_id, visitor_id, current.user_id)
    currently_inside = await visitor_service.is_currently_inside(db, visitor.id)
    return GuardVisitorOut(
        id=visitor.id, property_house_number="", visitor_name=visitor.visitor_name,
        visitor_mobile=visitor.visitor_mobile, visit_date=visitor.visit_date, status=visitor.status,
        approval_type=visitor.approval_type, currently_inside=currently_inside,
    )


@router.post("/walk-in", response_model=WalkInRequestOut)
async def guard_create_walk_in(
    body: WalkInRequestIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
) -> WalkInRequestOut:
    """User-requested "bell": Guard has a walk-in visitor with no prior
    pre-approval — every active Resident on that flat gets a repeated
    Allow/Deny push until one responds (visitor_service.spawn_walk_in_
    notification_loop) or it expires."""
    request, house_number, resident_ids = await visitor_service.create_walk_in_request(
        db, current.society_id, current.user_id, body.house_number, body.visitor_name
    )
    visitor_service.spawn_walk_in_notification_loop(request.id, resident_ids, request.visitor_name, house_number)
    return WalkInRequestOut(
        id=request.id, property_house_number=house_number, visitor_name=request.visitor_name,
        status=request.status, created_at=request.created_at,
    )


@router.get("/walk-in/{request_id}", response_model=WalkInRequestOut)
async def guard_poll_walk_in(
    request_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
) -> WalkInRequestOut:
    """Guard's gate dashboard polls this (no push to the Guard side —
    they already have the tab open) to find out if/when a Resident
    Allowed or Denied the walk-in."""
    request, house_number = await visitor_service.get_walk_in_request(db, current.society_id, request_id)
    return WalkInRequestOut(
        id=request.id, property_house_number=house_number, visitor_name=request.visitor_name,
        status=request.status, created_at=request.created_at,
    )


@router.post("/walk-in/{request_id}/respond")
async def resident_respond_to_walk_in(
    request_id: uuid.UUID,
    body: WalkInRespondIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT))],
) -> dict:
    """Logged-in path — used by the in-app notifications list/bell as a
    fallback if the Resident never saw (or already dismissed) the push."""
    await visitor_service.respond_to_walk_in_request(db, request_id, current.user_id, body.decision)
    return {"status": "ok"}


@router.post("/walk-in/{request_id}/respond-via-token")
async def resident_respond_to_walk_in_via_token(
    request_id: uuid.UUID,
    body: WalkInRespondViaTokenIn,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Deliberately NOT behind JWT auth (opposite of Section 21's usual
    data-boundary direction) — this is hit directly from a push
    notification's Allow/Deny action button, or the foreground alarm
    popup fed by the same push payload, neither of which has a logged-in
    session available. Authorization instead comes from `body.token`,
    the per-request-per-resident HMAC that only ever went out inside
    that Resident's own push payload (visitor_service.
    walk_in_response_token) — unguessable, and single-use since the
    request leaves PENDING on first successful response."""
    await visitor_service.respond_to_walk_in_request_via_token(
        db, request_id, body.resident_id, body.decision, body.token
    )
    return {"status": "ok"}
