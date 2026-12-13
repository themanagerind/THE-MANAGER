"""Society-wide financial reports for Residents (user-requested), and the
Admin's On/Off switches for them.

The Admin always sees every report. A Resident sees one only while the
Admin has it switched on — enforced here (require_visible), not just by
hiding it in the UI.
"""
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.models.accounts import AccountEntry, ResidentReportSettings
from app.models.enums import EntryType, MaintenanceDueStatus, Role
from app.models.governance import ExpenseBill
from app.models.identity import Property, PropertyResident, SocietyLocation, User
from app.models.payments import MaintenanceDue
from app.schemas.report import (
    IncomeBalanceOut,
    MonthEntriesOut,
    OutstandingHouseOut,
    OutstandingReportOut,
    ResidentReportSettingsIn,
    ResidentReportSettingsOut,
    SocietyEntryOut,
)
from app.services.maintenance_service import compute_penalty

REPORT_KEYS = (
    "show_maintenance_summary",
    "show_outstanding",
    "show_expenses",
    "show_income_balance",
    "show_manager_performance",
)


# --- Admin's switches ------------------------------------------------------


async def get_settings(db: AsyncSession, society_id: uuid.UUID) -> ResidentReportSettingsOut:
    row = await db.get(ResidentReportSettings, society_id)
    if row is None:  # never saved: every report visible
        return ResidentReportSettingsOut(**{key: True for key in REPORT_KEYS})
    return ResidentReportSettingsOut(**{key: getattr(row, key) for key in REPORT_KEYS}, updated_at=row.updated_at)


async def update_settings(
    db: AsyncSession, society_id: uuid.UUID, admin_id: uuid.UUID, body: ResidentReportSettingsIn
) -> ResidentReportSettingsOut:
    row = await db.get(ResidentReportSettings, society_id)
    if row is None:
        row = ResidentReportSettings(society_id=society_id)
        db.add(row)
    for key in REPORT_KEYS:
        setattr(row, key, getattr(body, key))
    row.updated_by = admin_id
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return await get_settings(db, society_id)


async def require_visible(db: AsyncSession, society_id: uuid.UUID, role: Role, key: str) -> None:
    """403 for a Resident when the Admin has switched this report off."""
    if role != Role.RESIDENT:
        return
    settings = await get_settings(db, society_id)
    if not getattr(settings, key):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your society's Admin has hidden this report")


# --- Reports ---------------------------------------------------------------


async def outstanding_report(db: AsyncSession, society_id: uuid.UUID) -> OutstandingReportOut:
    """Every house with unpaid maintenance, grouped per house, biggest
    amount first. Pending amount = unpaid dues + penalty accrued so far on
    the overdue ones (same penalty rule as everywhere else)."""
    today = clock.today_ist()
    dues = (
        await db.execute(
            select(MaintenanceDue).where(
                MaintenanceDue.society_id == society_id, MaintenanceDue.status == MaintenanceDueStatus.PENDING
            )
        )
    ).scalars().all()
    if not dues:
        return OutstandingReportOut(houses=[], houses_count=0, total_pending_amount=0.0)

    per_house: dict[uuid.UUID, list[MaintenanceDue]] = defaultdict(list)
    for due in dues:
        per_house[due.property_id].append(due)

    places = {
        pid: (house_number, location_name, location_type)
        for pid, house_number, location_name, location_type in (
            await db.execute(
                select(Property.id, Property.house_number, SocietyLocation.name, SocietyLocation.location_type)
                .outerjoin(SocietyLocation, SocietyLocation.id == Property.location_id)
                .where(Property.id.in_(per_house.keys()))
            )
        ).all()
    }
    names: dict[uuid.UUID, list[str]] = defaultdict(list)
    for pid, full_name in (
        await db.execute(
            select(PropertyResident.property_id, User.full_name)
            .join(User, User.id == PropertyResident.resident_id)
            .where(PropertyResident.property_id.in_(per_house.keys()), PropertyResident.is_active.is_(True))
            .order_by(User.full_name)
        )
    ).all():
        names[pid].append(full_name)

    houses = []
    for pid, house_dues in per_house.items():
        house_number, location_name, location_type = places.get(pid, ("—", None, None))
        amount = sum(
            float(d.amount) + (compute_penalty(d, today) if d.due_date < today else 0.0) for d in house_dues
        )
        houses.append(
            OutstandingHouseOut(
                property_id=pid, house_number=house_number, location_name=location_name,
                location_type=location_type, resident_names=names.get(pid, []),
                pending_months=len(house_dues), pending_amount=round(amount, 2),
                oldest_billing_month=min(d.billing_month for d in house_dues),
            )
        )
    houses.sort(key=lambda h: (-h.pending_amount, h.house_number))
    return OutstandingReportOut(
        houses=houses, houses_count=len(houses),
        total_pending_amount=round(sum(h.pending_amount for h in houses), 2),
    )


