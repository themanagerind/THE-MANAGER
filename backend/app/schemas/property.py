"""Property structure schemas — Section 11 (Flat/Bungalow, Wing/Row)."""
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, model_validator

from app.models.enums import HouseType, LocationType, PropertyStatus, RoleRequestStatus


# Wing/Row names and flat/house numbers are stored in capitals, however
# they were typed (or dictated — voice input comes back lower-case): the
# dashboards always showed them upper-cased, so a lower-case value only
# surfaced on pages outside them (signup, notifications) and looked wrong.
UpperStr = Annotated[str, AfterValidator(lambda v: v.strip().upper())]


class SocietyLocationCreateIn(BaseModel):
    name: UpperStr = Field(max_length=100)  # matches SocietyLocation.name's VARCHAR(100)
    location_type: LocationType


class SocietyLocationUpdateIn(BaseModel):
    """Renaming a Wing/Row, or changing WING<->ROW — the latter is only
    allowed while no Property yet points at it (property_service.
    update_location enforces this; nothing in the DB itself would catch a
    Wing full of FLATs silently becoming a ROW)."""

    name: UpperStr = Field(max_length=100)
    location_type: LocationType


class SocietyLocationOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    name: str
    location_type: LocationType
    created_at: datetime

    model_config = {"from_attributes": True}


class PropertyCreateIn(BaseModel):
    location_id: uuid.UUID
    house_number: UpperStr = Field(max_length=50)  # matches Property.house_number's VARCHAR(50)
    house_type: HouseType
    floor_number: int | None = None

    @model_validator(mode="after")
    def _floor_required_for_flat(self) -> "PropertyCreateIn":
        # Section 11: FLAT -> floor mandatory; BUNGALOW -> floor optional.
        if self.house_type == HouseType.FLAT and self.floor_number is None:
            raise ValueError("floor_number is mandatory for FLAT")
        return self


class PropertyUpdateIn(BaseModel):
    """Correcting a typo made while mapping a society — wrong house number,
    wrong floor, or wrong Wing/Row — full replace, same convention as
    SocietyLocationUpdateIn."""

    location_id: uuid.UUID
    house_number: UpperStr = Field(max_length=50)
    house_type: HouseType
    floor_number: int | None = None

    @model_validator(mode="after")
    def _floor_required_for_flat(self) -> "PropertyUpdateIn":
        if self.house_type == HouseType.FLAT and self.floor_number is None:
            raise ValueError("floor_number is mandatory for FLAT")
        return self


class PropertyStatusUpdateIn(BaseModel):
    status: PropertyStatus


class PropertyOut(BaseModel):
    id: uuid.UUID
    society_id: uuid.UUID
    location_id: uuid.UUID
    house_number: str
    house_type: HouseType
    floor_number: int | None
    floors_above_ground: int
    status: str
    created_at: datetime
    # The main house this one is merged into (drawn together, billed once).
    merged_into_id: uuid.UUID | None = None
    # Whether an active Resident (owner/tenant) is currently linked — powers
    # the Structure Overview diagram's occupied (green) vs vacant (grey)
    # coloring. Not a DB column: property_service.list_properties computes
    # it per-row and the endpoint sets it after model_validate, since the
    # ORM Property object itself has no such attribute.
    is_occupied: bool = False

    model_config = {"from_attributes": True}


# --- Platform Owner bulk structure generation ------------------------------
# A Platform Owner defining a society's shape in bulk from the Societies
# page's Edit modal, instead of adding each Wing/Row and each Property by
# hand. Caps below are generous but finite — a typo (e.g. "500" floors)
# shouldn't be able to insert an unbounded number of rows in one request.

_MAX_TOWERS = 50
_MAX_FLOORS_PER_TOWER = 100
_MAX_FLATS_PER_FLOOR = 50
_MAX_ROWS = 100
_MAX_HOUSES_PER_ROW = 200
_MAX_FLOORS_ABOVE_GROUND = 20
# A society's towers are rarely identical (a taller tower, a shorter one, a
# wing with bigger flats and fewer per floor) — real total is bounded by the
# per-wing caps below anyway, this just stops one request from generating an
# absurd number of rows if several wings all max out their own fields.
_MAX_TOTAL_FLATS_PER_REQUEST = 5000


class FloorOverride(BaseModel):
    """One floor within a Wing that doesn't match that Wing's default
    flats_per_floor — e.g. the ground floor has 2 flats (lobby/parking
    eats the rest of the space) while every other floor has 4."""

    floor_number: int = Field(ge=1, le=_MAX_FLOORS_PER_TOWER)
    flats: int = Field(ge=1, le=_MAX_FLATS_PER_FLOOR)


