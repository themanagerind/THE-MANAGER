"""Society-wide reports for Residents and the Admin's On/Off switches for
them (user-requested)."""
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.accounts import AccountEntry
from app.models.enums import (
    EntrySource,
    EntryType,
    ExpenseBillStatus,
    LocationType,
    MaintenanceDueStatus,
    Role,
)
from app.models.governance import ExpenseBill
from app.models.identity import SocietyLocation
from app.models.payments import MaintenanceDue
from tests.conftest import auth_headers
from tests.test_reports import _seed_property_with_resident

ALL_ON = {
    "show_maintenance_summary": True, "show_outstanding": True, "show_expenses": True,
    "show_income_balance": True, "show_manager_performance": True,
}
_FAKE_PDF = b"%PDF-1.4 bill"


@pytest.fixture(autouse=True)
def _uploads_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))


async def _setup(db_session: AsyncSession, two_societies_with_admins) -> dict:
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    row = SocietyLocation(society_id=society_id, name="A 1", location_type=LocationType.ROW)
    db_session.add(row)
    await db_session.flush()
    prop_1, resident_1 = await _seed_property_with_resident(db_session, society_id, row, "401")
    prop_2, _resident_2 = await _seed_property_with_resident(db_session, society_id, row, "402")

    now = datetime.now(timezone.utc)
    today = date.today()
    month_start = today.replace(day=1)
    last_month = (month_start - timedelta(days=1)).replace(day=1)
    db_session.add_all([
        # House 401: two unpaid months (one overdue), one paid.
        MaintenanceDue(society_id=society_id, property_id=prop_1.id, amount=1000.0, due_date=today - timedelta(days=20),
                       status=MaintenanceDueStatus.PENDING, billing_month=last_month, generated_at=now, updated_at=now),
        MaintenanceDue(society_id=society_id, property_id=prop_1.id, amount=1000.0, due_date=today + timedelta(days=5),
                       status=MaintenanceDueStatus.PENDING, billing_month=month_start, generated_at=now, updated_at=now),
        # House 402: fully paid -> not in the outstanding list.
        MaintenanceDue(society_id=society_id, property_id=prop_2.id, amount=1000.0, due_date=today,
                       status=MaintenanceDueStatus.PAID, billing_month=month_start, generated_at=now, updated_at=now),
    ])

    bill_dir = Path(get_settings().upload_dir) / "expense_bill_proofs"
    bill_dir.mkdir(parents=True, exist_ok=True)
    bill_name = f"{uuid.uuid4()}.pdf"
    (bill_dir / bill_name).write_bytes(_FAKE_PDF)
    bill = ExpenseBill(
        society_id=society_id, title="Lift repair", amount=3000.0, status=ExpenseBillStatus.APPROVED,
        bill_image_key=f"expense_bill_proofs/{bill_name}", created_by=admin_id,
    )
    db_session.add(bill)
    await db_session.flush()
    expense = AccountEntry(
        society_id=society_id, entry_type=EntryType.EXPENSE, source=EntrySource.EXPENSE_BILL, title="Lift repair",
        description="Motor rewinding", amount=3000.0, entry_date=today, created_by=admin_id,
        related_expense_bill_id=bill.id,
    )
    income = AccountEntry(
        society_id=society_id, entry_type=EntryType.INCOME, source=EntrySource.MANUAL, title="Hall rent",
        amount=5000.0, entry_date=today, created_by=admin_id,
    )
    db_session.add_all([expense, income])
    await db_session.commit()
    return {
        "society_id": society_id, "expense_id": expense.id,
        "admin": auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN]),
        "resident": auth_headers(resident_1.id, society_id, Role.RESIDENT, [Role.RESIDENT]),
        "resident_name": resident_1.full_name,
    }


