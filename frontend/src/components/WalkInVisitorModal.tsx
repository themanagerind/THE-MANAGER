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
 * Every active Resident on that flat gets a repeated Allow/Deny push
 * (backend resends every ~15s for up to ~75s); this polls the same
 * request here so the Guard's own screen reflects the outcome without
 * needing a push of its own. */
const FLAT_LOOKUP_DEBOUNCE_MS = 500;

export function WalkInVisitorModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [step, setStep] = useState<"form" | "camera">("form");
  const [houseNumber, setHouseNumber] = useState("");
  const [visitorName, setVisitorName] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [request, setRequest] = useState<WalkInRequestOut | null>(null);
  const [preApprovalWarning, setPreApprovalWarning] = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const createMutation = useMutation({
    mutationFn: () => visitorsApi.createWalkIn(houseNumber, visitorName, photo).then((r) => r.data),
    onSuccess: (data) => setRequest(data),
  });

  // User-requested: as soon as the Guard enters a flat number, check
  // whether that flat's Resident has opted into "only pre-approved
  // visitors" and warn if so — doesn't block anything, the Guard still
  // proceeds the same way either way. Debounced so it's not one request
  // per keystroke; a 404 (no such flat yet, still typing) just means no
  // warning, not an error worth surfacing here.
  useEffect(() => {
    const trimmed = houseNumber.trim();
    if (!trimmed) {
      setPreApprovalWarning(false);
      return;
    }
    const timer = setTimeout(() => {
      visitorsApi
        .flatLookup(trimmed)
        .then((r) => setPreApprovalWarning(r.data.requires_pre_approval_warning))
        .catch(() => setPreApprovalWarning(false));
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
    setPreApprovalWarning(false);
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
          {preApprovalWarning && (
            <p className="text-sm border border-warning bg-warning/5 text-warning rounded px-3 py-2">
              This flat's Resident only allows pre-approved visitors — confirm carefully before letting this visitor in.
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
