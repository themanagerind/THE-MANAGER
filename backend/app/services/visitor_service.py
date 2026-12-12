"""Visitor service — Section 18, transitions per Section 49.13."""
import asyncio
import hashlib
import hmac
import re
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.background import spawn_background
from app.core.config import get_settings
from app.core.db import AsyncSessionLocal
from app.core.rate_limit import enforce_rate_limit
from app.models.enums import (
    HouseType,
    NotificationType,
    VisitorApprovalType,
    VisitorStatus,
    WalkInRequestStatus,
)
from app.models.identity import Property, PropertyResident, Society
from app.models.notifications import ResidentNotification
from app.models.operations import Visitor, VisitorLog, VisitorWalkInRequest
from app.services import notification_service, push_service
from app.services.scope_service import resident_owns_or_rents_property

# Section 49.13 — allowed transitions.
_ALLOWED_TRANSITIONS: dict[VisitorStatus, set[VisitorStatus]] = {
    VisitorStatus.PRE_APPROVED: {VisitorStatus.EXPECTED, VisitorStatus.ENTERED, VisitorStatus.CANCELLED},
    VisitorStatus.EXPECTED: {VisitorStatus.ENTERED, VisitorStatus.CANCELLED},
    VisitorStatus.ENTERED: {VisitorStatus.EXITED},
    VisitorStatus.EXITED: set(),
    VisitorStatus.CANCELLED: set(),
}


async def pre_approve(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, property_id: uuid.UUID,
    visitor_name: str, visitor_mobile: str | None, visit_date, purpose: str | None,
    idempotency_key: uuid.UUID, approval_type: VisitorApprovalType = VisitorApprovalType.ONE_TIME,
) -> Visitor:
    # CRITICAL fix (audit round-8): a Resident could previously pre-approve
    # a visitor against ANY property in their society, not just their own.
    if not await resident_owns_or_rents_property(db, resident_id, property_id, society_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You are not an active Owner/Tenant of this property"
        )
    # User-requested: pre-approving a visitor for a day already gone by
    # used to be accepted.
    if visit_date < clock.today_ist():
        raise HTTPException(422, "That date has already passed — pick today or a later date")

    visitor = Visitor(
        society_id=society_id, property_id=property_id, resident_id=resident_id,
        visitor_name=visitor_name, visitor_mobile=visitor_mobile, visit_date=visit_date,
        status=VisitorStatus.PRE_APPROVED, purpose=purpose, approval_type=approval_type,
        idempotency_key=idempotency_key,
    )
    db.add(visitor)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Duplicate submission (idempotency key already used)"
        ) from exc
    await db.commit()
    await db.refresh(visitor)
    return visitor


async def get_visitor(db: AsyncSession, society_id: uuid.UUID, visitor_id: uuid.UUID) -> Visitor:
    visitor = (
        await db.execute(select(Visitor).where(Visitor.id == visitor_id, Visitor.society_id == society_id))
    ).scalar_one_or_none()
    if visitor is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Visitor not found in this society")
    return visitor


async def _transition(db: AsyncSession, visitor: Visitor, new_status: VisitorStatus) -> None:
    allowed = _ALLOWED_TRANSITIONS.get(visitor.status, set())
    if new_status not in allowed:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot transition visitor from {visitor.status.value} to {new_status.value}",
        )
    visitor.status = new_status


async def resident_update_status(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, visitor_id: uuid.UUID, new_status: VisitorStatus
) -> Visitor:
    """PRE_APPROVED/EXPECTED/CANCELLED are Resident actions (Section 49.13).
    HIGH fix (audit round-8): must also verify this visitor belongs to the
    calling Resident — previously any Resident in the society could modify
    any other Resident's visitor."""
    if new_status not in (VisitorStatus.EXPECTED, VisitorStatus.CANCELLED):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Residents can only set EXPECTED or CANCELLED")
    visitor = await get_visitor(db, society_id, visitor_id)
    if visitor.resident_id != resident_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This visitor was not pre-approved by you")
    await _transition(db, visitor, new_status)
    await db.commit()
    await db.refresh(visitor)
    return visitor


