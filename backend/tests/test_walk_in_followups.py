"""Walk-in follow-ups (user-requested): Allow/Deny from the bell, the
Resident's "waiting at the gate" list, the Guard's walk-in history, and the
3-minute timeout (with lazy expiry if the ringing loop never finished)."""
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import Role
from app.models.operations import VisitorWalkInRequest
from app.services import visitor_service
from tests.conftest import auth_headers
from tests.test_visitors import _seed_guard, _seed_resident_with_visitor


@pytest.fixture(autouse=True)
def _no_ringing_loop(monkeypatch):
    monkeypatch.setattr(visitor_service, "spawn_walk_in_notification_loop", lambda *args, **kwargs: None)


async def _walk_in(client: AsyncClient, guard_headers: dict, house_number: str, name: str) -> dict:
    resp = await client.post(
        "/api/v1/visitors/walk-in", data={"house_number": house_number, "visitor_name": name}, headers=guard_headers,
    )
    assert resp.status_code == 200
    return resp.json()


async def _setup(db_session: AsyncSession, two_societies_with_admins, guard_mobile: str):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_visitor(db_session, society_id, requires_pre_approved_visitors_only=True)
    guard = await _seed_guard(db_session, society_id, guard_mobile)
    return (
        prop,
        auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT]),
        auth_headers(guard.id, society_id, Role.SECURITY_GUARD, [Role.SECURITY_GUARD]),
    )


def test_timeout_is_three_minutes():
    assert visitor_service._WALK_IN_TIMEOUT_SECONDS == 180
    assert (visitor_service._WALK_IN_MAX_ATTEMPTS - 1) * visitor_service._WALK_IN_RESEND_INTERVAL_SECONDS == 180


async def test_bell_notification_links_to_request_and_shows_live_status(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    prop, resident_headers, guard_headers = await _setup(db_session, two_societies_with_admins, "9300000101")
    request = await _walk_in(client, guard_headers, prop.house_number, "Courier")
    assert request["expires_at"] is not None

    items = (await client.get("/api/v1/notifications/mine", headers=resident_headers)).json()["items"]
    walk_in = [n for n in items if n["type"] == "VISITOR_WALK_IN_REQUEST"]
    assert len(walk_in) == 1
    assert walk_in[0]["walk_in_request_id"] == request["id"]
    assert walk_in[0]["walk_in_status"] == "PENDING"

    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request['id']}/respond", json={"decision": "ALLOW"}, headers=resident_headers,
    )
    assert resp.status_code == 200
    items = (await client.get("/api/v1/notifications/mine", headers=resident_headers)).json()["items"]
    assert [n["walk_in_status"] for n in items if n["type"] == "VISITOR_WALK_IN_REQUEST"] == ["ALLOWED"]


