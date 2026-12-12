"""Manager login approval per phone (user-requested).

A Manager logging in on a phone this society hasn't approved yet waits
for the society's Admin or a Sub-admin to Allow it. One row per request;
the APPROVED row for (user, device_id) is what keeps that phone signed in.
Approving a new phone marks the user's other APPROVED rows REVOKED, so a
Manager is only ever signed in on one phone per society. The row also
records who decided and when, so it doubles as the audit trail.
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.mixins import UUIDPKMixin

DEVICE_LOGIN_STATUSES = ("PENDING", "APPROVED", "DENIED", "EXPIRED", "REVOKED")


class StaffDeviceLogin(Base, UUIDPKMixin):
    __tablename__ = "staff_device_logins"

    society_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("societies.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    # Random id the app keeps on the phone (localStorage on the PWA).
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # Human label for the Admin, e.g. "Chrome on Android".
    device_label: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    # Set when the approved phone picked up its tokens — the approval can
    # only be turned into a session once.
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'DENIED', 'EXPIRED', 'REVOKED')",
            name="ck_staff_device_logins_status",
        ),
        Index("ix_staff_device_logins_user_device", "user_id", "device_id"),
        Index("ix_staff_device_logins_society_status", "society_id", "status"),
    )
