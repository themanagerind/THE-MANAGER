"""notices: add image_key (optional poster/photo attachment)

Revision ID: 0037_notice_image
Revises: 0036_property_delete_requests
Create Date: 2026-12-10

User-requested: Admin/Sub-admin can attach an optional poster/photo to a
notice. Nullable from the start (every existing notice has none), no
backfill needed, no new enum type involved — one ordinary transactional
migration.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0037_notice_image"
down_revision: Union[str, None] = "0036_property_delete_requests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("notices", sa.Column("image_key", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("notices", "image_key")
