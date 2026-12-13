"""Maintenance due service — Section 13.2, plus the opt-in late-payment
penalty extension (see MaintenanceDue's penalty_* columns)."""
import uuid
from datetime import date, datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.rate_limit import enforce_rate_limit
from app.models.accounts import AccountEntry
from app.models.enums import (
    EntrySource,
    MaintenanceDueStatus,
    PaymentMethod,
    PaymentStatus,
)
from app.models.identity import Property, PropertyResident, User
from app.models.payments import MaintenanceDue, Payment
from app.schemas.payment import MaintenanceDueByLocationOut, MaintenanceDueOut
from app.services import ledger_service

_MANUAL_SETTLEMENT_MAX_PER_HOUR = 20
_MANUAL_SETTLEMENT_RATE_WINDOW_SECONDS = 3600


def _first_of_month(d: date) -> date:
    return d.replace(day=1)


async def generate_monthly_bills(
    db: AsyncSession,
    society_id: uuid.UUID,
    occupied_amount: float,
    vacant_amount: float,
    billing_month: date,
    due_date: date,
    penalty_enabled: bool = False,
    penalty_per_day: float | None = None,
) -> list[MaintenanceDue]:
    """Admin enters TWO amounts + month -> system creates ONE bill per
    property, society-wide (Section 13.2, resolved: 1 bill per property,
    not per resident-relationship) — occupied_amount for a property with
    at least one active Owner/Tenant link, vacant_amount for everything
    else (a society routinely has some empty flats/houses, which
    typically carry a lower or zero maintenance rate).

    due_date is Admin-set, independent of billing_month. penalty_enabled
    is opt-in (defaults off); when set, penalty_per_day must be a
    positive amount — this is the ONLY combination allowed, since a
    penalty with no rate (or a rate with the feature off) is meaningless.

    Concurrency fix (audit round-8 item 9): uses a single `INSERT ... ON
    CONFLICT (society_id, property_id, billing_month) DO NOTHING` statement
    instead of read-then-insert. Two Admins clicking "generate" at the same
    moment (or a retried/duplicate request) no longer risk an IntegrityError
    aborting the whole batch — each request idempotently inserts only the
    rows that don't exist yet, atomically, in one round-trip."""
    if penalty_enabled:
        if penalty_per_day is None or penalty_per_day <= 0:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "penalty_per_day must be a positive amount when the penalty is enabled"
            )
    else:
        penalty_per_day = None

    month = _first_of_month(billing_month)

    properties = (
        await db.execute(
            select(Property).where(
                Property.society_id == society_id,
                Property.status == "ACTIVE",
                Property.merged_into_id.is_(None),  # billed through the house it's merged into
            )
        )
    ).scalars().all()
    if not properties:
        return []

    occupied_property_ids = set(
        (
            await db.execute(
                select(PropertyResident.property_id).where(
                    PropertyResident.society_id == society_id, PropertyResident.is_active.is_(True)
                ).distinct()
            )
        ).scalars().all()
    )

    now = datetime.now(timezone.utc)
    rows = [
        {
            "id": uuid.uuid4(),
            "society_id": society_id,
            "property_id": prop.id,
            "amount": occupied_amount if prop.id in occupied_property_ids else vacant_amount,
            "due_date": due_date,
            "status": MaintenanceDueStatus.PENDING.value,
            "billing_month": month,
            "generated_at": now,
            "updated_at": now,
            "penalty_enabled": penalty_enabled,
            "penalty_per_day": penalty_per_day,
        }
        for prop in properties
    ]

    stmt = pg_insert(MaintenanceDue).values(rows)
    stmt = stmt.on_conflict_do_nothing(
        index_elements=["society_id", "property_id", "billing_month"]
    ).returning(MaintenanceDue)
    result = await db.execute(stmt)
    created = result.scalars().all()
    await db.commit()
    return list(created)


