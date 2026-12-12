"""Expense approval follow-ups found while testing the flow (user-requested):
a Sub-admin's own decision shown, every decision and its reason visible in
details, a bell for Managers/Admins, and settle's default description."""
import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import EntryType, Role
from tests.conftest import auth_headers
from tests.test_account_entries import _seed_heading
from tests.test_expense_bills import _seed_subadmins


async def _bill(client: AsyncClient, admin_headers: dict, title: str) -> str:
    resp = await client.post(
        "/api/v1/expense-bills",
        json={"title": title, "description": "Main line", "amount": 1200.0,
              "bill_image_key": "expense_bill_proofs/test.jpg"},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    return resp.json()["id"]


async def test_subadmin_sees_own_decision_and_details_show_every_decision(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    first, second = await _seed_subadmins(db_session, society_id, 2)
    sub_1 = auth_headers(first.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN])
    sub_2 = auth_headers(second.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN])
    bill_id = await _bill(client, admin, "Pipe repair")

    await client.post(f"/api/v1/expense-bills/{bill_id}/decision", json={"decision": "APPROVE"}, headers=sub_1)
    mine = {b["id"]: b["my_decision"] for b in (await client.get("/api/v1/expense-bills", headers=sub_1)).json()["items"]}
    assert mine[bill_id] == "APPROVE"
    others = {b["id"]: b["my_decision"] for b in (await client.get("/api/v1/expense-bills", headers=sub_2)).json()["items"]}
    assert others[bill_id] is None
    assert (await client.get(f"/api/v1/expense-bills/{bill_id}", headers=sub_1)).json()["my_decision"] == "APPROVE"

    await client.post(
        f"/api/v1/expense-bills/{bill_id}/decision",
        json={"decision": "REJECT", "reason": "Quote too high"}, headers=sub_2,
    )
    detail = (await client.get(f"/api/v1/expense-bills/{bill_id}", headers=admin)).json()
    assert detail["bill"]["status"] == "REJECTED"
    assert [(d["sub_admin_name"], d["decision"], d["reason"]) for d in detail["decisions"]] == [
        (first.full_name, "APPROVE", None),
        (second.full_name, "REJECT", "Quote too high"),
    ]


async def test_manager_and_admin_can_read_their_notifications(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """The bill's creator (here the Admin) is told about the decision, and
    can now actually read it."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    (sub,) = await _seed_subadmins(db_session, society_id, 1)
    bill_id = await _bill(client, admin, "Gate motor")
    await client.post(
        f"/api/v1/expense-bills/{bill_id}/decision", json={"decision": "APPROVE"},
        headers=auth_headers(sub.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN]),
    )

    resp = await client.get("/api/v1/notifications/mine", headers=admin)
    assert resp.status_code == 200
    assert any("Gate motor" in n["message"] for n in resp.json()["items"])
    assert (await client.get("/api/v1/notifications/unread-count", headers=admin)).json()["count"] >= 1

    manager_headers = auth_headers(uuid.uuid4(), society_id, Role.MANAGER, [Role.MANAGER])
    assert (await client.get("/api/v1/notifications/unread-count", headers=manager_headers)).status_code != 403


async def test_settle_defaults_description_to_the_bill(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    (sub,) = await _seed_subadmins(db_session, society_id, 1)
    bill_id = await _bill(client, admin, "Water tank cleaning")
    await client.post(
        f"/api/v1/expense-bills/{bill_id}/decision", json={"decision": "APPROVE"},
        headers=auth_headers(sub.id, society_id, Role.SUB_ADMIN, [Role.SUB_ADMIN]),
    )
    heading = await _seed_heading(db_session, EntryType.EXPENSE, "Housekeeping (default description test)")
    resp = await client.post(
        "/api/v1/account-entries/settle-expense-bill",
        json={"expense_bill_id": bill_id, "heading_id": str(heading.id), "amount": 1200.0, "entry_date": "2026-12-11"},
        headers=admin,
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Housekeeping (default description test)"
    assert resp.json()["description"] == "Water tank cleaning — Main line"
