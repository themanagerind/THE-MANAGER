import { notificationsApi } from "@/api/notifications";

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

  await notificationsApi.subscribePush(subscription.toJSON());
  return true;
}
