"""
Resident service — Section 9 (Resident), Section 12 (Property Occupancy),
Section 26 (Resident approval flow).

Key invariant enforced here (Schema Spec v1.3 `property_residents` note —
a trigger/service rule, not a plain CHECK since it's cross-row):
  An active TENANT relationship requires at least one active OWNER
  relationship on the same property, when an ADMIN directly links a
  Tenant themselves (link_resident_to_property/link_admin_as_resident,
  and when deactivating an owner link, unlink_resident_from_property).
  NOT enforced on the self-service paths (signup_resident,
  submit_property_link_request) — those stay PENDING for Admin review
  regardless, so the Admin who already knows the real-world situation
  decides at approval time instead of the system guessing upfront.
"""
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.redis_client import get_redis
from app.models.enums import RelationshipType, Role, RoleRequestStatus, SocietyStatus, UserStatus
from app.models.identity import (
    Property,
    PropertyLinkRequest,
    PropertyResident,
    Society,
    SocietyLocation,
    User,
    UserRole,
)
from app.schemas.resident import (
    AdminSelfResidentLinkIn,
    OwnerContactUpdateIn,
    PropertyLinkRequestIn,
    PropertyResidentLinkIn,
    ResidentHouseOut,
    ResidentSignupIn,
    SocietyResidentOut,
    VisitorPreferenceUpdateIn,
)

_SIGNUP_MAX_PER_HOUR = 5
_SIGNUP_RATE_WINDOW_SECONDS = 3600


def _signup_rate_key(mobile: str) -> str:
    return f"resident_signup:rate:{mobile}"


