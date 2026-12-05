"""amenity_bookings.idempotency_key

Revision ID: 0027_amenity_booking_idempotency
Revises: 0026_complaint_idempotency
Create Date: 2026-12-05

Offline-queue rollout, second write converted after Complaints: a
Resident booking an amenity is a plain create with no file upload,
same shape as Payment/Complaint. Same UNIQUE(resident_id,
idempotency_key) pattern — a queued create replayed after it already
succeeded is a safe 409, not a duplicate booking.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027_amenity_booking_idempotency"
down_revision: Union[str, None] = "0026_complaint_idempotency"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "amenity_bookings",
        sa.Column(
            "idempotency_key", postgresql.UUID(as_uuid=True), nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
    )
    op.create_unique_constraint(
        "ux_amenity_bookings_resident_idempotency", "amenity_bookings", ["resident_id", "idempotency_key"]
    )


def downgrade() -> None:
    op.drop_constraint("ux_amenity_bookings_resident_idempotency", "amenity_bookings", type_="unique")
    op.drop_column("amenity_bookings", "idempotency_key")