async def list_dues_for_property(
    db: AsyncSession, society_id: uuid.UUID, property_id: uuid.UUID
) -> list[MaintenanceDue]:
    return (
        await db.execute(
            select(MaintenanceDue).where(
                MaintenanceDue.society_id == society_id, MaintenanceDue.property_id == property_id
            )
        )
    ).scalars().all()


async def list_dues_for_society(db: AsyncSession, society_id: uuid.UUID) -> list[MaintenanceDue]:
    return (
        await db.execute(select(MaintenanceDue).where(MaintenanceDue.society_id == society_id))
    ).scalars().all()


async def list_outstanding_dues_by_location(
    db: AsyncSession, society_id: uuid.UUID, location_id: uuid.UUID
) -> list[MaintenanceDueByLocationOut]:
    """Every still-PENDING due for a Wing/Row's properties, one query
    instead of a Manager opening each property one at a time — the
    house_number is joined in since a Manager only sees property_id
    otherwise, and there's no per-property picker here to already know
    which flat a bare UUID belongs to."""
    rows = (
        await db.execute(
            select(MaintenanceDue, Property.house_number)
            .join(Property, Property.id == MaintenanceDue.property_id)
            .where(
                Property.society_id == society_id,
                Property.location_id == location_id,
                MaintenanceDue.status == MaintenanceDueStatus.PENDING,
            )
            .order_by(MaintenanceDue.due_date)
        )
    ).all()
    result = []
    for due, house_number in rows:
        penalty = compute_penalty(due)
        result.append(
            MaintenanceDueByLocationOut(
                id=due.id, property_id=due.property_id, property_house_number=house_number,
                billing_month=due.billing_month, amount=float(due.amount), due_date=due.due_date,
                status=due.status, penalty_amount=penalty, total_amount=float(due.amount) + penalty,
            )
        )
    return result


async def _get_due_or_404(db: AsyncSession, society_id: uuid.UUID, due_id: uuid.UUID) -> MaintenanceDue:
    due = (
        await db.execute(
            select(MaintenanceDue).where(MaintenanceDue.id == due_id, MaintenanceDue.society_id == society_id)
        )
    ).scalar_one_or_none()
    if due is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Maintenance due not found in this society")
    return due


def compute_penalty(due: MaintenanceDue, as_of: date | None = None) -> float:
    """Late-payment penalty accrued so far — computed fresh on every
    read, never stored as a running total (this app has no in-app
    scheduler to accumulate one against, same reasoning as
    upload_service's orphan-proof cleanup being a standalone cron
    instead of a background job here). Always 0 once the due is no
    longer PENDING (a fixed amount was already folded into the paying
    Payment.penalty_amount at submission time), if penalty isn't enabled
    for this due, or if an Admin has waived it."""
    if not due.penalty_enabled or due.penalty_waived or due.penalty_per_day is None:
        return 0.0
    if due.status != MaintenanceDueStatus.PENDING:
        return 0.0
    today = as_of or clock.today_ist()
    days_overdue = (today - due.due_date).days
    if days_overdue <= 0:
        return 0.0
    return round(float(due.penalty_per_day) * days_overdue, 2)


def due_out(due: MaintenanceDue) -> MaintenanceDueOut:
    penalty = compute_penalty(due)
    return MaintenanceDueOut(
        id=due.id, society_id=due.society_id, property_id=due.property_id, amount=float(due.amount),
        due_date=due.due_date, status=due.status, billing_month=due.billing_month, generated_at=due.generated_at,
        penalty_enabled=due.penalty_enabled,
        penalty_per_day=float(due.penalty_per_day) if due.penalty_per_day is not None else None,
        penalty_waived=due.penalty_waived, penalty_waived_at=due.penalty_waived_at,
        penalty_waived_by=due.penalty_waived_by, penalty_amount=penalty, total_amount=float(due.amount) + penalty,
        manually_settled_at=due.manually_settled_at, manually_settled_by=due.manually_settled_by,
        manual_settlement_method=due.manual_settlement_method, manual_settlement_note=due.manual_settlement_note,
        manual_settlement_payer_name=due.manual_settlement_payer_name,
        manual_settlement_payer_mobile=due.manual_settlement_payer_mobile,
    )


