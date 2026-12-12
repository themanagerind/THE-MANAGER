import { describe, expect, it } from "vitest";
import { deviceLabel, getDeviceId } from "./device";

describe("device", () => {
  it("keeps the same id across calls", () => {
    const first = getDeviceId();
    expect(first).toHaveLength(36);
    expect(getDeviceId()).toBe(first);
  });

  it("labels common phones and browsers", () => {
    expect(deviceLabel("Mozilla/5.0 (Linux; Android 14; SM-A155F) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36"))
      .toBe("Chrome on Android");
    expect(deviceLabel("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"))
      .toBe("Safari on iPhone/iPad");
    expect(deviceLabel("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36 Edg/120.0"))
      .toBe("Edge on Windows");
  });
});
