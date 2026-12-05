"""societies.admin_mapping_updated_by/_at

Revision ID: 0029_admin_mapping_audit
Revises: 0028_visitor_idempotency
Create Date: 2026-12-05

Audit finding: update_admin_property_mapping_permission (the Platform-
Owner lock/unlock toggle on a society's Admin property-mapping ability,
added 2026-12-04) flipped the flag with no record of who changed it or
when — a genuine accountability gap on a security-relevant control, same
class of thing CLAUDE.md already documents as missing for sub-admin
permission changes. Lightweight "latest change" columns (same shape as
Payment.approved_by/approved_at, ExpenseBill.finalized_by/finalized_at)
rather than a full audit-log table, proportionate to a single boolean
toggle.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0029_admin_mapping_audit"
down_revision: Union[str, None] = "0028_visitor_idempotency"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "societies",
        sa.Column("admin_mapping_updated_by", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "societies",
        sa.Column("admin_mapping_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Named explicitly (and matching the model's use_alter=True) — a
    # circular FK dependency vs. users.society_id -> societies.id, which
    # SQLAlchemy's metadata.create_all/drop_all (used by the test suite)
    # can only sort topologically if this constraint is named and
    # addable/droppable via its own ALTER TABLE.
    op.create_foreign_key(
        "fk_societies_admin_mapping_updated_by", "societies", "users",
        ["admin_mapping_updated_by"], ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_societies_admin_mapping_updated_by", "societies", type_="foreignkey")
    op.drop_column("societies", "admin_mapping_updated_at")
    op.drop_column("societies", "admin_mapping_updated_by")
