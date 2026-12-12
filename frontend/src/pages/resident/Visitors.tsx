import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { visitorsApi, type VisitorOut } from "@/api/visitors";
import { useActiveProperty } from "@/hooks/useActiveProperty";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { Table } from "@/components/Table";
import { Button } from "@/components/Button";
import { Modal } from "@/components/Modal";
import { Input } from "@/components/Input";
import { todayLocalIso } from "@/lib/dates";
import { PropertySelector } from "@/components/PropertySelector";
import { AuthenticatedImage } from "@/components/AuthenticatedImage";
import { WalkInDecision } from "@/components/WalkInDecision";
import { societiesApi } from "@/api/societies";

/** Walk-in visitors waiting at the gate for this Resident's flat(s), with
 * Allow/Deny — user-requested backup for a missed push or bell, so a
 * visitor is never left waiting with no way to answer. Hidden when empty;
 * refreshes every 10s so a new visitor shows up without a reload. */
function WaitingAtGate() {
  const pendingQuery = useQuery({
    queryKey: ["walk-ins", "pending"],
    queryFn: () => visitorsApi.pendingWalkIns().then((r) => r.data),
    refetchInterval: 10_000,
  });
  const societyQuery = useQuery({
    queryKey: ["reports", "society-me"],
    queryFn: () => societiesApi.me().then((r) => r.data),
  });
  const unitWord = societyQuery.data?.structure_type === "BUNGALOW" ? "House" : "Flat";
  const items = pendingQuery.data ?? [];
  if (items.length === 0) return null;

  return (
    <section className="space-y-2 rounded border-2 border-warning bg-warning/10 p-3">
      <h2 className="text-sm font-semibold text-navy">Waiting at the gate</h2>
      {items.map((w) => (
        <div key={w.id} className="flex items-center gap-3 rounded bg-white border border-line p-3">
          {w.has_photo && (
            <AuthenticatedImage
              src={visitorsApi.walkInPhotoUrl(w.id)}
              alt={w.visitor_name}
              className="w-14 h-14 rounded object-cover shrink-0 border border-line"
              fallback={<span />}
            />
          )}
          <div className="min-w-0 flex-1">
            <p className="font-medium text-ink">{w.visitor_name}</p>
            <p className="text-xs text-navy-muted">
              {unitWord} {w.property_house_number} · {new Date(w.created_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
              {w.visitor_mobile ? ` · ${w.visitor_mobile}` : ""}
            </p>
          </div>
          <WalkInDecision requestId={w.id} />
        </div>
      ))}
    </section>
  );
}

export function ResidentVisitors() {
  const { activePropertyId, setActivePropertyId, options, hasMultipleProperties } = useActiveProperty();
  const queryClient = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);

  const visitorsQuery = useQuery({
    queryKey: ["visitors", "mine"],
    queryFn: () => visitorsApi.mine().then((r) => r.data),
  });

  const cancelMutation = useMutation({
    mutationFn: (id: string) => visitorsApi.updateStatus(id, "CANCELLED"),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["visitors", "mine"] }),
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-xl font-semibold text-navy">Visitors</h1>
        <Button onClick={() => setShowCreate(true)}>Pre-approve visitor</Button>
      </div>

      <WaitingAtGate />

      {visitorsQuery.isLoading && <Loader />}
      {visitorsQuery.isError && <ErrorState message="Couldn't load visitors." onRetry={() => visitorsQuery.refetch()} />}
      {visitorsQuery.data && visitorsQuery.data.items.length === 0 && (
        <EmptyState title="No visitors yet" description="Pre-approve someone so security knows to expect them." />
      )}
      {visitorsQuery.data && visitorsQuery.data.items.length > 0 && (
        <Table<VisitorOut>
          keyFor={(v) => v.id}
          columns={[
            { header: "Name", render: (v) => v.visitor_name },
            { header: "Visit date", render: (v) => new Date(v.visit_date).toLocaleDateString("en-IN") },
            {
              header: "Status",
              render: (v) => (
                <div className="flex items-center gap-2">
                  <Badge status={v.status}>{v.status.replace("_", " ")}</Badge>
                  {v.approval_type === "ALL_TIME" && <Badge>Recurring</Badge>}
                </div>
              ),
            },
            {
              header: "",
              render: (v) =>
                (v.status === "PRE_APPROVED" || v.status === "EXPECTED") ? (
                  <button
                    onClick={() => cancelMutation.mutate(v.id)}
                    className="text-sm text-danger underline"
                  >
                    Cancel
                  </button>
                ) : null,
            },
          ]}
          rows={visitorsQuery.data.items}
        />
      )}

      {showCreate && (
        <PreApproveModal
          properties={options}
          activePropertyId={activePropertyId}
          hasMultipleProperties={hasMultipleProperties}
          onPropertyChange={setActivePropertyId}
          onClose={() => setShowCreate(false)}
          onSuccess={() => {
            setShowCreate(false);
            void queryClient.invalidateQueries({ queryKey: ["visitors", "mine"] });
          }}
        />
      )}
    </div>
  );
}

