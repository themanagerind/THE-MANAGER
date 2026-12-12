"""Manager login approval per phone (user-requested).

- A Manager's OTP login on a phone the society hasn't approved (or every
  login, if the society chose EVERY_LOGIN) creates a PENDING request that
  the society's Admin or any Sub-admin can Allow or Deny. It expires after
  30 minutes.
- Allowing a phone marks the Manager's other approved phones REVOKED and
  revokes their refresh tokens; get_current_user rejects any access token
  whose phone is no longer approved, so the old phone is signed out at once.
- Token issuing stays in auth_service (which calls into here), so this
  module never imports it.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from jose import JWTError, jwt
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.background import spawn_background
from app.core.config import get_settings
from app.core.rate_limit import enforce_rate_limit
from app.models.devices import StaffDeviceLogin
from app.models.enums import NotificationType, Role, UserStatus
from app.models.identity import Society, User, UserRole
from app.models.notifications import PushSubscription, ResidentNotification
from app.schemas.device_login import LoginPendingOut
from app.services import notification_service, token_service

settings = get_settings()

APPROVAL_ROLES = frozenset({Role.MANAGER})
REQUEST_TTL = timedelta(minutes=30)
# The app may poll / resend for a while after the request itself expired.
POLL_TOKEN_TTL = timedelta(hours=2)
_MAX_REQUESTS_PER_HOUR = 5


def needs_device_approval(roles: list[Role]) -> bool:
    return any(r in APPROVAL_ROLES for r in roles)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _expire_if_stale(row: StaffDeviceLogin) -> None:
    if row.status == "PENDING" and _now() > row.expires_at:
        row.status = "EXPIRED"


def make_poll_token(request_id: uuid.UUID) -> str:
    payload = {"rid": str(request_id), "type": "login_request", "exp": _now() + POLL_TOKEN_TTL}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def _request_id_from(poll_token: str) -> uuid.UUID:
    try:
        payload = jwt.decode(poll_token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This login request has expired — log in again") from exc
    if payload.get("type") != "login_request":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid login request token")
    return uuid.UUID(payload["rid"])


async def approval_mode(db: AsyncSession, society_id: uuid.UUID) -> str:
    mode = (await db.execute(select(Society.manager_login_approval).where(Society.id == society_id))).scalar_one()
    return mode or "NEW_DEVICE"


async def _approved_row(db: AsyncSession, user_id: uuid.UUID, device_id: str) -> StaffDeviceLogin | None:
    return (
        await db.execute(
            select(StaffDeviceLogin).where(
                StaffDeviceLogin.user_id == user_id,
                StaffDeviceLogin.device_id == device_id,
                StaffDeviceLogin.status == "APPROVED",
            ).limit(1)
        )
    ).scalar_one_or_none()


async def requires_approval(db: AsyncSession, user: User, device_id: str | None) -> bool:
    if not device_id or user.society_id is None:
        return True
    if await approval_mode(db, user.society_id) == "EVERY_LOGIN":
        return True
    return await _approved_row(db, user.id, device_id) is None


async def touch_approved(db: AsyncSession, user_id: uuid.UUID, device_id: str) -> None:
    row = await _approved_row(db, user_id, device_id)
    if row is not None:
        row.last_used_at = _now()


async def _approver_ids(db: AsyncSession, society_id: uuid.UUID) -> list[uuid.UUID]:
    """The society's Admin and every active Sub-admin."""
    return list(
        (
            await db.execute(
                select(User.id).distinct()
                .join(UserRole, UserRole.user_id == User.id)
                .where(
                    User.society_id == society_id, User.status == UserStatus.ACTIVE,
                    UserRole.role.in_((Role.ADMIN, Role.SUB_ADMIN)), UserRole.revoked_at.is_(None),
                )
            )
        ).scalars().all()
    )


async def _society_name(db: AsyncSession, society_id: uuid.UUID) -> str | None:
    return (await db.execute(select(Society.name).where(Society.id == society_id))).scalar_one_or_none()