async def test_resident_pending_list_shows_only_their_waiting_walk_ins(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    prop, resident_headers, guard_headers = await _setup(db_session, two_societies_with_admins, "9300000102")
    request = await _walk_in(client, guard_headers, prop.house_number, "Plumber")

    resp = await client.get("/api/v1/visitors/walk-in/pending-for-me", headers=resident_headers)
    assert resp.status_code == 200
    assert [(r["id"], r["status"], r["property_house_number"]) for r in resp.json()] == [
        (request["id"], "PENDING", prop.house_number)
    ]

    # Another society's resident never sees it.
    other = two_societies_with_admins["b"]
    _other_prop, other_resident = await _seed_resident_with_visitor(
        db_session, other["society_id"], requires_pre_approved_visitors_only=True
    )
    other_headers = auth_headers(other_resident.id, other["society_id"], Role.RESIDENT, [Role.RESIDENT])
    assert (await client.get("/api/v1/visitors/walk-in/pending-for-me", headers=other_headers)).json() == []

    await client.post(
        f"/api/v1/visitors/walk-in/{request['id']}/respond", json={"decision": "DENY"}, headers=resident_headers,
    )
    assert (await client.get("/api/v1/visitors/walk-in/pending-for-me", headers=resident_headers)).json() == []

    # Guard-only / Resident-only endpoints.
    assert (await client.get("/api/v1/visitors/walk-in/pending-for-me", headers=guard_headers)).status_code == 403


async def test_guard_history_keeps_every_outcome(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    prop, resident_headers, guard_headers = await _setup(db_session, two_societies_with_admins, "9300000103")
    denied = await _walk_in(client, guard_headers, prop.house_number, "Salesman")
    await client.post(
        f"/api/v1/visitors/walk-in/{denied['id']}/respond", json={"decision": "DENY"}, headers=resident_headers,
    )
    waiting = await _walk_in(client, guard_headers, prop.house_number, "Friend")

    resp = await client.get("/api/v1/visitors/walk-in/history", headers=guard_headers)
    assert resp.status_code == 200
    page = resp.json()
    assert page["total"] == 2
    assert [(r["id"], r["status"]) for r in page["items"]] == [
        (waiting["id"], "PENDING"),
        (denied["id"], "DENIED"),
    ]
    assert page["items"][1]["resolved_at"] is not None

    # Another society's guard sees none of it; a Resident can't read it.
    other = two_societies_with_admins["b"]
    other_guard = await _seed_guard(db_session, other["society_id"], "9300000104")
    other_headers = auth_headers(other_guard.id, other["society_id"], Role.SECURITY_GUARD, [Role.SECURITY_GUARD])
    assert (await client.get("/api/v1/visitors/walk-in/history", headers=other_headers)).json()["total"] == 0
    assert (await client.get("/api/v1/visitors/walk-in/history", headers=resident_headers)).status_code == 403


async def test_stale_pending_request_is_expired_on_read(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """If the ringing loop died (e.g. server restart), a request must not
    stay "waiting" forever — reads expire it once past the deadline."""
    prop, resident_headers, guard_headers = await _setup(db_session, two_societies_with_admins, "9300000105")
    request = await _walk_in(client, guard_headers, prop.house_number, "Late Visitor")
    row = await db_session.get(VisitorWalkInRequest, request["id"])
    row.created_at = datetime.now(timezone.utc) - timedelta(minutes=4)
    await db_session.commit()

    assert (await client.get("/api/v1/visitors/walk-in/pending-for-me", headers=resident_headers)).json() == []
    history = (await client.get("/api/v1/visitors/walk-in/history", headers=guard_headers)).json()["items"]
    assert history[0]["status"] == "EXPIRED"
    resp = await client.post(
        f"/api/v1/visitors/walk-in/{request['id']}/respond", json={"decision": "ALLOW"}, headers=resident_headers,
    )
    assert resp.status_code == 409


async def test_recent_pending_request_is_not_expired_early(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    prop, _resident_headers, guard_headers = await _setup(db_session, two_societies_with_admins, "9300000106")
    request = await _walk_in(client, guard_headers, prop.house_number, "On Time")
    row = await db_session.get(VisitorWalkInRequest, request["id"])
    row.created_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    await db_session.commit()

    resp = await client.get(f"/api/v1/visitors/walk-in/{request['id']}", headers=guard_headers)
    assert resp.json()["status"] == "PENDING"


@pytest.mark.parametrize(("house_type", "word"), [("FLAT", "Flat"), ("BUNGALOW", "House")])
async def test_walk_in_message_says_house_or_flat(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, house_type, word
):
    """User-requested: a Row/House (bungalow) society's walk-in
    notification said "Flat B-2" — it should say "House B-2"."""
    from app.models.enums import HouseType

    prop, resident_headers, guard_headers = await _setup(db_session, two_societies_with_admins, "9300000191")
    prop.house_type = HouseType(house_type)
    await db_session.commit()
    await _walk_in(client, guard_headers, prop.house_number, "Courier")
    items = (await client.get("/api/v1/notifications/mine", headers=resident_headers)).json()["items"]
    message = next(n["message"] for n in items if n["type"] == "VISITOR_WALK_IN_REQUEST")
    assert f"({word} {prop.house_number})" in message
