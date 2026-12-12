"""PDF download of the society-wide reports (user-requested) — Admin only
(the route enforces that; Residents see the reports on screen but can't
download them). Built on the server so the native app can download the
very same file; build_pdf still honours the Residents' switches if it is
ever called for one. Plain Helvetica (ships
with reportlab, no font files needed), so amounts are written "Rs." —
the rupee sign isn't in the built-in fonts.
"""
import io
import uuid
from datetime import date, datetime, timedelta, timezone
from xml.sax.saxutils import escape

from fastapi import HTTPException, status
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import Role
from app.models.identity import Society
from app.schemas.report import OutstandingHouseOut, SocietyEntryOut
from app.services import report_service, society_report_service

# Report name in the URL -> the Admin switch that controls it for Residents.
PDF_REPORTS: dict[str, str] = {
    "maintenance-summary": "show_maintenance_summary",
    "outstanding": "show_outstanding",
    "income-balance": "show_income_balance",
    "expenses": "show_expenses",
    "manager-performance": "show_manager_performance",
}

_NAVY = colors.HexColor("#0b1f44")
_STYLES = getSampleStyleSheet()
_H1 = _STYLES["Title"]
_H2 = _STYLES["Heading2"]
_BODY = _STYLES["BodyText"]
_SMALL = _STYLES["Normal"].clone("small", fontSize=8, textColor=colors.grey)


def _rs(amount: float) -> str:
    return f"Rs. {amount:,.2f}"


def _p(text: str | None, style=_BODY) -> Paragraph:
    return Paragraph(escape(text or ""), style)


def _table(header: list[str], rows: list[list], col_widths: list[float] | None = None) -> Table:
    table = Table([header, *rows], colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), _NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d0d5dd")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f6f8")]),
        ])
    )
    return table


def _month_label(month: str) -> str:
    year, mon = month.split("-")
    return date(int(year), int(mon), 1).strftime("%B %Y")


def _place(h: OutstandingHouseOut) -> str:
    if not h.location_name:
        return ""
    kind = {"ROW": "Row", "WING": "Wing"}.get(h.location_type.value if h.location_type else "", "")
    if kind and not h.location_name.lower().startswith(kind.lower()):
        return f"{kind} {h.location_name}"
    return h.location_name


def _entry_rows(entries: list[SocietyEntryOut]) -> list[list]:
    return [
        [
            e.entry_date.strftime("%d-%m-%Y"),
            Paragraph(f"<b>{escape(e.title)}</b>" + (f"<br/>{escape(e.description)}" if e.description else ""), _BODY),
            _rs(e.amount),
            "Yes" if e.has_bill_file else "",
        ]
        for e in entries
    ]


