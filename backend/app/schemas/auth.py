"""
Auth request/response schemas.

Login flow (Section 2.1 identity model):
  1. POST /auth/otp/request  {mobile}                -> OTP sent
  2. POST /auth/otp/verify   {mobile, otp}            ->
       - if exactly one account matches this mobile -> tokens issued directly
       - if multiple accounts match (same mobile used across >1 society,
         or a society account + Platform Owner) -> AccountChoice[] returned,
         client must call /auth/select-account next
  3. POST /auth/select-account {mobile, otp_session_token, user_id} -> tokens
"""
import uuid

from pydantic import BaseModel, Field

from app.models.enums import Role
from app.schemas.device_login import LoginPendingOut


class OTPRequestIn(BaseModel):
    mobile: str


class OTPRequestOut(BaseModel):
    message: str = "OTP sent"
    # Echoed only in development, or while SHOW_OTP_ON_SCREEN is on (a
    # temporary switch for before SMS delivery is fully active). Never
    # populated otherwise.
    dev_otp: str | None = None


class DeviceFields(BaseModel):
    """Which phone is logging in — needed for Manager accounts, whose login
    the Admin/Sub-admin must allow once per phone (user-requested)."""

    device_id: str | None = Field(default=None, min_length=8, max_length=64)
    device_label: str | None = Field(default=None, max_length=120)


class OTPVerifyIn(DeviceFields):
    mobile: str
    otp: str


class AccountChoice(BaseModel):
    user_id: uuid.UUID
    society_id: uuid.UUID | None
    society_name: str | None
    full_name: str
    roles: list[Role]
    # True for a Manager account whose login on this phone still needs the
    # Admin/Sub-admin to Allow it.
    needs_approval: bool = False
    # GET /auth/my-accounts only: the account this session is logged into,
    # and — for the "Switch society" menu / "My societies" page — what's
    # waiting there. Left empty for a society this phone isn't allowed on.
    is_current: bool = False
    unread_count: int | None = None
    open_complaints: int | None = None
    open_todos: int | None = None


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    active_role: Role
    available_roles: list[Role]


class OTPVerifyOut(BaseModel):
    """Either `tokens` is set (single unambiguous account) or `accounts` is
    set (caller must disambiguate via /auth/select-account) — never both."""

    tokens: TokenOut | None = None
    accounts: list[AccountChoice] | None = None
    otp_session_token: str | None = None  # short-lived, proves OTP already verified
    # Single Manager account on a phone not yet allowed: wait for approval.
    pending: LoginPendingOut | None = None


class LoginRequestStatusOut(BaseModel):
    status: str
    society_name: str | None = None
    expires_at: str | None = None
    tokens: TokenOut | None = None


class CurrentUserOut(BaseModel):
    """GET /auth/me's response — deliberately NOT the same object as
    app.core.security.CurrentUser (audit finding): that internal DI type
    also carries access_jti/access_exp/session_started_at (the blocklist
    key and absolute-session-age bookkeeping), which have no business
    being handed to the client that already holds the token they're
    derived from — distinct from "can be decoded from the JWT anyway" in
    that there's still no reason to put them in a JSON response body
    clients/logs/XHR history will casually carry around."""

    user_id: uuid.UUID
    society_id: uuid.UUID | None
    active_role: Role
    available_roles: list[Role]


class SelectAccountIn(DeviceFields):
    otp_session_token: str
    user_id: uuid.UUID


class SwitchRoleIn(BaseModel):
    active_role: Role
    # Required (audit finding) — auth_service.switch_role consumes this
    # exact refresh token's jti and issues a fresh one in the same step,
    # so the pre-switch token can never be left orphaned and un-revocable.
    refresh_token: str


class RefreshTokenIn(BaseModel):
    refresh_token: str


class BatchLoginRequestIn(DeviceFields):
    """"Ask approval for all": one OTP, one request per society (user-requested)."""

    otp_session_token: str
    user_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)


class BatchLoginItem(BaseModel):
    user_id: uuid.UUID
    society_name: str | None
    # READY = this phone is already allowed there (log straight in);
    # PENDING = a request went to that society's Admin/Sub-admins.
    status: str
    poll_token: str | None = None
    expires_at: str | None = None


class SwitchAccountIn(DeviceFields):
    """Move to another account on the same mobile without a new OTP."""

    user_id: uuid.UUID
    refresh_token: str
