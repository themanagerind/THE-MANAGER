import { notificationsApi } from "@/api/notifications";
import { getDeviceId } from "@/lib/device";

/** Web Push's applicationServerKey wants the VAPID public key as raw
 * bytes, not the base64url string env vars carry it as. */
function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  return Uint8Array.from([...rawData].map((char) => char.charCodeAt(0)));
}

/** Subscribes this device to Web Push and registers it with the backend
 * (push_subscriptions — user-requested walk-in-visitor "bell"). A no-op
 * returning false if the browser lacks Push support or the VAPID public
 * key isn't configured (VITE_WEB_PUSH_VAPID_PUBLIC_KEY) — callers should
 * treat that as "push just isn't available here", not an error. */
export async function subscribeToPush(): Promise<boolean> {
  const vapidKey = import.meta.env.VITE_WEB_PUSH_VAPID_PUBLIC_KEY;
  if (!vapidKey || !("serviceWorker" in navigator) || !("PushManager" in window)) {
    return false;
  }

  const registration = await navigator.serviceWorker.ready;
  const existing = await registration.pushManager.getSubscription();
  const subscription =
    existing ??
    (await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(vapidKey),
    }));

  // The backend registers this phone for every society account of the
  // same person that allows it, not just the one logged in now.
  await notificationsApi.subscribePush(subscription.toJSON(), getDeviceId());
  return true;
}

/** Re-registers this phone for push after a login, a society switch or an
 * app start — silently, and only if notifications are already allowed
 * (the permission itself is asked once, in onboarding). Without this a
 * phone only ever got pushes for the account it first allowed
 * notifications in (user-reported, multi-society Managers). */
export async function refreshPushIfAllowed(): Promise<void> {
  try {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    await subscribeToPush();
  } catch {
    // best-effort — the in-app bell still works without push
  }
}

/** On logout: this phone stops getting pushes for the account (and the
 * person's other society accounts) — user-reported: a logged-out phone
 * kept receiving them. The browser keeps its permission, so logging in
 * again re-registers silently. */
export async function removePushForThisPhone(): Promise<void> {
  try {
    if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
    const registration = await Promise.race([
      navigator.serviceWorker.ready,
      new Promise<null>((resolve) => setTimeout(() => resolve(null), 2000)),
    ]);
    const subscription = await registration?.pushManager.getSubscription();
    if (subscription) await notificationsApi.unsubscribePush(subscription.toJSON());
  } catch {
    // best-effort
  }
}
