import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { locationsApi, propertyAdminApi, type SocietyLocationOut } from "@/api/societies";
import { propertiesApi, type PropertyOut } from "@/api/properties";
import { residentsApi } from "@/api/residents";
import { useAuth } from "@/auth/AuthContext";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { StructureDiagram } from "@/components/StructureDiagram";
import { Table } from "@/components/Table";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import type { HouseType, LocationType, RelationshipType } from "@/types/enums";

export function AdminProperties() {
  const queryClient = useQueryClient();
  const [addingLocation, setAddingLocation] = useState(false);
  const [addingProperty, setAddingProperty] = useState(false);
  const [linkingSelfTo, setLinkingSelfTo] = useState<PropertyOut | null>(null);

  const locationsQuery = useQuery({
    queryKey: ["admin", "locations"],
    queryFn: () => locationsApi.list().then((r) => r.data),
  });
  const propertiesQuery = useQuery({
    queryKey: ["admin", "properties"],
    queryFn: () => propertiesApi.list().then((r) => r.data),
  });

  const locationName = (locationId: string) =>
    locationsQuery.data?.find((l) => l.id === locationId)?.name ?? "—";

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-xl font-semibold text-navy">Properties</h1>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => setAddingLocation(true)}>Add wing/row</Button>
          <Button onClick={() => setAddingProperty(true)}>Add property</Button>
        </div>
      </div>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Structure overview</h2>
        {(locationsQuery.isLoading || propertiesQuery.isLoading) && <Loader />}
        {locationsQuery.data && propertiesQuery.data && (
          <StructureDiagram locations={locationsQuery.data} properties={propertiesQuery.data} />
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

      {addingLocation && (
        <AddLocationModal
          onClose={() => setAddingLocation(false)}
          onSuccess={() => {
            setAddingLocation(false);
            void queryClient.invalidateQueries({ queryKey: ["admin", "locations"] });
          }}
        />
      )}

      {addingProperty && (
        <AddPropertyModal
          locations={locationsQuery.data ?? []}
          onClose={() => setAddingProperty(false)}
          onSuccess={() => {
            setAddingProperty(false);
            void queryClient.invalidateQueries({ queryKey: ["admin", "properties"] });
          }}
        />
      )}

      {linkingSelfTo && (
        <LinkSelfModal property={linkingSelfTo} onClose={() => setLinkingSelfTo(null)} />
      )}
    </div>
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

function AddLocationModal({ onClose, onSuccess }: { onClose: () => void; onSuccess: () => void }) {
  const [name, setName] = useState("");
  const [locationType, setLocationType] = useState<LocationType>("WING");
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () => locationsApi.create(name, locationType),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not create wing/row.")),
  });

  return (
    <Modal open onClose={onClose} title="Add wing/row">
      <div className="space-y-4">
        <div>
          <label className="block text-sm text-navy-muted mb-1">Type</label>
          <div className="flex gap-2">
            {(["WING", "ROW"] as LocationType[]).map((opt) => (
              <button
                key={opt}
                onClick={() => setLocationType(opt)}
                className={`px-3 py-1.5 rounded text-sm border ${
                  locationType === opt ? "bg-navy text-white border-navy" : "border-line text-navy-muted"
                }`}
              >
                {opt === "WING" ? "Wing" : "Row"}
              </button>
            ))}
          </div>
        </div>
        <Input label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Wing A" />
        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={create.isPending} disabled={!name.trim()} onClick={() => create.mutate()}>Create</Button>
        </div>
      </div>
    </Modal>
  );
}

function AddPropertyModal({
  locations, onClose, onSuccess,
}: { locations: SocietyLocationOut[]; onClose: () => void; onSuccess: () => void }) {
  const [houseType, setHouseType] = useState<HouseType>("FLAT");
  const [locationId, setLocationId] = useState("");
  const [houseNumber, setHouseNumber] = useState("");
  const [floorNumber, setFloorNumber] = useState("");
  const [error, setError] = useState<string | null>(null);

  // Section 11: FLAT properties live in a WING, BUNGALOW properties live in a ROW.
  const filteredLocations = locations.filter((l) =>
    houseType === "FLAT" ? l.location_type === "WING" : l.location_type === "ROW"
  );

  // User-reported: this form used to save house_number exactly as typed,
  // with no Wing/Row prefix — unlike Platform Owner's Society Mapping
  // flow, which always prefixes with the Wing/Row name. A flat added
  // here could end up named "12" instead of "B1-12", breaking the
  // numbering pattern every other flat in the society follows. Prefixing
  // here the same way keeps both entry points consistent.
  const selectedLocation = filteredLocations.find((l) => l.id === locationId);
  const unitPrefix = selectedLocation ? `${selectedLocation.name}-` : "";

  const create = useMutation({
    mutationFn: () =>
      propertyAdminApi.create(
        locationId, `${unitPrefix}${houseNumber.trim()}`, houseType, floorNumber ? Number(floorNumber) : undefined
      ),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Could not create property.")),
  });

  const canSubmit = !!locationId && !!houseNumber.trim() && (houseType === "BUNGALOW" || !!floorNumber);

  return (
    <Modal open onClose={onClose} title="Add property">
      <div className="space-y-4">
        <div>
          <label className="block text-sm text-navy-muted mb-1">Type</label>
          <div className="flex gap-2">
            {(["FLAT", "BUNGALOW"] as HouseType[]).map((opt) => (
              <button
                key={opt}
                onClick={() => { setHouseType(opt); setLocationId(""); }}
                className={`px-3 py-1.5 rounded text-sm border ${
                  houseType === opt ? "bg-navy text-white border-navy" : "border-line text-navy-muted"
                }`}
              >
                {opt === "FLAT" ? "Flat" : "Bungalow"}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-sm text-navy-muted mb-1">
            {houseType === "FLAT" ? "Wing" : "Row"}
          </label>
          <select
            className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
            value={locationId}
            onChange={(e) => setLocationId(e.target.value)}
          >
            <option value="">Select {houseType === "FLAT" ? "a wing" : "a row"}</option>
            {filteredLocations.map((l) => (
              <option key={l.id} value={l.id}>{l.name}</option>
            ))}
          </select>
          {filteredLocations.length === 0 && (
            <p className="text-xs text-navy-muted mt-1">
              No {houseType === "FLAT" ? "wings" : "rows"} yet — add one first.
            </p>
          )}
        </div>

        <div>
          <label className="block text-sm text-navy-muted mb-1">
            {houseType === "FLAT" ? "Flat number" : "House number"}
            {unitPrefix && ` — "${unitPrefix}" is added automatically, just type the rest`}
          </label>
          <div className="flex">
            {unitPrefix && (
              <span className="px-2 py-1.5 border border-r-0 border-line rounded-l text-sm text-navy-muted bg-paper whitespace-nowrap overflow-hidden text-ellipsis max-w-[45%]">
                {unitPrefix}
              </span>
            )}
            <input
              value={houseNumber}
              onChange={(e) => setHouseNumber(e.target.value)}
              placeholder={houseType === "FLAT" ? "e.g. 101" : "e.g. 1"}
              className={`flex-1 min-w-0 px-2 py-1.5 border border-line text-sm text-ink bg-white focus:border-navy ${
                unitPrefix ? "rounded-r" : "rounded"
              }`}
            />
          </div>
        </div>

        {houseType === "FLAT" && (
          <Input
            label="Floor number"
            type="number"
            value={floorNumber}
            onChange={(e) => setFloorNumber(e.target.value)}
          />
        )}
        {houseType === "BUNGALOW" && (
          <Input
            label="Floor number (optional)"
            type="number"
            value={floorNumber}
            onChange={(e) => setFloorNumber(e.target.value)}
          />
        )}

        {error && <p className="text-sm text-danger">{error}</p>}

        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={create.isPending} disabled={!canSubmit} onClick={() => create.mutate()}>Create</Button>
        </div>
      </div>
    </Modal>
  );
}
