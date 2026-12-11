"""Complaint rating tests — Reports feature (v1.5/v1.6): a Resident can
rate the Manager who resolved a complaint they raised themselves; a
Sub-admin can rate any complaint within their assigned Wing/Row scope
(regardless of who raised it) or one they raised themselves even
outside that scope (a Sub-admin is a promoted Resident and keeps that
dual identity — Section 6). Either way: once, only after it's actually
RESOLVED/CLOSED, and it can never be changed afterward (no update/
delete endpoint exists)."""
import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, UserStatus
from app.models.identity import Property, PropertyResident, SocietyLocation, SubAdminScope, User, UserRole
from app.models.notifications import ResidentNotification
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed_resident_manager_and_complaint(db_session: AsyncSession, society_id, admin_id):
    loc = SocietyLocation(society_id=society_id, name="Wing A", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    prop = Property(
        society_id=society_id, location_id=loc.id, house_number="101",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()

    resident = User(society_id=society_id, full_name="Resident", mobile="9500000001", status=UserStatus.ACTIVE)
    manager = User(society_id=society_id, full_name="Manager", mobile="9500000002", status=UserStatus.ACTIVE)
    db_session.add_all([resident, manager])
    await db_session.flush()
    now = datetime.now(timezone.utc)
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=now))
    db_session.add(UserRole(user_id=manager.id, role=Role.MANAGER, assigned_at=now))
    db_session.add(
        PropertyResident(
            society_id=society_id, property_id=prop.id, resident_id=resident.id,
            relationship_type=RelationshipType.OWNER, is_active=True, created_at=now,
        )
    )
    await db_session.commit()
    await db_session.refresh(resident)
    await db_session.refresh(manager)
    await db_session.refresh(prop)
    return resident, manager, prop


