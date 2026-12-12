"""Admin/Sub-admin visitor listing — GET /visitors was missing entirely
before this; only Resident's-own (/mine) and Guard's restricted
projection (/guard-view) existed."""
import asyncio
import uuid
from datetime import date, datetime, timezone

import pytest
from fastapi import HTTPException
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, UserStatus
from app.models.identity import Property, PropertyResident, SocietyLocation, User, UserRole
from app.models.notifications import ResidentNotification
from app.models.operations import Visitor, VisitorLog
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


async def _seed_resident_with_visitor(
    db_session: AsyncSession, society_id, requires_pre_approved_visitors_only: bool = False,
):
    """requires_pre_approved_visitors_only defaults to False — the real
    model default ("allow all visitors") — but most of this file's
    walk-in tests are about the explicit Allow/Deny mechanics, which only
    engage when a flat's Resident has opted into pre-approved-only; those
    call sites pass True explicitly."""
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
            requires_pre_approved_visitors_only=requires_pre_approved_visitors_only,
        )
    )
    await db_session.commit()
    await db_session.refresh(prop)
    await db_session.refresh(resident)
    return prop, resident


async def test_visitor_pre_approve_is_idempotent_per_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Offline-queue rollout (third write converted after Complaints and
    Amenity bookings): a queued pre-approve replayed with the SAME
    idempotency_key after it already succeeded must be a safe 409, not
    a duplicate visitor. A different key is a genuinely new visitor."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    key = str(uuid.uuid4())
    body = {"property_id": str(prop.id), "visitor_name": "Courier Guy", "visit_date": date.today().isoformat(), "idempotency_key": key}

    resp = await client.post("/api/v1/visitors", json=body, headers=resident_headers)
    assert resp.status_code == 200

    resp = await client.post("/api/v1/visitors", json=body, headers=resident_headers)
    assert resp.status_code == 409

    resp = await client.post(
        "/api/v1/visitors", json={**body, "idempotency_key": str(uuid.uuid4())}, headers=resident_headers
    )
    assert resp.status_code == 200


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
        json={"property_id": str(prop.id), "visitor_name": "Courier Guy", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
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
        json={"property_id": str(prop.id), "visitor_name": "Courier Guy", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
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
        json={"property_id": str(prop.id), "visitor_name": "Courier", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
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
            "approval_type": "ALL_TIME", "idempotency_key": str(uuid.uuid4()),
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
            "approval_type": "ALL_TIME", "idempotency_key": str(uuid.uuid4()),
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
        json={"property_id": str(prop.id), "visitor_name": "Amazon Delivery", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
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


async def test_guard_marking_entry_also_sends_a_push_notification(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """Audit finding: the in-app row alone can be missed (same "notification
    miss ho jaata hai" reasoning behind the walk-in bell's push) — entry
    now also fires a push, fire-and-forget via spawn_background."""
    from app.services import notification_service

    sent = []

    async def _fake_send_push(db, user_id, payload):
        sent.append((user_id, payload))

    monkeypatch.setattr(notification_service.push_service, "send_push_to_user", _fake_send_push)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000030")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Amazon Delivery", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]

    await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)

    for _ in range(50):
        if sent:
            break
        await asyncio.sleep(0.01)

    assert len(sent) == 1
    assert sent[0][0] == resident.id
    assert sent[0][1]["type"] == "VISITOR_ENTERED"
    assert "Amazon Delivery" in sent[0][1]["body"]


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
            "approval_type": "ALL_TIME", "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]

    resp = await client.get("/api/v1/visitors/guard-view", headers=guard_headers)
    assert resp.status_code == 200
    row = next(v for v in resp.json() if v["id"] == visitor_id)
    assert row["approval_type"] == "ALL_TIME"
    assert row["currently_inside"] is False
    assert row["created_at"] is not None  # date+time, not just visit_date

    await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)

    resp = await client.get("/api/v1/visitors/guard-view", headers=guard_headers)
    row = next(v for v in resp.json() if v["id"] == visitor_id)
    assert row["currently_inside"] is True


async def test_guard_create_walk_in_request_notifies_the_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """User-requested "bell": Guard-initiated, no prior pre-approval.
    Only checks the immediate response + in-app fallback notification —
    not the push resend loop's timing (see test_walk_in_resend_loop_*)."""
    from app.services import visitor_service
    # Stubbed rather than shortened: with one attempt and no interval the
    # real loop could flip the request to EXPIRED before the GET below ran.
    spawned = []
    monkeypatch.setattr(
        visitor_service, "spawn_walk_in_notification_loop",
        lambda *args, **kwargs: spawned.append(args),
    )

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000020")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        data={"house_number": prop.house_number, "visitor_name": "Pizza Delivery"},
        headers=guard_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "PENDING"
    assert body["property_house_number"] == prop.house_number
    request_id = body["id"]

    resp = await client.get(f"/api/v1/visitors/walk-in/{request_id}", headers=guard_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "PENDING"
    assert len(spawned) == 1

    notifications = (
        await db_session.execute(
            select(ResidentNotification).where(
                ResidentNotification.resident_id == resident.id,
                ResidentNotification.type == "VISITOR_WALK_IN_REQUEST",
            )
        )
    ).scalars().all()
    assert len(notifications) == 1
    assert "Pizza Delivery" in notifications[0].message


async def test_walk_in_request_creation_is_rate_limited_per_guard(
    db_session: AsyncSession, two_societies_with_admins
):
    """Audit finding: a Guard account could otherwise ring a flat's push
    indefinitely (CLAUDE.md names rate limiting on sensitive actions —
    this endpoint had none). Calls the service directly, same as
    test_resident_allowing_walk_in_request_creates_an_entered_visitor,
    so the notification resend loop never gets spawned here."""
    from app.services import visitor_service

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, _resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000031")

    statuses = []
    for _ in range(visitor_service._WALK_IN_CREATE_MAX_PER_HOUR + 1):
        try:
            await visitor_service.create_walk_in_request(
                db_session, society_id, guard.id, prop.house_number, "Repeat Visitor"
            )
            statuses.append(200)
        except HTTPException as exc:
            statuses.append(exc.status_code)

    assert statuses[-1] == 429


async def test_guard_create_walk_in_request_unknown_house_number_404(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    guard = await _seed_guard(db_session, society_id, "9300000021")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        data={"house_number": "NO-SUCH-FLAT", "visitor_name": "Someone"},
        headers=guard_headers,
    )
    assert resp.status_code == 404


async def test_resident_allowing_walk_in_request_creates_an_entered_visitor(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    from app.services import visitor_service

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000022")

    request, house_number, resident_ids = await visitor_service.create_walk_in_request(
        db_session, society_id, guard.id, prop.house_number, "Courier"
    )
    assert resident_ids == [resident.id]

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request.id}/respond",
        json={"decision": "ALLOW"},
        headers=resident_headers,
    )
    assert resp.status_code == 200

    await db_session.refresh(request)
    assert request.status == "ALLOWED"
    assert request.resolved_by_resident_id == resident.id
    assert request.resulting_visitor_id is not None

    visitor = (await db_session.execute(select(Visitor).where(Visitor.id == request.resulting_visitor_id))).scalar_one()
    assert visitor.status == "ENTERED"
    assert visitor.visitor_name == "Courier"
    assert visitor.resident_id == resident.id

    log = (await db_session.execute(select(VisitorLog).where(VisitorLog.visitor_id == visitor.id))).scalar_one()
    assert log.guard_id == guard.id
    assert log.entry_at is not None


async def test_resident_denying_walk_in_request_creates_no_visitor(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    from app.services import visitor_service

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000023")

    request, _, _ = await visitor_service.create_walk_in_request(
        db_session, society_id, guard.id, prop.house_number, "Stranger"
    )
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request.id}/respond",
        json={"decision": "DENY"},
        headers=resident_headers,
    )
    assert resp.status_code == 200

    await db_session.refresh(request)
    assert request.status == "DENIED"
    assert request.resulting_visitor_id is None


async def test_walk_in_request_cannot_be_resolved_twice(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    from app.services import visitor_service

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000024")

    request, _, _ = await visitor_service.create_walk_in_request(
        db_session, society_id, guard.id, prop.house_number, "Twice"
    )
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request.id}/respond", json={"decision": "ALLOW"}, headers=resident_headers
    )
    assert resp.status_code == 200

    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request.id}/respond", json={"decision": "DENY"}, headers=resident_headers
    )
    assert resp.status_code == 409


