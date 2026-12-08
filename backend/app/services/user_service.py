"""
Self-service profile — GET/PATCH /users/me. Every role uses the same two
functions here (a Platform Owner, Admin, Sub-admin, Manager, Resident or
Guard editing their own name/email is the same operation regardless of
which dashboard they're viewing it from), so this lives in its own small
module rather than duplicated per-role.
"""
import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import Role, UserStatus
from app.models.identity import PropertyResident, User, UserRole
from app.schemas.user import ProfileUpdateIn
from app.services import upload_service


async def active_roles_for(db: AsyncSession, user_id: uuid.UUID) -> list[Role]:
    """Every role this account currently holds (Section 4: dual-role
    accounts — ADMIN+RESIDENT etc.) — NOT just whichever one is active in
    the caller's current JWT. Used both internally and from the router
    (delete_my_account checks this before allowing self-deletion)."""
    rows = (
        await db.execute(
            select(UserRole).where(UserRole.user_id == user_id, UserRole.revoked_at.is_(None))
        )
    ).scalars().all()
    return [Role(r.role) for r in rows]


async def _get_user_or_404(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


async def get_profile(db: AsyncSession, user_id: uuid.UUID) -> tuple[User, list[Role]]:
    user = await _get_user_or_404(db, user_id)
    return user, await active_roles_for(db, user_id)


async def update_profile(db: AsyncSession, user_id: uuid.UUID, body: ProfileUpdateIn) -> tuple[User, list[Role]]:
    user = await _get_user_or_404(db, user_id)
    user.full_name = body.full_name
    user.email = body.email
    await db.commit()
    await db.refresh(user)
    return user, await active_roles_for(db, user_id)


async def update_avatar(db: AsyncSession, user_id: uuid.UUID, storage_key: str) -> tuple[User, list[Role]]:
    user = await _get_user_or_404(db, user_id)
    old_key = user.avatar_key
    user.avatar_key = storage_key
    await db.commit()
    await db.refresh(user)
    if old_key:
        upload_service.delete_avatar_file(old_key)
    return user, await active_roles_for(db, user_id)


async def delete_own_account(db: AsyncSession, user_id: uuid.UUID) -> None:
    """DPDP Act, 2023 (India) Right to Erasure — self-service account
    deletion. Never a hard DELETE: this User row is referenced from
    complaints/payments/visitor logs/audit trails across the schema
    (hard-deleting would orphan a society's own operational and
    financial history, and the payment audit trail is deliberately
    immutable). Instead:
      - status -> INACTIVE, which is already a hard block everywhere
        (auth_service.resolve_login won't find an INACTIVE user to log
        in, and security.get_current_user rejects an INACTIVE user's
        still-valid JWT on every subsequent request)
      - PII overwritten with a non-identifying placeholder — the mobile
        specifically must change too (not just blank/null), since
        (society_id, mobile) is uniquely indexed; leaving the real
        number in place would permanently block that number from ever
        signing up again in this society
      - every active property link ended, every held role revoked

    Every past complaint/payment/visitor record this person is linked to
    stays exactly as it was — just no longer resolving to identifiable
    PII when looked up. The caller (DELETE /users/me) is responsible for
    blocking Admin/Sub-admin first (see active_roles_for) and for
    revoking the account's sessions (auth_service.logout) — this
    function only touches the User/PropertyResident/UserRole rows."""
    user = await _get_user_or_404(db, user_id)
    old_avatar_key = user.avatar_key

    user.full_name = "Deleted User"
    user.mobile = f"del{user.id.hex[:12]}"
    user.email = None
    user.avatar_key = None
    user.status = UserStatus.INACTIVE

    await db.execute(
        update(PropertyResident)
        .where(PropertyResident.resident_id == user_id, PropertyResident.is_active.is_(True))
        .values(is_active=False, end_date=date.today())
    )
    await db.execute(
        update(UserRole)
        .where(UserRole.user_id == user_id, UserRole.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    )

    await db.commit()
    if old_avatar_key:
        upload_service.delete_avatar_file(old_avatar_key)


async def remove_avatar(db: AsyncSession, user_id: uuid.UUID) -> tuple[User, list[Role]]:
    user = await _get_user_or_404(db, user_id)
    old_key = user.avatar_key
    user.avatar_key = None
    await db.commit()
    await db.refresh(user)
    if old_key:
        upload_service.delete_avatar_file(old_key)
    return user, await active_roles_for(db, user_id)
