import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { auditApi, type AuditCategory, type AuditFilters, type AuditLogOut, type AuditOutcome } from "@/api/audit";
import { societiesApi } from "@/api/societies";
import { Badge } from "@/components/Badge";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { EmptyState, ErrorState, Loader } from "@/components/States";
import { Table } from "@/components/Table";
import { auditDetailLines, auditTime } from "@/lib/auditFormat";

const PAGE_SIZE = 20;

const CATEGORY_LABEL: Record<AuditCategory, string> = {
  auth: "Login / logout",
  subadmin: "Sub-admin permissions",
  staff: "Staff & Manager phones",
  accounts: "Accounts",
  expense: "Expense bills",
  payments: "Payments",
  wallet: "Wallet",
  residents: "Residents",
  admins: "Admins",
  users: "Account deletion",
  society: "Society setup",
  access: "Other blocked attempts",
};

const OUTCOME_LABEL: Record<AuditOutcome, string> = {
  SUCCESS: "Done",
  DENIED: "Blocked",
  FAILED: "Failed",
};

const ROLE_LABEL: Record<string, string> = {
  PLATFORM_OWNER: "Platform Owner",
  ADMIN: "Admin",
  SUB_ADMIN: "Sub-admin",
  MANAGER: "Manager",
  RESIDENT: "Resident",
  SECURITY_GUARD: "Guard",
};

/**
 * Audit trail — read-only (user-requested). `platform` shows every
 * society (with a society picker and IP addresses) for the Platform Owner;
 * otherwise the Admin's own society. Nothing here can change a record.
 */
export function AuditLogPage({ platform = false }: { platform?: boolean }) {
  const [filters, setFilters] = useState<AuditFilters>({});
  const [skip, setSkip] = useState(0);

  const societiesQuery = useQuery({
    queryKey: ["platform", "societies"],
    queryFn: () => societiesApi.list().then((r) => r.data),
    enabled: platform,
  });
  const logsQuery = useQuery({
    queryKey: [platform ? "platform" : "admin", "audit-logs", filters, skip],
    queryFn: () => (platform ? auditApi.platform(filters, skip, PAGE_SIZE) : auditApi.list(filters, skip, PAGE_SIZE)).then((r) => r.data),
    placeholderData: keepPreviousData,
  });

  const update = (change: Partial<AuditFilters>) => {
    setFilters((f) => ({ ...f, ...change }));
    setSkip(0);
  };

  const total = logsQuery.data?.total ?? 0;
  const columns = [
    { header: "When", render: (r: AuditLogOut) => <span className="whitespace-nowrap">{auditTime(r.created_at)}</span> },
    ...(platform ? [{ header: "Society", render: (r: AuditLogOut) => r.society_name ?? "—" }] : []),
    {
      header: "Who",
      render: (r: AuditLogOut) => (
        <div>
          <p className="text-navy">{r.actor_name ?? (r.actor_role === null ? "Not logged in" : "—")}</p>
          {r.actor_role && <p className="text-xs text-navy-muted">{ROLE_LABEL[r.actor_role] ?? r.actor_role}</p>}
        </div>
      ),
    },
    {
      header: "What",
      render: (r: AuditLogOut) => (
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <Badge status={r.outcome === "SUCCESS" ? "APPROVED" : r.outcome === "DENIED" ? "REJECTED" : "PENDING"}>
              {OUTCOME_LABEL[r.outcome]}
            </Badge>
            <span className="text-navy">{r.summary}</span>
          </div>
          {r.target_name && <p className="text-xs text-navy-muted">For: {r.target_name}</p>}
          {auditDetailLines(r.details).map((line) => (
            <p key={line} className="text-xs text-navy-muted break-words">{line}</p>
          ))}
        </div>
      ),
    },
    ...(platform ? [{ header: "IP", render: (r: AuditLogOut) => <span className="text-xs">{r.ip ?? "—"}</span> }] : []),
  ];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-navy">Audit log</h1>
        <p className="text-sm text-navy-muted">
          Who did what, and when — including blocked attempts. Records can't be edited or deleted.
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 items-end">
        {platform && (
          <div>
            <label htmlFor="audit-society" className="block text-sm text-navy-muted mb-1">Society</label>
            <select
              id="audit-society"
              value={filters.society_id ?? ""}
              onChange={(e) => update({ society_id: e.target.value })}
              className="w-full border border-line rounded px-3 py-2 text-sm"
            >
              <option value="">All societies</option>
              {societiesQuery.data?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
        )}
        <div>
          <label htmlFor="audit-category" className="block text-sm text-navy-muted mb-1">Type</label>
          <select
            id="audit-category"
            value={filters.category ?? ""}
            onChange={(e) => update({ category: e.target.value as AuditCategory | "" })}
            className="w-full border border-line rounded px-3 py-2 text-sm"
          >
            <option value="">Everything</option>
            {(Object.keys(CATEGORY_LABEL) as AuditCategory[]).map((c) => (
              <option key={c} value={c}>{CATEGORY_LABEL[c]}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="audit-outcome" className="block text-sm text-navy-muted mb-1">Result</label>
          <select
            id="audit-outcome"
            value={filters.outcome ?? ""}
            onChange={(e) => update({ outcome: e.target.value as AuditOutcome | "" })}
            className="w-full border border-line rounded px-3 py-2 text-sm"
          >
            <option value="">All</option>
            {(Object.keys(OUTCOME_LABEL) as AuditOutcome[]).map((o) => (
              <option key={o} value={o}>{OUTCOME_LABEL[o]}</option>
            ))}
          </select>
        </div>
        <Input label="From" type="date" value={filters.date_from ?? ""} onChange={(e) => update({ date_from: e.target.value })} />
        <Input label="To" type="date" value={filters.date_to ?? ""} onChange={(e) => update({ date_to: e.target.value })} />
      </div>

      {logsQuery.isLoading && <Loader />}
      {logsQuery.isError && <ErrorState message="Couldn't load the audit log." onRetry={() => logsQuery.refetch()} />}
      {logsQuery.data && logsQuery.data.items.length === 0 && (
        <EmptyState title="Nothing recorded" description="No activity matches these filters yet." />
      )}
      {logsQuery.data && logsQuery.data.items.length > 0 && (
        <>
          <Table columns={columns} rows={logsQuery.data.items} keyFor={(r) => r.id} />
          <div className="flex items-center justify-between text-sm text-navy-muted">
            <span>
              {skip + 1}–{Math.min(skip + PAGE_SIZE, total)} of {total}
            </span>
            <div className="flex gap-2">
              <Button variant="secondary" disabled={skip === 0} onClick={() => setSkip(Math.max(0, skip - PAGE_SIZE))}>
                Newer
              </Button>
              <Button variant="secondary" disabled={skip + PAGE_SIZE >= total} onClick={() => setSkip(skip + PAGE_SIZE)}>
                Older
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export function AdminAuditLog() {
  return <AuditLogPage />;
}

export function PlatformAuditLog() {
  return <AuditLogPage platform />;
}
