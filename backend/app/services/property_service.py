"""
Property/location service — Section 11.

The FLAT->WING / BUNGALOW->ROW consistency rule spans two tables
(properties.house_type vs society_locations.location_type), so it cannot be
a single-table CHECK constraint (see Schema Spec v1.3, `properties` table
note) — enforced here at the service layer, inside the same transaction as
the insert, exactly as the spec requires.
"""
import re
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType
from app.models.identity import Property, PropertyResident, Society, SocietyLocation
from app.schemas.property import (
    PropertyCreateIn,
    PropertyOut,
    PropertyUpdateIn,
    SocietyLocationCreateIn,
    SocietyLocationUpdateIn,
)

# Section 11: FLAT belongs to a Wing, Bungalow belongs to a Row. Public —
# also used by admin_service.signup_admin's optional property capture,
# which validates this same consistency rule without going through
# create_property (that commits internally; the signup flow needs
# everything in one transaction so a later failure rolls back cleanly).
EXPECTED_LOCATION_TYPE = {
    HouseType.FLAT: LocationType.WING,
    HouseType.BUNGALOW: LocationType.ROW,
}


async def _assert_location_type_matches_structure(db: AsyncSession, society_id: uuid.UUID, location_type: LocationType) -> None:
    """Shared by create_location/update_location — a society fixed as
    Flats-structured at creation only ever gets Wings, Bungalow-structured
    only ever gets Rows (Society.structure_type, SocietyCreateIn's own
    docstring explains why this can't change after creation)."""
    structure_type = (
        await db.execute(select(Society.structure_type).where(Society.id == society_id))
    ).scalar_one()
    expected = EXPECTED_LOCATION_TYPE[structure_type]
    if location_type != expected:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"This society is {structure_type.value}-structured — only "
            f"{expected.value} locations are allowed, not {location_type.value}.",
        )


async def create_location(
    db: AsyncSession, society_id: uuid.UUID, body: SocietyLocationCreateIn
) -> SocietyLocation:
    await _assert_location_type_matches_structure(db, society_id, body.location_type)
    location = SocietyLocation(
        society_id=society_id, name=body.name, location_type=body.location_type
    )
    db.add(location)
    await db.commit()
    await db.refresh(location)
    return location


async def list_locations(db: AsyncSession, society_id: uuid.UUID) -> list[SocietyLocation]:
    return (
        await db.execute(
            select(SocietyLocation)
            .where(SocietyLocation.society_id == society_id)
            .order_by(SocietyLocation.name)
        )
    ).scalars().all()


async def update_location(
    db: AsyncSession, society_id: uuid.UUID, location_id: uuid.UUID, body: SocietyLocationUpdateIn
) -> SocietyLocation:
    """Renaming also renames the flats/houses carrying the old name (see
    _rename_houses_with_location). Changing WING<->ROW is only safe while no
    Property yet points at this location — otherwise existing FLATs (or
    BUNGALOWs) would silently end up under the wrong location_type, which
    nothing else in the DB would catch (see SocietyLocationUpdateIn's
    docstring)."""
    location = (
        await db.execute(
            select(SocietyLocation).where(
                SocietyLocation.id == location_id, SocietyLocation.society_id == society_id
            )
        )
    ).scalar_one_or_none()
    if location is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found in this society")

    if body.location_type != location.location_type:
        # Society.structure_type fixes every location in this society to
        # one type for good — a retype attempt always disagrees with it
        # (there's no state where flipping WING<->ROW could ever satisfy
        # a society that only ever has one or the other), so this always
        # raises for a real type change; still checked explicitly (rather
        # than relying on the in-use check below) so the error says why.
        await _assert_location_type_matches_structure(db, society_id, body.location_type)
        in_use = (
            await db.execute(
                select(func.count()).select_from(Property).where(Property.location_id == location_id)
            )
        ).scalar_one()
        if in_use > 0:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Can't change type — {in_use} propert{'y' if in_use == 1 else 'ies'} already use this Wing/Row",
            )

    if body.name != location.name:
        await _rename_houses_with_location(db, location, body.name)
    location.name = body.name
    location.location_type = body.location_type
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Another Wing/Row with that name already exists, or renaming its flats/houses would "
            "clash with a flat/house number already in this society",
        )
    await db.refresh(location)
    return location


def _house_number_prefixes(location_name: str) -> list[str]:
    """Prefixes a house number carries because of its Wing/Row's name: the
    Mapping page's "<name>-", plus the bulk generators' "R<n>-" / "T<n>-"
    for their default "Row <n>" / "Tower <n>" names."""
    prefixes = [f"{location_name}-"]
    for pattern, short in ((r"Row (\d+)", "R"), (r"Tower (\d+)", "T")):
        match = re.fullmatch(pattern, location_name, re.IGNORECASE)
        if match:
            prefixes.append(f"{short}{match.group(1)}-")
    return prefixes


