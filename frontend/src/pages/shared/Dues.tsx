import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { paymentsApi, type MaintenanceDueOut, type PaymentOut } from "@/api/payments";
import { propertiesApi } from "@/api/properties";
import { locationsApi } from "@/api/societies";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { AuthenticatedImage } from "@/components/AuthenticatedImage";
import { Badge } from "@/components/Badge";
import { Table } from "@/components/Table";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";

/**
 * Shared by Admin (/admin/dues) and Sub-admin (/subadmin/dues) — approve,
 * reject and correct are open to both roles server-side, with a Sub-admin's
 * results already scoped to their Wing/Row by the API. Monthly bill
 * generation is Admin-only (Section 13.2), so `canGenerateBills` hides
 * that action rather than showing a button that would 403 for a Sub-admin.
 */
export function DuesPage({ canGenerateBills }: { canGenerateBills: boolean }) {
  const queryClient = useQueryClient();
  const [generating, setGenerating] = useState(false);
  const [rejecting, setRejecting] = useState<PaymentOut | null>(null);
  const [correcting, setCorrecting] = useState<PaymentOut | null>(null);
  const [viewingProof, setViewingProof] = useState<PaymentOut | null>(null);
  const [settlingManually, setSettlingManually] = useState<MaintenanceDueOut | null>(null);
  const [page, setPage] = useState(0);
  const pageSize = 20;

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["dues", "payments"] });
    void queryClient.invalidateQueries({ queryKey: ["dues", "maintenance-dues"] });
  };

  const pendingQuery = useQuery({
    queryKey: ["dues", "payments", "pending"],
    queryFn: () => paymentsApi.pending().then((r) => r.data),
  });

  const allQuery = useQuery({
    queryKey: ["dues", "payments", "all", page],
    queryFn: () => paymentsApi.list(page * pageSize, pageSize).then((r) => r.data),
  });

  const duesQueryKey = ["dues", "maintenance-dues", "all"];
  const duesQuery = useQuery({
    queryKey: duesQueryKey,
    queryFn: () => paymentsApi.allDues().then((r) => r.data),
  });
  const propertiesQuery = useQuery({
    queryKey: ["dues", "properties"],
    queryFn: () => propertiesApi.list().then((r) => r.data),
  });
  const houseNumberFor = (propertyId: string) =>
    propertiesQuery.data?.find((p) => p.id === propertyId)?.house_number ?? "—";
  const isVacant = (propertyId: string) =>
    propertiesQuery.data?.find((p) => p.id === propertyId)?.is_occupied === false;

  // User-requested: "All maintenance dues" used to list every property in
  // the society at once, which reads as an overwhelming wall for anything
  // but a tiny society. A dropdown now narrows it to one Wing/Row at a
  // time — same "default to one, switch via dropdown" shape already used
  // for StructureDiagram, rather than a "show everything" toggle.
  const locationsQuery = useQuery({
    queryKey: ["dues", "locations"],
    queryFn: () => locationsApi.list().then((r) => r.data),
  });
  const sortedLocations = [...(locationsQuery.data ?? [])].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" })
  );
  const [selectedLocationId, setSelectedLocationId] = useState<string | null>(null);
  const appliedDefaultLocationRef = useRef(false);
  useEffect(() => {
    if (appliedDefaultLocationRef.current || sortedLocations.length === 0) return;
    setSelectedLocationId(sortedLocations[0].id);
    appliedDefaultLocationRef.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locationsQuery.data]);
  const locationIdFor = (propertyId: string) =>
    propertiesQuery.data?.find((p) => p.id === propertyId)?.location_id;
  const visibleDues = (duesQuery.data ?? []).filter(
    (d) => !selectedLocationId || locationIdFor(d.property_id) === selectedLocationId
  );

  const approve = useMutation({
    mutationFn: (id: string) => paymentsApi.approve(id),
    onSuccess: invalidateAll,
  });

  const waivePenalty = useMutation({
    mutationFn: (dueId: string) => paymentsApi.waivePenalty(dueId),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: duesQueryKey }),
  });

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-xl font-semibold text-navy">MONTHLY MAINTENANCE</h1>
        {canGenerateBills && <Button onClick={() => setGenerating(true)}>Generate monthly bills</Button>}
      </div>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Pending approval</h2>
        {pendingQuery.isLoading && <Loader />}
        {pendingQuery.isError && <ErrorState message="Couldn't load pending payments." onRetry={() => pendingQuery.refetch()} />}
        {pendingQuery.data && pendingQuery.data.length === 0 && <EmptyState title="No payments awaiting approval" />}
        {pendingQuery.data && pendingQuery.data.length > 0 && (
          <Table<PaymentOut>
            keyFor={(p) => p.id}
            columns={[
              { header: "Property", render: (p) => p.property_house_number },
              { header: "Resident", render: (p) => p.resident_name },
              { header: "Amount", render: (p) => `₹${p.amount.toLocaleString("en-IN")}` },
              { header: "Method", render: (p) => p.payment_method },
              { header: "Reference", render: (p) => p.reference_number ?? "—" },
              {
                header: "",
                render: (p) => (
                  <div className="flex gap-2 justify-end">
                    {p.payment_method !== "MOCK_ONLINE" && p.payment_method !== "RAZORPAY" && (
                      <Button variant="secondary" onClick={() => setViewingProof(p)}>View proof</Button>
                    )}
                    <Button variant="secondary" onClick={() => setRejecting(p)}>Reject</Button>
                    <Button loading={approve.isPending} onClick={() => approve.mutate(p.id)}>Approve</Button>
                  </div>
                ),
              },
            ]}
            rows={pendingQuery.data}
          />
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">All maintenance dues</h2>
        {duesQuery.isLoading && <Loader />}
        {duesQuery.isError && <ErrorState message="Couldn't load dues." onRetry={() => duesQuery.refetch()} />}
        {duesQuery.data && duesQuery.data.length === 0 && <EmptyState title="No bills generated yet" />}
        {duesQuery.data && duesQuery.data.length > 0 && sortedLocations.length > 0 && (
          <div className="max-w-xs">
            <label className="block text-xs text-navy-muted mb-1">Wing / Row</label>
            <select
              value={selectedLocationId ?? ""}
              onChange={(e) => setSelectedLocationId(e.target.value)}
              className="w-full px-3 py-1.5 border border-line rounded text-sm bg-white focus:border-navy"
            >
              {sortedLocations.map((l) => (
                <option key={l.id} value={l.id}>{l.name}</option>
              ))}
            </select>
          </div>
        )}
        {duesQuery.data && duesQuery.data.length > 0 && visibleDues.length === 0 && (
          <EmptyState title="No dues for this Wing/Row" />
        )}
        {visibleDues.length > 0 && (
          <Table<MaintenanceDueOut>
            keyFor={(d) => d.id}
            columns={[
              { header: "Property", render: (d) => houseNumberFor(d.property_id) },
              {
                header: "Month",
                render: (d) => new Date(d.billing_month).toLocaleDateString("en-IN", { month: "short", year: "numeric" }),
              },
              { header: "Amount", render: (d) => `₹${d.amount.toLocaleString("en-IN")}` },
              {
                header: "Penalty",
                render: (d) =>
                  !d.penalty_enabled ? (
                    "—"
                  ) : d.penalty_waived ? (
                    <span className="text-xs text-navy-muted">
                      Waived{d.penalty_waived_at && ` on ${new Date(d.penalty_waived_at).toLocaleDateString("en-IN")}`}
                    </span>
                  ) : d.penalty_amount > 0 ? (
                    `₹${d.penalty_amount.toLocaleString("en-IN")}`
                  ) : (
                    "₹0"
                  ),
              },
              { header: "Total", render: (d) => `₹${d.total_amount.toLocaleString("en-IN")}` },
              { header: "Due date", render: (d) => new Date(d.due_date).toLocaleDateString("en-IN") },
              {
                header: "Status",
                render: (d) => (
                  <div className="space-y-1">
                    <Badge status={d.status}>{d.status}</Badge>
                    {d.manually_settled_at && (
                      <div className="text-xs text-navy-muted space-y-0.5">
                        <p>
                          Settled manually ({d.manual_settlement_method === "MANUAL_CASH" ? "Cash" : "UPI"}) on{" "}
                          {new Date(d.manually_settled_at).toLocaleDateString("en-IN")}
                        </p>
                        {d.manual_settlement_payer_name && (
                          <p>
                            Paid by {d.manual_settlement_payer_name}
                            {d.manual_settlement_payer_mobile ? ` (${d.manual_settlement_payer_mobile})` : ""}
                          </p>
                        )}
                        {d.manually_settled_by_name && <p>Recorded by {d.manually_settled_by_name}</p>}
                        {d.manual_settlement_note && <p>Note: {d.manual_settlement_note}</p>}
                      </div>
                    )}
                  </div>
                ),
              },
              {
                header: "",
                render: (d) => (
                  <div className="flex gap-2 justify-end">
                    {canGenerateBills && d.status === "PENDING" && d.penalty_enabled && !d.penalty_waived && d.penalty_amount > 0 && (
                      <Button
                        variant="secondary"
                        loading={waivePenalty.isPending && waivePenalty.variables === d.id}
                        onClick={() => waivePenalty.mutate(d.id)}
                      >
                        Waive penalty
                      </Button>
                    )}
                    {canGenerateBills && d.status === "PENDING" && isVacant(d.property_id) && (
                      <Button variant="secondary" onClick={() => setSettlingManually(d)}>
                        Mark paid (vacant)
                      </Button>
                    )}
                  </div>
                ),
              },
            ]}
            rows={visibleDues}
          />
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">All payments</h2>
        {allQuery.isLoading && <Loader />}
        {allQuery.isError && <ErrorState message="Couldn't load payments." onRetry={() => allQuery.refetch()} />}
        {allQuery.data && allQuery.data.items.length === 0 && <EmptyState title="No payments yet" />}
        {allQuery.data && allQuery.data.items.length > 0 && (
          <>
            <Table<PaymentOut>
              keyFor={(p) => p.id}
              columns={[
                { header: "Property", render: (p) => p.property_house_number },
                { header: "Resident", render: (p) => p.resident_name },
                { header: "Amount", render: (p) => `₹${p.amount.toLocaleString("en-IN")}` },
                { header: "Method", render: (p) => p.payment_method },
                { header: "Status", render: (p) => <Badge status={p.status}>{p.status}</Badge> },
                { header: "Created", render: (p) => new Date(p.created_at).toLocaleDateString("en-IN") },
                {
                  header: "",
                  render: (p) =>
                    p.status === "PAID" ? (
                      <Button variant="secondary" onClick={() => setCorrecting(p)}>Correct</Button>
                    ) : null,
                },
              ]}
              rows={allQuery.data.items}
            />
            <div className="flex items-center justify-between text-sm text-navy-muted">
              <span>
                {page * pageSize + 1}–{Math.min((page + 1) * pageSize, allQuery.data.total)} of {allQuery.data.total}
              </span>
              <div className="flex gap-2">
                <Button variant="secondary" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</Button>
                <Button
                  variant="secondary"
                  disabled={(page + 1) * pageSize >= allQuery.data.total}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </section>

      {generating && (
        <GenerateBillsModal
          onClose={() => setGenerating(false)}
          onSuccess={() => {
            setGenerating(false);
            invalidateAll();
          }}
        />
      )}

      {rejecting && (
        <RejectModal
          payment={rejecting}
          onClose={() => setRejecting(null)}
          onSuccess={() => {
            setRejecting(null);
            invalidateAll();
          }}
        />
      )}

      {correcting && (
        <CorrectModal
          payment={correcting}
          onClose={() => setCorrecting(null)}
          onSuccess={() => {
            setCorrecting(null);
            invalidateAll();
          }}
        />
      )}

      {viewingProof && (
        <ProofModal payment={viewingProof} onClose={() => setViewingProof(null)} />
      )}

      {settlingManually && (
        <ManualSettlementModal
          due={settlingManually}
          houseNumber={houseNumberFor(settlingManually.property_id)}
          onClose={() => setSettlingManually(null)}
          onSuccess={() => {
            setSettlingManually(null);
            invalidateAll();
          }}
        />
      )}
    </div>
  );
}

function ProofModal({ payment, onClose }: { payment: PaymentOut; onClose: () => void }) {
  const proofsQuery = useQuery({
    queryKey: ["dues", "payments", payment.id, "proofs"],
    queryFn: () => paymentsApi.proofs(payment.id).then((r) => r.data),
  });

  return (
    <Modal open onClose={onClose} title={`Proof — ₹${payment.amount.toLocaleString("en-IN")}`}>
      <div className="space-y-4">
        {proofsQuery.isLoading && <Loader />}
        {proofsQuery.isError && <ErrorState message="Couldn't load proof." onRetry={() => proofsQuery.refetch()} />}
        {proofsQuery.data && proofsQuery.data.length === 0 && <EmptyState title="No proof on file for this payment" />}
        {proofsQuery.data?.map((proof) => (
          <div key={proof.id} className="space-y-1">
            <p className="text-xs text-navy-muted">
              {proof.proof_type === "UPI_SCREENSHOT" ? "UPI screenshot" : "Cash receipt"} · uploaded{" "}
              {new Date(proof.uploaded_at).toLocaleString("en-IN")}
            </p>
            <AuthenticatedImage src={proof.file_url} alt="Payment proof" className="max-h-96 rounded border border-line" />
          </div>
        ))}
        <div className="flex justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Close</Button>
        </div>
      </div>
    </Modal>
  );
}

function GenerateBillsModal({ onClose, onSuccess }: { onClose: () => void; onSuccess: () => void }) {
  const today = new Date();
  const defaultMonth = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-01`;
  const [occupiedAmount, setOccupiedAmount] = useState("");
  const [vacantAmount, setVacantAmount] = useState("");
  const [billingMonth, setBillingMonth] = useState(defaultMonth);
  const [dueDate, setDueDate] = useState(defaultMonth);
  const [penaltyEnabled, setPenaltyEnabled] = useState(false);
  const [penaltyPerDay, setPenaltyPerDay] = useState("");
  const [error, setError] = useState<string | null>(null);

  const generate = useMutation({
    mutationFn: () =>
      paymentsApi.generateBills(
        Number(occupiedAmount), Number(vacantAmount), billingMonth, dueDate,
        penaltyEnabled, penaltyEnabled ? Number(penaltyPerDay) : undefined
      ),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not generate bills.")),
  });

  const canSubmit =
    !!occupiedAmount && Number(occupiedAmount) >= 0 &&
    !!vacantAmount && Number(vacantAmount) >= 0 &&
    !!dueDate &&
    (!penaltyEnabled || (!!penaltyPerDay && Number(penaltyPerDay) > 0));

  return (
    <Modal open onClose={onClose} title="Generate monthly bills">
      <div className="space-y-4">
        <p className="text-xs text-navy-muted">
          Section 13.2: creates one bill per active property, society-wide, for the given month — occupied flats/
          houses get one amount, vacant ones another.
        </p>
        <Input
          label="Occupied flats/houses — amount (₹)"
          type="number"
          value={occupiedAmount}
          onChange={(e) => setOccupiedAmount(e.target.value)}
        />
        <Input
          label="Vacant flats/houses — amount (₹)"
          type="number"
          value={vacantAmount}
          onChange={(e) => setVacantAmount(e.target.value)}
        />
        <Input
          label="Billing month"
          type="date"
          value={billingMonth}
          onChange={(e) => setBillingMonth(e.target.value)}
        />
        <Input
          label="Due date"
          type="date"
          value={dueDate}
          onChange={(e) => setDueDate(e.target.value)}
        />

        <label className="flex items-center gap-2 text-sm text-ink">
          <input
            type="checkbox"
            checked={penaltyEnabled}
            onChange={(e) => setPenaltyEnabled(e.target.checked)}
          />
          Apply a late-payment penalty after the due date
        </label>
        {penaltyEnabled && (
          <Input
            label="Penalty per day, after due date (₹)"
            type="number"
            value={penaltyPerDay}
            onChange={(e) => setPenaltyPerDay(e.target.value)}
          />
        )}

        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={generate.isPending} disabled={!canSubmit} onClick={() => generate.mutate()}>
            Generate
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function ManualSettlementModal({
  due, houseNumber, onClose, onSuccess,
}: { due: MaintenanceDueOut; houseNumber: string; onClose: () => void; onSuccess: () => void }) {
  const [method, setMethod] = useState<"MANUAL_CASH" | "MANUAL_UPI">("MANUAL_CASH");
  const [payerName, setPayerName] = useState("");
  const [payerMobile, setPayerMobile] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const mobileDigits = payerMobile.trim();
  const mobileInvalid = mobileDigits !== "" && !/^[0-9]{10}$/.test(mobileDigits);
  const canSubmit = payerName.trim() !== "" && !mobileInvalid;

  const settle = useMutation({
    mutationFn: () =>
      paymentsApi.markDuePaidManually(due.id, {
        paymentMethod: method,
        payerName: payerName.trim(),
        payerMobile: mobileDigits || undefined,
        note: note.trim() || undefined,
      }),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not mark this due as paid.")),
  });

  return (
    <Modal open onClose={onClose} title={`Mark paid — ${houseNumber}`}>
      <div className="space-y-4">
        <p className="text-xs text-navy-muted">
          This flat/house is vacant — no Resident can submit a payment for it. Use this only when the owner has
          actually paid you in person (cash/UPI); it records ₹{due.total_amount.toLocaleString("en-IN")} as
          received and marks this due PAID right away.
        </p>
        <div>
          <label className="block text-sm text-navy-muted mb-1">How was it paid?</label>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setMethod("MANUAL_CASH")}
              className={`flex-1 rounded border px-3 py-2 text-sm ${
                method === "MANUAL_CASH" ? "border-navy bg-navy/5 text-navy font-medium" : "border-line text-navy-muted"
              }`}
            >
              Cash
            </button>
            <button
              type="button"
              onClick={() => setMethod("MANUAL_UPI")}
              className={`flex-1 rounded border px-3 py-2 text-sm ${
                method === "MANUAL_UPI" ? "border-navy bg-navy/5 text-navy font-medium" : "border-line text-navy-muted"
              }`}
            >
              UPI
            </button>
          </div>
        </div>
        <Input
          label="Paid by (name)"
          value={payerName}
          onChange={(e) => setPayerName(e.target.value)}
          placeholder="e.g. Ravi Sharma (owner)"
          maxLength={150}
          required
        />
        <Input
          label="Payer's mobile (optional)"
          value={payerMobile}
          onChange={(e) => setPayerMobile(e.target.value.replace(/[^0-9]/g, ""))}
          inputMode="numeric"
          maxLength={10}
          placeholder="10-digit mobile number"
          error={mobileInvalid ? "Enter a 10-digit mobile number" : undefined}
        />
        <Input label="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Collected from owner at the gate" />
        {!payerName.trim() && <p className="text-xs text-navy-muted">Enter who paid to continue.</p>}
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={settle.isPending} disabled={!canSubmit} onClick={() => settle.mutate()}>Mark as paid</Button>
        </div>
      </div>
    </Modal>
  );
}

function RejectModal({
  payment, onClose, onSuccess,
}: { payment: PaymentOut; onClose: () => void; onSuccess: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const reject = useMutation({
    mutationFn: () => paymentsApi.reject(payment.id, reason),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not reject payment.")),
  });

  return (
    <Modal open onClose={onClose} title={`Reject payment — ₹${payment.amount.toLocaleString("en-IN")}`}>
      <div className="space-y-4">
        <Input label="Rejection reason" value={reason} onChange={(e) => setReason(e.target.value)} />
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="danger" loading={reject.isPending} disabled={!reason.trim()} onClick={() => reject.mutate()}>
            Reject
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function CorrectModal({
  payment, onClose, onSuccess,
}: { payment: PaymentOut; onClose: () => void; onSuccess: () => void }) {
  const [newAmount, setNewAmount] = useState(String(payment.amount));
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const correct = useMutation({
    mutationFn: () => paymentsApi.correct(payment.id, Number(newAmount), reason),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not correct payment.")),
  });

  return (
    <Modal open onClose={onClose} title="Correct payment">
      <div className="space-y-4">
        <p className="text-xs text-navy-muted">
          Section 13.3/49.3: this records a correction event — it never overwrites the original payment history.
        </p>
        <Input label="New amount (₹)" type="number" value={newAmount} onChange={(e) => setNewAmount(e.target.value)} />
        <Input label="Reason (mandatory)" value={reason} onChange={(e) => setReason(e.target.value)} />
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            loading={correct.isPending}
            disabled={!reason.trim() || !newAmount || Number(newAmount) <= 0}
            onClick={() => correct.mutate()}
          >
            Save correction
          </Button>
        </div>
      </div>
    </Modal>
  );
}
