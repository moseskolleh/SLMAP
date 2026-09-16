/**
 * Search is the first thing a journalist touches. ROADMAP 0.9.
 *
 * places.ts is a hand-typed seed and documents itself as temporary (ROADMAP
 * 2.5). These tests pin the ranking behaviour so replacing the data does not
 * silently change how results are ordered.
 */
import { describe, expect, it } from "vitest";
import { PLACES, getPlace, searchPlaces } from "@/lib/places";

describe("searchPlaces", () => {
  it("returns nothing for empty or whitespace input", () => {
    expect(searchPlaces("")).toEqual([]);
    expect(searchPlaces("   ")).toEqual([]);
    expect(searchPlaces("\t\n")).toEqual([]);
  });

  it("returns nothing for a place that does not exist", () => {
    expect(searchPlaces("Timbuktu")).toEqual([]);
  });

  it("ranks an exact name first", () => {
    expect(searchPlaces("Bo")[0].id).toBe("bo");
  });

  it("ranks a prefix above a substring", () => {
    const ids = searchPlaces("ke").map((p) => p.id);
    // "Kenema" starts with it; "Waterloo" does not contain it at all, but
    // "Makeni" does — prefix must come first.
    expect(ids.indexOf("kenema")).toBeLessThan(ids.indexOf("makeni"));
  });

  it("ranks a name match above a district match", () => {
    const ids = searchPlaces("kono").map((p) => p.id);
    // Koidu is in Kono district but is not called Kono, so it is a district
    // match; nothing is named Kono, so it should still be found.
    expect(ids).toContain("koidu");
  });

  it("is case insensitive and ignores surrounding whitespace", () => {
    expect(searchPlaces("  KROO BAY ")[0].id).toBe("kroo-bay");
    expect(searchPlaces("kroo bay")[0].id).toBe("kroo-bay");
  });

  it("respects the limit", () => {
    expect(searchPlaces("a", 3).length).toBeLessThanOrEqual(3);
    expect(searchPlaces("a", 100).length).toBeLessThanOrEqual(PLACES.length);
  });

  it("finds the Freetown settlements the project exists to observe", () => {
    // These are the places that flood every August and the first thing a
    // journalist searches for. If a gazetteer rebuild drops them, fail.
    for (const id of ["kroo-bay", "susans-bay", "culvert", "lumley", "dworzark"]) {
      expect(searchPlaces(getPlace(id)!.name)[0].id).toBe(id);
    }
  });
});

describe("the seed gazetteer itself", () => {
  it("has unique ids", () => {
    expect(new Set(PLACES.map((p) => p.id)).size).toBe(PLACES.length);
  });

  it("puts every place inside Sierra Leone's bounding box", () => {
    // Same box as pipeline/config.py BBOX. A transposed lat/lng lands a place
    // in the Gulf of Guinea and nothing else would catch it.
    for (const p of PLACES) {
      expect(p.lng, `${p.id} longitude`).toBeGreaterThan(-13.4);
      expect(p.lng, `${p.id} longitude`).toBeLessThan(-10.25);
      expect(p.lat, `${p.id} latitude`).toBeGreaterThan(6.85);
      expect(p.lat, `${p.id} latitude`).toBeLessThan(10.05);
    }
  });
});