class WingSpec(BaseModel):
    """One Wing's own shape — every Wing can differ (Tower A has 10 floors,
    Tower B has 15; one Wing has 2 flats/floor, another has 4).
    `flats_per_floor` is the default for every floor in this Wing;
    `floor_overrides` lists the exceptions (by floor_number) — most
    buildings are uniform except for a handful of odd floors, so this
    avoids having to spell out every single floor's count."""

    name: UpperStr | None = Field(default=None, max_length=100)
    floor_count: int = Field(ge=1, le=_MAX_FLOORS_PER_TOWER)
    flats_per_floor: int = Field(ge=1, le=_MAX_FLATS_PER_FLOOR)
    floor_overrides: list[FloorOverride] = []

    @model_validator(mode="after")
    def _overrides_are_valid(self) -> "WingSpec":
        floor_numbers = [fo.floor_number for fo in self.floor_overrides]
        if len(floor_numbers) != len(set(floor_numbers)):
            raise ValueError("floor_overrides has more than one entry for the same floor_number")
        out_of_range = [fn for fn in floor_numbers if fn > self.floor_count]
        if out_of_range:
            raise ValueError(
                f"floor_overrides names floor(s) {sorted(out_of_range)}, "
                f"but this Wing only has {self.floor_count} floor(s)"
            )
        return self

    def flats_on_floor(self, floor_number: int) -> int:
        for fo in self.floor_overrides:
            if fo.floor_number == floor_number:
                return fo.flats
        return self.flats_per_floor


class FlatsStructureIn(BaseModel):
    """Generates one Wing per entry in `wings`, each with its own
    floor_count x flats_per_floor grid of FLAT properties — every
    tower/floor/flat combination, all at once, in a single transaction.
    An entry with no `name` gets an auto-generated one ("Tower N", by
    position in the list)."""

    wings: list[WingSpec] = Field(min_length=1, max_length=_MAX_TOWERS)

    @model_validator(mode="after")
    def _total_within_cap(self) -> "FlatsStructureIn":
        total = sum(
            w.flats_on_floor(floor) for w in self.wings for floor in range(1, w.floor_count + 1)
        )
        if total > _MAX_TOTAL_FLATS_PER_REQUEST:
            raise ValueError(
                f"This would generate {total} flats in one request — "
                f"the limit is {_MAX_TOTAL_FLATS_PER_REQUEST}. Split it across a few requests."
            )
        return self


class PropertyMergeIn(BaseModel):
    """The house to fold into the main one (the path's property_id)."""

    merge_property_id: uuid.UUID


class BungalowStructureIn(BaseModel):
    """Generates `row_count` Rows, each with `houses_per_row` BUNGALOW
    properties — every house starts at its (always-implied) ground floor
    only; additional storeys are set per-house afterward via
    PropertyFloorsUpdateIn, since that varies house to house."""

    row_count: int | None = Field(default=None, ge=1, le=_MAX_ROWS)
    # Fills the society's own named Rows (reusing ones already on record,
    # houses numbered "<row name>-1".."-N") instead of generic "Row 1".."Row N"
    # — otherwise typing names AND a count at creation left two sets of Rows,
    # with every generic house still billed every month.
    row_names: list[str] | None = Field(default=None, min_length=1, max_length=_MAX_ROWS)
    houses_per_row: int = Field(ge=1, le=_MAX_HOUSES_PER_ROW)

    @model_validator(mode="after")
    def _one_row_source(self) -> "BungalowStructureIn":
        if (self.row_count is None) == (self.row_names is None):
            raise ValueError("Give either row_count or row_names, not both")
        if self.row_names is not None:
            names = [n.strip().upper() for n in self.row_names]
            # house_number is VARCHAR(50); leave room for "-<house no.>".
            if any(not n or len(n) > 45 for n in names):
                raise ValueError("Each row name must be 1-45 characters")
            if len(set(names)) != len(names):
                raise ValueError("Row names must be unique")
            self.row_names = names
        return self


class PropertyFloorsUpdateIn(BaseModel):
    """How many storeys are built above a BUNGALOW house's (always-implied)
    ground floor — 0 means ground floor only."""

    floors_above_ground: int = Field(ge=0, le=_MAX_FLOORS_ABOVE_GROUND)


class PropertyDeleteRequestOut(BaseModel):
    """A Platform Owner's pending/decided request to delete a Bungalow
    house/floor-property — see PropertyDeleteRequest's own docstring for
    why this needs sign-off at all."""

    id: uuid.UUID
    society_id: uuid.UUID
    property_id: uuid.UUID
    location_id: uuid.UUID
    house_number: str
    requested_by: uuid.UUID
    requested_at: datetime
    status: RoleRequestStatus
    admin_approved: bool | None
    admin_decided_at: datetime | None
    admin_decision_reason: str | None
    sub_admin_approval_required: bool
    sub_admin_approved: bool | None
    sub_admin_decided_at: datetime | None
    sub_admin_decision_reason: str | None

    model_config = {"from_attributes": True}


class PropertyDeleteDecisionIn(BaseModel):
    approve: bool
    decision_reason: str | None = None
