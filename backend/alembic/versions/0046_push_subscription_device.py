"""push_subscriptions.device_id — which phone a push subscription is on

Revision ID: 0046_push_subscription_device
Revises: 0045_staff_device_logins
Create Date: 2026-12-12

User-requested push fixes: a phone registers for every society account
on the same mobile that allows it, and a phone that is signed out (another
phone allowed for the Manager, or "sign out of all phones") stops getting
that account's pushes. The phone id makes the second part possible.
Nullable; existing rows stay NULL.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0046_push_subscription_device"
down_revision: Union[str, None] = "0045_staff_device_logins"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("push_subscriptions", sa.Column("device_id", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("push_subscriptions", "device_id")
