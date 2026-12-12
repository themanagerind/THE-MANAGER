import { useEffect, useState } from "react";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { useActiveProperty } from "@/hooks/useActiveProperty";
import { paymentsApi, type MaintenanceDueOut } from "@/api/payments";
import { openRazorpayCheckout } from "@/payments/razorpayCheckout";
import { PropertySelector } from "@/components/PropertySelector";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { Table } from "@/components/Table";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import type { PaymentMethod, ProofType } from "@/types/enums";

export function ResidentDues() {
  const { activePropertyId, setActivePropertyId, options, hasMultipleProperties, isLoading: propsLoading } = useActiveProperty();
  const queryClient = useQueryClient();
  const [payingDue, setPayingDue] = useState<MaintenanceDueOut | null>(null);

  const duesQuery = useQuery({
    queryKey: ["dues", activePropertyId],
    queryFn: () => paymentsApi.duesForProperty(activePropertyId!).then((r) => r.data),
    enabled: !!activePropertyId,
  });

  if (propsLoading) return <Loader />;
  if (options.length === 0) return <EmptyState title="No linked property yet" />;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-xl font-semibold text-navy">MONTHLY MAINTENANCE</h1>
        {hasMultipleProperties && (
          <PropertySelector properties={options} activePropertyId={activePropertyId} onChange={setActivePropertyId} />
        )}
      </div>

      {duesQuery.isLoading && <Loader />}
      {duesQuery.isError && <ErrorState message="Couldn't load dues." onRetry={() => duesQuery.refetch()} />}
      {duesQuery.data && duesQuery.data.length === 0 && (
        <EmptyState title="No dues yet" description="Bills your Admin generates will appear here." />
      )}
      {duesQuery.data && duesQuery.data.length > 0 && (
        <Table<MaintenanceDueOut>
          keyFor={(d) => d.id}
          columns={[
            { header: "Month", render: (d) => new Date(d.billing_month).toLocaleDateString("en-IN", { month: "long", year: "numeric" }) },
            { header: "Due date", render: (d) => new Date(d.due_date).toLocaleDateString("en-IN") },
            {
              header: "Amount",
              render: (d) =>
                d.penalty_amount > 0 ? (
                  <span>
                    ₹{d.total_amount.toLocaleString("en-IN")}{" "}
                    <span className="text-xs text-danger">(incl. ₹{d.penalty_amount.toLocaleString("en-IN")} penalty)</span>
                  </span>
                ) : (
                  `₹${d.amount.toLocaleString("en-IN")}`
                ),
            },
            {
              header: "Status",
              render: (d) =>
                d.has_pending_payment ? (
                  <div>
                    <Badge status="PENDING_APPROVAL">Waiting for approval</Badge>
                    <p className="text-xs text-navy-muted mt-1">Your payment was sent — the Admin/Sub-admin will approve it.</p>
                  </div>
                ) : (
                  <Badge status={d.status}>{d.status}</Badge>
                ),
            },
            {
              header: "",
              render: (d) =>
                d.status === "PENDING" && !d.has_pending_payment ? (
                  <Button variant="secondary" onClick={() => setPayingDue(d)}>
                    Pay
                  </Button>
                ) : null,
            },
          ]}
          rows={duesQuery.data}
        />
      )}

      {payingDue && (
        <PaymentModal
          due={payingDue}
          onClose={() => setPayingDue(null)}
          onSuccess={() => {
            setPayingDue(null);
            void queryClient.invalidateQueries({ queryKey: ["dues", activePropertyId] });
            void queryClient.invalidateQueries({ queryKey: ["wallet", "me"] });
          }}
        />
      )}
    </div>
  );
}