async def _create_and_assign_complaint(client, resident_headers, admin_headers, property_id, manager_id):
    resp = await client.post(
        "/api/v1/complaints",
        json={
            "property_id": str(property_id), "category": "Plumbing", "title": "Leaky tap",
            "description": "Kitchen tap is leaking", "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    assert resp.status_code == 200
    complaint_id = resp.json()["id"]

    resp = await client.post(
        f"/api/v1/complaints/{complaint_id}/assign", json={"assigned_to": str(manager_id)}, headers=admin_headers
    )
    assert resp.status_code == 200
    return complaint_id


async def test_complaint_create_is_idempotent_per_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Offline-queue pilot (audit finding #3): a queued create replayed
    with the SAME idempotency_key after it already succeeded (e.g. the
    "online" sync fires twice, or the original response never reached
    the device) must be a safe 409, not a second complaint. A different
    key is a genuinely new complaint."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    resident, _manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    key = str(uuid.uuid4())
    body = {
        "property_id": str(prop.id), "category": "Plumbing", "title": "Leaky tap",
        "description": "Kitchen tap is leaking", "idempotency_key": key,
    }

    resp = await client.post("/api/v1/complaints", json=body, headers=resident_headers)
    assert resp.status_code == 200

    resp = await client.post("/api/v1/complaints", json=body, headers=resident_headers)
    assert resp.status_code == 409

    resp = await client.post(
        "/api/v1/complaints", json={**body, "idempotency_key": str(uuid.uuid4())}, headers=resident_headers
    )
    assert resp.status_code == 200


async def test_oversized_title_rejected_cleanly_not_a_raw_db_error(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Audit finding: title/category have no max_length, so a value past
    the Complaint model's VARCHAR(200)/(100) limit used to pass Pydantic
    validation and crash at the DB insert with a raw 500 instead of a
    clean 422. Confirms the fix, and that the app stays healthy right
    after (nothing left in a bad state)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    resident, _manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    resp = await client.post(
        "/api/v1/complaints",
        json={
            "property_id": str(prop.id), "category": "Plumbing", "title": "A" * 201,
            "description": "d", "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    assert resp.status_code == 422

    resp = await client.post(
        "/api/v1/complaints",
        json={
            "property_id": str(prop.id), "category": "B" * 101, "title": "fine",
            "description": "d", "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    assert resp.status_code == 422

    # App still healthy — a normal, in-bounds request right after still works.
    resp = await client.post(
        "/api/v1/complaints",
        json={
            "property_id": str(prop.id), "category": "Plumbing", "title": "Normal title",
            "description": "d", "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    assert resp.status_code == 200


async def test_assigning_a_complaint_notifies_the_manager(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """Audit finding: assign_complaint flipped the complaint to
    IN_PROGRESS and created the assignment row, but never told the
    Manager they had new work."""
    from app.services import notification_service

    sent = []

    async def _fake_send_push(db, user_id, payload):
        sent.append((user_id, payload))

    monkeypatch.setattr(notification_service.push_service, "send_push_to_user", _fake_send_push)

    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)

    notifications = (
        await db_session.execute(
            select(ResidentNotification).where(
                ResidentNotification.resident_id == manager.id,
                ResidentNotification.type == "COMPLAINT_ASSIGNED",
            )
        )
    ).scalars().all()
    assert len(notifications) == 1
    assert "Leaky tap" in notifications[0].message

    for _ in range(50):
        if sent:
            break
        await asyncio.sleep(0.01)
    assert len(sent) == 1
    assert sent[0][0] == manager.id
    assert sent[0][1]["type"] == "COMPLAINT_ASSIGNED"


async def test_resolving_a_complaint_notifies_the_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """Audit finding: update_status (including the RESOLVED/CLOSED
    transition the Resident is actively waiting on) never told the
    Resident who raised it."""
    from app.services import notification_service

    sent = []

    async def _fake_send_push(db, user_id, payload):
        sent.append((user_id, payload))

    monkeypatch.setattr(notification_service.push_service, "send_push_to_user", _fake_send_push)

    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)

    resp = await client.patch(
        f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers
    )
    assert resp.status_code == 200

    notifications = (
        await db_session.execute(
            select(ResidentNotification).where(
                ResidentNotification.resident_id == resident.id,
                ResidentNotification.type == "COMPLAINT_STATUS_CHANGED",
            )
        )
    ).scalars().all()
    assert len(notifications) == 1
    assert "Resolved" in notifications[0].message

    # _create_and_assign_complaint above also fires its own
    # COMPLAINT_ASSIGNED push (asserted separately in
    # test_assigning_a_complaint_notifies_the_manager) — filter to this
    # status-change push specifically.
    for _ in range(50):
        if any(p["type"] == "COMPLAINT_STATUS_CHANGED" for _, p in sent):
            break
        await asyncio.sleep(0.01)
    status_pushes = [(u, p) for u, p in sent if p["type"] == "COMPLAINT_STATUS_CHANGED"]
    assert len(status_pushes) == 1
    assert status_pushes[0][0] == resident.id


async def test_resident_can_rate_manager_after_complaint_resolved(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)

    resp = await client.patch(
        f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers
    )
    assert resp.status_code == 200

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 5}, headers=resident_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["rating"] == 5
    assert body["manager_id"] == str(manager.id)
    assert body["complaint_id"] == complaint_id


async def test_rating_rejected_before_complaint_resolved(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)

    # Still IN_PROGRESS (assign_complaint sets it) — not resolved yet.
    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 4}, headers=resident_headers)
    assert resp.status_code == 400


async def test_rating_rejected_for_someone_elses_complaint(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)
    await client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers)

    other_resident = User(society_id=society_id, full_name="Other Resident", mobile="9500000003", status=UserStatus.ACTIVE)
    db_session.add(other_resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=other_resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(other_resident)
    other_headers = auth_headers(other_resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 1}, headers=other_headers)
    assert resp.status_code == 403


async def test_rating_cannot_be_given_twice(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)
    await client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers)

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 3}, headers=resident_headers)
    assert resp.status_code == 200

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 5}, headers=resident_headers)
    assert resp.status_code == 409


async def test_rating_rejected_when_never_assigned_to_a_manager(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, _manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    resp = await client.post(
        "/api/v1/complaints",
        json={
            "property_id": str(prop.id), "category": "Other", "title": "Never assigned",
            "description": "...", "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    complaint_id = resp.json()["id"]
    # Admin resolves it directly without ever assigning a Manager.
    await client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers)

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 4}, headers=resident_headers)
    assert resp.status_code == 400


async def test_rating_out_of_range_rejected(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)
    await client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers)

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 6}, headers=resident_headers)
    assert resp.status_code == 422
    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 0}, headers=resident_headers)
    assert resp.status_code == 422


async def test_subadmin_can_rate_any_resolved_complaint_in_their_scope(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)
    await client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers)

    subadmin = User(society_id=society_id, full_name="Sub Admin", mobile="9500000010", status=UserStatus.ACTIVE)
    db_session.add(subadmin)
    await db_session.flush()
    now = datetime.now(timezone.utc)
    db_session.add(UserRole(user_id=subadmin.id, role=Role.SUB_ADMIN, assigned_at=now))
    db_session.add(SubAdminScope(society_id=society_id, sub_admin_id=subadmin.id, location_id=prop.location_id, assigned_by=admin_id, assigned_at=now))
    await db_session.commit()
    subadmin_headers = auth_headers(subadmin.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN])

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 5}, headers=subadmin_headers)
    assert resp.status_code == 200
    assert resp.json()["rated_by"] == str(subadmin.id)


