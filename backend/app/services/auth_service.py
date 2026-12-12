"""
Auth service — orchestrates the OTP verify -> (single account | choose
account) -> token issuance flow, and role switching.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today_ist
from app.core.security import (
    DEVICE_SIGNED_OUT,
    CurrentUser,
    create_access_token,
    create_otp_session_token,
    create_refresh_token,
    decode_otp_session_token,
    decode_token,
    device_is_approved,
    revoke_access_token,
)
from app.models.enums import (
    ComplaintStatus,
    Role,
    SocietyStatus,
    TodoStatus,
    UserStatus,
)
from app.models.identity import Society, User, UserRole
from app.models.notifications import ResidentNotification
from app.models.operations import Complaint, ManagerTodo
from app.schemas.auth import (
    AccountChoice,
    BatchLoginItem,
    LoginRequestStatusOut,
    OTPVerifyOut,
    TokenOut,
)
from app.schemas.device_login import LoginPendingOut
from app.services import device_login_service, token_service

# User-requested: the 12-hour absolute session cap applies to Platform
# Owner only for now — Admin and Sub-admin were disabled from this set
# (were both included briefly; see git history) pending further
# discussion, so a 12h-old Admin/Sub-admin session still refreshes freely
# like Manager/Guard/Resident. Only Platform Owner is capped below.
_PRIVILEGED_ROLES = {Role.PLATFORM_OWNER}
_PRIVILEGED_SESSION_CAP = timedelta(hours=12)


async def _society_is_active(db: AsyncSession, society_id: uuid.UUID | None) -> bool:
    if society_id is None:
        return True  # Platform Owner rows have no society
    society = (
        await db.execute(select(Society).where(Society.id == society_id))
    ).scalar_one_or_none()
    return society is not None and society.status == SocietyStatus.ACTIVE


async def _active_roles_for(db: AsyncSession, user_id: uuid.UUID) -> list[Role]:
    rows = (
        await db.execute(
            select(UserRole).where(UserRole.user_id == user_id, UserRole.revoked_at.is_(None))
        )
    ).scalars().all()
    return [Role(r.role) for r in rows]


def _default_active_role(roles: list[Role]) -> Role:
    # Pick a sensible default landing mode; RESIDENT last so an Admin/Sub-admin
    # lands in their management dashboard by default, not Resident mode.
    priority = [
        Role.PLATFORM_OWNER, Role.ADMIN, Role.SUB_ADMIN,
        Role.MANAGER, Role.SECURITY_GUARD, Role.RESIDENT,
    ]
    for p in priority:
        if p in roles:
            return p
    raise HTTPException(status.HTTP_403_FORBIDDEN, "User has no active roles")


async def issue_tokens_for(
    db: AsyncSession, user: User, session_started_at: datetime | None = None, device_id: str | None = None,
) -> TokenOut:
    """`session_started_at` left as None means a fresh login — the session
    clock starts now. A caller carrying forward an existing session
    (rotate_refresh_token) passes the original value through instead, so
    the 12-hour privileged-role cap measures from the real login."""
    roles = await _active_roles_for(db, user.id)
    if not roles:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account has no active roles")
    active = _default_active_role(roles)
    started = session_started_at or datetime.now(timezone.utc)
    jti = await token_service.issue_jti(user.id, started)
    return TokenOut(
        access_token=create_access_token(user.id, user.society_id, active, roles, started, device_id),
        refresh_token=create_refresh_token(user.id, jti, device_id),
        active_role=active,
        available_roles=roles,
    )


def _device_label(label: str | None) -> str:
    return (label or "").strip()[:120] or "Unknown phone"


async def _login(
    db: AsyncSession, user: User, device_id: str | None, device_label: str | None,
) -> TokenOut | LoginPendingOut:
    """Manager accounts (user-requested): a phone the society hasn't
    allowed yet — or every login, in EVERY_LOGIN mode — waits for the
    Admin/Sub-admin. Everyone else logs straight in, as before."""
    roles = await _active_roles_for(db, user.id)
    if not device_login_service.needs_device_approval(roles):
        return await issue_tokens_for(db, user)
    if not device_id:
        raise HTTPException(422, "Please refresh or update the app to log in as Manager")
    if await device_login_service.requires_approval(db, user, device_id):
        return await device_login_service.create_request(db, user, device_id, _device_label(device_label))
    await device_login_service.touch_approved(db, user.id, device_id)
    tokens = await issue_tokens_for(db, user, device_id=device_id)
    await db.commit()
    return tokens


async def resolve_login(
    db: AsyncSession, mobile: str, device_id: str | None = None, device_label: str | None = None,
) -> OTPVerifyOut:
    """Called after OTP is verified. Finds every ACTIVE user row for this
    mobile (Section 2.1: may be >1 across societies + Platform Owner) and
    either issues tokens directly or returns a disambiguation list."""
    users = (
        await db.execute(
            select(User)
            .outerjoin(Society, User.society_id == Society.id)
            .where(
                User.mobile == mobile,
                User.status == UserStatus.ACTIVE,
                or_(User.society_id.is_(None), Society.status == SocietyStatus.ACTIVE),
            )
        )
    ).scalars().all()

    if not users:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No active account for this mobile")

    if len(users) == 1:
        result = await _login(db, users[0], device_id, device_label)
        if isinstance(result, LoginPendingOut):
            return OTPVerifyOut(pending=result)
        return OTPVerifyOut(tokens=result)

    # Multiple accounts — disambiguate (Section 2.1: no shared cross-society
    # identity, so this mobile legitimately belongs to >1 separate user row).
    choices: list[AccountChoice] = []
    for u in users:
        society_name = None
        if u.society_id:
            soc = (
                await db.execute(select(Society).where(Society.id == u.society_id))
            ).scalar_one_or_none()
            society_name = soc.name if soc else None
        roles = await _active_roles_for(db, u.id)
        needs_approval = device_login_service.needs_device_approval(roles) and await device_login_service.requires_approval(
            db, u, device_id
        )
        choices.append(
            AccountChoice(
                user_id=u.id, society_id=u.society_id, society_name=society_name,
                full_name=u.full_name, roles=roles, needs_approval=needs_approval,
            )
        )
    return OTPVerifyOut(accounts=choices, otp_session_token=create_otp_session_token(mobile))


async def select_account(
    db: AsyncSession, otp_session_token: str, user_id: uuid.UUID,
    device_id: str | None = None, device_label: str | None = None,
) -> TokenOut | LoginPendingOut:
    mobile = decode_otp_session_token(otp_session_token)
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or user.mobile != mobile or user.status != UserStatus.ACTIVE:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid account selection")
    if not await _society_is_active(db, user.society_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Society is suspended")
    return await _login(db, user, device_id, device_label)


async def login_request_status(db: AsyncSession, poll_token: str) -> LoginRequestStatusOut:
    """Polled by the waiting phone. Once the Admin/Sub-admin allows it,
    the tokens come back here — exactly once."""
    row = await device_login_service.request_from_poll_token(db, poll_token)
    society_name = (await db.execute(select(Society.name).where(Society.id == row.society_id))).scalar_one_or_none()
    out = LoginRequestStatusOut(status=row.status, society_name=society_name, expires_at=row.expires_at.isoformat())
    if row.status == "APPROVED":
        user = (await db.execute(select(User).where(User.id == row.user_id))).scalar_one()
        if user.status != UserStatus.ACTIVE or not await _society_is_active(db, user.society_id):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This account can't log in right now")
        await device_login_service.claim_approval(db, row)
        out.tokens = await issue_tokens_for(db, user, device_id=row.device_id)
    await db.commit()
    return out


async def resend_login_request(db: AsyncSession, poll_token: str) -> LoginPendingOut:
    """"Send again" after a request expired or was denied."""
    row = await device_login_service.request_from_poll_token(db, poll_token)
    if row.status == "APPROVED":
        raise HTTPException(status.HTTP_409_CONFLICT, "Already allowed — continue to log in")
    user = (await db.execute(select(User).where(User.id == row.user_id))).scalar_one()
    if user.status != UserStatus.ACTIVE or not await _society_is_active(db, user.society_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account can't log in right now")
    return await device_login_service.create_request(db, user, row.device_id, row.device_label)


async def switch_role(
    db: AsyncSession, current: CurrentUser, new_role: Role, refresh_token: str
) -> TokenOut:
    """Context/dashboard switch only — never creates a second account, never
    touches persistent role assignments (Section 4.3).

    Consumes the caller's current refresh token and issues a fresh one —
    audit finding: this used to mint a brand-new jti without revoking the
    old one, so every role switch forked off a permanently orphaned,
    still-valid (up to 30 days) refresh token that /auth/logout could
    never reach (it only revokes the ONE jti the client currently holds).
    Anyone holding an earlier such token — e.g. via a leaked pre-switch
    token — could mint fresh sessions for the account indefinitely,
    bypassing both logout and the access-token blocklist. Now behaves
    exactly like rotate_refresh_token (atomic consume via GETDEL, same
    12-hour privileged-role cap check, session_started_at carried forward
    unchanged so a switch never resets the clock), just also changing
    active_role in the same step."""
    if new_role not in current.available_roles:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, f"Role {new_role.value} not available for this account"
        )

    payload = decode_token(refresh_token)
    if payload.get("type") != "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not a refresh token")
    if uuid.UUID(payload["sub"]) != current.user_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token does not belong to this account")
    old_jti = payload.get("jti")
    if old_jti is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Malformed refresh token")

    session_started_at = await token_service.consume_jti(current.user_id, old_jti)
    if session_started_at is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Refresh token has been revoked or already used — please log in again",
        )

    if any(r in _PRIVILEGED_ROLES for r in current.available_roles):
        if datetime.now(timezone.utc) - session_started_at > _PRIVILEGED_SESSION_CAP:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Session expired after 12 hours for this account type — please log in again",
            )

    jti = await token_service.issue_jti(current.user_id, session_started_at)
    return TokenOut(
        access_token=create_access_token(
            current.user_id, current.society_id, new_role, current.available_roles,
            session_started_at, current.device_id,
        ),
        refresh_token=create_refresh_token(current.user_id, jti, current.device_id),
        active_role=new_role,
        available_roles=current.available_roles,
    )


async def rotate_refresh_token(
    db: AsyncSession, user_id: uuid.UUID, old_jti: str, device_id: str | None = None,
) -> TokenOut:
    """Section: refresh-token rotation/revocation. Uses atomic GETDEL
    (fix, audit round-8 item 8) so two concurrent refresh calls with the
    same token can never both succeed — the second always sees it already
    consumed, closing the check-then-delete race window.

    consume_jti's return value is the session's original login time, which
    this both uses to enforce the 12-hour absolute cap for privileged
    roles (checked fresh against current DB roles, not whatever role the
    stale token last claimed) and carries forward unchanged into the new
    token pair — a refresh must never reset the session clock."""
    session_started_at = await token_service.consume_jti(user_id, old_jti)
    if session_started_at is None:
        # A Manager phone whose approval was taken away (another phone was
        # allowed, or the Admin signed it out) gets told why.
        if device_id and not await device_is_approved(db, user_id, device_id):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, DEVICE_SIGNED_OUT)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Refresh token has been revoked or already used — please log in again",
        )

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or user.status != UserStatus.ACTIVE:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found or not active")
    if not await _society_is_active(db, user.society_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Society is suspended")

    roles = await _active_roles_for(db, user_id)
    if any(r in _PRIVILEGED_ROLES for r in roles):
        if datetime.now(timezone.utc) - session_started_at > _PRIVILEGED_SESSION_CAP:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Session expired after 12 hours for this account type — please log in again",
            )

    # Manager sessions belong to one approved phone (user-requested).
    if device_login_service.needs_device_approval(roles) and (
        not device_id or not await device_is_approved(db, user_id, device_id)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, DEVICE_SIGNED_OUT)
    return await issue_tokens_for(db, user, session_started_at=session_started_at, device_id=device_id)


async def logout(
    user_id: uuid.UUID, refresh_jti: str | None, access_jti: str, access_exp: datetime
) -> None:
    """Revokes the refresh token (as before) AND blocklists the access
    token that authenticated this very logout call for its remaining
    lifetime (user-reported gap: previously an already-issued access
    token stayed usable for up to ~30 more minutes after logout, since
    only the refresh token was revoked and a JWT can't be individually
    recalled by signature alone)."""
    if refresh_jti is not None:
        await token_service.revoke_jti(user_id, refresh_jti)
    else:
        await token_service.revoke_all_for_user(user_id)
    ttl_seconds = int((access_exp - datetime.now(timezone.utc)).total_seconds())
    await revoke_access_token(access_jti, ttl_seconds)



async def _account_choice(
    db: AsyncSession, u: User, device_id: str | None, society_name: str | None, is_current: bool = False,
) -> AccountChoice:
    roles = await _active_roles_for(db, u.id)
    needs = device_login_service.needs_device_approval(roles) and await device_login_service.requires_approval(
        db, u, device_id
    )
    return AccountChoice(
        user_id=u.id, society_id=u.society_id, society_name=society_name, full_name=u.full_name,
        roles=roles, needs_approval=needs, is_current=is_current,
    )


async def _same_mobile_society_accounts(db: AsyncSession, mobile: str) -> list[tuple[User, str]]:
    """Active society accounts on this mobile in active societies. The
    Platform Owner account is left out: it is never switched into without
    a fresh OTP."""
    rows = (
        await db.execute(
            select(User, Society.name)
            .join(Society, User.society_id == Society.id)
            .where(User.mobile == mobile, User.status == UserStatus.ACTIVE, Society.status == SocietyStatus.ACTIVE)
            .order_by(Society.name)
        )
    ).all()
    return [(u, name) for u, name in rows]


async def my_accounts(db: AsyncSession, current: CurrentUser, device_id: str | None) -> list[AccountChoice]:
    """Every society account on the logged-in mobile, for the "Switch
    society" menu (user-requested)."""
    me = (await db.execute(select(User).where(User.id == current.user_id))).scalar_one()
    if me.society_id is None:
        return []
    out = []
    for u, name in await _same_mobile_society_accounts(db, me.mobile):
        choice = await _account_choice(db, u, device_id or current.device_id, name, is_current=u.id == me.id)
        if not choice.needs_approval:
            await _fill_counts(db, u, choice)
        out.append(choice)
    return out


