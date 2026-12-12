import { apiClient } from "@/api/client";
import type { Role, UserStatus } from "@/types/enums";

/** Manager/Security Guard accounts — Admin creates them directly (no
 * property link, no approval wait, unlike Admin/Resident signup), since
 * both are third-party hired staff, not flat owners/tenants. */
export interface StaffOut {
  id: string;
  society_id: string;
  full_name: string;
  mobile: string;
  email: string | null;
  role: Extract<Role, "MANAGER" | "SECURITY_GUARD">;
  status: UserStatus;
  assigned_at: string;
}

/** Manager login approval per phone (user-requested). */
export type DeviceLoginStatus = "PENDING" | "APPROVED" | "DENIED" | "EXPIRED" | "REVOKED";
export type LoginApprovalMode = "NEW_DEVICE" | "EVERY_LOGIN";

export interface ManagerLoginRequestOut {
  id: string;
  user_id: string;
  manager_name: string;
  device_label: string;
  status: DeviceLoginStatus;
  requested_at: string;
  expires_at: string;
}

export interface StaffDeviceOut {
  id: string;
  device_label: string;
  status: DeviceLoginStatus;
  requested_at: string;
  decided_at: string | null;
  decided_by_name: string | null;
  last_used_at: string | null;
}

export const LOGIN_REQUEST_STATUS_LABEL: Record<string, string> = {
  PENDING: "Waiting for an answer",
  APPROVED: "Allowed",
  DENIED: "Denied",
  EXPIRED: "Expired (nobody answered in 30 minutes)",
  REVOKED: "Allowed, later signed out",
};

export const staffApi = {
  list: () => apiClient.get<StaffOut[]>("/staff"),
  create: (input: { full_name: string; mobile: string; email?: string; role: "MANAGER" | "SECURITY_GUARD" }) =>
    apiClient.post<StaffOut>("/staff", input),
  remove: (userId: string) => apiClient.delete(`/staff/${userId}`),
  loginRequests: () => apiClient.get<ManagerLoginRequestOut[]>("/staff/login-requests"),
  decideLoginRequest: (requestId: string, approve: boolean) =>
    apiClient.post<ManagerLoginRequestOut>(`/staff/login-requests/${requestId}/decision`, { approve }),
  devices: (userId: string) => apiClient.get<StaffDeviceOut[]>(`/staff/${userId}/devices`),
  signOutEverywhere: (userId: string) => apiClient.post(`/staff/${userId}/sign-out-everywhere`),
  loginSettings: () => apiClient.get<{ manager_login_approval: LoginApprovalMode }>("/staff/login-settings"),
  updateLoginSettings: (mode: LoginApprovalMode) =>
    apiClient.put<{ manager_login_approval: LoginApprovalMode }>("/staff/login-settings", { manager_login_approval: mode }),
};
