"""Complaint service — Section 17."""
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ComplaintStatus, LocationType, Role
from app.models.identity import Property, SocietyLocation, User, UserRole
from app.models.operations import Complaint, ComplaintAssignment, ComplaintRating
from app.services import notification_service
from app.services.scope_service import resident_owns_or_rents_property, subadmin_has_scope_over_property, user_has_active_role


async def create_complaint(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, property_id: uuid.UUID,
    category: str, title: str, description: str, idempotency_key: uuid.UUID,
) -> Complaint:
    # CRITICAL fix (audit round-8): a Resident could previously name ANY
    # property in their own society, not just one they're linked to.
    if not await resident_owns_or_rents_property(db, resident_id, property_id, society_id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You are not an active Owner/Tenant of this property"
        )

    complaint = Complaint(
        society_id=society_id, property_id=property_id, resident_id=resident_id,
        category=category, title=title, description=description, status=ComplaintStatus.OPEN,
        idempotency_key=idempotency_key,
    )
    db.add(complaint)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Duplicate submission (idempotency key already used)"
        ) from exc
    await db.commit()
    await db.refresh(complaint)
    return complaint


async def get_complaint(db: AsyncSession, society_id: uuid.UUID, complaint_id: uuid.UUID) -> Complaint:
    complaint = (
        await db.execute(select(Complaint).where(Complaint.id == complaint_id, Complaint.society_id == society_id))
    ).scalar_one_or_none()
    if complaint is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Complaint not found in this society")
    return complaint


#: Unlike every other list endpoint (payments, visitors, amenities, ...),
#: this one never adopted `pagination_params`/`Page[T]` and returns the
#: full result in one response — a society with years of complaint
#: history would return it all, unbounded, on every list-page load.
#: Changing the response shape to `Page[T]` is a bigger, frontend-touching
#: change than this hardening fix calls for, so this just caps the result
#: at a size no legitimate list view needs, newest-first.
_MAX_COMPLAINTS_PER_LIST = 500


async def list_complaints(db: AsyncSession, society_id: uuid.UUID) -> list[Complaint]:
    """Admin: society-wide. Sub-admin scope filtering happens in the router
    (Section 7: Sub-admin only handles complaints within assigned scope)."""
    return (
        await db.execute(
            select(Complaint)
            .where(Complaint.society_id == society_id)
            .order_by(Complaint.created_at.desc())
            .limit(_MAX_COMPLAINTS_PER_LIST)
        )
    ).scalars().all()


async def list_my_complaints(db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID) -> list[Complaint]:
    return (
        await db.execute(
            select(Complaint)
            .where(Complaint.society_id == society_id, Complaint.resident_id == resident_id)
            .order_by(Complaint.created_at.desc())
            .limit(_MAX_COMPLAINTS_PER_LIST)
        )
    ).scalars().all()


async def _assert_subadmin_scope(
    db: AsyncSession, society_id: uuid.UUID, actor_role: Role, actor_id: uuid.UUID, complaint: Complaint
) -> None:
    """CRITICAL fix (audit round-8): PATCH .../status and POST .../assign had
    no Sub-admin scope check at all — a Sub-admin could modify/assign a
    complaint outside their assigned wing/row."""
    if actor_role == Role.SUB_ADMIN and not await subadmin_has_scope_over_property(
        db, actor_id, complaint.property_id, society_id
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Complaint's property is outside your assigned scope")


async def update_status(
    db: AsyncSession, society_id: uuid.UUID, actor_id: uuid.UUID, actor_role: Role,
    complaint_id: uuid.UUID, new_status: ComplaintStatus,
) -> Complaint:
    complaint = await get_complaint(db, society_id, complaint_id)
    await _assert_subadmin_scope(db, society_id, actor_role, actor_id, complaint)
    complaint.status = new_status
    # Audit fix: the Resident who raised this was never told it moved —
    # most relevant for RESOLVED/CLOSED, which they're actively waiting on.
    await notification_service.notify_complaint_status_changed(
        db, society_id, complaint.resident_id, complaint.title, new_status.value
    )
    await db.commit()
    await db.refresh(complaint)
    return complaint


async def assign_complaint(
    db: AsyncSession, society_id: uuid.UUID, actor_id: uuid.UUID, actor_role: Role,
    complaint_id: uuid.UUID, assigned_to: uuid.UUID,
) -> ComplaintAssignment:
    complaint = await get_complaint(db, society_id, complaint_id)
    await _assert_subadmin_scope(db, society_id, actor_role, actor_id, complaint)

    if not await user_has_active_role(db, assigned_to, society_id, Role.MANAGER):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "assigned_to must be an active Manager in this society (Section 49.8)",
        )

    # Close out any existing current assignment (append-only pattern,
    # Section 17/49 — DB partial unique index also guarantees this).
    now = datetime.now(timezone.utc)
    current = (
        await db.execute(
            select(ComplaintAssignment).where(
                ComplaintAssignment.complaint_id == complaint_id, ComplaintAssignment.completed_at.is_(None)
            )
        )
    ).scalar_one_or_none()
    if current is not None:
        current.completed_at = now

    assignment = ComplaintAssignment(
        complaint_id=complaint_id, assigned_to=assigned_to, assigned_by=actor_id, assigned_at=now
    )
    db.add(assignment)
    complaint.status = ComplaintStatus.IN_PROGRESS
    # Audit fix: the Manager previously had no way to know they'd been
    # assigned new work short of happening to open the Complaints tab.
    await notification_service.notify_complaint_assigned(db, society_id, assigned_to, complaint.title)
    await db.commit()
    await db.refresh(assignment)
    return assignment


