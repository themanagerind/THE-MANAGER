import { useQuery } from "@tanstack/react-query";
import { authApi, type AccountChoice } from "@/api/auth";
import { useAuth } from "@/auth/AuthContext";

const ROLE_LABEL: Record<string, string> = {
  ADMIN: "Admin", SUB_ADMIN: "Sub-admin", MANAGER: "Manager", RESIDENT: "Resident", SECURITY_GUARD: "Guard",
};

export function roleNames(a: AccountChoice): string {
  return a.roles.map((r) => ROLE_LABEL[r] ?? r).join(", ");
}

/** Society accounts on this mobile, refreshed every 30s so new items and
 * fresh approvals show up without a reload. */
export function useMyAccounts() {
  const { activeRole } = useAuth();
  return useQuery({
    queryKey: ["auth", "my-accounts"],
    queryFn: () => authApi.myAccounts().then((r) => r.data),
    enabled: !!activeRole && activeRole !== "PLATFORM_OWNER",
    refetchInterval: 30_000,
  });
}