async def paid_penalties(db: AsyncSession, dues: list[MaintenanceDue]) -> dict[uuid.UUID, float]:
    """Penalty actually collected on PAID dues. compute_penalty returns 0
    once a due isn't PENDING (the amount was fixed when it was paid), so
    without this a paid late bill showed e.g. ₹500 when ₹530 was
    collected. Read from where that fixed amount already lives: the PAID
    Payment's penalty_amount, or — for a vacant house Admin settled by
    hand — its VACANT_DUE_SETTLEMENT ledger entry minus the bill amount
    (system entries can't be edited, only MANUAL ones)."""
    paid = {d.id: d for d in dues if d.status == MaintenanceDueStatus.PAID}
    if not paid:
        return {}
    penalties: dict[uuid.UUID, float] = {}
    payment_rows = await db.execute(
        select(Payment.maintenance_due_id, Payment.penalty_amount).where(
            Payment.maintenance_due_id.in_(paid.keys()), Payment.status == PaymentStatus.PAID
        )
    )
    for due_id, penalty in payment_rows.all():
        penalties[due_id] = float(penalty or 0)
    manual_ids = [due_id for due_id, d in paid.items() if d.manually_settled_at and due_id not in penalties]
    if manual_ids:
        entry_rows = await db.execute(
            select(AccountEntry.related_maintenance_due_id, AccountEntry.amount).where(
                AccountEntry.related_maintenance_due_id.in_(manual_ids),
                AccountEntry.source == EntrySource.VACANT_DUE_SETTLEMENT,
            )
        )
        for due_id, collected in entry_rows.all():
            penalties[due_id] = max(0.0, round(float(collected) - float(paid[due_id].amount), 2))
    return penalties


async def dues_out(db: AsyncSession, dues: list[MaintenanceDue], *, show_payer: bool) -> list[MaintenanceDueOut]:
    """due_out for a list, plus the name of the Admin who recorded a
    manual settlement. show_payer=False (Manager, Resident) blanks who
    paid, their mobile and the note — Manager's finance view is
    property-level only (no names), same rule as MaintenanceDueByLocationOut."""
    collected_penalties = await paid_penalties(db, dues)
    pending_ids = {d.id for d in dues if d.status == MaintenanceDueStatus.PENDING}
    awaiting: set[uuid.UUID] = set()
    if pending_ids:
        awaiting = set(
            (
                await db.execute(
                    select(Payment.maintenance_due_id).where(
                        Payment.maintenance_due_id.in_(pending_ids), Payment.status == PaymentStatus.PENDING_APPROVAL
                    )
                )
            ).scalars().all()
        )
    settled_by_ids = {d.manually_settled_by for d in dues if d.manually_settled_by}
    names: dict[uuid.UUID, str] = {}
    if show_payer and settled_by_ids:
        names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(settled_by_ids)))).all())
    outs = []
    for due in dues:
        out = due_out(due)
        out.has_pending_payment = due.id in awaiting
        if due.id in collected_penalties:
            out.penalty_amount = collected_penalties[due.id]
            out.total_amount = float(due.amount) + out.penalty_amount
        if show_payer:
            out.manually_settled_by_name = names.get(due.manually_settled_by) if due.manually_settled_by else None
        else:
            out.manual_settlement_payer_name = None
            out.manual_settlement_payer_mobile = None
            out.manual_settlement_note = None
        outs.append(out)
    return outs


