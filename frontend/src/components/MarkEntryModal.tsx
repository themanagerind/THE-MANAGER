import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { CameraCapture } from "@/components/CameraCapture";
import { visitorsApi, type GuardVisitorOut } from "@/api/visitors";
import { apiErrorMessage } from "@/components/States";

/** User-requested: the Guard's live in-app camera photo (+ a best-effort
 * GPS fix, sent automatically by visitorsApi.markEntry) at the moment of
 * marking a visitor's entry. Neither blocks the entry — Skip/Retake are
 * both one tap away, and a camera error still lets the Guard continue. */
export function MarkEntryModal({
  visitor, onClose, onSuccess,
}: { visitor: GuardVisitorOut | null; onClose: () => void; onSuccess: () => void }) {
  const [photo, setPhoto] = useState<File | null>(null);
  const [step, setStep] = useState<"camera" | "confirm">("camera");

  const markEntry = useMutation({
    mutationFn: () => {
      if (!visitor) return Promise.reject(new Error("No visitor selected"));
      return visitorsApi.markEntry(visitor.id, photo);
    },
    onSuccess: () => {
      onSuccess();
      handleClose();
    },
  });

  function handleClose() {
    setPhoto(null);
    setStep("camera");
    markEntry.reset();
    onClose();
  }

  if (!visitor) return null;

  return (
    <Modal open onClose={handleClose} title={`Mark entry — ${visitor.visitor_name}`}>
      {step === "camera" && (
        <CameraCapture
          onCapture={(file) => {
            setPhoto(file);
            setStep("confirm");
          }}
          onSkip={() => setStep("confirm")}
        />
      )}
      {step === "confirm" && (
        <div className="space-y-4">
          {photo ? (
            <img src={URL.createObjectURL(photo)} alt="Captured visitor" className="h-32 w-32 rounded object-cover" />
          ) : (
            <p className="text-sm text-navy-muted">No photo attached.</p>
          )}
          {markEntry.isError && (
            <p className="text-sm text-danger">{apiErrorMessage(markEntry.error, "Couldn't mark entry.")}</p>
          )}
          <div className="flex justify-end gap-3">
            <Button variant="secondary" onClick={() => setStep("camera")}>
              Retake
            </Button>
            <Button loading={markEntry.isPending} onClick={() => markEntry.mutate()}>
              Confirm entry
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
