import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  locationsApi, propertyDeleteRequestsApi,
  type PropertyDeleteRequestOut, type SocietyLocationOut,
} from "@/api/societies";
import { propertiesApi, type PropertyOut } from "@/api/properties";
import { residentsApi } from "@/api/residents";
import { useAuth } from "@/auth/AuthContext";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { StructureDiagram } from "@/components/StructureDiagram";
import { Table } from "@/components/Table";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import type { RelationshipType } from "@/types/enums";

export function AdminProperties() {
  const { userId } = useAuth();
  const [linkingSelfTo, setLinkingSelfTo] = useState<PropertyOut | null>(null);

  const locationsQuery = useQuery({
    queryKey: ["admin", "locations"],
    queryFn: () => locationsApi.list().then((r) => r.data),
  });
  const propertiesQuery = useQuery({
    queryKey: ["admin", "properties"],
    queryFn: () => propertiesApi.list().then((r) => r.data),
  });

  // User-requested: the structure overview below defaults to this
  // Admin's own Wing/Row (if they've self-linked as a Resident to a
  // property) instead of showing the whole society at once — falls back
  // to the first Wing/Row when there's no self-link to go by.
  const myLinksQuery = useQuery({
    queryKey: ["admin", "my-property-links", userId],
    queryFn: () => propertiesApi.myLinks(userId!).then((r) => r.data),
    enabled: !!userId,
  });
  const myActiveLink = myLinksQuery.data?.find((l) => l.is_active);
  const myLocationId =
    propertiesQuery.data?.find((p) => p.id === myActiveLink?.property_id)?.location_id
    ?? locationsQuery.data?.[0]?.id;

  const locationName = (locationId: string) =>
    locationsQuery.data?.find((l) => l.id === locationId)?.name ?? "—";

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-xl font-semibold text-navy">Properties</h1>
      </div>
      {/* User-requested (2026-12-11): Admins never add or remove Wings/Rows/
          Flats — property mapping is done by the Super Admin only. */}
      <p className="text-sm text-navy-muted">
        Wings/Rows and flats/houses are added and changed by the Super Admin.
      </p>

      <PendingDeleteRequests />

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Structure overview</h2>
        {(locationsQuery.isLoading || propertiesQuery.isLoading) && <Loader />}
        {locationsQuery.data && propertiesQuery.data && (
          <StructureDiagram
            locations={locationsQuery.data}
            properties={propertiesQuery.data}
            defaultLocationId={myLocationId}
          />
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Wings / Rows</h2>
        {locationsQuery.isLoading && <Loader />}
        {locationsQuery.isError && <ErrorState message="Couldn't load locations." onRetry={() => locationsQuery.refetch()} />}
        {locationsQuery.data && locationsQuery.data.length === 0 && <EmptyState title="No wings/rows yet" />}
        {locationsQuery.data && locationsQuery.data.length > 0 && (
          <Table<SocietyLocationOut>
            keyFor={(l) => l.id}
            columns={[
              { header: "Name", render: (l) => l.name },
              { header: "Type", render: (l) => (l.location_type === "WING" ? "Wing" : "Row") },
            ]}
            rows={locationsQuery.data}
          />
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Properties</h2>
        {propertiesQuery.isLoading && <Loader />}
        {propertiesQuery.isError && <ErrorState message="Couldn't load properties." onRetry={() => propertiesQuery.refetch()} />}
        {propertiesQuery.data && propertiesQuery.data.length === 0 && <EmptyState title="No properties yet" />}
        {propertiesQuery.data && propertiesQuery.data.length > 0 && (
          <Table<PropertyOut>
            keyFor={(p) => p.id}
            columns={[
              { header: "House #", render: (p) => p.house_number },
              { header: "Wing/Row", render: (p) => locationName(p.location_id) },
              { header: "Type", render: (p) => (p.house_type === "FLAT" ? "Flat" : "Bungalow") },
              { header: "Floor", render: (p) => p.floor_number ?? "—" },
              { header: "Status", render: (p) => p.status },
              {
                header: "",
                render: (p) => (
                  <div className="flex justify-end">
                    <Button variant="secondary" onClick={() => setLinkingSelfTo(p)}>
                      Link as Resident
                    </Button>
                  </div>
                ),
              },
            ]}
            rows={propertiesQuery.data}
          />
        )}
      </section>

      {linkingSelfTo && (
        <LinkSelfModal property={linkingSelfTo} onClose={() => setLinkingSelfTo(null)} />
      )}
    </div>
  );
}

/** User-requested: a Platform Owner deleting a Bungalow house/floor from
 * the Society Mapping page's "Add a floor to an existing house" tool
 * needs this Admin's sign-off (and the Row's Sub-admin's too, if one is
 * scoped there) before it's actually removed. */
/** Also shown on the Admin Overview — Admins land there first, and the
 * request only ever reached them here, so it went unnoticed. */
export function PendingDeleteRequests() {
  const queryClient = useQueryClient();
  const [reasonDrafts, setReasonDrafts] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ["admin", "property-delete-requests", "pending"],
    queryFn: () => propertyDeleteRequestsApi.pendingForAdmin().then((r) => r.data),
  });

  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      propertyDeleteRequestsApi.decideAsAdmin(id, approve, reasonDrafts[id]?.trim() || undefined),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin", "property-delete-requests", "pending"] });
      void queryClient.invalidateQueries({ queryKey: ["admin", "properties"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't record your decision.")),
  });

  if (query.isError) {
    return <ErrorState message="Couldn't load house deletion requests." onRetry={() => query.refetch()} />;
  }
  if (!query.data || query.data.length === 0) return null;

  return (
    <section className="space-y-2 border border-line rounded p-3 bg-paper">
      <h2 className="text-sm font-medium text-navy-muted">
        Pending house deletion requests ({query.data.length})
      </h2>
      <p className="text-xs text-navy-muted">
        The Platform Owner wants to delete these — nothing is removed until you approve (and the Row's Sub-admin
        too, if one is assigned there).
      </p>
      {error && <p className="text-xs text-danger">{error}</p>}
      <ul className="space-y-2">
        {query.data.map((req: PropertyDeleteRequestOut) => (
          <li key={req.id} className="flex flex-col gap-1.5 px-3 py-2 border border-line rounded bg-white">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <span className="text-sm text-ink">
                {req.house_number}
                {req.sub_admin_approval_required && (
                  <span className="text-xs text-navy-muted"> — also needs that Row's Sub-admin</span>
                )}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  loading={decide.isPending && decide.variables?.id === req.id && decide.variables.approve}
                  onClick={() => decide.mutate({ id: req.id, approve: true })}
                >
                  Approve
                </Button>
                <Button
                  variant="danger"
                  loading={decide.isPending && decide.variables?.id === req.id && !decide.variables.approve}
                  onClick={() => decide.mutate({ id: req.id, approve: false })}
                >
                  Reject
                </Button>
              </div>
            </div>
            <input
              value={reasonDrafts[req.id] ?? ""}
              onChange={(e) => setReasonDrafts((prev) => ({ ...prev, [req.id]: e.target.value }))}
              placeholder="Reason (optional, shown if you reject)"
              className="px-2 py-1 border border-line rounded text-xs text-ink bg-white focus:border-navy"
            />
          </li>
        ))}
      </ul>
    </section>
  );
}

function LinkSelfModal({ property, onClose }: { property: PropertyOut; onClose: () => void }) {
  const { refreshAvailableRoles } = useAuth();
  const [relationshipType, setRelationshipType] = useState<RelationshipType>("OWNER");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const link = useMutation({
    mutationFn: () => residentsApi.linkSelf(property.id, relationshipType),
    onSuccess: async () => {
      await refreshAvailableRoles();
      setDone(true);
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't link you to this property.")),
  });

  return (
    <Modal open onClose={onClose} title={`Link as Resident — ${property.house_number}`}>
      {done ? (
        <div className="space-y-4">
          <p className="text-sm text-ink">
            Done — you're now linked to {property.house_number}. Use the "View as" switcher at the top to
            open the Resident dashboard whenever you need it.
          </p>
          <div className="flex justify-end">
            <Button onClick={onClose}>Close</Button>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <p className="text-sm text-navy-muted">
            Links your own Admin account to this property as an Owner or Tenant — no separate approval
            needed. You'll be able to switch to a Resident view of it any time.
          </p>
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
          </div>
          {error && <p className="text-sm text-danger">{error}</p>}
          <div className="flex gap-2 justify-end pt-2">
            <Button variant="secondary" onClick={onClose}>Cancel</Button>
            <Button loading={link.isPending} onClick={() => link.mutate()}>Link myself</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
