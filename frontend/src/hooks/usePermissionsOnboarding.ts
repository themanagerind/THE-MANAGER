import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/auth/AuthContext";
import { subscribeToPush } from "@/push/subscribe";

/** Device-level, not per-account — browser permissions are scoped to
 * this origin+device regardless of who's logged in, so there's no
 * value in re-asking per user. Bump the suffix if the set of
 * permissions asked for here changes and existing installs should be
 * re-prompted. */
const ONBOARDED_KEY = "hs_permissions_onboarded_v1";

/** User-requested: ask for Notifications, Location, and Camera+Mic
 * together, once, right after first login — rather than each feature
 * (push "bell", Guard's photo capture, voice search) asking for its own
 * permission the first time it's used. Camera/Mic are "warmed" here via
 * a throwaway getUserMedia() call that's immediately stopped — the
 * browser's permission grant is what's wanted, not a stream.
 *
 * Browser permissions have no "Allow all the time" vs "Only while using
 * the app" tiers the way native Android does (that's an OS-level
 * construct unavailable to a website); what's granted here is simply
 * "Allow" or "Block", same as if the feature had asked for itself. */
export function usePermissionsOnboarding() {
  const { isAuthenticated, isBootstrapping } = useAuth();
  const [showPrompt, setShowPrompt] = useState(false);

  useEffect(() => {
    if (isBootstrapping || !isAuthenticated) return;
    if (localStorage.getItem(ONBOARDED_KEY)) return;
    setShowPrompt(true);
  }, [isAuthenticated, isBootstrapping]);

  const dismiss = useCallback(() => {
    localStorage.setItem(ONBOARDED_KEY, "1");
    setShowPrompt(false);
  }, []);

  const continueOnboarding = useCallback(async () => {
    dismiss();

    if ("Notification" in window) {
      try {
        const permission = await Notification.requestPermission();
        if (permission === "granted") {
          await subscribeToPush();
        }
      } catch {
        // Unsupported or denied — the in-app notification bell still
        // works, it just won't ring when the app is closed.
      }
    }

    if ("geolocation" in navigator) {
      await new Promise<void>((resolve) => {
        navigator.geolocation.getCurrentPosition(
          () => resolve(),
          () => resolve(),
          { timeout: 5000 },
        );
      });
    }

    try {
      const stream = await navigator.mediaDevices?.getUserMedia({ video: true, audio: true });
      stream?.getTracks().forEach((track) => track.stop());
    } catch {
      // Denied/unavailable — Guard's photo capture and voice search
      // will ask again themselves the first time they're actually used.
    }
  }, [dismiss]);

  return { showPrompt, continueOnboarding, skip: dismiss };
}
