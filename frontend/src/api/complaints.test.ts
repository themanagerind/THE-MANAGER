import { describe, expect, it } from "vitest";
import { complaintPlace, type ComplaintOut } from "@/api/complaints";

const base: ComplaintOut = {
  id: "1", society_id: "s", property_id: "p", resident_id: "r", category: "C", title: "T",
  description: "D", status: "OPEN", created_at: "2026-12-11T00:00:00Z",
};

describe("complaintPlace", () => {
  it("labels a bungalow house and its Row", () => {
    expect(complaintPlace({ ...base, property_house_number: "A 1-05", location_name: "A 1", location_type: "ROW" }))
      .toBe("House A 1-05 · Row A 1");
  });

  it("labels a flat and its Wing", () => {
    expect(complaintPlace({ ...base, property_house_number: "A-101", location_name: "A", location_type: "WING" }))
      .toBe("Flat A-101 · Wing A");
  });

  it("doesn't repeat a word the name already starts with", () => {
    expect(complaintPlace({ ...base, property_house_number: "101", location_name: "WING A", location_type: "WING" }))
      .toBe("Flat 101 · WING A");
  });

  it("shows a dash when nothing is known", () => {
    expect(complaintPlace(base)).toBe("—");
  });
});
