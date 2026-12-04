import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/Button";

/** User-requested: a live in-app camera screen (not a file picker) for
 * the Guard to photograph a visitor. Renders a live <video> preview,
 * captures the current frame to a canvas on demand, and hands the
 * caller a File once confirmed — Retake discards it and resumes the
 * live preview instead of re-asking for camera permission. */
export function CameraCapture({
  onCapture, onSkip,
}: { onCapture: (file: File) => void; onSkip: () => void }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const capturedBlobRef = useRef<Blob | null>(null);

  useEffect(() => {
    let active = true;
    navigator.mediaDevices
      ?.getUserMedia({ video: { facingMode: "environment" } })
      .then((stream) => {
        if (!active) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) videoRef.current.srcObject = stream;
      })
      .catch(() => setError("Camera access denied or unavailable."));

    return () => {
      active = false;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once; previewUrl cleanup reads the ref at unmount time
  }, []);

  function capture() {
    const video = videoRef.current;
    if (!video || video.videoWidth === 0) return;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d")?.drawImage(video, 0, 0);
    canvas.toBlob(
      (blob) => {
        if (!blob) return;
        capturedBlobRef.current = blob;
        setPreviewUrl(URL.createObjectURL(blob));
      },
      "image/jpeg",
      0.85,
    );
  }

  function retake() {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(null);
    capturedBlobRef.current = null;
  }

  function confirm() {
    if (!capturedBlobRef.current) return;
    onCapture(new File([capturedBlobRef.current], "visitor.jpg", { type: "image/jpeg" }));
  }

  if (error) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-danger">{error}</p>
        <Button variant="secondary" onClick={onSkip}>
          Continue without a photo
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="relative aspect-[4/3] w-full overflow-hidden rounded bg-navy/90">
        {previewUrl ? (
          <img src={previewUrl} alt="Captured visitor" className="h-full w-full object-cover" />
        ) : (
          <video ref={videoRef} autoPlay playsInline muted className="h-full w-full object-cover" />
        )}
      </div>
      <div className="flex justify-between gap-3">
        <Button variant="secondary" onClick={previewUrl ? retake : onSkip}>
          {previewUrl ? "Retake" : "Skip photo"}
        </Button>
        <Button onClick={previewUrl ? confirm : capture}>{previewUrl ? "Use photo" : "Capture"}</Button>
      </div>
    </div>
  );
}
