/// <reference types="vite/client" />

interface ImportMetaEnv {
  // Showcase (Ecom store) host for the Resident "Shop Now" link — unset
  // until Showcase has a production domain (android/README.md has the
  // same "no live domain yet" blocker for the TWA build). ShopNowButton
  // hides itself entirely when this is unset, rather than linking anywhere.
  readonly VITE_SHOWCASE_BASE_URL?: string;
  // Web Push VAPID public key (not secret — safe to ship in the bundle),
  // must match backend's WEB_PUSH_VAPID_PUBLIC_KEY. Unset means the push
  // "bell" (user-requested) silently can't subscribe — permission
  // onboarding still runs, it just has nothing to call pushManager.
  // subscribe() with. See src/push/subscribe.ts.
  readonly VITE_WEB_PUSH_VAPID_PUBLIC_KEY?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
