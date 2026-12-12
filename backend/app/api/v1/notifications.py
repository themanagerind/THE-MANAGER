"""Resident notification endpoints — Phase 1 in-app notifications
(user-requested)."""
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.security import CurrentUser, get_current_user, require_role
from app.models.enums import Role
from app.schemas.notification import PushSubscribeIn, ResidentNotificationOut, UnreadCountOut
from app.schemas.pagination import Page, Pagination, pagination_params
from app.services import device_login_service, notification_service, visitor_service

router = APIRouter(prefix="/notifications", tags=["notifications"])

# Who has an in-app notification bell (user-requested: Managers and Admins
# were sent notifications — e.g. an expense bill decision — but had no bell
# to see them). Notifications are per user, whatever role they're viewing as.
_BELL_ROLES = (Role.RESIDENT, Role.SUB_ADMIN, Role.ADMIN, Role.MANAGER)


@router.post("/push-subscriptions", status_code=204)
async def subscribe_push(
    body: PushSubscribeIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(get_current_user)],
) -> None:
    """Any logged-in role may subscribe (push_subscriptions.user_id isn't
    Resident-only) — the walk-in "bell" is the first real sender, but the
    table was always meant to be generic (see models/notifications.py)."""
    await notification_service.save_push_subscription(
        db, current.user_id, json.dumps(body.subscription), body.platform, body.device_id or current.device_id
    )


@router.post("/push-subscriptions/unsubscribe", status_code=204)
async def unsubscribe_push(
    body: PushSubscribeIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(get_current_user)],
) -> None:
    await notification_service.revoke_push_subscription(db, current.user_id, json.dumps(body.subscription))


@router.get("/mine", response_model=Page[ResidentNotificationOut])
async def list_mine(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(*_BELL_ROLES))],
    pagination: Annotated[Pagination, Depends(pagination_params)],
) -> Page[ResidentNotificationOut]:
    notifications, total = await notification_service.list_my_notifications(
        db, current.user_id, pagination.skip, pagination.limit
    )
    statuses = await visitor_service.walk_in_statuses(
        db, [n.walk_in_request_id for n in notifications if n.walk_in_request_id is not None]
    )
    login_statuses = await device_login_service.statuses(
        db, [n.login_request_id for n in notifications if n.login_request_id is not None]
    )
    items = []
    for n in notifications:
        item = ResidentNotificationOut.model_validate(n)
        if n.walk_in_request_id is not None:
            item.walk_in_status = statuses.get(n.walk_in_request_id)
        if n.login_request_id is not None:
            item.login_request_status = login_statuses.get(n.login_request_id)
        items.append(item)
    return Page(
        items=items,
        total=total, skip=pagination.skip, limit=pagination.limit,
    )


@router.get("/unread-count", response_model=UnreadCountOut)
async def unread_count(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(*_BELL_ROLES))],
) -> UnreadCountOut:
    count = await notification_service.unread_count(db, current.user_id)
    return UnreadCountOut(count=count)


@router.patch("/{notification_id}/read", response_model=ResidentNotificationOut)
async def mark_read(
    notification_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(*_BELL_ROLES))],
) -> ResidentNotificationOut:
    notification = await notification_service.mark_read(db, current.user_id, notification_id)
    return ResidentNotificationOut.model_validate(notification)


@router.post("/mark-all-read", response_model=UnreadCountOut)
async def mark_all_read(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(*_BELL_ROLES))],
) -> UnreadCountOut:
    await notification_service.mark_all_read(db, current.user_id)
    return UnreadCountOut(count=await notification_service.unread_count(db, current.user_id))
