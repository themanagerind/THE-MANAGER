"""Amenity schemas — Section 20."""
import uuid
from datetime import date, datetime, time

from pydantic import BaseModel, Field, model_validator

from app.models.enums import BookingStatus


class AmenityCreateIn(BaseModel):
    name: str = Field(max_length=150)  # matches Amenity.name's VARCHAR(150)
    description: str | None = None


class AmenityOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    name: str
    description: str | None
    is_active: bool

    model_config = {"from_attributes": True}


class AmenityBookingCreateIn(BaseModel):
    amenity_id: uuid.UUID
    property_id: uuid.UUID
    booking_date: date
    start_time: time
    end_time: time
    # Offline-queue dedupe key (Section 37 pattern) — a queued create
    # replayed after already succeeding is a safe 409, not a duplicate.
    idempotency_key: uuid.UUID

    @model_validator(mode="after")
    def _time_range(self) -> "AmenityBookingCreateIn":
        if self.start_time >= self.end_time:
            raise ValueError("start_time must be before end_time")
        return self


class AmenityBookingOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    amenity_id: uuid.UUID
    property_id: uuid.UUID
    resident_id: uuid.UUID
    booking_date: date
    start_time: time
    end_time: time
    status: BookingStatus
    approved_by: uuid.UUID | None
    created_at: datetime
    # User-requested: the Admin's bookings list only showed date/time/status,
    # so it wasn't possible to tell what was being approved. Filled in by
    # amenity_service.bookings_out.
    amenity_name: str | None = None
    property_house_number: str | None = None
    location_name: str | None = None
    resident_name: str | None = None

    model_config = {"from_attributes": True}


class AmenityBookingDecisionIn(BaseModel):
    approve: bool


class AmenitySlotOut(BaseModel):
    """A taken slot on a given amenity/date — no resident_id: a Resident
    checking availability should see a slot is booked, not who booked it."""
    start_time: time
    end_time: time
    status: BookingStatus

    model_config = {"from_attributes": True}
