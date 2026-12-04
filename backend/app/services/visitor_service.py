"""Visitor service — Section 18, transitions per Section 49.13."""
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import VisitorApprovalType, VisitorStatus
from app.models.identity import Property
from app.models.operations import Visitor, VisitorLog
from app.services import notification_service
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
    approval_type: VisitorApprovalType = VisitorApprovalType.ONE_TIME,
) -> Visitor:
    # CRITICAL fix (audit round-8): a Resident could previously pre-approve
    # a visitor against ANY property in their society, not just their own.
    if not await resident_owns_or_rents_property(db, resident_id, property_id, society_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You are not an active Owner/Tenant of this property"
        )

    visitor = Visitor(
        society_id=society_id, property_id=property_id, resident_id=resident_id,
        visitor_name=visitor_name, visitor_mobile=visitor_mobile, visit_date=visit_date,
        status=VisitorStatus.PRE_APPROVED, purpose=purpose, approval_type=approval_type,
    )
    db.add(visitor)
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
    db: AsyncSession, society_id: uuid.UUID, visitor_id: uuid.UUID, guard_id: uuid.UUID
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
        db.add(VisitorLog(visitor_id=visitor.id, guard_id=guard_id, entry_at=datetime.now(timezone.utc)))
    else:
        await _transition(db, visitor, VisitorStatus.ENTERED)
        db.add(VisitorLog(visitor_id=visitor.id, guard_id=guard_id, entry_at=datetime.now(timezone.utc)))

    await notification_service.notify_visitor_entered(db, society_id, visitor.resident_id, visitor.visitor_name)
    await db.commit()
    await db.refresh(visitor)
    return visitor


async def guard_mark_exit(
    db: AsyncSession, society_id: uuid.UUID, visitor_id: uuid.UUID, guard_id: uuid.UUID
) -> Visitor:
    visitor = await get_visitor(db, society_id, visitor_id)

    if visitor.approval_type == VisitorApprovalType.ALL_TIME:
        log = await _open_log(db, visitor.id)
        if log is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Visitor is not currently marked as inside")
        log.exit_at = datetime.now(timezone.utc)
    else:
        await _transition(db, visitor, VisitorStatus.EXITED)
        log = await _open_log(db, visitor.id)
        now = datetime.now(timezone.utc)
        if log is not None:
            log.exit_at = now
        else:
            db.add(VisitorLog(visitor_id=visitor.id, guard_id=guard_id, exit_at=now))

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
