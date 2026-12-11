"""Visitors endpoints — Section 18/21 (Guard data boundary)."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, require_role
from app.models.enums import Role, VisitorStatus, WalkInRequestStatus
from app.models.identity import PropertyResident
from app.schemas.pagination import Page, Pagination, pagination_params
from app.schemas.visitor import (
    FlatLookupOut,
    GuardFlatListOut,
    GuardFlatOut,
    GuardVisitorOut,
    VisitorLogOut,
    VisitorOut,
    VisitorPreApproveIn,
    WalkInRequestOut,
    WalkInRespondIn,
    WalkInRespondViaTokenIn,
)
from app.services import upload_service, visitor_service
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
        body.visitor_mobile, body.visit_date, body.purpose, body.idempotency_key, body.approval_type,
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
            visitor_mobile=v.visitor_mobile, visit_date=v.visit_date, created_at=v.created_at,
            status=v.status, approval_type=v.approval_type, currently_inside=currently_inside,
        )
        for v, house_number, currently_inside in rows
    ]


@router.post("/{visitor_id}/entry", response_model=GuardVisitorOut)
async def guard_mark_entry(
    visitor_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
    photo: Annotated[UploadFile | None, File()] = None,
    latitude: Annotated[float | None, Form()] = None,
    longitude: Annotated[float | None, Form()] = None,
) -> GuardVisitorOut:
    """User-requested: the Guard's live in-app camera photo + GPS fix at
    the moment of entry — both optional (e.g. permission denied, or a
    bad GPS fix) and never block marking entry; see visitor_service."""
    photo_key = await upload_service.save_visitor_photo(photo, current.user_id) if photo is not None else None
    visitor = await visitor_service.guard_mark_entry(
        db, current.society_id, visitor_id, current.user_id, photo_key, latitude, longitude
    )
    currently_inside = await visitor_service.is_currently_inside(db, visitor.id)
    return GuardVisitorOut(
        id=visitor.id, property_house_number="", visitor_name=visitor.visitor_name,
        visitor_mobile=visitor.visitor_mobile, visit_date=visitor.visit_date, created_at=visitor.created_at,
        status=visitor.status, approval_type=visitor.approval_type, currently_inside=currently_inside,
    )


@router.post("/{visitor_id}/exit", response_model=GuardVisitorOut)
async def guard_mark_exit(
    visitor_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
    latitude: Annotated[float | None, Form()] = None,
    longitude: Annotated[float | None, Form()] = None,
) -> GuardVisitorOut:
    visitor = await visitor_service.guard_mark_exit(
        db, current.society_id, visitor_id, current.user_id, latitude, longitude
    )
    currently_inside = await visitor_service.is_currently_inside(db, visitor.id)
    return GuardVisitorOut(
        id=visitor.id, property_house_number="", visitor_name=visitor.visitor_name,
        visitor_mobile=visitor.visitor_mobile, visit_date=visitor.visit_date, created_at=visitor.created_at,
        status=visitor.status, approval_type=visitor.approval_type, currently_inside=currently_inside,
    )


async def _authorize_visitor_access(db: AsyncSession, current: CurrentUser, visitor) -> None:
    if current.active_role in (Role.SECURITY_GUARD, Role.ADMIN):
        return
    if current.active_role == Role.SUB_ADMIN:
        if await subadmin_has_scope_over_property(db, current.user_id, visitor.property_id, current.society_id):
            return
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not in your scope")
    if current.active_role == Role.RESIDENT and visitor.resident_id == current.user_id:
        return
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Not authorized for this visitor")


@router.get("/{visitor_id}/logs", response_model=list[VisitorLogOut])
async def list_visitor_logs(
    visitor_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[
        CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.SECURITY_GUARD, Role.RESIDENT))
    ],
) -> list[VisitorLogOut]:
    """Every visit for one Visitor — lets the frontend show each visit's
    own photo/coordinates (an ALL_TIME visitor accumulates one log row
    per visit, not just one overall)."""
    visitor = await visitor_service.get_visitor(db, current.society_id, visitor_id)
    await _authorize_visitor_access(db, current, visitor)
    logs = await visitor_service.list_logs_for_visitor(db, current.society_id, visitor_id)
    return [
        VisitorLogOut(
            id=log.id, visitor_id=log.visitor_id, guard_id=log.guard_id,
            entry_at=log.entry_at, exit_at=log.exit_at, notes=log.notes,
            has_photo=log.photo_key is not None,
            entry_latitude=log.entry_latitude, entry_longitude=log.entry_longitude,
            exit_latitude=log.exit_latitude, exit_longitude=log.exit_longitude,
        )
        for log in logs
    ]


@router.get("/{visitor_id}/logs/{log_id}/photo")
async def get_visitor_log_photo(
    visitor_id: uuid.UUID,
    log_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[
        CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.SECURITY_GUARD, Role.RESIDENT))
    ],
) -> FileResponse:
    visitor = await visitor_service.get_visitor(db, current.society_id, visitor_id)
    await _authorize_visitor_access(db, current, visitor)
    logs = await visitor_service.list_logs_for_visitor(db, current.society_id, visitor_id)
    log = next((entry for entry in logs if entry.id == log_id), None)
    if log is None or log.photo_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No photo for this visit")
    path = upload_service.resolve_visitor_photo_path(log.photo_key)
    return FileResponse(path)


@router.get("/guard-flats", response_model=GuardFlatListOut)
async def guard_list_flats(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
) -> GuardFlatListOut:
    """User-requested: the walk-in form's flat/house-number field is a
    dropdown sourced from this instead of free-typed text, labeled by the
    society's own structure_type. Each flat's visitor rule comes back
    already computed, so selecting one shows the rule immediately."""
    structure_type, flats = await visitor_service.list_flats_for_guard(db, current.society_id)
    return GuardFlatListOut(
        structure_type=structure_type,
        flats=[
            GuardFlatOut(property_id=pid, house_number=house_number, requires_pre_approval_warning=warning)
            for pid, house_number, warning in flats
        ],
    )


@router.get("/flat-lookup", response_model=FlatLookupOut)
async def guard_flat_lookup(
    house_number: Annotated[str, Query(max_length=50)],
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
) -> FlatLookupOut:
    """User-requested: live check while the Guard types a flat number for
    a walk-in visitor — surfaces only a yes/no flag (Section 21 data
    boundary: no resident name/mobile/other PII) for whether that flat's
    Resident(s) have opted into "only pre-approved visitors". This is
    now the actual rule /walk-in enforces, not just a cosmetic warning:
    True means the Guard's submission will wait on the Resident's
    Allow/Deny push as before; False means it lets the visitor in
    immediately with no further wait."""
    prop, warning = await visitor_service.lookup_flat_for_guard(db, current.society_id, house_number)
    return FlatLookupOut(property_id=prop.id, house_number=prop.house_number, requires_pre_approval_warning=warning)


@router.post("/walk-in", response_model=WalkInRequestOut)
async def guard_create_walk_in(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
    house_number: Annotated[str, Form(max_length=50)],
    visitor_name: Annotated[str, Form(max_length=150)],
    visitor_mobile: Annotated[str | None, Form(max_length=15)] = None,
    photo: Annotated[UploadFile | None, File()] = None,
    latitude: Annotated[float | None, Form()] = None,
    longitude: Annotated[float | None, Form()] = None,
) -> WalkInRequestOut:
    """User-requested "bell": Guard has a walk-in visitor with no prior
    pre-approval. If the flat's Resident(s) require pre-approved visitors
    only, every active Resident on that flat gets a repeated Allow/Deny
    push until one responds (visitor_service.spawn_walk_in_notification_
    loop) or it expires — unchanged. Otherwise (the flat allows all
    visitors — the default) create_walk_in_request has already let the
    visitor in immediately, so there's nothing left to wait on. The
    Guard's live in-app camera photo + GPS fix (both optional) are
    captured here, since the Guard already has the visitor in front of
    them while filling this form."""
    photo_key = await upload_service.save_visitor_photo(photo, current.user_id) if photo is not None else None
    request, house_number, resident_ids = await visitor_service.create_walk_in_request(
        db, current.society_id, current.user_id, house_number, visitor_name,
        visitor_mobile=visitor_mobile, photo_key=photo_key, latitude=latitude, longitude=longitude,
    )
    if request.status == WalkInRequestStatus.PENDING:
        visitor_service.spawn_walk_in_notification_loop(request.id, resident_ids, request.visitor_name, house_number)
    return _walk_in_out(request, house_number)


def _walk_in_out(request, house_number: str) -> WalkInRequestOut:
    return WalkInRequestOut(
        id=request.id, property_house_number=house_number, visitor_name=request.visitor_name,
        visitor_mobile=request.visitor_mobile, status=request.status, created_at=request.created_at,
        has_photo=request.photo_key is not None, expires_at=visitor_service.walk_in_expires_at(request),
        resolved_at=request.resolved_at,
    )


# Both declared before GET /walk-in/{request_id} so the literal paths win.
@router.get("/walk-in/pending-for-me", response_model=list[WalkInRequestOut])
async def resident_pending_walk_ins(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT))],
) -> list[WalkInRequestOut]:
    """Walk-ins waiting at the gate for this Resident's flat(s) — shown on
    the Visitors page with Allow/Deny, so a missed push/bell still gets an
    answer."""
    rows = await visitor_service.list_pending_walk_ins_for_resident(db, current.society_id, current.user_id)
    return [_walk_in_out(r, house_number) for r, house_number in rows]


@router.get("/walk-in/history", response_model=Page[WalkInRequestOut])
async def guard_walk_in_history(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.SECURITY_GUARD))],
    pagination: Annotated[Pagination, Depends(pagination_params)],
) -> Page[WalkInRequestOut]:
    """Every walk-in at this gate, newest first, with its outcome
    (waiting / allowed / denied / no answer). Section 21: visitor details
    and flat number only — no resident data."""
    rows, total = await visitor_service.list_walk_ins_for_guard(
        db, current.society_id, pagination.skip, pagination.limit
    )
    return Page(
        items=[_walk_in_out(r, house_number) for r, house_number in rows],
        total=total, skip=pagination.skip, limit=pagination.limit,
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
    return _walk_in_out(request, house_number)


@router.get("/walk-in/{request_id}/photo")
async def get_walk_in_photo(
    request_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[
        CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.SECURITY_GUARD, Role.RESIDENT))
    ],
) -> FileResponse:
    request, _house_number = await visitor_service.get_walk_in_request(db, current.society_id, request_id)
    if current.active_role == Role.RESIDENT:
        is_linked = (
            await db.execute(
                select(PropertyResident.id).where(
                    PropertyResident.property_id == request.property_id,
                    PropertyResident.resident_id == current.user_id,
                    PropertyResident.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if is_linked is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not an active resident of this flat")
    elif current.active_role == Role.SUB_ADMIN:
        if not await subadmin_has_scope_over_property(db, current.user_id, request.property_id, current.society_id):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not in your scope")

    if request.photo_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No photo for this request")
    path = upload_service.resolve_visitor_photo_path(request.photo_key)
    return FileResponse(path)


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
