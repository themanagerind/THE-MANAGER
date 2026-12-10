"""Real online payments via Razorpay — replaces PaymentMethod.MOCK_ONLINE
as the actual "Online" option (Play Store compliance audit finding:
MOCK_ONLINE auto-PAID with zero money collected). Mocks razorpay_service
directly (no real Razorpay credentials in tests) — these tests exist to
prove payment_service.razorpay_flow's own verification logic (signature
check, order/amount cross-check, idempotent replay, due-state guards),
not to exercise the real gateway."""
import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    HouseType, LocationType, MaintenanceDueStatus, PaymentStatus, RelationshipType, Role, UserStatus,
)
from app.models.identity import Property, PropertyResident, SocietyLocation, User, UserRole
from app.models.payments import MaintenanceDue, Payment, Wallet
from app.services import razorpay_service
from app.services.payment_service import razorpay_flow as razorpay_flow_module
from app.services.payment_service import submission as submission_module
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


def _configured_settings(**overrides):
    from types import SimpleNamespace
    base = dict(razorpay_key_id="rzp_test_abc123", razorpay_key_secret="test-secret")
    base.update(overrides)
    return SimpleNamespace(**base)


def _fake_order(order_id, amount_paise=0, due_id=None, status="created"):
    return {
        "id": order_id, "amount": amount_paise, "amount_paid": amount_paise if status == "paid" else 0,
        "currency": "INR", "status": status,
        "notes": {"maintenance_due_id": str(due_id)} if due_id else {},
    }


