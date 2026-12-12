import { useEffect, useId, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { authApi, type LoginPendingOut } from "@/api/auth";
import { useAuth } from "@/auth/AuthContext";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { apiErrorMessage } from "@/components/States";

const ROLE_LABEL: Record<string, string> = {
  ADMIN: "Admin", SUB_ADMIN: "Sub-admin", MANAGER: "Manager", RESIDENT: "Resident", SECURITY_GUARD: "Guard",
};

/** "Switch society" (user-requested): move to another society account on
 * the same mobile without a new OTP. A Manager account this phone isn't
 * allowed on yet sends that society an approval request and waits here;
 * the current society stays open meanwhile. Only shown with 2+ accounts. */
export function SocietySwitcher({ onSwitched }: { onSwitched?: () => void } = {}) {
  const { activeRole, switchAccount, completeLogin } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState<{ pending: LoginPendingOut; status: string } | null>(null);
  // Rendered twice (mobile menu + desktop header), so each needs its own id.
  const selectId = useId();

  const query = useQuery({
    queryKey: ["auth", "my-accounts"],
    queryFn: () => authApi.myAccounts().then((r) => r.data),
    enabled: !!activeRole && activeRole !== "PLATFORM_OWNER",
    staleTime: 60_000,
  });

  useEffect(() => {
    if (!waiting || waiting.status !== "PENDING") return;
    let stopped = false;
    const timer = window.setInterval(async () => {
      try {
        const { data } = await authApi.loginRequestStatus(waiting.pending.poll_token);
        if (stopped) return;
        if (data.status === "APPROVED" && data.tokens) {
          stopped = true;
          window.clearInterval(timer);
          await completeLogin(data.tokens);
          setWaiting(null);
          onSwitched?.();
          navigate("/");
        } else if (data.status !== "PENDING") {
          setWaiting((w) => (w ? { ...w, status: data.status } : w));
        }
      } catch {
        // keep trying; the request itself expires after 30 minutes
      }
    }, 4000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [waiting, completeLogin, navigate, onSwitched]);

  const accounts = query.data ?? [];
  if (accounts.length < 2) return null;
  const current = accounts.find((a) => a.is_current);

  async function handleSwitch(userId: string) {
    if (!userId || userId === current?.user_id) return;
    setError(null);
    setBusy(true);
    try {
      const result = await switchAccount(userId);
      if (result.kind === "pending") setWaiting({ pending: result.pending, status: "PENDING" });
      else {
        onSwitched?.();
        navigate("/");
      }
    } catch (e) {
      setError(apiErrorMessage(e, "Couldn't switch society."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <label className="sr-only" htmlFor={selectId}>Switch society</label>
      <select
        id={selectId}
        value={current?.user_id ?? ""}
        disabled={busy}
        onChange={(e) => void handleSwitch(e.target.value)}
        className="max-w-[16rem] px-2 py-1.5 rounded text-sm border border-white/30 bg-navy text-white md:border-line md:bg-white md:text-navy"
        data-testid="society-switcher"
      >
        {accounts.map((a) => (
          <option key={a.user_id} value={a.user_id}>
            {a.society_name ?? "Society"} — {a.roles.map((r) => ROLE_LABEL[r] ?? r).join(", ")}
            {a.needs_approval && !a.is_current ? " (needs approval)" : ""}
          </option>
        ))}
      </select>
      {error && <p className="text-xs text-danger">{error}</p>}
      {waiting && (
        <Modal open onClose={() => setWaiting(null)} title={`Waiting for approval — ${waiting.pending.society_name ?? "society"}`}>
          {/* Rendered inside the white-text mobile menu — set the colour explicitly. */}
          <div className="space-y-3 text-sm text-ink">
            {waiting.status === "PENDING" ? (
              <>
                <p>
                  This phone isn't allowed for your Manager account at {waiting.pending.society_name ?? "this society"} yet.
                  Its Admin or a Sub-admin has been asked — this switches by itself once they allow it.
                </p>
                <p className="text-xs text-navy-muted">
                  You can keep working here meanwhile. The request expires at{" "}
                  {new Date(waiting.pending.expires_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}.
                </p>
              </>
            ) : (
              <p className="text-danger">
                {waiting.status === "DENIED" ? "The Admin didn't allow this phone." : "The request expired before anyone allowed it."}
              </p>
            )}
            <div className="flex justify-end">
              <Button variant="secondary" onClick={() => setWaiting(null)}>Close</Button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
