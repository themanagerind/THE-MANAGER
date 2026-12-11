import { apiClient } from "@/api/client";
import type { PropertyOut } from "@/api/properties";
import type {
  HouseType, LocationType, RelationshipType, RoleRequestStatus, SocietyStatus, UserStatus,
} from "@/types/enums";

/** A Platform Owner's pending/decided request to delete a Bungalow house/
 * floor-property — needs the society's Admin to sign off, plus its
 * Sub-admin too if one is scoped to that Row, before the delete actually
 * happens (see backend PropertyDeleteRequest's own docstring). */
export interface PropertyDeleteRequestOut {
  id: string;
  society_id: string;
  property_id: string;
  location_id: string;
  house_number: string;
  requested_by: string;
  requested_at: string;
  status: RoleRequestStatus;
  admin_approved: boolean | null;
  admin_decided_at: string | null;
  admin_decision_reason: string | null;
  sub_admin_approval_required: boolean;
  sub_admin_approved: boolean | null;
  sub_admin_decided_at: string | null;
  sub_admin_decision_reason: string | null;
}

export interface SocietyOut {
  id: string;
  name: string;
  code: string;
  status: SocietyStatus;
  address: string | null;
  city: string | null;
  state: string | null;
  pincode: string | null;
  latitude: number | null;
  longitude: number | null;
  created_at: string;
  /** Fixed at creation, never editable after — see SocietyCreateInput's
   * own comment for why. */
  structure_type: HouseType;
  /** User-requested: whether this society's Admin can add/edit Wings/
   * Rows/Flats themselves — a Platform Owner toggle, defaults true. */
  admin_can_manage_properties: boolean;
  /** Audit fix: who/when this was last changed — null until the first
   * time a Platform Owner actually flips it. */
  admin_mapping_updated_by: string | null;
  admin_mapping_updated_at: string | null;
}

export interface SocietyLocationOut {
  id: string;
  society_id: string;
  name: string;
  location_type: LocationType;
  created_at: string;
}

export interface SocietyLookupOut {
  id: string;
  name: string;
  structure_type: HouseType;
}

export interface SocietySearchResultOut {
  id: string;
  name: string;
  city: string | null;
}

export interface SocietyCreateInput {
  name: string;
  address: string;
  city: string;
  state: string;
  pincode: string;
  /** Required — a society is Flats-structured (Wings/Flats) or
   * Bungalow-structured (Rows/Houses), never both, and this can't be
   * changed after creation (changing it would orphan whatever Wings/
   * Rows/Flats/Houses already exist) — `code` is never sent either; the
   * backend auto-generates a guaranteed-unique one. */
  structure_type: HouseType;
  /** Optional, along with latitude/longitude below — a Platform Owner
   * can add Wings/Rows right at creation, or leave this empty and let
   * the Admin add them later from the Properties page. Every entry's
   * location_type must match structure_type (backend rejects otherwise). */
  locations?: { name: string; location_type: LocationType }[];
  /** GPS pin — optional, but both-or-neither (backend rejects a lone
   * coordinate). */
  latitude?: number;
  longitude?: number;
}

export interface SocietyReportOut {
  society_id: string;
  name: string;
  code: string;
  status: SocietyStatus;
  city: string | null;
  state: string | null;
  structure_type: HouseType;
  total_flats: number;
  total_houses: number;
  total_properties: number;
  total_residents: number;
  admin_name: string | null;
  admin_mobile: string | null;
  /** User-requested: cumulative-ever wallet points credited to this
   * society's Residents (not a current balance — some may be redeemed). */
  total_points_added: number;
}

export interface SocietyUpdateInput {
  name: string;
  address: string;
  city: string;
  state: string;
  pincode: string;
  latitude?: number;
  longitude?: number;
}

export interface ResidentHouseOut {
  property_id: string;
  house_number: string;
  location_id: string;
  location_name: string;
  relationship_type: RelationshipType;
}

/** Super Admin's society-wise resident directory row. */
export interface SocietyResidentOut {
  id: string;
  full_name: string;
  mobile: string;
  email: string | null;
  status: UserStatus;
  houses: ResidentHouseOut[];
}

