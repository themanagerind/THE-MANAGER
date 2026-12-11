"""Administrative Team — who runs a Resident's society: the Admin and every
Sub-admin (with the Wings/Rows they cover), so a Resident knows whom to
call. Name and mobile always; a photo only if they chose to upload one."""
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import Role, UserStatus
from app.models.identity import (
    Property,
    PropertyResident,
    SocietyLocation,
    SubAdminScope,
    User,
    UserRole,
)
from app.schemas.team import TeamLocationOut, TeamMemberOut


def _holds_active(role: Role):
    return (
        select(UserRole.user_id)
        .where(UserRole.role == role, UserRole.revoked_at.is_(None))
        .scalar_subquery()
    )


async def list_team(db: AsyncSession, society_id: uuid.UUID, resident_id: uuid.UUID) -> list[TeamMemberOut]:
    """Admin(s) first, then Sub-admins — the ones covering the viewer's own
    Wing/Row first, then by name."""
    admins = (
        await db.execute(
            select(User)
            .where(
                User.society_id == society_id,
                User.status == UserStatus.ACTIVE,
                User.id.in_(_holds_active(Role.ADMIN)),
            )
            .order_by(User.full_name)
        )
    ).scalars().all()

    scope_rows = (
        await db.execute(
            select(User, SocietyLocation)
            .join(SubAdminScope, SubAdminScope.sub_admin_id == User.id)
            .join(SocietyLocation, SocietyLocation.id == SubAdminScope.location_id)
            .where(
                SubAdminScope.society_id == society_id,
                SubAdminScope.revoked_at.is_(None),
                User.status == UserStatus.ACTIVE,
                User.id.in_(_holds_active(Role.SUB_ADMIN)),
            )
            .order_by(SocietyLocation.name)
        )
    ).all()

    my_location_ids = set(
        (
            await db.execute(
                select(Property.location_id)
                .join(PropertyResident, PropertyResident.property_id == Property.id)
                .where(
                    PropertyResident.society_id == society_id,
                    PropertyResident.resident_id == resident_id,
                    PropertyResident.is_active.is_(True),
                )
            )
        ).scalars().all()
    )

    sub_admins: dict[uuid.UUID, tuple[User, list[SocietyLocation]]] = {}
    for user, location in scope_rows:
        sub_admins.setdefault(user.id, (user, []))[1].append(location)

    team = [
        TeamMemberOut(
            user_id=a.id, full_name=a.full_name, mobile=a.mobile, role=Role.ADMIN, locations=[],
            has_photo=a.avatar_key is not None, in_my_row=False,
        )
        for a in admins
    ]
    members = [
        TeamMemberOut(
            user_id=user.id, full_name=user.full_name, mobile=user.mobile, role=Role.SUB_ADMIN,
            locations=[TeamLocationOut(id=loc.id, name=loc.name) for loc in locations],
            has_photo=user.avatar_key is not None,
            in_my_row=any(loc.id in my_location_ids for loc in locations),
        )
        for user, locations in sub_admins.values()
    ]
    members.sort(key=lambda m: (not m.in_my_row, m.full_name.lower()))
    return team + members


async def team_member_photo_key(db: AsyncSession, society_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Storage key of a team member's photo — only for someone who is
    actually on this society's Administrative Team (never an arbitrary
    user's photo), and only if they uploaded one."""
    user = (
        await db.execute(
            select(User).where(
                User.id == user_id,
                User.society_id == society_id,
                User.status == UserStatus.ACTIVE,
                User.id.in_(
                    select(UserRole.user_id).where(
                        UserRole.role.in_([Role.ADMIN, Role.SUB_ADMIN]), UserRole.revoked_at.is_(None)
                    )
                ),
            )
        )
    ).scalar_one_or_none()
    if user is None or user.avatar_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    return user.avatar_key
