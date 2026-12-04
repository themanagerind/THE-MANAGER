import { useState } from "react";
import { Modal } from "@/components/Modal";
import { Button } from "@/components/Button";
import { usePermissionsOnboarding } from "@/hooks/usePermissionsOnboarding";

/** Shown once, right after first login (see usePermissionsOnboarding) —
 * explains why the browser is about to show several native permission
 * prompts in a row, instead of firing them cold with no context. */
export function PermissionsOnboardingModal() {
  const { showPrompt, continueOnboarding, skip } = usePermissionsOnboarding();
  const [loading, setLoading] = useState(false);

  async function handleContinue() {
    setLoading(true);
    try {
      await continueOnboarding();
    } finally {
      setLoading(false);
    }
  }

  return (
    <Modal open={showPrompt} onClose={skip} title="Enable a few features">
      <div className="space-y-4 text-sm text-navy-muted">
        <p>To get the most out of the app, it works best with a few permissions:</p>
        <ul className="list-disc space-y-1 pl-5">
          <li><strong>Notifications</strong> — so you don't miss a visitor at the gate</li>
          <li><strong>Camera</strong> — so the Guard can attach a visitor's photo</li>
          <li><strong>Location</strong> — recorded with the Guard's gate entries, for your records</li>
          <li><strong>Microphone</strong> — lets you search by speaking instead of typing</li>
        </ul>
        <p>Your browser will ask for each one separately — you can allow or skip any of them.</p>
        <div className="flex justify-end gap-3 pt-2">
          <Button variant="secondary" onClick={skip} disabled={loading}>
            Skip for now
          </Button>
          <Button onClick={handleContinue} loading={loading}>
            Continue
          </Button>
        </div>
      </div>
    </Modal>
  );
}