async def create_request(db: AsyncSession, user: User, device_id: str, device_label: str) -> LoginPendingOut:
    """A still-open request for the same phone is reused (no second round
    of notifications), otherwise a new one is created and the Admin and
    Sub-admins are notified. Rate-limited per Manager."""
    society_id = user.society_id
    existing = (
        await db.execute(
            select(StaffDeviceLogin).where(
                StaffDeviceLogin.user_id == user.id, StaffDeviceLogin.device_id == device_id,
                StaffDeviceLogin.status == "PENDING",
            ).order_by(StaffDeviceLogin.requested_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        _expire_if_stale(existing)
    if existing is not None and existing.status == "PENDING":
        row = existing
        await db.commit()
    else:
        await enforce_rate_limit(
            f"staff_login_request:rate:{user.id}", _MAX_REQUESTS_PER_HOUR, 3600,
            "Too many login requests — try again in an hour",
        )
        now = _now()
        row = StaffDeviceLogin(
            society_id=society_id, user_id=user.id, device_id=device_id, device_label=device_label,
            status="PENDING", requested_at=now, expires_at=now + REQUEST_TTL,
        )
        db.add(row)
        await db.flush()
        title = "Manager login request"
        message = f"{user.full_name} wants to log in on {device_label}. Allow or Deny?"
        approvers = await _approver_ids(db, society_id)
        for approver_id in approvers:
            db.add(
                ResidentNotification(
                    society_id=society_id, resident_id=approver_id, type=NotificationType.MANAGER_LOGIN_REQUEST,
                    title=title, message=message, related_due_id=None, login_request_id=row.id, created_at=now,
                )
            )
        await db.commit()
        for approver_id in approvers:
            spawn_background(notification_service._push_notification(approver_id, "MANAGER_LOGIN_REQUEST", title, message))
    return LoginPendingOut(
        request_id=row.id, poll_token=make_poll_token(row.id),
        society_name=await _society_name(db, society_id), expires_at=row.expires_at,
    )


async def request_from_poll_token(db: AsyncSession, poll_token: str) -> StaffDeviceLogin:
    row = await db.get(StaffDeviceLogin, _request_id_from(poll_token))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Login request not found")
    _expire_if_stale(row)
    return row


async def claim_approval(db: AsyncSession, row: StaffDeviceLogin) -> None:
    """An approval turns into a session exactly once."""
    if row.claimed_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This approval was already used — log in again")
    now = _now()
    row.claimed_at = now
    row.last_used_at = now


async def decide(
    db: AsyncSession, society_id: uuid.UUID, decider_id: uuid.UUID, request_id: uuid.UUID, approve: bool,
) -> StaffDeviceLogin:
    row = (
        await db.execute(
            select(StaffDeviceLogin).where(StaffDeviceLogin.id == request_id, StaffDeviceLogin.society_id == society_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Login request not found in this society")
    _expire_if_stale(row)
    if row.status != "PENDING":
        await db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, f"This request is already {row.status.lower()}")
    now = _now()
    row.decided_at = now
    row.decided_by = decider_id
    if approve:
        # One phone per Manager: every other approved phone is signed out.
        await db.execute(
            update(StaffDeviceLogin)
            .where(StaffDeviceLogin.user_id == row.user_id, StaffDeviceLogin.status == "APPROVED")
            .values(status="REVOKED", revoked_at=now)
        )
        row.status = "APPROVED"
        await token_service.revoke_all_for_user(row.user_id)
        # The signed-out phones stop getting this account's pushes too; the
        # newly allowed phone registers itself again when it logs in.
        await db.execute(
            update(PushSubscription)
            .where(
                PushSubscription.user_id == row.user_id, PushSubscription.revoked_at.is_(None),
                or_(PushSubscription.device_id.is_(None), PushSubscription.device_id != row.device_id),
            )
            .values(revoked_at=now)
        )
    else:
        row.status = "DENIED"
    await db.commit()
    await db.refresh(row)
    return row


async def statuses(db: AsyncSession, request_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not request_ids:
        return {}
    rows = (await db.execute(select(StaffDeviceLogin).where(StaffDeviceLogin.id.in_(request_ids)))).scalars().all()
    out = {}
    for r in rows:
        _expire_if_stale(r)
        out[r.id] = r.status
    return out


async def list_pending(db: AsyncSession, society_id: uuid.UUID) -> list[dict]:
    rows = (
        await db.execute(
            select(StaffDeviceLogin, User.full_name)
            .join(User, User.id == StaffDeviceLogin.user_id)
            .where(StaffDeviceLogin.society_id == society_id, StaffDeviceLogin.status == "PENDING")
            .order_by(StaffDeviceLogin.requested_at.desc())
        )
    ).all()
    out = []
    for row, name in rows:
        _expire_if_stale(row)
        if row.status == "PENDING":
            out.append({
                "id": row.id, "user_id": row.user_id, "manager_name": name, "device_label": row.device_label,
                "status": row.status, "requested_at": row.requested_at, "expires_at": row.expires_at,
            })
    return out


async def _manager_in_society(db: AsyncSession, society_id: uuid.UUID, user_id: uuid.UUID) -> None:
    found = (
        await db.execute(
            select(UserRole.id).join(User, User.id == UserRole.user_id).where(
                UserRole.user_id == user_id, UserRole.role.in_(tuple(APPROVAL_ROLES)),
                User.society_id == society_id,
            ).limit(1)
        )
    ).scalar_one_or_none()
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Manager with this id in this society")


async def list_devices(db: AsyncSession, society_id: uuid.UUID, user_id: uuid.UUID) -> list[dict]:
    await _manager_in_society(db, society_id, user_id)
    decider = User.__table__.alias("decider")
    rows = (
        await db.execute(
            select(StaffDeviceLogin, decider.c.full_name)
            .outerjoin(decider, decider.c.id == StaffDeviceLogin.decided_by)
            .where(
                StaffDeviceLogin.user_id == user_id, StaffDeviceLogin.society_id == society_id,
                StaffDeviceLogin.status.in_(("APPROVED", "REVOKED")),
            )
            .order_by(StaffDeviceLogin.status.asc(), StaffDeviceLogin.decided_at.desc())
            .limit(10)
        )
    ).all()
    return [
        {
            "id": r.id, "device_label": r.device_label, "status": r.status, "requested_at": r.requested_at,
            "decided_at": r.decided_at, "decided_by_name": name, "last_used_at": r.last_used_at,
        }
        for r, name in rows
    ]


async def sign_out_everywhere(db: AsyncSession, society_id: uuid.UUID, user_id: uuid.UUID) -> int:
    await _manager_in_society(db, society_id, user_id)
    result = await db.execute(
        update(StaffDeviceLogin)
        .where(
            StaffDeviceLogin.user_id == user_id, StaffDeviceLogin.society_id == society_id,
            StaffDeviceLogin.status == "APPROVED",
        )
        .values(status="REVOKED", revoked_at=_now())
    )
    await token_service.revoke_all_for_user(user_id)
    await db.execute(
        update(PushSubscription)
        .where(PushSubscription.user_id == user_id, PushSubscription.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    await db.commit()
    return result.rowcount or 0


async def set_mode(db: AsyncSession, society_id: uuid.UUID, mode: str) -> str:
    society = await db.get(Society, society_id)
    society.manager_login_approval = mode
    await db.commit()
    return mode
