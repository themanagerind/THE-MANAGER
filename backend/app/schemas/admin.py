"""Admin self-signup (for an EXISTING society) + Platform Owner approval."""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.enums import RelationshipType, UserStatus


class AdminSignupIn(BaseModel):
    """Admin self-signup under an already-existing, ACTIVE society (created
    separately by the Platform Owner). Waits for Platform Owner approval —
    mirrors ResidentSignupIn's shape, but the approver is the Platform
    Owner rather than the society's own Admin.

    `existing_property_id` + `existing_property_relationship` are REQUIRED
    (user-requested, 2026-12-11): an Admin must pick their own house at
    signup, so an Admin can't sign up for a society whose Wings/Rows and
    houses haven't been mapped by the Platform Owner yet. Same picker
    Resident signup uses (GET /societies/{id}/properties/public); signup
    grants the Section 4 ADMIN+RESIDENT dual-role. Owner or Tenant — same
    as ResidentSignupIn, a Tenant here does NOT require the property to
    already have an active Owner (Section 12 invariant); the account stays
    PENDING until Platform Owner review either way."""

    full_name: str = Field(max_length=150)
    mobile: str = Field(max_length=15)
    email: str | None = Field(default=None, max_length=255)
    society_id: uuid.UUID

    existing_property_id: uuid.UUID
    existing_property_relationship: RelationshipType


class AdminOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID | None
    full_name: str
    mobile: str
    email: str | None
    status: UserStatus
    created_at: datetime

    model_config = {"from_attributes": True}


class AdminApprovalIn(BaseModel):
    approve: bool