async def _open_log(db: AsyncSession, visitor_id: uuid.UUID) -> VisitorLog | None:
    """The VisitorLog row (if any) that's entered but not yet exited —
    for ONE_TIME this is at most the single log that ever exists; for
    ALL_TIME it's "are they inside right now", since a recurring visitor
    accumulates one log row per visit over time."""
    return (
        await db.execute(
            select(VisitorLog).where(VisitorLog.visitor_id == visitor_id, VisitorLog.exit_at.is_(None))
        )
    ).scalar_one_or_none()


async def is_currently_inside(db: AsyncSession, visitor_id: uuid.UUID) -> bool:
    return await _open_log(db, visitor_id) is not None


async def guard_mark_entry(
    db: AsyncSession, society_id: uuid.UUID, visitor_id: uuid.UUID, guard_id: uuid.UUID,
    photo_key: str | None = None, latitude: float | None = None, longitude: float | None = None,
) -> Visitor:
    visitor = await get_visitor(db, society_id, visitor_id)

    if visitor.approval_type == VisitorApprovalType.ALL_TIME:
        # User-requested: a recurring (all-time) visitor's approval isn't
        # consumed by a single visit — status stays PRE_APPROVED/EXPECTED
        # indefinitely (until the Resident cancels it); only PENDING ->
        # terminal (CANCELLED/EXITED-from-ONE_TIME) statuses block entry.
        if visitor.status not in (VisitorStatus.PRE_APPROVED, VisitorStatus.EXPECTED):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Cannot mark entry — visitor is {visitor.status.value}",
            )
        if await is_currently_inside(db, visitor.id):
            raise HTTPException(status.HTTP_409_CONFLICT, "Visitor is already marked as inside")
        db.add(
            VisitorLog(
                visitor_id=visitor.id, guard_id=guard_id, entry_at=datetime.now(timezone.utc),
                photo_key=photo_key, entry_latitude=latitude, entry_longitude=longitude,
            )
        )
    else:
        await _transition(db, visitor, VisitorStatus.ENTERED)
        db.add(
            VisitorLog(
                visitor_id=visitor.id, guard_id=guard_id, entry_at=datetime.now(timezone.utc),
                photo_key=photo_key, entry_latitude=latitude, entry_longitude=longitude,
            )
        )

    await notification_service.notify_visitor_entered(db, society_id, visitor.resident_id, visitor.visitor_name)
    await db.commit()
    await db.refresh(visitor)
    return visitor


async def guard_mark_exit(
    db: AsyncSession, society_id: uuid.UUID, visitor_id: uuid.UUID, guard_id: uuid.UUID,
    latitude: float | None = None, longitude: float | None = None,
) -> Visitor:
    visitor = await get_visitor(db, society_id, visitor_id)

    if visitor.approval_type == VisitorApprovalType.ALL_TIME:
        log = await _open_log(db, visitor.id)
        if log is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Visitor is not currently marked as inside")
        log.exit_at = datetime.now(timezone.utc)
        log.exit_latitude = latitude
        log.exit_longitude = longitude
    else:
        await _transition(db, visitor, VisitorStatus.EXITED)
        log = await _open_log(db, visitor.id)
        now = datetime.now(timezone.utc)
        if log is not None:
            log.exit_at = now
            log.exit_latitude = latitude
            log.exit_longitude = longitude
        else:
            db.add(
                VisitorLog(
                    visitor_id=visitor.id, guard_id=guard_id, exit_at=now,
                    exit_latitude=latitude, exit_longitude=longitude,
                )
            )

    await db.commit()
    await db.refresh(visitor)
    return visitor


async def list_visitors_for_resident(db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, skip: int = 0, limit: int = 20) -> tuple[list[Visitor], int]:
    from sqlalchemy import func
    total = (
        await db.execute(
            select(func.count()).select_from(Visitor)
            .where(Visitor.society_id == society_id, Visitor.resident_id == resident_id)
        )
    ).scalar_one()
    rows = (
        await db.execute(
            select(Visitor).where(Visitor.society_id == society_id, Visitor.resident_id == resident_id)
            .order_by(Visitor.visit_date.desc()).offset(skip).limit(limit)
        )
    ).scalars().all()
    return rows, total