async def test_unrelated_resident_cannot_respond_to_walk_in_request(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    from app.services import visitor_service

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000025")

    other_loc = SocietyLocation(society_id=society_id, name="Wing Other", location_type=LocationType.WING)
    db_session.add(other_loc)
    await db_session.flush()
    other_prop = Property(
        society_id=society_id, location_id=other_loc.id, house_number="V-2",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(other_prop)
    await db_session.flush()
    other_resident = User(society_id=society_id, full_name="Other Resident", mobile="9300000026", status=UserStatus.ACTIVE)
    db_session.add(other_resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=other_resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    db_session.add(
        PropertyResident(
            society_id=society_id, property_id=other_prop.id, resident_id=other_resident.id,
            relationship_type=RelationshipType.OWNER, is_active=True, created_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    request, _, _ = await visitor_service.create_walk_in_request(
        db_session, society_id, guard.id, prop.house_number, "Someone"
    )
    other_headers = auth_headers(other_resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request.id}/respond", json={"decision": "ALLOW"}, headers=other_headers
    )
    assert resp.status_code == 403


async def test_respond_via_token_accepts_valid_token_and_rejects_wrong_one(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    from app.services import visitor_service

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000027")

    request, _, _ = await visitor_service.create_walk_in_request(
        db_session, society_id, guard.id, prop.house_number, "Via Token"
    )

    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request.id}/respond-via-token",
        json={"resident_id": str(resident.id), "decision": "ALLOW", "token": "wrong-token"},
    )
    assert resp.status_code == 403

    valid_token = visitor_service.walk_in_response_token(request.id, resident.id)
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request.id}/respond-via-token",
        json={"resident_id": str(resident.id), "decision": "ALLOW", "token": valid_token},
    )
    assert resp.status_code == 200
    await db_session.refresh(request)
    assert request.status == "ALLOWED"


async def test_walk_in_resend_loop_expires_when_nobody_responds(
    db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    from app.services import visitor_service
    monkeypatch.setattr(visitor_service, "_WALK_IN_MAX_ATTEMPTS", 1)
    monkeypatch.setattr(visitor_service, "_WALK_IN_RESEND_INTERVAL_SECONDS", 0)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000028")

    request, house_number, resident_ids = await visitor_service.create_walk_in_request(
        db_session, society_id, guard.id, prop.house_number, "Nobody Home"
    )
    await visitor_service._run_walk_in_notification_loop(request.id, resident_ids, "Nobody Home", house_number)

    await db_session.refresh(request)
    assert request.status == "EXPIRED"


async def test_walk_in_is_auto_allowed_when_flat_does_not_require_pre_approval(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: a flat whose Resident(s) haven't opted into
    "only pre-approved visitors" (the default) no longer waits on an
    Allow/Deny push at all — the walk-in is let in immediately, same
    outcome as if the Resident had approved it themselves."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000040")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        data={"house_number": prop.house_number, "visitor_name": "Amazon Delivery"},
        headers=guard_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ALLOWED"
    request_id = body["id"]

    from app.services import visitor_service
    row, _house_number = await visitor_service.get_walk_in_request(db_session, society_id, request_id)
    assert row.resolved_by_resident_id is None  # nobody actually responded
    assert row.resulting_visitor_id is not None

    visitor = (await db_session.execute(select(Visitor).where(Visitor.id == row.resulting_visitor_id))).scalar_one()
    assert visitor.status == "ENTERED"
    assert visitor.visitor_name == "Amazon Delivery"
    assert visitor.resident_id == resident.id

    log = (await db_session.execute(select(VisitorLog).where(VisitorLog.visitor_id == visitor.id))).scalar_one()
    assert log.guard_id == guard.id

    # Still gets an FYI notification even though no action was needed.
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


async def test_walk_in_auto_allow_does_not_spawn_notification_loop(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """Regression guard: an auto-allowed walk-in must not get the
    repeated Allow/Deny push resend treatment — there's no pending
    decision left to chase."""
    from app.services import visitor_service

    spawned = []
    monkeypatch.setattr(
        visitor_service, "spawn_walk_in_notification_loop",
        lambda *args, **kwargs: spawned.append(args),
    )

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, _resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000041")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        data={"house_number": prop.house_number, "visitor_name": "Courier"},
        headers=guard_headers,
    )
    assert resp.status_code == 200
    assert spawned == []


async def test_walk_in_requires_approval_when_any_active_resident_opts_in(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Strictest wins — if even one active Resident on the flat has
    turned on "only pre-approved visitors", the whole flat still waits
    on the Allow/Deny push, even though another co-resident is fine with
    anyone."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, _resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=False)
    strict_resident = User(
        society_id=society_id, full_name="Strict Co-Resident", mobile="9300000042", status=UserStatus.ACTIVE,
    )
    db_session.add(strict_resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=strict_resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    db_session.add(
        PropertyResident(
            society_id=society_id, property_id=prop.id, resident_id=strict_resident.id,
            relationship_type=RelationshipType.TENANT, is_active=True, created_at=datetime.now(timezone.utc),
            requires_pre_approved_visitors_only=True,
        )
    )
    await db_session.commit()
    guard = await _seed_guard(db_session, society_id, "9300000043")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        data={"house_number": prop.house_number, "visitor_name": "Stranger"},
        headers=guard_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "PENDING"


async def test_walk_in_mobile_number_is_captured_on_auto_allow(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: the walk-in form never captured a mobile number
    at all — the Guard's/Admin's visitor tables always showed "—" for
    one. Covers the auto-allow path (requires_pre_approved_visitors_only
    is False, the default)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, _resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000044")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        data={"house_number": prop.house_number, "visitor_name": "Amazon Delivery", "visitor_mobile": "9988776655"},
        headers=guard_headers,
    )
    assert resp.status_code == 200
    request_id = resp.json()["id"]

    from app.services import visitor_service
    row, _house_number = await visitor_service.get_walk_in_request(db_session, society_id, request_id)
    visitor = (await db_session.execute(select(Visitor).where(Visitor.id == row.resulting_visitor_id))).scalar_one()
    assert visitor.visitor_mobile == "9988776655"


async def test_walk_in_mobile_number_is_captured_when_resident_approves(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Same coverage as above, for the manual-approval path (a flat that
    requires pre-approved visitors only)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(
        db_session, society_id, requires_pre_approved_visitors_only=True,
    )
    guard = await _seed_guard(db_session, society_id, "9300000045")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        data={"house_number": prop.house_number, "visitor_name": "Stranger", "visitor_mobile": "9112233445"},
        headers=guard_headers,
    )
    assert resp.status_code == 200
    request_id = resp.json()["id"]

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request_id}/respond", json={"decision": "ALLOW"}, headers=resident_headers
    )
    assert resp.status_code == 200

    from app.services import visitor_service
    row, _house_number = await visitor_service.get_walk_in_request(db_session, society_id, request_id)
    visitor = (await db_session.execute(select(Visitor).where(Visitor.id == row.resulting_visitor_id))).scalar_one()
    assert visitor.visitor_mobile == "9112233445"


_FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


async def test_guard_mark_entry_captures_photo_and_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: Guard's live in-app camera photo + GPS fix at
    entry — neither blocks marking entry (both optional)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000030")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Plumber", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]

    resp = await client.post(
        f"/api/v1/visitors/{visitor_id}/entry",
        files={"photo": ("visitor.jpg", _FAKE_JPEG, "image/jpeg")},
        data={"latitude": "22.72", "longitude": "75.86"},
        headers=guard_headers,
    )
    assert resp.status_code == 200

    resp = await client.get(f"/api/v1/visitors/{visitor_id}/logs", headers=guard_headers)
    assert resp.status_code == 200
    logs = resp.json()
    assert len(logs) == 1
    assert logs[0]["has_photo"] is True
    assert logs[0]["entry_latitude"] == 22.72
    assert logs[0]["entry_longitude"] == 75.86

    resp = await client.get(
        f"/api/v1/visitors/{visitor_id}/logs/{logs[0]['id']}/photo", headers=guard_headers
    )
    assert resp.status_code == 200
    assert resp.content == _FAKE_JPEG


async def test_guard_mark_exit_captures_location(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    guard = await _seed_guard(db_session, society_id, "9300000031")
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Electrician", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]
    await client.post(f"/api/v1/visitors/{visitor_id}/entry", headers=guard_headers)

    resp = await client.post(
        f"/api/v1/visitors/{visitor_id}/exit",
        data={"latitude": "22.73", "longitude": "75.87"},
        headers=guard_headers,
    )
    assert resp.status_code == 200

    resp = await client.get(f"/api/v1/visitors/{visitor_id}/logs", headers=resident_headers)
    assert resp.status_code == 200
    logs = resp.json()
    assert logs[0]["exit_latitude"] == 22.73
    assert logs[0]["exit_longitude"] == 75.87
    assert logs[0]["has_photo"] is False


async def test_unrelated_resident_cannot_view_visitor_logs(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    other_resident = User(society_id=society_id, full_name="Other", mobile="9300000032", status=UserStatus.ACTIVE)
    db_session.add(other_resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=other_resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/visitors",
        json={"property_id": str(prop.id), "visitor_name": "Guest", "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4()),
        },
        headers=resident_headers,
    )
    visitor_id = resp.json()["id"]

    other_headers = auth_headers(other_resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.get(f"/api/v1/visitors/{visitor_id}/logs", headers=other_headers)
    assert resp.status_code == 403


async def test_walk_in_photo_is_served_and_carried_to_resulting_visitor_log(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    from app.services import visitor_service

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, "9300000033")
    guard_headers = auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD])

    resp = await client.post(
        "/api/v1/visitors/walk-in",
        files={"photo": ("visitor.jpg", _FAKE_JPEG, "image/jpeg")},
        data={"house_number": prop.house_number, "visitor_name": "Gas Delivery", "latitude": "22.70", "longitude": "75.85"},
        headers=guard_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["has_photo"] is True
    request_id = body["id"]

    resp = await client.get(f"/api/v1/visitors/walk-in/{request_id}/photo", headers=guard_headers)
    assert resp.status_code == 200
    assert resp.content == _FAKE_JPEG

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request_id}/respond", json={"decision": "ALLOW"}, headers=resident_headers
    )
    assert resp.status_code == 200

    row, _house_number = await visitor_service.get_walk_in_request(db_session, society_id, request_id)
    visitor_id = row.resulting_visitor_id
    assert visitor_id is not None

    resp = await client.get(f"/api/v1/visitors/{visitor_id}/logs", headers=guard_headers)
    logs = resp.json()
    assert logs[0]["has_photo"] is True
    assert logs[0]["entry_latitude"] == 22.70


async def test_pre_approve_for_a_past_date_is_refused(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: pre-approving a visitor for a day already gone by
    used to be accepted. Today is still fine."""
    from datetime import timedelta

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    body = {"property_id": str(prop.id), "visitor_name": "Courier"}
    past = (date.today() - timedelta(days=1)).isoformat()
    resp = await client.post("/api/v1/visitors", json={**body, "visit_date": past, "idempotency_key": str(uuid.uuid4())}, headers=headers)
    assert resp.status_code == 422
    resp = await client.post(
        "/api/v1/visitors", json={**body, "visit_date": date.today().isoformat(), "idempotency_key": str(uuid.uuid4())}, headers=headers,
    )
    assert resp.status_code == 200
