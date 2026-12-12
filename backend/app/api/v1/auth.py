"""Auth endpoints — Section 2.1 login flow + Section 4.3 role switching."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    CurrentUser,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
)
from app.models.identity import User
from app.schemas.auth import (
    AccountChoice,
    BatchLoginItem,
    BatchLoginRequestIn,
    CurrentUserOut,
    LoginRequestStatusOut,
    OTPRequestIn,
    OTPRequestOut,
    OTPVerifyIn,
    OTPVerifyOut,
    RefreshTokenIn,
    SelectAccountIn,
    SwitchAccountIn,
    SwitchRoleIn,
    TokenOut,
)
from app.schemas.device_login import LoginPendingOut, LoginRequestTokenIn
from app.services import auth_service
from app.services.otp_service import request_otp, verify_otp
from app.services.sms_service import send_otp_sms

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()


@router.post("/otp/request", response_model=OTPRequestOut)
async def request_otp_endpoint(body: OTPRequestIn, request: Request) -> OTPRequestOut:
    client_ip = request.client.host if request.client else "unknown"
    otp = await request_otp(body.mobile, client_ip)
    # Sends via Twilio when configured, otherwise logs (see sms_service).
    await send_otp_sms(body.mobile, otp)
    # Echo the OTP so login works without a working SMS gateway: always in
    # development, and in other environments only while the temporary
    # SHOW_OTP_ON_SCREEN flag is on (see Settings.show_otp_on_screen).
    if settings.environment == "development" or settings.show_otp_on_screen:
        return OTPRequestOut(dev_otp=otp)
    return OTPRequestOut()


@router.post("/otp/verify", response_model=OTPVerifyOut)
async def verify_otp_endpoint(
    body: OTPVerifyIn, request: Request, db: Annotated[AsyncSession, Depends(get_db)]
) -> OTPVerifyOut:
    client_ip = request.client.host if request.client else "unknown"
    if not await verify_otp(body.mobile, body.otp, client_ip):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired OTP")
    return await auth_service.resolve_login(db, body.mobile, body.device_id, body.device_label)


@router.post("/select-account", response_model=TokenOut | LoginPendingOut)
async def select_account_endpoint(
    body: SelectAccountIn, db: Annotated[AsyncSession, Depends(get_db)]
) -> TokenOut | LoginPendingOut:
    """Tokens, or — for a Manager on a phone the society hasn't allowed —
    a pending login request to poll (user-requested)."""
    return await auth_service.select_account(
        db, body.otp_session_token, body.user_id, body.device_id, body.device_label
    )


@router.post("/login-requests/batch", response_model=list[BatchLoginItem])
async def batch_login_request_endpoint(
    body: BatchLoginRequestIn, db: Annotated[AsyncSession, Depends(get_db)]
) -> list[BatchLoginItem]:
    """"Ask approval for all" — one request per chosen society account on
    the OTP-verified mobile (user-requested). Poll each poll_token."""
    return await auth_service.request_all(db, body.otp_session_token, body.user_ids, body.device_id, body.device_label)


@router.get("/my-accounts", response_model=list[AccountChoice])
async def my_accounts_endpoint(
    current: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    device_id: str | None = Query(default=None, max_length=64),
) -> list[AccountChoice]:
    """Every society account on this mobile, for the "Switch society" menu."""
    return await auth_service.my_accounts(db, current, device_id)


@router.post("/switch-account", response_model=TokenOut | LoginPendingOut)
async def switch_account_endpoint(
    body: SwitchAccountIn,
    current: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenOut | LoginPendingOut:
    """Move to another society account on the same mobile without an OTP.
    A Manager account needs this phone allowed there first (else a pending
    request comes back and the current session is kept)."""
    return await auth_service.switch_account(
        db, current, body.user_id, body.refresh_token, body.device_id, body.device_label
    )


@router.post("/login-requests/status", response_model=LoginRequestStatusOut)
async def login_request_status_endpoint(
    body: LoginRequestTokenIn, db: Annotated[AsyncSession, Depends(get_db)]
) -> LoginRequestStatusOut:
    """Polled by a Manager's phone waiting for the Admin/Sub-admin to allow
    it. Public (the poll_token itself is the proof); tokens come back once
    APPROVED, exactly once."""
    return await auth_service.login_request_status(db, body.poll_token)


@router.post("/login-requests/resend", response_model=LoginPendingOut)
async def resend_login_request_endpoint(
    body: LoginRequestTokenIn, db: Annotated[AsyncSession, Depends(get_db)]
) -> LoginPendingOut:
    """"Send again" after the request expired or was denied (rate-limited)."""
    return await auth_service.resend_login_request(db, body.poll_token)


@router.post("/switch-role", response_model=TokenOut)
async def switch_role_endpoint(
    body: SwitchRoleIn,
    current: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenOut:
    return await auth_service.switch_role(db, current, body.active_role, body.refresh_token)


@router.post("/token/refresh", response_model=TokenOut)
async def refresh_token_endpoint(
    body: RefreshTokenIn, db: Annotated[AsyncSession, Depends(get_db)]
) -> TokenOut:
    payload = decode_token(body.refresh_token)
    if payload.get("type") != "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not a refresh token")

    user_id = uuid.UUID(payload["sub"])
    jti = payload.get("jti")
    if jti is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Malformed refresh token")
    return await auth_service.rotate_refresh_token(db, user_id, jti, payload.get("did"))


@router.post("/logout")
async def logout_endpoint(
    body: RefreshTokenIn, current: Annotated[CurrentUser, Depends(get_current_user)]
) -> dict:
    """Revokes the refresh token tied to the current session, AND
    blocklists the access token used to authenticate this call for its
    remaining lifetime (current.access_jti/access_exp) — see
    auth_service.logout. Pass refresh_token so its specific jti is
    invalidated (not every session)."""
    payload = decode_token(body.refresh_token)
    jti = payload.get("jti")
    await auth_service.logout(current.user_id, jti, current.access_jti, current.access_exp)
    return {"message": "Logged out"}


@router.post("/logout-all")
async def logout_all_endpoint(current: Annotated[CurrentUser, Depends(get_current_user)]) -> dict:
    """User-requested: "logout from all devices" — unlike /logout, takes
    no refresh_token (there's no single session to target) and revokes
    EVERY refresh token this user holds (auth_service.logout's
    refresh_jti=None branch -> token_service.revoke_all_for_user), plus
    blocklists the access token used to authenticate this very call, same
    as a normal logout. Any other device's access token keeps working
    until it naturally expires (same JWT-can't-be-individually-recalled
    constraint as a single logout) but can no longer refresh once it
    does, since its refresh token is now revoked too."""
    await auth_service.logout(current.user_id, None, current.access_jti, current.access_exp)
    return {"message": "Logged out from all devices"}


@router.get("/me", response_model=CurrentUserOut)
async def get_me(current: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUserOut:
    # Deliberately NOT `return current` (audit finding) — CurrentUser also
    # carries access_jti/access_exp/session_started_at, which have no
    # business in a JSON response body. CurrentUserOut is the public shape.
    return CurrentUserOut(
        user_id=current.user_id,
        society_id=current.society_id,
        active_role=current.active_role,
        available_roles=current.available_roles,
    )
