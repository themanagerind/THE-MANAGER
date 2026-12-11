import { apiClient } from "@/api/client";
import { enqueue } from "@/api/offlineQueue";
import type { HouseType, VisitorApprovalType, VisitorStatus, WalkInRequestStatus } from "@/types/enums";

export interface VisitorOut {
  id: string;
  society_id: string;
  property_id: string;
  resident_id: string;
  visitor_name: string;
  visitor_mobile: string | null;
  visit_date: string;
  status: VisitorStatus;
  purpose: string | null;
  approval_type: VisitorApprovalType;
  created_at: string;
}

export interface VisitorPreApproveInput {
  property_id: string;
  visitor_name: string;
  visitor_mobile?: string;
  visit_date: string;
  purpose?: string;
  /** ONE_TIME (default) — a single visit. ALL_TIME (user-requested) —
   * a recurring visitor (domestic help, driver): approved once, the
   * Guard can mark entry/exit any number of times after that. */
  approval_type?: VisitorApprovalType;
}

export interface Page<T> {
  items: T[];
  total: number;
  skip: number;
  limit: number;
}

/** Section 21 data-boundary — Guard's restricted projection of a visitor:
 * no resident/payment/wallet data, just what gate security needs.
 * currently_inside: for an ALL_TIME visitor, status never leaves PRE_
 * APPROVED/EXPECTED, so entry/exit button eligibility can't come from
 * status alone the way it can for ONE_TIME — use this instead. */
export interface GuardVisitorOut {
  id: string;
  property_house_number: string;
  visitor_name: string;
  visitor_mobile: string | null;
  visit_date: string;
  /** When this pre-approval/walk-in was actually logged (date + time) —
   * visit_date alone is just a day, no time of day. */
  created_at: string;
  status: VisitorStatus;
  approval_type: VisitorApprovalType;
  currently_inside: boolean;
}

export interface VisitorLogOut {
  id: string;
  visitor_id: string;
  guard_id: string;
  entry_at: string | null;
  exit_at: string | null;
  notes: string | null;
  has_photo: boolean;
  entry_latitude: number | null;
  entry_longitude: number | null;
  exit_latitude: number | null;
  exit_longitude: number | null;
}

export interface WalkInRequestOut {
  id: string;
  property_house_number: string;
  visitor_name: string;
  status: WalkInRequestStatus;
  created_at: string;
  has_photo: boolean;
  visitor_mobile?: string | null;
  /** When a still-waiting request stops ringing and becomes EXPIRED. */
  expires_at?: string | null;
  resolved_at?: string | null;
}

/** How each walk-in outcome reads in the bell, the Resident's list and
 * the Guard's walk-in history. */
export const WALK_IN_STATUS_LABEL: Record<WalkInRequestStatus, string> = {
  PENDING: "Waiting",
  ALLOWED: "Allowed",
  DENIED: "Denied",
  EXPIRED: "No answer",
};

/** One dropdown option for the Guard's walk-in form — see GuardFlatListOut. */
export interface GuardFlatOut {
  property_id: string;
  house_number: string;
  requires_pre_approval_warning: boolean;
}

/** User-requested: the walk-in form's house/flat-number field is a
 * dropdown sourced from this, not free-typed text. structure_type says
 * whether to label it "Flat number" (FLAT) or "House number" (BUNGALOW);
 * each flat's visitor rule is already computed, so picking one shows the
 * rule immediately with no further lookup. */
export interface GuardFlatListOut {
  structure_type: HouseType;
  flats: GuardFlatOut[];
}

/** Best-effort — resolves with undefined (never rejects) if geolocation
 * is unsupported, denied, or too slow; callers simply omit the fields. */
function getCurrentCoords(timeoutMs = 4000): Promise<{ latitude: number; longitude: number } | undefined> {
  return new Promise((resolve) => {
    if (!("geolocation" in navigator)) {
      resolve(undefined);
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ latitude: pos.coords.latitude, longitude: pos.coords.longitude }),
      () => resolve(undefined),
      { timeout: timeoutMs },
    );
  });
}

async function entryExitFormData(photo?: File | null): Promise<FormData> {
  const formData = new FormData();
  const coords = await getCurrentCoords();
  if (coords) {
    formData.append("latitude", String(coords.latitude));
    formData.append("longitude", String(coords.longitude));
  }
  if (photo) formData.append("photo", photo);
  return formData;
}

