"""Proposals: Row/Wing-scoped visibility, scope/location match, the
approval thresholds, and the Wing/Row name on responses (user-requested
fixes after testing the Admin's proposal flow)."""
import uuid
from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import HouseType, LocationType, RelationshipType, Role, UserStatus
from app.models.identity import Property, PropertyResident, SocietyLocation, User, UserRole
from tests.conftest import auth_headers


def _mobile() -> str:
    return "93" + str(uuid.uuid4().int)[:8]


async def _user(db_session: AsyncSession, society_id, name: str, roles: list[Role]) -> User:
    user = User(society_id=society_id, full_name=name, mobile=_mobile(), status=UserStatus.ACTIVE)
    db_session.add(user)
    await db_session.flush()
    for role in roles:
        db_session.add(UserRole(user_id=user.id, role=role, assigned_at=datetime.now(timezone.utc)))
    return user


async def _house(db_session: AsyncSession, society_id, row: SocietyLocation, number: str, resident: User) -> None:
    prop = Property(
        society_id=society_id, location_id=row.id, house_number=number, house_type=HouseType.BUNGALOW, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()
    db_session.add(PropertyResident(
        society_id=society_id, property_id=prop.id, resident_id=resident.id,
        relationship_type=RelationshipType.OWNER, is_active=True, created_at=datetime.now(timezone.utc),
    ))


async def _society(db_session: AsyncSession, two_societies_with_admins) -> dict:
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    row_a = SocietyLocation(society_id=society_id, name="A", location_type=LocationType.ROW)
    row_b = SocietyLocation(society_id=society_id, name="B", location_type=LocationType.ROW)
    db_session.add_all([row_a, row_b])
    await db_session.flush()
    res_a = await _user(db_session, society_id, "Res A", [Role.RESIDENT])
    res_b = await _user(db_session, society_id, "Res B", [Role.RESIDENT])
    sub = await _user(db_session, society_id, "Sub", [Role.SUB_ADMIN])
    await _house(db_session, society_id, row_a, "A-1", res_a)
    await _house(db_session, society_id, row_b, "B-1", res_b)
    await db_session.commit()
    return {
        "row_a": row_a.id,
        "admin": auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN]),
        "res_a": auth_headers(res_a.id, society_id, Role.RESIDENT, [Role.RESIDENT]),
        "res_b": auth_headers(res_b.id, society_id, Role.RESIDENT, [Role.RESIDENT]),
        "sub": auth_headers(sub.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN]),
    }


async def _titles(client: AsyncClient, headers: dict) -> list[str]:
    return [p["title"] for p in (await client.get("/api/v1/proposals", headers=headers)).json()["items"]]


async def test_row_proposal_is_only_shown_to_that_rows_residents(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    s = await _society(db_session, two_societies_with_admins)
    resp = await client.post(
        "/api/v1/proposals",
        json={"scope_type": "ROW", "scope_location_id": str(s["row_a"]), "title": "Row A gate", "description": "Fix"},
        headers=s["admin"],
    )
    assert resp.status_code == 200
    assert resp.json()["scope_location_name"] == "A"
    row_id = resp.json()["id"]
    await client.post(
        "/api/v1/proposals", json={"scope_type": "SOCIETY", "title": "Paint", "description": "All"}, headers=s["admin"],
    )

    assert sorted(await _titles(client, s["res_a"])) == ["Paint", "Row A gate"]
    assert await _titles(client, s["res_b"]) == ["Paint"]
    assert sorted(await _titles(client, s["sub"])) == ["Paint", "Row A gate"]
    assert sorted(await _titles(client, s["admin"])) == ["Paint", "Row A gate"]

    listed = (await client.get("/api/v1/proposals", headers=s["admin"])).json()["items"]
    assert {p["title"]: p["scope_location_name"] for p in listed} == {"Paint": None, "Row A gate": "A"}

    assert (await client.get(f"/api/v1/proposals/{row_id}", headers=s["res_b"])).status_code == 404
    detail = await client.get(f"/api/v1/proposals/{row_id}", headers=s["res_a"])
    assert detail.status_code == 200 and detail.json()["proposal"]["scope_location_name"] == "A"
    resp = await client.post(f"/api/v1/proposals/{row_id}/vote", json={"vote": "APPROVE"}, headers=s["res_b"])
    assert resp.status_code == 403


async def test_scope_must_match_the_location_type(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """A Bungalow society has only Rows — a "Wing" proposal naming a Row is rejected."""
    s = await _society(db_session, two_societies_with_admins)
    resp = await client.post(
        "/api/v1/proposals",
        json={"scope_type": "WING", "scope_location_id": str(s["row_a"]), "title": "X", "description": "Y"},
        headers=s["admin"],
    )
    assert resp.status_code == 422


async def test_proposal_is_approved_only_when_both_thresholds_are_met(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """90% of eligible Residents AND 80% of Sub-admins must approve."""
    s = await _society(db_session, two_societies_with_admins)
    proposal_id = (await client.post(
        "/api/v1/proposals", json={"scope_type": "SOCIETY", "title": "Lift", "description": "New lift"},
        headers=s["admin"],
    )).json()["id"]

    async def status() -> str:
        return (await client.get(f"/api/v1/proposals/{proposal_id}", headers=s["admin"])).json()["proposal"]["status"]

    await client.post(f"/api/v1/proposals/{proposal_id}/vote", json={"vote": "APPROVE"}, headers=s["res_a"])
    await client.post(f"/api/v1/proposals/{proposal_id}/vote", json={"vote": "APPROVE"}, headers=s["sub"])
    assert await status() == "OPEN"  # only 1 of 2 Residents (50%)
    await client.post(f"/api/v1/proposals/{proposal_id}/vote", json={"vote": "REJECT"}, headers=s["res_b"])
    assert await status() == "OPEN"
    await client.post(f"/api/v1/proposals/{proposal_id}/vote", json={"vote": "APPROVE"}, headers=s["res_b"])
    assert await status() == "APPROVED"

    resp = await client.post(f"/api/v1/proposals/{proposal_id}/vote", json={"vote": "REJECT"}, headers=s["res_a"])
    assert resp.status_code == 409  # voting closes once approved
