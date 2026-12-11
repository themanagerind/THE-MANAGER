"""Complaint schemas — Section 17."""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import ComplaintStatus, LocationType


class ComplaintCreateIn(BaseModel):
    property_id: uuid.UUID
    # max_length matches the Complaint model's columns (Postgres VARCHAR
    # limits) — audit fix: without these, an oversized value used to pass
    # Pydantic validation and crash with a raw 500 at the DB insert
    # instead of a clean 422.
    category: str = Field(max_length=100)
    title: str = Field(max_length=200)
    description: str
    # Offline-queue dedupe key (Section 37 pattern) — a queued create
    # replayed after already succeeding is a safe 409, not a duplicate.
    idempotency_key: uuid.UUID


class ComplaintOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    property_id: uuid.UUID
    resident_id: uuid.UUID
    category: str
    title: str
    description: str
    status: ComplaintStatus
    created_at: datetime
    # Where the complaint comes from (user-requested): the complainant's
    # house and its Wing/Row, plus their name — so the Manager/Admin can
    # tell which building it's about. Filled in on list responses.
    property_house_number: str | None = None
    location_name: str | None = None
    location_type: LocationType | None = None
    resident_name: str | None = None

    model_config = {"from_attributes": True}


class ComplaintStatusUpdateIn(BaseModel):
    status: ComplaintStatus


class ComplaintAssignIn(BaseModel):
    assigned_to: uuid.UUID  # must hold MANAGER role (Section 49.8)


class ComplaintAssignmentOut(BaseModel):
    id: uuid.UUID
    complaint_id: uuid.UUID
    assigned_to: uuid.UUID
    assigned_by: uuid.UUID
    assigned_at: datetime
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class ComplaintRatingIn(BaseModel):
    rating: int = Field(ge=1, le=5)


class ComplaintRatingOut(BaseModel):
    id: uuid.UUID
    complaint_id: uuid.UUID
    rated_by: uuid.UUID
    manager_id: uuid.UUID
    rating: int
    created_at: datetime

    model_config = {"from_attributes": True}
