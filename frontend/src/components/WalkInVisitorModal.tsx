import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { Input } from "@/components/Input";
import { CameraCapture } from "@/components/CameraCapture";
import { visitorsApi, type WalkInRequestOut } from "@/api/visitors";
import { apiErrorMessage, Loader, ErrorState } from "@/components/States";

const POLL_INTERVAL_MS = 3000;

const STATUS_COPY: Record<WalkInRequestOut["status"], string> = {
  PENDING: "Waiting for the Resident to respond (up to 3 minutes)…",
  ALLOWED: "Allowed — the visitor can go in.",
  DENIED: "Denied by the Resident.",
  EXPIRED: "No response — try calling the flat directly.",
};

/** User-requested "bell": Guard logs a visitor with no prior Resident
 * pre-approval — name + flat number + an optional live-camera photo.
 * If the flat's Resident(s) require pre-approved visitors only, every
 * active Resident on that flat gets a repeated Allow/Deny push (backend
 * resends every ~15s for up to 3 minutes) and this polls the same request so
 * the Guard's own screen reflects the outcome without needing a push of
 * its own. Otherwise (the flat allows all visitors — the default) the
 * backend has already let them in by the time this request resolves,
 * so the status comes back ALLOWED immediately — no polling needed. */
export function WalkInVisitorModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [step, setStep] = useState<"form" | "camera">("form");
  const [houseNumber, setHouseNumber] = useState("");
  const [visitorName, setVisitorName] = useState("");
  const [visitorMobile, setVisitorMobile] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [request, setRequest] = useState<WalkInRequestOut | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // User-requested: pick the house/flat from a dropdown (labeled by the
  // society's own structure) instead of free-typing a house number —
  // each flat's visitor rule comes back already computed, so selecting
  // one shows the rule immediately with no separate lookup call.
  const flatsQuery = useQuery({
    queryKey: ["guard", "flats"],
    queryFn: () => visitorsApi.guardFlats().then((r) => r.data),
    enabled: open,
  });
  const selectedFlat = flatsQuery.data?.flats.find((f) => f.house_number === houseNumber) ?? null;
  const houseLabel = flatsQuery.data?.structure_type === "BUNGALOW" ? "House number" : "Flat number";
  const unitWord = flatsQuery.data?.structure_type === "BUNGALOW" ? "House" : "Flat";

  const createMutation = useMutation({
    mutationFn: () =>
      visitorsApi.createWalkIn(houseNumber, visitorName, visitorMobile.trim() || undefined, photo).then((r) => r.data),
    onSuccess: (data) => setRequest(data),
  });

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
    setVisitorMobile("");
    setPhoto(null);
    setRequest(null);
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
          {flatsQuery.isLoading && <Loader />}
          {flatsQuery.isError && (
            <ErrorState message="Couldn't load the flat list." onRetry={() => flatsQuery.refetch()} />
          )}
          {flatsQuery.data && flatsQuery.data.flats.length === 0 && (
            <p className="text-sm text-danger">No active flats found in this society.</p>
          )}
          {flatsQuery.data && flatsQuery.data.flats.length > 0 && (
            <div className="space-y-1">
              <label htmlFor="walk-in-house-number" className="block text-sm text-navy-muted">{houseLabel}</label>
              <select
                id="walk-in-house-number"
                value={houseNumber}
                onChange={(e) => setHouseNumber(e.target.value)}
                className="w-full px-3 py-2 border border-line rounded text-sm text-ink bg-white focus:border-navy"
              >
                <option value="" disabled>Select {houseLabel.toLowerCase()}</option>
                {flatsQuery.data.flats.map((f) => (
                  <option key={f.property_id} value={f.house_number}>{f.house_number}</option>
                ))}
              </select>
            </div>
          )}
          {selectedFlat && (
            <p
              className={
                selectedFlat.requires_pre_approval_warning
                  ? "text-sm border border-danger bg-danger/5 text-danger rounded px-3 py-2"
                  : "text-sm border border-success bg-success/5 text-success rounded px-3 py-2"
              }
            >
              {selectedFlat.requires_pre_approval_warning
                ? "This flat only allows pre-approved visitors — this visitor will need the Resident's approval before entering."
                : "This flat allows all visitors — this visitor will be let in as soon as you submit, no approval needed."}
            </p>
          )}
          <Input label="Visitor's name" value={visitorName} onChange={(e) => setVisitorName(e.target.value)} placeholder="e.g. Amazon Delivery" />
          <Input
            label="Visitor's mobile (optional)"
            value={visitorMobile}
            onChange={(e) => setVisitorMobile(e.target.value)}
            placeholder="e.g. 9876543210"
          />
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
              {selectedFlat && !selectedFlat.requires_pre_approval_warning ? "Let visitor in" : "Notify Resident"}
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
            <span className="font-medium">{request.visitor_name}</span> — {unitWord} {request.property_house_number}
          </p>
          <p className="text-xs text-navy-muted">Logged at {new Date(request.created_at).toLocaleString("en-IN")}</p>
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
