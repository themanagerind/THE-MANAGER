"""Payment approved / rejected notifications for the Resident

Revision ID: 0047_payment_decided_notify
Revises: 0046_push_subscription_device
Create Date: 2026-12-12

User-requested (business test finding): a Resident whose payment was
approved or rejected (with a reason) got no bell or push at all — they
only found out by opening the Dues page. Two notification types; the
notification links to the bill via the existing related_due_id column.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0047_payment_decided_notify"
down_revision: Union[str, None] = "0046_push_subscription_device"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'PAYMENT_APPROVED'")
    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'PAYMENT_REJECTED'")


def downgrade() -> None:
    # Postgres can't drop an enum value; remove the rows that use them so
    # the older code (which doesn't know these types) never reads one.
    op.execute("DELETE FROM resident_notifications WHERE type IN ('PAYMENT_APPROVED', 'PAYMENT_REJECTED')")