async def _fill_counts(db: AsyncSession, user: User, choice: AccountChoice) -> None:
    """Counts only (no details) for the person's own accounts on this
    mobile — what's new / open in each society."""
    choice.unread_count = (
        await db.execute(
            select(func.count()).select_from(ResidentNotification).where(
                ResidentNotification.resident_id == user.id, ResidentNotification.is_read.is_(False)
            )
        )
    ).scalar_one()
    if Role.MANAGER in choice.roles or Role.ADMIN in choice.roles:
        choice.open_complaints = (
            await db.execute(
                select(func.count()).select_from(Complaint).where(
                    Complaint.society_id == user.society_id,
                    Complaint.status.in_((ComplaintStatus.OPEN, ComplaintStatus.IN_PROGRESS)),
                )
            )
        ).scalar_one()
    if Role.MANAGER in choice.roles:
        choice.open_todos = (
            await db.execute(
                select(func.count()).select_from(ManagerTodo).where(
                    ManagerTodo.manager_id == user.id, ManagerTodo.society_id == user.society_id,
                    ManagerTodo.status != TodoStatus.DONE, ManagerTodo.task_date <= today_ist(),
                )
            )
        ).scalar_one()


async def switch_account(
    db: AsyncSession, current: CurrentUser, user_id: uuid.UUID, refresh_token: str,
    device_id: str | None, device_label: str | None,
) -> TokenOut | LoginPendingOut:
    """"Switch society" without a new OTP: only to another active society
    account on the SAME mobile. A Manager account still needs this phone
    allowed there — otherwise a request goes to that society and the
    current session stays as it is. On success the current session's
    refresh token is revoked (it is replaced, like a role switch)."""
    if user_id == current.user_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "You're already in this account")
    payload = decode_token(refresh_token)
    if payload.get("type") != "refresh" or uuid.UUID(payload["sub"]) != current.user_id or not payload.get("jti"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token does not belong to this account")
    me = (await db.execute(select(User).where(User.id == current.user_id))).scalar_one()
    target = next((u for u, _ in await _same_mobile_society_accounts(db, me.mobile) if u.id == user_id), None)
    if target is None or me.society_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such account on your mobile number")
    if not await token_service.is_jti_valid(current.user_id, payload["jti"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token has been revoked or already used — please log in again")
    result = await _login(db, target, device_id or current.device_id, device_label)
    if isinstance(result, TokenOut):
        await token_service.revoke_jti(current.user_id, payload["jti"])
        ttl_seconds = int((current.access_exp - datetime.now(timezone.utc)).total_seconds())
        await revoke_access_token(current.access_jti, ttl_seconds)
    return result


async def request_all(
    db: AsyncSession, otp_session_token: str, user_ids: list[uuid.UUID],
    device_id: str | None, device_label: str | None,
) -> list[BatchLoginItem]:
    """"Ask approval for all" (user-requested): one request per chosen
    Manager account on this mobile; accounts this phone is already allowed
    on come back READY."""
    mobile = decode_otp_session_token(otp_session_token)
    if not device_id:
        raise HTTPException(422, "Please refresh or update the app to log in as Manager")
    accounts = {u.id: (u, name) for u, name in await _same_mobile_society_accounts(db, mobile)}
    items = []
    for uid in dict.fromkeys(user_ids):
        if uid not in accounts:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such account on your mobile number")
        user, name = accounts[uid]
        roles = await _active_roles_for(db, uid)
        if not device_login_service.needs_device_approval(roles) or not await device_login_service.requires_approval(
            db, user, device_id
        ):
            items.append(BatchLoginItem(user_id=uid, society_name=name, status="READY"))
            continue
        pending = await device_login_service.create_request(db, user, device_id, _device_label(device_label))
        items.append(
            BatchLoginItem(
                user_id=uid, society_name=name, status="PENDING", poll_token=pending.poll_token,
                expires_at=pending.expires_at.isoformat(),
            )
        )
    return items
