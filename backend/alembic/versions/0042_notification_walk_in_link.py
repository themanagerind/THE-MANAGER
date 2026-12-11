"""resident_notifications: add walk_in_request_id (Allow/Deny from the bell)

Revision ID: 0042_notification_walk_in_link
Revises: 0041_property_merge
Create Date: 2026-12-11

User-requested: a "Visitor at the gate" bell notification told the
Resident to "Open to Allow or Deny" but had nothing to act on — it never
recorded which walk-in request it was about. Nullable (only walk-in
notifications set it; existing rows stay NULL), no backfill, one ordinary
transactional migration.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0042_notification_walk_in_link"
down_revision: Union[str, None] = "0041_property_merge"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "resident_notifications",
        sa.Column("walk_in_request_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_resident_notifications_walk_in_request", "resident_notifications", "visitor_walk_in_requests",
        ["walk_in_request_id"], ["id"],
    )
    op.create_index(
        "ix_resident_notifications_walk_in_request_id", "resident_notifications", ["walk_in_request_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_resident_notifications_walk_in_request_id", table_name="resident_notifications")
    op.drop_constraint("fk_resident_notifications_walk_in_request", "resident_notifications", type_="foreignkey")
    op.drop_column("resident_notifications", "walk_in_request_id")
