"""users: add deletion_requested_at, data_purged_at

Revision ID: 0032_deletion_retention
Revises: 0031_visitor_preapproval_pref
Create Date: 2026-12-08

User-requested: Delete Account now keeps the account locked out
immediately (status -> INACTIVE, as before) but defers the actual PII
anonymization for a retention window (see scripts/purge_deleted_accounts.py
and user_service.delete_own_account/purge_overdue_deleted_accounts), to
match the society's own record-keeping obligations under its governing
Co-operative Societies Act/bye-laws before erasing personal data.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0032_deletion_retention"
down_revision: Union[str, None] = "0031_visitor_preapproval_pref"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("data_purged_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "data_purged_at")
    op.drop_column("users", "deletion_requested_at")