async def _rename_houses_with_location(db: AsyncSession, location: SocietyLocation, new_name: str) -> None:
    """Renaming "Row 1" to "A" turns R1-1 into A-1 (and A-1-1 for a split
    floor); house numbers that don't carry the old name are left alone."""
    prefixes = _house_number_prefixes(location.name)
    properties = (
        await db.execute(select(Property).where(Property.location_id == location.id))
    ).scalars().all()
    for prop in properties:
        prefix = next((p for p in prefixes if prop.house_number.startswith(p)), None)
        if prefix is None:
            continue
        renamed = f"{new_name}-{prop.house_number[len(prefix):]}"
        if len(renamed) > 50:  # Property.house_number is VARCHAR(50)
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"That name is too long — {prop.house_number} would become longer than 50 characters",
            )
        prop.house_number = renamed


async def delete_location(db: AsyncSession, society_id: uuid.UUID, location_id: uuid.UUID) -> None:
    """Removing a wrongly-added (or no-longer-needed) Wing/Row from the
    Society Mapping page — only safe while no Property still points at it;
    fk_properties_society_location (no ON DELETE) turns that into an
    IntegrityError, surfaced here as a 409 rather than a raw 500."""
    location = (
        await db.execute(
            select(SocietyLocation).where(
                SocietyLocation.id == location_id, SocietyLocation.society_id == society_id
            )
        )
    ).scalar_one_or_none()
    if location is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found in this society")

    await db.delete(location)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Can't delete — this Wing/Row still has flats/houses on it. Delete those first.",
        )


async def create_property(
    db: AsyncSession, society_id: uuid.UUID, body: PropertyCreateIn
) -> Property:
    location = (
        await db.execute(
            select(SocietyLocation).where(
                SocietyLocation.id == body.location_id,
                SocietyLocation.society_id == society_id,  # tenant isolation
            )
        )
    ).scalar_one_or_none()
    if location is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found in this society")

    expected = EXPECTED_LOCATION_TYPE[body.house_type]
    if location.location_type != expected:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{body.house_type.value} must be under a {expected.value}, "
            f"but location '{location.name}' is a {location.location_type.value}",
        )

    prop = Property(
        society_id=society_id,
        location_id=body.location_id,
        house_number=body.house_number,
        house_type=body.house_type,
        floor_number=body.floor_number,
        status="ACTIVE",
    )
    db.add(prop)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"House number '{body.house_number}' is already in use in this society"
        )
    await db.refresh(prop)
    return prop


async def update_property(
    db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID, body: PropertyUpdateIn
) -> Property:
    """Correcting a Wing/floor/house-number typo from the Society Mapping
    page's Flats-mapping step — full replace, same shape/validation as
    create_property above."""
    prop = (
        await db.execute(
            select(Property).where(Property.id == property_id, Property.society_id == society_id)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    location = (
        await db.execute(
            select(SocietyLocation).where(
                SocietyLocation.id == body.location_id,
                SocietyLocation.society_id == society_id,
            )
        )
    ).scalar_one_or_none()
    if location is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found in this society")

    expected = EXPECTED_LOCATION_TYPE[body.house_type]
    if location.location_type != expected:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{body.house_type.value} must be under a {expected.value}, "
            f"but location '{location.name}' is a {location.location_type.value}",
        )

    prop.location_id = body.location_id
    prop.house_number = body.house_number
    prop.house_type = body.house_type
    prop.floor_number = body.floor_number
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"House number '{body.house_number}' is already in use in this society"
        )
    await db.refresh(prop)
    return prop


