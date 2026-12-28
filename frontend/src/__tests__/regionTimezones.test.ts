import { describe, expect, it } from "vitest";
import { REGION_TIMEZONE, suggestedTimezoneForRegion } from "@/lib/regionTimezones";
import { REGION_CODES } from "@/lib/regionOptions";

describe("regionTimezones", () => {
  it("suggests the primary time zone for known regions (case-insensitive)", () => {
    expect(suggestedTimezoneForRegion("VE")).toBe("America/Caracas");
    expect(suggestedTimezoneForRegion("co")).toBe("America/Bogota");
    expect(suggestedTimezoneForRegion("AR")).toBe("America/Argentina/Buenos_Aires");
    expect(suggestedTimezoneForRegion("ES")).toBe("Europe/Madrid");
    expect(suggestedTimezoneForRegion("US")).toBe("America/New_York");
    expect(suggestedTimezoneForRegion("")).toBeNull();
    expect(suggestedTimezoneForRegion(null)).toBeNull();
    expect(suggestedTimezoneForRegion("ZZ")).toBeNull();
  });

  it("covers every inhabited ISO region with a well-formed IANA zone", () => {
    const missing = REGION_CODES.filter((code) => !REGION_TIMEZONE[code]);
    // Uninhabited territories deliberately have no primary suggestion.
    expect(missing).toEqual(["AQ", "BV", "HM"]);
    for (const zone of Object.values(REGION_TIMEZONE)) {
      expect(zone).toMatch(/^[A-Za-z_]+\/[A-Za-z0-9_+\-/]+$/);
    }
  });
});
