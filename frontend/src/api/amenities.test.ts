import { describe, expect, it } from "vitest";
import { bookingTime } from "./amenities";

describe("bookingTime", () => {
  it("shows hours and minutes only", () => {
    expect(bookingTime({ start_time: "07:00:00", end_time: "08:30:00" })).toBe("07:00–08:30");
  });
});
