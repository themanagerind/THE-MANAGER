"""complaints.idempotency_key

Revision ID: 0026_complaint_idempotency
Revises: 0025_admin_mapping_toggle
Create Date: 2026-12-05

Pilot for the audit finding that most frontend writes bypass the
offline-queue mechanism (CLAUDE.md Section 6 rule 5) — Complaints is the
first non-payment write converted, since a Resident is most likely to be
offline at exactly the moment they want to raise one (poor connectivity
at the gate/society). Same pattern as payments.idempotency_key
(UNIQUE(maintenance_due_id, idempotency_key)): a replay of a queued
create with the same key is a safe 409, not a duplicate complaint.
Scoped to resident_id (not property_id) since nothing else about a
complaint create is naturally unique.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026_complaint_idempotency"
down_revision: Union[str, None] = "0025_admin_mapping_toggle"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "complaints",
        sa.Column(
            "idempotency_key", postgresql.UUID(as_uuid=True), nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
    )
    op.create_unique_constraint(
        "ux_complaints_resident_idempotency", "complaints", ["resident_id", "idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint("ux_complaints_resident_idempotency", "complaints", type_="unique")
    op.drop_column("complaints", "idempotency_key")