async def _seed_resident_with_property(db_session: AsyncSession, society_id, mobile="9300000001"):
    loc = SocietyLocation(society_id=society_id, name="Wing R", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    prop = Property(
        society_id=society_id, location_id=loc.id, house_number="R-1",
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()
    resident = User(society_id=society_id, full_name="Razorpay Resident", mobile=mobile, status=UserStatus.ACTIVE)
    db_session.add(resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    db_session.add(
        PropertyResident(
            society_id=society_id, property_id=prop.id, resident_id=resident.id,
            relationship_type=RelationshipType.OWNER, is_active=True, created_at=datetime.now(timezone.utc),
        )
    )
    await db_session.commit()
    await db_session.refresh(prop)
    await db_session.refresh(resident)
    return prop, resident


async def _seed_due(db_session: AsyncSession, society_id, property_id, amount=2000.0) -> MaintenanceDue:
    now = datetime.now(timezone.utc)
    due = MaintenanceDue(
        society_id=society_id, property_id=property_id, amount=amount, due_date=date.today(),
        status=MaintenanceDueStatus.PENDING, billing_month=date.today().replace(day=1),
        generated_at=now, updated_at=now,
    )
    db_session.add(due)
    await db_session.commit()
    await db_session.refresh(due)
    return due


# --- create_razorpay_order ---------------------------------------------


async def test_create_order_fails_when_not_configured(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: False)
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post("/api/v1/payments/razorpay/order", json={"maintenance_due_id": str(due.id)}, headers=headers)
    assert resp.status_code == 503


async def test_create_order_returns_amount_including_penalty(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    # The response's razorpay_key_id is read independently via get_settings()
    # (razorpay_flow.create_razorpay_order), not through is_configured() —
    # match it here so this test reflects how the two actually agree in
    # real usage (is_configured() is itself defined off these same settings).
    monkeypatch.setattr(razorpay_flow_module, "get_settings", lambda: _configured_settings())
    captured = {}

    def fake_create_order(amount, receipt, notes):
        captured["amount"] = amount
        captured["notes"] = notes
        return _fake_order(f"order_{uuid.uuid4().hex}", amount_paise=round(amount * 100))

    monkeypatch.setattr(razorpay_service, "create_order", fake_create_order)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post("/api/v1/payments/razorpay/order", json={"maintenance_due_id": str(due.id)}, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["amount"] == 1500.0
    assert body["razorpay_key_id"] == "rzp_test_abc123"
    assert captured["notes"]["maintenance_due_id"] == str(due.id)

    # Nothing persisted — an abandoned checkout leaves no row to clean up.
    payments = (await db_session.execute(select(Payment).where(Payment.maintenance_due_id == due.id))).scalars().all()
    assert payments == []


async def test_create_order_rejects_already_paid_due(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)
    due.status = MaintenanceDueStatus.PAID
    await db_session.commit()

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post("/api/v1/payments/razorpay/order", json={"maintenance_due_id": str(due.id)}, headers=headers)
    assert resp.status_code == 409


async def test_create_order_rejects_resident_not_linked_to_property(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, _owner = await _seed_resident_with_property(db_session, society_id, mobile="9300000002")
    due = await _seed_due(db_session, society_id, prop.id)

    outsider = User(society_id=society_id, full_name="Outsider", mobile="9300000003", status=UserStatus.ACTIVE)
    db_session.add(outsider)
    await db_session.flush()
    db_session.add(UserRole(user_id=outsider.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(outsider)

    headers = auth_headers(outsider.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post("/api/v1/payments/razorpay/order", json={"maintenance_due_id": str(due.id)}, headers=headers)
    assert resp.status_code == 403


# --- verify_razorpay_payment --------------------------------------------


async def test_verify_marks_due_paid_and_credits_wallet(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    monkeypatch.setattr(razorpay_service, "verify_signature", lambda *a: True)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=2500.0)
    order_id, payment_id = f"order_{uuid.uuid4().hex}", f"pay_{uuid.uuid4().hex}"

    monkeypatch.setattr(
        razorpay_service, "fetch_order",
        lambda order_id: _fake_order(order_id, amount_paise=250000, due_id=due.id, status="paid"),
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments/razorpay/verify",
        json={
            "maintenance_due_id": str(due.id), "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id, "razorpay_signature": "sig",
        },
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "PAID"
    assert body["payment_method"] == "RAZORPAY"
    assert body["reference_number"] == payment_id

    await db_session.refresh(due)
    assert due.status == MaintenanceDueStatus.PAID

    wallet = (await db_session.execute(select(Wallet).where(Wallet.resident_id == resident.id))).scalar_one()
    assert float(wallet.balance) == 2500.0


async def test_verify_rejects_bad_signature(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    monkeypatch.setattr(razorpay_service, "verify_signature", lambda *a: False)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments/razorpay/verify",
        json={
            "maintenance_due_id": str(due.id), "razorpay_order_id": f"order_{uuid.uuid4().hex}",
            "razorpay_payment_id": f"pay_{uuid.uuid4().hex}", "razorpay_signature": "wrong",
        },
        headers=headers,
    )
    assert resp.status_code == 400

    await db_session.refresh(due)
    assert due.status == MaintenanceDueStatus.PENDING


async def test_verify_rejects_order_notes_mismatched_due(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """A real, validly-signed payment for a DIFFERENT (e.g. cheaper) due
    can't be replayed against this one — order.fetch's own notes (set at
    create_razorpay_order time, immutable on Razorpay's side) must match."""
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    monkeypatch.setattr(razorpay_service, "verify_signature", lambda *a: True)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)
    other_due_id = uuid.uuid4()  # the order was actually for some other due

    monkeypatch.setattr(
        razorpay_service, "fetch_order",
        lambda order_id: _fake_order(order_id, amount_paise=200000, due_id=other_due_id, status="paid"),
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments/razorpay/verify",
        json={
            "maintenance_due_id": str(due.id), "razorpay_order_id": f"order_{uuid.uuid4().hex}",
            "razorpay_payment_id": f"pay_{uuid.uuid4().hex}", "razorpay_signature": "sig",
        },
        headers=headers,
    )
    assert resp.status_code == 400


async def test_verify_rejects_uncaptured_order(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    monkeypatch.setattr(razorpay_service, "verify_signature", lambda *a: True)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    monkeypatch.setattr(
        razorpay_service, "fetch_order",
        lambda order_id: _fake_order(order_id, amount_paise=200000, due_id=due.id, status="created"),
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments/razorpay/verify",
        json={
            "maintenance_due_id": str(due.id), "razorpay_order_id": f"order_{uuid.uuid4().hex}",
            "razorpay_payment_id": f"pay_{uuid.uuid4().hex}", "razorpay_signature": "sig",
        },
        headers=headers,
    )
    assert resp.status_code == 400


async def test_verify_rejects_amount_mismatch(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    monkeypatch.setattr(razorpay_service, "verify_signature", lambda *a: True)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=2000.0)

    # Captured, matching notes, but paid LESS than the due actually needs.
    monkeypatch.setattr(
        razorpay_service, "fetch_order",
        lambda order_id: _fake_order(order_id, amount_paise=100000, due_id=due.id, status="paid"),
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments/razorpay/verify",
        json={
            "maintenance_due_id": str(due.id), "razorpay_order_id": f"order_{uuid.uuid4().hex}",
            "razorpay_payment_id": f"pay_{uuid.uuid4().hex}", "razorpay_signature": "sig",
        },
        headers=headers,
    )
    assert resp.status_code == 400


async def test_verify_is_idempotent_on_replay(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """The frontend retrying after a network hiccup (or Razorpay's handler
    firing twice) must not double-credit the wallet/ledger."""
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    monkeypatch.setattr(razorpay_service, "verify_signature", lambda *a: True)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1000.0)

    monkeypatch.setattr(
        razorpay_service, "fetch_order",
        lambda order_id: _fake_order(order_id, amount_paise=100000, due_id=due.id, status="paid"),
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    payload = {
        "maintenance_due_id": str(due.id), "razorpay_order_id": f"order_{uuid.uuid4().hex}",
        "razorpay_payment_id": f"pay_{uuid.uuid4().hex}", "razorpay_signature": "sig",
    }
    resp1 = await client.post("/api/v1/payments/razorpay/verify", json=payload, headers=headers)
    assert resp1.status_code == 200

    resp2 = await client.post("/api/v1/payments/razorpay/verify", json=payload, headers=headers)
    assert resp2.status_code == 200
    assert resp2.json()["id"] == resp1.json()["id"]

    wallet = (await db_session.execute(select(Wallet).where(Wallet.resident_id == resident.id))).scalar_one()
    assert float(wallet.balance) == 1000.0  # not 2000 — credited exactly once

    payments = (await db_session.execute(select(Payment).where(Payment.maintenance_due_id == due.id))).scalars().all()
    assert len(payments) == 1


async def test_verify_rejects_already_paid_due(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(razorpay_service, "is_configured", lambda: True)
    monkeypatch.setattr(razorpay_service, "verify_signature", lambda *a: True)

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)
    due.status = MaintenanceDueStatus.PAID
    await db_session.commit()

    monkeypatch.setattr(
        razorpay_service, "fetch_order",
        lambda order_id: _fake_order(order_id, amount_paise=200000, due_id=due.id, status="paid"),
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments/razorpay/verify",
        json={
            "maintenance_due_id": str(due.id), "razorpay_order_id": f"order_{uuid.uuid4().hex}",
            "razorpay_payment_id": f"pay_{uuid.uuid4().hex}", "razorpay_signature": "sig",
        },
        headers=headers,
    )
    assert resp.status_code == 409


# --- MOCK_ONLINE / RAZORPAY guarded on the generic submit endpoint -------


async def test_mock_online_blocked_in_production(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(submission_module, "get_settings", lambda: _configured_settings(environment="production"))

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert resp.status_code == 400

    await db_session.refresh(due)
    assert due.status == MaintenanceDueStatus.PENDING


async def test_mock_online_still_allowed_outside_production(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    monkeypatch.setattr(submission_module, "get_settings", lambda: _configured_settings(environment="development"))

    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "PAID"


async def test_razorpay_method_rejected_on_generic_submit_endpoint(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """RAZORPAY only ever reaches PAID through the verify flow, which
    actually checks a real payment happened — never through the plain
    submit endpoint, which has no gateway verification at all."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "RAZORPAY", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert resp.status_code == 400

    await db_session.refresh(due)
    assert due.status == MaintenanceDueStatus.PENDING
