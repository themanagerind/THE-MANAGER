"""payment_method_enum: add RAZORPAY

Revision ID: 0033_razorpay_payment_method
Revises: 0032_deletion_retention
Create Date: 2026-12-08

User-requested, from a Play Store compliance audit finding: the existing
"Online" payment option (PaymentMethod.MOCK_ONLINE) auto-approved itself
with zero money collected — fine as a test stand-in, a real-money/
Deceptive-Behavior risk if it ever reached production. This adds the real
gateway's own payment method value; see
app/services/payment_service/razorpay_flow.py for how it's actually used,
and app/core/config.py's production boot-check, which refuses to start
without Razorpay configured.

Split from the index that uses this value (migration 0034) — Postgres
refuses "unsafe use of new value" if an enum value is used (even just in
an index's WHERE clause) in the same transaction that added it.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0033_razorpay_payment_method"
down_revision: Union[str, None] = "0032_deletion_retention"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE payment_method_enum ADD VALUE IF NOT EXISTS 'RAZORPAY'")


def downgrade() -> None:
    # Postgres has no DROP VALUE for enums — removing RAZORPAY would require
    # rebuilding the type; not worth the churn for a downgrade path (same
    # reasoning as migration 0022).
    pass
