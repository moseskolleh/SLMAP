/**
 * places.ts ↔ the boundary files. ROADMAP 1.3.
 *
 * `Place.district` is a free-text string that nothing ever joined to the
 * boundary data, so a typo or a renamed district would have gone unnoticed
 * until someone tried to aggregate by it. These tests are that join.
 *
 * They read the boundary GeoJSON directly and accept either property spelling:
 * geoBoundaries writes `shapeName`, and the COD-AB fetcher normalises to
 * `name` (ROADMAP 1.1). The suite therefore keeps working across that switch,
 * which is the point at which a silent mismatch would be most likely.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { PLACES } from "@/lib/places";

const DATA = path.join(__dirname, "..", "..", "..", "data");

function unitNames(level: "adm1" | "adm2" | "adm3"): string[] {
  const gj = JSON.parse(fs.readFileSync(path.join(DATA, `sle-${level}.geojson`), "utf8")) as {
    features: { properties: Record<string, string | null> }[];
  };
  return gj.features.map((f) => (f.properties.name ?? f.properties.shapeName ?? "") as string);
}

const districts = unitNames("adm2");

// The two districts created in 2017, and the province created with them.
const POST_2017_DISTRICTS = [
  "Bo", "Bombali", "Bonthe", "Falaba", "Kailahun", "Kambia", "Karene", "Kenema",
  "Koinadugu", "Kono", "Moyamba", "Port Loko", "Pujehun", "Tonkolili",
  "Western Area Rural", "Western Area Urban",
];

describe("every seed place names a real district", () => {
  it.each([...new Set(PLACES.map((p) => p.district))])(
    "%s exists in the ADM2 boundary file",
    (district) => {
      expect(districts).toContain(district);
    },
  );

  it("uses exactly the district spelling the boundary file uses", () => {
    // Joining on a name at all is a compromise — p-codes are the real key, and
    // COD-AB brings them (ROADMAP 1.1). Until places.ts is re-derived from
    // COD-AB (ROADMAP 2.5), the spelling has to match character for character.
    for (const p of PLACES) {
      expect(districts, `place "${p.id}" claims district "${p.district}"`).toContain(p.district);
    }
  });
});

describe("the gazetteer's coverage of the current structure", () => {
  it("has no place in a district that does not exist", () => {
    const unknown = [...new Set(PLACES.map((p) => p.district))].filter(
      (d) => !POST_2017_DISTRICTS.includes(d),
    );
    expect(unknown).toEqual([]);
  });

  it.fails.each(["Falaba", "Karene"])(
    "has at least one searchable place in %s — ROADMAP 1.3, expected to fail today",
    (district) => {
      // The 27 seed places predate the 2017 reorganisation in coverage: not one
      // of them falls in Falaba or Karene, so the two newest districts are
      // unsearchable. Re-derive the gazetteer from COD-AB alongside ROADMAP 1.1
      // rather than hand-typing two more approximate coordinates — this file
      // documents itself as "NOT a data source" and should not grow.
      //
      // `it.fails` inverts the assertion: when this starts passing, the test
      // fails and the marker has to be removed.
      expect(PLACES.some((p) => p.district === district)).toBe(true);
    },
  );
});
