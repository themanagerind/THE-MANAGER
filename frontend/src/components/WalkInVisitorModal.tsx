import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { CameraCapture } from "@/components/CameraCapture";
import { visitorsApi, type WalkInRequestOut } from "@/api/visitors";
import { apiErrorMessage } from "@/components/States";

const POLL_INTERVAL_MS = 3000;

const STATUS_COPY: Record<WalkInRequestOut["status"], string> = {
  PENDING: "Waiting for the Resident to respond…",
  ALLOWED: "Allowed — the visitor can go in.",
  DENIED: "Denied by the Resident.",
  EXPIRED: "No response — try calling the flat directly.",
};

/** User-requested "bell": Guard logs a visitor with no prior Resident
 * pre-approval — name + flat number + an optional live-camera photo.
 * If the flat's Resident(s) require pre-approved visitors only, every
 * active Resident on that flat gets a repeated Allow/Deny push (backend
 * resends every ~15s for up to ~75s) and this polls the same request so
 * the Guard's own screen reflects the outcome without needing a push of
 * its own. Otherwise (the flat allows all visitors — the default) the
 * backend has already let them in by the time this request resolves,
 * so the status comes back ALLOWED immediately — no polling needed. */
const FLAT_LOOKUP_DEBOUNCE_MS = 500;

export function WalkInVisitorModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [step, setStep] = useState<"form" | "camera">("form");
  const [houseNumber, setHouseNumber] = useState("");
  const [visitorName, setVisitorName] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [request, setRequest] = useState<WalkInRequestOut | null>(null);
  // null = not yet known (still typing, debounce pending, or the flat
  // number didn't resolve) — only true/false renders the rule banner,
  // so an invalid/incomplete flat number never shows a misleading
  // "allowed, no approval needed" message.
  const [preApprovalWarning, setPreApprovalWarning] = useState<boolean | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const createMutation = useMutation({
    mutationFn: () => visitorsApi.createWalkIn(houseNumber, visitorName, photo).then((r) => r.data),
    onSuccess: (data) => setRequest(data),
  });

  // User-requested: as soon as the Guard enters a flat number, show
  // that flat's actual visitor rule — "only pre-approved visitors" (the
  // existing Allow/Deny push still applies) or "allow all visitors"
  // (this walk-in will be let in immediately, no wait). Debounced so
  // it's not one request per keystroke; a 404 (no such flat yet, still
  // typing) just means unknown, not an error worth surfacing here.
  useEffect(() => {
    const trimmed = houseNumber.trim();
    if (!trimmed) {
      setPreApprovalWarning(null);
      return;
    }
    const timer = setTimeout(() => {
      visitorsApi
        .flatLookup(trimmed)
        .then((r) => setPreApprovalWarning(r.data.requires_pre_approval_warning))
        .catch(() => setPreApprovalWarning(null));
    }, FLAT_LOOKUP_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [houseNumber]);

  useEffect(() => {
    if (!request || request.status !== "PENDING") {
      if (pollRef.current) clearInterval(pollRef.current);
      return;
    }
    pollRef.current = setInterval(() => {
      visitorsApi
        .pollWalkIn(request.id)
        .then((r) => setRequest(r.data))
        .catch(() => {});
    }, POLL_INTERVAL_MS);
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [request]);

  function reset() {
    setStep("form");
    setHouseNumber("");
    setVisitorName("");
    setPhoto(null);
    setRequest(null);
    setPreApprovalWarning(null);
    createMutation.reset();
  }

  function handleClose() {
    reset();
    onClose();
  }

  return (
    <Modal open={open} onClose={handleClose} title="Walk-in visitor">
      {!request && step === "form" && (
        <div className="space-y-4">
          <Input label="Flat number" value={houseNumber} onChange={(e) => setHouseNumber(e.target.value)} placeholder="e.g. B-402" />
          {preApprovalWarning !== null && (
            <p
              className={
                preApprovalWarning
                  ? "text-sm border border-danger bg-danger/5 text-danger rounded px-3 py-2"
                  : "text-sm border border-success bg-success/5 text-success rounded px-3 py-2"
              }
            >
              {preApprovalWarning
                ? "This flat only allows pre-approved visitors — this visitor will need the Resident's approval before entering."
                : "This flat allows all visitors — this visitor will be let in as soon as you submit, no approval needed."}
            </p>
          )}
          <Input label="Visitor's name" value={visitorName} onChange={(e) => setVisitorName(e.target.value)} placeholder="e.g. Amazon Delivery" />
          {photo ? (
            <div className="flex items-center gap-3">
              <img src={URL.createObjectURL(photo)} alt="Captured visitor" className="h-16 w-16 rounded object-cover" />
              <Button variant="secondary" onClick={() => setStep("camera")}>Retake photo</Button>
            </div>
          ) : (
            <Button variant="secondary" onClick={() => setStep("camera")}>Take visitor's photo</Button>
          )}
          {createMutation.isError && (
            <p className="text-sm text-danger">{apiErrorMessage(createMutation.error, "Couldn't send the request.")}</p>
          )}
          <div className="flex justify-end gap-3">
            <Button variant="secondary" onClick={handleClose}>Cancel</Button>
            <Button
              disabled={!houseNumber.trim() || !visitorName.trim()}
              loading={createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              Notify Resident
            </Button>
          </div>
        </div>
      )}

      {!request && step === "camera" && (
        <CameraCapture
          onCapture={(file) => {
            setPhoto(file);
            setStep("form");
          }}
          onSkip={() => setStep("form")}
        />
      )}

      {request && (
        <div className="space-y-4">
          <p className="text-sm">
            <span className="font-medium">{request.visitor_name}</span> — Flat {request.property_house_number}
          </p>
          <p className={`text-sm ${request.status === "ALLOWED" ? "text-success" : request.status === "DENIED" ? "text-danger" : "text-navy-muted"}`}>
            {STATUS_COPY[request.status]}
          </p>
          {request.status === "PENDING" && <p className="text-xs text-navy-muted">Resident's phone is ringing — this updates automatically.</p>}
          <div className="flex justify-end gap-3">
            {request.status !== "PENDING" ? (
              <Button onClick={handleClose}>Done</Button>
            ) : (
              <Button variant="secondary" onClick={handleClose}>Keep in background</Button>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
