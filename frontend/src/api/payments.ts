import { apiClient } from "@/api/client";
import { enqueue } from "@/api/offlineQueue";
import type { Page } from "@/types/enums";
import type { MaintenanceDueStatus, PaymentMethod, PaymentStatus, ProofType } from "@/types/enums";

export interface MaintenanceDueOut {
  id: string;
  society_id: string;
  property_id: string;
  amount: number;
  due_date: string;
  status: MaintenanceDueStatus;
  billing_month: string;
  generated_at: string;
  penalty_enabled: boolean;
  penalty_per_day: number | null;
  penalty_waived: boolean;
  /** Who waived it and when — the audit trail for an Admin's "forgive
   * this penalty" decision. */
  penalty_waived_at: string | null;
  penalty_waived_by: string | null;
  /** Accrued as of now — 0 if penalty isn't enabled/waived/not yet overdue. */
  penalty_amount: number;
  /** amount + penalty_amount. */
  total_amount: number;
  /** User-requested: a vacant property (zero active Residents) has no
   * one who can submit a Payment — set when Admin instead recorded that
   * the owner paid in person (paymentsApi.markDuePaidManually). */
  manually_settled_at: string | null;
  manually_settled_by: string | null;
  manual_settlement_method: PaymentMethod | null;
  manual_settlement_note: string | null;
  /** Who actually handed over the money, and the Admin who recorded it.
   * Only filled in for Admin/Sub-admin (null for Manager/Resident), and
   * null on dues settled before these were recorded. */
  manual_settlement_payer_name?: string | null;
  manual_settlement_payer_mobile?: string | null;
  manually_settled_by_name?: string | null;
  /** A submitted payment for this due is waiting for Admin/Sub-admin approval. */
  has_pending_payment?: boolean;
}

/** Manager's Wing/Row outstanding-dues view — one row per still-PENDING
 * due across every property in a Wing/Row. No resident_id/name (Manager's
 * finance visibility is property-level only), but does carry
 * property_house_number since there's no per-property picker here to
 * already know which flat a bare property_id belongs to. */
export interface MaintenanceDueByLocationOut {
  id: string;
  property_id: string;
  property_house_number: string;
  billing_month: string;
  amount: number;
  due_date: string;
  status: MaintenanceDueStatus;
  penalty_amount: number;
  total_amount: number;
}

export interface PaymentOut {
  id: string;
  society_id: string;
  maintenance_due_id: string;
  property_id: string;
  resident_id: string;
  resident_name: string;
  property_house_number: string;
  payment_method: PaymentMethod;
  amount: number;
  /** How much of `amount` was a late-payment penalty (0 if none accrued). */
  penalty_amount: number;
  status: PaymentStatus;
  reference_number: string | null;
  paid_marked_at: string | null;
  approved_at: string | null;
  rejection_reason: string | null;
  created_at: string;
}

export interface SubmitPaymentInput {
  maintenance_due_id: string;
  payment_method: PaymentMethod;
  reference_number?: string;
  proof_type?: ProofType;
  proof_file_url?: string;
}

export interface WalletOut {
  id: string;
  resident_id: string;
  balance: number;
}

export interface RazorpayStatusOut {
  available: boolean;
}

export interface RazorpayOrderOut {
  razorpay_order_id: string;
  amount: number;
  currency: string;
  razorpay_key_id: string | null;
  maintenance_due_id: string;
}

export interface RazorpayVerifyInput {
  maintenance_due_id: string;
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}

export interface PaymentProofOut {
  id: string;
  payment_id: string;
  proof_type: ProofType;
  /** An authenticated API path (audit fix — no longer a public static
   * URL), e.g. "/payments/{id}/proofs/{proofId}/file". Not directly
   * usable as an <img src> — fetch it via apiClient (see
   * components/AuthenticatedImage.tsx), which attaches the bearer token. */
  file_url: string;
  uploaded_at: string;
  uploaded_by: string;
}

