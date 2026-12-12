import { apiClient } from "@/api/client";
import { enqueue } from "@/api/offlineQueue";
import type { BookingStatus } from "@/types/enums";

export interface AmenityOut {
  id: string;
  society_id: string;
  name: string;
  description: string | null;
  is_active: boolean;
}

export interface AmenityBookingOut {
  id: string;
  society_id: string;
  amenity_id: string;
  property_id: string;
  resident_id: string;
  booking_date: string;
  start_time: string;
  end_time: string;
  status: BookingStatus;
  created_at: string;
  amenity_name?: string | null;
  property_house_number?: string | null;
  location_name?: string | null;
  resident_name?: string | null;
}

/** "07:00:00" → "07:00" for display. */
export function bookingTime(b: Pick<AmenityBookingOut, "start_time" | "end_time">): string {
  return `${b.start_time.slice(0, 5)}–${b.end_time.slice(0, 5)}`;
}

export interface BookingCreateInput {
  amenity_id: string;
  property_id: string;
  booking_date: string;
  start_time: string;
  end_time: string;
}

/** A taken slot for an amenity/date — no resident identity, just that the
 * time is occupied (PENDING or APPROVED), so a Resident can pick another. */
export interface AmenitySlotOut {
  start_time: string;
  end_time: string;
  status: BookingStatus;
}

export interface Page<T> {
  items: T[];
  total: number;
  skip: number;
  limit: number;
}

export const amenitiesApi = {
  list: () => apiClient.get<AmenityOut[]>("/amenities"),
  create: (name: string, description?: string) => apiClient.post<AmenityOut>("/amenities", { name, description }),
  bookings: (skip = 0, limit = 20) =>
    apiClient.get<Page<AmenityBookingOut>>("/amenities/bookings", { params: { skip, limit } }),
  /** Offline-queue rollout (second write converted after Complaints) —
   * same pattern as paymentsApi.submit/complaintsApi.create: the
   * idempotency_key already included guarantees a safe replay once
   * connectivity returns. */
  createBooking: async (input: BookingCreateInput) => {
    const body = { ...input, idempotency_key: crypto.randomUUID() };
    try {
      return await apiClient.post<AmenityBookingOut>("/amenities/bookings", body);
    } catch (e) {
      const isNetworkError = !(e as { response?: unknown })?.response;
      if (isNetworkError && !navigator.onLine) {
        await enqueue("post", "/amenities/bookings", body);
        return { data: null, queued: true } as unknown as { data: AmenityBookingOut };
      }
      throw e;
    }
  },
  occupiedSlots: (amenityId: string, bookingDate: string) =>
    apiClient.get<AmenitySlotOut[]>(`/amenities/${amenityId}/slots`, { params: { booking_date: bookingDate } }),
  decideBooking: (id: string, approve: boolean) =>
    apiClient.post<AmenityBookingOut>(`/amenities/bookings/${id}/decision`, { approve }),
};
