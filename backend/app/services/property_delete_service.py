"""
Property delete requests — Platform Owner deleting a Bungalow house/
floor-property from the Society Mapping page's "Add a floor to an
existing house" tool needs sign-off first, unlike every other Platform
Owner property write (immediate — they already run the whole platform).
Needs approval from the society's Admin, AND — only if one is actually
scoped to that Row — its Sub-admin. A single reject cancels the whole
request; the real delete only runs once every required approval is in.
"""
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, Role, RoleRequestStatus, UserStatus
from app.models.identity import Property, PropertyDeleteRequest, SocietyLocation, SubAdminScope, User, UserRole
from app.services import property_service


async def request_property_deletion(
    db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID, requested_by: uuid.UUID
) -> PropertyDeleteRequest:
    prop = (
        await db.execute(select(Property).where(Property.id == property_id, Property.society_id == society_id))
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    location = (
        await db.execute(select(SocietyLocation).where(SocietyLocation.id == prop.location_id))
    ).scalar_one_or_none()
    if location is None or location.location_type != LocationType.ROW or prop.house_type != HouseType.BUNGALOW:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "This approval flow only applies to Bungalow houses on a Row.",
        )

    existing = (
        await db.execute(
            select(PropertyDeleteRequest).where(
                PropertyDeleteRequest.property_id == property_id,
                PropertyDeleteRequest.status == RoleRequestStatus.PENDING,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "A deletion request for this house is already pending")

    # Snapshotted now — a scope assigned/revoked afterward doesn't
    # retroactively change what this request needs or who it's addressed to.
    scope = (
        await db.execute(
            select(SubAdminScope).where(
                SubAdminScope.location_id == prop.location_id, SubAdminScope.revoked_at.is_(None)
            )
        )
    ).scalar_one_or_none()

    # Nobody to ask yet (society still being set up, no Admin approved):
    # the request would sit PENDING forever, so it's recorded as approved
    # and the delete runs now.
    nobody_to_approve = scope is None and not await _has_active_admin(db, society_id)

    req = PropertyDeleteRequest(
        society_id=society_id,
        property_id=property_id,
        location_id=prop.location_id,
        house_number=prop.house_number,
        requested_by=requested_by,
        requested_at=datetime.now(timezone.utc),
        status=RoleRequestStatus.APPROVED if nobody_to_approve else RoleRequestStatus.PENDING,
        sub_admin_approval_required=scope is not None,
        sub_admin_id=scope.sub_admin_id if scope else None,
    )
    db.add(req)
    if nobody_to_approve:
        await db.flush()
        # Commits the request together with the delete, or rolls both back (409).
        await property_service.delete_property(db, society_id, property_id)
    else:
        await db.commit()
    await db.refresh(req)
    return req


async def _has_active_admin(db: AsyncSession, society_id: uuid.UUID) -> bool:
    return (
        await db.execute(
            select(UserRole.id)
            .join(User, User.id == UserRole.user_id)
            .where(
                User.society_id == society_id,
                User.status == UserStatus.ACTIVE,
                UserRole.role == Role.ADMIN,
                UserRole.revoked_at.is_(None),
            )
            .limit(1)
        )
    ).first() is not None


async def _finalize_if_ready(db: AsyncSession, req: PropertyDeleteRequest) -> None:
    admin_ok = req.admin_approved is True
    sub_admin_ok = (not req.sub_admin_approval_required) or req.sub_admin_approved is True
    if admin_ok and sub_admin_ok:
        req.status = RoleRequestStatus.APPROVED
        await db.flush()
        # Reuses the existing direct-delete codepath (same FK-reference 409
        # handling as any other deletion) — it commits internally, which
        # also commits this request's just-flushed status change in the
        # same transaction.
        await property_service.delete_property(db, req.society_id, req.property_id)


async def decide_property_deletion_as_admin(
    db: AsyncSession, society_id: uuid.UUID, admin_id: uuid.UUID, request_id: uuid.UUID,
    approve: bool, decision_reason: str | None = None,
) -> PropertyDeleteRequest:
    # Row lock — same reasoning as admin_change_service.decide_admin_change_
    # approval: without it, Admin and Sub-admin deciding concurrently can
    # each read the other's not-yet-committed decision as still pending,
    # and neither finalizes.
    req = (
        await db.execute(
            select(PropertyDeleteRequest).where(PropertyDeleteRequest.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if req is None or req.society_id != society_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found in this society")
    if req.status != RoleRequestStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This request is already {req.status.value}")
    if req.admin_approved is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "You've already responded to this request")

    req.admin_approved = approve
    req.admin_approved_by = admin_id
    req.admin_decided_at = datetime.now(timezone.utc)
    req.admin_decision_reason = decision_reason

    if not approve:
        req.status = RoleRequestStatus.REJECTED
    else:
        await _finalize_if_ready(db, req)

    await db.commit()
    await db.refresh(req)
    return req


async def decide_property_deletion_as_sub_admin(
    db: AsyncSession, society_id: uuid.UUID, sub_admin_id: uuid.UUID, request_id: uuid.UUID,
    approve: bool, decision_reason: str | None = None,
) -> PropertyDeleteRequest:
    req = (
        await db.execute(
            select(PropertyDeleteRequest).where(PropertyDeleteRequest.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if req is None or req.society_id != society_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found in this society")
    if not req.sub_admin_approval_required or req.sub_admin_id != sub_admin_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This request isn't addressed to you")
    if req.status != RoleRequestStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This request is already {req.status.value}")
    if req.sub_admin_approved is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "You've already responded to this request")

    req.sub_admin_approved = approve
    req.sub_admin_decided_at = datetime.now(timezone.utc)
    req.sub_admin_decision_reason = decision_reason

    if not approve:
        req.status = RoleRequestStatus.REJECTED
    else:
        await _finalize_if_ready(db, req)

    await db.commit()
    await db.refresh(req)
    return req


async def list_pending_for_admin(db: AsyncSession, society_id: uuid.UUID) -> list[PropertyDeleteRequest]:
    return (
        await db.execute(
            select(PropertyDeleteRequest)
            .where(
                PropertyDeleteRequest.society_id == society_id,
                PropertyDeleteRequest.status == RoleRequestStatus.PENDING,
            )
            .order_by(PropertyDeleteRequest.requested_at)
        )
    ).scalars().all()


async def list_pending_for_sub_admin(db: AsyncSession, sub_admin_id: uuid.UUID) -> list[PropertyDeleteRequest]:
    return (
        await db.execute(
            select(PropertyDeleteRequest)
            .where(
                PropertyDeleteRequest.sub_admin_id == sub_admin_id,
                PropertyDeleteRequest.status == RoleRequestStatus.PENDING,
            )
            .order_by(PropertyDeleteRequest.requested_at)
        )
    ).scalars().all()
