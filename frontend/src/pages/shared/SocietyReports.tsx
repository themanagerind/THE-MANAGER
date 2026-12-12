import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  collectedPenaltyNote,
  reportsApi,
  type OutstandingHouseOut,
  type ResidentReportSettings,
  type SocietyEntryOut,
  type SocietyPdfReport,
} from "@/api/reports";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";

const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;

function thisMonth(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}

function Tile({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="border border-line rounded p-4 bg-white">
      <p className="text-2xl font-semibold text-navy">{value}</p>
      <p className="text-sm text-navy-muted mt-1">{label}</p>
      {note && <p className="text-xs text-navy-muted mt-0.5">{note}</p>}
    </div>
  );
}

/** Downloads a server-built PDF (user-requested; Admin only — the backend
 * refuses anyone else, so only the Admin's page renders this). Fetched as a blob since
 * the request needs the auth header, then saved via a temporary link. */
export function PdfButton({
  report, month, label = "Download PDF",
}: { report: SocietyPdfReport; month?: string; label?: string }) {
  const [error, setError] = useState<string | null>(null);
  const download = useMutation({
    mutationFn: () => reportsApi.societyReportPdf(report, month).then((r) => r.data),
    onSuccess: (blob) => {
      setError(null);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `society-report-${report}${month ? `-${month}` : ""}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't download the PDF.")),
  });
  return (
    <div className="flex flex-col items-end">
      <Button variant="secondary" className="!px-3 !py-1 text-xs" loading={download.isPending} onClick={() => download.mutate()}>
        {label}
      </Button>
      {error && <p className="text-xs text-danger mt-1">{error}</p>}
    </div>
  );
}

function Section({
  title, children, pdf,
}: { title: string; children: React.ReactNode; pdf?: { report: SocietyPdfReport; month?: string } }) {
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-medium text-navy-muted">{title}</h2>
        {pdf && <PdfButton report={pdf.report} month={pdf.month} />}
      </div>
      {children}
    </section>
  );
}

function SocietyMaintenanceSummary({ allowPdf }: { allowPdf: boolean }) {
  const q = useQuery({
    queryKey: ["reports", "society", "maintenance-summary"],
    queryFn: () => reportsApi.societyMaintenanceSummary().then((r) => r.data),
  });
  return (
    <Section title="Society — Monthly Maintenance" pdf={allowPdf ? { report: "maintenance-summary" } : undefined}>
      {q.isLoading && <Loader />}
      {q.isError && <ErrorState message="Couldn't load the society maintenance report." onRetry={() => q.refetch()} />}
      {q.data && (
        <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
          <Tile label="Total billed" value={rupees(q.data.total_billed)} />
          <Tile label="Collected" value={rupees(q.data.total_collected)} note={collectedPenaltyNote(q.data)} />
          <Tile label="Pending" value={rupees(q.data.total_pending)} />
          <Tile label="Overdue (with penalty)" value={`${rupees(q.data.total_overdue_amount)} (${q.data.overdue_count})`} />
          <Tile label="Collection rate" value={`${q.data.collection_rate_percent}%`} />
          <Tile label="Houses billed" value={q.data.properties_count} />
        </div>
      )}
    </Section>
  );
}

function placeOf(h: OutstandingHouseOut): string {
  const kind = h.location_type === "ROW" ? "Row" : h.location_type === "WING" ? "Wing" : "";
  if (!h.location_name) return "Other";
  return kind && !h.location_name.toLowerCase().startsWith(kind.toLowerCase()) ? `${kind} ${h.location_name}` : h.location_name;
}

function SocietyOutstanding({ allowPdf }: { allowPdf: boolean }) {
  const q = useQuery({
    queryKey: ["reports", "society", "outstanding"],
    queryFn: () => reportsApi.societyOutstanding().then((r) => r.data),
  });
  // Grouped by Wing/Row so a big society stays readable.
  const groups = new Map<string, OutstandingHouseOut[]>();
  for (const h of q.data?.houses ?? []) {
    const key = placeOf(h);
    groups.set(key, [...(groups.get(key) ?? []), h]);
  }
  const unitWord = q.data?.houses[0]?.location_type === "WING" ? "Flat" : "House";

  return (
    <Section title="Society — Flat/House-wise outstanding" pdf={allowPdf ? { report: "outstanding" } : undefined}>
      {q.isLoading && <Loader />}
      {q.isError && <ErrorState message="Couldn't load the outstanding report." onRetry={() => q.refetch()} />}
      {q.data && q.data.houses_count === 0 && (
        <EmptyState title="Nothing outstanding" description="Every house's maintenance is paid up." />
      )}
      {q.data && q.data.houses_count > 0 && (
        <>
          <div className="grid grid-cols-2 gap-3">
            <Tile label="Total outstanding" value={rupees(q.data.total_pending_amount)} />
            <Tile label={`${unitWord}s with dues`} value={q.data.houses_count} />
          </div>
          {[...groups.entries()].map(([place, houses]) => (
            <div key={place} className="space-y-1">
              <p className="text-sm font-semibold text-navy">
                {place} — {rupees(Math.round(houses.reduce((sum, h) => sum + h.pending_amount, 0) * 100) / 100)}
              </p>
              <Table<OutstandingHouseOut>
                keyFor={(h) => h.property_id}
                columns={[
                  { header: unitWord, render: (h) => <span className="font-medium">{h.house_number}</span> },
                  { header: "Amount due", render: (h) => <span className="font-medium text-danger">{rupees(h.pending_amount)}</span> },
                  { header: "Months", render: (h) => h.pending_months },
                  { header: "Resident", render: (h) => (h.resident_names.length ? h.resident_names.join(", ") : "Vacant") },
                  { header: "Since", render: (h) => monthLabel(h.oldest_billing_month.slice(0, 7)) },
                ]}
                rows={houses}
              />
            </div>
          ))}
        </>
      )}
    </Section>
  );
}

function BillButton({ entryId }: { entryId: string }) {
  const [error, setError] = useState<string | null>(null);
  const open = useMutation({
    mutationFn: () => reportsApi.expenseBillFile(entryId).then((r) => r.data),
    onSuccess: (blob) => {
      setError(null);
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't open the bill.")),
  });
  return (
    <div className="flex flex-col items-end">
      <Button variant="secondary" className="!px-3 !py-1 text-xs" loading={open.isPending} onClick={() => open.mutate()}>
        View bill
      </Button>
      {error && <p className="text-xs text-danger mt-1">{error}</p>}
    </div>
  );
}

function entryColumns(withBill: boolean) {
  return [
    { header: "Date", render: (e: SocietyEntryOut) => new Date(e.entry_date).toLocaleDateString("en-IN") },
    {
      header: "Details",
      render: (e: SocietyEntryOut) => (
        <div className="max-w-xs">
          <p className="font-medium">{e.title}</p>
          {e.description && <p className="text-xs text-navy-muted whitespace-pre-wrap">{e.description}</p>}
        </div>
      ),
    },
    { header: "Amount", render: (e: SocietyEntryOut) => rupees(e.amount) },
    ...(withBill
      ? [{ header: "", render: (e: SocietyEntryOut) => (e.has_bill_file ? <BillButton entryId={e.id} /> : null) }]
      : []),
  ];
}

function SocietyIncomeBalance({ month, allowPdf }: { month: string; allowPdf: boolean }) {
  const q = useQuery({
    queryKey: ["reports", "society", "income-balance", month],
    queryFn: () => reportsApi.societyIncomeBalance(month).then((r) => r.data),
  });
  return (
    <Section title="Society — Income & balance" pdf={allowPdf ? { report: "income-balance", month } : undefined}>
      {q.isLoading && <Loader />}
      {q.isError && <ErrorState message="Couldn't load income and balance." onRetry={() => q.refetch()} />}
      {q.data && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
            <Tile label="Total income (all time)" value={rupees(q.data.total_income)} />
            <Tile label="Total expense (all time)" value={rupees(q.data.total_expense)} />
            <Tile label="Balance" value={rupees(q.data.balance)} />
            <Tile label={`Income in ${monthLabel(q.data.month)}`} value={rupees(q.data.month_income)} />
            <Tile label={`Expense in ${monthLabel(q.data.month)}`} value={rupees(q.data.month_expense)} />
          </div>
          {q.data.income_entries.length === 0 ? (
            <p className="text-sm text-navy-muted">No income recorded in {monthLabel(q.data.month)}.</p>
          ) : (
            <Table<SocietyEntryOut> keyFor={(e) => e.id} columns={entryColumns(false)} rows={q.data.income_entries} />
          )}
        </>
      )}
    </Section>
  );
}

function SocietyExpenses({ month, allowPdf }: { month: string; allowPdf: boolean }) {
  const q = useQuery({
    queryKey: ["reports", "society", "expenses", month],
    queryFn: () => reportsApi.societyExpenses(month).then((r) => r.data),
  });
  return (
    <Section title="Society — Expenses" pdf={allowPdf ? { report: "expenses", month } : undefined}>
      {q.isLoading && <Loader />}
      {q.isError && <ErrorState message="Couldn't load expenses." onRetry={() => q.refetch()} />}
      {q.data && (
        <>
          <Tile label={`Total expenses in ${monthLabel(q.data.month)}`} value={rupees(q.data.total)} />
          {q.data.entries.length === 0 ? (
            <p className="text-sm text-navy-muted">No expenses recorded in {monthLabel(q.data.month)}.</p>
          ) : (
            <Table<SocietyEntryOut> keyFor={(e) => e.id} columns={entryColumns(true)} rows={q.data.entries} />
          )}
        </>
      )}
    </Section>
  );
}

/** Society-wide financial reports (user-requested). `visible` says which
 * to show — for a Resident, the Admin's switches; for the Admin, all.
 * `includeSummary` is off for the Admin, whose own Monthly Maintenance
 * section above is already society-wide. `allowPdf` (Admin only) adds the
 * PDF download buttons. */
export function SocietyReports({
  visible, includeSummary, allowPdf,
}: { visible: ResidentReportSettings; includeSummary: boolean; allowPdf: boolean }) {
  const [month, setMonth] = useState(thisMonth());
  const showMonthly = visible.show_income_balance || visible.show_expenses;
  const anything = (includeSummary && visible.show_maintenance_summary) || visible.show_outstanding || showMonthly;
  if (!anything) return null;

  return (
    <div className="space-y-8">
      {allowPdf && (
        <div className="flex items-center justify-between gap-2 rounded border border-line bg-white p-3">
          <p className="text-sm text-navy-muted">All society reports in one PDF (income &amp; expenses for the month below).</p>
          <PdfButton report="all" month={month} label="Download all (PDF)" />
        </div>
      )}
      {includeSummary && visible.show_maintenance_summary && <SocietyMaintenanceSummary allowPdf={allowPdf} />}
      {visible.show_outstanding && <SocietyOutstanding allowPdf={allowPdf} />}
      {showMonthly && (
        <div className="space-y-1">
          <label htmlFor="report-month" className="block text-sm text-navy-muted">Month for income &amp; expenses</label>
          <input
            id="report-month"
            type="month"
            value={month}
            max={thisMonth()}
            onChange={(e) => e.target.value && setMonth(e.target.value)}
            className="px-3 py-2 border border-line rounded text-sm bg-white"
          />
        </div>
      )}
      {visible.show_income_balance && <SocietyIncomeBalance month={month} allowPdf={allowPdf} />}
      {visible.show_expenses && <SocietyExpenses month={month} allowPdf={allowPdf} />}
    </div>
  );
}

const SWITCHES: { key: keyof ResidentReportSettings; label: string; note?: string }[] = [
  { key: "show_maintenance_summary", label: "Society maintenance summary" },
  {
    key: "show_outstanding",
    label: "Flat/House-wise outstanding",
    note: "Shows every house with dues, with the residents' names and amount due.",
  },
  { key: "show_expenses", label: "Expenses (with bills)" },
  { key: "show_income_balance", label: "Income & balance" },
  { key: "show_manager_performance", label: "Manager performance" },
];

/** Admin: which of the society-wide reports Residents can see. Each switch
 * saves immediately; the backend also blocks a hidden report for Residents. */
export function ResidentReportSwitches() {
  const queryClient = useQueryClient();
  const q = useQuery({
    queryKey: ["reports", "resident-visibility"],
    queryFn: () => reportsApi.residentVisibility().then((r) => r.data),
  });
  const save = useMutation({
    mutationFn: (settings: ResidentReportSettings) => reportsApi.updateResidentVisibility(settings).then((r) => r.data),
    onSuccess: (data) => queryClient.setQueryData(["reports", "resident-visibility"], data),
  });

  return (
    <section className="space-y-3 rounded border border-line bg-white p-4">
      <div>
        <h2 className="text-sm font-semibold text-navy">Reports Residents can see</h2>
        <p className="text-xs text-navy-muted">
          Turn a report off to hide it from every Resident of your society. You always see all of them.
        </p>
      </div>
      {q.isLoading && <Loader />}
      {q.isError && <ErrorState message="Couldn't load the settings." onRetry={() => q.refetch()} />}
      {save.isError && <p className="text-sm text-danger">{apiErrorMessage(save.error, "Couldn't save.")}</p>}
      {q.data && (
        <ul className="divide-y divide-line">
          {SWITCHES.map(({ key, label, note }) => {
            const on = q.data[key];
            return (
              <li key={key} className="flex items-center justify-between gap-3 py-2">
                <div>
                  <p className="text-sm text-ink">{label}</p>
                  {note && <p className="text-xs text-navy-muted">{note}</p>}
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={on}
                  aria-label={label}
                  disabled={save.isPending}
                  onClick={() => save.mutate({ ...q.data, [key]: !on })}
                  className={`shrink-0 w-20 px-3 py-1.5 rounded-full text-xs font-semibold border ${
                    on ? "bg-success text-white border-success" : "bg-white text-navy-muted border-line"
                  }`}
                >
                  {on ? "On" : "Off"}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {q.data?.updated_at && (
        <p className="text-xs text-navy-muted">Last changed {new Date(q.data.updated_at).toLocaleString("en-IN")}</p>
      )}
    </section>
  );
}
