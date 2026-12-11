"""A Resident opting in, on their own Profile page, to "only let in
visitors I've pre-approved" (PATCH /residents/property-links/{id}/
visitor-preference), and the Guard-side flag that opt-in surfaces
while typing a flat number for a walk-in visitor
(GET /visitors/flat-lookup). This flag is also the real rule
POST /visitors/walk-in enforces now — see test_visitors.py's
test_walk_in_is_auto_allowed_when_flat_does_not_require_pre_approval
and test_walk_in_requires_approval_when_any_active_resident_opts_in."""
import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, SocietyStatus, UserStatus
from app.models.identity import Property, PropertyResident, Society, SocietyLocation, User, UserRole
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed(
    db_session: AsyncSession, relationship: RelationshipType = RelationshipType.OWNER, link_active: bool = True,
) -> dict:
    society = Society(name="Visitor Pref Test Society", code=f"SOC-VISPREF-{uuid.uuid4().hex[:6]}", status=SocietyStatus.ACTIVE)
    db_session.add(society)
    await db_session.flush()

    wing = SocietyLocation(society_id=society.id, name="Wing A", location_type=LocationType.WING)
    db_session.add(wing)
    await db_session.flush()

    prop = Property(
        society_id=society.id, location_id=wing.id, house_number=f"A-{uuid.uuid4().hex[:4]}",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()

    resident = User(society_id=society.id, full_name="Resident", mobile=f"9{uuid.uuid4().hex[:9]}", status=UserStatus.ACTIVE)
    other_resident = User(society_id=society.id, full_name="Other Resident", mobile=f"9{uuid.uuid4().hex[:9]}", status=UserStatus.ACTIVE)
    guard = User(society_id=society.id, full_name="Guard", mobile=f"9{uuid.uuid4().hex[:9]}", status=UserStatus.ACTIVE)
    db_session.add_all([resident, other_resident, guard])
    await db_session.flush()
    db_session.add_all([
        UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)),
        UserRole(user_id=other_resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)),
        UserRole(user_id=guard.id, role=Role.SECURITY_GUARD, assigned_at=datetime.now(timezone.utc)),
    ])

    link = PropertyResident(
        society_id=society.id, property_id=prop.id, resident_id=resident.id,
        relationship_type=relationship, is_active=link_active, start_date=date.today(),
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(link)
    await db_session.commit()
    await db_session.refresh(link)

    return {
        "society": society, "prop": prop, "resident": resident, "other_resident": other_resident,
        "guard": guard, "link": link,
    }


def _resident_headers(user_id: uuid.UUID, society_id: uuid.UUID) -> dict:
    return auth_headers(user_id, society_id, Role.RESIDENT, [Role.RESIDENT])


def _guard_headers(user_id: uuid.UUID, society_id: uuid.UUID) -> dict:
    return auth_headers(user_id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])


async def test_owner_can_set_visitor_preference(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    resp = await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True},
        headers=_resident_headers(seeded["resident"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    assert resp.json()["requires_pre_approved_visitors_only"] is True


async def test_tenant_can_also_set_visitor_preference(client: AsyncClient, db_session: AsyncSession):
    """Unlike owner-contact, this isn't Owner/Tenant-specific."""
    seeded = await _seed(db_session, relationship=RelationshipType.TENANT)
    resp = await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True},
        headers=_resident_headers(seeded["resident"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    assert resp.json()["requires_pre_approved_visitors_only"] is True


async def test_resident_can_turn_preference_back_off(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    headers = _resident_headers(seeded["resident"].id, seeded["society"].id)
    await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True}, headers=headers,
    )
    resp = await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": False}, headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["requires_pre_approved_visitors_only"] is False


async def test_cannot_set_visitor_preference_on_someone_elses_link(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    resp = await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True},
        headers=_resident_headers(seeded["other_resident"].id, seeded["society"].id),
    )
    assert resp.status_code == 404


async def test_cannot_set_visitor_preference_on_inactive_link(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session, link_active=False)
    resp = await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True},
        headers=_resident_headers(seeded["resident"].id, seeded["society"].id),
    )
    assert resp.status_code == 409


async def test_guard_only_role_can_call_visitor_preference_rejected(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    resp = await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True},
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 403


