import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { societiesApi, type SocietyLocationOut, type SocietyOut } from "@/api/societies";
import type { PropertyOut } from "@/api/properties";
import { adminsApi, type AdminOut } from "@/api/admins";
import { Loader, EmptyState, ErrorState, apiErrorMessage } from "@/components/States";
import { Badge } from "@/components/Badge";
import { Table } from "@/components/Table";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import type { HouseType, LocationType } from "@/types/enums";

/** Shared by CreateSocietyModal/EditSocietyModal's "Use my current
 * location" button — the browser's own GPS/network location, so a
 * Platform Owner standing at (or near) the society doesn't have to look
 * up and type coordinates by hand. Falls back to manual entry on denial
 * or an unsupported browser; never blocks the rest of the form. */
function useDetectGpsLocation(setLatitude: (v: string) => void, setLongitude: (v: string) => void) {
  const [detecting, setDetecting] = useState(false);
  const [detectError, setDetectError] = useState<string | null>(null);

  function detect() {
    if (!navigator.geolocation) {
      setDetectError("This browser doesn't support location detection — enter it manually.");
      return;
    }
    setDetecting(true);
    setDetectError(null);
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLatitude(position.coords.latitude.toFixed(6));
        setLongitude(position.coords.longitude.toFixed(6));
        setDetecting(false);
      },
      (err) => {
        setDetectError(
          err.code === err.PERMISSION_DENIED
            ? "Location permission denied — enter it manually instead."
            : "Couldn't detect your location — enter it manually instead."
        );
        setDetecting(false);
      },
      { enableHighAccuracy: true, timeout: 10000 }
    );
  }

  return { detect, detecting, detectError };
}

/**
 * A society only ever comes into existence here — created directly by the
 * Platform Owner (ACTIVE immediately, no separate approval step). Admin
 * signup (the Signup page's "As an Admin" option) targets an existing
 * society by its code and waits for approval below.
 */