def parse_month(month: str | None) -> tuple[int, int]:
    """'YYYY-MM' (already pattern-checked by the route) or the current month."""
    if month is None:
        today = clock.today_ist()
        return today.year, today.month
    year, mon = month.split("-")
    return int(year), int(mon)


async def _month_entries(
    db: AsyncSession, society_id: uuid.UUID, entry_type: EntryType, year: int, month: int
) -> list[SocietyEntryOut]:
    rows = (
        await db.execute(
            select(AccountEntry, ExpenseBill.bill_image_key)
            .outerjoin(ExpenseBill, ExpenseBill.id == AccountEntry.related_expense_bill_id)
            .where(
                AccountEntry.society_id == society_id,
                AccountEntry.entry_type == entry_type,
                extract("year", AccountEntry.entry_date) == year,
                extract("month", AccountEntry.entry_date) == month,
            )
            .order_by(AccountEntry.entry_date.desc(), AccountEntry.created_at.desc())
        )
    ).all()
    return [
        SocietyEntryOut(
            id=e.id, entry_type=e.entry_type, source=e.source, title=e.title, description=e.description,
            amount=float(e.amount), entry_date=e.entry_date, has_bill_file=bill_key is not None,
        )
        for e, bill_key in rows
    ]


async def expenses_report(db: AsyncSession, society_id: uuid.UUID, month: str | None) -> MonthEntriesOut:
    year, mon = parse_month(month)
    entries = await _month_entries(db, society_id, EntryType.EXPENSE, year, mon)
    return MonthEntriesOut(
        month=f"{year:04d}-{mon:02d}", entries=entries, total=round(sum(e.amount for e in entries), 2)
    )


async def income_balance_report(db: AsyncSession, society_id: uuid.UUID, month: str | None) -> IncomeBalanceOut:
    year, mon = parse_month(month)
    totals = dict(
        (
            await db.execute(
                select(AccountEntry.entry_type, func.coalesce(func.sum(AccountEntry.amount), 0))
                .where(AccountEntry.society_id == society_id)
                .group_by(AccountEntry.entry_type)
            )
        ).all()
    )
    total_income = float(totals.get(EntryType.INCOME, 0))
    total_expense = float(totals.get(EntryType.EXPENSE, 0))
    income_entries = await _month_entries(db, society_id, EntryType.INCOME, year, mon)
    month_expense = sum(e.amount for e in await _month_entries(db, society_id, EntryType.EXPENSE, year, mon))
    return IncomeBalanceOut(
        total_income=round(total_income, 2), total_expense=round(total_expense, 2),
        balance=round(total_income - total_expense, 2), month=f"{year:04d}-{mon:02d}",
        month_income=round(sum(e.amount for e in income_entries), 2), month_expense=round(month_expense, 2),
        income_entries=income_entries,
    )


async def expense_entry_bill_key(db: AsyncSession, society_id: uuid.UUID, entry_id: uuid.UUID) -> str:
    """Storage key of the bill photo/PDF behind one of this society's
    expense entries — 404 for anything else."""
    key = (
        await db.execute(
            select(ExpenseBill.bill_image_key)
            .join(AccountEntry, AccountEntry.related_expense_bill_id == ExpenseBill.id)
            .where(
                AccountEntry.id == entry_id,
                AccountEntry.society_id == society_id,
                AccountEntry.entry_type == EntryType.EXPENSE,
            )
        )
    ).scalar_one_or_none()
    if key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No bill attached to this expense")
    return key