export const visitorsApi = {
  /** Offline-queue rollout (third write converted after Complaints and
   * Amenity bookings) — same pattern as paymentsApi.submit: the
   * idempotency_key already included guarantees a safe replay once
   * connectivity returns. Guard's entry/exit/walk-in endpoints below
   * are multipart (photo upload) and are NOT queued — out of scope for
   * this pass. */
  preApprove: async (input: VisitorPreApproveInput) => {
    const body = { ...input, idempotency_key: crypto.randomUUID() };
    try {
      return await apiClient.post<VisitorOut>("/visitors", body);
    } catch (e) {
      const isNetworkError = !(e as { response?: unknown })?.response;
      if (isNetworkError && !navigator.onLine) {
        await enqueue("post", "/visitors", body);
        return { data: null, queued: true } as unknown as { data: VisitorOut };
      }
      throw e;
    }
  },
  mine: (skip = 0, limit = 20) =>
    apiClient.get<Page<VisitorOut>>("/visitors/mine", { params: { skip, limit } }),
  updateStatus: (id: string, status: Extract<VisitorStatus, "EXPECTED" | "CANCELLED">) =>
    apiClient.patch<VisitorOut>(`/visitors/${id}/status`, null, { params: { new_status: status } }),
  /** Admin/Sub-admin — every visitor in the society (Sub-admin scoped
   * server-side to their assigned Wing/Row). */
  list: (skip = 0, limit = 20) => apiClient.get<Page<VisitorOut>>("/visitors", { params: { skip, limit } }),
  /** Guard's gate view — every visitor across the society, restricted
   * projection (Section 21), no pagination (list is small/live). */
  guardView: () => apiClient.get<GuardVisitorOut[]>("/visitors/guard-view"),
  /** Only valid from PRE_APPROVED/EXPECTED (or, for ALL_TIME, not
   * already inside) — backend 409s otherwise. photo/location (user-
   * requested) are both best-effort and never block the entry. */
  markEntry: async (id: string, photo?: File | null) =>
    apiClient.post<GuardVisitorOut>(`/visitors/${id}/entry`, await entryExitFormData(photo)),
  /** Only valid from ENTERED (or, for ALL_TIME, currently inside) —
   * backend 409s otherwise. */
  markExit: async (id: string) =>
    apiClient.post<GuardVisitorOut>(`/visitors/${id}/exit`, await entryExitFormData()),
  /** Every visit for one Visitor — each visit's own photo/coordinates
   * (an ALL_TIME visitor accumulates one log row per visit). */
  logs: (visitorId: string) => apiClient.get<VisitorLogOut[]>(`/visitors/${visitorId}/logs`),
  logPhotoUrl: (visitorId: string, logId: string) => `/visitors/${visitorId}/logs/${logId}/photo`,

  /** User-requested "bell": Guard logs a walk-in visitor with no prior
   * Resident pre-approval — name + flat number + optional mobile number,
   * optional live-camera photo + GPS fix. Every active Resident on that
   * flat gets a repeated Allow/Deny push until one responds or it
   * expires (unless the flat allows all visitors — see
   * createWalkIn's backend counterpart). */
  createWalkIn: async (houseNumber: string, visitorName: string, visitorMobile?: string, photo?: File | null) => {
    const formData = await entryExitFormData(photo);
    formData.append("house_number", houseNumber);
    formData.append("visitor_name", visitorName);
    if (visitorMobile) formData.append("visitor_mobile", visitorMobile);
    return apiClient.post<WalkInRequestOut>("/visitors/walk-in", formData);
  },
  /** Guard's gate dashboard polls this — no push to the Guard side. */
  pollWalkIn: (requestId: string) => apiClient.get<WalkInRequestOut>(`/visitors/walk-in/${requestId}`),
  /** Resident: walk-ins waiting at the gate for their flat(s). */
  pendingWalkIns: () => apiClient.get<WalkInRequestOut[]>("/visitors/walk-in/pending-for-me"),
  /** Guard: every walk-in at this gate, newest first, with its outcome. */
  walkInHistory: (skip = 0, limit = 20) =>
    apiClient.get<Page<WalkInRequestOut>>("/visitors/walk-in/history", { params: { skip, limit } }),
  /** User-requested: source for the walk-in form's house/flat-number
   * dropdown (replaces free-typing a house number), with each flat's
   * visitor rule already computed. */
  guardFlats: () => apiClient.get<GuardFlatListOut>("/visitors/guard-flats"),
  walkInPhotoUrl: (requestId: string) => `/visitors/walk-in/${requestId}/photo`,
  /** Logged-in fallback — used by the in-app notification list if the
   * Resident never saw (or already dismissed) the push. */
  respondToWalkIn: (requestId: string, decision: "ALLOW" | "DENY") =>
    apiClient.post(`/visitors/walk-in/${requestId}/respond`, { decision }),
};