async def delete_property(db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID) -> None:
    """Removing a wrongly-added Property from the Society Mapping page —
    only safe while nothing else (a Resident link, a payment, a
    complaint...) references it yet; those are enforced by FK constraints
    at the DB level, surfaced here as a 409 rather than a raw 500."""
    prop = (
        await db.execute(
            select(Property).where(Property.id == property_id, Property.society_id == society_id)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    await db.delete(prop)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Can't delete — this property is already linked to a Resident, payment, or other record. "
            "Mark it INACTIVE instead if it shouldn't be used going forward.",
        )


def property_out(prop: Property, is_occupied: bool) -> PropertyOut:
    """PropertyOut.model_validate(prop) alone can't fill is_occupied — it's
    not a column on Property, it's computed by list_properties above."""
    out = PropertyOut.model_validate(prop)
    out.is_occupied = is_occupied
    return out


def _natural_sort_key(value: str) -> list:
    """Splits 'B2-10' into ['b2-', 10, ''] so '...-2' sorts before '...-10'
    — a plain string ORDER BY would put '...-10' before '...-2' (lexical,
    not numeric), which is exactly the disorganized order this was added
    to fix (see list_properties below)."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", value)]


async def list_properties(
    db: AsyncSession, society_id: uuid.UUID, active_only: bool = False
) -> list[tuple[Property, bool]]:
    """Each row paired with whether an active Resident is currently linked
    — the Structure Overview diagram's occupied/vacant coloring, computed
    once here so every caller (Platform Owner, Admin, Resident) gets it for
    free instead of each re-deriving it.

    Ordered by Wing/Row name, then floor, then house_number (natural sort)
    — the query previously had no ORDER BY at all, so every dropdown built
    from this list (Admin's "Link property" modal on Resident approval,
    Resident's own property picker, Manager's Dues property picker, ...)
    showed properties in whatever order Postgres happened to return them,
    which read as random/unorganized to whoever had to scroll it (e.g.
    B1-16, B1-18, B1-22, B1-21, B2-05, B2-01, ...). house_number itself
    isn't sorted as a plain string either — the bulk generators produce
    unpadded numbers ('R1-2', 'R1-10'), so a naive string sort would still
    put 'R1-10' before 'R1-2'.

    active_only=True restricts to ACTIVE properties — used by the public
    signup-time property picker (society_service.list_public_properties),
    where a INACTIVE unit shouldn't be a selectable option."""
    occupied = (
        select(func.count())
        .select_from(PropertyResident)
        .where(PropertyResident.property_id == Property.id, PropertyResident.is_active.is_(True))
        .correlate(Property)
        .scalar_subquery()
    )
    conditions = [Property.society_id == society_id]
    if active_only:
        conditions.append(Property.status == "ACTIVE")
    rows = await db.execute(
        select(Property, SocietyLocation.name, (occupied > 0))
        .join(SocietyLocation, SocietyLocation.id == Property.location_id)
        .where(*conditions)
    )
    entries = [(prop, location_name, bool(is_occupied)) for prop, location_name, is_occupied in rows.all()]
    entries.sort(
        key=lambda e: (
            _natural_sort_key(e[1]),
            e[0].floor_number if e[0].floor_number is not None else -1,
            _natural_sort_key(e[0].house_number),
        )
    )
    return [(prop, is_occupied) for prop, _, is_occupied in entries]


async def update_property_status(
    db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID, new_status: str
) -> Property:
    """Admin-only ACTIVE/INACTIVE toggle. resident_owns_or_rents_property()
    (scope_service) checks this on every Resident-facing action (payments,
    complaints, visitors, amenities), so marking a property INACTIVE
    immediately blocks new activity on it without touching the underlying
    PropertyResident links."""
    prop = (
        await db.execute(
            select(Property).where(Property.id == property_id, Property.society_id == society_id)
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")

    prop.status = new_status
    await db.commit()
    await db.refresh(prop)
    return prop


async def _get_property_or_404(db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID) -> Property:
    prop = (
        await db.execute(
            select(Property).where(Property.id == property_id, Property.society_id == society_id).with_for_update()
        )
    ).scalar_one_or_none()
    if prop is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Property not found in this society")
    return prop


async def merge_property(
    db: AsyncSession, society_id: uuid.UUID, main_id: uuid.UUID, merge_id: uuid.UUID
) -> Property:
    """Folds one Bungalow house into another on the same Row: drawn inside
    the main house's outline, and generate_monthly_bills bills only the
    main house from then on. Bills already generated for the merged house
    stay as they are. Its Residents would lose their house, so it must have
    none; and no chains — the main house can't itself be merged away, and
    a house that others are merged into can't be merged."""
    if main_id == merge_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pick two different houses to merge")
    main = await _get_property_or_404(db, society_id, main_id)
    other = await _get_property_or_404(db, society_id, merge_id)

    if main.house_type != HouseType.BUNGALOW or other.house_type != HouseType.BUNGALOW:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only Bungalow houses can be merged")
    if main.location_id != other.location_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Both houses must be on the same Row")
    if main.merged_into_id is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{main.house_number} is itself merged into another house")
    if other.merged_into_id is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{other.house_number} is already merged into another house")
    others_merged_in = (
        await db.execute(select(func.count()).select_from(Property).where(Property.merged_into_id == other.id))
    ).scalar_one()
    if others_merged_in:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Other houses are merged into {other.house_number} — pick it as the main house instead",
        )
    residents = (
        await db.execute(
            select(func.count()).select_from(PropertyResident).where(
                PropertyResident.property_id == other.id, PropertyResident.is_active.is_(True)
            )
        )
    ).scalar_one()
    if residents:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{other.house_number} has a Resident linked — remove that link first, or merge the other way round",
        )

    other.merged_into_id = main.id
    await db.commit()
    await db.refresh(other)
    return other


async def unmerge_property(db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID) -> Property:
    """Splits a merged house back out — billed and drawn on its own again."""
    prop = await _get_property_or_404(db, society_id, property_id)
    if prop.merged_into_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{prop.house_number} isn't merged into another house")
    prop.merged_into_id = None
    await db.commit()
    await db.refresh(prop)
    return prop
