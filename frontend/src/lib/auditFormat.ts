import type { AuditLogOut } from "@/api/audit";

const DETAIL_LABEL: Record<string, string> = {
  amount: "Amount",
  new_amount: "New amount",
  description: "Description",
  title: "Title",
  name: "Name",
  entry_type: "Type",
  entry_date: "Date",
  approve: "Approved",
  decision: "Decision",
  reason: "Reason",
  rejection_reason: "Reason",
  status: "Status",
  role: "Role",
  active_role: "Role",
  manager_login_approval: "Setting",
  occupied_amount: "Occupied amount",
  vacant_amount: "Vacant amount",
  billing_month: "Month",
  due_date: "Due date",
  penalty_per_day: "Penalty per day",
  payment_method: "Method",
  mobile: "Mobile",
  refused_because: "Refused because",
};

const ROLE_VALUE: Record<string, string> = {
  PLATFORM_OWNER: "Platform Owner",
  ADMIN: "Admin",
  SUB_ADMIN: "Sub-admin",
  MANAGER: "Manager",
  RESIDENT: "Resident",
  SECURITY_GUARD: "Guard",
};

const SETTING_VALUE: Record<string, string> = {
  NEW_DEVICE: "Approval only for a new phone",
  EVERY_LOGIN: "Approval on every login",
};

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** India time, e.g. "13 Dec 2026, 9:17 am". */
export function auditTime(iso: string): string {
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });
}

/** The readable part of a row's details: labelled values, ids left out
 * (they mean nothing to a person reading the log). */
export function auditDetailLines(details: AuditLogOut["details"]): string[] {
  if (!details) return [];
  const lines: string[] = [];
  for (const [key, raw] of Object.entries(details)) {
    const label = DETAIL_LABEL[key];
    if (!label || raw === null || raw === undefined || raw === "") continue;
    if (typeof raw === "string" && UUID_RE.test(raw)) continue;
    let value: string;
    if (typeof raw === "boolean") value = raw ? "Yes" : "No";
    else if (typeof raw === "number" && /amount/.test(key)) value = `₹${raw.toLocaleString("en-IN")}`;
    else if ((key === "role" || key === "active_role") && typeof raw === "string") value = ROLE_VALUE[raw] ?? raw;
    else if (key === "manager_login_approval" && typeof raw === "string") value = SETTING_VALUE[raw] ?? raw;
    else value = Array.isArray(raw) ? raw.join(", ") : String(raw);
    lines.push(`${label}: ${value}`);
  }
  return lines;
}