export function PlatformSocieties() {
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<SocietyOut | null>(null);

  const societiesQuery = useQuery({
    queryKey: ["platform", "societies"],
    queryFn: () => societiesApi.list().then((r) => r.data),
  });

  const pendingAdminsQuery = useQuery({
    queryKey: ["platform", "admins", "pending"],
    queryFn: () => adminsApi.pending().then((r) => r.data),
  });

  // Suspended societies live on their own page (Suspended Societies in the
  // sidebar), where they can be reactivated — kept off this list.
  const visibleSocieties = societiesQuery.data?.filter((s) => s.status !== "SUSPENDED");

  const suspend = useMutation({
    mutationFn: (society: SocietyOut) => societiesApi.updateStatus(society.id, "SUSPENDED"),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["platform", "societies"] }),
  });

  const toggleMappingPermission = useMutation({
    mutationFn: (society: SocietyOut) =>
      societiesApi.updateAdminPropertyMappingPermission(society.id, !society.admin_can_manage_properties),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["platform", "societies"] }),
  });

  const decideAdmin = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => adminsApi.decideApproval(id, approve),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["platform", "admins", "pending"] }),
  });

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-xl font-semibold text-navy">Societies</h1>
        <Button onClick={() => setCreating(true)}>Create society</Button>
      </div>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">All societies</h2>
        {societiesQuery.isLoading && <Loader />}
        {societiesQuery.isError && (
          <ErrorState message="Couldn't load societies." onRetry={() => societiesQuery.refetch()} />
        )}
        {visibleSocieties && visibleSocieties.length === 0 && (
          <EmptyState title="No societies yet" description="Create the first one to get started." />
        )}
        {visibleSocieties && visibleSocieties.length > 0 && (
          <Table<SocietyOut>
            keyFor={(s) => s.id}
            columns={[
              { header: "Name", render: (s) => <span className="font-medium">{s.name}</span> },
              { header: "Code", render: (s) => s.code },
              { header: "City", render: (s) => s.city ?? "—" },
              { header: "Structure", render: (s) => (s.structure_type === "BUNGALOW" ? "Bungalow" : "Flats") },
              { header: "Status", render: (s) => <Badge status={s.status}>{s.status}</Badge> },
              {
                header: "Admin mapping",
                render: (s) => (
                  <div>
                    <div className="flex items-center gap-2">
                      <Badge status={s.admin_can_manage_properties ? "ACTIVE" : "SUSPENDED"}>
                        {s.admin_can_manage_properties ? "Allowed" : "Locked"}
                      </Badge>
                      <button
                        className="text-xs text-navy underline whitespace-nowrap"
                        disabled={toggleMappingPermission.isPending && toggleMappingPermission.variables?.id === s.id}
                        onClick={() => toggleMappingPermission.mutate(s)}
                      >
                        {s.admin_can_manage_properties ? "Lock" : "Unlock"}
                      </button>
                    </div>
                    {/* Audit fix: previously no record of who/when this
                        was last changed — shown here once it's ever
                        been touched. */}
                    {s.admin_mapping_updated_at && (
                      <p className="text-xs text-navy-muted mt-0.5">
                        Last changed {new Date(s.admin_mapping_updated_at).toLocaleDateString("en-IN")}
                      </p>
                    )}
                  </div>
                ),
              },
              {
                header: "",
                render: (s) => (
                  <div className="flex gap-2 justify-end">
                    <Link
                      to={`/platform/societies/${s.id}/mapping`}
                      className="px-4 py-2 rounded text-sm font-medium bg-white text-navy border border-line hover:border-navy"
                    >
                      Mapping
                    </Link>
                    <Link
                      to={`/platform/societies/${s.id}/residents`}
                      className="px-4 py-2 rounded text-sm font-medium bg-white text-navy border border-line hover:border-navy"
                    >
                      Residents
                    </Link>
                    <Button variant="secondary" onClick={() => setEditing(s)}>Edit</Button>
                    {s.status === "ACTIVE" && (
                      <Button
                        variant="secondary"
                        loading={suspend.isPending && suspend.variables?.id === s.id}
                        onClick={() => {
                          if (window.confirm(`Suspend "${s.name}"? It moves to Suspended Societies, where you can reactivate it.`)) {
                            suspend.mutate(s);
                          }
                        }}
                      >
                        Suspend
                      </Button>
                    )}
                  </div>
                ),
              },
            ]}
            rows={visibleSocieties}
          />
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium text-navy-muted">Pending Admin signups</h2>
        {pendingAdminsQuery.isLoading && <Loader />}
        {pendingAdminsQuery.isError && (
          <ErrorState message="Couldn't load pending admins." onRetry={() => pendingAdminsQuery.refetch()} />
        )}
        {pendingAdminsQuery.data && pendingAdminsQuery.data.length === 0 && (
          <EmptyState title="No pending Admin signups" />
        )}
        {pendingAdminsQuery.data && pendingAdminsQuery.data.length > 0 && (
          <Table<AdminOut>
            keyFor={(a) => a.id}
            columns={[
              { header: "Name", render: (a) => a.full_name },
              { header: "Mobile", render: (a) => a.mobile },
              {
                header: "Society",
                render: (a) => societiesQuery.data?.find((s) => s.id === a.society_id)?.name ?? "—",
              },
              {
                header: "",
                render: (a) => (
                  <div className="flex gap-2 justify-end">
                    <Button
                      variant="secondary"
                      loading={decideAdmin.isPending && decideAdmin.variables?.id === a.id && !decideAdmin.variables?.approve}
                      onClick={() => decideAdmin.mutate({ id: a.id, approve: false })}
                    >
                      Reject
                    </Button>
                    <Button
                      loading={decideAdmin.isPending && decideAdmin.variables?.id === a.id && decideAdmin.variables?.approve}
                      onClick={() => decideAdmin.mutate({ id: a.id, approve: true })}
                    >
                      Approve
                    </Button>
                  </div>
                ),
              },
            ]}
            rows={pendingAdminsQuery.data}
          />
        )}
      </section>

      {creating && (
        <CreateSocietyModal
          onClose={() => setCreating(false)}
          onSuccess={() => void queryClient.invalidateQueries({ queryKey: ["platform", "societies"] })}
        />
      )}

      {editing && (
        <EditSocietyModal
          society={editing}
          onClose={() => setEditing(null)}
          onSuccess={() => {
            setEditing(null);
            void queryClient.invalidateQueries({ queryKey: ["platform", "societies"] });
          }}
        />
      )}
    </div>
  );
}