async def list_visitors_for_society(
    db: AsyncSession, society_id: uuid.UUID, skip: int = 0, limit: int = 20
) -> tuple[list[Visitor], int]:
    """Admin/Sub-admin view — full VisitorOut (unlike the Guard's
    restricted projection above), paginated. Sub-admin scope filtering
    happens at the API layer, same pattern as payments/dues/residents."""
    from sqlalchemy import func

    total = (
        await db.execute(select(func.count()).select_from(Visitor).where(Visitor.society_id == society_id))
    ).scalar_one()
    rows = (
        await db.execute(
            select(Visitor).where(Visitor.society_id == society_id)
            .order_by(Visitor.visit_date.desc()).offset(skip).limit(limit)
        )
    ).scalars().all()
    return rows, total


async def list_all_visitors_for_society(db: AsyncSession, society_id: uuid.UUID) -> list[Visitor]:
    """Unpaginated — used when the caller (Sub-admin) needs to filter by
    scope before paginating, same reasoning as
    payment_service.list_all_payments_for_society."""
    return (
        await db.execute(
            select(Visitor).where(Visitor.society_id == society_id).order_by(Visitor.visit_date.desc())
        )
    ).scalars().all()


async def list_visitors_for_guard(db: AsyncSession, society_id: uuid.UUID) -> list[tuple[Visitor, str, bool]]:
    """Section 21 data boundary — returns (visitor, property_house_number,
    currently_inside) triples; the router projects this into
    GuardVisitorOut, never exposing resident/payment/wallet data.
    currently_inside is a batch lookup (one query for every open log in
    the society, not one query per visitor) — same N-items/1-extra-query
    shape as the Sub-admin scope-filtering pattern elsewhere."""
    rows = (
        await db.execute(
            select(Visitor, Property.house_number)
            .join(Property, Property.id == Visitor.property_id)
            .where(Visitor.society_id == society_id)
        )
    ).all()
    visitor_ids = [v.id for v, _ in rows]
    open_visitor_ids: set[uuid.UUID] = set()
    if visitor_ids:
        open_visitor_ids = set(
            (
                await db.execute(
                    select(VisitorLog.visitor_id).where(
                        VisitorLog.visitor_id.in_(visitor_ids), VisitorLog.exit_at.is_(None)
                    )
                )
            ).scalars().all()
        )
    return [(v, house_number, v.id in open_visitor_ids) for v, house_number in rows]


# --- Guard walk-in requests (user-requested "bell") ------------------------
# No Resident pre-approval exists yet — the Guard types the visitor's name
# and a flat number; every active Resident on that flat is pushed an
# Allow/Deny prompt, repeated every _WALK_IN_RESEND_INTERVAL_SECONDS until
# one of them responds or _WALK_IN_MAX_ATTEMPTS is reached (then EXPIRED).

_WALK_IN_RESEND_INTERVAL_SECONDS = 15
# User-requested: 75s was too short to reach the phone — ring for 3 minutes
# (13 pushes, 12 gaps of 15s) before the request EXPIRES.
_WALK_IN_MAX_ATTEMPTS = 13
_WALK_IN_TIMEOUT_SECONDS = 180
# The background loop normally expires a request itself; this grace period
# is how long past the deadline a read waits before expiring it lazily
# (covers a server restart that killed the loop, so nothing stays
# "waiting" forever).
_WALK_IN_EXPIRY_GRACE_SECONDS = 10


def walk_in_expires_at(request: VisitorWalkInRequest) -> datetime:
    return request.created_at + timedelta(seconds=_WALK_IN_TIMEOUT_SECONDS)


def _expire_if_stale(request: VisitorWalkInRequest, now: datetime | None = None) -> bool:
    """Marks a PENDING request EXPIRED once it is clearly past its deadline.
    Returns True when it changed (caller commits)."""
    if request.status != WalkInRequestStatus.PENDING:
        return False
    now = now or datetime.now(timezone.utc)
    if now <= walk_in_expires_at(request) + timedelta(seconds=_WALK_IN_EXPIRY_GRACE_SECONDS):
        return False
    request.status = WalkInRequestStatus.EXPIRED
    return True


