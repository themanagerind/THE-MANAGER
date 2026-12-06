import { apiClient } from "@/api/client";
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
}

export interface OTPVerifyOut {
  tokens: TokenOut | null;
  accounts: AccountChoice[] | null;
  otp_session_token: string | null;
}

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
    apiClient.post<OTPVerifyOut>("/auth/otp/verify", { mobile, otp }),

  selectAccount: (otpSessionToken: string, userId: string) =>
    apiClient.post<TokenOut>("/auth/select-account", { otp_session_token: otpSessionToken, user_id: userId }),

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
