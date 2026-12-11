"""resident_report_settings: Admin's On/Off switches for Residents' reports

Revision ID: 0043_resident_report_settings
Revises: 0042_notification_walk_in_link
Create Date: 2026-12-11

User-requested: Residents can see society-wide financial reports
(maintenance summary, house-wise outstanding, expenses, income/balance,
Manager performance), and the society's Admin can hide any of them. One
row per society, created on the Admin's first save; no row = every report
visible (server defaults true). New table only, no backfill.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0043_resident_report_settings"
down_revision: Union[str, None] = "0042_notification_walk_in_link"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "resident_report_settings",
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.id"), primary_key=True),
        sa.Column("show_maintenance_summary", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("show_outstanding", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("show_expenses", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("show_income_balance", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("show_manager_performance", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("resident_report_settings")
