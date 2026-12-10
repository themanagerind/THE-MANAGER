"""property_delete_requests

Revision ID: 0036_property_delete_requests
Revises: 0035_society_structure_type
Create Date: 2026-12-10

User-requested: Platform Owner deleting a Bungalow house/floor-property
from the "Add a floor to an existing house" tool now needs sign-off from
the society's Admin, and — only if one is actually scoped to that Row —
its Sub-admin, before the delete actually happens. Reuses
role_request_status_enum (already PENDING/APPROVED/REJECTED, exactly what
this needs) rather than a new enum type, so this is one ordinary
transactional migration (no ALTER TYPE ... ADD VALUE involved).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0036_property_delete_requests"
down_revision: Union[str, None] = "0035_society_structure_type"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "property_delete_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.id"), nullable=False),
        # Not ForeignKeys — this row outlives the Property once deletion finalizes.
        sa.Column("property_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("location_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("house_number", sa.String(50), nullable=False),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", sa.Enum(name="role_request_status_enum", create_type=False),
            nullable=False, server_default="PENDING",
        ),
        sa.Column("admin_approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("admin_approved", sa.Boolean, nullable=True),
        sa.Column("admin_decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("admin_decision_reason", sa.Text, nullable=True),
        sa.Column("sub_admin_approval_required", sa.Boolean, nullable=False),
        sa.Column("sub_admin_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("sub_admin_approved", sa.Boolean, nullable=True),
        sa.Column("sub_admin_decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sub_admin_decision_reason", sa.Text, nullable=True),
    )
    op.create_index("ix_property_delete_requests_society_id", "property_delete_requests", ["society_id"])
    op.create_index("ix_property_delete_requests_property_id", "property_delete_requests", ["property_id"])


def downgrade() -> None:
    op.drop_index("ix_property_delete_requests_property_id", table_name="property_delete_requests")
    op.drop_index("ix_property_delete_requests_society_id", table_name="property_delete_requests")
    op.drop_table("property_delete_requests")