interface NewLocationEntry {
  name: string;
}

function CreateSocietyModal({ onClose, onSuccess }: { onClose: () => void; onSuccess: () => void }) {
  const [name, setName] = useState("");
  const [city, setCity] = useState("");
  const [state, setState] = useState("");
  const [address, setAddress] = useState("");
  const [pincode, setPincode] = useState("");
  const [locations, setLocations] = useState<NewLocationEntry[]>([]);
  const [latitude, setLatitude] = useState("");
  const [longitude, setLongitude] = useState("");
  const { detect, detecting, detectError } = useDetectGpsLocation(setLatitude, setLongitude);
  // Required (not optional) — a society is Flats-structured (Wings/Flats)
  // or Bungalow-structured (Rows/Houses), never both, and this can't
  // change after creation (backend: Society.structure_type). Every
  // Wing/Row added below, now or later, takes this type automatically —
  // there's no longer a per-row WING/ROW choice to make.
  const [structureType, setStructureType] = useState<HouseType>("FLAT");
  const [rowCount, setRowCount] = useState("");
  const [housesPerRow, setHousesPerRow] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [createdCode, setCreatedCode] = useState<string | null>(null);
  const [createdSocietyId, setCreatedSocietyId] = useState<string | null>(null);
  const [createdHouses, setCreatedHouses] = useState<PropertyOut[] | null>(null);
  const [structureError, setStructureError] = useState<string | null>(null);

  // Row names typed below are the Rows — houses go into those, rather than a
  // second, generic "Row 1".."Row N" set alongside them.
  const namedRows = structureType === "BUNGALOW" ? locations.map((l) => l.name.trim()).filter(Boolean) : [];
  const useNamedRows = namedRows.length > 0;
  const bungalowFields = useNamedRows ? [housesPerRow] : [rowCount, housesPerRow];
  const bungalowFieldsFilled = bungalowFields.filter((v) => v.trim() !== "").length;
  const bungalowComplete = bungalowFieldsFilled === bungalowFields.length;
  const bungalowPartial = bungalowFieldsFilled > 0 && !bungalowComplete;
  const structureIncomplete = structureType === "BUNGALOW" && bungalowPartial;

  const create = useMutation({
    mutationFn: async () => {
      const locationType: LocationType = structureType === "BUNGALOW" ? "ROW" : "WING";
      const societyResp = await societiesApi.create({
        name: name.trim(), city: city.trim(), state: state.trim(),
        address: address.trim(), pincode: pincode.trim(),
        structure_type: structureType,
        locations: locations.filter((l) => l.name.trim()).map((l) => ({ name: l.name.trim(), location_type: locationType })),
        latitude: latitude.trim() ? Number(latitude) : undefined,
        longitude: longitude.trim() ? Number(longitude) : undefined,
      });
      const society = societyResp.data;

      let houses: PropertyOut[] | null = null;
      let structureErr: string | null = null;
      if (structureType === "BUNGALOW" && bungalowComplete) {
        try {
          const r = await societiesApi.generateBungalowStructure(
            society.id, useNamedRows ? namedRows : Number(rowCount), Number(housesPerRow)
          );
          houses = r.data;
        } catch (e) {
          structureErr = apiErrorMessage(
            e, "Society was created, but the Bungalow structure couldn't be generated — add it from Edit."
          );
        }
      }
      return { society, houses, structureErr };
    },
    onSuccess: ({ society, houses, structureErr }) => {
      onSuccess();
      setCreatedCode(society.code);
      setCreatedSocietyId(society.id);
      setCreatedHouses(houses);
      setStructureError(structureErr);
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't create the society.")),
  });

  function addLocationRow() {
    setLocations((prev) => [...prev, { name: "" }]);
  }
  function updateLocationRow(index: number, name: string) {
    setLocations((prev) => prev.map((l, i) => (i === index ? { ...l, name } : l)));
  }
  function removeLocationRow(index: number) {
    setLocations((prev) => prev.filter((_, i) => i !== index));
  }

  const gpsBothOrNeither = !!latitude.trim() === !!longitude.trim();
  const canSubmit =
    [name, city, state, address, pincode].every((f) => f.trim().length > 0) && gpsBothOrNeither && !structureIncomplete;

  if (createdCode) {
    return (
      <Modal open onClose={onClose} title="Society created">
        <div className="space-y-4">
          <p className="text-sm text-ink">
            <span className="font-medium">{name}</span> is now active. Its society code is:
          </p>
          <p className="text-2xl font-bold text-navy tracking-wide text-center py-3 bg-paper rounded border border-line">
            {createdCode}
          </p>
          <p className="text-xs text-navy-muted">
            Share this code with the society's Admin and Residents so they can find it when signing up.
          </p>
          {createdSocietyId && (
            <Link
              to={`/platform/societies/${createdSocietyId}/mapping`}
              className="block text-center px-4 py-2 rounded text-sm font-medium bg-navy text-white hover:bg-navy-light"
            >
              Go to Society Mapping — add Wings, floors &amp; flats
            </Link>
          )}
          {structureError && <p className="text-sm text-danger">{structureError}</p>}
          {createdHouses && createdHouses.length > 0 && createdSocietyId && (
            <div className="border-t border-line pt-3">
              <label className="block text-sm text-navy-muted mb-2">Houses — floors above ground</label>
              <div className="space-y-1 max-h-48 overflow-y-auto pr-1">
                {createdHouses.map((house) => (
                  <HouseFloorsRow
                    key={house.id}
                    societyId={createdSocietyId}
                    house={house}
                    propertiesQueryKey={["platform", "societies", createdSocietyId, "properties"]}
                  />
                ))}
              </div>
            </div>
          )}
          <div className="flex justify-end pt-2">
            <Button onClick={onClose}>Done</Button>
          </div>
        </div>
      </Modal>
    );
  }

  return (
    <Modal open onClose={onClose} title="Create society">
      <div className="space-y-4">
        <Input label="Society name" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        <p className="text-xs text-navy-muted -mt-2">
          The society code is generated automatically once created — no need to make one up.
        </p>
        <Input label="City" value={city} onChange={(e) => setCity(e.target.value)} />
        <Input label="State" value={state} onChange={(e) => setState(e.target.value)} />
        <Input label="Address" value={address} onChange={(e) => setAddress(e.target.value)} />
        <Input label="Pincode" value={pincode} onChange={(e) => setPincode(e.target.value)} />

        <div className="border-t border-line pt-3">
          <label className="block text-sm text-navy-muted mb-2">Structure</label>
          <p className="text-xs text-navy-muted mb-2">
            A society is Flats-structured (Wings/Flats) or Bungalow-structured (Rows/Houses) — pick once, this
            can't be changed later (changing it would orphan whatever's already been mapped).
          </p>
          <div className="flex gap-2 mb-3">
            {(["FLAT", "BUNGALOW"] as const).map((opt) => (
              <button
                key={opt}
                type="button"
                onClick={() => setStructureType(opt)}
                className={`px-3 py-1.5 rounded text-sm border ${
                  structureType === opt ? "bg-navy text-white border-navy" : "border-line text-navy-muted"
                }`}
              >
                {opt === "FLAT" ? "Flats" : "Bungalow"}
              </button>
            ))}
          </div>

          {structureType === "FLAT" ? (
            <p className="text-xs text-navy-muted">
              Floors and flat numbers are set up after creating the society, from its "Mapping" page (button
              next to the society in the table) — this lets you type each flat's real number instead of a
              generated one.
            </p>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-2">
                {!useNamedRows && (
                  <Input label="Rows" type="number" value={rowCount} onChange={(e) => setRowCount(e.target.value)} />
                )}
                <Input
                  label="Houses/row"
                  type="number"
                  value={housesPerRow}
                  onChange={(e) => setHousesPerRow(e.target.value)}
                />
              </div>
              {useNamedRows && (
                <p className="text-xs text-navy-muted mt-1">
                  Houses will be created inside the {namedRows.length} Row(s) named below — e.g.{" "}
                  {namedRows[0]}-1, {namedRows[0]}-2… No extra "Row 1, Row 2" Rows are made.
                </p>
              )}
              <p className="text-xs text-navy-muted mt-1">
                Every house starts at ground floor only — set additional storeys per house after creating.
              </p>
              {structureIncomplete ? (
                <p className="text-xs text-danger mt-1">Fill in all the fields above, or clear them to skip.</p>
              ) : (
                <p className="text-xs text-navy-muted mt-1">
                  Leave this empty to skip — you can bulk-generate the structure later from Edit.
                </p>
              )}
            </>
          )}
        </div>

        <div className="border-t border-line pt-3">
          <div className="flex items-center justify-between mb-2">
            <label className="block text-sm text-navy-muted">
              {structureType === "BUNGALOW" ? "Rows" : "Wings"} (optional)
            </label>
            <Button variant="secondary" onClick={addLocationRow}>
              Add {structureType === "BUNGALOW" ? "Row" : "Wing"}
            </Button>
          </div>
          {locations.length === 0 && (
            <p className="text-xs text-navy-muted">
              Skip this if you don't have the details yet — the Admin can add {structureType === "BUNGALOW" ? "Rows" : "Wings"}{" "}
              later.
            </p>
          )}
          <div className="space-y-2">
            {locations.map((loc, i) => (
              <div key={i} className="flex gap-2 items-center">
                <input
                  value={loc.name}
                  onChange={(e) => updateLocationRow(i, e.target.value)}
                  placeholder={structureType === "BUNGALOW" ? "e.g. Row A" : "e.g. Wing A"}
                  className="flex-1 px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
                />
                <button
                  type="button"
                  onClick={() => removeLocationRow(i)}
                  aria-label="Remove location"
                  className="text-navy-muted hover:text-danger text-lg leading-none px-1"
                >
                  &times;
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="border-t border-line pt-3">
          <div className="flex items-center justify-between mb-2">
            <label className="block text-sm text-navy-muted">GPS location (optional)</label>
            <Button variant="secondary" loading={detecting} onClick={detect}>
              Use my current location
            </Button>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <Input
              label="Latitude" type="number" step="any" value={latitude}
              onChange={(e) => setLatitude(e.target.value)}
            />
            <Input
              label="Longitude" type="number" step="any" value={longitude}
              onChange={(e) => setLongitude(e.target.value)}
            />
          </div>
          {detectError && <p className="text-xs text-danger mt-1">{detectError}</p>}
          {!gpsBothOrNeither && (
            <p className="text-xs text-danger mt-1">Provide both latitude and longitude, or leave both blank.</p>
          )}
        </div>

        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={create.isPending} disabled={!canSubmit} onClick={() => create.mutate()}>
            Create
          </Button>
        </div>
      </div>
    </Modal>
  );
}

function EditSocietyModal({
  society, onClose, onSuccess,
}: { society: SocietyOut; onClose: () => void; onSuccess: () => void }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(society.name);
  const [city, setCity] = useState(society.city ?? "");
  const [state, setState] = useState(society.state ?? "");
  const [address, setAddress] = useState(society.address ?? "");
  const [pincode, setPincode] = useState(society.pincode ?? "");
  const [latitude, setLatitude] = useState(society.latitude != null ? String(society.latitude) : "");
  const [longitude, setLongitude] = useState(society.longitude != null ? String(society.longitude) : "");
  const { detect, detecting, detectError } = useDetectGpsLocation(setLatitude, setLongitude);
  const [error, setError] = useState<string | null>(null);
  const [newLocationName, setNewLocationName] = useState("");
  // Fixed by the society's own structure_type, set once at creation and
  // never editable — no per-row choice here any more (the backend would
  // reject a mismatched type anyway).
  const isBungalow = society.structure_type === "BUNGALOW";
  const newLocationType: LocationType = isBungalow ? "ROW" : "WING";
  const [locationError, setLocationError] = useState<string | null>(null);

  const locationsQueryKey = ["platform", "societies", society.id, "locations"];
  const locationsQuery = useQuery({
    queryKey: locationsQueryKey,
    queryFn: () => societiesApi.listLocations(society.id).then((r) => r.data),
  });

  const update = useMutation({
    mutationFn: () =>
      societiesApi.update(society.id, {
        name: name.trim(), city: city.trim(), state: state.trim(),
        address: address.trim(), pincode: pincode.trim(),
        latitude: latitude.trim() ? Number(latitude) : undefined,
        longitude: longitude.trim() ? Number(longitude) : undefined,
      }),
    onSuccess,
    onError: (e) => setError(apiErrorMessage(e, "Couldn't update the society.")),
  });

  const addLocation = useMutation({
    mutationFn: () => societiesApi.addLocation(society.id, newLocationName.trim(), newLocationType),
    onSuccess: () => {
      setNewLocationName("");
      setLocationError(null);
      void queryClient.invalidateQueries({ queryKey: locationsQueryKey });
    },
    onError: (e) => setLocationError(apiErrorMessage(e, "Couldn't add the wing/row.")),
  });

  const gpsBothOrNeither = !!latitude.trim() === !!longitude.trim();
  const canSubmit = [name, city, state, address, pincode].every((f) => f.trim().length > 0) && gpsBothOrNeither;

  return (
    <Modal open onClose={onClose} title={`Edit — ${society.name}`}>
      <div className="space-y-4">
        <Input label="Society name" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        <p className="text-xs text-navy-muted -mt-2">
          Code: {society.code} · Structure: {isBungalow ? "Bungalow" : "Flats"} (both fixed, not editable)
        </p>
        <Input label="City" value={city} onChange={(e) => setCity(e.target.value)} />
        <Input label="State" value={state} onChange={(e) => setState(e.target.value)} />
        <Input label="Address" value={address} onChange={(e) => setAddress(e.target.value)} />
        <Input label="Pincode" value={pincode} onChange={(e) => setPincode(e.target.value)} />

        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="block text-sm text-navy-muted">GPS location (optional)</label>
            <Button variant="secondary" loading={detecting} onClick={detect}>
              Use my current location
            </Button>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <Input
              label="Latitude" type="number" step="any" value={latitude}
              onChange={(e) => setLatitude(e.target.value)}
            />
            <Input
              label="Longitude" type="number" step="any" value={longitude}
              onChange={(e) => setLongitude(e.target.value)}
            />
          </div>
          {detectError && <p className="text-xs text-danger mt-1">{detectError}</p>}
          {!gpsBothOrNeither && (
            <p className="text-xs text-danger mt-1">Provide both latitude and longitude, or leave both blank.</p>
          )}
        </div>

        {error && <p className="text-sm text-danger">{error}</p>}
        <div className="flex gap-2 justify-end pt-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={update.isPending} disabled={!canSubmit} onClick={() => update.mutate()}>
            Save
          </Button>
        </div>

        <div className="border-t border-line pt-3">
          <label className="block text-sm text-navy-muted mb-2">{isBungalow ? "Rows" : "Wings"}</label>
          {locationsQuery.isLoading && <Loader />}
          {locationsQuery.isError && (
            <ErrorState message={`Couldn't load ${isBungalow ? "rows" : "wings"}.`} onRetry={() => locationsQuery.refetch()} />
          )}
          {locationsQuery.data && locationsQuery.data.length === 0 && (
            <p className="text-xs text-navy-muted mb-2">No {isBungalow ? "rows" : "wings"} yet.</p>
          )}
          {locationsQuery.data && locationsQuery.data.length > 0 && (
            <ul className="space-y-1 mb-2">
              {locationsQuery.data.map((l: SocietyLocationOut) => (
                <LocationRow key={l.id} societyId={society.id} location={l} locationsQueryKey={locationsQueryKey} />
              ))}
            </ul>
          )}
          <div className="flex gap-2 items-center">
            <input
              value={newLocationName}
              onChange={(e) => setNewLocationName(e.target.value)}
              placeholder={isBungalow ? "e.g. Row A" : "e.g. Wing A"}
              className="flex-1 px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
            />
            <Button
              variant="secondary"
              loading={addLocation.isPending}
              disabled={!newLocationName.trim()}
              onClick={() => addLocation.mutate()}
            >
              Add {isBungalow ? "Row" : "Wing"}
            </Button>
          </div>
          {locationError && <p className="text-sm text-danger mt-1">{locationError}</p>}
        </div>

        <BulkStructureSection societyId={society.id} locationsQueryKey={locationsQueryKey} structureType={society.structure_type} />
      </div>
    </Modal>
  );
}

function LocationRow({
  societyId, location, locationsQueryKey,
}: { societyId: string; location: SocietyLocationOut; locationsQueryKey: QueryKey }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(location.name);
  const [locationType, setLocationType] = useState<LocationType>(location.location_type);
  const [error, setError] = useState<string | null>(null);

  const update = useMutation({
    mutationFn: () => societiesApi.updateLocation(societyId, location.id, name.trim(), locationType),
    onSuccess: () => {
      setError(null);
      setEditing(false);
      void queryClient.invalidateQueries({ queryKey: locationsQueryKey });
      void queryClient.invalidateQueries({ queryKey: ["platform", "societies", societyId, "properties"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't update.")),
  });

  if (!editing) {
    return (
      <li className="text-sm text-ink flex items-center gap-2">
        <span className="flex-1">{location.name}</span>
        <span className="text-xs text-navy-muted">({location.location_type === "WING" ? "Wing" : "Row"})</span>
        <button
          type="button"
          onClick={() => {
            setName(location.name);
            setLocationType(location.location_type);
            setError(null);
            setEditing(true);
          }}
          className="text-xs text-navy-muted hover:text-navy underline"
        >
          Edit
        </button>
      </li>
    );
  }

  return (
    <li className="space-y-1">
      <div className="flex gap-2 items-center">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          autoFocus
          className="flex-1 px-2 py-1 border border-line rounded text-sm text-ink bg-white focus:border-navy"
        />
        <select
          value={locationType}
          onChange={(e) => setLocationType(e.target.value as LocationType)}
          className="px-2 py-1 border border-line rounded text-sm text-ink bg-white focus:border-navy"
        >
          <option value="WING">Wing</option>
          <option value="ROW">Row</option>
        </select>
        <Button variant="secondary" loading={update.isPending} disabled={!name.trim()} onClick={() => update.mutate()}>
          Save
        </Button>
        <button
          type="button"
          onClick={() => setEditing(false)}
          className="text-xs text-navy-muted hover:text-danger px-1"
        >
          Cancel
        </button>
      </div>
      {error && <p className="text-xs text-danger">{error}</p>}
    </li>
  );
}

function BulkStructureSection({
  societyId, locationsQueryKey, structureType,
}: { societyId: string; locationsQueryKey: QueryKey; structureType: HouseType }) {
  const queryClient = useQueryClient();
  const [rowCount, setRowCount] = useState("");
  const [housesPerRow, setHousesPerRow] = useState("");
  const [structureError, setStructureError] = useState<string | null>(null);
  const [structureSuccess, setStructureSuccess] = useState<string | null>(null);

  const propertiesQueryKey: QueryKey = ["platform", "societies", societyId, "properties"];
  const propertiesQuery = useQuery({
    queryKey: propertiesQueryKey,
    queryFn: () => societiesApi.listProperties(societyId).then((r) => r.data),
  });

  const generateBungalows = useMutation({
    mutationFn: () => societiesApi.generateBungalowStructure(societyId, Number(rowCount), Number(housesPerRow)),
    onSuccess: (r) => {
      setStructureSuccess(`Created ${r.data.length} houses across ${rowCount} row(s).`);
      setStructureError(null);
      setRowCount("");
      setHousesPerRow("");
      void queryClient.invalidateQueries({ queryKey: locationsQueryKey });
      void queryClient.invalidateQueries({ queryKey: propertiesQueryKey });
    },
    onError: (e) => setStructureError(apiErrorMessage(e, "Couldn't generate the structure.")),
  });

  const bungalowHouses = (propertiesQuery.data ?? []).filter((p) => p.house_type === "BUNGALOW");
  const canGenerateBungalows = [rowCount, housesPerRow].every((v) => Number(v) > 0);

  return (
    <div className="border-t border-line pt-3">
      <label className="block text-sm text-navy-muted mb-2">Bulk-generate structure</label>

      {structureType === "FLAT" ? (
        <div className="mb-2">
          <p className="text-xs text-navy-muted mb-2">
            Wings, floors and flat numbers are managed from this society's Mapping page, not here — it lets
            you type each flat's real number instead of a generated one.
          </p>
          <Link
            to={`/platform/societies/${societyId}/mapping`}
            className="inline-block px-4 py-2 rounded text-sm font-medium bg-white text-navy border border-line hover:border-navy"
          >
            Go to Society Mapping
          </Link>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2 mb-2">
            <Input label="Rows" type="number" value={rowCount} onChange={(e) => setRowCount(e.target.value)} />
            <Input
              label="Houses/row"
              type="number"
              value={housesPerRow}
              onChange={(e) => setHousesPerRow(e.target.value)}
            />
          </div>
          <p className="text-xs text-navy-muted mb-2">
            Every house starts at ground floor only — set additional storeys per house below, after generating.
          </p>
          <div className="flex justify-end">
            <Button
              variant="secondary"
              loading={generateBungalows.isPending}
              disabled={!canGenerateBungalows}
              onClick={() => generateBungalows.mutate()}
            >
              Generate
            </Button>
          </div>
        </>
      )}

      {structureError && <p className="text-sm text-danger mt-1">{structureError}</p>}
      {structureSuccess && <p className="text-sm text-success mt-1">{structureSuccess}</p>}

      {bungalowHouses.length > 0 && (
        <div className="mt-4">
          <label className="block text-sm text-navy-muted mb-2">Houses — floors above ground</label>
          <div className="space-y-1 max-h-48 overflow-y-auto pr-1">
            {bungalowHouses.map((house) => (
              <HouseFloorsRow
                key={house.id}
                societyId={societyId}
                house={house}
                propertiesQueryKey={propertiesQueryKey}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function HouseFloorsRow({
  societyId, house, propertiesQueryKey,
}: { societyId: string; house: PropertyOut; propertiesQueryKey: QueryKey }) {
  const queryClient = useQueryClient();
  const [floors, setFloors] = useState(String(house.floors_above_ground));
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => societiesApi.updatePropertyFloors(societyId, house.id, Number(floors)),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: propertiesQueryKey });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't update.")),
  });

  const dirty = Number(floors) !== house.floors_above_ground;

  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="flex-1 text-ink">{house.house_number}</span>
      <input
        type="number"
        min={0}
        value={floors}
        onChange={(e) => setFloors(e.target.value)}
        className="w-16 px-2 py-1 border border-line rounded text-sm text-ink bg-white focus:border-navy"
      />
      <Button variant="secondary" loading={save.isPending} disabled={!dirty} onClick={() => save.mutate()}>
        Save
      </Button>
      {error && <span className="text-xs text-danger">{error}</span>}
    </div>
  );
}
