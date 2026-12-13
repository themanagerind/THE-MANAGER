/*
 * Push notification handling — user-requested "bell". Loaded into the
 * Workbox-generated service worker via vite.config.ts's
 * workbox.importScripts, since vite-plugin-pwa's generateSW strategy
 * doesn't let us add our own event listeners directly into the file it
 * generates. Everything here runs in the service worker's own isolated
 * scope (no DOM, no access to the app's React state/auth token) — that's
 * why a walk-in Allow/Deny action calls the token-authorized
 * /respond-via-token endpoint (see backend/app/services/visitor_service.py
 * walk_in_response_token) instead of the normal JWT-authenticated one.
 */

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (err) {
    return;
  }

  event.waitUntil(
    (async () => {
      // If the app is open and focused, let the open page show its own
      // in-page alarm UI (full control over sound/animation) instead of
      // a duplicate OS notification — see src/hooks/usePushMessages.ts.
      const clientsList = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      const focusedClient = clientsList.find((client) => client.focused);
      if (focusedClient) {
        focusedClient.postMessage({ source: "push-sw", payload: data });
        return;
      }

      const isWalkIn = data.type === "WALK_IN_VISITOR";
      const options = {
        body: data.body || "",
        icon: "/icons/icon-192.png",
        badge: "/icons/icon-192.png",
        vibrate: [300, 150, 300, 150, 300],
        tag: data.requestId || data.type || "notification",
        renotify: true,
        requireInteraction: Boolean(isWalkIn),
        data,
      };
      if (isWalkIn) {
        options.actions = [
          { action: "allow", title: "Allow" },
          { action: "deny", title: "Deny" },
        ];
      }
      await self.registration.showNotification(data.title || "THE MANAGER", options);
    })()
  );
});

self.addEventListener("notificationclick", (event) => {
  const data = event.notification.data || {};
  event.notification.close();

  if (event.action === "allow" || event.action === "deny") {
    event.waitUntil(
      fetch(`/api/v1/visitors/walk-in/${data.requestId}/respond-via-token`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          resident_id: data.residentId,
          decision: event.action === "allow" ? "ALLOW" : "DENY",
          token: data.token,
        }),
      }).catch(() => {})
    );
    return;
  }

  // Plain tap (no action button) — focus an existing tab if one's open,
  // otherwise open a new one, landing on a page relevant to this push.
  const targetPath =
    data.type === "WALK_IN_VISITOR" || data.type === "VISITOR_ENTERED"
      ? "/resident/visitors"
      : data.type === "PAYMENT_APPROVED" || data.type === "PAYMENT_REJECTED"
        ? "/resident/dues"
        : "/";

  event.waitUntil(
    (async () => {
      const clientsList = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      for (const client of clientsList) {
        if ("focus" in client) {
          if ("navigate" in client) {
            try {
              await client.navigate(targetPath);
            } catch (err) {
              // Cross-origin or unsupported — fall through to focus as-is.
            }
          }
          return client.focus();
        }
      }
      return self.clients.openWindow(targetPath);
    })()
  );
});
