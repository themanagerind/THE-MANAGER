"""Administrative Team — a Resident sees their society's Admin, Manager(s) and Sub-admins."""
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    HouseType,
    LocationType,
    RelationshipType,
    Role,
    SocietyStatus,
    UserStatus,
)
from app.models.identity import (
    Property,
    PropertyResident,
    Society,
    SocietyLocation,
    SubAdminScope,
    User,
    UserRole,
)
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio

_FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


def _mobile() -> str:
    return "96" + str(uuid.uuid4().int)[:8]


async def _user(db_session: AsyncSession, society_id, name: str, roles: list[Role]) -> User:
    user = User(society_id=society_id, full_name=name, mobile=_mobile(), status=UserStatus.ACTIVE)
    db_session.add(user)
    await db_session.flush()
    for role in roles:
        db_session.add(UserRole(user_id=user.id, role=role, assigned_at=datetime.now(timezone.utc)))
    return user


async def _society(db_session: AsyncSession) -> dict:
    now = datetime.now(timezone.utc)
    society = Society(
        name=f"Team {uuid.uuid4().hex[:6]}", code=f"TEAM-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(society)
    await db_session.flush()
    row_a = SocietyLocation(society_id=society.id, name="A", location_type=LocationType.ROW)
    row_b = SocietyLocation(society_id=society.id, name="B", location_type=LocationType.ROW)
    db_session.add_all([row_a, row_b])
    await db_session.flush()
    house = Property(
        society_id=society.id, location_id=row_a.id, house_number="A-1", house_type=HouseType.BUNGALOW,
        status="ACTIVE",
    )
    db_session.add(house)
    admin = await _user(db_session, society.id, "Asha Admin", [Role.ADMIN])
    manager = await _user(db_session, society.id, "Mohan Manager", [Role.MANAGER])
    sub_b = await _user(db_session, society.id, "Bina SubB", [Role.SUB_ADMIN, Role.RESIDENT])
    sub_a = await _user(db_session, society.id, "Zubin SubA", [Role.SUB_ADMIN, Role.RESIDENT])
    resident = await _user(db_session, society.id, "Ravi Resident", [Role.RESIDENT])
    await db_session.flush()
    db_session.add_all([
        SubAdminScope(society_id=society.id, sub_admin_id=sub_a.id, location_id=row_a.id, assigned_by=admin.id, assigned_at=now),
        SubAdminScope(society_id=society.id, sub_admin_id=sub_b.id, location_id=row_b.id, assigned_by=admin.id, assigned_at=now),
        PropertyResident(
            society_id=society.id, property_id=house.id, resident_id=resident.id,
            relationship_type=RelationshipType.OWNER, is_active=True, created_at=now,
        ),
    ])
    await db_session.commit()
    return {"society": society, "admin": admin, "manager": manager, "sub_a": sub_a, "sub_b": sub_b, "resident": resident}


def _resident_headers(s: dict) -> dict:
    return auth_headers(s["resident"].id, s["society"].id, Role.RESIDENT, [Role.RESIDENT])


async def test_resident_sees_admin_then_own_row_subadmin_first(client: AsyncClient, db_session: AsyncSession):
    s = await _society(db_session)
    await _society(db_session)  # another society's team must not appear

    resp = await client.get("/api/v1/administrative-team", headers=_resident_headers(s))
    assert resp.status_code == 200
    team = resp.json()
    assert [(m["full_name"], m["role"], m["in_my_row"]) for m in team] == [
        ("Asha Admin", "ADMIN", False),
        ("Mohan Manager", "MANAGER", False),
        ("Zubin SubA", "SUB_ADMIN", True),  # covers Row A, where the resident lives
        ("Bina SubB", "SUB_ADMIN", False),
    ]
    assert team[2]["locations"][0]["name"] == "A"
    assert team[1]["mobile"] == s["manager"].mobile
    assert team[0]["mobile"] == s["admin"].mobile
    assert all(m["has_photo"] is False for m in team)


async def test_team_photo_only_for_team_members(client: AsyncClient, db_session: AsyncSession):
    s = await _society(db_session)
    other = await _society(db_session)
    admin_headers = auth_headers(s["admin"].id, s["society"].id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        "/api/v1/users/me/avatar", files={"file": ("me.jpg", _FAKE_JPEG, "image/jpeg")}, headers=admin_headers
    )
    assert resp.status_code == 200
    headers = _resident_headers(s)

    team = (await client.get("/api/v1/administrative-team", headers=headers)).json()
    assert team[0]["has_photo"] is True

    resp = await client.get(f"/api/v1/administrative-team/{s['admin'].id}/photo", headers=headers)
    assert resp.status_code == 200
    assert resp.content == _FAKE_JPEG

    # Not a team member, or another society's Admin -> never served.
    other_resident_headers = auth_headers(
        other["resident"].id, other["society"].id, Role.RESIDENT, [Role.RESIDENT]
    )
    resp = await client.get(f"/api/v1/administrative-team/{s['admin'].id}/photo", headers=other_resident_headers)
    assert resp.status_code == 404
    resp = await client.get(f"/api/v1/administrative-team/{s['resident'].id}/photo", headers=headers)
    assert resp.status_code == 404


async def test_team_is_resident_only(client: AsyncClient, db_session: AsyncSession):
    s = await _society(db_session)
    headers = auth_headers(s["admin"].id, s["society"].id, Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/administrative-team", headers=headers)
    assert resp.status_code == 403


async def test_manager_photo_served_and_revoked_manager_hidden(client: AsyncClient, db_session: AsyncSession):
    s = await _society(db_session)
    manager_headers = auth_headers(s["manager"].id, s["society"].id, Role.MANAGER, [Role.MANAGER])
    resp = await client.post(
        "/api/v1/users/me/avatar", files={"file": ("me.jpg", _FAKE_JPEG, "image/jpeg")}, headers=manager_headers
    )
    assert resp.status_code == 200
    headers = _resident_headers(s)
    resp = await client.get(f"/api/v1/administrative-team/{s['manager'].id}/photo", headers=headers)
    assert resp.status_code == 200
    assert resp.content == _FAKE_JPEG

    # Once the Manager role is revoked they leave the list and their photo stops being served.
    role = (
        await db_session.execute(
            select(UserRole).where(UserRole.user_id == s["manager"].id, UserRole.role == Role.MANAGER)
        )
    ).scalar_one()
    role.revoked_at = datetime.now(timezone.utc)
    await db_session.commit()
    team = (await client.get("/api/v1/administrative-team", headers=headers)).json()
    assert "MANAGER" not in [m["role"] for m in team]
    resp = await client.get(f"/api/v1/administrative-team/{s['manager'].id}/photo", headers=headers)
    assert resp.status_code == 404
