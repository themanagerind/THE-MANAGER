"""societies: add structure_type (Flats vs Bungalow), backfilled and required

Revision ID: 0035_society_structure_type
Revises: 0034_razorpay_reference_unique
Create Date: 2026-12-10

User-requested: a society is Flats-structured (Wings/Flats) or
Bungalow-structured (Rows/Houses), never both — chosen once at creation
and fixed afterward. Reuses house_type_enum (already on
properties.house_type) rather than a new enum type, so no
ALTER TYPE ... ADD VALUE is involved here (unlike 0033's RAZORPAY
addition) and this can be one ordinary transactional migration.

Existing societies have no recorded choice, so this backfills from what
they already have on record: BUNGALOW if the society has any Row
(society_locations.location_type = 'ROW'), else FLAT — including
societies with no locations at all yet, which default to FLAT (same
default the model's Python side uses for a bare Society(...) build in
tests that don't go through the API).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0035_society_structure_type"
down_revision: Union[str, None] = "0034_razorpay_reference_unique"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "societies",
        sa.Column("structure_type", sa.Enum(name="house_type_enum", create_type=False), nullable=True),
    )
    op.execute(
        """
        UPDATE societies s
        SET structure_type = CASE
            WHEN EXISTS (
                SELECT 1 FROM society_locations sl
                WHERE sl.society_id = s.id AND sl.location_type = 'ROW'
            ) THEN 'BUNGALOW'::house_type_enum
            ELSE 'FLAT'::house_type_enum
        END
        """
    )
    op.alter_column("societies", "structure_type", nullable=False)


def downgrade() -> None:
    op.drop_column("societies", "structure_type")
