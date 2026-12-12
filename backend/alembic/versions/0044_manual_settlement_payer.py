"""maintenance_dues: who actually paid a manually settled (vacant) due

Revision ID: 0044_manual_settlement_payer
Revises: 0043_resident_report_settings
Create Date: 2026-12-12

User-requested: when Admin marks a vacant house's bill paid by hand, the
system only kept who recorded it (manually_settled_by) and an optional
note — not who actually handed over the money. New nullable columns;
rows settled before this stay NULL (nothing to backfill from).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0044_manual_settlement_payer"
down_revision: Union[str, None] = "0043_resident_report_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("maintenance_dues", sa.Column("manual_settlement_payer_name", sa.String(150), nullable=True))
    op.add_column("maintenance_dues", sa.Column("manual_settlement_payer_mobile", sa.String(15), nullable=True))


def downgrade() -> None:
    op.drop_column("maintenance_dues", "manual_settlement_payer_mobile")
    op.drop_column("maintenance_dues", "manual_settlement_payer_name")
