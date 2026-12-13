import { apiClient } from "@/api/client";
import type { WalkInRequestStatus } from "@/types/enums";

/** Phase 1 in-app notifications (user-requested) — a targeted, per-
 * Resident feed, distinct from the broadcast-only /notices. Started as
 * MAINTENANCE_OVERDUE-only (a daily cron script), since extended to
 * every significant decision/assignment flow backend-side (audit
 * finding — notifications only ever existed for the visitor module).
 * NotificationBell uses `type` to pick where a tap goes, and shows
 * Allow/Deny on a VISITOR_WALK_IN_REQUEST while it's still waiting. */
export type ResidentNotificationType =
  | "MAINTENANCE_OVERDUE"
  | "VISITOR_ENTERED"
  | "VISITOR_WALK_IN_REQUEST"
  | "COMPLAINT_ASSIGNED"
  | "COMPLAINT_STATUS_CHANGED"
  | "AMENITY_BOOKING_DECIDED"
  | "EXPENSE_BILL_DECIDED"
  | "MANAGER_LOGIN_REQUEST"
  | "PAYMENT_APPROVED"
  | "PAYMENT_REJECTED";

export interface ResidentNotificationOut {
  id: string;
  type: ResidentNotificationType;
  title: string;
  message: string;
  related_due_id: string | null;
  is_read: boolean;
  created_at: string;
  /** VISITOR_WALK_IN_REQUEST only: the request and its live status. */
  walk_in_request_id?: string | null;
  walk_in_status?: WalkInRequestStatus | null;
  /** MANAGER_LOGIN_REQUEST only (Admin/Sub-admin bell): the request and its live status. */
  login_request_id?: string | null;
  login_request_status?: "PENDING" | "APPROVED" | "DENIED" | "EXPIRED" | "REVOKED" | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  skip: number;
  limit: number;
}

export const notificationsApi = {
  mine: (skip = 0, limit = 20) => apiClient.get<Page<ResidentNotificationOut>>("/notifications/mine", { params: { skip, limit } }),
  unreadCount: () => apiClient.get<{ count: number }>("/notifications/unread-count"),
  markRead: (id: string) => apiClient.patch<ResidentNotificationOut>(`/notifications/${id}/read`),
  markAllRead: () => apiClient.post<{ count: number }>("/notifications/mark-all-read"),
  /** subscription is the browser's PushSubscription.toJSON() shape
   * ({endpoint, keys: {p256dh, auth}}) — stored opaque server-side. */
  subscribePush: (subscription: unknown, deviceId?: string) =>
    apiClient.post("/notifications/push-subscriptions", { subscription, platform: "WEB", device_id: deviceId }),
  unsubscribePush: (subscription: unknown) =>
    apiClient.post("/notifications/push-subscriptions/unsubscribe", { subscription, platform: "WEB" }),
};