function PreApproveModal({
  properties, activePropertyId, hasMultipleProperties, onPropertyChange, onClose, onSuccess,
}: {
  properties: { property_id: string; label: string }[];
  activePropertyId: string | null;
  hasMultipleProperties: boolean;
  onPropertyChange: (id: string) => void;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const [name, setName] = useState("");
  const [mobile, setMobile] = useState("");
  const today = todayLocalIso();
  const [visitDate, setVisitDate] = useState(today);
  const [purpose, setPurpose] = useState("");
  const [approvalType, setApprovalType] = useState<"ONE_TIME" | "ALL_TIME">("ONE_TIME");
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () =>
      visitorsApi.preApprove({
        property_id: activePropertyId!, visitor_name: name, visitor_mobile: mobile || undefined,
        visit_date: visitDate, purpose: purpose || undefined, approval_type: approvalType,
      }),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Couldn't pre-approve the visitor.")),
  });

  return (
    <Modal open onClose={onClose} title="Pre-approve a visitor">
      <div className="space-y-4">
        {hasMultipleProperties && (
          <div>
            <label className="block text-sm text-navy-muted mb-1">Property</label>
            <PropertySelector properties={properties} activePropertyId={activePropertyId} onChange={onPropertyChange} />
          </div>
        )}
        <Input label="Visitor name" value={name} onChange={(e) => setName(e.target.value)} />
        <Input label="Mobile (optional)" value={mobile} onChange={(e) => setMobile(e.target.value)} />
        <Input label="Visit date" type="date" min={today} value={visitDate} onChange={(e) => setVisitDate(e.target.value)} />
        <Input label="Purpose (optional)" value={purpose} onChange={(e) => setPurpose(e.target.value)} />
        <div>
          <label className="block text-sm text-navy-muted mb-1">Visit type</label>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setApprovalType("ONE_TIME")}
              className={`flex-1 rounded border px-3 py-2 text-sm ${
                approvalType === "ONE_TIME" ? "border-navy bg-navy/5 text-navy font-medium" : "border-line text-navy-muted"
              }`}
            >
              One-time visit
            </button>
            <button
              type="button"
              onClick={() => setApprovalType("ALL_TIME")}
              className={`flex-1 rounded border px-3 py-2 text-sm ${
                approvalType === "ALL_TIME" ? "border-navy bg-navy/5 text-navy font-medium" : "border-line text-navy-muted"
              }`}
            >
              Recurring (all-time)
            </button>
          </div>
          {approvalType === "ALL_TIME" && (
            <p className="mt-1 text-xs text-navy-muted">
              For regular visitors like domestic help or a driver — security can let them in/out any number of
              times without asking you again. Cancel anytime from this page.
            </p>
          )}
        </div>
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={create.isPending} disabled={!name || !visitDate} onClick={() => create.mutate()}>
            Pre-approve
          </Button>
        </div>
      </div>
    </Modal>
  );
}