export const societiesApi = {
  /** Platform Owner creates a society directly from their dashboard —
   * the only way a society comes into existence now. ACTIVE immediately. */
  create: (input: SocietyCreateInput) => apiClient.post<SocietyOut>("/societies", input),
  /** Platform Owner edits name/address/city/state/pincode after creation
   * — `code` stays fixed (see backend SocietyUpdateIn's docstring). */
  update: (id: string, input: SocietyUpdateInput) => apiClient.patch<SocietyOut>(`/societies/${id}`, input),
  /** Public — used by the Admin/Resident signup forms to resolve a
   * society code to its id/name before submitting. */
  lookup: (code: string) => apiClient.get<SocietyLookupOut>(`/societies/lookup/${encodeURIComponent(code)}`),
  /** Any authenticated role with a society_id — powers the sidebar
   * header's Security Guard case (AppShell.tsx). 404 for Platform Owner. */
  me: () => apiClient.get<SocietyLookupOut>("/societies/me"),
  /** Public — name-search picker alternative to typing the exact code.
   * Backend enforces a 3-char minimum and rate-limits by IP; never
   * returns `code` (see SocietySearchResultOut). */
  search: (q: string) => apiClient.get<SocietySearchResultOut[]>("/societies/search", { params: { q } }),
  list: () => apiClient.get<SocietyOut[]>("/societies"),
  /** Public — no auth required. Powers the property picker on the Admin/
   * Resident signup forms (Section 26): every ACTIVE property already on
   * record for this society, so a signee can pick their own house right
   * at signup instead of an Admin linking it afterward. Empty for an
   * unknown or not-yet-ACTIVE society, same as lookup/search. */
  publicProperties: (societyId: string) =>
    apiClient.get<PropertyOut[]>(`/societies/${societyId}/properties/public`),
  /** Public — no auth required. Pairs with publicProperties above to power
   * the Wing/Row -> Floor -> Flat picker on the Admin signup form. */
  publicLocations: (societyId: string) =>
    apiClient.get<SocietyLocationOut[]>(`/societies/${societyId}/locations/public`),
  /** Platform Owner reporting dashboard — per-society flats/houses on
   * record, active Resident count, and Admin name/mobile, in one call. */
  reports: () => apiClient.get<SocietyReportOut[]>("/societies/reports"),
  approve: (id: string) => apiClient.post<SocietyOut>(`/societies/${id}/approve`),
  updateStatus: (id: string, status: SocietyStatus) =>
    apiClient.patch<SocietyOut>(`/societies/${id}/status`, { status }),
  /** User-requested: lock/unlock this society's Admin from adding/
   * editing Wings/Rows/Flats themselves — Platform Owner's own equivalent
   * actions (below, the add/update/delete Location/Property calls) are
   * never affected by this. */
  updateAdminPropertyMappingPermission: (id: string, enabled: boolean) =>
    apiClient.patch<SocietyOut>(`/societies/${id}/admin-property-mapping-permission`, {
      admin_can_manage_properties: enabled,
    }),
  /** Platform Owner viewing/adding a society's Wings/Rows straight from
   * the Societies page's Edit modal — same data the Admin manages from
   * their own Properties page, reachable without switching roles. */
  listLocations: (id: string) => apiClient.get<SocietyLocationOut[]>(`/societies/${id}/locations`),
  addLocation: (id: string, name: string, locationType: LocationType) =>
    apiClient.post<SocietyLocationOut>(`/societies/${id}/locations`, { name, location_type: locationType }),
  /** Renaming is always allowed; changing WING<->ROW only succeeds while
   * no Property yet points at it (backend rejects with a 409 naming how
   * many properties are in the way). */
  updateLocation: (societyId: string, locationId: string, name: string, locationType: LocationType) =>
    apiClient.patch<SocietyLocationOut>(`/societies/${societyId}/locations/${locationId}`, {
      name, location_type: locationType,
    }),
  /** Removing a wrongly-added (or no-longer-needed) Wing/Row — only
   * succeeds while nothing is mapped under it yet (409 otherwise). */
  deleteLocation: (societyId: string, locationId: string) =>
    apiClient.delete(`/societies/${societyId}/locations/${locationId}`),
  /** Bulk-generates every tower/floor/flat combination in one request —
   * one Wing per entry in `wings`, each with its own floor count and
   * flats/floor (a taller tower next to a shorter one is fine). A Wing
   * with no name gets an auto-generated one server-side ("Tower N").
   * `floor_overrides` lists per-floor exceptions to that Wing's default
   * flats_per_floor (e.g. a ground floor with fewer flats). */
  generateFlatsStructure: (
    id: string,
    wings: {
      name?: string;
      floor_count: number;
      flats_per_floor: number;
      floor_overrides?: { floor_number: number; flats: number }[];
    }[]
  ) => apiClient.post<PropertyOut[]>(`/societies/${id}/structure/flats`, { wings }),
  /** Bulk-generates every row/house at ground-floor-only — extra storeys
   * per house are set afterward via updatePropertyFloors. */
  generateBungalowStructure: (id: string, rows: number | string[], housesPerRow: number) =>
    apiClient.post<PropertyOut[]>(`/societies/${id}/structure/bungalows`, {
      ...(Array.isArray(rows) ? { row_names: rows } : { row_count: rows }),
      houses_per_row: housesPerRow,
    }),
  listProperties: (id: string) => apiClient.get<PropertyOut[]>(`/societies/${id}/properties`),
  listResidents: (id: string) => apiClient.get<SocietyResidentOut[]>(`/societies/${id}/residents`),
  updatePropertyFloors: (societyId: string, propertyId: string, floorsAboveGround: number) =>
    apiClient.patch<PropertyOut>(`/societies/${societyId}/properties/${propertyId}/floors`, {
      floors_above_ground: floorsAboveGround,
    }),
  /** The Society Mapping page's Flats & Houses-mapping step — one Property
   * with a specific, hand-typed house_number on a chosen Wing + floor
   * (FLAT) or Row (BUNGALOW, no floor). */
  addProperty: (
    societyId: string, locationId: string, houseNumber: string, houseType: HouseType, floorNumber?: number
  ) =>
    apiClient.post<PropertyOut>(`/societies/${societyId}/properties`, {
      location_id: locationId, house_number: houseNumber, house_type: houseType, floor_number: floorNumber,
    }),
  /** Correcting a Wing/Row/floor/house-number typo made while mapping —
   * full replace, same shape as addProperty. */
  updateProperty: (
    societyId: string, propertyId: string, locationId: string, houseNumber: string, houseType: HouseType,
    floorNumber?: number
  ) =>
    apiClient.patch<PropertyOut>(`/societies/${societyId}/properties/${propertyId}`, {
      location_id: locationId, house_number: houseNumber, house_type: houseType, floor_number: floorNumber,
    }),
  /** Removing a wrongly-added Property — only succeeds while nothing else
   * (a Resident, a payment...) references it yet. */
  deleteProperty: (societyId: string, propertyId: string) =>
    apiClient.delete(`/societies/${societyId}/properties/${propertyId}`),
  /** User-requested: unlike deleteProperty above (immediate), deleting a
   * Bungalow house/floor from "Add a floor to an existing house" needs
   * the society's Admin to sign off, plus its Sub-admin too if one is
   * scoped to that Row — the real delete only happens once both required
   * approvals are in. */
  requestPropertyDeletion: (societyId: string, propertyId: string) =>
    apiClient.post<PropertyDeleteRequestOut>(`/societies/${societyId}/properties/${propertyId}/delete-request`),
  /** Folds `mergePropertyId` into `mainPropertyId` — drawn as one, billed once. */
  mergeProperty: (societyId: string, mainPropertyId: string, mergePropertyId: string) =>
    apiClient.post<PropertyOut>(`/societies/${societyId}/properties/${mainPropertyId}/merge`, {
      merge_property_id: mergePropertyId,
    }),
  unmergeProperty: (societyId: string, propertyId: string) =>
    apiClient.delete<PropertyOut>(`/societies/${societyId}/properties/${propertyId}/merge`),
};