async def rate_complaint(
    db: AsyncSession, society_id: uuid.UUID, actor_id: uuid.UUID, actor_role: Role,
    complaint_id: uuid.UUID, rating: int,
) -> ComplaintRating:
    """One-time, immutable rating of the Manager who resolved this
    complaint, only once the complaint is actually RESOLVED/CLOSED, and
    only once per complaint (Reports feature). Who may give it depends
    on the caller's role (v1.6):
      - Resident: only the complaint's own resident_id — their own
        complaint, nothing else.
      - Sub-admin: any complaint within their assigned Wing/Row scope
        (regardless of who raised it), OR one they raised themselves
        even outside that scope — a Sub-admin is a promoted Resident
        (Section 6) and keeps that dual identity.
    manager_id is captured from the complaint's CURRENT assignment (the
    same one that was in force when it got resolved — assign_complaint
    always closes out the prior assignment on reassignment, so
    "current" and "who resolved it" are the same row) rather than
    resolved again later, so a subsequent reassignment can't
    retroactively change who a past rating counts for."""
    complaint = await get_complaint(db, society_id, complaint_id)

    if actor_role == Role.RESIDENT:
        if complaint.resident_id != actor_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You can only rate a complaint you raised yourself")
    else:  # Role.SUB_ADMIN
        in_scope = await subadmin_has_scope_over_property(db, actor_id, complaint.property_id, society_id)
        if not in_scope and complaint.resident_id != actor_id:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "This complaint is outside your assigned scope, and you didn't raise it yourself",
            )

    if complaint.status not in (ComplaintStatus.RESOLVED, ComplaintStatus.CLOSED):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This complaint isn't resolved yet")

    existing = (
        await db.execute(select(ComplaintRating).where(ComplaintRating.complaint_id == complaint_id))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This complaint has already been rated")

    assignment = (
        await db.execute(
            select(ComplaintAssignment)
            .where(ComplaintAssignment.complaint_id == complaint_id, ComplaintAssignment.completed_at.is_(None))
        )
    ).scalar_one_or_none()
    if assignment is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This complaint was never assigned to a Manager")

    complaint_rating = ComplaintRating(
        society_id=society_id, complaint_id=complaint_id, rated_by=actor_id,
        manager_id=assignment.assigned_to, rating=rating,
    )
    db.add(complaint_rating)
    await db.commit()
    await db.refresh(complaint_rating)
    return complaint_rating


async def filter_by_subadmin_scope(
    db: AsyncSession, society_id: uuid.UUID, complaints: list[Complaint], sub_admin_id: uuid.UUID
) -> list[Complaint]:
    result = []
    for c in complaints:
        if await subadmin_has_scope_over_property(db, sub_admin_id, c.property_id, society_id):
            result.append(c)
    return result


async def complaint_origins(
    db: AsyncSession, complaints: list[Complaint]
) -> dict[uuid.UUID, tuple[str | None, str | None, LocationType | None, str | None]]:
    """(house number, Wing/Row name, Wing/Row type, complainant name) per complaint id, in
    two queries for the whole list — user-requested so a Manager/Admin can
    see which building a complaint is about."""
    if not complaints:
        return {}
    property_ids = {c.property_id for c in complaints}
    resident_ids = {c.resident_id for c in complaints}
    places = {
        pid: (house_number, location_name, location_type)
        for pid, house_number, location_name, location_type in (
            await db.execute(
                select(Property.id, Property.house_number, SocietyLocation.name, SocietyLocation.location_type)
                .outerjoin(SocietyLocation, SocietyLocation.id == Property.location_id)
                .where(Property.id.in_(property_ids))
            )
        ).all()
    }
    names = dict(
        (await db.execute(select(User.id, User.full_name).where(User.id.in_(resident_ids)))).all()
    )
    return {
        c.id: (*places.get(c.property_id, (None, None, None)), names.get(c.resident_id))
        for c in complaints
    }
