import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { collectedPenaltyNote, reportsApi, type ManagerPerformanceOut, type ComplaintForRatingOut } from "@/api/reports";
import { societiesApi } from "@/api/societies";
import { complaintsApi } from "@/api/complaints";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";
import { PdfButton, ResidentReportSwitches, SocietyReports } from "@/pages/shared/SocietyReports";

const ALL_REPORTS = {
  show_maintenance_summary: true, show_outstanding: true, show_expenses: true,
  show_income_balance: true, show_manager_performance: true,
};

function StatTile({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="border border-line rounded p-4 bg-white">
      <p className="text-2xl font-semibold text-navy">{value}</p>
      <p className="text-sm text-navy-muted mt-1">{label}</p>
      {note && <p className="text-xs text-navy-muted mt-0.5">{note}</p>}
    </div>
  );
}

/**
 * Shared by Admin, Sub-admin and Resident — Monthly Maintenance and
 * Manager Performance are scoped correctly per role server-side
 * (Admin: society-wide, Sub-admin: their Wing/Row, Resident: their own
 * property), so this page just renders whatever comes back.
 * showRatingSection is true for Resident (their own complaints) and
 * Sub-admin (any complaint in their scope, plus their own) — the
 * backend enforces exactly who's allowed to rate which complaint
 * either way, this just decides whether to render the section at all.
 * More report sections get added here as they come up — this is meant
 * to stay the one place they live.
 */
export function ReportsPage({
  showRatingSection, showWalletSection = false, societyReports,
}: {
  showRatingSection: boolean;
  showWalletSection?: boolean;
  /** Society-wide financial reports (user-requested): "resident" shows the
   * ones the Admin switched on; "admin" shows all of them plus the
   * switches. Omitted (Sub-admin) shows none. */
  societyReports?: "resident" | "admin";
}) {
  const isResident = societyReports === "resident";
  const visibilityQuery = useQuery({
    queryKey: ["reports", "resident-visibility"],
    queryFn: () => reportsApi.residentVisibility().then((r) => r.data),
    enabled: isResident,
  });
  const visible = isResident ? visibilityQuery.data : ALL_REPORTS;
  const showManager = !isResident || !!visibilityQuery.data?.show_manager_performance;

  const maintenanceQuery = useQuery({
    queryKey: ["reports", "maintenance-summary"],
    queryFn: () => reportsApi.maintenanceSummary().then((r) => r.data),
  });
  const managerQuery = useQuery({
    queryKey: ["reports", "manager-performance"],
    queryFn: () => reportsApi.managerPerformance().then((r) => r.data),
    enabled: showManager,
  });
  const walletQuery = useQuery({
    queryKey: ["reports", "wallet-summary"],
    queryFn: () => reportsApi.walletSummary().then((r) => r.data),
    enabled: showWalletSection,
  });
  // User-requested: a society's Structure (Flats/Bungalow, fixed at
  // creation) wasn't visible anywhere on this page — it's a one-line
  // fact about which society these reports belong to, not a fetch worth
  // its own loading/error UI if it's briefly unavailable.
  const societyQuery = useQuery({
    queryKey: ["reports", "society-me"],
    queryFn: () => societiesApi.me().then((r) => r.data),
  });

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-xl font-semibold text-navy">Reports</h1>
        {societyQuery.data && (
          <p className="text-xs text-navy-muted mt-1">
            {societyQuery.data.name} — {societyQuery.data.structure_type === "BUNGALOW" ? "Bungalow" : "Flats"}
          </p>
        )}
      </div>

      {societyReports === "admin" && <ResidentReportSwitches />}

      <section className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-navy-muted">
            {isResident ? "Monthly Maintenance — your house" : "Monthly Maintenance"}
          </h2>
          {societyReports === "admin" && <PdfButton report="maintenance-summary" />}
        </div>
        {maintenanceQuery.isLoading && <Loader />}
        {maintenanceQuery.isError && (
          <ErrorState message="Couldn't load the maintenance report." onRetry={() => maintenanceQuery.refetch()} />
        )}
        {maintenanceQuery.data && (
          <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
            <StatTile label="Total billed" value={`₹${maintenanceQuery.data.total_billed.toLocaleString("en-IN")}`} />
            <StatTile
              label="Collected"
              value={`₹${maintenanceQuery.data.total_collected.toLocaleString("en-IN")}`}
              note={collectedPenaltyNote(maintenanceQuery.data)}
            />
            <StatTile label="Pending" value={`₹${maintenanceQuery.data.total_pending.toLocaleString("en-IN")}`} />
            <StatTile
              label="Overdue (with penalty)"
              value={`₹${maintenanceQuery.data.total_overdue_amount.toLocaleString("en-IN")} (${maintenanceQuery.data.overdue_count})`}
            />
            <StatTile label="Collection rate" value={`${maintenanceQuery.data.collection_rate_percent}%`} />
            <StatTile label="Properties billed" value={maintenanceQuery.data.properties_count} />
          </div>
        )}
      </section>

      {societyReports && visible && (
        <SocietyReports visible={visible} includeSummary={isResident} allowPdf={societyReports === "admin"} />
      )}

      {showManager && (
      <section className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-navy-muted">Manager Performance</h2>
          {societyReports === "admin" && <PdfButton report="manager-performance" />}
        </div>
        {managerQuery.isLoading && <Loader />}
        {managerQuery.isError && (
          <ErrorState message="Couldn't load Manager performance." onRetry={() => managerQuery.refetch()} />
        )}
        {managerQuery.data && managerQuery.data.length === 0 && <EmptyState title="No Managers yet" />}
        {managerQuery.data && managerQuery.data.length > 0 && (
          <Table<ManagerPerformanceOut>
            keyFor={(m) => m.manager_id}
            columns={[
              { header: "Manager", render: (m) => m.manager_name },
              { header: "Daily tasks done", render: (m) => `${m.tasks_completed} / ${m.tasks_total}` },
              { header: "Complaints resolved", render: (m) => `${m.complaints_resolved} / ${m.complaints_assigned}` },
              {
                header: "Rating",
                render: (m) =>
                  m.average_rating != null ? `★ ${m.average_rating.toFixed(1)} (${m.ratings_count})` : "Not rated yet",
              },
            ]}
            rows={managerQuery.data}
          />
        )}
      </section>
      )}

      {showWalletSection && (
        <section className="space-y-3">
          <h2 className="text-sm font-medium text-navy-muted">Wallet points</h2>
          {walletQuery.isLoading && <Loader />}
          {walletQuery.isError && (
            <ErrorState message="Couldn't load the wallet report." onRetry={() => walletQuery.refetch()} />
          )}
          {walletQuery.data && (
            <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
              <StatTile label="Points added (ever)" value={`₹${walletQuery.data.total_points_added.toLocaleString("en-IN")}`} />
              <StatTile label="Points redeemed" value={`₹${walletQuery.data.total_points_redeemed.toLocaleString("en-IN")}`} />
              <StatTile label="Current balance held" value={`₹${walletQuery.data.current_total_balance.toLocaleString("en-IN")}`} />
            </div>
          )}
        </section>
      )}

      {showRatingSection && <RateableComplaints />}
    </div>
  );
}

