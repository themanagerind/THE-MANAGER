"""maintenance_dues: add manual-settlement columns; account_entries: add
related_maintenance_due_id + VACANT_DUE_SETTLEMENT source value

Revision ID: 0039_vacant_due_settlement
Revises: 0038_walkin_visitor_mobile
Create Date: 2026-12-11

User-requested: a vacant property (zero active Residents) has nobody who
can submit a payment against its maintenance due — POST /payments is
Resident-only and requires the submitter to be an actively-linked
Resident of that exact property, which a vacant property can never have.
This gives Admin a settlement path for exactly that case: record that the
(non-resident) owner paid in person (cash/UPI), without going through the
Resident Payment flow or Payment.resident_id (NOT NULL — deliberately not
widened here, since it underpins the wallet-credit and payment-proof
access-control code for every real Resident payment).

Split into its own migration ahead of 0040 (which adds the CHECK
constraints that reference the new enum value) — Postgres refuses to let
a brand-new enum value be used, even inside a CHECK constraint
expression, within the same transaction that added it (same reasoning as
migrations 0033/0034's RAZORPAY split).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0039_vacant_due_settlement"
down_revision: Union[str, None] = "0038_walkin_visitor_mobile"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE entry_source_enum ADD VALUE IF NOT EXISTS 'VACANT_DUE_SETTLEMENT'")

    op.add_column(
        "maintenance_dues", sa.Column("manually_settled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "maintenance_dues",
        sa.Column("manually_settled_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
    )
    op.add_column(
        "maintenance_dues",
        sa.Column(
            "manual_settlement_method", sa.Enum(name="payment_method_enum", create_type=False), nullable=True,
        ),
    )
    op.add_column(
        "maintenance_dues", sa.Column("manual_settlement_note", sa.String(255), nullable=True)
    )

    op.add_column(
        "account_entries",
        sa.Column(
            "related_maintenance_due_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("maintenance_dues.id"), nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("account_entries", "related_maintenance_due_id")
    op.drop_column("maintenance_dues", "manual_settlement_note")
    op.drop_column("maintenance_dues", "manual_settlement_method")
    op.drop_column("maintenance_dues", "manually_settled_by")
    op.drop_column("maintenance_dues", "manually_settled_at")
    # Postgres has no DROP VALUE for enums — removing VACANT_DUE_SETTLEMENT
    # would require rebuilding the type; not worth the churn for a
    # downgrade path (same reasoning as migration 0022/0033).
