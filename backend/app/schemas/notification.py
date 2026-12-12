"""Resident notification schemas — Phase 1 in-app notifications
(user-requested). No input/create schema: rows are only ever created
server-side by notification_service.generate_overdue_notifications
(the cron script), never directly by a client."""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import NotificationType, SubscriptionPlatform, WalkInRequestStatus


class ResidentNotificationOut(BaseModel):
    id: uuid.UUID
    type: NotificationType
    title: str
    message: str
    related_due_id: uuid.UUID | None
    is_read: bool
    created_at: datetime
    # Walk-in "Visitor at the gate" notifications only: which request, and
    # its live status — the bell shows Allow/Deny while it's PENDING.
    walk_in_request_id: uuid.UUID | None = None
    walk_in_status: WalkInRequestStatus | None = None
    # Manager login requests (Admin/Sub-admin bell): which request and its
    # live status — Allow/Deny shows while it's PENDING.
    login_request_id: uuid.UUID | None = None
    login_request_status: str | None = None

    model_config = {"from_attributes": True}


class UnreadCountOut(BaseModel):
    count: int


class PushSubscribeIn(BaseModel):
    """`subscription` is the browser's raw PushSubscription.toJSON() —
    {endpoint, keys: {p256dh, auth}} — stored opaque (Text column) and
    only ever read back by push_service, never interpreted here."""

    subscription: dict
    platform: SubscriptionPlatform = SubscriptionPlatform.WEB
    # This phone's app device id (optional; older clients don't send it).
    device_id: str | None = Field(default=None, max_length=64)
