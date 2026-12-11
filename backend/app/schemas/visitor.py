"""Visitor schemas — Section 18, transitions per Section 49.13."""
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.models.enums import HouseType, VisitorApprovalType, VisitorStatus, WalkInRequestStatus


class VisitorPreApproveIn(BaseModel):
    property_id: uuid.UUID
    # max_length matches the Visitor model's columns — see
    # ComplaintCreateIn's comment for why this matters.
    visitor_name: str = Field(max_length=150)
    visitor_mobile: str | None = Field(default=None, max_length=15)
    visit_date: date
    purpose: str | None = Field(default=None, max_length=255)
    # ONE_TIME (default): the usual single-visit flow. ALL_TIME
    # (user-requested): for a recurring visitor (domestic help, driver) —
    # approved once, Guard can mark entry/exit repeatedly after this.
    approval_type: VisitorApprovalType = VisitorApprovalType.ONE_TIME
    # Offline-queue dedupe key (Section 37 pattern) — a queued create
    # replayed after already succeeding is a safe 409, not a duplicate.
    idempotency_key: uuid.UUID


class VisitorOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    property_id: uuid.UUID
    resident_id: uuid.UUID
    visitor_name: str
    visitor_mobile: str | None
    visit_date: date
    status: VisitorStatus
    purpose: str | None
    approval_type: VisitorApprovalType
    created_at: datetime

    model_config = {"from_attributes": True}


class GuardVisitorOut(BaseModel):
    """Section 21 data-boundary: Guard sees only what's needed for
    visitor/security purposes — no financial/private resident data."""

    id: uuid.UUID
    property_house_number: str
    visitor_name: str
    visitor_mobile: str | None
    visit_date: date
    # User-requested: when this pre-approval/walk-in was actually logged
    # (date + time) — visit_date alone is just a day, no time of day.
    created_at: datetime
    status: VisitorStatus
    approval_type: VisitorApprovalType
    # For ALL_TIME visitors, status never changes from PRE_APPROVED/
    # EXPECTED, so the Guard UI can't tell entry/exit eligibility from
    # status alone the way it can for ONE_TIME — this is the derived
    # "is there an open (unexited) VisitorLog right now" flag instead.
    currently_inside: bool


class WalkInRequestOut(BaseModel):
    id: uuid.UUID
    property_house_number: str
    visitor_name: str
    status: WalkInRequestStatus
    created_at: datetime
    has_photo: bool = False
    visitor_mobile: str | None = None
    # When a still-PENDING request stops ringing and becomes EXPIRED.
    expires_at: datetime | None = None
    resolved_at: datetime | None = None


class FlatLookupOut(BaseModel):
    """Guard-side live check while typing a flat number during walk-in
    entry (Section 21 data boundary: no resident name/mobile/other PII,
    just a yes/no flag). This is the real rule POST /walk-in enforces,
    not just a cosmetic warning — see visitor_service.lookup_flat_for_guard
    and create_walk_in_request."""

    property_id: uuid.UUID
    house_number: str
    requires_pre_approval_warning: bool


class GuardFlatOut(BaseModel):
    """One row of the Guard's walk-in flat/house-number dropdown — see
    GuardFlatListOut."""

    property_id: uuid.UUID
    house_number: str
    requires_pre_approval_warning: bool


class GuardFlatListOut(BaseModel):
    """User-requested: the Guard's walk-in flow picks a flat from a
    dropdown (labeled by the society's own structure — "Flat number" for
    a FLAT society, "House number" for a BUNGALOW one) instead of
    free-typing a house number. Each flat's visitor rule is already
    computed here (see visitor_service.list_flats_for_guard) so
    selecting one shows the rule immediately — no second lookup."""

    structure_type: HouseType
    flats: list[GuardFlatOut]


class WalkInRespondIn(BaseModel):
    """Authenticated path — resident_id comes from the Resident's own JWT,
    not this body."""

    decision: Literal["ALLOW", "DENY"]


class WalkInRespondViaTokenIn(BaseModel):
    """Unauthenticated path — used by a push notification's action button
    or the in-app alarm popup fed by it, neither of which carries a JWT.
    Authorization instead comes from `token`, the per-request-per-resident
    HMAC the Resident's own push payload already included (see
    visitor_service.walk_in_response_token)."""

    resident_id: uuid.UUID
    decision: Literal["ALLOW", "DENY"]
    token: str


class VisitorLogOut(BaseModel):
    id: uuid.UUID
    visitor_id: uuid.UUID
    guard_id: uuid.UUID
    entry_at: datetime | None
    exit_at: datetime | None
    notes: str | None
    # has_photo tells the frontend whether to render a "view photo" link
    # to GET /visitors/{visitor_id}/logs/{log_id}/photo — photo_key
    # itself (a storage path) is never returned to a client.
    has_photo: bool
    entry_latitude: float | None
    entry_longitude: float | None
    exit_latitude: float | None
    exit_longitude: float | None

    model_config = {"from_attributes": True}
