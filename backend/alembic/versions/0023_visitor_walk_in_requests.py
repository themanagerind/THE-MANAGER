"""visitor_walk_in_requests table + notification_type_enum: add VISITOR_WALK_IN_REQUEST

Revision ID: 0023_visitor_walk_in_requests
Revises: 0022_visitor_approval_type
Create Date: 2026-12-04

User-requested "bell": a Guard-initiated walk-in with no prior Resident
pre-approval — the Guard only has a flat number + the visitor's own
stated name, so this is a separate table from visitors (which requires
a resident_id up front) rather than a new Visitor status. Every active
Resident on that flat gets a push (handled in visitor_service, not
here) until one Allows/Denies it or it expires.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0023_visitor_walk_in_requests"
down_revision: Union[str, None] = "0022_visitor_approval_type"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    walk_in_request_status_enum = postgresql.ENUM(
        "PENDING", "ALLOWED", "DENIED", "EXPIRED", name="walk_in_request_status_enum"
    )
    walk_in_request_status_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "visitor_walk_in_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("property_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("guard_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("visitor_name", sa.String(length=150), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(
                "PENDING", "ALLOWED", "DENIED", "EXPIRED",
                name="walk_in_request_status_enum", create_type=False,
            ),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column("resolved_by_resident_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resulting_visitor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["society_id"], ["societies.id"]),
        sa.ForeignKeyConstraint(
            ["society_id", "property_id"], ["properties.society_id", "properties.id"],
            name="fk_walk_in_requests_society_property",
        ),
        sa.ForeignKeyConstraint(["guard_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["resolved_by_resident_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["resulting_visitor_id"], ["visitors.id"]),
    )

    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'VISITOR_WALK_IN_REQUEST'")


def downgrade() -> None:
    op.drop_table("visitor_walk_in_requests")
    op.execute("DROP TYPE IF EXISTS walk_in_request_status_enum")
    # Postgres has no DROP VALUE for enums — same reasoning as 0022/0018.