function StarPicker({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  return (
    <div className="flex gap-1">
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          onClick={() => onChange(n)}
          aria-label={`${n} star${n > 1 ? "s" : ""}`}
          className={`text-xl leading-none ${n <= value ? "text-amber-500" : "text-line"}`}
        >
          ★
        </button>
      ))}
    </div>
  );
}

function RateableComplaints() {
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["reports", "rateable-complaints"],
    queryFn: () => reportsApi.rateableComplaints().then((r) => r.data),
  });

  const submit = useMutation({
    mutationFn: ({ complaintId, rating }: { complaintId: string; rating: number }) =>
      complaintsApi.rate(complaintId, rating),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ["reports", "rateable-complaints"] });
      void queryClient.invalidateQueries({ queryKey: ["reports", "manager-performance"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't submit the rating.")),
  });

  return (
    <section className="space-y-3">
      <h2 className="text-sm font-medium text-navy-muted">Rate resolved complaints</h2>
      <p className="text-xs text-navy-muted">
        Once a rating is submitted for a complaint it's final and can't be changed — it feeds the Manager's
        performance record above.
      </p>
      {error && <p className="text-sm text-danger">{error}</p>}
      {query.isLoading && <Loader />}
      {query.isError && <ErrorState message="Couldn't load resolved complaints." onRetry={() => query.refetch()} />}
      {query.data && query.data.length === 0 && (
        <EmptyState title="Nothing to rate yet" description="A resolved complaint will show up here once one exists." />
      )}
      {query.data && query.data.length > 0 && (
        <Table<ComplaintForRatingOut>
          keyFor={(c) => c.complaint_id}
          columns={[
            { header: "Complaint", render: (c) => c.title },
            { header: "Raised by", render: (c) => c.resident_name },
            { header: "Manager", render: (c) => c.resolved_manager_name ?? "—" },
            {
              header: "Rating",
              render: (c) => {
                if (c.rating != null) return <span className="text-amber-500">{"★".repeat(c.rating)}</span>;
                if (!c.resolved_manager_id) return <span className="text-xs text-navy-muted">Not assigned to a Manager</span>;
                const draft = drafts[c.complaint_id] ?? 0;
                return (
                  <div className="flex items-center gap-3">
                    <StarPicker value={draft} onChange={(n) => setDrafts((prev) => ({ ...prev, [c.complaint_id]: n }))} />
                    <Button
                      variant="secondary"
                      loading={submit.isPending && submit.variables?.complaintId === c.complaint_id}
                      disabled={!draft}
                      onClick={() => submit.mutate({ complaintId: c.complaint_id, rating: draft })}
                    >
                      Submit
                    </Button>
                  </div>
                );
              },
            },
          ]}
          rows={query.data}
        />
      )}
    </section>
  );
}
