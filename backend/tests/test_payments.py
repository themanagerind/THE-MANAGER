"""Payment -> wallet -> ledger tests — priority #3 per Section 42."""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    EntrySource, HouseType, LocationType, MaintenanceDueStatus, RelationshipType, Role, UserStatus,
)
from app.models.identity import Property, PropertyResident, SocietyLocation, User, UserRole
from app.models.payments import MaintenanceDue, Payment, Wallet, WalletTransaction
from app.models.accounts import AccountEntry
from tests.conftest import auth_headers

pytestmark = pytest.mark.asyncio


async def _seed_resident_with_property(db_session: AsyncSession, society_id):
    loc = SocietyLocation(society_id=society_id, name="Wing A", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    prop = Property(
        society_id=society_id, location_id=loc.id, house_number="201",
        house_type=HouseType.FLAT, floor_number=2, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.flush()

    resident = User(society_id=society_id, full_name="Resident", mobile="9200000001", status=UserStatus.ACTIVE)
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


async def _seed_vacant_property(db_session: AsyncSession, society_id, house_number="V-1", location_id=None) -> Property:
    """No PropertyResident row at all — a genuinely vacant flat, the
    exact case mark_due_paid_manually exists for (nobody can submit a
    Payment against its due). Pass an existing location_id (e.g. when
    seeding several vacant properties in the same society/test) to avoid
    colliding with ux_location_society_type_name on a second "Wing V"."""
    if location_id is None:
        loc = SocietyLocation(society_id=society_id, name=f"Wing V-{uuid.uuid4().hex[:6]}", location_type=LocationType.WING)
        db_session.add(loc)
        await db_session.flush()
        location_id = loc.id
    prop = Property(
        society_id=society_id, location_id=location_id, house_number=house_number,
        house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
    )
    db_session.add(prop)
    await db_session.commit()
    await db_session.refresh(prop)
    return prop


async def _seed_due(
    db_session: AsyncSession, society_id, property_id, amount=2500.0, due_date=None,
    penalty_enabled=False, penalty_per_day=None, penalty_waived=False,
) -> MaintenanceDue:
    now = datetime.now(timezone.utc)
    due = MaintenanceDue(
        society_id=society_id, property_id=property_id, amount=amount, due_date=due_date or date.today(),
        status=MaintenanceDueStatus.PENDING, billing_month=date.today().replace(day=1),
        generated_at=now, updated_at=now,
        penalty_enabled=penalty_enabled, penalty_per_day=penalty_per_day, penalty_waived=penalty_waived,
    )
    db_session.add(due)
    await db_session.commit()
    await db_session.refresh(due)
    return due


async def test_mock_online_payment_credits_wallet_and_ledger_exactly_once(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=3000.0)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE",
            "idempotency_key": str(uuid.uuid4()),
        },
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "PAID"
    payment_id = body["id"]

    await db_session.refresh(due)
    assert due.status == MaintenanceDueStatus.PAID

    wallet = (await db_session.execute(select(Wallet).where(Wallet.resident_id == resident.id))).scalar_one()
    assert float(wallet.balance) == 3000.0

    credits = (
        await db_session.execute(
            select(WalletTransaction).where(WalletTransaction.payment_id == uuid.UUID(payment_id))
        )
    ).scalars().all()
    assert len(credits) == 1  # exactly once

    ledger_entries = (
        await db_session.execute(select(AccountEntry).where(AccountEntry.related_payment_id == uuid.UUID(payment_id)))
    ).scalars().all()
    assert len(ledger_entries) == 1  # exactly once
    assert float(ledger_entries[0].amount) == 3000.0


async def test_manual_payment_without_proof_rejected(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due.id), "payment_method": "MANUAL_UPI",
            "idempotency_key": str(uuid.uuid4()),
        },
        headers=headers,
    )
    assert resp.status_code == 400


