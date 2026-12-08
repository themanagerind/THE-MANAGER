"""Self-service profile — GET/PATCH /users/me. One implementation shared by
every role (Admin, Resident, ...); mobile is never editable here (OTP login
identity, uniqueness-constrained)."""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, SocietyStatus, UserStatus
from app.models.identity import Property, PropertyResident, Society, SocietyLocation, User, UserRole
from app.services import user_service
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed_admin(db_session: AsyncSession, mobile: str) -> tuple[User, Society]:
    society = Society(name="Profile Test Society", code=f"SOC-PROF-{uuid.uuid4().hex[:6]}", status=SocietyStatus.ACTIVE)
    db_session.add(society)
    await db_session.flush()
    admin = User(
        society_id=society.id, full_name="Original Name", mobile=mobile, email="original@example.com",
        status=UserStatus.ACTIVE,
    )
    db_session.add(admin)
    await db_session.flush()
    db_session.add(UserRole(user_id=admin.id, role=Role.ADMIN, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(admin)
    return admin, society


async def test_get_my_profile_returns_full_details(client: AsyncClient, db_session: AsyncSession):
    admin, society = await _seed_admin(db_session, "9840000001")
    headers = auth_headers(admin.id, society.id, Role.ADMIN, [Role.ADMIN])

    resp = await client.get("/api/v1/users/me", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["full_name"] == "Original Name"
    assert body["mobile"] == "9840000001"
    assert body["email"] == "original@example.com"
    assert body["roles"] == ["ADMIN"]


async def test_get_my_profile_requires_auth(client: AsyncClient, db_session: AsyncSession):
    resp = await client.get("/api/v1/users/me")
    assert resp.status_code == 401


async def test_update_my_profile_changes_name_and_email(client: AsyncClient, db_session: AsyncSession):
    admin, society = await _seed_admin(db_session, "9840000002")
    headers = auth_headers(admin.id, society.id, Role.ADMIN, [Role.ADMIN])

    resp = await client.patch(
        "/api/v1/users/me", json={"full_name": "Updated Name", "email": "updated@example.com"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["full_name"] == "Updated Name"
    assert resp.json()["email"] == "updated@example.com"
    assert resp.json()["mobile"] == "9840000002"  # unchanged — not editable here

    resp = await client.get("/api/v1/users/me", headers=headers)
    assert resp.json()["full_name"] == "Updated Name"
    assert resp.json()["email"] == "updated@example.com"


async def test_update_my_profile_can_clear_email(client: AsyncClient, db_session: AsyncSession):
    admin, society = await _seed_admin(db_session, "9840000003")
    headers = auth_headers(admin.id, society.id, Role.ADMIN, [Role.ADMIN])

    resp = await client.patch("/api/v1/users/me", json={"full_name": "Original Name"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["email"] is None


async def test_update_my_profile_cannot_change_mobile(client: AsyncClient, db_session: AsyncSession):
    """mobile isn't part of ProfileUpdateIn at all — sending it is simply
    ignored (extra fields dropped), not a 422 or a silent mutation."""
    admin, society = await _seed_admin(db_session, "9840000004")
    headers = auth_headers(admin.id, society.id, Role.ADMIN, [Role.ADMIN])

    resp = await client.patch(
        "/api/v1/users/me", json={"full_name": "Original Name", "mobile": "9999999999"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["mobile"] == "9840000004"


async def test_update_my_profile_requires_auth(client: AsyncClient, db_session: AsyncSession):
    resp = await client.patch("/api/v1/users/me", json={"full_name": "Someone"})
    assert resp.status_code == 401


async def test_resident_can_view_and_update_own_profile(client: AsyncClient, db_session: AsyncSession):
    """Not Admin-specific — any authenticated role uses the same endpoint."""
    society = Society(name="Resident Profile Society", code=f"SOC-RESPROF-{uuid.uuid4().hex[:6]}", status=SocietyStatus.ACTIVE)
    db_session.add(society)
    await db_session.flush()
    resident = User(
        society_id=society.id, full_name="Resident Name", mobile="9840000005", status=UserStatus.ACTIVE,
    )
    db_session.add(resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()

    headers = auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.patch(
        "/api/v1/users/me", json={"full_name": "Resident New Name"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["full_name"] == "Resident New Name"
    assert resp.json()["roles"] == ["RESIDENT"]


# --- Delete my account (DPDP Act, 2023 Right to Erasure — user-requested) ----


async def _seed_resident_with_property(db_session: AsyncSession, mobile: str) -> tuple[User, Society, PropertyResident]:
    society = Society(name="Delete Account Test Society", code=f"SOC-DEL-{uuid.uuid4().hex[:6]}", status=SocietyStatus.ACTIVE)
    db_session.add(society)
    await db_session.flush()
    wing = SocietyLocation(society_id=society.id, name="Wing A", location_type=LocationType.WING)
    db_session.add(wing)
    await db_session.flush()
    prop = Property(
        society_id=society.id, location_id=wing.id, house_number="D-1",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()
    resident = User(
        society_id=society.id, full_name="Delete Me", mobile=mobile, email="delete@example.com",
        status=UserStatus.ACTIVE,
    )
    db_session.add(resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    link = PropertyResident(
        society_id=society.id, property_id=prop.id, resident_id=resident.id,
        relationship_type=RelationshipType.OWNER, is_active=True, start_date=date.today(),
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(link)
    await db_session.commit()
    await db_session.refresh(resident)
    await db_session.refresh(link)
    return resident, society, link


async def test_resident_can_delete_own_account(client: AsyncClient, db_session: AsyncSession):
    """Locks the account out immediately, but keeps the real PII on record
    for the retention window (user-requested: matches the society's
    record-keeping period under its governing Co-operative Societies
    Act/bye-laws) — see test_purge_overdue_deleted_accounts_* below for
    what happens once that window has passed."""
    resident, society, link = await _seed_resident_with_property(db_session, "9850000001")
    headers = auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT])

    resp = await client.delete("/api/v1/users/me", headers=headers)
    assert resp.status_code == 200

    await db_session.refresh(resident)
    assert resident.status == UserStatus.INACTIVE
    assert resident.deletion_requested_at is not None
    assert resident.data_purged_at is None
    assert resident.full_name == "Delete Me"  # unchanged — still within the retention window
    assert resident.mobile == "9850000001"
    assert resident.email == "delete@example.com"

    await db_session.refresh(link)
    assert link.is_active is False

    role_row = (
        await db_session.execute(select(UserRole).where(UserRole.user_id == resident.id))
    ).scalar_one()
    assert role_row.revoked_at is not None


async def test_purge_overdue_deleted_accounts_anonymizes_after_retention_window(
    client: AsyncClient, db_session: AsyncSession
):
    resident, society, _link = await _seed_resident_with_property(db_session, "9850000007")
    headers = auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT])
    await client.delete("/api/v1/users/me", headers=headers)

    # Backdate past the retention window, as if the request happened long ago.
    await db_session.refresh(resident)
    resident.deletion_requested_at = datetime.now(timezone.utc) - timedelta(
        days=user_service.DELETION_RETENTION_DAYS + 1
    )
    await db_session.commit()

    purged_ids = await user_service.purge_overdue_deleted_accounts(db_session)
    assert resident.id in purged_ids

    await db_session.refresh(resident)
    assert resident.full_name == "Deleted User"
    assert resident.mobile != "9850000007"  # real number now freed up for reuse
    assert resident.email is None
    assert resident.data_purged_at is not None


async def test_purge_leaves_accounts_within_retention_window_untouched(
    client: AsyncClient, db_session: AsyncSession
):
    resident, society, _link = await _seed_resident_with_property(db_session, "9850000008")
    headers = auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT])
    await client.delete("/api/v1/users/me", headers=headers)

    purged_ids = await user_service.purge_overdue_deleted_accounts(db_session)
    assert resident.id not in purged_ids

    await db_session.refresh(resident)
    assert resident.full_name == "Delete Me"
    assert resident.mobile == "9850000008"
    assert resident.data_purged_at is None


async def test_purge_does_not_reprocess_an_already_purged_account(
    client: AsyncClient, db_session: AsyncSession
):
    resident, society, _link = await _seed_resident_with_property(db_session, "9850000009")
    headers = auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT])
    await client.delete("/api/v1/users/me", headers=headers)

    await db_session.refresh(resident)
    resident.deletion_requested_at = datetime.now(timezone.utc) - timedelta(
        days=user_service.DELETION_RETENTION_DAYS + 1
    )
    await db_session.commit()

    first_pass = await user_service.purge_overdue_deleted_accounts(db_session)
    assert resident.id in first_pass

    second_pass = await user_service.purge_overdue_deleted_accounts(db_session)
    assert resident.id not in second_pass


async def test_delete_account_blocklists_the_calling_access_token_immediately(
    client: AsyncClient, db_session: AsyncSession
):
    resident, society, _link = await _seed_resident_with_property(db_session, "9850000002")
    headers = auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT])

    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    resp = await client.delete("/api/v1/users/me", headers=headers)
    assert resp.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401


async def test_deleted_account_cannot_log_in_again(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    # A mobile number not reused by any other test file: tests/conftest.py's
    # db_session has no per-test rollback (rows committed by earlier test
    # files in this run stay in the DB for the rest of the session), and
    # this is the one test in the suite that does a real mobile-based
    # resolve_login lookup — reusing a "98500000xx" number here would risk
    # matching an unrelated still-ACTIVE account seeded by another file.
    mobile = "9899999001"
    resident, society, _link = await _seed_resident_with_property(db_session, mobile)
    headers = auth_headers(resident.id, society.id, Role.RESIDENT, [Role.RESIDENT])
    await client.delete("/api/v1/users/me", headers=headers)

    from app.services import otp_service
    monkeypatch.setattr(otp_service, "_generate_otp", lambda: "111222")

    await client.post("/api/v1/auth/otp/request", json={"mobile": mobile})
    resp = await client.post("/api/v1/auth/otp/verify", json={"mobile": mobile, "otp": "111222"})
    # No ACTIVE user with that mobile anymore (it was overwritten on delete) —
    # same "No active account for this mobile" 404 resolve_login already
    # gives any unregistered number, not a successful login.
    assert resp.status_code == 404


async def test_admin_cannot_delete_account_directly(client: AsyncClient, db_session: AsyncSession):
    admin, society = await _seed_admin(db_session, "9850000004")
    headers = auth_headers(admin.id, society.id, Role.ADMIN, [Role.ADMIN])

    resp = await client.delete("/api/v1/users/me", headers=headers)
    assert resp.status_code == 409

    await db_session.refresh(admin)
    assert admin.status == UserStatus.ACTIVE  # unchanged


async def test_sub_admin_cannot_delete_account_directly(client: AsyncClient, db_session: AsyncSession):
    society = Society(name="SubAdmin Delete Test Society", code=f"SOC-SADEL-{uuid.uuid4().hex[:6]}", status=SocietyStatus.ACTIVE)
    db_session.add(society)
    await db_session.flush()
    subadmin = User(society_id=society.id, full_name="Sub Admin", mobile="9850000005", status=UserStatus.ACTIVE)
    db_session.add(subadmin)
    await db_session.flush()
    db_session.add(UserRole(user_id=subadmin.id, role=Role.SUB_ADMIN, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()

    headers = auth_headers(subadmin.id, society.id, Role.SUB_ADMIN, [Role.SUB_ADMIN])
    resp = await client.delete("/api/v1/users/me", headers=headers)
    assert resp.status_code == 409


async def test_dual_role_admin_resident_blocked_even_while_active_role_is_resident(
    client: AsyncClient, db_session: AsyncSession
):
    """The block checks every role this account currently holds, not just
    the one active in this request's JWT (Section 4 dual-role accounts) —
    an Admin can't bypass it by switching to their Resident role first."""
    admin, society = await _seed_admin(db_session, "9850000006")
    db_session.add(UserRole(user_id=admin.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()

    headers = auth_headers(admin.id, society.id, Role.RESIDENT, [Role.ADMIN, Role.RESIDENT])
    resp = await client.delete("/api/v1/users/me", headers=headers)
    assert resp.status_code == 409


async def test_delete_my_account_requires_auth(client: AsyncClient, db_session: AsyncSession):
    resp = await client.delete("/api/v1/users/me")
    assert resp.status_code == 401
