"""
Self-service profile — GET/PATCH /users/me. Every role uses the same two
functions here (a Platform Owner, Admin, Sub-admin, Manager, Resident or
Guard editing their own name/email is the same operation regardless of
which dashboard they're viewing it from), so this lives in its own small
module rather than duplicated per-role.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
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


#: User-requested retention window: the account is locked out immediately
#: on a self-delete request, but its real PII is kept on record for this
#: long (matching the society's own record-keeping expectations under its
#: governing Co-operative Societies Act/bye-laws) before it's actually
#: anonymized by purge_overdue_deleted_accounts.
DELETION_RETENTION_DAYS = 120


async def delete_own_account(db: AsyncSession, user_id: uuid.UUID) -> None:
    """DPDP Act, 2023 (India) Right to Erasure — self-service account
    deletion request. Takes effect in two stages, never a hard DELETE
    (this User row is referenced from complaints/payments/visitor
    logs/audit trails across the schema — hard-deleting would orphan a
    society's own operational and financial history, and the payment
    audit trail is deliberately immutable):

      1. Immediately (this function): status -> INACTIVE, which is
         already a hard block everywhere (auth_service.resolve_login
         won't find an INACTIVE user to log in, and
         security.get_current_user rejects an INACTIVE user's still-valid
         JWT on every subsequent request); every active property link is
         ended and every held role is revoked. deletion_requested_at is
         stamped so the retention window below starts now. The real PII
         (full_name/mobile/email/avatar_key) is deliberately left as-is —
         the mobile stays blocked from reuse in this society for the
         retention window, which is the intended tradeoff of keeping it
         on record rather than erasing it immediately.
      2. After DELETION_RETENTION_DAYS (purge_overdue_deleted_accounts,
         run by scripts/purge_deleted_accounts.py): the PII is actually
         overwritten with a non-identifying placeholder, freeing the
         mobile number up for reuse.

    Every past complaint/payment/visitor record this person is linked to
    stays exactly as it was throughout, in both stages — only whether it
    still resolves to identifiable PII when looked up changes, at stage
    2. The caller (DELETE /users/me) is responsible for blocking
    Admin/Sub-admin first (see active_roles_for) and for revoking the
    account's sessions (auth_service.logout) — this function only
    touches the User/PropertyResident/UserRole rows."""
    user = await _get_user_or_404(db, user_id)

    user.status = UserStatus.INACTIVE
    user.deletion_requested_at = datetime.now(timezone.utc)

    await db.execute(
        update(PropertyResident)
        .where(PropertyResident.resident_id == user_id, PropertyResident.is_active.is_(True))
        .values(is_active=False, end_date=clock.today_ist())
    )
    await db.execute(
        update(UserRole)
        .where(UserRole.user_id == user_id, UserRole.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    )

    await db.commit()


async def purge_overdue_deleted_accounts(
    db: AsyncSession, retention_days: int = DELETION_RETENTION_DAYS
) -> list[uuid.UUID]:
    """Stage 2 of delete_own_account (see its docstring) — actually
    anonymizes every account whose retention window has passed.
    data_purged_at (rather than string-matching the placeholder name)
    tracks which rows are already done, so re-running this is safe.
    Returns the purged user IDs (scripts/purge_deleted_accounts.py logs
    them)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    overdue = (
        await db.execute(
            select(User).where(
                User.status == UserStatus.INACTIVE,
                User.deletion_requested_at.is_not(None),
                User.deletion_requested_at <= cutoff,
                User.data_purged_at.is_(None),
            )
        )
    ).scalars().all()

    purged_ids: list[uuid.UUID] = []
    for user in overdue:
        old_avatar_key = user.avatar_key
        user.full_name = "Deleted User"
        user.mobile = f"del{user.id.hex[:12]}"
        user.email = None
        user.avatar_key = None
        user.data_purged_at = datetime.now(timezone.utc)
        if old_avatar_key:
            upload_service.delete_avatar_file(old_avatar_key)
        purged_ids.append(user.id)

    await db.commit()
    return purged_ids


async def remove_avatar(db: AsyncSession, user_id: uuid.UUID) -> tuple[User, list[Role]]:
    user = await _get_user_or_404(db, user_id)
    old_key = user.avatar_key
    user.avatar_key = None
    await db.commit()
    await db.refresh(user)
    if old_key:
        upload_service.delete_avatar_file(old_key)
    return user, await active_roles_for(db, user_id)
