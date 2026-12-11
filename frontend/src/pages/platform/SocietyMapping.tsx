import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { societiesApi, type SocietyLocationOut } from "@/api/societies";
import type { PropertyOut } from "@/api/properties";
import type { HouseType, LocationType } from "@/types/enums";
import { Loader, ErrorState, apiErrorMessage } from "@/components/States";
import { StructureDiagram, WingPreview, RowCard } from "@/components/StructureDiagram";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";

type Tab = "LOCATIONS" | "FLOORS" | "UNITS" | "OVERVIEW";

function sortByName(locations: SocietyLocationOut[]): SocietyLocationOut[] {
  return [...locations].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
}

/**
 * A Platform Owner mapping out a society's structure in three input steps,
 * each building on the last: Wings & Rows -> which floors each Wing has
 * (Rows/Bungalows skip this — they have no floors) -> the actual flat/
 * house numbers, hand-typed since real numbering schemes ("12-A", skipped
 * 13th floors, a Row's own house-number scheme) don't follow a single
 * sequential pattern — plus a read-only Overview diagram of everything
 * mapped so far. Replaces the old single-shot bulk generator, which
 * assumed every floor in a request looked the same.
 */
export function SocietyMapping() {
  const { societyId } = useParams<{ societyId: string }>();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<Tab>("LOCATIONS");
  const [jumpTarget, setJumpTarget] = useState<{ locationId: string; floorNumber: number | null } | null>(null);

  const societiesQuery = useQuery({
    queryKey: ["platform", "societies"],
    queryFn: () => societiesApi.list().then((r) => r.data),
  });
  const society = societiesQuery.data?.find((s) => s.id === societyId);

  const locationsQueryKey = ["platform", "societies", societyId, "locations"];
  const locationsQuery = useQuery({
    queryKey: locationsQueryKey,
    queryFn: () => societiesApi.listLocations(societyId!).then((r) => r.data),
    enabled: !!societyId,
  });
  const locations = sortByName(locationsQuery.data ?? []);
  const wings = locations.filter((l) => l.location_type === "WING");

  const propertiesQueryKey = ["platform", "societies", societyId, "properties"];
  const propertiesQuery = useQuery({
    queryKey: propertiesQueryKey,
    queryFn: () => societiesApi.listProperties(societyId!).then((r) => r.data),
    enabled: !!societyId,
  });

  // Floors a Wing already has flats on, plus any the Platform Owner has
  // added in this session but hasn't put a flat on yet — purely local,
  // just to populate the Floor picker in the Units step ahead of time.
  const [extraFloorsByWing, setExtraFloorsByWing] = useState<Record<string, number[]>>({});
  function floorsForWing(wingId: string): number[] {
    const fromProperties = (propertiesQuery.data ?? [])
      .filter((p) => p.location_id === wingId && p.floor_number != null)
      .map((p) => p.floor_number as number);
    const extra = extraFloorsByWing[wingId] ?? [];
    return Array.from(new Set([...fromProperties, ...extra])).sort((a, b) => a - b);
  }
  function addFloorToWing(wingId: string, floorNumber: number) {
    setExtraFloorsByWing((prev) => ({
      ...prev,
      [wingId]: Array.from(new Set([...(prev[wingId] ?? []), floorNumber])),
    }));
  }
  function canRemoveFloor(wingId: string, floorNumber: number): boolean {
    const hasProperty = (propertiesQuery.data ?? []).some(
      (p) => p.location_id === wingId && p.floor_number === floorNumber
    );
    return !hasProperty;
  }
  function removeFloorFromWing(wingId: string, floorNumber: number) {
    setExtraFloorsByWing((prev) => ({
      ...prev,
      [wingId]: (prev[wingId] ?? []).filter((f) => f !== floorNumber),
    }));
  }

  function jumpToUnit(locationId: string, floorNumber: number | null) {
    setJumpTarget({ locationId, floorNumber });
    setTab("UNITS");
  }

  if (!societyId) return <ErrorState message="No society specified." />;

  return (
    <div className="space-y-4">
      <div>
        <Link to="/platform/societies" className="text-sm text-navy-muted hover:text-navy underline">
          &larr; Back to Societies
        </Link>
        <h1 className="text-xl font-semibold text-navy mt-1">
          Society Mapping {society ? `— ${society.name}` : ""}
        </h1>
        <p className="text-sm text-navy-muted">
          Map out this society's Wings and Rows, which floors each Wing has, and the actual flat/house numbers.
        </p>
      </div>

      <div className="flex gap-2 border-b border-line flex-wrap">
        {(
          [
            ["LOCATIONS", "1. Wings & Rows"],
            ["FLOORS", "2. Floor mapping"],
            ["UNITS", "3. Flats & Houses"],
            ["OVERVIEW", "4. Overview"],
          ] as [Tab, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`px-3 py-2 text-sm border-b-2 -mb-px ${
              tab === key ? "border-navy text-navy font-medium" : "border-transparent text-navy-muted"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {locationsQuery.isLoading && <Loader />}
      {locationsQuery.isError && (
        <ErrorState message="Couldn't load Wings/Rows." onRetry={() => locationsQuery.refetch()} />
      )}

      {tab === "LOCATIONS" && (
        <LocationsStep
          societyId={societyId}
          locations={locations}
          locationsQueryKey={locationsQueryKey}
          structureType={society?.structure_type}
          properties={propertiesQuery.data ?? []}
        />
      )}

      {tab === "FLOORS" && (
        <FloorsStep
          wings={wings}
          locations={locations}
          properties={propertiesQuery.data ?? []}
          floorsForWing={floorsForWing}
          addFloorToWing={addFloorToWing}
          canRemoveFloor={canRemoveFloor}
          removeFloorFromWing={removeFloorFromWing}
          onGoToUnits={() => setTab("UNITS")}
        />
      )}

      {tab === "UNITS" && (
        <UnitsStep
          key={jumpTarget ? `${jumpTarget.locationId}:${jumpTarget.floorNumber}` : "default"}
          societyId={societyId}
          locations={locations}
          floorsForWing={floorsForWing}
          addFloorToWing={addFloorToWing}
          properties={propertiesQuery.data ?? []}
          propertiesLoading={propertiesQuery.isLoading}
          onUnitsChanged={() => void queryClient.invalidateQueries({ queryKey: propertiesQueryKey })}
          initialLocationId={jumpTarget?.locationId}
          initialFloor={jumpTarget?.floorNumber ?? undefined}
        />
      )}

      {tab === "OVERVIEW" && (
        <div className="space-y-2">
          <p className="text-sm text-navy-muted">
            Everything mapped so far, drawn like the real thing — green means a Resident is linked, grey means
            vacant. Click a flat or house to jump to editing it.
          </p>
          {propertiesQuery.isLoading && <Loader />}
          <StructureDiagram locations={locations} properties={propertiesQuery.data ?? []} onSelectUnit={jumpToUnit} />
          <BulkDeleteUnits
            societyId={societyId}
            locations={locations}
            properties={propertiesQuery.data ?? []}
            onChanged={() => void queryClient.invalidateQueries({ queryKey: propertiesQueryKey })}
          />
        </div>
      )}
    </div>
  );
}

function LocationsStep({
  societyId, locations, locationsQueryKey, structureType, properties,
}: {
  societyId: string; locations: SocietyLocationOut[]; locationsQueryKey: unknown[];
  structureType: HouseType | undefined; properties: PropertyOut[];
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  // Fixed by the society's own structure_type (set once at creation,
  // never editable after) — no per-entry Wing/Row choice any more, the
  // backend would reject a mismatched one anyway.
  const isBungalow = structureType === "BUNGALOW";
  const locationType: LocationType = isBungalow ? "ROW" : "WING";

  const addLocation = useMutation({
    mutationFn: () => societiesApi.addLocation(societyId, name.trim(), locationType),
    onSuccess: () => {
      setName("");
      setError(null);
      void queryClient.invalidateQueries({ queryKey: locationsQueryKey });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't add it.")),
  });

  return (
    <div className="space-y-3 max-w-md">
      <p className="text-sm text-navy-muted">
        Name every {isBungalow ? "Row" : "Wing"} in this society — Floor, Flats/Houses and Overview (next tabs)
        pick from this list. Typed a name wrong? Click it to fix it.
      </p>
      {locations.length === 0 && <p className="text-xs text-navy-muted">Nothing added yet — add the first one below.</p>}
      {locations.length > 0 && (
        <ul className="space-y-1">
          {locations.map((l) => (
            <LocationRow
              key={l.id} societyId={societyId} location={l} locationsQueryKey={locationsQueryKey}
              unitNumbers={properties
                .filter((p) => p.location_id === l.id)
                .map((p) => p.house_number)
                .sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" }))}
            />
          ))}
        </ul>
      )}
      <div className="flex gap-2 items-end flex-wrap">
        <Input
          label={isBungalow ? "Row name" : "Wing name"}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder={isBungalow ? "e.g. Row A" : "e.g. Tower A"}
        />
        <Button loading={addLocation.isPending} disabled={!name.trim() || !structureType} onClick={() => addLocation.mutate()}>
          Add {isBungalow ? "Row" : "Wing"}
        </Button>
      </div>
      {error && <p className="text-sm text-danger">{error}</p>}
    </div>
  );
}

function LocationRow({
  societyId, location, locationsQueryKey, unitNumbers,
}: { societyId: string; location: SocietyLocationOut; locationsQueryKey: unknown[]; unitNumbers: string[] }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(location.name);
  const [error, setError] = useState<string | null>(null);

  const rename = useMutation({
    mutationFn: () => societiesApi.updateLocation(societyId, location.id, name.trim(), location.location_type),
    onSuccess: () => {
      setEditing(false);
      setError(null);
      void queryClient.invalidateQueries({ queryKey: locationsQueryKey });
      // The backend renames this Row/Wing's flats/houses too (R1-1 -> A-1).
      void queryClient.invalidateQueries({ queryKey: ["platform", "societies", societyId, "properties"] });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't rename this.")),
  });

  const remove = useMutation({
    mutationFn: () => societiesApi.deleteLocation(societyId, location.id),
    onSuccess: () => {
      setError(null);
      void queryClient.invalidateQueries({ queryKey: locationsQueryKey });
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't delete — it may still have flats/houses on it.")),
  });

  function handleDelete() {
    if (window.confirm(`Delete "${location.name}"? This can't be undone.`)) {
      remove.mutate();
    }
  }

  if (!editing) {
    return (
      <li className="text-sm text-ink flex items-center gap-2 px-3 py-2 border border-line rounded">
        <span className="text-xs text-navy-muted w-10 shrink-0">{location.location_type === "WING" ? "Wing" : "Row"}</span>
        <span className="flex-1 min-w-0">
          {location.name}
          <span className="block text-xs text-navy-muted truncate">
            {unitNumbers.length === 0
              ? `No ${location.location_type === "WING" ? "flats" : "houses"} yet`
              : `${unitNumbers.length} ${location.location_type === "WING" ? "flat(s)" : "house(s)"}: ` +
                unitNumbers.slice(0, 6).join(", ") +
                (unitNumbers.length > 6 ? ", …" : "")}
          </span>
        </span>
        <button
          type="button"
          onClick={() => { setName(location.name); setError(null); setEditing(true); }}
          className="text-xs text-navy-muted hover:text-navy underline"
        >
          Edit
        </button>
        <button
          type="button"
          onClick={handleDelete}
          disabled={remove.isPending}
          className="text-xs text-navy-muted hover:text-danger underline"
        >
          Delete
        </button>
        {error && <span className="text-xs text-danger">{error}</span>}
      </li>
    );
  }

  return (
    <li className="space-y-1 px-3 py-2 border border-navy rounded">
      <div className="flex gap-2 items-center">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          autoFocus
          className="flex-1 px-2 py-1 border border-line rounded text-sm text-ink bg-white focus:border-navy"
        />
        <Button variant="secondary" loading={rename.isPending} disabled={!name.trim()} onClick={() => rename.mutate()}>
          Save
        </Button>
        <button type="button" onClick={() => setEditing(false)} className="text-xs text-navy-muted hover:text-danger px-1">
          Cancel
        </button>
      </div>
      {error && <p className="text-xs text-danger">{error}</p>}
    </li>
  );
}

function FloorsStep({
  wings, locations, properties, floorsForWing, addFloorToWing, canRemoveFloor, removeFloorFromWing, onGoToUnits,
}: {
  wings: SocietyLocationOut[];
  locations: SocietyLocationOut[];
  properties: PropertyOut[];
  floorsForWing: (wingId: string) => number[];
  addFloorToWing: (wingId: string, floorNumber: number) => void;
  canRemoveFloor: (wingId: string, floorNumber: number) => boolean;
  removeFloorFromWing: (wingId: string, floorNumber: number) => void;
  onGoToUnits: () => void;
}) {
  const [selectedWingId, setSelectedWingId] = useState("");
  const [newFloor, setNewFloor] = useState("");
  const [floorCount, setFloorCount] = useState("");
  const selectedWing = wings.find((w) => w.id === selectedWingId);
  const hasRows = locations.some((l) => l.location_type === "ROW");

  if (wings.length === 0) {
    if (hasRows) {
      return (
        <div className="max-w-md space-y-3 rounded border border-line bg-paper p-4">
          <p className="text-sm text-ink">
            This society has no Wings — only Rows (Bungalow). <strong>Floor mapping is Wings-only</strong> and
            doesn't apply to Rows, so there's nothing to do on this tab. This isn't an error — it's expected for a
            Bungalow-type society.
          </p>
          <p className="text-sm text-navy-muted">
            Each Row's houses are added directly on the "Flats &amp; Houses" tab (no floor step needed), and any
            house's own "Floors above ground" (storeys) is set there too, once it's on record.
          </p>
          <Button onClick={onGoToUnits}>Go to Flats &amp; Houses &rarr;</Button>
        </div>
      );
    }
    return (
      <p className="text-sm text-navy-muted">
        Add a Wing in the "Wings &amp; Rows" tab first. (Rows/Bungalows don't need floor mapping — go straight to
        the Flats &amp; Houses tab for those.)
      </p>
    );
  }

  const floors = selectedWingId ? floorsForWing(selectedWingId) : [];

  return (
    <div className="space-y-3 max-w-md">
      <p className="text-sm text-navy-muted">
        Pick a Wing, then list which floors it has — the Flats-mapping tab only offers floors you've added here.
        Rows/Bungalows have no floors, so they don't appear here.
      </p>
      <div>
        <label className="block text-sm text-navy-muted mb-1">Wing</label>
        <select
          value={selectedWingId}
          onChange={(e) => setSelectedWingId(e.target.value)}
          className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
        >
          <option value="">Select a Wing</option>
          {wings.map((w) => (
            <option key={w.id} value={w.id}>{w.name}</option>
          ))}
        </select>
      </div>

      {selectedWingId && selectedWing && (
        <>
          <WingPreview
            wing={selectedWing}
            floors={floors}
            properties={properties.filter((p) => p.location_id === selectedWingId)}
            highlightFloor={newFloor.trim() && !Number.isNaN(Number(newFloor)) ? Number(newFloor) : null}
          />
          {floors.length === 0 && <p className="text-xs text-navy-muted">No floors added yet for this Wing.</p>}
          {floors.length > 0 && (
            <ul className="flex flex-wrap gap-2">
              {floors.map((f) => (
                <li
                  key={f}
                  className="flex items-center gap-1.5 px-3 py-1 border border-line rounded text-sm text-ink bg-paper"
                >
                  Floor {f}
                  {canRemoveFloor(selectedWingId, f) && (
                    <button
                      type="button"
                      onClick={() => removeFloorFromWing(selectedWingId, f)}
                      aria-label={`Remove floor ${f}`}
                      className="text-navy-muted hover:text-danger leading-none"
                    >
                      &times;
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <div className="flex gap-2 items-end">
            <Input
              label="Floor number" type="number" value={newFloor} onChange={(e) => setNewFloor(e.target.value)}
              placeholder="e.g. 1"
            />
            <Button
              disabled={!newFloor.trim()}
              onClick={() => {
                addFloorToWing(selectedWingId, Number(newFloor));
                setNewFloor("");
              }}
            >
              Add floor
            </Button>
          </div>
          <div className="flex gap-2 items-end pt-2 border-t border-line">
            <Input
              label="This Wing has this many floors" type="number" value={floorCount}
              onChange={(e) => setFloorCount(e.target.value)}
              placeholder="e.g. 5"
            />
            <Button
              disabled={!floorCount.trim() || Number(floorCount) < 1}
              onClick={() => {
                const total = Number(floorCount);
                for (let f = 1; f <= total; f += 1) addFloorToWing(selectedWingId, f);
                setFloorCount("");
              }}
            >
              Create all floors
            </Button>
          </div>
        </>
      )}
    </div>
  );
}

function UnitsStep({
  societyId, locations, floorsForWing, addFloorToWing, properties, propertiesLoading, onUnitsChanged,
  initialLocationId, initialFloor,
}: {
  societyId: string;
  locations: SocietyLocationOut[];
  floorsForWing: (wingId: string) => number[];
  addFloorToWing: (wingId: string, floorNumber: number) => void;
  properties: PropertyOut[];
  propertiesLoading: boolean;
  onUnitsChanged: () => void;
  initialLocationId?: string;
  initialFloor?: number | null;
}) {
  const wings = locations.filter((l) => l.location_type === "WING");
  const rows = locations.filter((l) => l.location_type === "ROW");

  const [selectedLocationId, setSelectedLocationId] = useState(initialLocationId ?? "");
  const [selectedFloor, setSelectedFloor] = useState(initialFloor != null ? String(initialFloor) : "");
  const [unitCount, setUnitCount] = useState("");
  const [unitNumbers, setUnitNumbers] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  if (locations.length === 0) {
    return <p className="text-sm text-navy-muted">Add at least one Wing or Row in the "Wings &amp; Rows" tab first.</p>;
  }

  const selectedLocation = locations.find((l) => l.id === selectedLocationId);
  const isWing = selectedLocation?.location_type === "WING";
  const floors = isWing && selectedLocationId ? floorsForWing(selectedLocationId) : [];
  const ready = isWing ? !!selectedLocationId && !!selectedFloor : !!selectedLocationId;
  const existingUnits = properties
    .filter((p) => {
      if (p.location_id !== selectedLocationId) return false;
      return isWing ? String(p.floor_number) === selectedFloor : true;
    })
    .sort((a, b) => a.house_number.localeCompare(b.house_number, undefined, { numeric: true, sensitivity: "base" }));

  function setCount(v: string) {
    setUnitCount(v);
    const n = Math.max(0, Math.min(200, Number(v) || 0));
    setUnitNumbers((prev) => Array.from({ length: n }, (_, i) => prev[i] ?? ""));
  }

  const unitPrefix = selectedLocation ? `${selectedLocation.name}-` : "";

  async function saveUnits() {
    setError(null);
    setSaving(true);
    // Keep each entry's original box index so a partial failure can clear
    // out just the ones that saved and leave the failed ones in place to
    // fix — resending an already-saved entry on retry would just collide
    // with itself and report as "failed" a second time.
    const entries = unitNumbers
      .map((n, index) => ({ index, suffix: n.trim() }))
      .filter((e) => e.suffix.length > 0);
    const houseType: HouseType = isWing ? "FLAT" : "BUNGALOW";
    const floorArg = isWing ? Number(selectedFloor) : undefined;
    const results = await Promise.allSettled(
      entries.map((e) => societiesApi.addProperty(societyId, selectedLocationId, `${unitPrefix}${e.suffix}`, houseType, floorArg))
    );
    const failedCount = results.filter((r) => r.status === "rejected").length;
    setSaving(false);
    onUnitsChanged();
    if (failedCount === 0) {
      setUnitCount("");
      setUnitNumbers([]);
    } else {
      const succeededIndexes = new Set(
        entries.filter((_, i) => results[i].status === "fulfilled").map((e) => e.index)
      );
      setUnitNumbers((prev) => prev.map((v, i) => (succeededIndexes.has(i) ? "" : v)));
      const duplicates = entries
        .filter((_, i) => results[i].status === "rejected")
        .map((e) => properties.find((p) => p.house_number === `${unitPrefix}${e.suffix}`))
        .filter((p): p is PropertyOut => !!p)
        .map((p) => (p.floor_number != null ? `${p.house_number} (already on Floor ${p.floor_number})` : `${p.house_number} (already exists)`));
      setError(
        `${entries.length - failedCount} of ${entries.length} unit(s) saved — ${failedCount} failed. ` +
          (duplicates.length > 0
            ? `${duplicates.join(", ")} — use Edit on that floor to move it here instead of adding it again.`
            : "Likely a duplicate number — fix and retry those below.")
      );
    }
  }

  return (
    <div className="space-y-3 max-w-md">
      {rows.length > 0 && <AddFloorToHouse societyId={societyId} rows={rows} properties={properties} onChanged={onUnitsChanged} />}
      {rows.length > 0 && <MergeHouses societyId={societyId} rows={rows} properties={properties} onChanged={onUnitsChanged} />}

      <p className="text-sm text-navy-muted">
        Pick a Wing (then a floor) or a Row, say how many flats/houses are on it, then type each one's actual
        number.
      </p>
      <div className="grid grid-cols-2 gap-2">
        <div>
          <label className="block text-sm text-navy-muted mb-1">Wing / Row</label>
          <select
            value={selectedLocationId}
            onChange={(e) => {
              setSelectedLocationId(e.target.value);
              setSelectedFloor("");
              setUnitCount("");
              setUnitNumbers([]);
              setError(null);
            }}
            className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
          >
            <option value="">Select a Wing or Row</option>
            {wings.length > 0 && (
              <optgroup label="Wings (Flats)">
                {wings.map((w) => (
                  <option key={w.id} value={w.id}>{w.name}</option>
                ))}
              </optgroup>
            )}
            {rows.length > 0 && (
              <optgroup label="Rows (Bungalows)">
                {rows.map((r) => (
                  <option key={r.id} value={r.id}>{r.name}</option>
                ))}
              </optgroup>
            )}
          </select>
        </div>
        {isWing && (
          <div>
            <label className="block text-sm text-navy-muted mb-1">Floor</label>
            <select
              value={selectedFloor}
              onChange={(e) => {
                setSelectedFloor(e.target.value);
                setUnitCount("");
                setUnitNumbers([]);
                setError(null);
              }}
              disabled={!selectedLocationId}
              className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy disabled:bg-paper"
            >
              <option value="">Select a floor</option>
              {floors.map((f) => (
                <option key={f} value={f}>Floor {f}</option>
              ))}
            </select>
          </div>
        )}
      </div>

      {selectedLocation && isWing && (
        <WingPreview
          wing={selectedLocation}
          floors={floors}
          properties={properties.filter((p) => p.location_id === selectedLocationId)}
          highlightFloor={selectedFloor ? Number(selectedFloor) : null}
        />
      )}
      {selectedLocation && !isWing && (
        <RowCard row={selectedLocation} properties={properties.filter((p) => p.location_id === selectedLocationId)} />
      )}

      {isWing && selectedLocationId && floors.length === 0 && (
        <QuickAddFloor onAdd={(f) => { addFloorToWing(selectedLocationId, f); setSelectedFloor(String(f)); }} />
      )}

      {selectedLocation && !isWing && (
        <p className="text-xs text-navy-muted">
          Rows/Bungalows have no floors of their own — add the houses below first, then use the "Add a floor to an
          existing house" tool above to set a house's own "Floors above ground" (a Row's houses don't all have to
          match), add a separately-occupied floor as its own house, edit a typo, or delete one.
        </p>
      )}

      {ready && (
        <>
          {propertiesLoading && <Loader />}
          {isWing && existingUnits.length > 0 && (
            <div>
              <label className="block text-sm text-navy-muted mb-1">
                Already on record — click one to fix a typo
              </label>
              <ul className="space-y-1">
                {existingUnits.map((u) => (
                  <ExistingUnitRow
                    key={u.id}
                    societyId={societyId}
                    unit={u}
                    locationId={selectedLocationId}
                    unitPrefix={unitPrefix}
                    houseType="FLAT"
                    floors={floors}
                    onChanged={onUnitsChanged}
                  />
                ))}
              </ul>
            </div>
          )}

          <Input
            label={isWing ? "Number of flats to add" : "Number of houses to add"}
            type="number" value={unitCount} onChange={(e) => setCount(e.target.value)}
          />
          {unitNumbers.length > 0 && (
            <div className="space-y-2">
              <label className="block text-sm text-navy-muted">
                {isWing ? "Flat numbers" : "House numbers"} — "{unitPrefix}" is added automatically, just type the
                rest
              </label>
              <div className="grid grid-cols-2 gap-2">
                {unitNumbers.map((n, i) => (
                  <div key={i} className="flex">
                    <span className="px-2 py-1.5 border border-r-0 border-line rounded-l text-sm text-navy-muted bg-paper whitespace-nowrap overflow-hidden text-ellipsis max-w-[45%]">
                      {unitPrefix}
                    </span>
                    <input
                      value={n}
                      onChange={(e) =>
                        setUnitNumbers((prev) => prev.map((v, vi) => (vi === i ? e.target.value : v)))
                      }
                      placeholder={isWing ? `e.g. ${selectedFloor}0${i + 1}` : `e.g. ${i + 1}`}
                      className="flex-1 min-w-0 px-2 py-1.5 border border-line rounded-r text-sm text-ink bg-white focus:border-navy"
                    />
                  </div>
                ))}
              </div>
              <Button loading={saving} disabled={unitNumbers.every((n) => !n.trim())} onClick={() => void saveUnits()}>
                Save {isWing ? "flats" : "houses"}
              </Button>
            </div>
          )}
          {error && <p className="text-sm text-danger">{error}</p>}
        </>
      )}
    </div>
  );
}

/** Tick several flats/houses of one Wing/Row and delete them together.
 * Same rules as deleting one at a time: a flat goes immediately; a
 * Bungalow house goes through the Admin (and scoped Sub-admin) approval,
 * or immediately when the society has no Admin yet; anything with a bill,
 * Resident or payment attached is refused and reported back. */
function BulkDeleteUnits({
  societyId, locations, properties, onChanged,
}: {
  societyId: string;
  locations: SocietyLocationOut[];
  properties: PropertyOut[];
  onChanged: () => void;
}) {
  const [locationId, setLocationId] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [progress, setProgress] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);

  const location = locations.find((l) => l.id === locationId);
  const isWing = location?.location_type === "WING";
  const units = properties
    .filter((p) => p.location_id === locationId)
    .sort(
      (a, b) =>
        (a.floor_number ?? 0) - (b.floor_number ?? 0) ||
        a.house_number.localeCompare(b.house_number, undefined, { numeric: true, sensitivity: "base" })
    );
  const numberOf = (id: string | null) => properties.find((p) => p.id === id)?.house_number ?? "";
  const allSelected = units.length > 0 && units.every((u) => selected.has(u.id));
  const kind = isWing ? "flat" : "house";

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function deleteSelected() {
    const chosen = units.filter((u) => selected.has(u.id));
    const message = isWing
      ? `Delete ${chosen.length} flat(s)? This can't be undone.`
      : `Delete ${chosen.length} house(s)? If this society has an Admin, they're only removed once the Admin ` +
        `(and the Row's Sub-admin, if any) approves; with no Admin yet they're deleted right away.`;
    if (!window.confirm(message)) return;

    // Merged-in houses first, so their main house isn't still referenced
    // when its own turn comes.
    const ordered = [...chosen].sort((a, b) => Number(!!b.merged_into_id) - Number(!!a.merged_into_id));
    const deleted: string[] = [];
    const requested: string[] = [];
    const failed: string[] = [];
    let firstError: string | null = null;
    setResult(null);
    for (const [i, unit] of ordered.entries()) {
      setProgress(`Deleting ${i + 1} of ${ordered.length}…`);
      try {
        if (isWing) {
          await societiesApi.deleteProperty(societyId, unit.id);
          deleted.push(unit.house_number);
        } else {
          const r = await societiesApi.requestPropertyDeletion(societyId, unit.id);
          (r.data.status === "APPROVED" ? deleted : requested).push(unit.house_number);
        }
      } catch (e) {
        failed.push(unit.house_number);
        firstError ??= apiErrorMessage(e, "Couldn't delete it.");
      }
    }
    setProgress(null);
    setSelected(new Set());
    onChanged();
    setResult(
      [
        deleted.length > 0 && `${deleted.length} deleted.`,
        requested.length > 0 && `${requested.length} sent to the Admin for approval: ${requested.join(", ")}.`,
        failed.length > 0 && `${failed.length} not deleted (${failed.join(", ")}) — ${firstError}`,
      ]
        .filter(Boolean)
        .join(" ")
    );
  }

  return (
    <div className="space-y-2 border border-line rounded p-3 bg-paper max-w-xl">
      <p className="text-sm font-medium text-navy">Delete several flats/houses</p>
      <select
        value={locationId}
        onChange={(e) => { setLocationId(e.target.value); setSelected(new Set()); setResult(null); }}
        className="w-full px-2 py-1.5 border border-line rounded text-sm text-ink bg-white focus:border-navy"
      >
        <option value="">Select a Wing or Row</option>
        {locations.map((l) => (
          <option key={l.id} value={l.id}>{l.name}</option>
        ))}
      </select>
      {locationId && units.length === 0 && <p className="text-xs text-navy-muted">Nothing on record here.</p>}
      {units.length > 0 && (
        <>
          <label className="flex items-center gap-2 text-sm text-ink">
            <input
              type="checkbox"
              checked={allSelected}
              onChange={() => setSelected(allSelected ? new Set() : new Set(units.map((u) => u.id)))}
            />
            Select all ({units.length})
          </label>
          <ul className="max-h-64 overflow-y-auto border border-line rounded bg-white divide-y divide-line">
            {units.map((u) => (
              <li key={u.id}>
                <label className="flex items-center gap-2 px-3 py-1.5 text-sm text-ink">
                  <input type="checkbox" checked={selected.has(u.id)} onChange={() => toggle(u.id)} />
                  <span className="flex-1">
                    {u.house_number}
                    {isWing && u.floor_number != null && <span className="text-xs text-navy-muted"> · Floor {u.floor_number}</span>}
                    {u.merged_into_id && (
                      <span className="text-xs text-navy-muted"> · merged into {numberOf(u.merged_into_id)}</span>
                    )}
                  </span>
                  {u.is_occupied && <span className="text-xs text-navy-muted">Resident linked</span>}
                </label>
              </li>
            ))}
          </ul>
          <Button variant="danger" disabled={selected.size === 0 || !!progress} onClick={() => void deleteSelected()}>
            {progress ?? `Delete selected ${kind}s (${selected.size})`}
          </Button>
        </>
      )}
      {result && <p className="text-xs text-navy-muted">{result}</p>}
    </div>
  );
}

/** Two houses on a Row billed and drawn as one: the merged house sits
 * inside the main house's outline and gets no monthly bill of its own. */
function MergeHouses({
  societyId, rows, properties, onChanged,
}: {
  societyId: string;
  rows: SocietyLocationOut[];
  properties: PropertyOut[];
  onChanged: () => void;
}) {
  const [rowId, setRowId] = useState("");
  const [mainId, setMainId] = useState("");
  const [mergeId, setMergeId] = useState("");
  const [error, setError] = useState<string | null>(null);

  const housesInRow = properties
    .filter((p) => p.location_id === rowId)
    .sort((a, b) => a.house_number.localeCompare(b.house_number, undefined, { numeric: true, sensitivity: "base" }));
  const hasMergedIn = (id: string) => housesInRow.some((p) => p.merged_into_id === id);
  const mainChoices = housesInRow.filter((p) => !p.merged_into_id);
  const mergeChoices = housesInRow.filter((p) => p.id !== mainId && !p.merged_into_id && !hasMergedIn(p.id));
  const merges = housesInRow.filter((p) => p.merged_into_id);
  const numberOf = (id: string | null) => properties.find((p) => p.id === id)?.house_number ?? "";

  const merge = useMutation({
    mutationFn: () => societiesApi.mergeProperty(societyId, mainId, mergeId),
    onSuccess: () => {
      setMergeId("");
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't merge these houses.")),
  });
  const unmerge = useMutation({
    mutationFn: (id: string) => societiesApi.unmergeProperty(societyId, id),
    onSuccess: () => {
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't unmerge.")),
  });

  const selectClass = "w-full px-2 py-1.5 border border-line rounded text-sm text-ink bg-white focus:border-navy";

  return (
    <div className="space-y-2 border border-line rounded p-3 bg-paper">
      <p className="text-sm font-medium text-navy">Merge two houses</p>
      <p className="text-xs text-navy-muted">
        The second house is drawn inside the main house&apos;s outline and gets no monthly bill of its own — only
        the main house is billed. Bills already generated stay as they are.
      </p>
      <div className="grid grid-cols-3 gap-2">
        <div>
          <label className="block text-xs text-navy-muted mb-1">Row</label>
          <select
            value={rowId}
            onChange={(e) => { setRowId(e.target.value); setMainId(""); setMergeId(""); setError(null); }}
            className={selectClass}
          >
            <option value="">Select a Row</option>
            {rows.map((r) => (
              <option key={r.id} value={r.id}>{r.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-xs text-navy-muted mb-1">Main house (billed)</label>
          <select
            value={mainId}
            onChange={(e) => { setMainId(e.target.value); setMergeId(""); setError(null); }}
            disabled={!rowId}
            className={selectClass}
          >
            <option value="">Select a house</option>
            {mainChoices.map((h) => (
              <option key={h.id} value={h.id}>{h.house_number}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-xs text-navy-muted mb-1">House to merge into it</label>
          <select
            value={mergeId}
            onChange={(e) => { setMergeId(e.target.value); setError(null); }}
            disabled={!mainId}
            className={selectClass}
          >
            <option value="">Select a house</option>
            {mergeChoices.map((h) => (
              <option key={h.id} value={h.id}>{h.house_number}</option>
            ))}
          </select>
        </div>
      </div>
      <Button variant="secondary" loading={merge.isPending} disabled={!mainId || !mergeId} onClick={() => merge.mutate()}>
        Merge
      </Button>
      {merges.length > 0 && (
        <ul className="space-y-1">
          {merges.map((m) => (
            <li key={m.id} className="flex items-center gap-2 text-sm text-ink">
              <span className="flex-1">
                {m.house_number} merged into {numberOf(m.merged_into_id)}
              </span>
              <button
                type="button"
                onClick={() => unmerge.mutate(m.id)}
                disabled={unmerge.isPending}
                className="text-xs text-navy-muted hover:text-danger underline"
              >
                Unmerge
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="text-xs text-danger">{error}</p>}
    </div>
  );
}

/**
 * User-requested replacement for "scroll the whole Row's house list to
 * find one, then click its buried + Add floor" — three boxes instead:
 * pick the Row, pick the house (narrowed to that Row), type the new
 * floor's number, Save. "Edit" beside Save covers fixing a typo'd house
 * number without having to open the full list either.
 */
function AddFloorToHouse({
  societyId, rows, properties, onChanged,
}: {
  societyId: string;
  rows: SocietyLocationOut[];
  properties: PropertyOut[];
  onChanged: () => void;
}) {
  const [rowId, setRowId] = useState("");
  const [houseId, setHouseId] = useState("");
  const [floorSuffix, setFloorSuffix] = useState("");
  const [editing, setEditing] = useState(false);
  const [houseNumberDraft, setHouseNumberDraft] = useState("");
  const [floorsAboveGround, setFloorsAboveGround] = useState("0");
  const [error, setError] = useState<string | null>(null);
  const [deleteRequested, setDeleteRequested] = useState<{ houseNumber: string; deleted: boolean } | null>(null);

  const housesInRow = properties
    .filter((p) => p.location_id === rowId)
    .sort((a, b) => a.house_number.localeCompare(b.house_number, undefined, { numeric: true, sensitivity: "base" }));
  const selectedHouse = housesInRow.find((h) => h.id === houseId);

  const addFloor = useMutation({
    mutationFn: () =>
      societiesApi.addProperty(societyId, rowId, `${selectedHouse?.house_number}-${floorSuffix.trim()}`, "BUNGALOW"),
    onSuccess: () => {
      setFloorSuffix("");
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't add — that number may already be in use.")),
  });

  const saveEdit = useMutation({
    mutationFn: () =>
      societiesApi.updateProperty(societyId, selectedHouse!.id, rowId, houseNumberDraft.trim(), "BUNGALOW"),
    onSuccess: () => {
      setEditing(false);
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't save — that number may already be in use.")),
  });

  // User-requested: unlike every other delete in this tool, a Bungalow
  // house/floor here isn't removed immediately — it needs the society's
  // Admin to sign off, plus its Sub-admin too if one is scoped to this
  // Row, before the real delete happens (property_delete_service).
  const remove = useMutation({
    mutationFn: () => societiesApi.requestPropertyDeletion(societyId, selectedHouse!.id),
    onSuccess: (r) => {
      // No Admin in the society yet -> nobody to approve, so it's deleted now.
      setDeleteRequested({ houseNumber: selectedHouse?.house_number ?? "", deleted: r.data.status === "APPROVED" });
      setHouseId("");
      setEditing(false);
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't request deletion.")),
  });

  function handleDelete() {
    if (!selectedHouse) return;
    if (window.confirm(
      `Delete "${selectedHouse.house_number}"? If this society has an Admin, it won't be removed until the Admin ` +
        `(and Sub-admin, if one covers this Row) approves. With no Admin yet, it's deleted right away.`
    )) {
      setDeleteRequested(null);
      remove.mutate();
    }
  }

  const saveFloorsAboveGround = useMutation({
    mutationFn: () => societiesApi.updatePropertyFloors(societyId, selectedHouse!.id, Number(floorsAboveGround)),
    onSuccess: () => {
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't update floors.")),
  });
  const floorsAboveGroundDirty = !!selectedHouse && Number(floorsAboveGround) !== selectedHouse.floors_above_ground;

  function handleRowChange(id: string) {
    setRowId(id);
    setHouseId("");
    setFloorSuffix("");
    setEditing(false);
    setError(null);
    setDeleteRequested(null);
  }
  function handleHouseChange(id: string, house: PropertyOut | undefined) {
    setHouseId(id);
    setFloorSuffix("");
    setEditing(false);
    setFloorsAboveGround(house ? String(house.floors_above_ground) : "0");
    setError(null);
    setDeleteRequested(null);
  }

  return (
    <div className="space-y-2 border border-line rounded p-3 bg-paper">
      <p className="text-sm font-medium text-navy">Add a floor to an existing house</p>
      <div className="grid grid-cols-3 gap-2">
        <div>
          <label className="block text-xs text-navy-muted mb-1">Row</label>
          <select
            value={rowId}
            onChange={(e) => handleRowChange(e.target.value)}
            className="w-full px-2 py-1.5 border border-line rounded text-sm text-ink bg-white focus:border-navy"
          >
            <option value="">Select a Row</option>
            {rows.map((r) => (
              <option key={r.id} value={r.id}>{r.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-xs text-navy-muted mb-1">House</label>
          <select
            value={houseId}
            onChange={(e) => handleHouseChange(e.target.value, housesInRow.find((h) => h.id === e.target.value))}
            disabled={!rowId}
            className="w-full px-2 py-1.5 border border-line rounded text-sm text-ink bg-white focus:border-navy disabled:bg-paper"
          >
            <option value="">Select a house</option>
            {housesInRow.map((h) => (
              <option key={h.id} value={h.id}>{h.house_number}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-xs text-navy-muted mb-1">New floor number</label>
          <input
            value={floorSuffix}
            onChange={(e) => setFloorSuffix(e.target.value)}
            placeholder="e.g. 1 or G"
            disabled={!houseId}
            className="w-full px-2 py-1.5 border border-line rounded text-sm text-ink bg-white focus:border-navy disabled:bg-paper"
          />
        </div>
      </div>

      {houseId && (
        <div className="flex items-center gap-1.5">
          <label className="text-xs text-navy-muted whitespace-nowrap">Floors above ground</label>
          <input
            type="number"
            min={0}
            value={floorsAboveGround}
            onChange={(e) => setFloorsAboveGround(e.target.value)}
            className="w-16 px-1.5 py-1 border border-line rounded text-sm text-ink bg-white focus:border-navy"
          />
          <Button
            variant="secondary"
            loading={saveFloorsAboveGround.isPending}
            disabled={!floorsAboveGroundDirty}
            onClick={() => saveFloorsAboveGround.mutate()}
          >
            Save
          </Button>
        </div>
      )}

      <div className="flex items-center gap-3">
        <Button
          variant="secondary"
          loading={addFloor.isPending}
          disabled={!houseId || !floorSuffix.trim()}
          onClick={() => addFloor.mutate()}
        >
          Save
        </Button>
        {houseId && !editing && (
          <button
            type="button"
            onClick={() => { setHouseNumberDraft(selectedHouse?.house_number ?? ""); setEditing(true); }}
            className="text-xs text-navy-muted hover:text-navy underline"
          >
            Edit &quot;{selectedHouse?.house_number}&quot;
          </button>
        )}
        {houseId && (
          <button
            type="button"
            onClick={handleDelete}
            disabled={remove.isPending}
            className="text-xs text-navy-muted hover:text-danger underline"
          >
            Delete
          </button>
        )}
      </div>

      {editing && selectedHouse && (
        <div className="flex items-center gap-2 pl-1">
          <input
            value={houseNumberDraft}
            onChange={(e) => setHouseNumberDraft(e.target.value)}
            autoFocus
            className="px-2 py-1 border border-line rounded text-sm text-ink bg-white focus:border-navy"
          />
          <Button variant="secondary" loading={saveEdit.isPending} disabled={!houseNumberDraft.trim()} onClick={() => saveEdit.mutate()}>
            Save
          </Button>
          <button type="button" onClick={() => setEditing(false)} className="text-xs text-navy-muted hover:text-danger px-1">
            Cancel
          </button>
        </div>
      )}

      {deleteRequested && (
        <p className="text-xs text-navy-muted">
          {deleteRequested.deleted
            ? `"${deleteRequested.houseNumber}" deleted — this society has no Admin yet, so no approval was needed.`
            : `Delete requested for "${deleteRequested.houseNumber}" — waiting on the Admin (and Sub-admin, if one ` +
              `covers this Row) to approve before it's actually removed.`}
        </p>
      )}
      {error && <p className="text-xs text-danger">{error}</p>}
    </div>
  );
}

function ExistingUnitRow({
  societyId, unit, locationId, unitPrefix, houseType, floors, onChanged,
}: {
  societyId: string;
  unit: PropertyOut;
  locationId: string;
  unitPrefix: string;
  houseType: HouseType;
  floors: number[];
  onChanged: () => void;
}) {
  const isWing = houseType === "FLAT";
  const [editing, setEditing] = useState(false);
  // User-reported: editing used to save house_number exactly as typed,
  // with no Wing/Row prefix enforced — unlike adding a new unit (which
  // always prefixes). Editing "12" to "23" saved literally "23" instead
  // of "B1-23". Pre-filling with the suffix only (stripping the prefix
  // if it's already there) and re-adding it on save fixes new edits, and
  // also self-heals an old un-prefixed number the next time it's edited.
  const [houseNumber, setHouseNumber] = useState(
    unit.house_number.startsWith(unitPrefix) ? unit.house_number.slice(unitPrefix.length) : unit.house_number
  );
  const [floorNumber, setFloorNumber] = useState(unit.floor_number != null ? String(unit.floor_number) : "");
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () =>
      societiesApi.updateProperty(
        societyId, unit.id, locationId, `${unitPrefix}${houseNumber.trim()}`, houseType,
        isWing ? Number(floorNumber) : undefined
      ),
    onSuccess: () => {
      setEditing(false);
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't save — that number may already be in use.")),
  });

  const remove = useMutation({
    mutationFn: () => societiesApi.deleteProperty(societyId, unit.id),
    onSuccess: () => {
      setError(null);
      onChanged();
    },
    onError: (e) => setError(apiErrorMessage(e, "Couldn't delete — it may already be linked to a Resident.")),
  });

  // Bungalow-specific actions (floors-above-ground, add-a-floor) moved to
  // the dedicated AddFloorToHouse tool above — this list is Wings/Flats-
  // only now (ExistingUnitRow is only ever called with houseType "FLAT").

  function handleDelete() {
    if (window.confirm(`Delete "${unit.house_number}"? This can't be undone.`)) {
      remove.mutate();
    }
  }

  if (!editing) {
    return (
      <li className="space-y-1.5 px-3 py-1.5 border border-line rounded bg-paper">
        <div className="text-sm text-ink flex items-center gap-2">
          <span className="flex-1">{unit.house_number}</span>
          <button
            type="button"
            onClick={() => {
              setHouseNumber(
                unit.house_number.startsWith(unitPrefix) ? unit.house_number.slice(unitPrefix.length) : unit.house_number
              );
              setFloorNumber(unit.floor_number != null ? String(unit.floor_number) : "");
              setError(null);
              setEditing(true);
            }}
            className="text-xs text-navy-muted hover:text-navy underline"
          >
            Edit
          </button>
          <button
            type="button"
            onClick={handleDelete}
            disabled={remove.isPending}
            className="text-xs text-navy-muted hover:text-danger underline"
          >
            Delete
          </button>
        </div>
        {error && <p className="text-xs text-danger">{error}</p>}
      </li>
    );
  }

  return (
    <li className="space-y-1 px-3 py-1.5 border border-navy rounded">
      <div className="flex gap-2 items-center">
        <div className="flex flex-1 min-w-0">
          {unitPrefix && (
            <span className="px-2 py-1 border border-r-0 border-line rounded-l text-sm text-navy-muted bg-paper whitespace-nowrap overflow-hidden text-ellipsis max-w-[40%]">
              {unitPrefix}
            </span>
          )}
          <input
            value={houseNumber}
            onChange={(e) => setHouseNumber(e.target.value)}
            autoFocus
            className={`flex-1 min-w-0 px-2 py-1 border border-line text-sm text-ink bg-white focus:border-navy ${
              unitPrefix ? "rounded-r" : "rounded"
            }`}
          />
        </div>
        {isWing && (
          <select
            value={floorNumber}
            onChange={(e) => setFloorNumber(e.target.value)}
            className="px-2 py-1 border border-line rounded text-sm text-ink bg-white focus:border-navy"
          >
            {floors.map((f) => (
              <option key={f} value={f}>Floor {f}</option>
            ))}
          </select>
        )}
        <Button
          variant="secondary"
          loading={save.isPending}
          disabled={!houseNumber.trim() || (isWing && !floorNumber)}
          onClick={() => save.mutate()}
        >
          Save
        </Button>
        <button type="button" onClick={() => setEditing(false)} className="text-xs text-navy-muted hover:text-danger px-1">
          Cancel
        </button>
      </div>
      {error && <p className="text-xs text-danger">{error}</p>}
    </li>
  );
}

function QuickAddFloor({ onAdd }: { onAdd: (floorNumber: number) => void }) {
  const [floor, setFloor] = useState("");
  return (
    <div className="flex gap-2 items-end">
      <Input
        label="This Wing has no floors yet — add one" type="number" value={floor}
        onChange={(e) => setFloor(e.target.value)} placeholder="e.g. 1"
      />
      <Button
        disabled={!floor.trim()}
        onClick={() => { onAdd(Number(floor)); setFloor(""); }}
      >
        Add floor
      </Button>
    </div>
  );
}