async def test_subadmin_rejected_for_complaint_outside_scope_and_not_their_own(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)
    await client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers)

    other_wing = SocietyLocation(society_id=society_id, name="Wing B", location_type=LocationType.WING)
    db_session.add(other_wing)
    await db_session.flush()
    subadmin = User(society_id=society_id, full_name="Sub Admin", mobile="9500000011", status=UserStatus.ACTIVE)
    db_session.add(subadmin)
    await db_session.flush()
    now = datetime.now(timezone.utc)
    db_session.add(UserRole(user_id=subadmin.id, role=Role.SUB_ADMIN, assigned_at=now))
    # Scoped to Wing B, but the complaint's property is in Wing A.
    db_session.add(SubAdminScope(society_id=society_id, sub_admin_id=subadmin.id, location_id=other_wing.id, assigned_by=admin_id, assigned_at=now))
    await db_session.commit()
    subadmin_headers = auth_headers(subadmin.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN])

    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 2}, headers=subadmin_headers)
    assert resp.status_code == 403


async def test_subadmin_can_rate_own_complaint_even_outside_assigned_scope(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """A Sub-admin is a promoted Resident (Section 6) and keeps that
    dual identity — if they personally raised a complaint on their own
    property, they can still rate it once resolved even if that
    property falls outside the Wing/Row they're currently assigned to
    administer."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    wing_a = SocietyLocation(society_id=society_id, name="Wing A", location_type=LocationType.WING)
    wing_b = SocietyLocation(society_id=society_id, name="Wing B", location_type=LocationType.WING)
    db_session.add_all([wing_a, wing_b])
    await db_session.flush()

    # The Sub-admin's own home, in Wing B — outside the Wing A scope
    # they're about to be assigned.
    own_prop = Property(society_id=society_id, location_id=wing_b.id, house_number="B-1", house_type=HouseType.FLAT, floor_number=1, status="ACTIVE")
    db_session.add(own_prop)
    await db_session.flush()

    manager = User(society_id=society_id, full_name="Manager", mobile="9500000012", status=UserStatus.ACTIVE)
    subadmin = User(society_id=society_id, full_name="Sub Admin Resident", mobile="9500000013", status=UserStatus.ACTIVE)
    db_session.add_all([manager, subadmin])
    await db_session.flush()
    now = datetime.now(timezone.utc)
    db_session.add(UserRole(user_id=manager.id, role=Role.MANAGER, assigned_at=now))
    db_session.add(UserRole(user_id=subadmin.id, role=Role.RESIDENT, assigned_at=now))
    db_session.add(UserRole(user_id=subadmin.id, role=Role.SUB_ADMIN, assigned_at=now))
    db_session.add(
        PropertyResident(
            society_id=society_id, property_id=own_prop.id, resident_id=subadmin.id,
            relationship_type=RelationshipType.OWNER, is_active=True, created_at=now,
        )
    )
    db_session.add(SubAdminScope(society_id=society_id, sub_admin_id=subadmin.id, location_id=wing_a.id, assigned_by=admin_id, assigned_at=now))
    await db_session.commit()
    await db_session.refresh(subadmin)

    resident_headers = auth_headers(subadmin.id, society_id, Role.RESIDENT, [Role.RESIDENT, Role.SUB_ADMIN])
    complaint_id = await _create_and_assign_complaint(client, resident_headers, admin_headers, own_prop.id, manager.id)
    await client.patch(f"/api/v1/complaints/{complaint_id}/status", json={"status": "RESOLVED"}, headers=admin_headers)

    subadmin_headers = auth_headers(subadmin.id, society_id, Role.SUB_ADMIN, [Role.RESIDENT, Role.SUB_ADMIN])
    resp = await client.post(f"/api/v1/complaints/{complaint_id}/rating", json={"rating": 3}, headers=subadmin_headers)
    assert resp.status_code == 200


async def test_complaint_list_shows_where_it_comes_from(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: the Manager's/Admin's complaint list shows the
    complainant's house, its Wing/Row and their name, so it's clear which
    building the complaint is about."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    resident, manager, prop = await _seed_resident_manager_and_complaint(db_session, society_id, admin_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    manager_headers = auth_headers(manager.id, society_id, Role.MANAGER, [Role.MANAGER])
    await _create_and_assign_complaint(client, resident_headers, admin_headers, prop.id, manager.id)

    for headers in (manager_headers, admin_headers, resident_headers):
        resp = await client.get("/api/v1/complaints", headers=headers)
        assert resp.status_code == 200
        item = resp.json()[0]
        assert item["property_house_number"] == "101"
        assert item["location_name"] == "Wing A"
        assert item["location_type"] == "WING"
        assert item["resident_name"] == "Resident"
