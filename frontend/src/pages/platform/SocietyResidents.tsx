import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { societiesApi } from "@/api/societies";
import { Loader, EmptyState, ErrorState } from "@/components/States";
import { Table } from "@/components/Table";
import { Badge } from "@/components/Badge";
import type { RelationshipType, UserStatus } from "@/types/enums";

interface Row {
  key: string;
  name: string;
  mobile: string;
  status: UserStatus;
  houseNumber: string | null;
  locationId: string | null;
  relationship: RelationshipType | null;
}

/** Super Admin's read-only view of one society's residents — who lives in
 * which flat/house, with their mobile. One row per flat/house a resident
 * is linked to (a resident with none still gets one row). */
export function SocietyResidents() {
  const { societyId } = useParams<{ societyId: string }>();
  const [locationId, setLocationId] = useState("");
  const [search, setSearch] = useState("");

  const societiesQuery = useQuery({
    queryKey: ["platform", "societies"],
    queryFn: () => societiesApi.list().then((r) => r.data),
  });
  const society = societiesQuery.data?.find((s) => s.id === societyId);

  const residentsQuery = useQuery({
    queryKey: ["platform", "societies", societyId, "residents"],
    queryFn: () => societiesApi.listResidents(societyId!).then((r) => r.data),
    enabled: !!societyId,
  });

  const rows: Row[] = (residentsQuery.data ?? []).flatMap((r): Row[] =>
    r.houses.length > 0
      ? r.houses.map((h) => ({
          key: `${r.id}:${h.property_id}`, name: r.full_name, mobile: r.mobile, status: r.status,
          houseNumber: h.house_number, locationId: h.location_id, relationship: h.relationship_type,
        }))
      : [{
          key: r.id, name: r.full_name, mobile: r.mobile, status: r.status,
          houseNumber: null, locationId: null, relationship: null,
        }]
  );

  const locations = Array.from(
    new Map(
      (residentsQuery.data ?? []).flatMap((r) => r.houses.map((h) => [h.location_id, h.location_name] as const))
    )
  ).sort((a, b) => a[1].localeCompare(b[1], undefined, { numeric: true, sensitivity: "base" }));

  const term = search.trim().toLowerCase();
  const visible = rows
    .filter((row) => !locationId || row.locationId === locationId)
    .filter(
      (row) =>
        !term ||
        row.name.toLowerCase().includes(term) ||
        row.mobile.includes(term) ||
        (row.houseNumber ?? "").toLowerCase().includes(term)
    )
    .sort((a, b) =>
      (a.houseNumber ?? "~").localeCompare(b.houseNumber ?? "~", undefined, { numeric: true, sensitivity: "base" })
    );

  if (!societyId) return <ErrorState message="No society specified." />;

  return (
    <div className="space-y-4">
      <div>
        <Link to="/platform/societies" className="text-sm text-navy-muted hover:text-navy underline">
          &larr; Back to Societies
        </Link>
        <h1 className="text-xl font-semibold text-navy mt-1">Residents {society ? `— ${society.name}` : ""}</h1>
        <p className="text-sm text-navy-muted">Who lives in which flat/house. Read-only — the society&apos;s Admin manages residents.</p>
      </div>

      {residentsQuery.isLoading && <Loader />}
      {residentsQuery.isError && (
        <ErrorState message="Couldn't load residents." onRetry={() => residentsQuery.refetch()} />
      )}
      {residentsQuery.data && residentsQuery.data.length === 0 && <EmptyState title="No residents yet" />}

      {rows.length > 0 && (
        <>
          <div className="flex gap-2 flex-wrap items-end">
            <div>
              <label className="block text-sm text-navy-muted mb-1">Wing / Row</label>
              <select
                value={locationId}
                onChange={(e) => setLocationId(e.target.value)}
                className="px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
              >
                <option value="">All</option>
                {locations.map(([id, name]) => (
                  <option key={id} value={id}>{name}</option>
                ))}
              </select>
            </div>
            <div className="flex-1 min-w-[12rem]">
              <label className="block text-sm text-navy-muted mb-1">Search</label>
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Name, flat/house or mobile"
                className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
              />
            </div>
          </div>
          <p className="text-xs text-navy-muted">{visible.length} shown</p>
          {visible.length === 0 ? (
            <EmptyState title="No matching residents" />
          ) : (
            <Table<Row>
              keyFor={(row) => row.key}
              columns={[
                { header: "Flat / House", render: (row) => row.houseNumber ?? "—" },
                { header: "Name", render: (row) => <span className="font-medium">{row.name}</span> },
                {
                  header: "Owner / Tenant",
                  render: (row) => (row.relationship ? (row.relationship === "OWNER" ? "Owner" : "Tenant") : "—"),
                },
                { header: "Mobile", render: (row) => row.mobile },
                { header: "Status", render: (row) => <Badge status={row.status}>{row.status}</Badge> },
              ]}
              rows={visible}
            />
          )}
        </>
      )}
    </div>
  );
}
