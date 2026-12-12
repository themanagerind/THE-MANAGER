"""Reports — Admin/Sub-admin/Resident dashboards (v1.5 addition).

Three read-only views, scoped per role: a Monthly Maintenance summary,
a Manager task-completion + complaint-resolution performance scorecard
(feeding the rating a Resident or Sub-admin can give — see
complaint_service.rate_complaint), and a list of resolved complaints
the caller is allowed to rate (their own, for a Resident; their scope
plus their own, for a Sub-admin). More report types get added here as
they come up — this module is meant to be the one place they all live.
"""
import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.models.enums import ComplaintStatus, EntrySource, EntryType, LocationType


class MaintenanceSummaryOut(BaseModel):
    properties_count: int
    total_billed: float
    # Includes late-payment penalties actually collected (user-requested);
    # penalty_collected says how much of it was penalty, for the note
    # shown under "Collected". collection_rate_percent stays on bill
    # amounts only, so it can't go past 100%.
    total_collected: float
    penalty_collected: float = 0.0
    total_pending: float
    overdue_count: int
    total_overdue_amount: float
    collection_rate_percent: float


class ManagerPerformanceOut(BaseModel):
    manager_id: uuid.UUID
    manager_name: str
    tasks_total: int
    tasks_completed: int
    complaints_assigned: int
    complaints_resolved: int
    average_rating: float | None
    ratings_count: int


class ComplaintForRatingOut(BaseModel):
    complaint_id: uuid.UUID
    title: str
    category: str
    status: ComplaintStatus
    created_at: datetime
    resident_id: uuid.UUID
    resident_name: str
    resolved_manager_id: uuid.UUID | None
    resolved_manager_name: str | None
    rating: int | None
    rated_at: datetime | None


class SocietyPeopleOverviewOut(BaseModel):
    """Platform Owner's per-society headcount (v1.8) — a society has
    exactly one active Admin (DB-enforced, Section 8), so admin_name/
    admin_mobile is a single identity, not a count."""

    admin_name: str | None
    admin_mobile: str | None
    sub_admin_count: int
    manager_count: int
    security_guard_count: int
    resident_count: int


# --- Society-wide reports a Resident can see (user-requested) ---------------
# The society's Admin decides which of these Residents see
# (ResidentReportSettings); the Admin always sees all of them.


class ResidentReportSettingsIn(BaseModel):
    show_maintenance_summary: bool
    show_outstanding: bool
    show_expenses: bool
    show_income_balance: bool
    show_manager_performance: bool


class ResidentReportSettingsOut(ResidentReportSettingsIn):
    updated_at: datetime | None = None


class OutstandingHouseOut(BaseModel):
    """One house with unpaid maintenance — the house, its Wing/Row, who
    lives there (owner-approved: names are shown to the society's
    Residents when the Admin turns this report on), and how much is due."""

    property_id: uuid.UUID
    house_number: str
    location_name: str | None
    location_type: LocationType | None
    resident_names: list[str]
    pending_months: int
    # Unpaid dues plus any penalty accrued on the overdue ones, as of today.
    pending_amount: float
    oldest_billing_month: date


class OutstandingReportOut(BaseModel):
    houses: list[OutstandingHouseOut]
    houses_count: int
    total_pending_amount: float


class SocietyEntryOut(BaseModel):
    """One income or expense line from the society's accounts."""

    id: uuid.UUID
    entry_type: EntryType
    source: EntrySource
    title: str
    description: str | None
    amount: float
    entry_date: date
    # An expense that came from an approved bill with a photo/PDF attached.
    has_bill_file: bool


class MonthEntriesOut(BaseModel):
    month: str  # YYYY-MM
    entries: list[SocietyEntryOut]
    total: float


class IncomeBalanceOut(BaseModel):
    # All-time running totals (same as the Admin's Accounts page).
    total_income: float
    total_expense: float
    balance: float
    # The chosen month.
    month: str
    month_income: float
    month_expense: float
    income_entries: list[SocietyEntryOut]