export const propertyDeleteRequestsApi = {
  pendingForAdmin: () => apiClient.get<PropertyDeleteRequestOut[]>("/properties/delete-requests/pending"),
  decideAsAdmin: (requestId: string, approve: boolean, decisionReason?: string) =>
    apiClient.post<PropertyDeleteRequestOut>(`/properties/delete-requests/${requestId}/decision`, {
      approve, decision_reason: decisionReason,
    }),
  pendingForSubAdmin: () => apiClient.get<PropertyDeleteRequestOut[]>("/properties/delete-requests/pending/mine"),
  decideAsSubAdmin: (requestId: string, approve: boolean, decisionReason?: string) =>
    apiClient.post<PropertyDeleteRequestOut>(`/properties/delete-requests/${requestId}/decision/mine`, {
      approve, decision_reason: decisionReason,
    }),
};

export const locationsApi = {
  list: () => apiClient.get<SocietyLocationOut[]>("/properties/locations"),
  create: (name: string, locationType: LocationType) =>
    apiClient.post<SocietyLocationOut>("/properties/locations", { name, location_type: locationType }),
};

export const propertyAdminApi = {
  create: (locationId: string, houseNumber: string, houseType: HouseType, floorNumber?: number) =>
    apiClient.post("/properties", { location_id: locationId, house_number: houseNumber, house_type: houseType, floor_number: floorNumber }),
};
