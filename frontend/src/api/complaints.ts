import { apiClient } from "@/api/client";
import { enqueue } from "@/api/offlineQueue";
import type { ComplaintStatus, LocationType } from "@/types/enums";

export interface ComplaintOut {
  id: string;
  society_id: string;
  property_id: string;
  resident_id: string;
  category: string;
  title: string;
  description: string;
  status: ComplaintStatus;
  created_at: string;
  /** Where it comes from — the complainant's house, its Wing/Row and their
   * name (filled in on GET /complaints). */
  property_house_number?: string | null;
  location_name?: string | null;
  location_type?: LocationType | null;
  resident_name?: string | null;
}

/** "House A1-05 · Row A1" / "Flat A-101 · Wing A" label for a complaint's
 * house (user-requested: say plainly which part is the house and which the
 * Row/Wing) — empty parts skipped. A type word is left off when the name
 * already starts with it. */
export function complaintPlace(c: ComplaintOut): string {
  const withWord = (word: string, value: string | null | undefined) =>
    value && word && !value.toLowerCase().startsWith(word.toLowerCase()) ? `${word} ${value}` : value;
  const kind = c.location_type === "ROW" ? "Row" : c.location_type === "WING" ? "Wing" : "";
  const unit = c.location_type === "ROW" ? "House" : c.location_type === "WING" ? "Flat" : "";
  return [withWord(unit, c.property_house_number), withWord(kind, c.location_name)].filter(Boolean).join(" · ") || "—";
}

export interface ComplaintCreateInput {
  property_id: string;
  category: string;
  title: string;
  description: string;
}

export interface ComplaintRatingOut {
  id: string;
  complaint_id: string;
  rated_by: string;
  manager_id: string;
  rating: number;
  created_at: string;
}

export const complaintsApi = {
  /** Offline-queue pilot (audit finding #3 — most writes bypassed
   * offlineQueue.ts; Complaints is first since a Resident is most
   * likely to be offline right when they want to raise one). Same
   * pattern as paymentsApi.submit: the idempotency_key already included
   * guarantees a safe replay once connectivity returns. */
  create: async (input: ComplaintCreateInput) => {
    const body = { ...input, idempotency_key: crypto.randomUUID() };
    try {
      return await apiClient.post<ComplaintOut>("/complaints", body);
    } catch (e) {
      const isNetworkError = !(e as { response?: unknown })?.response;
      if (isNetworkError && !navigator.onLine) {
        await enqueue("post", "/complaints", body);
        return { data: null, queued: true } as unknown as { data: ComplaintOut };
      }
      throw e;
    }
  },
  list: () => apiClient.get<ComplaintOut[]>("/complaints"),
  updateStatus: (id: string, status: ComplaintStatus) =>
    apiClient.patch<ComplaintOut>(`/complaints/${id}/status`, { status }),
  assign: (id: string, assignedTo: string) =>
    apiClient.post(`/complaints/${id}/assign`, { assigned_to: assignedTo }),
  /** One-time — a Resident can only rate their own complaint; a Sub-admin
   * can rate any complaint in their assigned Wing/Row scope or one they
   * raised themselves. Only once it's RESOLVED/CLOSED, and it can never
   * be changed afterward. */
  rate: (id: string, rating: number) => apiClient.post<ComplaintRatingOut>(`/complaints/${id}/rating`, { rating }),
};
