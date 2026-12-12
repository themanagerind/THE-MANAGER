"""Manager login approval per phone (user-requested): a phone the society
hasn't allowed waits for the Admin or a Sub-admin; allowing a new phone
signs the old one out; requests expire after 30 minutes."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis_client import get_redis
from app.core.security import DEVICE_SIGNED_OUT
from app.models.devices import StaffDeviceLogin
from app.models.enums import Role, UserStatus
from app.models.identity import User, UserRole
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio

PHONE_1 = "phone-one-1111"
PHONE_2 = "phone-two-2222"


@pytest.fixture(autouse=True)
def _fixed_otp(monkeypatch):
    from app.services import otp_service

    monkeypatch.setattr(otp_service, "_generate_otp", lambda: "123456")


async def _otp_login(client: AsyncClient, mobile: str, device_id: str | None, label: str = "Chrome on Android") -> dict:
    await get_redis().delete(f"otp:cooldown:{mobile}", f"otp:rate:{mobile}")
    assert (await client.post("/api/v1/auth/otp/request", json={"mobile": mobile})).status_code == 200
    body = {"mobile": mobile, "otp": "123456"}
    if device_id:
        body |= {"device_id": device_id, "device_label": label}
    resp = await client.post("/api/v1/auth/otp/verify", json=body)
    return {"status": resp.status_code, **(resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {})}


async def _make_manager(client: AsyncClient, fx: dict, mobile: str) -> None:
    resp = await client.post(
        "/api/v1/staff", json={"full_name": "Suresh Manager", "mobile": mobile, "role": "MANAGER"},
        headers=auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN]),
    )
    assert resp.status_code == 200, resp.text


async def _make_subadmin(db_session: AsyncSession, society_id) -> dict:
    user = User(society_id=society_id, full_name="Sunita Sub", mobile=f"9{uuid.uuid4().hex[:9]}", status=UserStatus.ACTIVE)
    db_session.add(user)
    await db_session.flush()
    db_session.add(UserRole(user_id=user.id, role=Role.SUB_ADMIN, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    return auth_headers(user.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN, Role.RESIDENT])


async def _poll(client: AsyncClient, poll_token: str):
    return await client.post("/api/v1/auth/login-requests/status", json={"poll_token": poll_token})


async def _approve(client: AsyncClient, headers: dict, request_id: str, approve: bool = True):
    return await client.post(f"/api/v1/staff/login-requests/{request_id}/decision", json={"approve": approve}, headers=headers)


async def _approved_tokens(client: AsyncClient, mobile: str, device: str, approver: dict) -> dict:
    pending = (await _otp_login(client, mobile, device))["pending"]
    assert (await _approve(client, approver, pending["request_id"])).status_code == 200
    return (await _poll(client, pending["poll_token"])).json()["tokens"]


def _bearer(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def test_new_phone_waits_for_admin_then_logs_in(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    fx = two_societies_with_admins["a"]
    admin = auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100001"
    await _make_manager(client, fx, mobile)

    body = await _otp_login(client, mobile, PHONE_1)
    assert body["status"] == 200 and body["tokens"] is None
    pending = body["pending"]
    assert pending["society_name"] == "Society A"

    assert (await _poll(client, pending["poll_token"])).json()["status"] == "PENDING"
    listed = (await client.get("/api/v1/staff/login-requests", headers=admin)).json()
    assert [r["id"] for r in listed] == [pending["request_id"]]
    assert listed[0]["device_label"] == "Chrome on Android" and listed[0]["manager_name"] == "Suresh Manager"

    bell = (await client.get("/api/v1/notifications/mine", headers=admin)).json()["items"]
    note = next(n for n in bell if n["type"] == "MANAGER_LOGIN_REQUEST")
    assert note["login_request_id"] == pending["request_id"] and note["login_request_status"] == "PENDING"

    assert (await _approve(client, admin, pending["request_id"])).json()["status"] == "APPROVED"
    status = (await _poll(client, pending["poll_token"])).json()
    assert status["status"] == "APPROVED" and status["tokens"]["active_role"] == "MANAGER"
    assert (await client.get("/api/v1/auth/me", headers=_bearer(status["tokens"]))).status_code == 200
    # The approval turns into a session only once.
    assert (await _poll(client, pending["poll_token"])).status_code == 409

    # Same phone again: straight in, no new request.
    again = await _otp_login(client, mobile, PHONE_1)
    assert again["tokens"] is not None and again["pending"] is None
    refreshed = await client.post("/api/v1/auth/token/refresh", json={"refresh_token": again["tokens"]["refresh_token"]})
    assert refreshed.status_code == 200


async def test_allowing_a_new_phone_signs_the_old_one_out(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    fx = two_societies_with_admins["a"]
    admin = auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN])
    subadmin = await _make_subadmin(db_session, fx["society_id"])
    mobile = "9811100002"
    await _make_manager(client, fx, mobile)
    first = await _approved_tokens(client, mobile, PHONE_1, admin)

    # A Sub-admin can allow the second phone.
    second = await _approved_tokens(client, mobile, PHONE_2, subadmin)
    assert (await client.get("/api/v1/auth/me", headers=_bearer(second))).status_code == 200

    old = await client.get("/api/v1/auth/me", headers=_bearer(first))
    assert old.status_code == 401 and old.json()["detail"] == DEVICE_SIGNED_OUT
    assert (await client.post("/api/v1/auth/token/refresh", json={"refresh_token": first["refresh_token"]})).status_code == 401
    # The first phone needs approval again.
    assert (await _otp_login(client, mobile, PHONE_1))["pending"] is not None


async def test_deny_expiry_and_send_again(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    fx = two_societies_with_admins["a"]
    admin = auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100003"
    await _make_manager(client, fx, mobile)

    pending = (await _otp_login(client, mobile, PHONE_1))["pending"]
    assert (await _approve(client, admin, pending["request_id"], approve=False)).json()["status"] == "DENIED"
    denied = (await _poll(client, pending["poll_token"])).json()
    assert denied["status"] == "DENIED" and denied["tokens"] is None

    again = await client.post("/api/v1/auth/login-requests/resend", json={"poll_token": pending["poll_token"]})
    assert again.status_code == 200 and again.json()["request_id"] != pending["request_id"]

    row = await db_session.get(StaffDeviceLogin, uuid.UUID(again.json()["request_id"]))
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()
    assert (await _poll(client, again.json()["poll_token"])).json()["status"] == "EXPIRED"
    assert (await _approve(client, admin, again.json()["request_id"])).status_code == 409


async def test_request_expires_after_thirty_minutes(client: AsyncClient, two_societies_with_admins):
    fx = two_societies_with_admins["a"]
    mobile = "9811100004"
    await _make_manager(client, fx, mobile)
    pending = (await _otp_login(client, mobile, PHONE_1))["pending"]
    expires = datetime.fromisoformat(pending["expires_at"])
    left = expires - datetime.now(timezone.utc)
    assert timedelta(minutes=29) < left <= timedelta(minutes=30)


async def test_other_society_cannot_decide_and_staff_cannot_list(client: AsyncClient, two_societies_with_admins):
    fx, other = two_societies_with_admins["a"], two_societies_with_admins["b"]
    mobile = "9811100005"
    await _make_manager(client, fx, mobile)
    pending = (await _otp_login(client, mobile, PHONE_1))["pending"]
    admin_b = auth_headers(other["admin_id"], other["society_id"], Role.ADMIN, [Role.ADMIN])
    assert (await _approve(client, admin_b, pending["request_id"])).status_code == 404
    assert (await client.get("/api/v1/staff/login-requests", headers=admin_b)).json() == []
    manager = auth_headers(uuid.uuid4(), fx["society_id"], Role.MANAGER, [Role.MANAGER])
    assert (await client.get("/api/v1/staff/login-requests", headers=manager)).status_code in (401, 403)


async def test_every_login_mode_asks_each_time(client: AsyncClient, two_societies_with_admins):
    fx = two_societies_with_admins["a"]
    admin = auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100006"
    await _make_manager(client, fx, mobile)
    await _approved_tokens(client, mobile, PHONE_1, admin)
    assert (await client.get("/api/v1/staff/login-settings", headers=admin)).json() == {"manager_login_approval": "NEW_DEVICE"}
    resp = await client.put("/api/v1/staff/login-settings", json={"manager_login_approval": "EVERY_LOGIN"}, headers=admin)
    assert resp.json()["manager_login_approval"] == "EVERY_LOGIN"
    assert (await _otp_login(client, mobile, PHONE_1))["pending"] is not None


async def test_admin_signs_manager_out_of_every_phone(client: AsyncClient, two_societies_with_admins):
    fx = two_societies_with_admins["a"]
    admin = auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100007"
    await _make_manager(client, fx, mobile)
    tokens = await _approved_tokens(client, mobile, PHONE_1, admin)
    me = (await client.get("/api/v1/auth/me", headers=_bearer(tokens))).json()

    devices = (await client.get(f"/api/v1/staff/{me['user_id']}/devices", headers=admin)).json()
    assert devices[0]["status"] == "APPROVED" and devices[0]["decided_by_name"] == "Admin A"
    assert (await client.post(f"/api/v1/staff/{me['user_id']}/sign-out-everywhere", headers=admin)).status_code == 204
    assert (await client.get("/api/v1/auth/me", headers=_bearer(tokens))).status_code == 401
    devices = (await client.get(f"/api/v1/staff/{me['user_id']}/devices", headers=admin)).json()
    assert devices[0]["status"] == "REVOKED"


async def test_manager_login_needs_a_device_id_others_do_not(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    fx = two_societies_with_admins["a"]
    mobile = "9811100008"
    await _make_manager(client, fx, mobile)
    assert (await _otp_login(client, mobile, None))["status"] == 422

    guard_mobile = "9811100009"
    resp = await client.post(
        "/api/v1/staff", json={"full_name": "Gate Guard", "mobile": guard_mobile, "role": "SECURITY_GUARD"},
        headers=auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN]),
    )
    assert resp.status_code == 200
    assert (await _otp_login(client, guard_mobile, None))["tokens"] is not None


async def test_multi_society_list_marks_which_need_approval(client: AsyncClient, two_societies_with_admins):
    a, b = two_societies_with_admins["a"], two_societies_with_admins["b"]
    mobile = "9811100010"
    await _make_manager(client, a, mobile)
    await _make_manager(client, b, mobile)
    admin_a = auth_headers(a["admin_id"], a["society_id"], Role.ADMIN, [Role.ADMIN])

    body = await _otp_login(client, mobile, PHONE_1)
    assert {c["society_name"]: c["needs_approval"] for c in body["accounts"]} == {"Society A": True, "Society B": True}
    choice = next(c for c in body["accounts"] if c["society_name"] == "Society A")
    pending = (await client.post(
        "/api/v1/auth/select-account",
        json={"otp_session_token": body["otp_session_token"], "user_id": choice["user_id"], "device_id": PHONE_1, "device_label": "Pixel"},
    )).json()
    assert pending["pending"] is True
    await _approve(client, admin_a, pending["request_id"])
    assert (await _poll(client, pending["poll_token"])).json()["tokens"] is not None

    body = await _otp_login(client, mobile, PHONE_1)
    assert {c["society_name"]: c["needs_approval"] for c in body["accounts"]} == {"Society A": False, "Society B": True}
    tokens = (await client.post(
        "/api/v1/auth/select-account",
        json={"otp_session_token": body["otp_session_token"], "user_id": choice["user_id"], "device_id": PHONE_1},
    )).json()
    assert tokens["active_role"] == "MANAGER"


async def test_signed_out_phone_is_told_why_on_refresh(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    fx = two_societies_with_admins["a"]
    admin = auth_headers(fx["admin_id"], fx["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100011"
    await _make_manager(client, fx, mobile)
    first = await _approved_tokens(client, mobile, PHONE_1, admin)
    await _approved_tokens(client, mobile, PHONE_2, admin)
    resp = await client.post("/api/v1/auth/token/refresh", json={"refresh_token": first["refresh_token"]})
    assert resp.status_code == 401 and resp.json()["detail"] == DEVICE_SIGNED_OUT


async def test_ask_approval_for_all_then_switch_society_without_otp(client: AsyncClient, two_societies_with_admins):
    a, b = two_societies_with_admins["a"], two_societies_with_admins["b"]
    admin_a = auth_headers(a["admin_id"], a["society_id"], Role.ADMIN, [Role.ADMIN])
    admin_b = auth_headers(b["admin_id"], b["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100012"
    await _make_manager(client, a, mobile)
    await _make_manager(client, b, mobile)

    body = await _otp_login(client, mobile, PHONE_1)
    ids = [c["user_id"] for c in body["accounts"]]
    batch = await client.post(
        "/api/v1/auth/login-requests/batch",
        json={"otp_session_token": body["otp_session_token"], "user_ids": ids, "device_id": PHONE_1, "device_label": "Pixel"},
    )
    assert batch.status_code == 200, batch.text
    items = {i["society_name"]: i for i in batch.json()}
    assert {n: i["status"] for n, i in items.items()} == {"Society A": "PENDING", "Society B": "PENDING"}
    # Each society's Admin sees only its own request.
    assert len((await client.get("/api/v1/staff/login-requests", headers=admin_a)).json()) == 1
    assert len((await client.get("/api/v1/staff/login-requests", headers=admin_b)).json()) == 1

    req_a = (await client.get("/api/v1/staff/login-requests", headers=admin_a)).json()[0]["id"]
    await _approve(client, admin_a, req_a)
    tokens_a = (await _poll(client, items["Society A"]["poll_token"])).json()["tokens"]
    assert tokens_a is not None
    req_b = (await client.get("/api/v1/staff/login-requests", headers=admin_b)).json()[0]["id"]
    await _approve(client, admin_b, req_b)

    accounts = (await client.get("/api/v1/auth/my-accounts", headers=_bearer(tokens_a))).json()
    assert {c["society_name"]: (c["needs_approval"], c["is_current"]) for c in accounts} == {
        "Society A": (False, True), "Society B": (False, False),
    }
    target = next(c for c in accounts if c["society_name"] == "Society B")
    switched = await client.post(
        "/api/v1/auth/switch-account",
        json={"user_id": target["user_id"], "refresh_token": tokens_a["refresh_token"], "device_id": PHONE_1},
        headers=_bearer(tokens_a),
    )
    assert switched.status_code == 200 and switched.json()["active_role"] == "MANAGER"
    me = (await client.get("/api/v1/auth/me", headers=_bearer(switched.json()))).json()
    assert me["society_id"] == str(b["society_id"])
    # The Society A session was replaced.
    assert (await client.post("/api/v1/auth/token/refresh", json={"refresh_token": tokens_a["refresh_token"]})).status_code == 401


async def test_switch_to_a_society_not_yet_allowed_asks_and_keeps_session(client: AsyncClient, two_societies_with_admins):
    a, b = two_societies_with_admins["a"], two_societies_with_admins["b"]
    admin_a = auth_headers(a["admin_id"], a["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100013"
    await _make_manager(client, a, mobile)
    await _make_manager(client, b, mobile)
    body = await _otp_login(client, mobile, PHONE_1)
    choice_a = next(c for c in body["accounts"] if c["society_name"] == "Society A")
    pending = (await client.post(
        "/api/v1/auth/select-account",
        json={"otp_session_token": body["otp_session_token"], "user_id": choice_a["user_id"], "device_id": PHONE_1},
    )).json()
    await _approve(client, admin_a, pending["request_id"])
    tokens_a = (await _poll(client, pending["poll_token"])).json()["tokens"]

    accounts = (await client.get("/api/v1/auth/my-accounts", headers=_bearer(tokens_a))).json()
    target_b = next(c for c in accounts if c["society_name"] == "Society B")
    assert target_b["needs_approval"] is True
    # Counts are shown for the society this phone is allowed on, never for
    # one it isn't allowed on yet.
    own = next(c for c in accounts if c["society_name"] == "Society A")
    assert (own["unread_count"], own["open_complaints"], own["open_todos"]) == (0, 0, 0)
    assert (target_b["unread_count"], target_b["open_complaints"], target_b["open_todos"]) == (None, None, None)
    resp = await client.post(
        "/api/v1/auth/switch-account",
        json={"user_id": target_b["user_id"], "refresh_token": tokens_a["refresh_token"], "device_id": PHONE_1},
        headers=_bearer(tokens_a),
    )
    assert resp.status_code == 200 and resp.json()["pending"] is True
    assert (await client.get("/api/v1/auth/me", headers=_bearer(tokens_a))).status_code == 200
    assert (await client.post("/api/v1/auth/token/refresh", json={"refresh_token": tokens_a["refresh_token"]})).status_code == 200


async def test_switch_account_only_to_your_own_mobile(client: AsyncClient, two_societies_with_admins):
    a, b = two_societies_with_admins["a"], two_societies_with_admins["b"]
    admin_a = auth_headers(a["admin_id"], a["society_id"], Role.ADMIN, [Role.ADMIN])
    await _make_manager(client, a, "9811100014")
    tokens = await _approved_tokens(client, "9811100014", PHONE_1, admin_a)
    # Society B's Admin is a different person (different mobile).
    resp = await client.post(
        "/api/v1/auth/switch-account",
        json={"user_id": str(b["admin_id"]), "refresh_token": tokens["refresh_token"], "device_id": PHONE_1},
        headers=_bearer(tokens),
    )
    assert resp.status_code == 404
    batch = await client.post(
        "/api/v1/auth/login-requests/batch",
        json={"otp_session_token": "not-a-token", "user_ids": [str(b["admin_id"])], "device_id": PHONE_1},
    )
    assert batch.status_code == 401


# ---- Push on a phone used for several societies (user-requested) ----------

SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/phone-one", "keys": {"p256dh": "x", "auth": "y"}}


async def _active_push_rows(db_session: AsyncSession, mobile: str) -> dict[str, int]:
    from sqlalchemy import func, select

    from app.models.identity import Society
    from app.models.notifications import PushSubscription

    rows = (
        await db_session.execute(
            select(Society.name, func.count())
            .select_from(PushSubscription)
            .join(User, User.id == PushSubscription.user_id)
            .join(Society, Society.id == User.society_id)
            .where(User.mobile == mobile, PushSubscription.revoked_at.is_(None))
            .group_by(Society.name)
        )
    ).all()
    return {name: n for name, n in rows}


async def test_phone_gets_push_for_every_society_that_allows_it(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    a, b = two_societies_with_admins["a"], two_societies_with_admins["b"]
    admin_a = auth_headers(a["admin_id"], a["society_id"], Role.ADMIN, [Role.ADMIN])
    admin_b = auth_headers(b["admin_id"], b["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100020"
    await _make_manager(client, a, mobile)
    await _make_manager(client, b, mobile)
    body = await _otp_login(client, mobile, PHONE_1)
    choice_a = next(c for c in body["accounts"] if c["society_name"] == "Society A")
    pending = (await client.post(
        "/api/v1/auth/select-account",
        json={"otp_session_token": body["otp_session_token"], "user_id": choice_a["user_id"], "device_id": PHONE_1},
    )).json()
    await _approve(client, admin_a, pending["request_id"])
    tokens_a = (await _poll(client, pending["poll_token"])).json()["tokens"]

    # Society B hasn't allowed this phone yet: only A is registered.
    resp = await client.post(
        "/api/v1/notifications/push-subscriptions", json={"subscription": SUB, "device_id": PHONE_1}, headers=_bearer(tokens_a),
    )
    assert resp.status_code == 204
    assert await _active_push_rows(db_session, mobile) == {"Society A": 1}

    # Once B allows it, registering again (the app does this on every
    # login / switch / app start) covers B too — without visiting B.
    accounts = (await client.get("/api/v1/auth/my-accounts", headers=_bearer(tokens_a))).json()
    target_b = next(c for c in accounts if c["society_name"] == "Society B")
    pend_b = (await client.post(
        "/api/v1/auth/switch-account",
        json={"user_id": target_b["user_id"], "refresh_token": tokens_a["refresh_token"], "device_id": PHONE_1},
        headers=_bearer(tokens_a),
    )).json()
    await _approve(client, admin_b, pend_b["request_id"])
    await client.post(
        "/api/v1/notifications/push-subscriptions", json={"subscription": SUB, "device_id": PHONE_1}, headers=_bearer(tokens_a),
    )
    assert await _active_push_rows(db_session, mobile) == {"Society A": 1, "Society B": 1}

    # Logout removes this phone from every society account.
    resp = await client.post(
        "/api/v1/notifications/push-subscriptions/unsubscribe", json={"subscription": SUB}, headers=_bearer(tokens_a),
    )
    assert resp.status_code == 204
    assert await _active_push_rows(db_session, mobile) == {}


async def test_allowing_a_new_phone_stops_push_on_the_old_one(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    a = two_societies_with_admins["a"]
    admin_a = auth_headers(a["admin_id"], a["society_id"], Role.ADMIN, [Role.ADMIN])
    mobile = "9811100021"
    await _make_manager(client, a, mobile)
    first = await _approved_tokens(client, mobile, PHONE_1, admin_a)
    await client.post(
        "/api/v1/notifications/push-subscriptions", json={"subscription": SUB, "device_id": PHONE_1}, headers=_bearer(first),
    )
    assert await _active_push_rows(db_session, mobile) == {"Society A": 1}
    await _approved_tokens(client, mobile, PHONE_2, admin_a)
    assert await _active_push_rows(db_session, mobile) == {}


async def test_push_title_names_the_society_for_multi_society_people(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    from app.services import push_service

    a, b = two_societies_with_admins["a"], two_societies_with_admins["b"]
    mobile = "9811100022"
    from sqlalchemy import select

    await _make_manager(client, a, mobile)
    manager_a = (await db_session.execute(
        select(User.id).where(User.mobile == mobile, User.society_id == a["society_id"])
    )).scalar_one()
    single = await push_service.with_society_label(db_session, manager_a, {"title": "Hello"})
    assert single["title"] == "Hello"  # one society only: no label
    await _make_manager(client, b, mobile)
    labelled = await push_service.with_society_label(db_session, manager_a, {"title": "New complaint assigned", "body": "x"})
    assert labelled == {"title": "[Society A] New complaint assigned", "body": "x"}