async def test_guard_flat_lookup_shows_warning_when_resident_opted_in(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True},
        headers=_resident_headers(seeded["resident"].id, seeded["society"].id),
    )
    resp = await client.get(
        "/api/v1/visitors/flat-lookup",
        params={"house_number": seeded["prop"].house_number},
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["requires_pre_approval_warning"] is True
    assert body["house_number"] == seeded["prop"].house_number


async def test_guard_flat_lookup_no_warning_by_default(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    resp = await client.get(
        "/api/v1/visitors/flat-lookup",
        params={"house_number": seeded["prop"].house_number},
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    assert resp.json()["requires_pre_approval_warning"] is False


async def test_guard_flat_lookup_404_for_unknown_house_number(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    resp = await client.get(
        "/api/v1/visitors/flat-lookup",
        params={"house_number": "NO-SUCH-FLAT"},
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 404


async def test_guard_flat_lookup_is_society_scoped(client: AsyncClient, db_session: AsyncSession):
    """The same house_number exists in another society — a Guard must not
    be able to look it up cross-society."""
    seeded_a = await _seed(db_session)
    seeded_b = await _seed(db_session)
    resp = await client.get(
        "/api/v1/visitors/flat-lookup",
        params={"house_number": seeded_b["prop"].house_number},
        headers=_guard_headers(seeded_a["guard"].id, seeded_a["society"].id),
    )
    assert resp.status_code == 404


async def test_resident_cannot_call_guard_flat_lookup(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    resp = await client.get(
        "/api/v1/visitors/flat-lookup",
        params={"house_number": seeded["prop"].house_number},
        headers=_resident_headers(seeded["resident"].id, seeded["society"].id),
    )
    assert resp.status_code == 403


async def test_guard_list_flats_shows_structure_type_and_default_rule(client: AsyncClient, db_session: AsyncSession):
    """User-requested: the Guard's walk-in form now picks a flat from a
    dropdown (GET /visitors/guard-flats) instead of free-typing a house
    number — this is that dropdown's source."""
    seeded = await _seed(db_session)
    resp = await client.get(
        "/api/v1/visitors/guard-flats",
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["structure_type"] == "FLAT"
    assert len(body["flats"]) == 1
    flat = body["flats"][0]
    assert flat["property_id"] == str(seeded["prop"].id)
    assert flat["house_number"] == seeded["prop"].house_number
    assert flat["requires_pre_approval_warning"] is False


async def test_guard_list_flats_shows_bungalow_structure_type(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    seeded["society"].structure_type = HouseType.BUNGALOW
    await db_session.commit()

    resp = await client.get(
        "/api/v1/visitors/guard-flats",
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    assert resp.json()["structure_type"] == "BUNGALOW"


async def test_guard_list_flats_reflects_pre_approval_opt_in(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    await client.patch(
        f"/api/v1/residents/property-links/{seeded['link'].id}/visitor-preference",
        json={"requires_pre_approved_visitors_only": True},
        headers=_resident_headers(seeded["resident"].id, seeded["society"].id),
    )
    resp = await client.get(
        "/api/v1/visitors/guard-flats",
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    assert resp.json()["flats"][0]["requires_pre_approval_warning"] is True


async def test_guard_list_flats_excludes_inactive_properties(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    seeded["prop"].status = "INACTIVE"
    await db_session.commit()

    resp = await client.get(
        "/api/v1/visitors/guard-flats",
        headers=_guard_headers(seeded["guard"].id, seeded["society"].id),
    )
    assert resp.status_code == 200
    assert resp.json()["flats"] == []


async def test_guard_list_flats_is_society_scoped(client: AsyncClient, db_session: AsyncSession):
    seeded_a = await _seed(db_session)
    seeded_b = await _seed(db_session)
    resp = await client.get(
        "/api/v1/visitors/guard-flats",
        headers=_guard_headers(seeded_a["guard"].id, seeded_a["society"].id),
    )
    assert resp.status_code == 200
    house_numbers = {f["house_number"] for f in resp.json()["flats"]}
    assert seeded_a["prop"].house_number in house_numbers
    assert seeded_b["prop"].house_number not in house_numbers


async def test_resident_cannot_call_guard_list_flats(client: AsyncClient, db_session: AsyncSession):
    seeded = await _seed(db_session)
    resp = await client.get(
        "/api/v1/visitors/guard-flats",
        headers=_resident_headers(seeded["resident"].id, seeded["society"].id),
    )
    assert resp.status_code == 403
