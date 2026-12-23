import { describe, expect, it } from "vitest";

import { unitIndex } from "@/lib/server-data";
import { fullName, nameFits } from "@/lib/units";

const units = unitIndex();
const named = (name: string, level = "adm2") =>
  units.find((u) => u.name === name && u.level === level)!;

describe("what a unit is called in a sentence", () => {
  it("is what people say", () => {
    expect(fullName(named("Kailahun"))).toBe("Kailahun District");
    expect(fullName(named("Eastern", "adm1"))).toBe("Eastern Province");
    // Not a province, and what is inside it is not a chiefdom.
    expect(fullName(named("Western", "adm1"))).toBe("Western Area");
    expect(fullName(named("Central I", "adm3"))).toBe("Central I");
  });
});

describe("when the name of a unit has room on the map", () => {
  it("is from the start for a district as wide as its name", () => {
    // The whole country is about zoom 6 on a phone and 7 on a wider screen.
    expect(nameFits(named("Kono"))).toBeLessThan(6);
    expect(nameFits(named("Bo"))).toBeLessThan(6);
  });

  it("is later for the two around Freetown, whose names are wider than they are", () => {
    expect(nameFits(named("Western Area Urban"))).toBeGreaterThan(7);
    expect(nameFits(named("Western Area Rural"))).toBeGreaterThan(7);
  });

  it("comes for every one, before the map has gone past it", () => {
    // MapView lets a name go between zoom 11 and 12.5, and a small one by 14.
    for (const u of units) {
      const from = nameFits(u);
      expect(from, u.name).toBeLessThan(from > 9.5 ? 13 : 11);
    }
  });
});
