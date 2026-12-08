"""payments: unique index on reference_number for RAZORPAY payments

Revision ID: 0034_razorpay_reference_unique
Revises: 0033_razorpay_payment_method
Create Date: 2026-12-08

payment_service.razorpay_flow.verify_razorpay_payment pre-checks for an
existing row with this reference_number (Razorpay's own payment id)
before inserting, to handle an idempotent replay — this index is the
actual guarantee against two concurrent /verify calls for the same
Razorpay payment both passing that check and double-crediting the
wallet/ledger. Split into its own migration (after 0033) since Postgres
refuses to let a brand-new enum value be used — even just in an index's
WHERE clause — within the same transaction that added it.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0034_razorpay_reference_unique"
down_revision: Union[str, None] = "0033_razorpay_payment_method"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX ux_payments_razorpay_reference "
        "ON payments (reference_number) "
        "WHERE payment_method = 'RAZORPAY'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ux_payments_razorpay_reference")
