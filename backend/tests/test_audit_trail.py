"""Audit trail (user-requested): sensitive actions, logins, failed OTPs and
every 403 leave an append-only record; Admins read their own society's,
the Platform Owner reads everyone's (app/core/audit.py, app/api/v1/audit.py)."""
import random
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.models.audit import AuditLog
from app.models.enums import LocationType, Role, SocietyStatus, UserStatus
from app.models.identity import Society, SocietyLocation, User, UserRole
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


def _mobile() -> str:
    return "7" + str(random.randint(100_000_000, 999_999_999))


async def _society(db: AsyncSession) -> dict:
    society = Society(name="Audit Society", code=f"SOC-AUD-{uuid.uuid4().hex[:6]}", status=SocietyStatus.ACTIVE)
    db.add(society)
    await db.flush()
    wing = SocietyLocation(society_id=society.id, name="Wing A", location_type=LocationType.WING)
    admin = User(society_id=society.id, full_name="Audit Admin", mobile=_mobile(), status=UserStatus.ACTIVE)
    resident = User(society_id=society.id, full_name="Audit Resident", mobile=_mobile(), status=UserStatus.ACTIVE)
    db.add_all([wing, admin, resident])
    await db.flush()
    now = datetime.now(timezone.utc)
    db.add_all([
        UserRole(user_id=admin.id, role=Role.ADMIN, assigned_at=now),
        UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=now),
    ])
    await db.commit()
    return {
        "society": society, "wing": wing, "admin": admin, "resident": resident,
        "admin_h": auth_headers(admin.id, society.id, Role.ADMIN, [Role.ADMIN]),
        "resident_h": auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT]),
    }


async def _rows(db: AsyncSession, **where) -> list[AuditLog]:
    query = select(AuditLog).order_by(AuditLog.created_at).execution_options(populate_existing=True)
    for key, value in where.items():
        query = query.where(getattr(AuditLog, key) == value)
    return list((await db.execute(query)).scalars().all())


async def test_promoting_a_subadmin_is_recorded_with_who_whom_and_scope(client: AsyncClient, db_session: AsyncSession):
    s = await _society(db_session)
    resp = await client.post(
        "/api/v1/subadmins/promote",
        json={"resident_id": str(s["resident"].id), "location_ids": [str(s["wing"].id)]},
        headers=s["admin_h"],
    )
    assert resp.status_code == 200, resp.text
    [row] = await _rows(db_session, action="subadmin.promote", society_id=s["society"].id)
    assert (row.outcome, row.actor_user_id, row.actor_role) == ("SUCCESS", s["admin"].id, "ADMIN")
    assert (row.target_type, row.target_id) == ("user", str(s["resident"].id))
    assert row.details["location_ids"] == [str(s["wing"].id)]
    assert row.summary == "Made a resident Sub-admin"


async def test_new_ledger_heading_records_the_new_id_and_title(client: AsyncClient, db_session: AsyncSession):
    s = await _society(db_session)
    resp = await client.post(
        "/api/v1/account-entries/headings", json={"entry_type": "EXPENSE", "title": "Lift Repair"}, headers=s["admin_h"]
    )
    assert resp.status_code == 200, resp.text
    [row] = await _rows(db_session, action="accounts.heading_add", society_id=s["society"].id)
    assert row.target_id == resp.json()["id"]
    assert row.details == {"entry_type": "EXPENSE", "title": "Lift Repair"}


async def test_every_403_is_recorded_once_a_minute_per_person_and_route(client: AsyncClient, db_session: AsyncSession):
    s = await _society(db_session)
    for _ in range(3):
        assert (await client.get("/api/v1/staff/login-requests", headers=s["resident_h"])).status_code == 403
    rows = await _rows(db_session, actor_user_id=s["resident"].id, outcome="DENIED")
    assert len(rows) == 1
    assert rows[0].action == "access.denied" and rows[0].society_id == s["society"].id
    assert rows[0].summary == "Blocked (no permission): tried to open staff login requests"
    assert "Requires one of" in rows[0].details["refused_because"]

    # A refused sensitive action carries its own name.
    resp = await client.post(
        "/api/v1/subadmins/promote",
        json={"resident_id": str(s["resident"].id), "location_ids": [str(s["wing"].id)]},
        headers=s["resident_h"],
    )
    assert resp.status_code == 403
    [row] = await _rows(db_session, actor_user_id=s["resident"].id, action="subadmin.promote")
    assert (row.outcome, row.summary) == ("DENIED", "Blocked (no permission): Made a resident Sub-admin")


