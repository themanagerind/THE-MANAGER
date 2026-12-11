import { useMutation, useQueryClient } from "@tanstack/react-query";
import { visitorsApi } from "@/api/visitors";
import { Button } from "@/components/Button";
import { apiErrorMessage } from "@/components/States";

/** Allow/Deny for a walk-in visitor waiting at the gate — the same
 * logged-in /respond call the full-screen alarm uses, so the bell and the
 * Visitors page work even when the push notification was missed. Not
 * offline-queued: a gate decision is only useful right now, and a stale
 * queued answer could let someone in long after the Resident meant to. */
export function WalkInDecision({ requestId, onDone }: { requestId: string; onDone?: () => void }) {
  const queryClient = useQueryClient();
  const respond = useMutation({
    mutationFn: (decision: "ALLOW" | "DENY") => visitorsApi.respondToWalkIn(requestId, decision),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
      void queryClient.invalidateQueries({ queryKey: ["visitors"] });
      void queryClient.invalidateQueries({ queryKey: ["walk-ins"] });
    },
    onSuccess: () => onDone?.(),
  });

  return (
    <div className="space-y-1">
      {respond.isError && (
        <p className="text-xs text-danger">{apiErrorMessage(respond.error, "Couldn't send your answer.")}</p>
      )}
      <div className="flex gap-2">
        <Button
          variant="danger"
          className="!px-3 !py-1 text-xs"
          loading={respond.isPending && respond.variables === "DENY"}
          disabled={respond.isPending}
          onClick={() => respond.mutate("DENY")}
        >
          Deny
        </Button>
        <Button
          className="!px-3 !py-1 text-xs"
          loading={respond.isPending && respond.variables === "ALLOW"}
          disabled={respond.isPending}
          onClick={() => respond.mutate("ALLOW")}
        >
          Allow
        </Button>
      </div>
    </div>
  );
}