async def waive_penalty(db: AsyncSession, society_id: uuid.UUID, due_id: uuid.UUID, waived_by: uuid.UUID) -> MaintenanceDue:
    """Admin forgives an already-enabled penalty for this specific due —
    idempotent (waiving an already-waived due is a no-op, not an error)."""
    due = await _get_due_or_404(db, society_id, due_id)
    if not due.penalty_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Penalty isn't enabled for this due")
    # A paid bill's penalty was already collected (and is now shown on
    # the Dues page) — waiving it afterwards would only mislabel it.
    if due.status != MaintenanceDueStatus.PENDING:
        raise HTTPException(status.HTTP_409_CONFLICT, "This bill is already paid — its penalty can't be waived now")
    if not due.penalty_waived:
        due.penalty_waived = True
        due.penalty_waived_at = datetime.now(timezone.utc)
        due.penalty_waived_by = waived_by
        await db.commit()
        await db.refresh(due)
    return due


async def mark_due_paid_manually(
    db: AsyncSession, society_id: uuid.UUID, due_id: uuid.UUID, settled_by: uuid.UUID,
    payment_method: PaymentMethod, note: str | None, payer_name: str, payer_mobile: str | None = None,
) -> MaintenanceDue:
    """User-requested: a vacant property (zero active Residents) has
    nobody who can submit a Payment for its due — payment_service.
    submission.submit_payment requires the submitter to be an actively-
    linked Resident of that exact property, which a vacant property can
    never have. This is Admin's settlement path for exactly that case:
    the (non-resident) owner paid in person, recorded here instead of
    through a Payment row (deliberately not Payment — that model's
    resident_id is NOT NULL and underpins wallet-credit and payment-
    proof access control for every real Resident payment; widening it
    isn't worth the ripple for this one-off case).

    Restricted to a property with zero active Residents — an occupied
    property's due still goes through the normal Resident payment +
    Admin/Sub-admin approval flow; this is not a shortcut around that."""
    if payment_method not in (PaymentMethod.MANUAL_CASH, PaymentMethod.MANUAL_UPI):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Only MANUAL_CASH or MANUAL_UPI are valid for a manual settlement"
        )

    # CLAUDE.md Section 6 rule 3 names "payments" as needing rate
    # limiting — same incr/expire/429 pattern as submit_payment, since
    # this is the vacant-property counterpart to a Resident's payment.
    await enforce_rate_limit(
        f"due_manual_settlement:rate:{settled_by}",
        _MANUAL_SETTLEMENT_MAX_PER_HOUR, _MANUAL_SETTLEMENT_RATE_WINDOW_SECONDS,
        "Too many manual settlements — try again in an hour",
    )

    due = (
        await db.execute(
            select(MaintenanceDue)
            .where(MaintenanceDue.id == due_id, MaintenanceDue.society_id == society_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if due is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Maintenance due not found in this society")
    if due.status == MaintenanceDueStatus.PAID:
        raise HTTPException(status.HTTP_409_CONFLICT, "This due is already paid")

    has_active_resident = (
        await db.execute(
            select(PropertyResident.id).where(
                PropertyResident.property_id == due.property_id, PropertyResident.is_active.is_(True)
            ).limit(1)
        )
    ).scalar_one_or_none() is not None
    if has_active_resident:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This property has an active Resident — settle this due through the normal payment flow instead",
        )

    # Folded in now, same as submission.py folding penalty into the
    # paying Payment.amount at submission time — the ledger entry should
    # reflect what was actually collected, including any accrued penalty.
    total_amount = float(due.amount) + compute_penalty(due)

    due.status = MaintenanceDueStatus.PAID
    due.manually_settled_at = datetime.now(timezone.utc)
    due.manually_settled_by = settled_by
    due.manual_settlement_method = payment_method
    due.manual_settlement_note = note
    due.manual_settlement_payer_name = payer_name
    due.manual_settlement_payer_mobile = payer_mobile

    house_number = (
        await db.execute(select(Property.house_number).where(Property.id == due.property_id))
    ).scalar_one()
    await ledger_service.post_vacant_due_settlement(
        db, society_id, due.id, total_amount, created_by=settled_by,
        description=f"{house_number} · {due.billing_month:%b %Y} · paid by {payer_name}",
    )

    await db.commit()
    await db.refresh(due)
    return due
