import { QueryClient } from "@tanstack/react-query";

/**
 * Single shared instance (audit fix — cross-account cache leak):
 * src/auth/AuthContext.tsx calls `queryClient.clear()` on every identity
 * transition (login, multi-account selection, role switch, logout) so a
 * query key like ["complaints", "mine"] can never render one user's
 * cached data for the next authenticated identity on a shared device.
 * The backend remains the authoritative access-control boundary
 * regardless — this only prevents a stale *render*.
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, staleTime: 30_000 },
    // Run writes even when the device says it's offline (user-requested
    // fix). React Query's default ("online") pauses a mutation until the
    // connection returns, so the API helpers never got the network error
    // that sends a write to offlineQueue.ts: the button sat on "Please
    // wait…", nothing showed it was saved, and closing the app lost it.
    // Now the offline-capable writes (complaints, payments, bookings,
    // visitor pre-approve) land in the IndexedDB outbox and sync later,
    // and any other write fails straight away with its error message.
    mutations: { networkMode: "always" },
  },
});
