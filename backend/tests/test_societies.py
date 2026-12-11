"""Society lifecycle tests — audit finding: PATCH /societies/{id}/status
accepted ANY SocietyStatus unconditionally, so a Platform Owner could send
PENDING at any time (ACTIVE -> PENDING, SUSPENDED -> PENDING) even though
PENDING is only supposed to be reachable via signup and only ever left via
POST /societies/{id}/approve."""
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, SocietyStatus, UserStatus
from app.models.identity import Property, PropertyResident, Society, SocietyLocation, User, UserRole
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed_platform_owner(db_session: AsyncSession, mobile: str) -> User:
    owner = User(society_id=None, full_name="Platform Owner", mobile=mobile, status=UserStatus.ACTIVE)
    db_session.add(owner)
    await db_session.flush()
    db_session.add(UserRole(user_id=owner.id, role=Role.PLATFORM_OWNER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(owner)
    return owner


async def test_society_status_cannot_be_set_to_pending(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000001")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.patch(f"/api/v1/societies/{society_id}/status", json={"status": "PENDING"}, headers=headers)
    assert resp.status_code == 400

    society = (
        await db_session.execute(select(Society).where(Society.id == society_id))
    ).scalar_one()
    assert society.status == SocietyStatus.ACTIVE


async def test_pending_society_status_requires_approve_endpoint(
    client: AsyncClient, db_session: AsyncSession
):
    owner = await _seed_platform_owner(db_session, "9700000002")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    pending_society = Society(name="Pending Society", code="SOC-PENDING-1", status=SocietyStatus.PENDING)
    db_session.add(pending_society)
    await db_session.commit()
    await db_session.refresh(pending_society)

    # Trying to move it to SUSPENDED (or anything) via the generic status
    # endpoint before it's been approved must fail — /approve is the only
    # legitimate way out of PENDING.
    resp = await client.patch(
        f"/api/v1/societies/{pending_society.id}/status", json={"status": "SUSPENDED"}, headers=headers
    )
    assert resp.status_code == 409

    resp = await client.post(f"/api/v1/societies/{pending_society.id}/approve", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ACTIVE"


async def test_society_can_still_toggle_active_and_suspended(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000003")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.patch(f"/api/v1/societies/{society_id}/status", json={"status": "SUSPENDED"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "SUSPENDED"

    resp = await client.patch(f"/api/v1/societies/{society_id}/status", json={"status": "ACTIVE"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ACTIVE"


def _create_society_body(name: str, **overrides) -> dict:
    body = {
        "name": name, "address": "1 Main Rd", "city": "Pune", "state": "MH", "pincode": "411001",
        "structure_type": "FLAT",
    }
    body.update(overrides)
    return body


async def test_platform_owner_can_create_society_directly(
    client: AsyncClient, db_session: AsyncSession
):
    """New flow: a society is only ever created this way now — directly by
    the Platform Owner, ACTIVE immediately (no separate approval step,
    since creating it from their own dashboard IS the approval)."""
    owner = await _seed_platform_owner(db_session, "9700000004")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        "/api/v1/societies", json=_create_society_body("Green Meadows"), headers=headers
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ACTIVE"
    assert body["name"] == "Green Meadows"
    assert body["code"]  # auto-generated, never blank


async def test_society_creation_requires_address_fields(client: AsyncClient, db_session: AsyncSession):
    """Every field except `locations` is required now — only the location
    list is optional (Section: Platform Owner society creation)."""
    owner = await _seed_platform_owner(db_session, "9700000010")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    body = _create_society_body("Incomplete Society")
    del body["city"]
    resp = await client.post("/api/v1/societies", json=body, headers=headers)
    assert resp.status_code == 422


async def test_oversized_society_fields_rejected_cleanly_not_a_raw_db_error(
    client: AsyncClient, db_session: AsyncSession
):
    """Audit finding: name/city/state/pincode had no max_length, so a
    value past the Society model's VARCHAR limits used to pass Pydantic
    validation and crash at the DB insert with a raw 500 instead of a
    clean 422."""
    owner = await _seed_platform_owner(db_session, "9700000042")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        "/api/v1/societies", json=_create_society_body("A" * 201), headers=headers
    )
    assert resp.status_code == 422

    resp = await client.post(
        "/api/v1/societies", json=_create_society_body("Fine Name", pincode="1" * 11), headers=headers
    )
    assert resp.status_code == 422

    # App still healthy — a normal, in-bounds request right after still works.
    resp = await client.post(
        "/api/v1/societies", json=_create_society_body("Still Fine Society"), headers=headers
    )
    assert resp.status_code == 200


async def test_society_code_is_auto_generated_and_unique_even_for_identical_names(
    client: AsyncClient, db_session: AsyncSession
):
    """No client can ever set/collide a code — two societies with the
    EXACT same name still get two different, auto-generated codes."""
    owner = await _seed_platform_owner(db_session, "9700000005")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    body = _create_society_body("Sunrise Apartments")
    resp1 = await client.post("/api/v1/societies", json=body, headers=headers)
    assert resp1.status_code == 200
    resp2 = await client.post("/api/v1/societies", json=body, headers=headers)
    assert resp2.status_code == 200

    assert resp1.json()["code"] != resp2.json()["code"]


async def test_society_creation_with_optional_locations(
    client: AsyncClient, db_session: AsyncSession
):
    """Locations are the one optional field — a Platform Owner can add one
    or more Wings/Rows right at creation, in the same request."""
    owner = await _seed_platform_owner(db_session, "9700000011")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    body = _create_society_body(
        "Society With Wings",
        locations=[{"name": "Wing A", "location_type": "WING"}, {"name": "Wing B", "location_type": "WING"}],
    )
    resp = await client.post("/api/v1/societies", json=body, headers=headers)
    assert resp.status_code == 200
    society_id = resp.json()["id"]

    locations = (
        await db_session.execute(select(SocietyLocation).where(SocietyLocation.society_id == uuid.UUID(society_id)))
    ).scalars().all()
    assert {loc.name for loc in locations} == {"WING A", "WING B"}


async def test_society_creation_with_optional_gps_location(
    client: AsyncClient, db_session: AsyncSession
):
    """`latitude`/`longitude` are optional too, same as `locations` — a
    Platform Owner can pin the society's GPS location right at creation."""
    owner = await _seed_platform_owner(db_session, "9700000024")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    body = _create_society_body("Hillview Society", latitude=19.0760, longitude=72.8777)
    resp = await client.post("/api/v1/societies", json=body, headers=headers)
    assert resp.status_code == 200
    result = resp.json()
    assert result["latitude"] == 19.0760
    assert result["longitude"] == 72.8777


async def test_society_creation_without_gps_location_leaves_it_null(
    client: AsyncClient, db_session: AsyncSession
):
    owner = await _seed_platform_owner(db_session, "9700000025")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post("/api/v1/societies", json=_create_society_body("No GPS Society"), headers=headers)
    assert resp.status_code == 200
    assert resp.json()["latitude"] is None
    assert resp.json()["longitude"] is None


async def test_society_creation_rejects_a_lone_gps_coordinate(
    client: AsyncClient, db_session: AsyncSession
):
    owner = await _seed_platform_owner(db_session, "9700000026")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    body = _create_society_body("Lone Coordinate Society", latitude=19.0760)
    resp = await client.post("/api/v1/societies", json=body, headers=headers)
    assert resp.status_code == 422


async def test_society_creation_rejects_out_of_range_gps_coordinates(
    client: AsyncClient, db_session: AsyncSession
):
    owner = await _seed_platform_owner(db_session, "9700000027")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    body = _create_society_body("Bad GPS Society", latitude=200.0, longitude=72.8777)
    resp = await client.post("/api/v1/societies", json=body, headers=headers)
    assert resp.status_code == 422


async def test_platform_owner_can_set_and_clear_society_gps_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000028")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}",
        json={
            "name": "Society A", "address": "1 Main Rd", "city": "Pune", "state": "MH", "pincode": "411001",
            "latitude": 18.5204, "longitude": 73.8567,
        },
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["latitude"] == 18.5204
    assert resp.json()["longitude"] == 73.8567

    # Sending neither clears a GPS pin already on record.
    resp = await client.patch(
        f"/api/v1/societies/{society_id}",
        json={"name": "Society A", "address": "1 Main Rd", "city": "Pune", "state": "MH", "pincode": "411001"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["latitude"] is None
    assert resp.json()["longitude"] is None


async def test_non_platform_owner_cannot_create_society(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.post(
        "/api/v1/societies", json=_create_society_body("Rogue Society"), headers=headers
    )
    assert resp.status_code == 403


async def test_platform_owner_can_edit_society_profile(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    original_code = (
        await db_session.execute(select(Society).where(Society.id == society_id))
    ).scalar_one().code
    owner = await _seed_platform_owner(db_session, "9700000012")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}",
        json={"name": "Renamed Society", "address": "New Rd", "city": "Mumbai", "state": "MH", "pincode": "400001"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Renamed Society"
    assert body["city"] == "Mumbai"
    assert body["code"] == original_code  # code is immutable via this endpoint


async def test_non_platform_owner_cannot_edit_society_profile(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}",
        json={"name": "Hijacked", "address": "X", "city": "X", "state": "X", "pincode": "000000"},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_platform_owner_can_list_and_add_society_locations(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """The Societies page's Edit modal — a Platform Owner can view and add
    Wings/Rows for any society directly, without switching into that
    society's Admin role."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000013")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.get(f"/api/v1/societies/{society_id}/locations", headers=headers)
    assert resp.status_code == 200
    assert resp.json() == []

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "WING A"  # stored in capitals

    resp = await client.get(f"/api/v1/societies/{society_id}/locations", headers=headers)
    assert resp.status_code == 200
    assert [loc["name"] for loc in resp.json()] == ["WING A"]


async def test_society_locations_404_for_unknown_society(client: AsyncClient, db_session: AsyncSession):
    owner = await _seed_platform_owner(db_session, "9700000014")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.get(f"/api/v1/societies/{uuid.uuid4()}/locations", headers=headers)
    assert resp.status_code == 404

    resp = await client.post(
        f"/api/v1/societies/{uuid.uuid4()}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 404


async def test_non_platform_owner_cannot_add_society_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_platform_owner_can_rename_a_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Society.structure_type (fixed per society — two_societies_with_admins'
    societies default to FLAT, model-level) means WING<->ROW retyping is
    never allowed any more regardless of whether the location is in use
    (see test_platform_owner_cannot_retype_a_location_wrong_structure_type
    below) — only the rename-without-retype half of the old combined test
    still applies, so this test now covers that alone."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000021")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{location_id}",
        json={"name": "Wing A1", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "WING A1"


async def test_platform_owner_cannot_retype_a_location_wrong_structure_type(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Even an unused location can't retype WING<->ROW any more — the
    society's own structure_type (FLAT here, two_societies_with_admins'
    model-level default) fixes it, regardless of whether any Property
    already points at it (test_platform_owner_cannot_retype_a_location_
    already_in_use below covers the in-use case separately, which this
    new rule now makes redundant with this one, but both still pass)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000049")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{location_id}",
        json={"name": "Row A1", "location_type": "ROW"},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_platform_owner_cannot_retype_a_location_already_in_use(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """A Wing already holding FLATs can't silently become a Row — nothing
    in the DB would catch existing properties ending up under the wrong
    location_type. In practice the society's own structure_type (FLAT
    here) now rejects this before the in-use check even runs (400, not
    409 — see test_platform_owner_cannot_retype_a_location_wrong_
    structure_type for that same rejection on a location nothing uses
    yet), so this is no longer reachable through the in-use path alone,
    but the end result (retyping refused) still holds either way."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000022")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={"wings": [{"floor_count": 1, "flats_per_floor": 1}]},
        headers=headers,
    )
    location_id = resp.json()[0]["location_id"]

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{location_id}",
        json={"name": "Tower 1", "location_type": "ROW"},
        headers=headers,
    )
    assert resp.status_code == 400

    # Renaming without changing the type still works even while in use.
    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{location_id}",
        json={"name": "Tower One", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "TOWER ONE"


async def test_location_edit_404_for_unknown_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000023")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{uuid.uuid4()}",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 404


async def test_non_platform_owner_cannot_edit_society_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{uuid.uuid4()}",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_platform_owner_can_delete_an_unused_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000039")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    # two_societies_with_admins' societies default to structure_type=FLAT
    # (model-level default) — a WING here, not a ROW, is required to pass
    # the new structure_type check; delete mechanics don't care which.
    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    resp = await client.delete(f"/api/v1/societies/{society_id}/locations/{location_id}", headers=headers)
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/societies/{society_id}/locations", headers=headers)
    assert all(loc["id"] != location_id for loc in resp.json())


async def test_platform_owner_cannot_delete_a_location_still_in_use(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000040")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    # Same structure_type=FLAT reasoning as test_platform_owner_can_delete_an_unused_location above.
    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]
    await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )

    resp = await client.delete(f"/api/v1/societies/{society_id}/locations/{location_id}", headers=headers)
    assert resp.status_code == 409


async def test_location_delete_404_for_unknown_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000041")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.delete(f"/api/v1/societies/{society_id}/locations/{uuid.uuid4()}", headers=headers)
    assert resp.status_code == 404


async def test_non_platform_owner_cannot_delete_society_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.delete(f"/api/v1/societies/{society_id}/locations/{uuid.uuid4()}", headers=headers)
    assert resp.status_code == 403


async def test_platform_owner_can_generate_flats_structure_with_per_wing_shape(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Bulk-generates every tower/floor/flat combination in one request —
    each Wing can have its own floor count and flats/floor (a taller
    tower next to a shorter one), and a Wing can be given a custom name;
    one left blank falls back to an auto-generated "Tower N"."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000015")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={
            "wings": [
                {"name": "Sunrise Tower", "floor_count": 3, "flats_per_floor": 2},  # 6 flats
                {"floor_count": 2, "flats_per_floor": 3},  # 6 flats, name auto-generated
            ]
        },
        headers=headers,
    )
    assert resp.status_code == 200
    properties = resp.json()
    assert len(properties) == 12
    assert all(p["house_type"] == "FLAT" for p in properties)
    assert all(p["floor_number"] is not None for p in properties)
    assert all(p["floors_above_ground"] == 0 for p in properties)
    assert len({p["house_number"] for p in properties}) == 12  # all unique

    locations = (
        await db_session.execute(select(SocietyLocation).where(SocietyLocation.society_id == society_id))
    ).scalars().all()
    assert {loc.name for loc in locations} == {"SUNRISE TOWER", "TOWER 2"}
    assert all(loc.location_type == "WING" for loc in locations)


async def test_platform_owner_can_override_flats_on_specific_floors(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """A Wing with 5 floors, 4 flats/floor by default, except floor 1
    (2 flats) — the ground floor commonly has fewer units than the rest
    of the tower (lobby/parking eats the space)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000030")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={
            "wings": [
                {
                    "floor_count": 5,
                    "flats_per_floor": 4,
                    "floor_overrides": [{"floor_number": 1, "flats": 2}],
                }
            ]
        },
        headers=headers,
    )
    assert resp.status_code == 200
    properties = resp.json()
    assert len(properties) == 2 + 4 * 4  # floor 1 = 2, floors 2-5 = 4 each

    by_floor: dict[int, int] = {}
    for p in properties:
        by_floor[p["floor_number"]] = by_floor.get(p["floor_number"], 0) + 1
    assert by_floor == {1: 2, 2: 4, 3: 4, 4: 4, 5: 4}


async def test_floor_override_rejects_floor_beyond_wing_floor_count(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000031")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={
            "wings": [
                {"floor_count": 3, "flats_per_floor": 4, "floor_overrides": [{"floor_number": 10, "flats": 2}]}
            ]
        },
        headers=headers,
    )
    assert resp.status_code == 422


async def test_floor_override_rejects_duplicate_floor_number(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000032")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={
            "wings": [
                {
                    "floor_count": 3, "flats_per_floor": 4,
                    "floor_overrides": [{"floor_number": 1, "flats": 2}, {"floor_number": 1, "flats": 3}],
                }
            ]
        },
        headers=headers,
    )
    assert resp.status_code == 422


async def test_generate_flats_structure_rejects_total_over_cap(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000029")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={"wings": [{"floor_count": 100, "flats_per_floor": 50} for _ in range(2)]},
        headers=headers,
    )
    assert resp.status_code == 422


async def test_platform_owner_can_generate_bungalow_structure_and_set_floors(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Bulk-generates rows/houses (all starting at ground-floor-only), then
    the per-house follow-up step: setting how many storeys a specific
    house has above its (always-implied) ground floor. Needs its own
    dedicated society (not two_societies_with_admins, which defaults to
    structure_type=FLAT) since generate_bungalow_structure now rejects a
    FLAT-structured society outright."""
    society = Society(
        name="Bungalow Test Society", code=f"BTS-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(society)
    await db_session.commit()
    society_id = society.id
    owner = await _seed_platform_owner(db_session, "9700000016")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/bungalows",
        json={"row_count": 2, "houses_per_row": 3},
        headers=headers,
    )
    assert resp.status_code == 200
    properties = resp.json()
    assert len(properties) == 6
    assert all(p["house_type"] == "BUNGALOW" for p in properties)
    assert all(p["floor_number"] is None for p in properties)
    assert all(p["floors_above_ground"] == 0 for p in properties)

    locations = (
        await db_session.execute(select(SocietyLocation).where(SocietyLocation.society_id == society_id))
    ).scalars().all()
    assert {loc.name for loc in locations} == {"ROW 1", "ROW 2"}
    assert all(loc.location_type == "ROW" for loc in locations)

    house_id = properties[0]["id"]
    resp = await client.patch(
        f"/api/v1/societies/{society_id}/properties/{house_id}/floors",
        json={"floors_above_ground": 2},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["floors_above_ground"] == 2

    prop = (await db_session.execute(select(Property).where(Property.id == uuid.UUID(house_id)))).scalar_one()
    assert prop.floors_above_ground == 2


async def test_bungalow_structure_fills_named_rows_instead_of_generic_ones(
    client: AsyncClient, db_session: AsyncSession
):
    """Names typed at creation (already on record as Rows) get the houses —
    no parallel generic "Row 1".."Row N" set left behind to be billed."""
    owner = await _seed_platform_owner(db_session, "9700000071")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        "/api/v1/societies",
        json=_create_society_body(
            "Named Rows Society", structure_type="BUNGALOW",
            locations=[{"name": "A1", "location_type": "ROW"}, {"name": "B1", "location_type": "ROW"}],
        ),
        headers=headers,
    )
    assert resp.status_code == 200
    society_id = resp.json()["id"]

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/bungalows",
        json={"row_names": ["A1", "B1", "C"], "houses_per_row": 2},
        headers=headers,
    )
    assert resp.status_code == 200
    assert sorted(p["house_number"] for p in resp.json()) == ["A1-1", "A1-2", "B1-1", "B1-2", "C-1", "C-2"]

    locations = (
        await db_session.execute(
            select(SocietyLocation).where(SocietyLocation.society_id == uuid.UUID(society_id))
        )
    ).scalars().all()
    assert sorted(loc.name for loc in locations) == ["A1", "B1", "C"]


async def _bulk_bungalow_society(client: AsyncClient, db_session: AsyncSession) -> tuple[str, dict]:
    owner = await _seed_platform_owner(db_session, "97" + str(uuid.uuid4().int)[:8])
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        "/api/v1/societies",
        json=_create_society_body(f"Rename Rows {uuid.uuid4().hex[:6]}", structure_type="BUNGALOW"),
        headers=headers,
    )
    society_id = resp.json()["id"]
    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/bungalows",
        json={"row_count": 2, "houses_per_row": 2},
        headers=headers,
    )
    assert resp.status_code == 200
    return society_id, headers


async def _houses_by_row(client: AsyncClient, society_id: str, headers: dict) -> dict[str, list[str]]:
    locations = (await client.get(f"/api/v1/societies/{society_id}/locations", headers=headers)).json()
    names = {loc["id"]: loc["name"] for loc in locations}
    houses: dict[str, list[str]] = {name: [] for name in names.values()}
    for p in (await client.get(f"/api/v1/societies/{society_id}/properties", headers=headers)).json():
        houses[names[p["location_id"]]].append(p["house_number"])
    return {name: sorted(nums) for name, nums in houses.items()}


async def test_renaming_a_row_renames_its_houses(client: AsyncClient, db_session: AsyncSession):
    """Bulk "Row 1" -> "A" turns R1-1 into A-1 (split floors too); a house
    number that doesn't carry the old name, and other Rows, are untouched."""
    society_id, headers = await _bulk_bungalow_society(client, db_session)
    locations = (await client.get(f"/api/v1/societies/{society_id}/locations", headers=headers)).json()
    row1 = next(loc for loc in locations if loc["name"] == "ROW 1")
    for number in ("R1-1-1", "Gate Lodge"):
        resp = await client.post(
            f"/api/v1/societies/{society_id}/properties",
            json={"location_id": row1["id"], "house_number": number, "house_type": "BUNGALOW"},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{row1['id']}",
        json={"name": "A", "location_type": "ROW"},
        headers=headers,
    )
    assert resp.status_code == 200
    houses = await _houses_by_row(client, society_id, headers)
    assert houses["A"] == ["A-1", "A-1-1", "A-2", "GATE LODGE"]
    assert houses["ROW 2"] == ["R2-1", "R2-2"]

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{row1['id']}",
        json={"name": "A1", "location_type": "ROW"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert (await _houses_by_row(client, society_id, headers))["A1"] == ["A1-1", "A1-1-1", "A1-2", "GATE LODGE"]


async def test_row_rename_that_would_clash_a_house_number_changes_nothing(
    client: AsyncClient, db_session: AsyncSession
):
    society_id, headers = await _bulk_bungalow_society(client, db_session)
    locations = (await client.get(f"/api/v1/societies/{society_id}/locations", headers=headers)).json()
    row1 = next(loc for loc in locations if loc["name"] == "ROW 1")
    row2 = next(loc for loc in locations if loc["name"] == "ROW 2")
    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": row2["id"], "house_number": "A-1", "house_type": "BUNGALOW"},
        headers=headers,
    )
    assert resp.status_code == 200

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/locations/{row1['id']}",
        json={"name": "A", "location_type": "ROW"},
        headers=headers,
    )
    assert resp.status_code == 409
    houses = await _houses_by_row(client, society_id, headers)
    assert houses["ROW 1"] == ["R1-1", "R1-2"]


@pytest.mark.parametrize(
    "body",
    [
        {"row_count": 2, "row_names": ["A1"], "houses_per_row": 2},
        {"houses_per_row": 2},
        {"row_names": ["A1", "A1"], "houses_per_row": 2},
        {"row_names": ["  "], "houses_per_row": 2},
    ],
)
async def test_bungalow_structure_rejects_bad_row_source(client: AsyncClient, db_session: AsyncSession, body):
    owner = await _seed_platform_owner(db_session, "97" + str(uuid.uuid4().int)[:8])
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        "/api/v1/societies",
        json=_create_society_body(f"Bad Row Source {uuid.uuid4().hex[:6]}", structure_type="BUNGALOW"),
        headers=headers,
    )
    society_id = resp.json()["id"]
    resp = await client.post(f"/api/v1/societies/{society_id}/structure/bungalows", json=body, headers=headers)
    assert resp.status_code == 422


async def test_create_society_rejects_locations_mismatching_structure_type(
    client: AsyncClient, db_session: AsyncSession
):
    """SocietyCreateIn._locations_match_structure_type — a ROW location
    can't ride along with structure_type=FLAT at creation time, same rule
    property_service.create_location enforces for a location added after
    the fact."""
    owner = await _seed_platform_owner(db_session, "9700000045")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        "/api/v1/societies",
        json=_create_society_body(
            "Mismatched Locations Society",
            locations=[{"name": "Row A", "location_type": "ROW"}],
        ),
        headers=headers,
    )
    assert resp.status_code == 422

    resp = await client.post(
        "/api/v1/societies",
        json=_create_society_body(
            "Mismatched Locations Society 2", structure_type="BUNGALOW",
            locations=[{"name": "Wing A", "location_type": "WING"}],
        ),
        headers=headers,
    )
    assert resp.status_code == 422


