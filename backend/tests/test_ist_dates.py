"""India date between 00:00 and 05:30 IST (business test finding).

A server on UTC still sees "yesterday" in that window. These tests pin
the app clock to 01:00 IST on 2 Jan 2030 (= 19:30 UTC on 1 Jan) — a date
far from the machine's, so code still reading the server date fails —
and check that "today" in the app is the 2nd, not the server's 1st.
"""
import uuid
from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.models.accounts import AccountEntry
from app.models.enums import Role
from app.services.maintenance_service import compute_penalty
from tests.conftest import auth_headers
from tests.test_payments import _seed_due, _seed_resident_with_property

pytestmark = pytest.mark.asyncio

EARLY_MORNING_IST = datetime(2030, 1, 2, 1, 0, tzinfo=clock.IST)


@pytest.fixture
def early_morning_ist(monkeypatch):
    monkeypatch.setattr(clock, "now_ist", lambda: EARLY_MORNING_IST)
    assert EARLY_MORNING_IST.astimezone(clock.timezone.utc).date() == date(2030, 1, 1)


async def test_penalty_days_count_the_india_date(
    early_morning_ist, db_session: AsyncSession, two_societies_with_admins
):
    """Due 30 Dec, 1 a.m. on 2 Jan in India: 3 days late (UTC would say 2)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, _ = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(
        db_session, society_id, prop.id, amount=1500.0, due_date=date(2029, 12, 30),
        penalty_enabled=True, penalty_per_day=10.0,
    )
    assert compute_penalty(due) == 30.0


async def test_payment_ledger_entry_gets_the_india_date(
    early_morning_ist, client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0, due_date=date(2030, 1, 10))
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    entry = (
        await db_session.execute(
            select(AccountEntry).where(AccountEntry.related_payment_id == uuid.UUID(resp.json()["id"]))
        )
    ).scalar_one()
    assert entry.entry_date == date(2030, 1, 2)