async def signup_resident(db: AsyncSession, body: ResidentSignupIn) -> User:
    # Audit fix: public, unauthenticated endpoint had no rate limiting at
    # all — same pattern as otp_service's request rate limit, keyed by
    # mobile so it can't be trivially bypassed by varying society_id.
    r = get_redis()
    attempts = await r.incr(_signup_rate_key(body.mobile))
    if attempts == 1:
        await r.expire(_signup_rate_key(body.mobile), _SIGNUP_RATE_WINDOW_SECONDS)
    if attempts > _SIGNUP_MAX_PER_HOUR:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Too many signup attempts — try again in an hour"
        )

    # Audit fix: society_id was trusted blindly — a nonexistent society_id
    # surfaced as a raw FK-violation 500, and a real but PENDING/SUSPENDED
    # society had no gate at all (self-signup into a society that hasn't
    # even been approved yet, or has been suspended).
    society = (await db.execute(select(Society).where(Society.id == body.society_id))).scalar_one_or_none()
    if society is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Society not found")
    if society.status != SocietyStatus.ACTIVE:
        raise HTTPException(status.HTTP_409_CONFLICT, "This society isn't accepting signups right now")

    # Self-service property link — unlike the Admin-driven
    # link_resident_to_property below, a Tenant signup here is NOT
    # required to already have an active Owner on the same property: the
    # account stays PENDING until the Admin reviews and approves it, and
    # the Admin can judge the real-world situation for themselves instead
    # of the system guessing upfront.
    prop = (
        await db.execute(
            select(Property).where(Property.id == body.property_id, Property.society_id == body.society_id)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    resident = User(
        society_id=body.society_id,
        full_name=body.full_name,
        mobile=body.mobile,
        email=body.email,
        status=UserStatus.PENDING,
    )
    db.add(resident)
    try:
        await db.flush()
    except IntegrityError as exc:
        # Audit fix: a duplicate (society_id, mobile) signup previously
        # bubbled up as an unhandled 500 instead of a clean error — the DB
        # unique index (ux_users_society_mobile) is what actually blocks it.
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A signup already exists for this mobile number in this society"
        ) from exc

    db.add(
        UserRole(
            user_id=resident.id,
            role=Role.RESIDENT,
            assigned_by=None,
            assigned_at=datetime.now(timezone.utc),
        )
    )
    # Created immediately, same as admin_service.signup_admin's own-unit
    # capture — stays functionally inert until Admin approval activates
    # the account (login/every Resident-facing endpoint requires ACTIVE),
    # but Admin no longer has to do a separate manual "Link property" step.
    db.add(
        PropertyResident(
            society_id=body.society_id,
            property_id=body.property_id,
            resident_id=resident.id,
            relationship_type=body.relationship_type,
            is_active=True,
            start_date=clock.today_ist(),
            created_at=datetime.now(timezone.utc),
        )
    )
    await db.commit()
    await db.refresh(resident)
    return resident


async def list_pending_residents(db: AsyncSession, society_id: uuid.UUID) -> list[User]:
    return (
        await db.execute(
            select(User).where(User.society_id == society_id, User.status == UserStatus.PENDING)
        )
    ).scalars().all()


async def list_residents(db: AsyncSession, society_id: uuid.UUID, status_filter: UserStatus | None = None) -> list[User]:
    """Admin's own full resident directory — every ACTIVE resident, not
    just the PENDING ones list_pending_residents above returns. Scoped to
    users currently holding an active RESIDENT role (not just any society
    member — an Admin/Sub-admin/Manager/Guard without a RESIDENT role
    shouldn't show up here), same dual-role-aware pattern as
    subadmin_service.promote_to_subadmin adding SUB_ADMIN alongside an
    existing RESIDENT role rather than replacing it."""
    conditions = [User.society_id == society_id]
    if status_filter is not None:
        conditions.append(User.status == status_filter)
    return (
        await db.execute(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .where(*conditions, UserRole.role == Role.RESIDENT, UserRole.revoked_at.is_(None))
        )
    ).scalars().all()


async def active_house_numbers(
    db: AsyncSession, society_id: uuid.UUID, resident_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    """Each resident's actively linked flat/house numbers, in one query."""
    if not resident_ids:
        return {}
    rows = (
        await db.execute(
            select(PropertyResident.resident_id, Property.house_number)
            .join(Property, Property.id == PropertyResident.property_id)
            .where(
                PropertyResident.society_id == society_id,
                PropertyResident.resident_id.in_(resident_ids),
                PropertyResident.is_active.is_(True),
            )
            .order_by(Property.house_number)
        )
    ).all()
    houses: dict[uuid.UUID, list[str]] = {}
    for resident_id, house_number in rows:
        houses.setdefault(resident_id, []).append(house_number)
    return houses


async def list_society_residents_with_houses(db: AsyncSession, society_id: uuid.UUID) -> list[SocietyResidentOut]:
    """Every resident of the society (any approval status) with their
    actively linked flats/houses — the Super Admin's directory."""
    residents = await list_residents(db, society_id)
    rows = (
        await db.execute(
            select(PropertyResident, Property, SocietyLocation)
            .join(Property, Property.id == PropertyResident.property_id)
            .join(SocietyLocation, SocietyLocation.id == Property.location_id)
            .where(PropertyResident.society_id == society_id, PropertyResident.is_active.is_(True))
            .order_by(SocietyLocation.name, Property.house_number)
        )
    ).all()
    houses: dict[uuid.UUID, list[ResidentHouseOut]] = {}
    for link, prop, location in rows:
        houses.setdefault(link.resident_id, []).append(
            ResidentHouseOut(
                property_id=prop.id, house_number=prop.house_number, location_id=location.id,
                location_name=location.name, relationship_type=link.relationship_type,
            )
        )
    return [
        SocietyResidentOut(
            id=r.id, full_name=r.full_name, mobile=r.mobile, email=r.email, status=r.status,
            houses=houses.get(r.id, []),
        )
        for r in sorted(residents, key=lambda u: u.full_name.lower())
    ]


async def list_residents_by_location(db: AsyncSession, society_id: uuid.UUID, location_id: uuid.UUID) -> list[User]:
    """Every ACTIVE resident currently linked (active PropertyResident) to
    a property under this Wing/Row — powers the Assign Sub-admin page's
    picker (Admin picks a Wing/Row first, then one of its residents),
    same for a Flats or Bungalow society since a Row's houses point at a
    ROW-type location the same way a Wing's flats point at a WING one."""
    return (
        await db.execute(
            select(User)
            .join(PropertyResident, PropertyResident.resident_id == User.id)
            .join(Property, Property.id == PropertyResident.property_id)
            .where(
                Property.society_id == society_id,
                Property.location_id == location_id,
                PropertyResident.is_active.is_(True),
                User.status == UserStatus.ACTIVE,
            )
            .distinct()
        )
    ).scalars().all()


async def decide_resident_approval(
    db: AsyncSession,
    society_id: uuid.UUID,
    resident_id: uuid.UUID,
    approve: bool,
    approved_by: uuid.UUID,
) -> User:
    resident = (
        await db.execute(
            select(User).where(User.id == resident_id, User.society_id == society_id)
        )
    ).scalar_one_or_none()
    if resident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Resident not found in this society")
    if resident.status != UserStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Resident is already {resident.status.value}")

    resident.status = UserStatus.ACTIVE if approve else UserStatus.REJECTED
    resident.approved_by = approved_by
    resident.approved_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(resident)
    return resident


async def has_active_owner(db: AsyncSession, property_id: uuid.UUID) -> bool:
    row = (
        await db.execute(
            select(PropertyResident).where(
                PropertyResident.property_id == property_id,
                PropertyResident.relationship_type == RelationshipType.OWNER,
                PropertyResident.is_active.is_(True),
            )
        )
    ).first()
    return row is not None


async def link_resident_to_property(
    db: AsyncSession, society_id: uuid.UUID, body: PropertyResidentLinkIn
) -> PropertyResident:
    prop = (
        await db.execute(
            select(Property).where(Property.id == body.property_id, Property.society_id == society_id)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    resident = (
        await db.execute(
            select(User).where(
                User.id == body.resident_id, User.society_id == society_id, User.status == UserStatus.ACTIVE
            )
        )
    ).scalar_one_or_none()
    if resident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active resident not found in this society")

    if body.relationship_type == RelationshipType.TENANT and not await has_active_owner(
        db, body.property_id
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot add an active Tenant: property has no active Owner (Section 12 invariant)",
        )

    link = PropertyResident(
        society_id=society_id,
        property_id=body.property_id,
        resident_id=body.resident_id,
        relationship_type=body.relationship_type,
        is_active=True,
        start_date=body.start_date or clock.today_ist(),
        created_at=datetime.now(timezone.utc),
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link


async def link_admin_as_resident(
    db: AsyncSession, society_id: uuid.UUID, admin_user_id: uuid.UUID, body: AdminSelfResidentLinkIn
) -> PropertyResident:
    """Admin links themselves to a property in their own society (Section
    4's dual-role model, e.g. an Admin who also owns a flat there). Grants
    a RESIDENT role on their existing account if they don't already have
    one — never a new User row, unlike the public Resident signup form —
    so the same account can switch between Admin and Resident dashboards
    (RoleSwitcher) right after this call."""
    prop = (
        await db.execute(
            select(Property).where(Property.id == body.property_id, Property.society_id == society_id)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    if body.relationship_type == RelationshipType.TENANT and not await has_active_owner(
        db, body.property_id
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot add an active Tenant: property has no active Owner (Section 12 invariant)",
        )

    existing_resident_role = (
        await db.execute(
            select(UserRole).where(
                UserRole.user_id == admin_user_id,
                UserRole.role == Role.RESIDENT,
                UserRole.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if existing_resident_role is None:
        db.add(
            UserRole(
                user_id=admin_user_id,
                role=Role.RESIDENT,
                assigned_by=admin_user_id,
                assigned_at=datetime.now(timezone.utc),
            )
        )

    link = PropertyResident(
        society_id=society_id,
        property_id=body.property_id,
        resident_id=admin_user_id,
        relationship_type=body.relationship_type,
        is_active=True,
        start_date=clock.today_ist(),
        created_at=datetime.now(timezone.utc),
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)
    return link


async def unlink_resident_from_property(
    db: AsyncSession, society_id: uuid.UUID, link_id: uuid.UUID
) -> PropertyResident:
    """Deactivates a property_residents row (never hard-deletes — Section 12).
    Blocks deactivating the last active Owner while an active Tenant remains,
    preserving the same invariant in the other direction."""
    link = (
        await db.execute(
            select(PropertyResident).where(
                PropertyResident.id == link_id, PropertyResident.society_id == society_id
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link not found in this society")
    if not link.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Link is already inactive")

    if link.relationship_type == RelationshipType.OWNER:
        other_active_owner = (
            await db.execute(
                select(PropertyResident).where(
                    PropertyResident.property_id == link.property_id,
                    PropertyResident.relationship_type == RelationshipType.OWNER,
                    PropertyResident.is_active.is_(True),
                    PropertyResident.id != link.id,
                )
            )
        ).first()
        active_tenant_exists = (
            await db.execute(
                select(PropertyResident).where(
                    PropertyResident.property_id == link.property_id,
                    PropertyResident.relationship_type == RelationshipType.TENANT,
                    PropertyResident.is_active.is_(True),
                )
            )
        ).first()
        if active_tenant_exists is not None and other_active_owner is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot deactivate the last active Owner while an active Tenant remains "
                "(Section 12 invariant)",
            )

    link.is_active = False
    link.end_date = clock.today_ist()
    await db.commit()
    await db.refresh(link)
    return link


async def list_property_residents(
    db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID
) -> list[PropertyResident]:
    return (
        await db.execute(
            select(PropertyResident).where(
                PropertyResident.society_id == society_id,
                PropertyResident.property_id == property_id,
            )
        )
    ).scalars().all()


async def list_resident_properties(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID
) -> list[PropertyResident]:
    """Section 12 — a Resident can own/rent multiple houses."""
    return (
        await db.execute(
            select(PropertyResident).where(
                PropertyResident.society_id == society_id,
                PropertyResident.resident_id == resident_id,
            )
        )
    ).scalars().all()


async def update_owner_contact(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, link_id: uuid.UUID, body: OwnerContactUpdateIn
) -> PropertyResident:
    """A Tenant self-recording the Owner's contact details on their own
    active link — free text, not a real account (there may be no Owner
    account in the system at all to look this up from, since a Tenant can
    now sign up without one). Only the Tenant themselves can edit their
    own link; Owner links don't need this (they ARE the Owner)."""
    link = (
        await db.execute(
            select(PropertyResident).where(
                PropertyResident.id == link_id,
                PropertyResident.society_id == society_id,
                PropertyResident.resident_id == resident_id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property link not found")
    if link.relationship_type != RelationshipType.TENANT:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Owner contact details only apply to a Tenant's own link")
    if not link.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "This link is no longer active")

    link.owner_contact_name = body.owner_contact_name.strip() if body.owner_contact_name else None
    link.owner_contact_mobile = body.owner_contact_mobile.strip() if body.owner_contact_mobile else None
    await db.commit()
    await db.refresh(link)
    return link


async def update_visitor_preference(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, link_id: uuid.UUID,
    body: VisitorPreferenceUpdateIn,
) -> PropertyResident:
    """A Resident opting in/out, on their own active link (Owner or
    Tenant — unlike owner-contact, this isn't Tenant-specific), to "only
    let in visitors I've pre-approved". See PropertyResident.requires_
    pre_approved_visitors_only for what this does/doesn't change
    elsewhere (visitor_service.lookup_flat_for_guard reads it)."""
    link = (
        await db.execute(
            select(PropertyResident).where(
                PropertyResident.id == link_id,
                PropertyResident.society_id == society_id,
                PropertyResident.resident_id == resident_id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property link not found")
    if not link.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "This link is no longer active")

    link.requires_pre_approved_visitors_only = body.requires_pre_approved_visitors_only
    await db.commit()
    await db.refresh(link)
    return link


async def submit_property_link_request(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID, body: PropertyLinkRequestIn
) -> PropertyLinkRequest:
    """An already-ACTIVE Resident requesting (from their own Profile page)
    to link themselves to an additional property — unlike self-signup's
    property_id/relationship_type (immediate) or the Admin-driven
    property-links endpoint (also immediate — the Admin already runs the
    society), this stays PENDING until the Admin reviews it
    (decide_property_link_request below)."""
    prop = (
        await db.execute(
            select(Property).where(Property.id == body.property_id, Property.society_id == society_id)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    already_linked = (
        await db.execute(
            select(PropertyResident).where(
                PropertyResident.property_id == body.property_id,
                PropertyResident.resident_id == resident_id,
                PropertyResident.relationship_type == body.relationship_type,
                PropertyResident.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if already_linked is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"You're already an active {body.relationship_type.value.title()} of this property"
        )

    existing_pending = (
        await db.execute(
            select(PropertyLinkRequest).where(
                PropertyLinkRequest.resident_id == resident_id,
                PropertyLinkRequest.property_id == body.property_id,
                PropertyLinkRequest.status == RoleRequestStatus.PENDING,
            )
        )
    ).scalar_one_or_none()
    if existing_pending is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "A request for this property is already pending")

    req = PropertyLinkRequest(
        society_id=society_id,
        resident_id=resident_id,
        property_id=body.property_id,
        relationship_type=body.relationship_type,
        status=RoleRequestStatus.PENDING,
        reason=body.reason,
        created_at=datetime.now(timezone.utc),
    )
    db.add(req)
    await db.commit()
    await db.refresh(req)
    return req


async def list_pending_property_link_requests(db: AsyncSession, society_id: uuid.UUID) -> list[PropertyLinkRequest]:
    return (
        await db.execute(
            select(PropertyLinkRequest).where(
                PropertyLinkRequest.society_id == society_id,
                PropertyLinkRequest.status == RoleRequestStatus.PENDING,
            )
        )
    ).scalars().all()


async def list_my_property_link_requests(
    db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID
) -> list[PropertyLinkRequest]:
    """Every request the Resident has ever submitted (any status) — so
    their own Profile page can show "pending"/"approved"/"rejected"
    instead of the request just disappearing after they submit it."""
    return (
        await db.execute(
            select(PropertyLinkRequest).where(
                PropertyLinkRequest.society_id == society_id,
                PropertyLinkRequest.resident_id == resident_id,
            )
        )
    ).scalars().all()


async def decide_property_link_request(
    db: AsyncSession,
    society_id: uuid.UUID,
    request_id: uuid.UUID,
    approve: bool,
    decision_reason: str | None,
    reviewed_by: uuid.UUID,
) -> PropertyLinkRequest:
    req = (
        await db.execute(
            select(PropertyLinkRequest).where(
                PropertyLinkRequest.id == request_id, PropertyLinkRequest.society_id == society_id
            )
        )
    ).scalar_one_or_none()
    if req is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found in this society")
    if req.status != RoleRequestStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Request is already {req.status.value}")

    if approve:
        # Re-validate now, not just at submission time — the property may
        # have been deleted since the Resident submitted this request.
        # Left PENDING (not silently approved or auto-rejected) so the
        # Admin can retry once fixed, or reject it themselves. No active-
        # Owner check for a TENANT request here — same as submission time,
        # the Admin approving this already knows the real-world situation.
        prop = (
            await db.execute(
                select(Property).where(Property.id == req.property_id, Property.society_id == society_id)
            )
        ).scalar_one_or_none()
        if prop is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "This property no longer exists in this society")

        db.add(
            PropertyResident(
                society_id=society_id,
                property_id=req.property_id,
                resident_id=req.resident_id,
                relationship_type=req.relationship_type,
                is_active=True,
                start_date=clock.today_ist(),
                created_at=datetime.now(timezone.utc),
            )
        )

    req.status = RoleRequestStatus.APPROVED if approve else RoleRequestStatus.REJECTED
    req.reviewed_by = reviewed_by
    req.reviewed_at = datetime.now(timezone.utc)
    req.decision_reason = decision_reason
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This Resident already holds that exact link — nothing to approve."
        )
    await db.refresh(req)
    return req