async def _section(db: AsyncSession, society_id: uuid.UUID, report: str, month: str | None) -> list:
    if report == "maintenance-summary":
        s = await report_service.platform_maintenance_summary(db, society_id)
        return [
            _p("Monthly Maintenance (whole society)", _H2),
            _table(
                ["Total billed", "Collected", "Pending", "Overdue (with penalty)", "Collection rate", "Houses"],
                [[
                    _rs(s.total_billed),
                    _rs(s.total_collected)
                    + (f" (incl. {_rs(s.penalty_collected)} penalty)" if s.penalty_collected > 0 else ""),
                    _rs(s.total_pending),
                    f"{_rs(s.total_overdue_amount)} ({s.overdue_count})", f"{s.collection_rate_percent}%",
                    str(s.properties_count),
                ]],
            ),
        ]
    if report == "outstanding":
        o = await society_report_service.outstanding_report(db, society_id)
        flow = [
            _p("Flat/House-wise outstanding", _H2),
            _p(f"Total outstanding: {_rs(o.total_pending_amount)} across {o.houses_count} house(s)."),
        ]
        if o.houses:
            houses = sorted(o.houses, key=lambda h: (_place(h), h.house_number))
            flow.append(_table(
                ["Row/Wing", "House", "Amount due", "Months", "Resident(s)", "Since"],
                [
                    [
                        _place(h), h.house_number, _rs(h.pending_amount), str(h.pending_months),
                        _p(", ".join(h.resident_names) or "Vacant"), h.oldest_billing_month.strftime("%b %Y"),
                    ]
                    for h in houses
                ],
                col_widths=[28 * mm, 24 * mm, 28 * mm, 16 * mm, 54 * mm, 22 * mm],
            ))
        return flow
    if report == "income-balance":
        ib = await society_report_service.income_balance_report(db, society_id, month)
        flow = [
            _p(f"Income & balance — {_month_label(ib.month)}", _H2),
            _table(
                ["Total income (all time)", "Total expense (all time)", "Balance", "Month income", "Month expense"],
                [[_rs(ib.total_income), _rs(ib.total_expense), _rs(ib.balance), _rs(ib.month_income),
                  _rs(ib.month_expense)]],
            ),
        ]
        if ib.income_entries:
            flow += [Spacer(1, 4 * mm), _table(
                ["Date", "Details", "Amount", "Bill"], _entry_rows(ib.income_entries),
                col_widths=[24 * mm, 104 * mm, 30 * mm, 14 * mm],
            )]
        return flow
    if report == "expenses":
        ex = await society_report_service.expenses_report(db, society_id, month)
        flow = [
            _p(f"Expenses — {_month_label(ex.month)}", _H2),
            _p(f"Total expenses: {_rs(ex.total)}"),
        ]
        if ex.entries:
            flow.append(_table(
                ["Date", "Details", "Amount", "Bill"], _entry_rows(ex.entries),
                col_widths=[24 * mm, 104 * mm, 30 * mm, 14 * mm],
            ))
        else:
            flow.append(_p("No expenses recorded this month."))
        return flow
    # manager-performance
    managers = await report_service.manager_performance(db, society_id)
    flow = [_p("Manager performance", _H2)]
    if managers:
        flow.append(_table(
            ["Manager", "Daily tasks done", "Complaints resolved", "Rating"],
            [
                [
                    _p(m.manager_name), f"{m.tasks_completed} / {m.tasks_total}",
                    f"{m.complaints_resolved} / {m.complaints_assigned}",
                    f"{m.average_rating:.1f} ({m.ratings_count})" if m.average_rating is not None else "—",
                ]
                for m in managers
            ],
        ))
    else:
        flow.append(_p("No Managers yet."))
    return flow


async def build_pdf(
    db: AsyncSession, society_id: uuid.UUID, role: Role, report: str, month: str | None
) -> bytes:
    """`report` is one key of PDF_REPORTS, or "all" for every report the
    caller may see. A Resident asking for one the Admin switched off gets
    403; "all" quietly leaves those out (403 only if nothing is left)."""
    if report == "all":
        settings = await society_report_service.get_settings(db, society_id)
        reports = [
            name for name, key in PDF_REPORTS.items() if role != Role.RESIDENT or getattr(settings, key)
        ]
        if not reports:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your society's Admin has hidden these reports")
    else:
        await society_report_service.require_visible(db, society_id, role, PDF_REPORTS[report])
        reports = [report]

    society = await db.get(Society, society_id)
    # India Standard Time (fixed +05:30, no DST) — the server itself runs in UTC.
    generated = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%d-%m-%Y %H:%M IST")
    story: list = [
        _p(f"{society.name if society else 'Society'} — Reports", _H1),
        _p(f"Generated on {generated}", _SMALL),
        Spacer(1, 4 * mm),
    ]
    for name in reports:
        story += await _section(db, society_id, name, month)
        story.append(Spacer(1, 6 * mm))

    buffer = io.BytesIO()
    SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
        title="Society reports", author="The Manager",
    ).build(story)
    return buffer.getvalue()
