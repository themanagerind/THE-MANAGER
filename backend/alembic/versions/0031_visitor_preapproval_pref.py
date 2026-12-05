"""property_residents: add requires_pre_approved_visitors_only

Revision ID: 0031_visitor_preapproval_pref
Revises: 0030_notification_coverage
Create Date: 2026-12-05

User-requested: a Resident can opt in, on their own active property
link, to "only let in visitors I've pre-approved". The existing Guard
walk-in flow (notify every active Resident, wait for Allow/Deny) is
unchanged either way — this is a Guard-facing warning surfaced at
flat-lookup time (visitor_service.lookup_flat_for_guard), not a new
enforcement path.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0031_visitor_preapproval_pref"
down_revision: Union[str, None] = "0030_notification_coverage"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "property_residents",
        sa.Column(
            "requires_pre_approved_visitors_only", sa.Boolean(), nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("property_residents", "requires_pre_approved_visitors_only")
