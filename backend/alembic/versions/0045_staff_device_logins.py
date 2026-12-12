"""Manager login approval per phone

Revision ID: 0045_staff_device_logins
Revises: 0044_manual_settlement_payer
Create Date: 2026-12-12

User-requested: a Manager logging in on a phone the society hasn't
approved waits for the Admin or a Sub-admin to Allow it, and approving a
new phone signs the old one out. New table + a society setting
(NEW_DEVICE default / EVERY_LOGIN) + a bell link for the request + one
notification type. No backfill: existing Manager sessions simply need
one approval on their next login.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0045_staff_device_logins"
down_revision: Union[str, None] = "0044_manual_settlement_payer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "staff_device_logins",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.id"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("device_id", sa.String(64), nullable=False),
        sa.Column("device_label", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'DENIED', 'EXPIRED', 'REVOKED')",
            name="ck_staff_device_logins_status",
        ),
    )
    op.create_index("ix_staff_device_logins_user_device", "staff_device_logins", ["user_id", "device_id"])
    op.create_index("ix_staff_device_logins_society_status", "staff_device_logins", ["society_id", "status"])

    op.add_column(
        "societies",
        sa.Column("manager_login_approval", sa.String(16), nullable=False, server_default="NEW_DEVICE"),
    )

    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'MANAGER_LOGIN_REQUEST'")
    op.add_column(
        "resident_notifications",
        sa.Column("login_request_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_resident_notifications_login_request", "resident_notifications", "staff_device_logins",
        ["login_request_id"], ["id"],
    )
    op.create_index("ix_resident_notifications_login_request_id", "resident_notifications", ["login_request_id"])


def downgrade() -> None:
    # The enum value stays (Postgres can't drop one); nothing references it
    # once the rows below are gone.
    op.execute("DELETE FROM resident_notifications WHERE login_request_id IS NOT NULL")
    op.drop_index("ix_resident_notifications_login_request_id", table_name="resident_notifications")
    op.drop_constraint("fk_resident_notifications_login_request", "resident_notifications", type_="foreignkey")
    op.drop_column("resident_notifications", "login_request_id")
    op.drop_column("societies", "manager_login_approval")
    op.drop_index("ix_staff_device_logins_society_status", table_name="staff_device_logins")
    op.drop_index("ix_staff_device_logins_user_device", table_name="staff_device_logins")
    op.drop_table("staff_device_logins")
