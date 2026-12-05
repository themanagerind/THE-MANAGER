"""Property lifecycle tests — audit finding: there was no way to mark a
property INACTIVE, and the shared resident authorization check didn't
look at property status at all."""
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, UserStatus
from app.models.identity import Property, PropertyResident, SocietyLocation, User, UserRole
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed_resident_with_property(db_session: AsyncSession, society_id):
    loc = SocietyLocation(society_id=society_id, name="Wing A", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    prop = Property(
        society_id=society_id, location_id=loc.id, house_number="101",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()

    resident = User(society_id=society_id, full_name="Resident", mobile="9600000001", status=UserStatus.ACTIVE)
    db_session.add(resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    db_session.add(
        PropertyResident(
            society_id=society_id, property_id=prop.id, resident_id=resident.id,
            relationship_type=RelationshipType.OWNER, is_active=True, created_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()
    await db_session.refresh(prop)
    await db_session.refresh(resident)
    return prop, resident


async def test_admin_can_toggle_property_active_status(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, _resident = await _seed_resident_with_property(db_session, society_id)
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.patch(f"/api/v1/properties/{prop.id}/status", json={"status": "INACTIVE"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "INACTIVE"

    resp = await client.patch(f"/api/v1/properties/{prop.id}/status", json={"status": "ACTIVE"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ACTIVE"


async def test_inactive_property_blocks_resident_complaint(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """resident_owns_or_rents_property() (scope_service) gates complaints,
    visitors, amenities, and payments alike — this exercises it through the
    complaints endpoint as a representative case."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.patch(f"/api/v1/properties/{prop.id}/status", json={"status": "INACTIVE"}, headers=admin_headers)
    assert resp.status_code == 200

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/complaints",
        json={
            "property_id": str(prop.id), "category": "Plumbing", "title": "Leak",
            "description": "Leaking pipe", "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    assert resp.status_code == 403


async def test_property_status_update_scoped_to_society(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """An Admin can't flip a property's status in a DIFFERENT society."""
    fixtures = two_societies_with_admins
    prop, _resident = await _seed_resident_with_property(db_session, fixtures["a"]["society_id"])

    headers_b = auth_headers(fixtures["b"]["admin_id"], fixtures["b"]["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.patch(f"/api/v1/properties/{prop.id}/status", json={"status": "INACTIVE"}, headers=headers_b)
    assert resp.status_code == 404


async def test_resident_can_list_properties_for_own_dashboard(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Bug found while building Admin-self-link-as-Resident (Section 4
    dual-role): GET /properties was ADMIN/SUB_ADMIN-only, but the
    Resident dashboard (hooks/useActiveProperty.ts) depends on it to
    resolve house_number/floor labels for the Resident's own linked
    properties — every Resident's Home page 403'd on this call. Same
    "society-wide, no financial/personal data" read pattern already used
    for GET /notices and GET /amenities."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.get("/api/v1/properties", headers=resident_headers)
    assert resp.status_code == 200
    assert any(p["id"] == str(prop.id) for p in resp.json())


async def test_property_list_flags_occupied_vs_vacant(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Structure Overview diagram's green/grey coloring — a property with
    an active Resident link is_occupied=true, one with none is false."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    occupied_prop, _resident = await _seed_resident_with_property(db_session, society_id)

    loc = SocietyLocation(society_id=society_id, name="Wing B", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    vacant_prop = Property(
        society_id=society_id, location_id=loc.id, house_number="202",
        house_type=HouseType.FLAT, floor_number=2, status="ACTIVE",
    )
    db_session.add(vacant_prop)
    await db_session.commit()
    await db_session.refresh(vacant_prop)

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/properties", headers=admin_headers)
    assert resp.status_code == 200
    by_id = {p["id"]: p for p in resp.json()}
    assert by_id[str(occupied_prop.id)]["is_occupied"] is True
    assert by_id[str(vacant_prop.id)]["is_occupied"] is False


async def test_manager_can_list_properties_to_pick_one_for_dues(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Manager's Dues page needs a property picker (their finance
    visibility is otherwise limited to property-level maintenance dues,
    see test_account_entries.py) — same non-sensitive catalog read as
    Resident/Sub-admin/Admin."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, _resident = await _seed_resident_with_property(db_session, society_id)

    manager = User(society_id=society_id, full_name="Manager", mobile="9500000003", status=UserStatus.ACTIVE)
    db_session.add(manager)
    await db_session.flush()
    db_session.add(UserRole(user_id=manager.id, role=Role.MANAGER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(manager)

    manager_headers = auth_headers(manager.id, society_id, Role.MANAGER, [Role.MANAGER])
    resp = await client.get("/api/v1/properties", headers=manager_headers)
    assert resp.status_code == 200
    assert any(p["id"] == str(prop.id) for p in resp.json())


async def _seed_platform_owner(db_session: AsyncSession, mobile: str) -> User:
    owner = User(society_id=None, full_name="Platform Owner", mobile=mobile, status=UserStatus.ACTIVE)
    db_session.add(owner)
    await db_session.flush()
    db_session.add(UserRole(user_id=owner.id, role=Role.PLATFORM_OWNER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(owner)
    return owner


async def test_admin_can_toggle_its_own_property_mapping_default_on(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """New societies default to admin_can_manage_properties=True, so
    existing behavior is unchanged unless a Platform Owner locks it."""
    fixtures = two_societies_with_admins
    admin_headers = auth_headers(fixtures["a"]["admin_id"], fixtures["a"]["society_id"], Role.ADMIN, [Role.ADMIN])

    resp = await client.post(
        "/api/v1/properties/locations", json={"name": "Wing Z", "location_type": "WING"}, headers=admin_headers
    )
    assert resp.status_code == 200


async def test_platform_owner_can_lock_admin_out_of_property_mapping(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    fixtures = two_societies_with_admins
    society_id = fixtures["a"]["society_id"]
    admin_headers = auth_headers(fixtures["a"]["admin_id"], society_id, Role.ADMIN, [Role.ADMIN])

    owner = await _seed_platform_owner(db_session, "9700000050")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.patch(
        f"/api/v1/societies/{society_id}/admin-property-mapping-permission",
        json={"admin_can_manage_properties": False},
        headers=owner_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["admin_can_manage_properties"] is False
    # Audit fix: who/when this was last changed is now recorded.
    assert body["admin_mapping_updated_by"] == str(owner.id)
    assert body["admin_mapping_updated_at"] is not None

    resp = await client.post(
        "/api/v1/properties/locations", json={"name": "Wing Y", "location_type": "WING"}, headers=admin_headers
    )
    assert resp.status_code == 403

    loc = SocietyLocation(society_id=society_id, name="Wing X", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.commit()
    await db_session.refresh(loc)
    resp = await client.post(
        "/api/v1/properties",
        json={"location_id": str(loc.id), "house_number": "X-01", "house_type": "FLAT", "floor_number": 1},
        headers=admin_headers,
    )
    assert resp.status_code == 403

    # Turning it back on restores the Admin's access.
    resp = await client.patch(
        f"/api/v1/societies/{society_id}/admin-property-mapping-permission",
        json={"admin_can_manage_properties": True},
        headers=owner_headers,
    )
    assert resp.status_code == 200
    resp = await client.post(
        "/api/v1/properties/locations", json={"name": "Wing W", "location_type": "WING"}, headers=admin_headers
    )
    assert resp.status_code == 200


async def test_platform_owner_mapping_unaffected_by_admin_lock(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """The toggle only ever gates the Admin-facing endpoints — Platform
    Owner's own Society Mapping writes go through a completely separate
    code path (society_service.add_society_location/add_society_property)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    owner = await _seed_platform_owner(db_session, "9700000051")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    await client.patch(
        f"/api/v1/societies/{society_id}/admin-property-mapping-permission",
        json={"admin_can_manage_properties": False},
        headers=owner_headers,
    )

    resp = await client.post(
        f"/api/v1/societies/{society_id}/locations",
        json={"name": "Wing V", "location_type": "WING"},
        headers=owner_headers,
    )
    assert resp.status_code == 200


async def test_non_platform_owner_cannot_toggle_mapping_permission(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    fixtures = two_societies_with_admins
    society_id = fixtures["a"]["society_id"]
    admin_headers = auth_headers(fixtures["a"]["admin_id"], society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.patch(
        f"/api/v1/societies/{society_id}/admin-property-mapping-permission",
        json={"admin_can_manage_properties": False},
        headers=admin_headers,
    )
    assert resp.status_code == 403
