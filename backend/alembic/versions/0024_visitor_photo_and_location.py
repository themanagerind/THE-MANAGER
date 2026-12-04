"""visitor_logs + visitor_walk_in_requests: photo_key, GPS coordinates

Revision ID: 0024_visitor_photo_and_location
Revises: 0023_visitor_walk_in_requests
Create Date: 2026-12-04

User-requested: Guard takes the visitor's photo (live in-app camera)
and the Guard's own GPS is recorded — a passive record only, nothing
reads these columns to block anything (see visitor_service). Per
visitor_log row (not per Visitor) because an ALL_TIME visitor
accumulates one log row per visit.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0024_visitor_photo_and_location"
down_revision: Union[str, None] = "0023_visitor_walk_in_requests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("visitor_logs", sa.Column("photo_key", sa.String(length=255), nullable=True))
    op.add_column("visitor_logs", sa.Column("entry_latitude", sa.Float(), nullable=True))
    op.add_column("visitor_logs", sa.Column("entry_longitude", sa.Float(), nullable=True))
    op.add_column("visitor_logs", sa.Column("exit_latitude", sa.Float(), nullable=True))
    op.add_column("visitor_logs", sa.Column("exit_longitude", sa.Float(), nullable=True))

    op.add_column("visitor_walk_in_requests", sa.Column("photo_key", sa.String(length=255), nullable=True))
    op.add_column("visitor_walk_in_requests", sa.Column("latitude", sa.Float(), nullable=True))
    op.add_column("visitor_walk_in_requests", sa.Column("longitude", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("visitor_walk_in_requests", "longitude")
    op.drop_column("visitor_walk_in_requests", "latitude")
    op.drop_column("visitor_walk_in_requests", "photo_key")

    op.drop_column("visitor_logs", "exit_longitude")
    op.drop_column("visitor_logs", "exit_latitude")
    op.drop_column("visitor_logs", "entry_longitude")
    op.drop_column("visitor_logs", "entry_latitude")
    op.drop_column("visitor_logs", "photo_key")
