import { describe, expect, it } from "vitest";
import { todayLocalIso } from "./dates";

describe("todayLocalIso", () => {
  it("uses the local calendar date, zero-padded", () => {
    expect(todayLocalIso(new Date(2027, 0, 5, 1, 30))).toBe("2027-01-05");
  });
});
