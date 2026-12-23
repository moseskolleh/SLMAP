import { describe, expect, it } from "vitest";

import { districts, listed } from "@/lib/districts";

const all = districts();
const byName = (name: string) => all.find((d) => d.unit.name === name)!;

describe("what is said about each district", () => {
  it("covers the sixteen there have been since 2017", () => {
    expect(all).toHaveLength(16);
    expect(byName("Falaba").province.name).toBe("Northern");
    expect(byName("Karene").province.name).toBe("North Western");
  });

  it("adds up to the size of the country", () => {
    // 71,740 km² by the usual count, which leaves out some of the water.
    const total = all.reduce((sum, d) => sum + d.areaKm2, 0);
    expect(total).toBeGreaterThan(71_000);
    expect(total).toBeLessThan(73_500);
  });

  it("has every neighbour the other way round too", () => {
    for (const d of all) {
      expect(d.neighbours.length, d.unit.name).toBeGreaterThan(0);
      for (const n of d.neighbours) {
        const back = all.find((o) => o.unit.pcode === n.pcode)!.neighbours.map((u) => u.pcode);
        expect(back, `${n.name} beside ${d.unit.name}`).toContain(d.unit.pcode);
      }
    }
    expect(byName("Falaba").neighbours.map((n) => n.name)).toEqual(["Koinadugu", "Kono"]);
  });

  it("names the towns that are in it, the largest kind first", () => {
    for (const d of all) {
      expect(d.places.length, d.unit.name).toBeGreaterThan(0);
      for (const p of d.places) expect(p.district).toBe(d.unit.pcode);
    }
    expect(byName("Kenema").places[0]).toMatchObject({ name: "Kenema", kind: "city" });
    expect(byName("Western Area Urban").places[0].name).toBe("Freetown");
  });
});

it("writes a list the way a sentence does", () => {
  expect(listed([])).toBe("");
  expect(listed(["Bo"])).toBe("Bo");
  expect(listed(["Bo", "Kenema"])).toBe("Bo and Kenema");
  expect(listed(["Bo", "Kenema", "Pujehun"])).toBe("Bo, Kenema and Pujehun");
});
