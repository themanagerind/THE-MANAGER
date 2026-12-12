import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { authApi, type LoginPendingOut } from "@/api/auth";
import { useAuth } from "@/auth/AuthContext";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { apiErrorMessage } from "@/components/States";

/** Shared by the "Switch society" menu and the "My societies" page:
 * switch to another society account on the same mobile (no OTP). A
 * society that hasn't allowed this phone yet gets an approval request and
 * a waiting box that switches by itself once allowed. */
export function useSocietySwitch(onSwitched?: () => void) {
  const { switchAccount, completeLogin } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [waiting, setWaiting] = useState<{ pending: LoginPendingOut; status: string } | null>(null);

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

  const switchTo = useCallback(
    async (userId: string) => {
      setError(null);
      setBusyId(userId);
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
        setBusyId(null);
      }
    },
    [switchAccount, navigate, onSwitched]
  );

  const waitingModal = waiting ? (
    <Modal open onClose={() => setWaiting(null)} title={`Waiting for approval — ${waiting.pending.society_name ?? "society"}`}>
      {/* May render inside the white-text mobile menu — set the colour explicitly. */}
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
  ) : null;

  return { switchTo, busyId, error, waitingModal };
}
