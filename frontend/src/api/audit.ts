import { apiClient } from "@/api/client";
import type { Page } from "@/api/accountEntries";

export type AuditOutcome = "SUCCESS" | "DENIED" | "FAILED";
export type AuditCategory =
  | "auth" | "subadmin" | "staff" | "accounts" | "expense" | "payments" | "wallet"
  | "residents" | "admins" | "users" | "society" | "access";

/** One audit-trail row (GET /audit-logs, /audit-logs/platform). Read-only:
 * the backend refuses any change to a row. `ip` is only filled on the
 * Platform Owner's view. */
export interface AuditLogOut {
  id: string;
  created_at: string;
  society_id: string | null;
  society_name: string | null;
  actor_user_id: string | null;
  actor_name: string | null;
  actor_role: string | null;
  action: string;
  category: string;
  outcome: AuditOutcome;
  summary: string;
  target_type: string | null;
  target_id: string | null;
  target_name: string | null;
  details: Record<string, unknown> | null;
  method: string | null;
  path: string | null;
  status_code: number | null;
  ip: string | null;
}

export interface AuditFilters {
  category?: AuditCategory | "";
  outcome?: AuditOutcome | "";
  date_from?: string;
  date_to?: string;
  society_id?: string;
}

function params(filters: AuditFilters, skip: number, limit: number) {
  const out: Record<string, string | number> = { skip, limit };
  for (const [key, value] of Object.entries(filters)) {
    if (value) out[key] = value;
  }
  return out;
}

export const auditApi = {
  /** Admin: this society's trail. */
  list: (filters: AuditFilters, skip = 0, limit = 20) =>
    apiClient.get<Page<AuditLogOut>>("/audit-logs", { params: params(filters, skip, limit) }),
  /** Platform Owner: every society's trail, or one (filters.society_id). */
  platform: (filters: AuditFilters, skip = 0, limit = 20) =>
    apiClient.get<Page<AuditLogOut>>("/audit-logs/platform", { params: params(filters, skip, limit) }),
};