async def test_add_location_rejects_type_mismatching_society_structure_type(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """property_service.create_location's structure_type check — a FLAT
    society (two_societies_with_admins' model-level default) can only
    ever get WING locations added, never ROW, and vice versa for a fresh
    BUNGALOW society."""
    flat_society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000046")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{flat_society_id}/locations",
        json={"name": "Row A", "location_type": "ROW"},
        headers=headers,
    )
    assert resp.status_code == 400

    bungalow_society = Society(
        name="Bungalow Add-Location Society", code=f"BAL-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(bungalow_society)
    await db_session.commit()

    resp = await client.post(
        f"/api/v1/societies/{bungalow_society.id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_generate_bungalow_structure_rejected_for_flat_society(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """society_service.generate_bungalow_structure's own structure_type
    check — two_societies_with_admins' societies default to FLAT."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000047")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/bungalows",
        json={"row_count": 1, "houses_per_row": 1},
        headers=headers,
    )
    assert resp.status_code == 409


async def test_generate_flats_structure_rejected_for_bungalow_society(
    client: AsyncClient, db_session: AsyncSession
):
    """society_service.generate_flats_structure's own structure_type
    check — the inverse of test_generate_bungalow_structure_rejected_
    for_flat_society above."""
    society = Society(
        name="Flats-Rejected Society", code=f"FRS-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(society)
    await db_session.commit()
    owner = await _seed_platform_owner(db_session, "9700000048")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society.id}/structure/flats",
        json={"wings": [{"floor_count": 1, "flats_per_floor": 1}]},
        headers=headers,
    )
    assert resp.status_code == 409


