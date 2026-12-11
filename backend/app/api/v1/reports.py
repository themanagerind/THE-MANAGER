"""Reports endpoints — Admin/Sub-admin/Resident dashboards (v1.5),
plus Platform Owner's per-society drill-down (v1.8)."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.rate_limit import enforce_rate_limit
from app.core.security import CurrentUser, require_role
from app.models.enums import Role
from app.schemas.account_entry import BalanceSummaryOut
from app.schemas.pagination import Page, Pagination, pagination_params
from app.schemas.report import (
    ComplaintForRatingOut,
    IncomeBalanceOut,
    MaintenanceSummaryOut,
    ManagerPerformanceOut,
    MonthEntriesOut,
    OutstandingReportOut,
    ResidentReportSettingsIn,
    ResidentReportSettingsOut,
    SocietyPeopleOverviewOut,
)
from app.schemas.wallet import ResidentWalletBalanceOut, WalletSummaryOut
from app.services import (
    account_entry_service,
    report_pdf_service,
    report_service,
    society_report_service,
    upload_service,
    wallet_service,
)

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/maintenance-summary", response_model=MaintenanceSummaryOut)
async def maintenance_summary(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.RESIDENT))],
) -> MaintenanceSummaryOut:
    return await report_service.maintenance_summary(db, current.society_id, current.active_role, current.user_id)


@router.get("/manager-performance", response_model=list[ManagerPerformanceOut])
async def manager_performance(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.SUB_ADMIN, Role.RESIDENT))],
) -> list[ManagerPerformanceOut]:
    await society_report_service.require_visible(
        db, current.society_id, current.active_role, "show_manager_performance"
    )
    return await report_service.manager_performance(db, current.society_id)


# --- Society-wide reports for Residents, and the Admin's switches ----------
# (user-requested). The Admin always sees every report; a Resident only
# the ones the Admin has switched on (enforced in require_visible).

_MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


@router.get("/resident-visibility", response_model=ResidentReportSettingsOut)
async def get_resident_visibility(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.RESIDENT))],
) -> ResidentReportSettingsOut:
    """Which society-wide reports Residents can see — the Admin's switches,
    and what a Resident's Reports page shows."""
    return await society_report_service.get_settings(db, current.society_id)


@router.put("/resident-visibility", response_model=ResidentReportSettingsOut)
async def update_resident_visibility(
    body: ResidentReportSettingsIn,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> ResidentReportSettingsOut:
    return await society_report_service.update_settings(db, current.society_id, current.user_id, body)


@router.get("/society/maintenance-summary", response_model=MaintenanceSummaryOut)
async def society_maintenance_summary(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.RESIDENT))],
) -> MaintenanceSummaryOut:
    """Whole-society maintenance totals (a Resident's own /maintenance-summary
    covers only their own houses)."""
    await society_report_service.require_visible(
        db, current.society_id, current.active_role, "show_maintenance_summary"
    )
    return await report_service.platform_maintenance_summary(db, current.society_id)


@router.get("/society/outstanding", response_model=OutstandingReportOut)
async def society_outstanding(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.RESIDENT))],
) -> OutstandingReportOut:
    """Every house with unpaid maintenance: house, Wing/Row, residents'
    names, months and amount due."""
    await society_report_service.require_visible(db, current.society_id, current.active_role, "show_outstanding")
    return await society_report_service.outstanding_report(db, current.society_id)


@router.get("/society/expenses", response_model=MonthEntriesOut)
async def society_expenses(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.RESIDENT))],
    month: Annotated[str | None, Query(pattern=_MONTH_PATTERN)] = None,
) -> MonthEntriesOut:
    """Every expense in one month (default: this month), with its total."""
    await society_report_service.require_visible(db, current.society_id, current.active_role, "show_expenses")
    return await society_report_service.expenses_report(db, current.society_id, month)


@router.get("/society/expenses/{entry_id}/bill")
async def society_expense_bill(
    entry_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.RESIDENT))],
) -> FileResponse:
    """The bill photo/PDF behind one expense, if it came from a bill."""
    await society_report_service.require_visible(db, current.society_id, current.active_role, "show_expenses")
    key = await society_report_service.expense_entry_bill_key(db, current.society_id, entry_id)
    return FileResponse(upload_service.resolve_expense_bill_image_path(key))


_PDF_MAX_PER_HOUR = 30
_PDF_REPORT_PATTERN = "^(all|" + "|".join(report_pdf_service.PDF_REPORTS) + ")$"


