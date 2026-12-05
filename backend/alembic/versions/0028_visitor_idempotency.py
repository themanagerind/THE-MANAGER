"""visitors.idempotency_key

Revision ID: 0028_visitor_idempotency
Revises: 0027_amenity_booking_idempotency
Create Date: 2026-12-05

Offline-queue rollout, third write converted: a Resident pre-approving
a visitor (POST /visitors) is a plain create with no file upload (the
Guard's entry/exit/walk-in multipart endpoints are a separate, harder
case and are intentionally out of scope here). Same UNIQUE(resident_id,
idempotency_key) pattern as Payment/Complaint/AmenityBooking.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0028_visitor_idempotency"
down_revision: Union[str, None] = "0027_amenity_booking_idempotency"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "visitors",
        sa.Column(
            "idempotency_key", postgresql.UUID(as_uuid=True), nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
    )
    op.create_unique_constraint(
        "ux_visitors_resident_idempotency", "visitors", ["resident_id", "idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint("ux_visitors_resident_idempotency", "visitors", type_="unique")
    op.drop_column("visitors", "idempotency_key")
