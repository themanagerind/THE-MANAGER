"""societies.admin_can_manage_properties

Revision ID: 0025_admin_mapping_toggle
Revises: 0024_visitor_photo_and_location
Create Date: 2026-12-05

User-requested: a Platform Owner can lock a society's Admin out of
adding/editing Wings/Rows/Flats themselves. Defaults True so every
existing society keeps today's behavior unchanged.

Revision id kept to 32 characters or fewer — alembic_version.version_num
is VARCHAR(32) by default (Alembic's own standard schema), and a longer
id fails with "value too long for type character varying(32)" the
moment this migration tries to record itself as applied.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0025_admin_mapping_toggle"
down_revision: Union[str, None] = "0024_visitor_photo_and_location"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "societies",
        sa.Column(
            "admin_can_manage_properties", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_column("societies", "admin_can_manage_properties")