@router.get("/society/export.pdf")
async def society_reports_pdf(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
    report: Annotated[str, Query(pattern=_PDF_REPORT_PATTERN)] = "all",
    month: Annotated[str | None, Query(pattern=_MONTH_PATTERN)] = None,
) -> Response:
    """Admin only (user-requested: nobody else may download reports): one
    society report, or "all" of them, as a PDF. Rate-limited — building a
    PDF is the heaviest request this API serves."""
    await enforce_rate_limit(
        f"report_pdf:rate:{current.user_id}", _PDF_MAX_PER_HOUR, 3600,
        "Too many PDF downloads — try again in an hour",
    )
    pdf = await report_pdf_service.build_pdf(db, current.society_id, current.active_role, report, month)
    filename = f"society-report-{report}-{month or 'current'}.pdf"
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/society/income-balance", response_model=IncomeBalanceOut)
async def society_income_balance(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN, Role.RESIDENT))],
    month: Annotated[str | None, Query(pattern=_MONTH_PATTERN)] = None,
) -> IncomeBalanceOut:
    """Total income, expense and balance so far, plus one month's income."""
    await society_report_service.require_visible(
        db, current.society_id, current.active_role, "show_income_balance"
    )
    return await society_report_service.income_balance_report(db, current.society_id, month)


@router.get("/rateable-complaints", response_model=list[ComplaintForRatingOut])
async def rateable_complaints(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.RESIDENT, Role.SUB_ADMIN))],
) -> list[ComplaintForRatingOut]:
    """Resident: their own resolved complaints. Sub-admin: any resolved
    complaint within their assigned Wing/Row scope, plus any they raised
    themselves."""
    return await report_service.complaints_for_rating(db, current.society_id, current.active_role, current.user_id)


@router.get("/wallet-summary", response_model=WalletSummaryOut)
async def wallet_summary(
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.ADMIN))],
) -> WalletSummaryOut:
    """User-requested: how many wallet points this Admin's own society's
    Residents have earned in total, how much has been redeemed, and the
    current total balance still held."""
    return WalletSummaryOut(**await wallet_service.society_wallet_summary(db, current.society_id))


# --- Platform Owner: pick any society, see its full report (v1.8) ---
# society_id is explicit here rather than derived from current.society_id
# (a Platform Owner has none of their own) — same pattern already used
# throughout societies.py's /{society_id}/... endpoints.

@router.get("/platform/{society_id}/overview", response_model=SocietyPeopleOverviewOut)
async def platform_society_overview(
    society_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.PLATFORM_OWNER))],
) -> SocietyPeopleOverviewOut:
    return await report_service.society_people_overview(db, society_id)


@router.get("/platform/{society_id}/maintenance-summary", response_model=MaintenanceSummaryOut)
async def platform_maintenance_summary(
    society_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.PLATFORM_OWNER))],
) -> MaintenanceSummaryOut:
    return await report_service.platform_maintenance_summary(db, society_id)


@router.get("/platform/{society_id}/manager-performance", response_model=list[ManagerPerformanceOut])
async def platform_manager_performance(
    society_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.PLATFORM_OWNER))],
) -> list[ManagerPerformanceOut]:
    return await report_service.manager_performance(db, society_id)


@router.get("/platform/{society_id}/balance", response_model=BalanceSummaryOut)
async def platform_balance(
    society_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.PLATFORM_OWNER))],
) -> BalanceSummaryOut:
    summary = await account_entry_service.balance_summary(db, society_id)
    return BalanceSummaryOut(**summary)


@router.get("/platform/{society_id}/wallet-summary", response_model=WalletSummaryOut)
async def platform_wallet_summary(
    society_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.PLATFORM_OWNER))],
) -> WalletSummaryOut:
    return WalletSummaryOut(**await wallet_service.society_wallet_summary(db, society_id))


@router.get("/platform/{society_id}/resident-wallets", response_model=Page[ResidentWalletBalanceOut])
async def platform_resident_wallets(
    society_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    current: Annotated[CurrentUser, Depends(require_role(Role.PLATFORM_OWNER))],
    pagination: Annotated[Pagination, Depends(pagination_params)],
) -> Page[ResidentWalletBalanceOut]:
    """User-requested: which Resident has how many points, for a chosen
    society — a Resident with no wallet activity yet simply doesn't
    appear (see wallet_service.list_resident_wallet_balances)."""
    rows, total = await wallet_service.list_resident_wallet_balances(
        db, society_id, pagination.skip, pagination.limit
    )
    return Page(
        items=[
            ResidentWalletBalanceOut(resident_id=r[0], full_name=r[1], mobile=r[2], balance=float(r[3]))
            for r in rows
        ],
        total=total, skip=pagination.skip, limit=pagination.limit,
    )
