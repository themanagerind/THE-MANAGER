"""Property delete requests — user-requested: a Platform Owner deleting a
Bungalow house/floor-property from the "Add a floor to an existing house"
tool needs sign-off from the society's Admin, and from its Sub-admin too
if one is scoped to that Row, before the delete actually happens."""
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, Role, SocietyStatus, UserStatus
from app.models.identity import Property, PropertyDeleteRequest, Society, SocietyLocation, SubAdminScope, User, UserRole
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed_platform_owner(db_session: AsyncSession, mobile: str) -> User:
    owner = User(society_id=None, full_name="Platform Owner", mobile=mobile, status=UserStatus.ACTIVE)
    db_session.add(owner)
    await db_session.flush()
    db_session.add(UserRole(user_id=owner.id, role=Role.PLATFORM_OWNER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    return owner


async def _seed_bungalow_society_with_house(db_session: AsyncSession, label: str) -> dict:
    """One BUNGALOW-structured society, one Row, one house, an ACTIVE
    Admin, and (unless scoped=False) a Sub-admin scoped to that Row."""
    society = Society(
        name=f"Society {label.upper()}", code=f"SOC-{label}-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(society)
    await db_session.flush()

    admin = User(
        society_id=society.id, full_name=f"Admin {label.upper()}", mobile=f"9{label}00000001",
        status=UserStatus.ACTIVE,
    )
    db_session.add(admin)
    await db_session.flush()
    db_session.add(UserRole(user_id=admin.id, role=Role.ADMIN, assigned_at=datetime.now(timezone.utc)))

    row = SocietyLocation(society_id=society.id, name="Row A", location_type=LocationType.ROW)
    db_session.add(row)
    await db_session.flush()

    house = Property(
        society_id=society.id, location_id=row.id, house_number="Row A-1",
        house_type=HouseType.BUNGALOW, floor_number=None, status="ACTIVE",
    )
    db_session.add(house)
    await db_session.flush()

    await db_session.commit()
    return {"society_id": society.id, "admin_id": admin.id, "row_id": row.id, "house_id": house.id}


async def _add_sub_admin_scope(db_session: AsyncSession, society_id: uuid.UUID, row_id: uuid.UUID, mobile: str) -> uuid.UUID:
    sub_admin = User(society_id=society_id, full_name="Sub Admin", mobile=mobile, status=UserStatus.ACTIVE)
    db_session.add(sub_admin)
    await db_session.flush()
    db_session.add(UserRole(user_id=sub_admin.id, role=Role.SUB_ADMIN, assigned_at=datetime.now(timezone.utc)))
    db_session.add(
        SubAdminScope(
            society_id=society_id, sub_admin_id=sub_admin.id, location_id=row_id,
            assigned_by=sub_admin.id, assigned_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()
    return sub_admin.id


async def test_request_deletion_requires_platform_owner(client: AsyncClient, db_session: AsyncSession):
    setup = await _seed_bungalow_society_with_house(db_session, "a")
    headers = auth_headers(setup["admin_id"], setup["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request", headers=headers
    )
    assert resp.status_code == 403


async def test_request_deletion_rejects_flats_society(client: AsyncClient, db_session: AsyncSession):
    society = Society(
        name="Flats Society", code=f"SOC-F-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.FLAT,
    )
    db_session.add(society)
    await db_session.flush()
    wing = SocietyLocation(society_id=society.id, name="Wing A", location_type=LocationType.WING)
    db_session.add(wing)
    await db_session.flush()
    flat = Property(
        society_id=society.id, location_id=wing.id, house_number="A-101",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(flat)
    await db_session.commit()

    owner = await _seed_platform_owner(db_session, "9800000001")
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        f"/api/v1/societies/{society.id}/properties/{flat.id}/delete-request", headers=headers
    )
    assert resp.status_code == 400


async def test_admin_alone_can_approve_when_no_sub_admin_scoped(client: AsyncClient, db_session: AsyncSession):
    setup = await _seed_bungalow_society_with_house(db_session, "b")
    owner = await _seed_platform_owner(db_session, "9800000002")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "PENDING"
    assert body["sub_admin_approval_required"] is False

    admin_headers = auth_headers(setup["admin_id"], setup["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/properties/delete-requests/{body['id']}/decision",
        json={"approve": True}, headers=admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "APPROVED"

    remaining = (
        await db_session.execute(select(Property).where(Property.id == setup["house_id"]))
    ).scalar_one_or_none()
    assert remaining is None


async def test_needs_both_admin_and_scoped_sub_admin(client: AsyncClient, db_session: AsyncSession):
    setup = await _seed_bungalow_society_with_house(db_session, "c")
    sub_admin_id = await _add_sub_admin_scope(db_session, setup["society_id"], setup["row_id"], "9800000003")
    owner = await _seed_platform_owner(db_session, "9800000004")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["sub_admin_approval_required"] is True
    request_id = body["id"]

    admin_headers = auth_headers(setup["admin_id"], setup["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/properties/delete-requests/{request_id}/decision",
        json={"approve": True}, headers=admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "PENDING"  # Admin alone isn't enough here

    still_there = (
        await db_session.execute(select(Property).where(Property.id == setup["house_id"]))
    ).scalar_one_or_none()
    assert still_there is not None

    sub_admin_headers = auth_headers(sub_admin_id, setup["society_id"], Role.SUB_ADMIN, [Role.SUB_ADMIN])
    resp = await client.post(
        f"/api/v1/properties/delete-requests/{request_id}/decision/mine",
        json={"approve": True}, headers=sub_admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "APPROVED"

    gone = (
        await db_session.execute(select(Property).where(Property.id == setup["house_id"]))
    ).scalar_one_or_none()
    assert gone is None


async def test_wrong_sub_admin_cannot_decide(client: AsyncClient, db_session: AsyncSession):
    setup = await _seed_bungalow_society_with_house(db_session, "d")
    await _add_sub_admin_scope(db_session, setup["society_id"], setup["row_id"], "9800000005")

    # A second Row with a different Sub-admin, in the SAME society.
    other_row = SocietyLocation(society_id=setup["society_id"], name="Row B", location_type=LocationType.ROW)
    db_session.add(other_row)
    await db_session.commit()
    other_sub_admin_id = await _add_sub_admin_scope(db_session, setup["society_id"], other_row.id, "9800000006")

    owner = await _seed_platform_owner(db_session, "9800000007")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    request_id = resp.json()["id"]

    wrong_sub_admin_headers = auth_headers(other_sub_admin_id, setup["society_id"], Role.SUB_ADMIN, [Role.SUB_ADMIN])
    resp = await client.post(
        f"/api/v1/properties/delete-requests/{request_id}/decision/mine",
        json={"approve": True}, headers=wrong_sub_admin_headers,
    )
    assert resp.status_code == 403


async def test_either_rejecting_kills_the_request_without_deleting(client: AsyncClient, db_session: AsyncSession):
    setup = await _seed_bungalow_society_with_house(db_session, "e")
    sub_admin_id = await _add_sub_admin_scope(db_session, setup["society_id"], setup["row_id"], "9800000008")
    owner = await _seed_platform_owner(db_session, "9800000009")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    request_id = resp.json()["id"]

    admin_headers = auth_headers(setup["admin_id"], setup["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/properties/delete-requests/{request_id}/decision",
        json={"approve": False, "decision_reason": "Still occupied"}, headers=admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "REJECTED"

    # Sub-admin trying to decide an already-REJECTED request is a conflict.
    sub_admin_headers = auth_headers(sub_admin_id, setup["society_id"], Role.SUB_ADMIN, [Role.SUB_ADMIN])
    resp = await client.post(
        f"/api/v1/properties/delete-requests/{request_id}/decision/mine",
        json={"approve": True}, headers=sub_admin_headers,
    )
    assert resp.status_code == 409

    still_there = (
        await db_session.execute(select(Property).where(Property.id == setup["house_id"]))
    ).scalar_one_or_none()
    assert still_there is not None


async def test_admin_sees_only_their_own_societys_pending_requests(client: AsyncClient, db_session: AsyncSession):
    setup_a = await _seed_bungalow_society_with_house(db_session, "f")
    setup_b = await _seed_bungalow_society_with_house(db_session, "g")
    owner = await _seed_platform_owner(db_session, "9800000010")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    for setup in (setup_a, setup_b):
        resp = await client.post(
            f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
            headers=owner_headers,
        )
        assert resp.status_code == 201

    admin_a_headers = auth_headers(setup_a["admin_id"], setup_a["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/properties/delete-requests/pending", headers=admin_a_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["society_id"] == str(setup_a["society_id"])


async def test_duplicate_pending_request_for_same_property_is_rejected(client: AsyncClient, db_session: AsyncSession):
    setup = await _seed_bungalow_society_with_house(db_session, "h")
    owner = await _seed_platform_owner(db_session, "9800000011")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    assert resp.status_code == 201
    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    assert resp.status_code == 409


async def _drop_admin(db_session: AsyncSession, admin_id: uuid.UUID, *, revoke: bool) -> None:
    """Leaves the society with no Admin able to approve: either no Admin
    role at all, or an Admin who isn't ACTIVE (signed up, not approved)."""
    if revoke:
        role = (await db_session.execute(select(UserRole).where(UserRole.user_id == admin_id))).scalar_one()
        role.revoked_at = datetime.now(timezone.utc)
    else:
        admin = (await db_session.execute(select(User).where(User.id == admin_id))).scalar_one()
        admin.status = UserStatus.PENDING
    await db_session.commit()


@pytest.mark.parametrize("revoke", [True, False])
async def test_deletes_immediately_when_society_has_no_admin(client: AsyncClient, db_session: AsyncSession, revoke):
    label = "g" if revoke else "h"
    setup = await _seed_bungalow_society_with_house(db_session, label)
    await _drop_admin(db_session, setup["admin_id"], revoke=revoke)
    owner = await _seed_platform_owner(db_session, f"98000000{60 if revoke else 61}")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "APPROVED"

    db_session.expire_all()
    assert (
        await db_session.execute(select(Property).where(Property.id == setup["house_id"]))
    ).scalar_one_or_none() is None


async def test_no_admin_still_waits_for_a_scoped_sub_admin(client: AsyncClient, db_session: AsyncSession):
    setup = await _seed_bungalow_society_with_house(db_session, "i")
    await _drop_admin(db_session, setup["admin_id"], revoke=True)
    await _add_sub_admin_scope(db_session, setup["society_id"], setup["row_id"], "9i00000002")
    owner = await _seed_platform_owner(db_session, "9800000062")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "PENDING"


async def test_no_admin_delete_of_a_billed_house_changes_nothing(client: AsyncClient, db_session: AsyncSession):
    from datetime import date

    from app.models.payments import MaintenanceDue

    setup = await _seed_bungalow_society_with_house(db_session, "j")
    await _drop_admin(db_session, setup["admin_id"], revoke=True)
    db_session.add(
        MaintenanceDue(
            society_id=setup["society_id"], property_id=setup["house_id"], amount=500,
            due_date=date(2026, 12, 10), billing_month=date(2026, 12, 1),
            generated_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()
    owner = await _seed_platform_owner(db_session, "9800000063")
    owner_headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        f"/api/v1/societies/{setup['society_id']}/properties/{setup['house_id']}/delete-request",
        headers=owner_headers,
    )
    assert resp.status_code == 409

    db_session.expire_all()
    assert (
        await db_session.execute(select(Property).where(Property.id == setup["house_id"]))
    ).scalar_one_or_none() is not None
    assert (
        await db_session.execute(
            select(PropertyDeleteRequest).where(PropertyDeleteRequest.property_id == setup["house_id"])
        )
    ).scalar_one_or_none() is None
