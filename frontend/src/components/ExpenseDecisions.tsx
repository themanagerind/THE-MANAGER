import type { ExpenseBillDecisionEntry } from "@/api/expenseBills";

/** Every Sub-admin decision on an expense bill, with a rejection's reason
 * (user-requested: the reason was saved but never shown to anyone). */
export function ExpenseDecisions({ decisions }: { decisions: ExpenseBillDecisionEntry[] }) {
  if (decisions.length === 0) return null;
  return (
    <div>
      <p className="text-navy-muted mb-1">Sub-admin decisions</p>
      <ul className="space-y-1.5">
        {decisions.map((d) => (
          <li key={`${d.sub_admin_name}-${d.decided_at}`} className="rounded border border-line p-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-ink">{d.sub_admin_name}</span>
              <span className={`text-xs font-semibold ${d.decision === "APPROVE" ? "text-success" : "text-danger"}`}>
                {d.decision === "APPROVE" ? "Approved" : "Rejected"}
              </span>
            </div>
            {d.reason && <p className="text-xs text-ink mt-0.5">Reason: {d.reason}</p>}
            <p className="text-xs text-navy-muted">{new Date(d.decided_at).toLocaleString("en-IN")}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
