import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { residentsApi, type PropertyLinkRequestOut, type ResidentOut } from "@/api/residents";
import { propertiesApi, type PropertyOut } from "@/api/properties";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Table } from "@/components/Table";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import type { RelationshipType } from "@/types/enums";

function houseList(r: ResidentOut): string {
  return r.house_numbers.length > 0 ? r.house_numbers.join(", ") : "—";
}

export function AdminResidents() {
  const queryClient = useQueryClient();
  const [linkingResident, setLinkingResident] = useState<ResidentOut | null>(null);
  const [rejectingResident, setRejectingResident] = useState<ResidentOut | null>(null);
  const [rejectingLinkRequest, setRejectingLinkRequest] = useState<PropertyLinkRequestOut | null>(null);
  const [housesOf, setHousesOf] = useState<ResidentOut | null>(null);

  const pendingQuery = useQuery({
    queryKey: ["admin", "residents", "pending"],
    queryFn: () => residentsApi.pending().then((r) => r.data),
  });

  const activeResidentsQuery = useQuery({
    queryKey: ["admin", "residents", "active"],
    queryFn: () => residentsApi.list("ACTIVE").then((r) => r.data),
  });

  const linkRequestsQueryKey = ["admin", "residents", "property-link-requests"];
  const linkRequestsQuery = useQuery({
    queryKey: linkRequestsQueryKey,
    queryFn: () => residentsApi.pendingPropertyLinkRequests().then((r) => r.data),
  });

  const propertiesQuery = useQuery({
    queryKey: ["admin", "properties"],
    queryFn: () => propertiesApi.list().then((r) => r.data),
  });

  const approve = useMutation({
    mutationFn: (id: string) => residentsApi.decideApproval(id, true),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "residents", "pending"] });
      void queryClient.invalidateQueries({ queryKey: ["admin", "residents", "active"] });
    },
  });

  const approveLinkRequest = useMutation({
    mutationFn: (id: string) => residentsApi.decidePropertyLinkRequest(id, true),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: linkRequestsQueryKey }),
  });

  const residentById = new Map((activeResidentsQuery.data ?? []).map((r) => [r.id, r]));
  const propertyById = new Map((propertiesQuery.data ?? []).map((p) => [p.id, p]));

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold text-navy">Residents</h1>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Pending approvals</h2>
        {pendingQuery.isLoading && <Loader />}
        {pendingQuery.isError && <ErrorState message="Couldn't load residents." onRetry={() => pendingQuery.refetch()} />}
        {pendingQuery.data && pendingQuery.data.length === 0 && (
          <EmptyState title="No pending resident approvals" />
        )}
        {pendingQuery.data && pendingQuery.data.length > 0 && (
          <Table<ResidentOut>
            keyFor={(r) => r.id}
            columns={[
              { header: "Name", render: (r) => r.full_name },
              { header: "House", render: (r) => houseList(r) },
              { header: "Mobile", render: (r) => r.mobile },
              { header: "Email", render: (r) => r.email ?? "—" },
              {
                header: "",
                render: (r) => (
                  <div className="flex gap-2 justify-end">
                    <Button variant="secondary" onClick={() => setRejectingResident(r)}>
                      Reject
                    </Button>
                    <Button onClick={() => approve.mutate(r.id)} loading={approve.isPending}>
                      Approve
                    </Button>
                    {/* Signup already links the house the resident picked —
                        only offer this for one who somehow has none. */}
                    {r.house_numbers.length === 0 && (
                      <Button variant="secondary" onClick={() => setLinkingResident(r)}>
                        Link property
                      </Button>
                    )}
                  </div>
                ),
              },
            ]}
            rows={pendingQuery.data}
          />
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Active residents</h2>
        {activeResidentsQuery.isLoading && <Loader />}
        {activeResidentsQuery.isError && (
          <ErrorState message="Couldn't load residents." onRetry={() => activeResidentsQuery.refetch()} />
        )}
        {activeResidentsQuery.data && activeResidentsQuery.data.length === 0 && (
          <EmptyState title="No active residents yet" />
        )}
        {activeResidentsQuery.data && activeResidentsQuery.data.length > 0 && (
          <Table<ResidentOut>
            keyFor={(r) => r.id}
            columns={[
              { header: "Name", render: (r) => r.full_name },
              { header: "House", render: (r) => houseList(r) },
              { header: "Mobile", render: (r) => r.mobile },
              { header: "Email", render: (r) => r.email ?? "—" },
              {
                header: "",
                render: (r) => (
                  <div className="flex justify-end">
                    <Button variant="secondary" onClick={() => setHousesOf(r)}>Houses</Button>
                  </div>
                ),
              },
            ]}
            rows={activeResidentsQuery.data}
          />
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Property link requests</h2>
        {(linkRequestsQuery.isLoading || propertiesQuery.isLoading) && <Loader />}
        {linkRequestsQuery.isError && (
          <ErrorState message="Couldn't load requests." onRetry={() => linkRequestsQuery.refetch()} />
        )}
        {linkRequestsQuery.data && linkRequestsQuery.data.length === 0 && (
          <EmptyState title="No pending property link requests" />
        )}
        {linkRequestsQuery.data && linkRequestsQuery.data.length > 0 && (
          <Table<PropertyLinkRequestOut>
            keyFor={(r) => r.id}
            columns={[
              { header: "Resident", render: (r) => residentById.get(r.resident_id)?.full_name ?? "—" },
              { header: "Property", render: (r) => propertyById.get(r.property_id)?.house_number ?? "—" },
              { header: "As", render: (r) => (r.relationship_type === "OWNER" ? "Owner" : "Tenant") },
              { header: "Reason", render: (r) => r.reason ?? "—" },
              {
                header: "",
                render: (r) => (
                  <div className="flex gap-2 justify-end">
                    <Button variant="secondary" onClick={() => setRejectingLinkRequest(r)}>
                      Reject
                    </Button>
                    <Button
                      loading={approveLinkRequest.isPending && approveLinkRequest.variables === r.id}
                      onClick={() => approveLinkRequest.mutate(r.id)}
                    >
                      Approve
                    </Button>
                  </div>
                ),
              },
            ]}
            rows={linkRequestsQuery.data}
          />
        )}
      </section>

      {linkingResident && (
        <LinkPropertyModal
          resident={linkingResident}
          onClose={() => setLinkingResident(null)}
          onSuccess={() => setLinkingResident(null)}
        />
      )}

      {housesOf && (
        <ResidentHousesModal resident={housesOf} propertyById={propertyById} onClose={() => setHousesOf(null)} />
      )}

      {rejectingResident && (
        <RejectModal
          resident={rejectingResident}
          onClose={() => setRejectingResident(null)}
          onSuccess={() => {
            setRejectingResident(null);
            void queryClient.invalidateQueries({ queryKey: ["admin", "residents", "pending"] });
          }}
        />
      )}

      {rejectingLinkRequest && (
        <RejectLinkRequestModal
          request={rejectingLinkRequest}
          residentName={residentById.get(rejectingLinkRequest.resident_id)?.full_name ?? "this resident"}
          onClose={() => setRejectingLinkRequest(null)}
          onSuccess={() => {
            setRejectingLinkRequest(null);
            void queryClient.invalidateQueries({ queryKey: linkRequestsQueryKey });
          }}
        />
      )}
    </div>
  );
}

/** A resident's flats/houses, with Unlink for when they've moved out —
 * the link is ended (kept as history), not erased. */
function ResidentHousesModal({
  resident, propertyById, onClose,
}: { resident: ResidentOut; propertyById: Map<string, PropertyOut>; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const linksQueryKey = ["admin", "residents", resident.id, "links"];
  const linksQuery = useQuery({
    queryKey: linksQueryKey,
    queryFn: () => propertiesApi.myLinks(resident.id).then((r) => r.data),
  });
  const activeLinks = (linksQuery.data ?? []).filter((l) => l.is_active);

  const unlink = useMutation({
    mutationFn: (linkId: string) => residentsApi.unlinkProperty(linkId),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: linksQueryKey });
      void queryClient.invalidateQueries({ queryKey: ["admin", "properties"] });
      void queryClient.invalidateQueries({ queryKey: ["admin", "residents", "active"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't unlink.")),
  });

  return (
    <Modal open onClose={onClose} title={`Houses — ${resident.full_name}`}>
      <div className="space-y-3">
        {linksQuery.isLoading && <Loader />}
        {linksQuery.isError && <ErrorState message="Couldn't load houses." onRetry={() => linksQuery.refetch()} />}
        {linksQuery.data && activeLinks.length === 0 && <EmptyState title="Not linked to any flat/house" />}
        {activeLinks.length > 0 && (
          <ul className="space-y-2">
            {activeLinks.map((link) => {
              const houseNumber = propertyById.get(link.property_id)?.house_number ?? "—";
              return (
                <li key={link.id} className="flex items-center gap-2 px-3 py-2 border border-line rounded">
                  <span className="flex-1 text-sm text-ink">
                    {houseNumber}
                    <span className="text-xs text-navy-muted">
                      {" "}· {link.relationship_type === "OWNER" ? "Owner" : "Tenant"}
                      {link.start_date && ` since ${new Date(link.start_date).toLocaleDateString("en-IN")}`}
                    </span>
                  </span>
                  <Button
                    variant="danger"
                    loading={unlink.isPending && unlink.variables === link.id}
                    onClick={() => {
                      if (window.confirm(`Unlink ${resident.full_name} from ${houseNumber}? They'll no longer have access to it.`)) {
                        unlink.mutate(link.id);
                      }
                    }}
                  >
                    Unlink
                  </Button>
                </li>
              );
            })}
          </ul>
        )}
        {error && <p className="text-sm text-danger">{error}</p>}
        <p className="text-xs text-navy-muted">
          Unlinking ends the link but keeps it in the records (bills and payments stay as they are).
        </p>
        <div className="flex justify-end">
          <Button variant="secondary" onClick={onClose}>Close</Button>
        </div>
      </div>
    </Modal>
  );
}

function LinkPropertyModal({
  resident, onClose, onSuccess,
}: { resident: ResidentOut; onClose: () => void; onSuccess: () => void }) {
  const [propertyId, setPropertyId] = useState("");
  const [relationshipType, setRelationshipType] = useState<RelationshipType>("OWNER");
  const [error, setError] = useState<string | null>(null);

  const propertiesQuery = useQuery({
    queryKey: ["admin", "properties"],
    queryFn: () => propertiesApi.list().then((r) => r.data),
  });

  const link = useMutation({
    mutationFn: () => residentsApi.linkProperty(propertyId, resident.id, relationshipType),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not link property.")),
  });

  return (
    <Modal open onClose={onClose} title={`Link property — ${resident.full_name}`}>
      <div className="space-y-4">
        {propertiesQuery.isLoading && <Loader />}
        {propertiesQuery.data && (
          <div>
            <label className="block text-sm text-navy-muted mb-1">Property</label>
            <select
              className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
              value={propertyId}
              onChange={(e) => setPropertyId(e.target.value)}
            >
              <option value="">Select a property</option>
              {propertiesQuery.data.map((p: PropertyOut) => (
                <option key={p.id} value={p.id}>
                  {p.house_number} ({p.house_type})
                </option>
              ))}
            </select>
          </div>
        )}

        <div>
          <label className="block text-sm text-navy-muted mb-1">Relationship</label>
          <div className="flex gap-2">
            {(["OWNER", "TENANT"] as RelationshipType[]).map((opt) => (
              <button
                key={opt}
                onClick={() => setRelationshipType(opt)}
                className={`px-3 py-1.5 rounded text-sm border ${
                  relationshipType === opt ? "bg-navy text-white border-navy" : "border-line text-navy-muted"
                }`}
              >
                {opt === "OWNER" ? "Owner" : "Tenant"}
              </button>
            ))}
          </div>
          {relationshipType === "TENANT" && (
            <p className="text-xs text-navy-muted mt-1">
              Section 12: the property's Owner record must already exist and be linked separately.
            </p>
          )}
        </div>

        {error && <p className="text-sm text-danger">{error}</p>}

        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={link.isPending} disabled={!propertyId} onClick={() => link.mutate()}>
            Link
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function RejectModal({
  resident, onClose, onSuccess,
}: { resident: ResidentOut; onClose: () => void; onSuccess: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const reject = useMutation({
    mutationFn: () => residentsApi.decideApproval(resident.id, false, reason),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not reject resident.")),
  });

  return (
    <Modal open onClose={onClose} title={`Reject — ${resident.full_name}`}>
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

function RejectLinkRequestModal({
  request, residentName, onClose, onSuccess,
}: { request: PropertyLinkRequestOut; residentName: string; onClose: () => void; onSuccess: () => void }) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const reject = useMutation({
    mutationFn: () => residentsApi.decidePropertyLinkRequest(request.id, false, reason.trim() || undefined),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not reject the request.")),
  });

  return (
    <Modal open onClose={onClose} title={`Reject property link — ${residentName}`}>
      <div className="space-y-4">
        <Input label="Reason (optional)" value={reason} onChange={(e) => setReason(e.target.value)} />
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant="danger" loading={reject.isPending} onClick={() => reject.mutate()}>
            Reject
          </Button>
        </div>
      </div>
    </Modal>
  );
}