async def test_login_and_failed_otp_are_recorded_without_the_mobile_number(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    s = await _society(db_session)
    from app.services import otp_service

    monkeypatch.setattr(otp_service, "_generate_otp", lambda: "123456")
    mobile = s["resident"].mobile
    assert (await client.post("/api/v1/auth/otp/request", json={"mobile": mobile})).status_code == 200
    assert (await client.post("/api/v1/auth/otp/verify", json={"mobile": mobile, "otp": "000000"})).status_code == 401
    assert (await client.post("/api/v1/auth/otp/verify", json={"mobile": mobile, "otp": "123456"})).status_code == 200

    [failed] = await _rows(db_session, action="auth.login", outcome="FAILED", society_id=s["society"].id)
    assert failed.details["mobile"] == "******" + mobile[-4:]
    assert failed.actor_user_id is None
    [ok] = await _rows(db_session, action="auth.login", outcome="SUCCESS", actor_user_id=s["resident"].id)
    assert (ok.society_id, ok.actor_role) == (s["society"].id, "RESIDENT")
    for row in (failed, ok):
        assert mobile not in str(row.details) and "123456" not in str(row.details)


async def test_rows_cannot_be_changed_or_deleted(db_session: AsyncSession):
    db_session.add(AuditLog(action="test.immutable", outcome="SUCCESS", summary="original"))
    await db_session.commit()
    for statement in (
        "UPDATE audit_logs SET summary = 'changed' WHERE action = 'test.immutable'",
        "DELETE FROM audit_logs WHERE action = 'test.immutable'",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            await db_session.execute(text(statement))
        await db_session.rollback()
    [row] = await _rows(db_session, action="test.immutable")
    assert row.summary == "original"


async def test_a_broken_audit_write_never_breaks_the_action(client: AsyncClient, db_session: AsyncSession, monkeypatch):
    s = await _society(db_session)

    def broken_session():
        raise RuntimeError("audit database unavailable")

    monkeypatch.setattr(audit, "AsyncSessionLocal", broken_session)
    resp = await client.post(
        "/api/v1/account-entries/headings", json={"entry_type": "INCOME", "title": "Hall Rent"}, headers=s["admin_h"]
    )
    assert resp.status_code == 200


async def test_admin_reads_only_own_society_without_ips_platform_owner_reads_all(
    client: AsyncClient, db_session: AsyncSession
):
    a, b = await _society(db_session), await _society(db_session)
    for s, title in ((a, "Garden"), (b, "Pool")):
        await client.post("/api/v1/account-entries/headings", json={"entry_type": "EXPENSE", "title": title}, headers=s["admin_h"])

    resp = await client.get("/api/v1/audit-logs", params={"category": "accounts"}, headers=a["admin_h"])
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert [i["details"]["title"] for i in items] == ["Garden"]
    assert items[0]["actor_name"] == "Audit Admin" and items[0]["ip"] is None

    assert (await client.get("/api/v1/audit-logs", headers=a["resident_h"])).status_code == 403
    assert (await client.get("/api/v1/audit-logs/platform", headers=a["admin_h"])).status_code == 403

    owner = User(society_id=None, full_name="Owner", mobile=_mobile(), status=UserStatus.ACTIVE)
    db_session.add(owner)
    await db_session.flush()
    db_session.add(UserRole(user_id=owner.id, role=Role.PLATFORM_OWNER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    owner_h = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.get(
        "/api/v1/audit-logs/platform", params={"society_id": str(b["society"].id), "category": "accounts"}, headers=owner_h
    )
    assert resp.status_code == 200, resp.text
    [item] = resp.json()["items"]
    assert item["details"]["title"] == "Pool" and item["society_name"] == "Audit Society" and item["ip"]
