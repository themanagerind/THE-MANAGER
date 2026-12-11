"""visitor_walk_in_requests: add visitor_mobile

Revision ID: 0038_walkin_visitor_mobile
Revises: 0037_notice_image
Create Date: 2026-12-11

User-requested: the Guard's walk-in form never captured the visitor's
mobile number at all — the Guard's/Admin's visitor tables already have a
Mobile column, it was just always blank for a walk-in-logged visitor.
Nullable, no backfill needed for existing rows.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0038_walkin_visitor_mobile"
down_revision: Union[str, None] = "0037_notice_image"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("visitor_walk_in_requests", sa.Column("visitor_mobile", sa.String(15), nullable=True))


def downgrade() -> None:
    op.drop_column("visitor_walk_in_requests", "visitor_mobile")