async def test_floors_above_ground_rejected_for_flat_house(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000017")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={"wings": [{"floor_count": 1, "flats_per_floor": 1}]},
        headers=headers,
    )
    flat_id = resp.json()[0]["id"]

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/properties/{flat_id}/floors",
        json={"floors_above_ground": 1},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_generate_structure_rejects_out_of_bounds_counts(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000018")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={"wings": [{"floor_count": 0, "flats_per_floor": 1}]},
        headers=headers,
    )
    assert resp.status_code == 422

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={"wings": []},
        headers=headers,
    )
    assert resp.status_code == 422


async def test_generate_structure_404_for_unknown_society(client: AsyncClient, db_session: AsyncSession):
    owner = await _seed_platform_owner(db_session, "9700000019")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{uuid.uuid4()}/structure/flats",
        json={"wings": [{"floor_count": 1, "flats_per_floor": 1}]},
        headers=headers,
    )
    assert resp.status_code == 404


async def test_non_platform_owner_cannot_generate_structure(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/flats",
        json={"wings": [{"floor_count": 1, "flats_per_floor": 1}]},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_platform_owner_can_list_society_properties(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Needs its own dedicated BUNGALOW-structured society (not
    two_societies_with_admins, which defaults to FLAT) since this test
    exercises generate_bungalow_structure, now rejected on a FLAT society."""
    society = Society(
        name="List Properties Society", code=f"LPS-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(society)
    await db_session.commit()
    society_id = society.id
    owner = await _seed_platform_owner(db_session, "9700000020")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    await client.post(
        f"/api/v1/societies/{society_id}/structure/bungalows",
        json={"row_count": 1, "houses_per_row": 2},
        headers=headers,
    )
    resp = await client.get(f"/api/v1/societies/{society_id}/properties", headers=headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 2


async def test_platform_owner_can_add_a_property_with_a_custom_house_number(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """The Society Mapping page's Flats-mapping step — a Wing/floor
    combination where the flat numbers aren't the bulk generator's simple
    sequential scheme (e.g. "12-A", "Penthouse")."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000033")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "12-A", "house_type": "FLAT", "floor_number": 3},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["house_number"] == "12-A"
    assert body["floor_number"] == 3
    assert body["house_type"] == "FLAT"

    # A duplicate house_number in the same society is rejected.
    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "12-A", "house_type": "FLAT", "floor_number": 3},
        headers=headers,
    )
    assert resp.status_code == 409