async def _expire_stale_requests(db: AsyncSession, requests: list[VisitorWalkInRequest]) -> None:
    now = datetime.now(timezone.utc)
    expired = [r for r in requests if _expire_if_stale(r, now)]  # checks every request, no short-circuit
    if expired:
        await db.commit()

# Audit finding (review of functions whose effect should reach more than
# one place): CLAUDE.md names rate limiting on sensitive actions, and a
# walk-in request repeatedly pushes every Resident on a flat — with none,
# one Guard account could ring a flat indefinitely. Same 30/hour magnitude
# already used for sub-admin permission changes.
_WALK_IN_CREATE_MAX_PER_HOUR = 30
_WALK_IN_CREATE_RATE_WINDOW_SECONDS = 3600


def walk_in_response_token(request_id: uuid.UUID, resident_id: uuid.UUID) -> str:
    """Deterministic, keyed by the server's own JWT secret — lets a
    Resident's push payload carry its own proof of authorization (checked
    in respond_to_walk_in_request_via_token) with no token row to store:
    it's always exactly recomputable from (request_id, resident_id)."""
    settings = get_settings()
    message = f"{request_id}:{resident_id}".encode()
    return hmac.new(settings.jwt_secret_key.encode(), message, hashlib.sha256).hexdigest()


async def lookup_flat_for_guard(
    db: AsyncSession, society_id: uuid.UUID, house_number: str
) -> tuple[Property, bool]:
    """Guard-side live check while typing a flat number during walk-in
    entry — a Resident can opt in (from their Profile page) to "only let
    in visitors I've pre-approved". User-requested: this used to be a
    cosmetic warning only; create_walk_in_request now actually enforces
    it — a walk-in to a flat with this flag off is let in immediately,
    a walk-in to a flat with it on still waits on the Resident's
    Allow/Deny push. This surfaces that real rule to the Guard before
    they even submit the form, same True/False either way."""
    prop = (
        await db.execute(
            select(Property).where(Property.society_id == society_id, Property.house_number == house_number)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No flat with that house number in this society")

    warning = (
        await db.execute(
            select(PropertyResident.id).where(
                PropertyResident.property_id == prop.id,
                PropertyResident.is_active.is_(True),
                PropertyResident.requires_pre_approved_visitors_only.is_(True),
            ).limit(1)
        )
    ).scalar_one_or_none() is not None
    return prop, warning


def _natural_sort_key(value: str) -> list:
    """Same reasoning/shape as property_service._natural_sort_key — kept
    as its own tiny copy rather than importing a private helper across
    service modules: splits 'B2-10' into ['b2-', 10, ''] so '...-2' sorts
    before '...-10' (a plain string sort would do the opposite)."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]


async def list_flats_for_guard(
    db: AsyncSession, society_id: uuid.UUID
) -> tuple[HouseType, list[tuple[uuid.UUID, str, bool]]]:
    """User-requested: the Guard picks a flat from a dropdown instead of
    free-typing a house number — this is that dropdown's source. Returns
    the society's structure_type (so the frontend can label it "Flat
    number" or "House number") and every ACTIVE property with its
    visitor rule already computed (same True/False lookup_flat_for_guard
    does, just for every flat at once) so selecting one shows the rule
    immediately with no second round trip. Section 21 data boundary —
    just (property_id, house_number, rule), nothing else."""
    society = await db.get(Society, society_id)
    if society is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Society not found")

    # Same scalar-subquery shape as property_service.list_properties's
    # "occupied" column — a correlated per-row count rather than EXISTS,
    # to match this codebase's existing pattern for this kind of query.
    requires_approval_count = (
        select(func.count())
        .select_from(PropertyResident)
        .where(
            PropertyResident.property_id == Property.id,
            PropertyResident.is_active.is_(True),
            PropertyResident.requires_pre_approved_visitors_only.is_(True),
        )
        .correlate(Property)
        .scalar_subquery()
    )
    rows = (
        await db.execute(
            select(Property.id, Property.house_number, (requires_approval_count > 0))
            .where(Property.society_id == society_id, Property.status == "ACTIVE")
        )
    ).all()
    flats = sorted(
        [(pid, house_number, bool(requires_warning)) for pid, house_number, requires_warning in rows],
        key=lambda e: _natural_sort_key(e[1]),
    )
    return society.structure_type, flats


async def _attach_entered_visitor(
    db: AsyncSession, request: VisitorWalkInRequest, resident_id: uuid.UUID
) -> Visitor:
    """Creates the Visitor + its first VisitorLog row for an ALLOWED
    walk-in request — shared by a Resident's manual Allow
    (respond_to_walk_in_request) and the automatic allow for a flat with
    no "pre-approved visitors only" Resident (create_walk_in_request).
    Not Resident-initiated via the offline queue either way, so
    idempotency_key only needs to satisfy the column — never read back
    for dedup purposes here."""
    visitor = Visitor(
        society_id=request.society_id, property_id=request.property_id, resident_id=resident_id,
        visitor_name=request.visitor_name, visitor_mobile=request.visitor_mobile, visit_date=date.today(),
        status=VisitorStatus.ENTERED, approval_type=VisitorApprovalType.ONE_TIME,
        idempotency_key=uuid.uuid4(),
    )
    db.add(visitor)
    await db.flush()
    # Carries over the photo/coordinates already captured at walk-in
    # request time — the Guard isn't asked for them again.
    db.add(
        VisitorLog(
            visitor_id=visitor.id, guard_id=request.guard_id, entry_at=datetime.now(timezone.utc),
            photo_key=request.photo_key, entry_latitude=request.latitude, entry_longitude=request.longitude,
        )
    )
    request.resulting_visitor_id = visitor.id
    return visitor


async def create_walk_in_request(
    db: AsyncSession, society_id: uuid.UUID, guard_id: uuid.UUID, house_number: str, visitor_name: str,
    visitor_mobile: str | None = None,
    photo_key: str | None = None, latitude: float | None = None, longitude: float | None = None,
) -> tuple[VisitorWalkInRequest, str, list[uuid.UUID]]:
    """User-requested: a flat's visitor rule now actually decides what
    happens here, not just a Guard-side warning. If ANY active Resident
    on the flat has opted into "only pre-approved visitors" (strictest
    wins — a co-resident can't be more relaxed about it on someone
    else's behalf), this still waits on the existing Allow/Deny push, as
    before. Otherwise ("allow all visitors", the default) the walk-in is
    let in immediately — no round trip — attributed to the first active
    Resident on the flat since nobody specific responded; every Resident
    still gets an FYI notification either way."""
    await enforce_rate_limit(
        f"walk_in_create:rate:{guard_id}", _WALK_IN_CREATE_MAX_PER_HOUR, _WALK_IN_CREATE_RATE_WINDOW_SECONDS,
        "Too many walk-in requests — try again in an hour",
    )

    prop = (
        await db.execute(
            select(Property).where(Property.society_id == society_id, Property.house_number == house_number)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No flat with that house number in this society")

    resident_rows = (
        await db.execute(
            select(PropertyResident.resident_id, PropertyResident.requires_pre_approved_visitors_only).where(
                PropertyResident.property_id == prop.id, PropertyResident.is_active.is_(True)
            )
        )
    ).all()
    if not resident_rows:
        raise HTTPException(status.HTTP_409_CONFLICT, "No active resident is linked to this flat")

    resident_ids = sorted({row[0] for row in resident_rows})
    requires_approval = any(row[1] for row in resident_rows)

    request = VisitorWalkInRequest(
        society_id=society_id, property_id=prop.id, guard_id=guard_id,
        visitor_name=visitor_name, visitor_mobile=visitor_mobile,
        status=WalkInRequestStatus.PENDING if requires_approval else WalkInRequestStatus.ALLOWED,
        photo_key=photo_key, latitude=latitude, longitude=longitude,
    )
    db.add(request)
    await db.flush()

    if requires_approval:
        # In-app fallback (same reasoning as notify_visitor_entered) in
        # case push permission was never granted or every push attempt
        # fails — the Resident still sees it via the bell icon next time
        # they open the app, same as every other in-app notification.
        for resident_id in resident_ids:
            db.add(
                ResidentNotification(
                    society_id=society_id, resident_id=resident_id,
                    type=NotificationType.VISITOR_WALK_IN_REQUEST,
                    title="Visitor at the gate",
                    message=f"{visitor_name} is asking to see you ({unit_word(prop.house_type)} {prop.house_number}). Allow or Deny?",
                    related_due_id=None, walk_in_request_id=request.id, created_at=datetime.now(timezone.utc),
                )
            )
    else:
        request.resolved_at = datetime.now(timezone.utc)
        await _attach_entered_visitor(db, request, resident_ids[0])
        for resident_id in resident_ids:
            await notification_service.notify_visitor_entered(db, society_id, resident_id, visitor_name)

    await db.commit()
    await db.refresh(request)
    return request, prop.house_number, resident_ids


async def get_walk_in_request(
    db: AsyncSession, society_id: uuid.UUID, request_id: uuid.UUID
) -> tuple[VisitorWalkInRequest, str]:
    row = (
        await db.execute(
            select(VisitorWalkInRequest, Property.house_number)
            .join(Property, Property.id == VisitorWalkInRequest.property_id)
            .where(VisitorWalkInRequest.id == request_id, VisitorWalkInRequest.society_id == society_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Walk-in request not found")
    await _expire_stale_requests(db, [row[0]])
    return row


async def list_pending_walk_ins_for_resident(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID
) -> list[tuple[VisitorWalkInRequest, str]]:
    """Walk-ins still waiting for an answer on any flat this Resident is
    actively linked to — the Visitors page's "Waiting at the gate" list,
    so a missed push/bell never leaves a visitor stuck at the gate."""
    rows = (
        await db.execute(
            select(VisitorWalkInRequest, Property.house_number)
            .join(Property, Property.id == VisitorWalkInRequest.property_id)
            .join(PropertyResident, PropertyResident.property_id == VisitorWalkInRequest.property_id)
            .where(
                VisitorWalkInRequest.society_id == society_id,
                VisitorWalkInRequest.status == WalkInRequestStatus.PENDING,
                PropertyResident.resident_id == resident_id,
                PropertyResident.is_active.is_(True),
            )
            .order_by(VisitorWalkInRequest.created_at.desc())
        )
    ).all()
    await _expire_stale_requests(db, [r for r, _ in rows])
    return [(r, house_number) for r, house_number in rows if r.status == WalkInRequestStatus.PENDING]


async def list_walk_ins_for_guard(
    db: AsyncSession, society_id: uuid.UUID, skip: int = 0, limit: int = 20
) -> tuple[list[tuple[VisitorWalkInRequest, str]], int]:
    """Every walk-in at this society's gate, newest first, whatever its
    outcome (waiting / allowed / denied / no answer) — the Guard's walk-in
    history. Only allowed walk-ins become Visitors, so the regular visitor
    list alone never showed denied or unanswered ones."""
    total = (
        await db.execute(
            select(func.count()).select_from(VisitorWalkInRequest).where(
                VisitorWalkInRequest.society_id == society_id
            )
        )
    ).scalar_one()
    rows = (
        await db.execute(
            select(VisitorWalkInRequest, Property.house_number)
            .join(Property, Property.id == VisitorWalkInRequest.property_id)
            .where(VisitorWalkInRequest.society_id == society_id)
            .order_by(VisitorWalkInRequest.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
    ).all()
    await _expire_stale_requests(db, [r for r, _ in rows])
    return [(r, house_number) for r, house_number in rows], total


async def walk_in_statuses(
    db: AsyncSession, request_ids: list[uuid.UUID]
) -> dict[uuid.UUID, WalkInRequestStatus]:
    """Current status of each walk-in request (expiring stale ones) — for
    the bell, so a walk-in notification shows Allow/Deny only while the
    request is still waiting."""
    if not request_ids:
        return {}
    requests = list(
        (
            await db.execute(select(VisitorWalkInRequest).where(VisitorWalkInRequest.id.in_(request_ids)))
        ).scalars().all()
    )
    await _expire_stale_requests(db, requests)
    return {r.id: r.status for r in requests}


async def respond_to_walk_in_request(
    db: AsyncSession, request_id: uuid.UUID, resident_id: uuid.UUID, decision: str
) -> VisitorWalkInRequest:
    """Core resolution — trusts that the caller has already authorized
    resident_id for this request (either a verified JWT, see the
    authenticated API route, or a verified token, see
    respond_to_walk_in_request_via_token below)."""
    request = await db.get(VisitorWalkInRequest, request_id)
    if request is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Walk-in request not found")
    if _expire_if_stale(request):
        await db.commit()
    if request.status != WalkInRequestStatus.PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"This request has already been {request.status.value.lower()}"
        )

    is_linked = (
        await db.execute(
            select(PropertyResident.id).where(
                PropertyResident.property_id == request.property_id,
                PropertyResident.resident_id == resident_id,
                PropertyResident.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if is_linked is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not an active resident of this flat")

    request.status = WalkInRequestStatus.ALLOWED if decision == "ALLOW" else WalkInRequestStatus.DENIED
    request.resolved_by_resident_id = resident_id
    request.resolved_at = datetime.now(timezone.utc)

    if decision == "ALLOW":
        await _attach_entered_visitor(db, request, resident_id)

    await db.commit()
    await db.refresh(request)
    return request


async def respond_to_walk_in_request_via_token(
    db: AsyncSession, request_id: uuid.UUID, resident_id: uuid.UUID, decision: str, token: str
) -> VisitorWalkInRequest:
    if not hmac.compare_digest(token, walk_in_response_token(request_id, resident_id)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid or expired response token")
    return await respond_to_walk_in_request(db, request_id, resident_id, decision)


def unit_word(house_type: HouseType | None) -> str:
    """"House" in a Row/House (bungalow) society, "Flat" in a Wing/Flat one."""
    return "House" if house_type == HouseType.BUNGALOW else "Flat"


def spawn_walk_in_notification_loop(
    request_id: uuid.UUID, resident_ids: list[uuid.UUID], visitor_name: str, house_number: str
) -> None:
    """Fire-and-forget — user-requested "ring until acknowledged".
    Outlives the HTTP request/response cycle, so it never touches the
    request-scoped db session; each iteration opens its own."""
    spawn_background(_run_walk_in_notification_loop(request_id, resident_ids, visitor_name, house_number))


async def _run_walk_in_notification_loop(
    request_id: uuid.UUID, resident_ids: list[uuid.UUID], visitor_name: str, house_number: str
) -> None:
    for attempt in range(_WALK_IN_MAX_ATTEMPTS):
        async with AsyncSessionLocal() as db:
            request = await db.get(VisitorWalkInRequest, request_id)
            if request is None or request.status != WalkInRequestStatus.PENDING:
                return
            prop = await db.get(Property, request.property_id)
            unit = unit_word(prop.house_type) if prop else "Flat"
            for resident_id in resident_ids:
                await push_service.send_push_to_user(
                    db, resident_id,
                    {
                        "type": "WALK_IN_VISITOR",
                        "title": "Visitor at the gate",
                        "body": f"{visitor_name} is asking to see you ({unit} {house_number}).",
                        "requestId": str(request_id),
                        "residentId": str(resident_id),
                        "token": walk_in_response_token(request_id, resident_id),
                    },
                )
            await db.commit()
        if attempt < _WALK_IN_MAX_ATTEMPTS - 1:
            await asyncio.sleep(_WALK_IN_RESEND_INTERVAL_SECONDS)

    async with AsyncSessionLocal() as db:
        request = await db.get(VisitorWalkInRequest, request_id)
        if request is not None and request.status == WalkInRequestStatus.PENDING:
            request.status = WalkInRequestStatus.EXPIRED
            await db.commit()


async def list_logs_for_visitor(db: AsyncSession, society_id: uuid.UUID, visitor_id: uuid.UUID) -> list[VisitorLog]:
    """Every entry/exit visit for one Visitor, newest first — lets the
    frontend show each visit's own photo/coordinates (ALL_TIME visitors
    accumulate one row per visit)."""
    await get_visitor(db, society_id, visitor_id)  # 404s if not in this society
    return (
        await db.execute(
            select(VisitorLog).where(VisitorLog.visitor_id == visitor_id).order_by(VisitorLog.created_at.desc())
        )
    ).scalars().all()
