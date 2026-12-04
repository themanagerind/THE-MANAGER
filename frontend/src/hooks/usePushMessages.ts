import { useEffect, useState } from "react";

/** Mirrors the payload public/push-sw.js's "push" handler sends via
 * postMessage when the app is open and focused (so this page can show
 * its own alarm UI instead of a duplicate OS notification). */
export interface WalkInPushPayload {
  type: "WALK_IN_VISITOR";
  title: string;
  body: string;
  requestId: string;
  residentId: string;
  token: string;
}

function isWalkInPayload(payload: unknown): payload is WalkInPushPayload {
  return !!payload && typeof payload === "object" && (payload as { type?: unknown }).type === "WALK_IN_VISITOR";
}

/** User-requested: when a walk-in-visitor push arrives while the app is
 * open, show a full-screen alarm instead of waiting for the Resident to
 * notice an OS notification. */
export function usePushMessages() {
  const [alarm, setAlarm] = useState<WalkInPushPayload | null>(null);

  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;

    function handleMessage(event: MessageEvent) {
      const message = event.data as { source?: string; payload?: unknown } | undefined;
      if (message?.source !== "push-sw") return;
      if (isWalkInPayload(message.payload)) setAlarm(message.payload);
    }

    navigator.serviceWorker.addEventListener("message", handleMessage);
    return () => navigator.serviceWorker.removeEventListener("message", handleMessage);
  }, []);

  return { alarm, dismiss: () => setAlarm(null) };
}
