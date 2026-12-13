import type { CapacitorConfig } from "@capacitor/cli";

// Android app = this same React build, bundled inside a native WebView shell.
// The API host is baked in at build time via VITE_API_BASE_URL (see
// android/README.md) because inside the app there is no nginx to proxy /api.
const config: CapacitorConfig = {
  appId: "com.themanager.society",
  appName: "THE MANAGER",
  webDir: "dist",
  android: { allowMixedContent: false },
};

export default config;
