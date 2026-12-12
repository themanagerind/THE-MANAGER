import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { staffApi, type ManagerLoginRequestOut } from "@/api/staff";
import { Button } from "@/components/Button";
import { apiErrorMessage } from "@/components/States";

/** Allow/Deny for one Manager login request (user-requested: a Manager's
 * new phone waits for the Admin or a Sub-admin). Allowing signs the
 * Manager's other phone out. Not offline-queued — a stale answer could
 * let a phone in long after the decision was meant. */
export function LoginRequestDecision({ requestId, onDone }: { requestId: string; onDone?: () => void }) {
  const queryClient = useQueryClient();
  const decide = useMutation({
    mutationFn: (approve: boolean) => staffApi.decideLoginRequest(requestId, approve),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
      void queryClient.invalidateQueries({ queryKey: ["staff", "login-requests"] });
      void queryClient.invalidateQueries({ queryKey: ["staff", "devices"] });
    },
    onSuccess: () => onDone?.(),
  });
  return (
    <div className="space-y-1">
      {decide.isError && <p className="text-xs text-danger">{apiErrorMessage(decide.error, "Couldn't send your answer.")}</p>}
      <div className="flex gap-2">
        <Button
          variant="danger"
          className="!px-3 !py-1 text-xs"
          loading={decide.isPending && decide.variables === false}
          disabled={decide.isPending}
          onClick={() => decide.mutate(false)}
        >
          Deny
        </Button>
        <Button
          className="!px-3 !py-1 text-xs"
          loading={decide.isPending && decide.variables === true}
          disabled={decide.isPending}
          onClick={() => decide.mutate(true)}
        >
          Allow
        </Button>
      </div>
    </div>
  );
}

/** Pending Manager login requests — shown to the Admin (Staff page) and
 * Sub-admins (their Overview). Hidden when there are none. */
export function ManagerLoginRequests() {
  const query = useQuery({
    queryKey: ["staff", "login-requests"],
    queryFn: () => staffApi.loginRequests().then((r) => r.data),
    refetchInterval: 15_000,
  });
  const items = query.data ?? [];
  if (items.length === 0) return null;
  return (
    <section className="space-y-2 rounded border border-warning bg-warning/10 p-3" data-testid="manager-login-requests">
      <h2 className="text-sm font-semibold text-navy">Manager login requests</h2>
      <p className="text-xs text-navy-muted">
        A Manager is trying to log in on a new phone. Allow it only if it's really them — allowing signs them out of
        their other phone.
      </p>
      {items.map((r: ManagerLoginRequestOut) => (
        <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-white border border-line p-2">
          <div className="text-sm">
            <p className="font-medium text-ink">{r.manager_name}</p>
            <p className="text-xs text-navy-muted">
              {r.device_label} · asked at{" "}
              {new Date(r.requested_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })} · expires{" "}
              {new Date(r.expires_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
            </p>
          </div>
          <LoginRequestDecision requestId={r.id} />
        </div>
      ))}
    </section>
  );
}
