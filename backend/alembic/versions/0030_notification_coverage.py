"""notification_type_enum: add COMPLAINT_ASSIGNED/COMPLAINT_STATUS_CHANGED/AMENITY_BOOKING_DECIDED/EXPENSE_BILL_DECIDED

Revision ID: 0030_notification_coverage
Revises: 0029_admin_mapping_audit
Create Date: 2026-12-05

Audit finding: notifications only ever existed for the visitor module
(VISITOR_ENTERED/VISITOR_WALK_IN_REQUEST) and the overdue-dues cron —
every other decision/approval/assignment flow added since then left the
affected party uninformed. Adds the four highest-impact gaps found:
a Manager assigned a complaint, a Resident whose complaint's status
changes, a Resident whose amenity booking is approved/rejected, and a
Manager whose draft expense bill is approved/rejected.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0030_notification_coverage"
down_revision: Union[str, None] = "0029_admin_mapping_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'COMPLAINT_ASSIGNED'")
    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'COMPLAINT_STATUS_CHANGED'")
    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'AMENITY_BOOKING_DECIDED'")
    op.execute("ALTER TYPE notification_type_enum ADD VALUE IF NOT EXISTS 'EXPENSE_BILL_DECIDED'")


def downgrade() -> None:
    # Postgres has no DROP VALUE for enums — same reasoning as migration
    # 0022/0018: not worth rebuilding the type for a downgrade path.
    pass
