"""Manager login approval per phone (user-requested) — see
app/models/devices.py and device_login_service."""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

DeviceLoginStatus = Literal["PENDING", "APPROVED", "DENIED", "EXPIRED", "REVOKED"]
ApprovalMode = Literal["NEW_DEVICE", "EVERY_LOGIN"]


class LoginPendingOut(BaseModel):
    """Returned instead of tokens while the Admin/Sub-admin hasn't allowed
    this phone yet. The app polls /auth/login-requests/status with
    poll_token until it turns APPROVED (tokens come back then)."""

    pending: Literal[True] = True
    request_id: uuid.UUID
    poll_token: str
    society_name: str | None
    expires_at: datetime


class LoginRequestTokenIn(BaseModel):
    poll_token: str


class LoginRequestOut(BaseModel):
    """Admin/Sub-admin view of one request (bell / Staff page)."""

    id: uuid.UUID
    user_id: uuid.UUID
    manager_name: str
    device_label: str
    status: DeviceLoginStatus
    requested_at: datetime
    expires_at: datetime


class LoginDecisionIn(BaseModel):
    approve: bool


class StaffDeviceOut(BaseModel):
    id: uuid.UUID
    device_label: str
    status: DeviceLoginStatus
    requested_at: datetime
    decided_at: datetime | None
    decided_by_name: str | None
    last_used_at: datetime | None


class LoginSettingsOut(BaseModel):
    manager_login_approval: ApprovalMode


class LoginSettingsIn(BaseModel):
    manager_login_approval: ApprovalMode