async def test_resident_sees_society_wide_reports_by_default(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    s = await _setup(db_session, two_societies_with_admins)
    headers = s["resident"]

    resp = await client.get("/api/v1/reports/resident-visibility", headers=headers)
    assert resp.json() | {"updated_at": None} == ALL_ON | {"updated_at": None}

    summary = (await client.get("/api/v1/reports/society/maintenance-summary", headers=headers)).json()
    assert summary["total_billed"] == 3000.0 and summary["total_pending"] == 2000.0

    outstanding = (await client.get("/api/v1/reports/society/outstanding", headers=headers)).json()
    assert outstanding["houses_count"] == 1
    house = outstanding["houses"][0]
    assert (house["house_number"], house["location_name"], house["location_type"]) == ("401", "A 1", "ROW")
    assert house["resident_names"] == [s["resident_name"]]
    assert house["pending_months"] == 2
    assert house["pending_amount"] >= 2000.0  # plus any penalty

    expenses = (await client.get("/api/v1/reports/society/expenses", headers=headers)).json()
    assert expenses["total"] == 3000.0
    assert [(e["title"], e["description"], e["has_bill_file"]) for e in expenses["entries"]] == [
        ("Lift repair", "Motor rewinding", True)
    ]
    resp = await client.get(f"/api/v1/reports/society/expenses/{s['expense_id']}/bill", headers=headers)
    assert resp.status_code == 200 and resp.content == _FAKE_PDF

    income = (await client.get("/api/v1/reports/society/income-balance", headers=headers)).json()
    assert (income["total_income"], income["total_expense"], income["balance"]) == (5000.0, 3000.0, 2000.0)
    assert [e["title"] for e in income["income_entries"]] == ["Hall rent"]


async def test_admin_can_hide_a_report_from_residents_but_still_sees_it(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    s = await _setup(db_session, two_societies_with_admins)
    resp = await client.put(
        "/api/v1/reports/resident-visibility",
        json=ALL_ON | {"show_outstanding": False, "show_expenses": False, "show_manager_performance": False},
        headers=s["admin"],
    )
    assert resp.status_code == 200
    assert resp.json()["show_outstanding"] is False and resp.json()["updated_at"] is not None

    for path in (
        "/api/v1/reports/society/outstanding",
        "/api/v1/reports/society/expenses",
        f"/api/v1/reports/society/expenses/{s['expense_id']}/bill",
        "/api/v1/reports/manager-performance",
    ):
        assert (await client.get(path, headers=s["resident"])).status_code == 403, path
        assert (await client.get(path, headers=s["admin"])).status_code == 200, path
    # Still on.
    assert (await client.get("/api/v1/reports/society/income-balance", headers=s["resident"])).status_code == 200


async def test_only_admin_changes_switches_and_other_societies_see_nothing(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    s = await _setup(db_session, two_societies_with_admins)
    resp = await client.put("/api/v1/reports/resident-visibility", json=ALL_ON, headers=s["resident"])
    assert resp.status_code == 403

    other = two_societies_with_admins["b"]
    other_admin = auth_headers(other["admin_id"], other["society_id"], Role.ADMIN, [Role.ADMIN])
    assert (await client.get("/api/v1/reports/society/outstanding", headers=other_admin)).json()["houses_count"] == 0
    resp = await client.get(f"/api/v1/reports/society/expenses/{s['expense_id']}/bill", headers=other_admin)
    assert resp.status_code == 404


async def test_month_filter(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    s = await _setup(db_session, two_societies_with_admins)
    old = (date.today().replace(day=1) - timedelta(days=40)).strftime("%Y-%m")
    resp = await client.get(f"/api/v1/reports/society/expenses?month={old}", headers=s["resident"])
    assert resp.json() == {"month": old, "entries": [], "total": 0.0}
    resp = await client.get("/api/v1/reports/society/expenses?month=2026-13", headers=s["resident"])
    assert resp.status_code == 422


async def test_only_the_admin_can_download_pdf(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: PDF download is Admin-only — a Resident gets 403 even
    for reports they can see on screen."""
    s = await _setup(db_session, two_societies_with_admins)

    resp = await client.get("/api/v1/reports/society/export.pdf", headers=s["admin"])
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"].startswith("attachment")
    assert resp.content.startswith(b"%PDF")
    for report in ("maintenance-summary", "outstanding", "income-balance", "expenses", "manager-performance"):
        resp = await client.get(f"/api/v1/reports/society/export.pdf?report={report}", headers=s["admin"])
        assert resp.status_code == 200 and resp.content.startswith(b"%PDF"), report

    for report in ("all", "outstanding"):
        resp = await client.get(f"/api/v1/reports/society/export.pdf?report={report}", headers=s["resident"])
        assert resp.status_code == 403


async def test_pdf_download_validates_input_and_is_rate_limited(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    from app.api.v1 import reports as reports_module

    s = await _setup(db_session, two_societies_with_admins)
    resp = await client.get("/api/v1/reports/society/export.pdf?report=wallet", headers=s["admin"])
    assert resp.status_code == 422

    monkeypatch.setattr(reports_module, "_PDF_MAX_PER_HOUR", 2)
    codes = [
        (await client.get("/api/v1/reports/society/export.pdf?report=expenses", headers=s["admin"])).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]