export const paymentsApi = {
  duesForProperty: (propertyId: string) =>
    apiClient.get<MaintenanceDueOut[]>(`/payments/maintenance-dues/by-property/${propertyId}`),
  /** Manager's Wing/Row outstanding view — every PENDING due across a
   * Wing/Row's properties in one call. */
  outstandingDuesByLocation: (locationId: string) =>
    apiClient.get<MaintenanceDueByLocationOut[]>(`/payments/maintenance-dues/by-location/${locationId}`),

  /** Section 37: if the request fails because we're offline, the write is
   * queued (src/api/offlineQueue.ts) instead of surfacing an error — the
   * idempotency_key already included guarantees a safe replay later. */
  submit: async (input: SubmitPaymentInput) => {
    const body = { ...input, idempotency_key: crypto.randomUUID() };
    try {
      return await apiClient.post<PaymentOut>("/payments", body);
    } catch (e) {
      const isNetworkError = !(e as { response?: unknown })?.response;
      if (isNetworkError && !navigator.onLine) {
        await enqueue("post", "/payments", body);
        return { data: null, queued: true } as unknown as { data: PaymentOut };
      }
      throw e;
    }
  },

  myWallet: () => apiClient.get<WalletOut>("/payments/wallet/me"),

  /** Razorpay is optional for a deployment (a society can launch on
   * Manual UPI/Cash alone) — check this before showing "Online" at all,
   * rather than offering it and failing. */
  razorpayStatus: () => apiClient.get<RazorpayStatusOut>("/payments/razorpay/status"),

  /** Real online payment (replaces the old MOCK_ONLINE free-pay hole) —
   * two calls, not one: an Order first (nothing persisted backend-side
   * until a real payment is verified — see razorpay_flow.py), then
   * verify once Razorpay Checkout actually completes. Neither goes
   * through the offline queue — a live gateway checkout can't be queued
   * for later the way a manual-proof submission can. */
  createRazorpayOrder: (maintenanceDueId: string) =>
    apiClient.post<RazorpayOrderOut>("/payments/razorpay/order", { maintenance_due_id: maintenanceDueId }),
  verifyRazorpayPayment: (input: RazorpayVerifyInput) =>
    apiClient.post<PaymentOut>("/payments/razorpay/verify", input),

  /** Section 14.2/14.3 — real multipart upload (audit fix: the payment
   * screen previously just asked for a pasted URL). Returns an opaque
   * storage key (not a fetchable URL — audit fix) to pass straight
   * through as SubmitPaymentIn.proof_file_url; never render it directly. */
  uploadProof: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiClient.post<{ file_url: string }>("/uploads/payment-proof", form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
  },

  proofs: (paymentId: string) => apiClient.get<PaymentProofOut[]>(`/payments/${paymentId}/proofs`),

  // --- Admin/Sub-admin (Section 13.2, 13.3, 27) ---
  /** occupiedAmount applies to a property with at least one active Owner/
   * Tenant link at generation time; vacantAmount to every other one — a
   * society always has some empty flats/houses alongside occupied ones.
   * dueDate is independent of billingMonth. penaltyEnabled is opt-in
   * (defaults off); when true, penaltyPerDay is required — a fixed
   * amount added per day once dueDate has passed, on top of the base
   * amount, until paid or an Admin waives it (waivePenalty below). */
  generateBills: (
    occupiedAmount: number, vacantAmount: number, billingMonth: string, dueDate: string,
    penaltyEnabled: boolean, penaltyPerDay?: number
  ) =>
    apiClient.post<MaintenanceDueOut[]>("/payments/maintenance-dues/generate", {
      occupied_amount: occupiedAmount, vacant_amount: vacantAmount, billing_month: billingMonth,
      due_date: dueDate, penalty_enabled: penaltyEnabled, penalty_per_day: penaltyEnabled ? penaltyPerDay : undefined,
    }),
  allDues: () => apiClient.get<MaintenanceDueOut[]>("/payments/maintenance-dues"),
  /** Admin-only — forgives an already-enabled penalty on this due;
   * idempotent, one-way (no "re-enable" from here). */
  waivePenalty: (dueId: string) =>
    apiClient.post<MaintenanceDueOut>(`/payments/maintenance-dues/${dueId}/waive-penalty`),
  /** User-requested: Admin's settlement path for a vacant property's due
   * — nobody can submit a Payment for it (submit_payment requires an
   * actively-linked Resident, which a vacant property never has). 409s
   * if the property actually has an active Resident. */
  markDuePaidManually: (
    dueId: string,
    body: {
      paymentMethod: Extract<PaymentMethod, "MANUAL_CASH" | "MANUAL_UPI">;
      payerName: string;
      payerMobile?: string;
      note?: string;
    },
  ) =>
    apiClient.post<MaintenanceDueOut>(`/payments/maintenance-dues/${dueId}/mark-paid-manually`, {
      payment_method: body.paymentMethod,
      payer_name: body.payerName,
      payer_mobile: body.payerMobile,
      note: body.note,
    }),
  list: (skip: number, limit: number) =>
    apiClient.get<Page<PaymentOut>>("/payments", { params: { skip, limit } }),
  pending: () => apiClient.get<PaymentOut[]>("/payments/pending"),
  approve: (paymentId: string) => apiClient.post<PaymentOut>(`/payments/${paymentId}/approve`),
  reject: (paymentId: string, rejectionReason: string) =>
    apiClient.post<PaymentOut>(`/payments/${paymentId}/reject`, { rejection_reason: rejectionReason }),
  correct: (paymentId: string, newAmount: number, reason: string) =>
    apiClient.post<{ correction_id: string; payment_id: string; old_amount: number; new_amount: number; difference: number }>(
      `/payments/${paymentId}/correct`, { new_amount: newAmount, reason }
    ),
};
