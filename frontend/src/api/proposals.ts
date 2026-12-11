import { apiClient } from "@/api/client";
import type { ProposalScope, ProposalStatus, Vote } from "@/types/enums";

export interface ProposalOut {
  id: string;
  society_id: string;
  scope_type: ProposalScope;
  scope_location_id: string | null;
  title: string;
  description: string;
  status: ProposalStatus;
  created_by: string;
  withdrawn_at: string | null;
  withdrawn_by: string | null;
  created_at: string;
  /** Name of the Wing/Row a scoped proposal is for (null for whole-society). */
  scope_location_name?: string | null;
}

/** "Whole society" / "Row A" / "Wing B" for a proposal's scope. */
export function proposalScopeLabel(p: ProposalOut): string {
  if (p.scope_type === "SOCIETY") return "Whole society";
  const kind = p.scope_type === "ROW" ? "Row" : "Wing";
  const name = p.scope_location_name;
  if (!name) return kind;
  return name.toLowerCase().startsWith(kind.toLowerCase()) ? name : `${kind} ${name}`;
}

export interface ProposalStatusDetail {
  proposal: ProposalOut;
  resident_approve_count: number;
  resident_eligible_count: number;
  resident_percent: number;
  subadmin_approve_count: number;
  subadmin_eligible_count: number;
  subadmin_percent: number;
  resident_threshold_met: boolean;
  subadmin_threshold_met: boolean;
  /** The caller's own current vote — null if they haven't voted yet. A
   * vote can be changed until the proposal closes. */
  my_vote: Vote | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  skip: number;
  limit: number;
}

export interface VoteHistoryEntryOut {
  id: string;
  voter_name: string;
  old_vote: Vote | null;
  new_vote: Vote;
  changed_at: string;
}

export const proposalsApi = {
  list: (skip = 0, limit = 20) => apiClient.get<Page<ProposalOut>>("/proposals", { params: { skip, limit } }),
  detail: (id: string) => apiClient.get<ProposalStatusDetail>(`/proposals/${id}`),
  create: (input: { scope_type: ProposalScope; scope_location_id?: string; title: string; description: string }) =>
    apiClient.post<ProposalOut>("/proposals", input),
  vote: (id: string, vote: Vote) => apiClient.post(`/proposals/${id}/vote`, { vote }),
  withdraw: (id: string) => apiClient.post<ProposalOut>(`/proposals/${id}/withdraw`),
  /** Admin/Sub-admin oversight only (backend 403s a plain Resident) —
   * every vote cast/changed on this proposal, newest first. */
  history: (id: string) => apiClient.get<VoteHistoryEntryOut[]>(`/proposals/${id}/history`),
};
