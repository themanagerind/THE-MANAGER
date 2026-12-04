import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Button } from "@/components/Button";
import { visitorsApi } from "@/api/visitors";
import { apiErrorMessage } from "@/components/States";
import { usePushMessages } from "@/hooks/usePushMessages";
import { startAlarmSound } from "@/audio/alarm";

/** User-requested "bell": a full-screen alarm, visitor's name, and
 * Allow/Deny — shown the moment a walk-in-visitor push arrives while
 * the Resident's app is open (see usePushMessages/public/push-sw.js).
 * Uses the logged-in /respond endpoint (not the token-based one the
 * service worker's own notification buttons use) since this page
 * already has a valid session. */
export function VisitorAlarmOverlay() {
  const { alarm, dismiss } = usePushMessages();
  const [resolved, setResolved] = useState<"ALLOW" | "DENY" | null>(null);

  useEffect(() => {
    if (!alarm) return;
    setResolved(null);
    return startAlarmSound();
  }, [alarm]);

  const respondMutation = useMutation({
    mutationFn: (decision: "ALLOW" | "DENY") => {
      if (!alarm) return Promise.reject(new Error("No active walk-in request"));
      return visitorsApi.respondToWalkIn(alarm.requestId, decision);
    },
    onSuccess: (_data, decision) => setResolved(decision),
  });

  if (!alarm) return null;

  return (
    <div className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-6 bg-navy/95 px-6 text-center text-white">
      <p className="text-sm uppercase tracking-wide text-white/60">Visitor at the gate</p>
      <p className="text-3xl font-semibold">{alarm.body || "Someone is asking to see you"}</p>

      {resolved ? (
        <>
          <p className="text-lg">{resolved === "ALLOW" ? "Allowed — the visitor can go in." : "Denied."}</p>
          <Button onClick={dismiss}>Close</Button>
        </>
      ) : (
        <>
          {respondMutation.isError && (
            <p className="text-sm text-red-200">
              {apiErrorMessage(respondMutation.error, "Couldn't send your response.")}
            </p>
          )}
          <div className="flex gap-4">
            <Button
              variant="danger"
              loading={respondMutation.isPending && respondMutation.variables === "DENY"}
              onClick={() => respondMutation.mutate("DENY")}
            >
              Deny
            </Button>
            <Button
              loading={respondMutation.isPending && respondMutation.variables === "ALLOW"}
              onClick={() => respondMutation.mutate("ALLOW")}
            >
              Allow
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
