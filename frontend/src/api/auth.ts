import { apiClient } from "@/api/client";
import { deviceLabel, getDeviceId } from "@/lib/device";
import type { Role } from "@/types/enums";

export interface TokenOut {
  access_token: string;
  refresh_token: string;
  token_type: string;
  active_role: Role;
  available_roles: Role[];
}

export interface AccountChoice {
  user_id: string;
  society_id: string | null;
  society_name: string | null;
  full_name: string;
  roles: Role[];
  /** A Manager account whose login on this phone still needs the
   * Admin/Sub-admin to Allow it. */
  needs_approval?: boolean;
  /** GET /auth/my-accounts only: the account this session is in, and
   * counts of what's waiting there (null for a society that hasn't
   * allowed this phone yet). */
  is_current?: boolean;
  unread_count?: number | null;
  open_complaints?: number | null;
  open_todos?: number | null;
}

/** One society's answer to "Ask approval for all" (user-requested). */
export interface BatchLoginItem {
  user_id: string;
  society_name: string | null;
  /** READY = this phone is already allowed there; PENDING = request sent. */
  status: "READY" | "PENDING";
  poll_token: string | null;
  expires_at: string | null;
}

/** Returned instead of tokens while a Manager's phone waits for the
 * Admin/Sub-admin to Allow it (user-requested). */
export interface LoginPendingOut {
  pending: true;
  request_id: string;
  poll_token: string;
  society_name: string | null;
  expires_at: string;
}

export type LoginRequestStatus = "PENDING" | "APPROVED" | "DENIED" | "EXPIRED" | "REVOKED";

export interface LoginRequestStatusOut {
  status: LoginRequestStatus;
  society_name: string | null;
  expires_at: string | null;
  tokens: TokenOut | null;
}

export interface OTPVerifyOut {
  tokens: TokenOut | null;
  accounts: AccountChoice[] | null;
  otp_session_token: string | null;
  pending?: LoginPendingOut | null;
}

export function isPending(x: TokenOut | LoginPendingOut): x is LoginPendingOut {
  return (x as LoginPendingOut).pending === true;
}

/** Sent with every login so a Manager's phone can be recognised. */
const device = () => ({ device_id: getDeviceId(), device_label: deviceLabel() });

export interface CurrentUserOut {
  user_id: string;
  society_id: string | null;
  active_role: Role;
  /** Re-derived from the DB on every request (see app/core/security.py
   * get_current_user) — never a stale snapshot from token-issue time. */
  available_roles: Role[];
}

export const authApi = {
  requestOtp: (mobile: string) =>
    apiClient.post<{ message: string; dev_otp?: string | null }>("/auth/otp/request", { mobile }),

  verifyOtp: (mobile: string, otp: string) =>
    apiClient.post<OTPVerifyOut>("/auth/otp/verify", { mobile, otp, ...device() }),

  selectAccount: (otpSessionToken: string, userId: string) =>
    apiClient.post<TokenOut | LoginPendingOut>("/auth/select-account", {
      otp_session_token: otpSessionToken, user_id: userId, ...device(),
    }),

  requestAllApprovals: (otpSessionToken: string, userIds: string[]) =>
    apiClient.post<BatchLoginItem[]>("/auth/login-requests/batch", {
      otp_session_token: otpSessionToken, user_ids: userIds, ...device(),
    }),

  myAccounts: () => apiClient.get<AccountChoice[]>("/auth/my-accounts", { params: { device_id: getDeviceId() } }),

  switchAccount: (userId: string, refreshToken: string) =>
    apiClient.post<TokenOut | LoginPendingOut>("/auth/switch-account", {
      user_id: userId, refresh_token: refreshToken, ...device(),
    }),

  loginRequestStatus: (pollToken: string) =>
    apiClient.post<LoginRequestStatusOut>("/auth/login-requests/status", { poll_token: pollToken }),

  resendLoginRequest: (pollToken: string) =>
    apiClient.post<LoginPendingOut>("/auth/login-requests/resend", { poll_token: pollToken }),

  // refreshToken required (audit finding — backend/app/services/auth_service.py's
  // switch_role consumes this exact token's jti and issues a fresh one, so
  // a pre-switch token is never left orphaned/un-revocable).
  switchRole: (activeRole: Role, refreshToken: string) =>
    apiClient.post<TokenOut>("/auth/switch-role", { active_role: activeRole, refresh_token: refreshToken }),

  refresh: (refreshToken: string) =>
    apiClient.post<TokenOut>("/auth/token/refresh", { refresh_token: refreshToken }),

  logout: (refreshToken: string) => apiClient.post("/auth/logout", { refresh_token: refreshToken }),

  // User-requested "logout from all devices" — unlike logout, takes no
  // refresh_token (there's no single session to target); revokes every
  // refresh token this account holds, so every other device is signed
  // out the next time it tries to refresh.
  logoutAll: () => apiClient.post("/auth/logout-all"),

  me: () => apiClient.get<CurrentUserOut>("/auth/me"),
};
