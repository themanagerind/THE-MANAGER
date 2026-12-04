"""visitors.approval_type (ONE_TIME/ALL_TIME) + notification_type_enum: add VISITOR_ENTERED

Revision ID: 0022_visitor_approval_type
Revises: 0021_showcase_prefill
Create Date: 2026-12-04

User-requested: a Resident can mark a pre-approved visitor as ALL_TIME
(recurring — domestic help, driver) instead of a single ONE_TIME visit,
so the Guard can let them in/out repeatedly without a fresh approval
each time. Also adds VISITOR_ENTERED so the Resident gets an in-app
notification when the Guard marks either kind of visitor's entry.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0022_visitor_approval_type"
down_revision: Union[str, None] = "0021_showcase_prefill"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    visitor_approval_type_enum = postgresql.ENUM("ONE_TIME", "ALL_TIME", name="visitor_approval_type_enum")
    visitor_approval_type_enum.create(op.get_bind(), checkfirst=True)
    visitor_approval_type_column = postgresql.ENUM(
        "ONE_TIME", "ALL_TIME", name="visitor_approval_type_enum", create_type=False
    )
    op.add_column(
        "visitors",
        sa.Column(
            "approval_type", visitor_approval_type_column, nullable=False, server_default="ONE_TIME"
        ),
    )

    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'VISITOR_ENTERED'")


def downgrade() -> None:
    op.drop_column("visitors", "approval_type")
    op.execute("DROP TYPE IF EXISTS visitor_approval_type_enum")
    # Postgres has no DROP VALUE for enums — removing VISITOR_ENTERED from
    # notification_type_enum would require rebuilding the type; not worth
    # the churn for a downgrade path (same reasoning as migration 0018).