async def test_duplicate_idempotency_key_returns_same_payment_not_a_duplicate(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Simulates an offline background-sync retry (Section 37)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    key = str(uuid.uuid4())
    payload = {
        "maintenance_due_id": str(due.id), "payment_method": "MANUAL_UPI", "idempotency_key": key,
        "proof_type": "UPI_SCREENSHOT", "proof_file_url": "https://example.com/proof.png",
    }
    resp1 = await client.post("/api/v1/payments", json=payload, headers=headers)
    assert resp1.status_code == 200

    resp2 = await client.post("/api/v1/payments", json=payload, headers=headers)
    assert resp2.status_code == 409

    payments = (
        await db_session.execute(select(Payment).where(Payment.maintenance_due_id == due.id))
    ).scalars().all()
    assert len(payments) == 1


async def test_submit_payment_is_rate_limited_per_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    loc = SocietyLocation(society_id=society_id, name="Rate Limit Wing", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    resident = User(society_id=society_id, full_name="Rate Limit Resident", mobile="9200099999", status=UserStatus.ACTIVE)
    db_session.add(resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(resident)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    responses = []
    for i in range(21):
        # Each due needs its own Property — ux_maintenance_due_month is
        # unique per (property_id, billing_month), and _seed_due always
        # uses the current month.
        prop = Property(
            society_id=society_id, location_id=loc.id, house_number=f"RL-{i}",
            house_type=HouseType.FLAT, floor_number=1, status="ACTIVE",
        )
        db_session.add(prop)
        await db_session.flush()
        db_session.add(
            PropertyResident(
                society_id=society_id, property_id=prop.id, resident_id=resident.id,
                relationship_type=RelationshipType.OWNER, is_active=True, created_at=datetime.now(timezone.utc),
            )
        )
        await db_session.commit()
        due = await _seed_due(db_session, society_id, prop.id)

        resp = await client.post(
            "/api/v1/payments",
            json={
                "maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE",
                "idempotency_key": str(uuid.uuid4()),
            },
            headers=headers,
        )
        responses.append(resp.status_code)

    assert 429 in responses


async def test_second_payment_blocked_while_one_is_pending(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    """Section 49.2 — at most one PENDING_APPROVAL payment per due."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp1 = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due.id), "payment_method": "MANUAL_CASH",
            "idempotency_key": str(uuid.uuid4()), "proof_type": "CASH_RECEIPT",
            "proof_file_url": "https://example.com/receipt.png",
        },
        headers=headers,
    )
    assert resp1.status_code == 200

    resp2 = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due.id), "payment_method": "MANUAL_CASH",
            "idempotency_key": str(uuid.uuid4()), "proof_type": "CASH_RECEIPT",
            "proof_file_url": "https://example.com/receipt2.png",
        },
        headers=headers,
    )
    assert resp2.status_code == 409


async def test_payment_correction_creates_adjustment_not_new_payment(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=5000.0)

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=resident_headers,
    )
    payment_id = resp.json()["id"]

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/{payment_id}/correct",
        json={"new_amount": 4500.0, "reason": "Overbilled by mistake"},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["difference"] == -500.0

    payment = (await db_session.execute(select(Payment).where(Payment.id == uuid.UUID(payment_id)))).scalar_one()
    assert float(payment.amount) == 4500.0

    wallet = (await db_session.execute(select(Wallet).where(Wallet.resident_id == resident.id))).scalar_one()
    assert float(wallet.balance) == 4500.0


async def test_correction_rejects_non_positive_new_amount(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Audit fix: new_amount was previously unvalidated at the schema level
    — a non-positive value only failed at commit via the DB's
    ck_payments_amount_positive constraint (transaction rolled back
    correctly either way, but as an unhandled 500 instead of a clean 400)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=5000.0)

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=resident_headers,
    )
    payment_id = resp.json()["id"]

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/{payment_id}/correct",
        json={"new_amount": 0, "reason": "Should be rejected"},
        headers=admin_headers,
    )
    assert resp.status_code == 422

    resp = await client.post(
        f"/api/v1/payments/{payment_id}/correct",
        json={"new_amount": -100, "reason": "Should be rejected"},
        headers=admin_headers,
    )
    assert resp.status_code == 422


async def test_resident_cannot_view_other_propertys_dues(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Regression test — audit finding C2 (IDOR): a Resident could previously
    name ANY property_id in their own society on the by-property dues
    endpoint and read its maintenance dues, not just their own linked
    property's."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    await _seed_due(db_session, society_id, prop.id, amount=1800.0)

    # A second property in the SAME society that this resident has no link to.
    other_loc = SocietyLocation(society_id=society_id, name="Wing B", location_type=LocationType.WING)
    db_session.add(other_loc)
    await db_session.flush()
    other_prop = Property(
        society_id=society_id, location_id=other_loc.id, house_number="301",
        house_type=HouseType.FLAT, floor_number=3, status="ACTIVE",
    )
    db_session.add(other_prop)
    await db_session.commit()
    await db_session.refresh(other_prop)
    await _seed_due(db_session, society_id, other_prop.id, amount=9999.0)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    resp = await client.get(f"/api/v1/payments/maintenance-dues/by-property/{other_prop.id}", headers=headers)
    assert resp.status_code == 403

    # Sanity: the resident CAN still read dues for their own linked property.
    resp = await client.get(f"/api/v1/payments/maintenance-dues/by-property/{prop.id}", headers=headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_manager_can_view_property_dues_but_not_generate_or_correct(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Regression test — audit finding C5/C6: Manager needs view-only access
    to property-level maintenance dues, but no write access to payments
    (generate/correct/reject stay Admin/Sub-admin only)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    await _seed_due(db_session, society_id, prop.id, amount=2200.0)

    manager = User(society_id=society_id, full_name="Manager", mobile="9400000001", status=UserStatus.ACTIVE)
    db_session.add(manager)
    await db_session.flush()
    db_session.add(UserRole(user_id=manager.id, role=Role.MANAGER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    await db_session.refresh(manager)

    headers = auth_headers(manager.id, society_id, Role.MANAGER, [Role.MANAGER])

    resp = await client.get(f"/api/v1/payments/maintenance-dues/by-property/{prop.id}", headers=headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    resp = await client.post(
        "/api/v1/payments/maintenance-dues/generate",
        json={
            "occupied_amount": 1000.0, "vacant_amount": 500.0,
            "billing_month": date.today().replace(day=1).isoformat(),
            "due_date": date.today().replace(day=1).isoformat(),
        },
        headers=headers,
    )
    assert resp.status_code == 403


async def test_manager_can_view_outstanding_dues_by_wing(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Manager's Wing-wise outstanding view: one PENDING due per property
    across the whole Wing, in one call — a different Wing's due and an
    already-PAID due in the same Wing must both be excluded."""
    society_id = two_societies_with_admins["a"]["society_id"]

    prop_a1, _ = await _seed_resident_with_property(db_session, society_id)
    wing_a_id = prop_a1.location_id
    due_a1 = await _seed_due(db_session, society_id, prop_a1.id, amount=1200.0)

    prop_a2 = Property(
        society_id=society_id, location_id=wing_a_id, house_number="202",
        house_type=HouseType.FLAT, floor_number=2, status="ACTIVE",
    )
    db_session.add(prop_a2)
    await db_session.flush()
    await db_session.commit()
    await db_session.refresh(prop_a2)
    due_a2_paid = await _seed_due(db_session, society_id, prop_a2.id, amount=1200.0)
    due_a2_paid.status = MaintenanceDueStatus.PAID
    await db_session.commit()

    wing_b = SocietyLocation(society_id=society_id, name="Wing B", location_type=LocationType.WING)
    db_session.add(wing_b)
    await db_session.flush()
    prop_b = Property(
        society_id=society_id, location_id=wing_b.id, house_number="301",
        house_type=HouseType.FLAT, floor_number=3, status="ACTIVE",
    )
    db_session.add(prop_b)
    await db_session.flush()
    await db_session.commit()
    await db_session.refresh(prop_b)
    await _seed_due(db_session, society_id, prop_b.id, amount=1500.0)

    manager = User(society_id=society_id, full_name="Wing Manager", mobile="9400000002", status=UserStatus.ACTIVE)
    db_session.add(manager)
    await db_session.flush()
    db_session.add(UserRole(user_id=manager.id, role=Role.MANAGER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    headers = auth_headers(manager.id, society_id, Role.MANAGER, [Role.MANAGER])

    resp = await client.get(f"/api/v1/payments/maintenance-dues/by-location/{wing_a_id}", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["id"] == str(due_a1.id)
    assert body[0]["property_house_number"] == "201"
    assert body[0]["status"] == "PENDING"


async def test_generate_bills_charges_occupied_and_vacant_amounts_separately(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Section 13.2 extension: a society always has some empty flats/
    houses alongside occupied ones — generation takes two amounts, and
    each property's bill picks the one matching whether it currently has
    an active Owner/Tenant link."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]

    occupied_prop, _resident = await _seed_resident_with_property(db_session, society_id)

    loc = SocietyLocation(society_id=society_id, name="Wing B", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.flush()
    vacant_prop = Property(
        society_id=society_id, location_id=loc.id, house_number="301",
        house_type=HouseType.FLAT, floor_number=3, status="ACTIVE",
    )
    db_session.add(vacant_prop)
    await db_session.commit()
    await db_session.refresh(vacant_prop)

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        "/api/v1/payments/maintenance-dues/generate",
        json={
            "occupied_amount": 2000.0, "vacant_amount": 500.0,
            "billing_month": date.today().replace(day=1).isoformat(),
            "due_date": date.today().replace(day=1).isoformat(),
        },
        headers=headers,
    )
    assert resp.status_code == 200
    by_property = {d["property_id"]: d["amount"] for d in resp.json()}
    assert by_property[str(occupied_prop.id)] == 2000.0
    assert by_property[str(vacant_prop.id)] == 500.0


async def test_generate_bills_treats_a_property_with_only_an_inactive_link_as_vacant(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """A property whose only PropertyResident row has is_active=False (a
    past Owner/Tenant who moved out, unlink not yet followed by a new
    link) must still be billed at the vacant rate, not the occupied one."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]

    prop, resident = await _seed_resident_with_property(db_session, society_id)
    link = (
        await db_session.execute(
            select(PropertyResident).where(PropertyResident.property_id == prop.id)
        )
    ).scalar_one()
    link.is_active = False
    await db_session.commit()

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        "/api/v1/payments/maintenance-dues/generate",
        json={
            "occupied_amount": 2000.0, "vacant_amount": 500.0,
            "billing_month": date.today().replace(day=1).isoformat(),
            "due_date": date.today().replace(day=1).isoformat(),
        },
        headers=headers,
    )
    assert resp.status_code == 200
    by_property = {d["property_id"]: d["amount"] for d in resp.json()}
    assert by_property[str(prop.id)] == 500.0


async def test_paid_due_cannot_be_paid_again(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Regression test: submit_payment() only guarded against a second
    PENDING_APPROVAL payment on the same due — a due that's already PAID
    (e.g. via MOCK_ONLINE, which skips PENDING_APPROVAL entirely and goes
    straight to PAID) had no guard at all, so a second submission would
    double-credit the wallet and double-post ledger income."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "PAID"

    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert resp.status_code == 409

    wallet = (await db_session.execute(select(Wallet).where(Wallet.resident_id == resident.id))).scalar_one()
    assert float(wallet.balance) == 1500.0  # not double-credited

    payments = (
        await db_session.execute(select(Payment).where(Payment.maintenance_due_id == due.id))
    ).scalars().all()
    assert len(payments) == 1  # not double-inserted

    ledger_entries = (
        await db_session.execute(select(AccountEntry).where(AccountEntry.related_payment_id == payments[0].id))
    ).scalars().all()
    assert len(ledger_entries) == 1  # not double-posted


async def test_payment_proof_upload_and_retrieval(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Regression test: the frontend has called POST /uploads/payment-proof
    and GET /payments/{id}/proofs since manual payment support was added,
    but neither endpoint existed on the backend at all — this whole flow
    was disconnected."""
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1200.0)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    fake_jpeg = b"\xff\xd8\xff\xe0" + b"0" * 100
    resp = await client.post(
        "/api/v1/uploads/payment-proof",
        files={"file": ("proof.jpg", fake_jpeg, "image/jpeg")},
        headers=headers,
    )
    assert resp.status_code == 200
    storage_key = resp.json()["file_url"]
    # Audit fix: this used to be a directly-fetchable public URL
    # (/uploads/payment_proofs/...) — it's now an opaque storage key, only
    # ever resolved server-side by the authenticated file endpoint below.
    assert not storage_key.startswith("/uploads/")

    resp = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due.id), "payment_method": "MANUAL_UPI",
            "idempotency_key": str(uuid.uuid4()), "proof_type": "UPI_SCREENSHOT",
            "proof_file_url": storage_key,
        },
        headers=headers,
    )
    assert resp.status_code == 200
    payment_id = resp.json()["id"]
    assert resp.json()["status"] == "PENDING_APPROVAL"

    resp = await client.get(f"/api/v1/payments/{payment_id}/proofs", headers=headers)
    assert resp.status_code == 200
    proofs = resp.json()
    assert len(proofs) == 1
    proof_id = proofs[0]["id"]
    # file_url now points at the authenticated endpoint, not the raw
    # storage key or a public path.
    assert proofs[0]["file_url"] == f"/payments/{payment_id}/proofs/{proof_id}/file"

    resp = await client.get(f"/api/v1/payments/{payment_id}/proofs/{proof_id}/file", headers=headers)
    assert resp.status_code == 200
    assert resp.content == fake_jpeg

    # An unrelated Resident cannot see this payment's proofs, or fetch the
    # file directly even knowing its exact URL.
    other_resident = User(society_id=society_id, full_name="Other Resident", mobile="9500000002", status=UserStatus.ACTIVE)
    db_session.add(other_resident)
    await db_session.flush()
    db_session.add(UserRole(user_id=other_resident.id, role=Role.RESIDENT, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    other_headers = auth_headers(other_resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.get(f"/api/v1/payments/{payment_id}/proofs", headers=other_headers)
    assert resp.status_code == 403
    resp = await client.get(f"/api/v1/payments/{payment_id}/proofs/{proof_id}/file", headers=other_headers)
    assert resp.status_code == 403

    # And an entirely unauthenticated request is rejected too.
    resp = await client.get(f"/api/v1/payments/{payment_id}/proofs/{proof_id}/file")
    assert resp.status_code == 401


async def test_payment_proof_upload_rejects_non_image(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    _prop, resident = await _seed_resident_with_property(db_session, society_id)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    resp = await client.post(
        "/api/v1/uploads/payment-proof",
        files={"file": ("proof.txt", b"not an image", "text/plain")},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_payment_proof_upload_rejects_spoofed_content_type(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Regression test: validation used to trust file.content_type alone —
    a client-supplied header — so a non-image file labeled "image/png"
    would have been accepted. The actual bytes are checked now."""
    society_id = two_societies_with_admins["a"]["society_id"]
    _prop, resident = await _seed_resident_with_property(db_session, society_id)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    resp = await client.post(
        "/api/v1/uploads/payment-proof",
        files={"file": ("proof.png", b"this is not actually a PNG file", "image/png")},
        headers=headers,
    )
    assert resp.status_code == 400


async def test_payment_proof_upload_is_rate_limited_per_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Regression test: no per-user upload rate limit existed — an
    authenticated Resident could upload arbitrarily many 5 MB files."""
    society_id = two_societies_with_admins["a"]["society_id"]
    _prop, resident = await _seed_resident_with_property(db_session, society_id)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    fake_jpeg = b"\xff\xd8\xff\xe0" + b"0" * 10

    statuses = []
    for _ in range(21):
        resp = await client.post(
            "/api/v1/uploads/payment-proof",
            files={"file": ("proof.jpg", fake_jpeg, "image/jpeg")},
            headers=headers,
        )
        statuses.append(resp.status_code)

    assert statuses.count(200) == 20
    assert statuses[-1] == 429


async def test_payment_proof_upload_rejects_when_storage_full(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, monkeypatch
):
    """Regression test: no total-storage cap existed either — added one,
    checked before every write."""
    from app.services import upload_service

    society_id = two_societies_with_admins["a"]["society_id"]
    _prop, resident = await _seed_resident_with_property(db_session, society_id)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])

    monkeypatch.setattr(upload_service, "_MAX_TOTAL_STORAGE_BYTES", 0)

    resp = await client.post(
        "/api/v1/uploads/payment-proof",
        files={"file": ("proof.jpg", b"\xff\xd8\xff\xe0" + b"0" * 10, "image/jpeg")},
        headers=headers,
    )
    assert resp.status_code == 507


# --- Late-payment penalty (opt-in per bill generation) --------------------


async def test_generate_bills_with_penalty_enabled_requires_positive_per_day(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    await _seed_resident_with_property(db_session, society_id)
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    for bad_per_day in (None, 0, -10):
        body = {
            "occupied_amount": 2000.0, "vacant_amount": 500.0,
            "billing_month": date.today().replace(day=1).isoformat(),
            "due_date": date.today().isoformat(), "penalty_enabled": True,
        }
        if bad_per_day is not None:
            body["penalty_per_day"] = bad_per_day
        resp = await client.post("/api/v1/payments/maintenance-dues/generate", json=body, headers=headers)
        assert resp.status_code == 400, bad_per_day


async def test_generate_bills_penalty_disabled_ignores_per_day(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """penalty_per_day sent alongside penalty_enabled=False (the default)
    is simply not stored — no penalty accrues regardless."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, _resident = await _seed_resident_with_property(db_session, society_id)
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    resp = await client.post(
        "/api/v1/payments/maintenance-dues/generate",
        json={
            "occupied_amount": 2000.0, "vacant_amount": 500.0,
            "billing_month": date.today().replace(day=1).isoformat(),
            "due_date": (date.today() - timedelta(days=10)).isoformat(),
            "penalty_enabled": False, "penalty_per_day": 50,
        },
        headers=headers,
    )
    assert resp.status_code == 200
    due = next(d for d in resp.json() if d["property_id"] == str(prop.id))
    assert due["penalty_enabled"] is False
    assert due["penalty_per_day"] is None
    assert due["penalty_amount"] == 0
    assert due["total_amount"] == due["amount"]


async def test_due_accrues_penalty_only_once_overdue(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)

    future_due = await _seed_due(
        db_session, society_id, prop.id, amount=2000.0, due_date=date.today() + timedelta(days=5),
        penalty_enabled=True, penalty_per_day=50.0,
    )
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/payments/maintenance-dues", headers=headers)
    assert resp.status_code == 200
    row = next(d for d in resp.json() if d["id"] == str(future_due.id))
    assert row["penalty_amount"] == 0
    assert row["total_amount"] == 2000.0


async def test_due_accrues_penalty_after_due_date_passes(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)

    overdue = await _seed_due(
        db_session, society_id, prop.id, amount=2000.0, due_date=date.today() - timedelta(days=4),
        penalty_enabled=True, penalty_per_day=50.0,
    )
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/payments/maintenance-dues", headers=headers)
    assert resp.status_code == 200
    row = next(d for d in resp.json() if d["id"] == str(overdue.id))
    assert row["penalty_amount"] == 200.0  # 4 days * 50/day
    assert row["total_amount"] == 2200.0


async def test_payment_submission_folds_in_accrued_penalty(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(
        db_session, society_id, prop.id, amount=2000.0, due_date=date.today() - timedelta(days=3),
        penalty_enabled=True, penalty_per_day=100.0,
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["penalty_amount"] == 300.0  # 3 days * 100/day
    assert body["amount"] == 2300.0  # base + penalty
    assert body["status"] == "PAID"

    wallet = (await db_session.execute(select(Wallet).where(Wallet.resident_id == resident.id))).scalar_one()
    # Points for the bill only — the late penalty earns none (user-requested:
    # paying late used to earn more points than paying on time)...
    assert float(wallet.balance) == 2000.0
    # ...while the society's ledger still records the full 2300 as income.
    income = (
        await db_session.execute(select(AccountEntry).where(AccountEntry.related_payment_id == uuid.UUID(body["id"])))
    ).scalar_one()
    assert float(income.amount) == 2300.0

    # The PAID bill keeps showing the penalty that was actually collected
    # (it used to drop to 0 once the due stopped being PENDING).
    rows = (await client.get(f"/api/v1/payments/maintenance-dues/by-property/{prop.id}", headers=headers)).json()
    row = next(d for d in rows if d["id"] == str(due.id))
    assert row["status"] == "PAID"
    assert row["penalty_amount"] == 300.0
    assert row["total_amount"] == 2300.0

    # ...and that collected penalty can't be "waived" after the fact.
    admin_id = two_societies_with_admins["a"]["admin_id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(f"/api/v1/payments/maintenance-dues/{due.id}/waive-penalty", headers=admin_headers)
    assert resp.status_code == 409


async def test_admin_can_waive_penalty_and_stops_further_accrual(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(
        db_session, society_id, prop.id, amount=2000.0, due_date=date.today() - timedelta(days=5),
        penalty_enabled=True, penalty_per_day=50.0,
    )

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(f"/api/v1/payments/maintenance-dues/{due.id}/waive-penalty", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["penalty_waived"] is True
    assert body["penalty_amount"] == 0
    assert body["total_amount"] == 2000.0
    # Audit trail — who waived it and when, same as every other admin
    # override in this app (Payment.approved_by/rejected_by, etc.).
    assert body["penalty_waived_by"] == str(admin_id)
    assert body["penalty_waived_at"] is not None

    # Re-fetching the due (not just the waive response) shows the same
    # audit trail — it's a persisted record, not a one-off response.
    resp = await client.get("/api/v1/payments/maintenance-dues", headers=headers)
    row = next(d for d in resp.json() if d["id"] == str(due.id))
    assert row["penalty_waived_by"] == str(admin_id)
    assert row["penalty_waived_at"] is not None

    # A Resident paying now owes only the base amount — penalty stays waived.
    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=resident_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["amount"] == 2000.0
    assert resp.json()["penalty_amount"] == 0


async def test_waive_penalty_requires_penalty_enabled_on_that_due(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=2000.0)  # penalty_enabled=False

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(f"/api/v1/payments/maintenance-dues/{due.id}/waive-penalty", headers=headers)
    assert resp.status_code == 400


async def test_waive_penalty_is_admin_only(client: AsyncClient, db_session: AsyncSession, two_societies_with_admins):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(
        db_session, society_id, prop.id, amount=2000.0, due_date=date.today() - timedelta(days=1),
        penalty_enabled=True, penalty_per_day=10.0,
    )

    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(f"/api/v1/payments/maintenance-dues/{due.id}/waive-penalty", headers=headers)
    assert resp.status_code == 403


async def test_pending_approval_includes_resident_name_and_property(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """PaymentOut previously only carried raw resident_id/property_id UUIDs
    — an Admin or Sub-admin looking at GET /payments/pending had no way to
    tell whose payment it was without cross-referencing elsewhere (the bug
    this fixes: the "Pending approval" table showed Amount/Method/Reference
    only)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)

    resident_headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due.id), "payment_method": "MANUAL_UPI",
            "idempotency_key": str(uuid.uuid4()), "proof_type": "UPI_SCREENSHOT",
            "proof_file_url": "https://example.com/proof.png",
        },
        headers=resident_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["resident_name"] == "Resident"
    assert resp.json()["property_house_number"] == "201"

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.get("/api/v1/payments/pending", headers=admin_headers)
    assert resp.status_code == 200
    assert len(resp.json()) == 1
    assert resp.json()[0]["resident_name"] == "Resident"
    assert resp.json()[0]["property_house_number"] == "201"

    resp = await client.get("/api/v1/payments", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["items"][0]["resident_name"] == "Resident"
    assert resp.json()["items"][0]["property_house_number"] == "201"


async def test_admin_can_mark_vacant_property_due_paid_manually(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: a vacant property (zero active Residents) has no
    one who can submit a Payment for its due — this is Admin's
    settlement path for that case."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop = await _seed_vacant_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_CASH", "payer_name": " Ravi Sharma ", "payer_mobile": "9876543210", "note": "Collected from owner at the gate"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "PAID"
    assert body["manually_settled_by"] == str(admin_id)
    assert body["manually_settled_at"] is not None
    assert body["manual_settlement_method"] == "MANUAL_CASH"
    assert body["manual_settlement_note"] == "Collected from owner at the gate"
    assert body["manual_settlement_payer_name"] == "Ravi Sharma"
    assert body["manual_settlement_payer_mobile"] == "9876543210"
    assert body["manually_settled_by_name"]

    await db_session.refresh(due)
    assert due.status == MaintenanceDueStatus.PAID

    entry = (
        await db_session.execute(
            select(AccountEntry).where(AccountEntry.related_maintenance_due_id == due.id)
        )
    ).scalar_one()
    assert entry.source == EntrySource.VACANT_DUE_SETTLEMENT
    assert entry.entry_type == "INCOME"
    assert float(entry.amount) == 1500.0
    assert entry.description.startswith(prop.house_number) and "paid by Ravi Sharma" in entry.description

    # No Payment row was created — this never touches the Resident flow.
    payments = (
        await db_session.execute(select(Payment).where(Payment.maintenance_due_id == due.id))
    ).scalars().all()
    assert payments == []


async def test_manual_settlement_folds_in_accrued_penalty(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop = await _seed_vacant_property(db_session, society_id)
    due = await _seed_due(
        db_session, society_id, prop.id, amount=1000.0, due_date=date.today() - timedelta(days=4),
        penalty_enabled=True, penalty_per_day=25.0,
    )

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_CASH", "payer_name": "Owner Sharma"},
        headers=headers,
    )
    assert resp.status_code == 200

    entry = (
        await db_session.execute(
            select(AccountEntry).where(AccountEntry.related_maintenance_due_id == due.id)
        )
    ).scalar_one()
    assert float(entry.amount) == 1100.0  # 1000 base + 4 * 25 penalty

    # Dues page shows what was collected, not ₹1000 with a ₹0 penalty.
    assert resp.json()["penalty_amount"] == 100.0
    assert resp.json()["total_amount"] == 1100.0
    listed = (await client.get("/api/v1/payments/maintenance-dues", headers=headers)).json()
    row = next(d for d in listed if d["id"] == str(due.id))
    assert (row["status"], row["penalty_amount"], row["total_amount"]) == ("PAID", 100.0, 1100.0)


async def test_manual_settlement_rejected_when_property_has_active_resident(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, _resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_CASH", "payer_name": "Owner Sharma"},
        headers=headers,
    )
    assert resp.status_code == 409


async def test_manual_settlement_rejected_when_due_already_paid(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop = await _seed_vacant_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_CASH", "payer_name": "Owner Sharma"},
        headers=headers,
    )
    assert resp.status_code == 200

    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_CASH", "payer_name": "Owner Sharma"},
        headers=headers,
    )
    assert resp.status_code == 409


async def test_manual_settlement_rejects_non_manual_payment_method(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop = await _seed_vacant_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MOCK_ONLINE", "payer_name": "Owner Sharma"},
        headers=headers,
    )
    assert resp.status_code == 400


@pytest.mark.parametrize("role", [Role.SUB_ADMIN, Role.MANAGER, Role.RESIDENT, Role.SECURITY_GUARD])
async def test_manual_settlement_is_admin_only(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, role
):
    society_id = two_societies_with_admins["a"]["society_id"]
    prop = await _seed_vacant_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    user = User(society_id=society_id, full_name=f"{role.value} User", mobile=f"9{uuid.uuid4().hex[:9]}", status=UserStatus.ACTIVE)
    db_session.add(user)
    await db_session.flush()
    db_session.add(UserRole(user_id=user.id, role=role, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()

    headers = auth_headers(user.id, society_id, role, [role])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_CASH", "payer_name": "Owner Sharma"},
        headers=headers,
    )
    assert resp.status_code == 403


async def test_manual_settlement_is_society_scoped(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_a = two_societies_with_admins["a"]["society_id"]
    society_b = two_societies_with_admins["b"]["society_id"]
    admin_b = two_societies_with_admins["b"]["admin_id"]
    prop = await _seed_vacant_property(db_session, society_a)
    due = await _seed_due(db_session, society_a, prop.id, amount=1500.0)

    headers = auth_headers(admin_b, society_b, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_CASH", "payer_name": "Owner Sharma"},
        headers=headers,
    )
    assert resp.status_code == 404


async def test_manual_settlement_is_rate_limited(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    loc = SocietyLocation(society_id=society_id, name="Wing RL", location_type=LocationType.WING)
    db_session.add(loc)
    await db_session.commit()
    await db_session.refresh(loc)

    statuses = []
    for i in range(21):
        prop = await _seed_vacant_property(db_session, society_id, house_number=f"RL-{i}", location_id=loc.id)
        due = await _seed_due(db_session, society_id, prop.id, amount=100.0)
        resp = await client.post(
            f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
            json={"payment_method": "MANUAL_CASH", "payer_name": "Owner Sharma"},
            headers=headers,
        )
        statuses.append(resp.status_code)

    assert statuses.count(200) == 20
    assert statuses[-1] == 429


@pytest.mark.parametrize("body", [
    {"payment_method": "MANUAL_CASH"},
    {"payment_method": "MANUAL_CASH", "payer_name": "   "},
    {"payment_method": "MANUAL_CASH", "payer_name": "Ravi", "payer_mobile": "12345"},
])
async def test_manual_settlement_requires_who_paid(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins, body
):
    """User-requested: the name of whoever handed over the money is
    required (mobile optional, but a real 10-digit number if given)."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop = await _seed_vacant_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)

    headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually", json=body, headers=headers,
    )
    assert resp.status_code == 422
    await db_session.refresh(due)
    assert due.status != MaintenanceDueStatus.PAID


async def test_manual_settlement_payer_hidden_from_manager(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Admin sees who paid and who recorded it; Manager's dues view is
    property-level only, so the payer's name/mobile/note are blanked."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop = await _seed_vacant_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/maintenance-dues/{due.id}/mark-paid-manually",
        json={"payment_method": "MANUAL_UPI", "payer_name": "Ravi Sharma", "payer_mobile": "9876543210", "note": "UPI ref 42"},
        headers=admin_headers,
    )
    assert resp.status_code == 200

    listed = (await client.get("/api/v1/payments/maintenance-dues", headers=admin_headers)).json()
    row = next(d for d in listed if d["id"] == str(due.id))
    assert row["manual_settlement_payer_name"] == "Ravi Sharma"
    assert row["manually_settled_by_name"]

    manager = User(society_id=society_id, full_name="Mgr", mobile=f"9{uuid.uuid4().hex[:9]}", status=UserStatus.ACTIVE)
    db_session.add(manager)
    await db_session.flush()
    db_session.add(UserRole(user_id=manager.id, role=Role.MANAGER, assigned_at=datetime.now(timezone.utc)))
    await db_session.commit()
    mgr_headers = auth_headers(manager.id, society_id, Role.MANAGER, [Role.MANAGER])
    rows = (await client.get(f"/api/v1/payments/maintenance-dues/by-property/{prop.id}", headers=mgr_headers)).json()
    row = next(d for d in rows if d["id"] == str(due.id))
    assert row["status"] == "PAID"
    assert row["manual_settlement_payer_name"] is None
    assert row["manual_settlement_payer_mobile"] is None
    assert row["manual_settlement_note"] is None
    assert row["manually_settled_by_name"] is None


async def test_due_shows_payment_waiting_for_approval(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """User-requested: after a Resident paid, the bill still looked unpaid
    with another Pay button. has_pending_payment drives "Waiting for
    approval" on their screen until the payment is approved."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    url = f"/api/v1/payments/maintenance-dues/by-property/{prop.id}"

    row = next(d for d in (await client.get(url, headers=headers)).json() if d["id"] == str(due.id))
    assert row["has_pending_payment"] is False

    resp = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due.id), "payment_method": "MANUAL_CASH", "idempotency_key": str(uuid.uuid4()),
            "proof_type": "CASH_RECEIPT", "proof_file_url": "payment-proofs/x.png",
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    row = next(d for d in (await client.get(url, headers=headers)).json() if d["id"] == str(due.id))
    assert (row["status"], row["has_pending_payment"]) == ("PENDING", True)

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    assert (await client.post(f"/api/v1/payments/{resp.json()['id']}/approve", headers=admin_headers)).status_code == 200
    row = next(d for d in (await client.get(url, headers=headers)).json() if d["id"] == str(due.id))
    assert (row["status"], row["has_pending_payment"]) == ("PAID", False)


async def _submit_manual_payment(client: AsyncClient, due_id, headers) -> str:
    resp = await client.post(
        "/api/v1/payments",
        json={
            "maintenance_due_id": str(due_id), "payment_method": "MANUAL_CASH", "idempotency_key": str(uuid.uuid4()),
            "proof_type": "CASH_RECEIPT", "proof_file_url": "payment-proofs/x.png",
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


async def _resident_notes(client: AsyncClient, headers) -> list[dict]:
    resp = await client.get("/api/v1/notifications/mine", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


async def test_resident_is_notified_when_payment_is_approved(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """Business test finding (user-requested): approving a payment used to
    tell the Resident nothing."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=1500.0)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    payment_id = await _submit_manual_payment(client, due.id, headers)
    assert await _resident_notes(client, headers) == []

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    assert (await client.post(f"/api/v1/payments/{payment_id}/approve", headers=admin_headers)).status_code == 200

    notes = await _resident_notes(client, headers)
    assert [n["type"] for n in notes] == ["PAYMENT_APPROVED"]
    assert notes[0]["related_due_id"] == str(due.id)
    assert "₹1,500" in notes[0]["message"] and "approved" in notes[0]["message"]
    assert date.today().strftime("%b %Y") in notes[0]["message"]


async def test_resident_is_notified_with_reason_when_payment_is_rejected(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id, amount=2500.0)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    payment_id = await _submit_manual_payment(client, due.id, headers)

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    resp = await client.post(
        f"/api/v1/payments/{payment_id}/reject", json={"rejection_reason": "Receipt unclear"}, headers=admin_headers
    )
    assert resp.status_code == 200, resp.text

    notes = await _resident_notes(client, headers)
    assert [n["type"] for n in notes] == ["PAYMENT_REJECTED"]
    assert "Receipt unclear" in notes[0]["message"] and "₹2,500" in notes[0]["message"]
    assert notes[0]["related_due_id"] == str(due.id)


async def test_failed_payment_decision_sends_no_notification(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """A refused decision (already decided, or another society's Admin)
    must not leave a stray notification behind."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    other = two_societies_with_admins["b"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(db_session, society_id, prop.id)
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    payment_id = await _submit_manual_payment(client, due.id, headers)

    other_headers = auth_headers(other["admin_id"], other["society_id"], Role.ADMIN, [Role.ADMIN])
    assert (await client.post(f"/api/v1/payments/{payment_id}/approve", headers=other_headers)).status_code == 404
    assert await _resident_notes(client, headers) == []

    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])
    assert (await client.post(f"/api/v1/payments/{payment_id}/approve", headers=admin_headers)).status_code == 200
    again = await client.post(
        f"/api/v1/payments/{payment_id}/reject", json={"rejection_reason": "late"}, headers=admin_headers
    )
    assert again.status_code == 409
    assert [n["type"] for n in await _resident_notes(client, headers)] == ["PAYMENT_APPROVED"]


async def test_correction_moves_wallet_by_points_not_penalty(
    client: AsyncClient, db_session: AsyncSession, two_societies_with_admins
):
    """A paid bill of 2000 + 300 penalty earned 2000 points. Correcting the
    payment to 2200 (bill part now 1900) takes 100 points back and posts a
    -100 ledger adjustment; correcting below the penalty leaves 0 points,
    never negative."""
    society_id = two_societies_with_admins["a"]["society_id"]
    admin_id = two_societies_with_admins["a"]["admin_id"]
    prop, resident = await _seed_resident_with_property(db_session, society_id)
    due = await _seed_due(
        db_session, society_id, prop.id, amount=2000.0, due_date=date.today() - timedelta(days=3),
        penalty_enabled=True, penalty_per_day=100.0,
    )
    headers = auth_headers(resident.id, society_id, Role.RESIDENT, [Role.RESIDENT])
    resp = await client.post(
        "/api/v1/payments",
        json={"maintenance_due_id": str(due.id), "payment_method": "MOCK_ONLINE", "idempotency_key": str(uuid.uuid4())},
        headers=headers,
    )
    payment_id = resp.json()["id"]
    admin_headers = auth_headers(admin_id, society_id, Role.ADMIN, [Role.ADMIN])

    async def balance() -> float:
        resp = await client.get("/api/v1/payments/wallet/me", headers=headers)
        return float(resp.json()["balance"])

    assert await balance() == 2000.0
    resp = await client.post(
        f"/api/v1/payments/{payment_id}/correct", json={"new_amount": 2200, "reason": "Paid less in cash"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["difference"] == -100.0
    assert await balance() == 1900.0

    resp = await client.post(
        f"/api/v1/payments/{payment_id}/correct", json={"new_amount": 250, "reason": "Only the fine was paid"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert await balance() == 0.0