function PaymentModal({ due, onClose, onSuccess }: { due: MaintenanceDueOut; onClose: () => void; onSuccess: () => void }) {
  const [method, setMethod] = useState<PaymentMethod>("RAZORPAY");
  const [referenceNumber, setReferenceNumber] = useState("");
  const [proofFile, setProofFile] = useState<File | null>(null);
  const [proofPreviewUrl, setProofPreviewUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Razorpay is optional for a deployment (a society can launch on Manual
  // UPI/Cash alone) — hide "Online" entirely rather than offer it and
  // fail once clicked.
  const razorpayStatusQuery = useQuery({
    queryKey: ["payments", "razorpay-status"],
    queryFn: () => paymentsApi.razorpayStatus().then((r) => r.data),
  });
  const onlineAvailable = razorpayStatusQuery.data?.available ?? true; // optimistic until known
  useEffect(() => {
    if (razorpayStatusQuery.data && !razorpayStatusQuery.data.available && method === "RAZORPAY") {
      setMethod("MANUAL_UPI");
    }
  }, [razorpayStatusQuery.data, method]);

  function onFileSelected(file: File | null) {
    setProofFile(file);
    setProofPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return file ? URL.createObjectURL(file) : null;
    });
  }

  const isManual = method === "MANUAL_UPI" || method === "MANUAL_CASH";

  const submit = useMutation({
    mutationFn: async () => {
      if (method === "RAZORPAY") {
        // Three steps, not one call: create an Order (nothing persisted
        // backend-side yet), open Razorpay's own Checkout for the actual
        // payment, then verify what it hands back. Replaces the old
        // MOCK_ONLINE single-call "pay" that collected no real money.
        const { data: order } = await paymentsApi.createRazorpayOrder(due.id);
        if (!order.razorpay_key_id) {
          throw new Error("Online payment isn't set up yet for this society — pay by UPI or cash instead.");
        }
        const result = await openRazorpayCheckout({
          keyId: order.razorpay_key_id,
          orderId: order.razorpay_order_id,
          amountRupees: order.amount,
          currency: order.currency,
        });
        const { data } = await paymentsApi.verifyRazorpayPayment({
          maintenance_due_id: due.id,
          razorpay_order_id: result.razorpay_order_id,
          razorpay_payment_id: result.razorpay_payment_id,
          razorpay_signature: result.razorpay_signature,
        });
        return data;
      }

      const proofType: ProofType | undefined = method === "MANUAL_UPI" ? "UPI_SCREENSHOT" : "CASH_RECEIPT";

      // Section 14.2/14.3: upload the actual image first (audit fix — this
      // used to be a pasted URL with no real upload behind it), then
      // submit the payment referencing the returned file_url.
      let proofFileUrl: string | undefined;
      if (proofFile) {
        const { data } = await paymentsApi.uploadProof(proofFile);
        proofFileUrl = data.file_url;
      }

      const { data } = await paymentsApi.submit({
        maintenance_due_id: due.id,
        payment_method: method,
        reference_number: referenceNumber || undefined,
        proof_type: proofType,
        proof_file_url: proofFileUrl,
      });
      return data;
    },
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Payment could not be submitted.")),
  });

  const canSubmit = !isManual || !!proofFile;

  return (
    <Modal open onClose={onClose} title={`Pay ₹${due.total_amount.toLocaleString("en-IN")}`}>
      <div className="space-y-4">
        {due.penalty_amount > 0 && (
          <p className="text-xs text-danger">
            Includes a ₹{due.penalty_amount.toLocaleString("en-IN")} late-payment penalty (base amount ₹
            {due.amount.toLocaleString("en-IN")}).
          </p>
        )}
        <div>
          <label className="block text-sm text-navy-muted mb-1">Payment method</label>
          <div className="flex gap-2">
            {([
              ...(onlineAvailable ? [{ value: "RAZORPAY", label: "Online" }] : []),
              { value: "MANUAL_UPI", label: "UPI" },
              { value: "MANUAL_CASH", label: "Cash" },
            ] as { value: PaymentMethod; label: string }[]).map((opt) => (
              <button
                key={opt.value}
                onClick={() => setMethod(opt.value)}
                className={`px-3 py-1.5 rounded text-sm border ${
                  method === opt.value ? "bg-navy text-white border-navy" : "border-line text-navy-muted"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {isManual && (
          <>
            <Input
              label="Reference number (optional)"
              value={referenceNumber}
              onChange={(e) => setReferenceNumber(e.target.value)}
            />
            <div>
              <label className="block text-sm text-navy-muted mb-1">
                {method === "MANUAL_UPI" ? "UPI payment screenshot" : "Cash receipt photo"}
              </label>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                capture="environment"
                onChange={(e) => onFileSelected(e.target.files?.[0] ?? null)}
                className="block w-full text-sm text-navy-muted file:mr-3 file:px-3 file:py-1.5 file:rounded file:border file:border-line file:bg-white file:text-navy file:text-sm"
              />
              {proofPreviewUrl && (
                <img
                  src={proofPreviewUrl}
                  alt="Payment proof preview"
                  className="mt-2 max-h-40 rounded border border-line"
                />
              )}
            </div>
            <p className="text-xs text-navy-muted">
              Proof is required for {method === "MANUAL_UPI" ? "UPI" : "cash"} payments before an Admin/Sub-admin can approve it.
            </p>
          </>
        )}

        {error && <p className="text-sm text-danger">{error}</p>}

        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={submit.isPending} disabled={!canSubmit} onClick={() => submit.mutate()}>
            {isManual ? "Submit for approval" : "Pay now"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
