"""Manager/Security Guard staff endpoints — Admin-only. Both roles are
third-party hired staff (no property link, no approval wait) — see
app/services/staff_service.py."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, require_role
from app.models.enums import Role
from app.schemas.device_login import (
    LoginDecisionIn,
    LoginRequestOut,
    LoginSettingsIn,
    LoginSettingsOut,
    StaffDeviceOut,
)
from app.schemas.staff import StaffCreateIn, StaffOut
from app.services import device_login_service, staff_service

router = APIRouter(prefix="/staff", tags=["staff"])


@router.post("", response_model=StaffOut)
async def create_staff(
    body: StaffCreateIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> StaffOut:
    row = await staff_service.create_staff(
        db, current.society_id, body.full_name, body.mobile, body.email, body.role, current.user_id
    )
    return StaffOut(**row)


@router.get("", response_model=list[StaffOut])
async def list_staff(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> list[StaffOut]:
    rows = await staff_service.list_staff(db, current.society_id)
    return [StaffOut(**r) for r in rows]


# ---- Manager login approval per phone (user-requested) ----------------
# Declared before the /{user_id} routes.


@router.get("/login-requests", response_model=list[LoginRequestOut])
async def list_login_requests(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN))],
) -> list[LoginRequestOut]:
    """Pending Manager login requests — Admin or any Sub-admin can decide."""
    return [LoginRequestOut(**r) for r in await device_login_service.list_pending(db, current.society_id)]


@router.post("/login-requests/{request_id}/decision", response_model=LoginRequestOut)
async def decide_login_request(
    request_id: uuid.UUID,
    body: LoginDecisionIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN))],
) -> LoginRequestOut:
    """Allow signs the Manager's other phones out (one phone at a time)."""
    row = await device_login_service.decide(db, current.society_id, current.user_id, request_id, body.approve)
    name = await staff_service.full_name(db, row.user_id)
    return LoginRequestOut(
        id=row.id, user_id=row.user_id, manager_name=name, device_label=row.device_label, status=row.status,
        requested_at=row.requested_at, expires_at=row.expires_at,
    )


@router.get("/login-settings", response_model=LoginSettingsOut)
async def get_login_settings(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> LoginSettingsOut:
    return LoginSettingsOut(manager_login_approval=await device_login_service.approval_mode(db, current.society_id))


@router.put("/login-settings", response_model=LoginSettingsOut)
async def update_login_settings(
    body: LoginSettingsIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> LoginSettingsOut:
    """NEW_DEVICE: approval only on a phone not yet allowed. EVERY_LOGIN:
    approval on every OTP login."""
    mode = await device_login_service.set_mode(db, current.society_id, body.manager_login_approval)
    return LoginSettingsOut(manager_login_approval=mode)


@router.get("/{user_id}/devices", response_model=list[StaffDeviceOut])
async def list_manager_devices(
    user_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> list[StaffDeviceOut]:
    return [StaffDeviceOut(**r) for r in await device_login_service.list_devices(db, current.society_id, user_id)]


@router.post("/{user_id}/sign-out-everywhere", status_code=status.HTTP_204_NO_CONTENT)
async def sign_out_manager_everywhere(
    user_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> None:
    """Admin signs the Manager out of every phone (lost/stolen phone). The
    next login on any phone needs approval again."""
    await device_login_service.sign_out_everywhere(db, current.society_id, user_id)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_staff(
    user_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> None:
    await staff_service.remove_staff(db, current.society_id, user_id)
