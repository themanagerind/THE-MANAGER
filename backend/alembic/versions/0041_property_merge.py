"""properties: add merged_into_id (two houses billed and drawn as one)

Revision ID: 0041_property_merge
Revises: 0040_vacant_due_settlement_ck
Create Date: 2026-12-11

User-requested: merge two Bungalow houses into one unit — drawn inside
a single outline on the Structure diagram, and only the main house gets
a monthly maintenance bill. Nullable from the start (no house is merged
today), no backfill, no new enum — one ordinary transactional migration.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0041_property_merge"
down_revision: Union[str, None] = "0040_vacant_due_settlement_ck"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("properties", sa.Column("merged_into_id", postgresql.UUID(as_uuid=True), nullable=True))
    # Composite, like fk_properties_society_location: a house can only be
    # merged into another house of the same society.
    op.create_foreign_key(
        "fk_properties_merged_into", "properties", "properties",
        ["society_id", "merged_into_id"], ["society_id", "id"],
    )
    op.create_check_constraint("ck_properties_not_merged_into_self", "properties", "merged_into_id <> id")
    op.create_index("ix_properties_merged_into_id", "properties", ["merged_into_id"])


def downgrade() -> None:
    op.drop_index("ix_properties_merged_into_id", table_name="properties")
    op.drop_constraint("ck_properties_not_merged_into_self", "properties", type_="check")
    op.drop_constraint("fk_properties_merged_into", "properties", type_="foreignkey")
    op.drop_column("properties", "merged_into_id")
