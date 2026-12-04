"""Admin/Sub-admin visitor listing — GET /visitors was missing entirely
before this; only Resident's-own (/mine) and Guard's restricted
projection (/guard-view) existed."""
from datetime import date, datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, UserStatus
from app.models.identity import Property, PropertyResident, SocietyLocation, User, UserRole
from app.models.notifications import ResidentNotification
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed_guard(db_session: AsyncSession, society_id, mobile: str) -> User:
    guard = User(society_id=society_id, full_name="Gate Guard", mobile=mobile, status=UserStatus.ACTIVE)
    db_session.add(guard)
    await db_session.flush()
    db_session.add(UserRole(user_id=guard.id, role=Role.SECURITY_GUARD, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(guard)
    return guard


async def _seed_resident_with_visitor(db_session: AsyncSession, society_id):
    loc = SocietyLocation(society_id=society_id, name="Wing V", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    prop = Property(
        society_id=society_id, location_id=loc.id, house_number="V-1",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()

    resident = User(society_id=society_id, full_name="Visitor Test Resident", mobile="9300000001", status=UserStatus.ACTIVE)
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


async def test_admin_can_list_all_visitors_in_society(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    fixtures = two_societies_with_admins
    society_id = fixtures["a"]["society_id"]
    admin_id = fixtures["a"]["admin_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Courier Guy", "visit_date": date.today().isoformat()},
        headers=resident_headers,
    )
    assert resp.status_code == 200

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/visitors", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["items"][0]["visitor_name"] == "Courier Guy"


async def test_admin_visitor_list_scoped_to_own_society(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    fixtures = two_societies_with_admins
    prop, resident = await _seed_resident_with_visitor(db_session, fixtures["a"]["society_id"])
    resident_headers = auth_headers(resident.id, fixtures["a"]["society_id"], Role.RESIDENT, [Role.RESIDENT])
    await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Courier Guy", "visit_date": date.today().isoformat()},
        headers=resident_headers,
    )

    other_admin_headers = auth_headers(fixtures["b"]["admin_id"], fixtures["b"]["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/visitors", headers=other_admin_headers)
    assert resp.status_code == 200
    assert resp.json()["total"] == 0


async def test_one_time_visitor_entry_then_exit_is_terminal(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Regression — ONE_TIME (the pre-existing default/only behavior
    before approval_type was added) must still work exactly as before:
    PRE_APPROVED -> ENTERED -> EXITED, and a second entry attempt is
    rejected (visit is over)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000010")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Courier", "visit_date": date.today().isoformat()},
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]
    assert resp.json()["approval_type"] == "ONE_TIME"

    resp = await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ENTERED"
    assert resp.json()["currently_inside"] is True

    resp = await client.post(f"/api/v1/visitors/{visitor_id}/exit", headers=guard_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "EXITED"
    assert resp.json()["currently_inside"] is False

    # Terminal — a one-time visitor can't enter again after exiting.
    resp = await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)
    assert resp.status_code == 409


async def test_all_time_visitor_can_enter_and_exit_repeatedly(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: a recurring (ALL_TIME) visitor — e.g. daily
    domestic help — keeps their approval across multiple visits instead
    of it being consumed by the first one."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000011")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={
            "property_id": str(prop.id), "visitor_name": "Maid", "visit_date": date.today().isoformat(),
            "approval_type": "ALL_TIME",
        },
        headers=resident_headers,
    )
    assert resp.status_code == 200
    visitor_id = resp.json()["id"]
    assert resp.json()["approval_type"] == "ALL_TIME"

    for _ in range(2):  # two separate "days"/visits
        resp = await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)
        assert resp.status_code == 200
        # Unlike ONE_TIME, status never moves away from PRE_APPROVED.
        assert resp.json()["status"] == "PRE_APPROVED"
        assert resp.json()["currently_inside"] is True

        resp = await client.post(f"/api/v1/visitors/{visitor_id}/exit", headers=guard_headers)
        assert resp.status_code == 200
        assert resp.json()["status"] == "PRE_APPROVED"
        assert resp.json()["currently_inside"] is False


async def test_all_time_visitor_cannot_double_enter_without_exit(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000012")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={
            "property_id": str(prop.id), "visitor_name": "Driver", "visit_date": date.today().isoformat(),
            "approval_type": "ALL_TIME",
        },
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]

    resp = await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)
    assert resp.status_code == 200

    resp = await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)
    assert resp.status_code == 409

    resp = await client.post(f"/api/v1/visitors/{visitor_id}/exit", headers=guard_headers)
    assert resp.status_code == 200

    # Can't exit twice either — not inside anymore.
    resp = await client.post(f"/api/v1/visitors/{visitor_id}/exit", headers=guard_headers)
    assert resp.status_code == 409


async def test_guard_marking_entry_notifies_the_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: Resident gets an in-app notification the moment
    the Guard marks their visitor's entry, for both approval types."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000013")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Amazon Delivery", "visit_date": date.today().isoformat()},
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]

    await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)

    notifications = (
        await db_session.execute(
            select(ResidentNotification).where(
                ResidentNotification.resident_id == resident.id,
                ResidentNotification.type == "VISITOR_ENTERED",
            )
        )
    ).scalars().all()
    assert len(notifications) == 1
    assert "Amazon Delivery" in notifications[0].message


async def test_guard_view_reflects_approval_type_and_currently_inside(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000014")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={
            "property_id": str(prop.id), "visitor_name": "Plumber", "visit_date": date.today().isoformat(),
            "approval_type": "ALL_TIME",
        },
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]

    resp = await client.get("/api/v1/visitors/guard-view", headers=guard_headers)
    assert resp.status_code == 200
    row = next(v for v in resp.json() if v["id"] == visitor_id)
    assert row["approval_type"] == "ALL_TIME"
    assert row["currently_inside"] is False

    await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)

    resp = await client.get("/api/v1/visitors/guard-view", headers=guard_headers)
    row = next(v for v in resp.json() if v["id"] == visitor_id)
    assert row["currently_inside"] is True
