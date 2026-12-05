import { useEffect, useState } from "react";
import { QUEUED_EVENT_NAME, type FlushResult } from "@/api/offlineQueue";

const FLUSHED_EVENT_NAME = "hs:offline-queue-flushed";
const AUTO_DISMISS_MS = 8000;

type BannerState = { kind: "queued" } | { kind: "flushed"; result: FlushResult };

/** Audit #15 (flush side) + user-requested (queue side): previously an
 * offline-queued write (e.g. a manual UPI/cash payment, or — once other
 * writes were converted — a complaint/booking/visitor submitted while
 * offline) looked IDENTICAL to an online success the moment it was
 * submitted (the modal just closed), with no way to tell "saved
 * locally, not yet on the server" from "done" — and then resolved
 * silently once connectivity returned, success or failure both
 * vanishing with no on-screen trace.
 *
 * Two events now feed this one banner: offlineQueue.ts's enqueue()
 * broadcasts `hs:offline-queue-added` the moment something is queued
 * (shown here immediately), and src/auth/AuthContext.tsx broadcasts
 * every later flushQueue() result as `hs:offline-queue-flushed` (shown
 * once connectivity returns and the sync actually resolves). */
export function OfflineQueueBanner() {
  const [state, setState] = useState<BannerState | null>(null);

  useEffect(() => {
    function onQueued() {
      setState({ kind: "queued" });
    }
    function onFlushed(e: Event) {
      const result = (e as CustomEvent<FlushResult>).detail;
      if (result.succeeded === 0 && result.failed === 0) return;
      setState({ kind: "flushed", result });
    }
    window.addEventListener(QUEUED_EVENT_NAME, onQueued);
    window.addEventListener(FLUSHED_EVENT_NAME, onFlushed);
    return () => {
      window.removeEventListener(QUEUED_EVENT_NAME, onQueued);
      window.removeEventListener(FLUSHED_EVENT_NAME, onFlushed);
    };
  }, []);

  useEffect(() => {
    if (!state) return;
    const timer = setTimeout(() => setState(null), AUTO_DISMISS_MS);
    return () => clearTimeout(timer);
  }, [state]);

  if (!state) return null;

  const tone =
    state.kind === "queued"
      ? "border-warning bg-warning/5 text-warning"
      : state.kind === "flushed" && state.result.failed > 0
        ? "border-danger bg-danger/5 text-danger"
        : "border-success bg-success/5 text-success";

  return (
    <div className={`fixed bottom-20 md:bottom-6 left-1/2 -translate-x-1/2 z-40 px-4 py-2.5 rounded border text-sm shadow-sm bg-white ${tone}`}>
      {state.kind === "queued" ? (
        <>Saved offline — pending, will sync automatically once you're back online.</>
      ) : state.result.failed > 0 ? (
        <>
          {state.result.failed} queued {state.result.failed === 1 ? "item" : "items"} could not be applied
          {state.result.succeeded > 0 && ` (${state.result.succeeded} synced successfully)`} — check and retry from the relevant screen.
        </>
      ) : (
        <>
          {state.result.succeeded} offline {state.result.succeeded === 1 ? "submission" : "submissions"} synced successfully.
        </>
      )}
      <button className="ml-3 underline" onClick={() => setState(null)}>
        Dismiss
      </button>
    </div>
  );
}
