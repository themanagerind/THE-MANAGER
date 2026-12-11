"""Merging two Bungalow houses — drawn as one unit and billed once."""
import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import RelationshipType, Role, UserStatus
from app.models.identity import PropertyResident, User, UserRole
from app.models.payments import MaintenanceDue
from app.services import maintenance_service
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _bungalow_society(client: AsyncClient, db_session: AsyncSession) -> dict:
    owner = User(society_id=None, full_name="Platform Owner", mobile="97" + str(uuid.uuid4().int)[:8], status=UserStatus.ACTIVE)
    db_session.add(owner)
    await db_session.flush()
    db_session.add(UserRole(user_id=owner.id, role=Role.PLATFORM_OWNER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    headers = auth_headers(owner.id, None, Role.PLATFORM_OWNER, [Role.PLATFORM_OWNER])

    resp = await client.post(
        "/api/v1/societies",
        json={
            "name": f"Merge Society {uuid.uuid4().hex[:6]}", "city": "Merge City", "state": "MC", "address": "x",
            "pincode": "395001", "structure_type": "BUNGALOW", "locations": [],
        },
        headers=headers,
    )
    society_id = resp.json()["id"]
    resp = await client.post(
        f"/api/v1/societies/{society_id}/structure/bungalows",
        json={"row_names": ["A", "B"], "houses_per_row": 3},
        headers=headers,
    )
    houses = {p["house_number"]: p["id"] for p in resp.json()}
    return {"society_id": society_id, "headers": headers, "houses": houses}


async def _merge(client: AsyncClient, s: dict, main: str, other: str):
    return await client.post(
        f"/api/v1/societies/{s['society_id']}/properties/{s['houses'][main]}/merge",
        json={"merge_property_id": s["houses"][other]},
        headers=s["headers"],
    )


async def _billed_house_ids(db_session: AsyncSession, society_id: str, month: date) -> set[str]:
    await maintenance_service.generate_monthly_bills(
        db_session, uuid.UUID(society_id), occupied_amount=1000, vacant_amount=500,
        billing_month=month, due_date=month.replace(day=10),
    )
    dues = (
        await db_session.execute(
            select(MaintenanceDue).where(
                MaintenanceDue.society_id == uuid.UUID(society_id), MaintenanceDue.billing_month == month
            )
        )
    ).scalars().all()
    return {str(d.property_id) for d in dues}


async def test_merged_house_is_billed_through_the_main_house(client: AsyncClient, db_session: AsyncSession):
    s = await _bungalow_society(client, db_session)
    resp = await _merge(client, s, "A-1", "A-2")
    assert resp.status_code == 200
    assert resp.json()["merged_into_id"] == s["houses"]["A-1"]

    listed = (await client.get(f"/api/v1/societies/{s['society_id']}/properties", headers=s["headers"])).json()
    assert {p["house_number"]: p["merged_into_id"] for p in listed}["A-2"] == s["houses"]["A-1"]

    billed = await _billed_house_ids(db_session, s["society_id"], date(2026, 12, 1))
    assert s["houses"]["A-1"] in billed
    assert s["houses"]["A-2"] not in billed
    assert len(billed) == 5

    resp = await client.delete(
        f"/api/v1/societies/{s['society_id']}/properties/{s['houses']['A-2']}/merge", headers=s["headers"]
    )
    assert resp.status_code == 200
    assert resp.json()["merged_into_id"] is None
    assert s["houses"]["A-2"] in await _billed_house_ids(db_session, s["society_id"], date(2027, 1, 1))


async def test_merge_rejects_invalid_pairs(client: AsyncClient, db_session: AsyncSession):
    s = await _bungalow_society(client, db_session)
    assert (await _merge(client, s, "A-1", "A-1")).status_code == 400
    assert (await _merge(client, s, "A-1", "B-1")).status_code == 400  # different Rows

    assert (await _merge(client, s, "A-1", "A-2")).status_code == 200
    assert (await _merge(client, s, "A-3", "A-2")).status_code == 409  # already merged
    assert (await _merge(client, s, "A-2", "A-3")).status_code == 409  # main is itself merged away
    assert (await _merge(client, s, "A-3", "A-1")).status_code == 409  # others are merged into A-1

    resp = await client.delete(
        f"/api/v1/societies/{s['society_id']}/properties/{s['houses']['A-3']}/merge", headers=s["headers"]
    )
    assert resp.status_code == 409  # not merged


async def test_merge_rejects_a_house_with_a_resident(client: AsyncClient, db_session: AsyncSession):
    s = await _bungalow_society(client, db_session)
    resident = User(
        society_id=uuid.UUID(s["society_id"]), full_name="Resident", mobile="96" + str(uuid.uuid4().int)[:8],
        status=UserStatus.ACTIVE,
    )
    db_session.add(resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    db_session.add(
        PropertyResident(
            society_id=uuid.UUID(s["society_id"]), property_id=uuid.UUID(s["houses"]["B-2"]),
            resident_id=resident.id, relationship_type=RelationshipType.OWNER, is_active=True,
            created_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()

    assert (await _merge(client, s, "B-1", "B-2")).status_code == 409
    assert (await _merge(client, s, "B-2", "B-1")).status_code == 200  # the occupied one can be the main house


async def test_merge_is_platform_owner_only(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    s = await _bungalow_society(client, db_session)
    admin = two_societies_with_admins["a"]
    headers = auth_headers(admin["admin_id"], admin["society_id"], Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/societies/{s['society_id']}/properties/{s['houses']['A-1']}/merge",
        json={"merge_property_id": s["houses"]["A-2"]},
        headers=headers,
    )
    assert resp.status_code == 403
