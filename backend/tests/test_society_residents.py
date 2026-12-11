"""Super Admin's society-wise resident directory."""
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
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
    User,
    UserRole,
)
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


def _mobile() -> str:
    return "97" + str(uuid.uuid4().int)[:8]


async def _user(db_session: AsyncSession, society_id, name: str, role: Role, status=UserStatus.ACTIVE) -> User:
    user = User(society_id=society_id, full_name=name, mobile=_mobile(), status=status)
    db_session.add(user)
    await db_session.flush()
    db_session.add(UserRole(user_id=user.id, role=role, assigned_at=datetime.now(timezone.utc)))
    return user


async def _society_with_residents(db_session: AsyncSession) -> dict:
    society = Society(
        name=f"Directory {uuid.uuid4().hex[:6]}", code=f"DIR-{uuid.uuid4().hex[:6]}",
        status=SocietyStatus.ACTIVE, structure_type=HouseType.BUNGALOW,
    )
    db_session.add(society)
    await db_session.flush()
    row = SocietyLocation(society_id=society.id, name="A", location_type=LocationType.ROW)
    db_session.add(row)
    await db_session.flush()
    houses = [
        Property(
            society_id=society.id, location_id=row.id, house_number=n, house_type=HouseType.BUNGALOW, status="ACTIVE",
        )
        for n in ("A-1", "A-2", "A-3")
    ]
    db_session.add_all(houses)
    admin = await _user(db_session, society.id, "Admin", Role.ADMIN)
    owner = await _user(db_session, society.id, "Zara Owner", Role.RESIDENT)
    pending = await _user(db_session, society.id, "Amit Pending", Role.RESIDENT, UserStatus.PENDING)
    await db_session.flush()

    def link(user, house, rel, active=True):
        return PropertyResident(
            society_id=society.id, property_id=house.id, resident_id=user.id, relationship_type=rel,
            is_active=active, created_at=datetime.now(timezone.utc),
        )

    db_session.add_all([
        link(owner, houses[1], RelationshipType.OWNER),
        link(owner, houses[0], RelationshipType.TENANT, active=False),  # ended — not listed
        link(pending, houses[2], RelationshipType.TENANT),
    ])
    owner_platform = User(society_id=None, full_name="Platform Owner", mobile=_mobile(), status=UserStatus.ACTIVE)
    db_session.add(owner_platform)
    await db_session.flush()
    db_session.add(UserRole(user_id=owner_platform.id, role=Role.PLATFORM_OWNER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    return {"society": society, "admin": admin, "owner": owner, "pending": pending, "platform_owner": owner_platform}


async def test_platform_owner_sees_residents_with_houses(client: AsyncClient, db_session: AsyncSession):
    s = await _society_with_residents(db_session)
    other = await _society_with_residents(db_session)  # its residents must not leak in
    headers = auth_headers(s["platform_owner"].id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.get(f"/api/v1/societies/{s['society'].id}/residents", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert [r["full_name"] for r in body] == ["Amit Pending", "Zara Owner"]  # sorted, Admin excluded
    pending, owner = body
    assert pending["status"] == "PENDING"
    assert [(h["house_number"], h["relationship_type"], h["location_name"]) for h in pending["houses"]] == [
        ("A-3", "TENANT", "A")
    ]
    assert owner["mobile"] == s["owner"].mobile
    assert [h["house_number"] for h in owner["houses"]] == ["A-2"]
    assert str(other["owner"].id) not in {r["id"] for r in body}


async def test_resident_directory_is_platform_owner_only(client: AsyncClient, db_session: AsyncSession):
    s = await _society_with_residents(db_session)
    headers = auth_headers(s["admin"].id, s["society"].id, Role.ADMIN, [Role.ADMIN])
    resp = await client.get(f"/api/v1/societies/{s['society'].id}/residents", headers=headers)
    assert resp.status_code == 403


async def test_resident_directory_unknown_society_404(client: AsyncClient, db_session: AsyncSession):
    s = await _society_with_residents(db_session)
    headers = auth_headers(s["platform_owner"].id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])
    resp = await client.get(f"/api/v1/societies/{uuid.uuid4()}/residents", headers=headers)
    assert resp.status_code == 404