async def test_add_society_property_rejects_house_type_location_type_mismatch(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Needs a dedicated BUNGALOW-structured society (not
    two_societies_with_admins, which defaults to FLAT) — a ROW location
    can't be created in a FLAT society at all any more (that's the
    structure_type check this test isn't about), so a BUNGALOW society is
    the only way to get a real ROW location to then mismatch a FLAT
    property against."""
    society = Society(
        name="Mismatch Test Society", code=f"MTS-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(society)
    await db_session.commit()
    society_id = society.id
    owner = await _seed_platform_owner(db_session, "9700000034")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Row A", "location_type": "ROW"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_non_platform_owner_cannot_add_society_property(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": str(uuid.uuid4()), "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_platform_owner_can_edit_a_property_to_fix_a_mapping_typo(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Fixing a wrong house number/floor typed during Society Mapping —
    full replace via PATCH, same convention as editing a Wing/Row."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000035")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "12-A", "house_type": "FLAT", "floor_number": 3},
        headers=headers,
    )
    property_id = resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/properties/{property_id}",
        json={"location_id": location_id, "house_number": "12-B", "house_type": "FLAT", "floor_number": 4},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["house_number"] == "12-B"
    assert body["floor_number"] == 4


async def test_editing_a_property_to_a_duplicate_house_number_is_rejected(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000036")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "2", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    property_id = resp.json()["id"]

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/properties/{property_id}",
        json={"location_id": location_id, "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    assert resp.status_code == 409


async def test_property_edit_404_for_unknown_property(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000037")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/properties/{uuid.uuid4()}",
        json={"location_id": str(uuid.uuid4()), "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    assert resp.status_code == 404


async def test_platform_owner_can_delete_a_wrongly_added_property(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000038")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing A", "location_type": "WING"},
        headers=headers,
    )
    location_id = resp.json()["id"]

    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": location_id, "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    property_id = resp.json()["id"]

    resp = await client.delete(f"/api/v1/societies/{society_id}/properties/{property_id}", headers=headers)
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/societies/{society_id}/properties", headers=headers)
    assert all(p["id"] != property_id for p in resp.json())


async def test_non_platform_owner_cannot_edit_or_delete_society_property(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    admin_id = two_societies_with_admins["a"]["admin_id"]
    society_id = two_societies_with_admins["a"]["society_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/properties/{uuid.uuid4()}",
        json={"location_id": str(uuid.uuid4()), "house_number": "1", "house_type": "FLAT", "floor_number": 1},
        headers=headers,
    )
    assert resp.status_code == 403

    resp = await client.delete(f"/api/v1/societies/{society_id}/properties/{uuid.uuid4()}", headers=headers)
    assert resp.status_code == 403


async def test_society_lookup_by_code_is_public_and_scoped_to_active(
    client: AsyncClient, db_session: AsyncSession
):
    """Used by the Admin/Resident signup forms — public (no auth), and
    only ever resolves an ACTIVE society."""
    owner = await _seed_platform_owner(db_session, "9700000006")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        "/api/v1/societies", json=_create_society_body("Lakeview Society"), headers=headers
    )
    society_id = resp.json()["id"]
    code = resp.json()["code"]

    resp = await client.get(f"/api/v1/societies/lookup/{code}")
    assert resp.status_code == 200
    assert resp.json() == {"id": society_id, "name": "Lakeview Society", "structure_type": "FLAT"}

    resp = await client.get("/api/v1/societies/lookup/SOC-DOES-NOT-EXIST")
    assert resp.status_code == 404

    # A PENDING society (old bundled signup flow) isn't found either.
    pending = Society(name="Pending One", code="SOC-PEND-LOOKUP", status=SocietyStatus.PENDING)
    db_session.add(pending)
    await db_session.commit()
    resp = await client.get("/api/v1/societies/lookup/SOC-PEND-LOOKUP")
    assert resp.status_code == 404


async def test_society_search_is_public_and_matches_by_name_substring(
    client: AsyncClient, db_session: AsyncSession
):
    """Search picker alternative to the code lookup — public, matches a
    substring of the name, only ACTIVE societies, and never leaks `code`."""
    owner = await _seed_platform_owner(db_session, "9700000007")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        "/api/v1/societies", json=_create_society_body("Palm Residency", city="Pune"), headers=headers
    )
    society_id = resp.json()["id"]

    resp = await client.get("/api/v1/societies/search", params={"q": "palm res"})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0] == {"id": society_id, "name": "Palm Residency", "city": "Pune"}
    assert "code" not in body[0]

    # A PENDING society isn't searchable either — matches lookup's behavior.
    pending = Society(name="Pending Palms", code="SOC-PEND-PALMS", status=SocietyStatus.PENDING)
    db_session.add(pending)
    await db_session.commit()
    resp = await client.get("/api/v1/societies/search", params={"q": "pending palms"})
    assert resp.status_code == 200
    assert resp.json() == []


async def test_society_search_rejects_too_short_query(client: AsyncClient, db_session: AsyncSession):
    resp = await client.get("/api/v1/societies/search", params={"q": "ab"})
    assert resp.status_code == 400


async def test_society_reports_summarizes_each_society(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Platform Owner reporting dashboard — one row per society with its
    flats/houses count, active-Resident count, and Admin contact, built
    from real Property/PropertyResident/Admin rows seeded directly."""
    society_a_id = two_societies_with_admins["a"]["society_id"]

    wing = SocietyLocation(society_id=society_a_id, name="Wing A", location_type=LocationType.WING)
    row = SocietyLocation(society_id=society_a_id, name="Row A", location_type=LocationType.ROW)
    db_session.add_all([wing, row])
    await db_session.flush()

    flat1 = Property(
        society_id=society_a_id, location_id=wing.id, house_number="A-101",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    flat2 = Property(
        society_id=society_a_id, location_id=wing.id, house_number="A-102",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    house1 = Property(
        society_id=society_a_id, location_id=row.id, house_number="Row A-1",
        house_type=HouseType.BUNGALOW, floor_number=None, status="ACTIVE",
    )
    db_session.add_all([flat1, flat2, house1])
    await db_session.flush()

    resident = User(
        society_id=society_a_id, full_name="Resident One", mobile="9a00000099", status=UserStatus.ACTIVE,
    )
    db_session.add(resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    db_session.add(
        PropertyResident(
            society_id=society_a_id, property_id=flat1.id, resident_id=resident.id,
            relationship_type=RelationshipType.OWNER, is_active=True, created_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    owner = await _seed_platform_owner(db_session, "9700000008")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.get("/api/v1/societies/reports", headers=headers)
    assert resp.status_code == 200
    body = {r["society_id"]: r for r in resp.json()}

    report_a = body[str(society_a_id)]
    assert report_a["total_flats"] == 2
    assert report_a["total_houses"] == 1
    assert report_a["total_properties"] == 3
    assert report_a["total_residents"] == 1
    assert report_a["admin_name"] == "Admin A"
    assert report_a["admin_mobile"] == "9a00000001"
    assert report_a["total_points_added"] == 0

    report_b = body[str(two_societies_with_admins["b"]["society_id"])]
    assert report_b["total_flats"] == 0
    assert report_b["total_houses"] == 0
    assert report_b["total_properties"] == 0
    assert report_b["total_residents"] == 0
    assert report_b["admin_name"] == "Admin B"
    assert report_b["admin_mobile"] == "9b00000001"


async def test_society_reports_requires_platform_owner(client: AsyncClient, db_session: AsyncSession):
    resp = await client.get("/api/v1/societies/reports")
    assert resp.status_code == 401


async def test_society_search_is_rate_limited_per_ip(client: AsyncClient, db_session: AsyncSession):
    for _ in range(30):
        resp = await client.get("/api/v1/societies/search", params={"q": "nonexistent society"})
        assert resp.status_code == 200

    resp = await client.get("/api/v1/societies/search", params={"q": "nonexistent society"})
    assert resp.status_code == 429


async def test_lowercase_or_dictated_names_are_stored_in_capitals(client: AsyncClient, db_session: AsyncSession):
    """Voice input comes back lower-case; dashboards show capitals anyway, so
    a lower-case value only looked wrong outside them (e.g. signup)."""
    owner = await _seed_platform_owner(db_session, "97" + str(uuid.uuid4().int)[:8])
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        "/api/v1/societies",
        json=_create_society_body(
            f"Caps {uuid.uuid4().hex[:6]}", structure_type="BUNGALOW",
            locations=[{"name": " a 1 ", "location_type": "ROW"}],
        ),
        headers=headers,
    )
    society_id = resp.json()["id"]
    row = (await client.get(f"/api/v1/societies/{society_id}/locations", headers=headers)).json()[0]
    assert row["name"] == "A 1"

    resp = await client.post(
        f"/api/v1/societies/{society_id}/properties",
        json={"location_id": row["id"], "house_number": "a 1-01", "house_type": "BUNGALOW"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["house_number"] == "A 1-01"

    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/bungalows",
        json={"row_names": ["b 2"], "houses_per_row": 1},
        headers=headers,
    )
    assert [p["house_number"] for p in resp.json()] == ["B 2-1"]


async def test_public_society_self_signup_is_gone(client: AsyncClient, db_session: AsyncSession):
    """User-requested (2026-12-11): the old public POST /societies/signup let
    anyone create a PENDING society plus its Admin with no mapping at all.
    It was removed — only the Platform Owner creates societies now."""
    resp = await client.post(
        "/api/v1/societies/signup",
        json={
            "society_name": "Rogue Society", "society_code": "ROGUE1",
            "admin_full_name": "Rogue Admin", "admin_mobile": "9811111111",
        },
    )
    assert resp.status_code in (404, 405)
    created = (await db_session.execute(select(Society).where(Society.code == "ROGUE1"))).scalar_one_or_none()
    assert created is None
