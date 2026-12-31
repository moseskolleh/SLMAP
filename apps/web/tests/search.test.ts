/**
 * Search is the first thing a journalist touches. ROADMAP 0.9, 2.5.
 *
 * These run against the committed gazetteer and boundaries, not a fixture:
 * what matters is what a reader finds, and a rebuilt gazetteer can change that
 * without anyone touching the code.
 */
import { describe, expect, it } from "vitest";
import { createSearch, editDistance, nearestTown, normalise, type Hit } from "@/lib/search";
import { floodList, freetownPlaces, isCore, osmPlaces, unitIndex } from "@/lib/server-data";

const units = unitIndex();
const places = [...freetownPlaces(), ...osmPlaces()];
const { places: floods } = floodList();
const search = createSearch(units, places, floods);

const label = (h: Hit) =>
  h.type === "unit" ? h.unit.pcode : h.type === "flood" ? `floods=${h.flood.id}` : h.place.id;
const found = (q: string, limit?: number) => search(q, limit).hits.map(label);
const first = (q: string) => found(q)[0];

describe("what a reader types and what they get", () => {
  it.each([
    ["Bo", "bo"],
    ["Freetown", "freetown"],
    ["  KROO BAY ", "kroo-bay"],
    ["kroo bay", "kroo-bay"],
    ["krooBay", "kroo-bay"],
    ["Susan's Bay", "susans-bay"],
    ["susans bay", "susans-bay"],
    ["Susan’s Bay", "susans-bay"],
    ["Culvert", "culvert"],
    ["Lumley", "lumley"],
    ["Dworzark", "dworzark"],
    ["George Brook", "dworzark"],
    ["Regent", "regent"],
    ["Lungi", "lungi"],
    ["Mile 91", "mile-91"],
    ["mile91", "mile-91"],
    ["Rokupr", "rokupr"],
    ["Tongo", "tongo"],
    ["Bumbuna", "bumbuna"],
    ["Falaba", "falaba"],
    ["Kamakwie", "kamakwie"],
  ])("%s finds %s first", (q, id) => {
    expect(first(q)).toBe(id);
  });

  it.each([
    ["Kailahun District", "SL0101"],
    ["kailahun dis", "SL0101"],
    ["Karene", "SL0502"],
    ["Kono", "SL0103"],
    ["Western Area", "SL04"],
    ["Western Area Rural", "SL0401"],
    ["Eastern Province", "SL01"],
    ["SL0206", "SL0206"],
    ["sl0206", "SL0206"],
  ])("%s finds the unit %s first", (q, pcode) => {
    expect(first(q)).toBe(pcode);
  });

  it("offers a district beside the town it shares a name with", () => {
    expect(found("Kailahun").slice(0, 2)).toEqual(["kailahun", "SL0101"]);
    expect(found("Falaba").slice(0, 2)).toEqual(["falaba", "SL0206"]);
  });

  it("lists the towns of a district that is named, and its largest first", () => {
    expect(found("Kono").slice(0, 2)).toEqual(["SL0103", "koidu"]);
    expect(found("Bo")).toEqual(expect.arrayContaining(["bo", "SL0301", "bo-waterside"]));
  });

  it("puts a name that starts with what was typed above one that contains it", () => {
    const ids = found("ke", 2000);
    expect(ids.indexOf("kenema")).toBeLessThan(ids.indexOf("makeni"));
  });

  it("narrows a common name by the district typed after it", () => {
    const hits = search("nyandehun moyamba", 50).hits;
    expect(hits.length).toBeGreaterThan(10);
    for (const h of hits) {
      expect(h.type === "place" && h.place.district).toBe("SL0303");
    }
  });

  it("finds a neighbourhood by the city people say it is in", () => {
    expect(first("kroo bay freetown")).toBe("kroo-bay");
  });
});

describe("the places of the reported floods", () => {
  // The villages come later, and one of these is in their list.
  const early = createSearch(units, places.filter(isCore), floods);

  it.each(floods.map((f) => [f.name, f] as const))("%s is found by its name", (name, f) => {
    // First, but for another place of that name: two towns may each have a Lorry Park.
    const named = (h: Hit) => h.type !== "unit" && (h.type === "flood" ? h.flood : h.place).name;
    for (const find of [search, early]) {
      const { hits } = find(name);
      const at = hits.findIndex((h) => [`floods=${f.id}`, f.id, f.search].includes(label(h)));
      expect(at, hits.map(label).join()).toBeGreaterThanOrEqual(0);
      for (const before of hits.slice(0, at)) expect(named(before)).toBe(name);
    }
  });

  it("are not there twice when the lists have them under the same name", () => {
    expect(found("Kroo Bay")).toEqual(["kroo-bay"]);
    expect(found("Rogbere Junction")).toContain("floods=rogbere");
  });

  it.each([
    ["race course", "floods=culvert"],
    ["dundas street", "floods=pademba-road"],
    ["gbereh junction", "floods=rogbere"],
    ["tombo park waterloo", "floods=waterloo-tombo-park"],
    ["docoti", "floods=docoty"],
  ])("%s finds %s", (q, id) => {
    expect(first(q)).toBe(id);
  });
});

describe("misspellings", () => {
  it.each([
    ["Kroobay", "kroo-bay"],
    ["Krobay", "kroo-bay"],
    ["Sussans bay", "susans-bay"],
    ["Kailahum", "kailahun"],
    ["Magbruaka", "magburaka"],
    ["Port Loco", "port-loko"],
    ["Lumly", "lumley"],
    ["Wellinton", "wellington"],
    ["Makenni", "makeni"],
  ])("%s still finds %s", (q, id) => {
    expect(found(q)).toContain(id);
  });

  it("says when nothing has the name and these are only close to it", () => {
    expect(search("Magbruaka").similarOnly).toBe(true);
    expect(search("Magburaka").similarOnly).toBe(false);
  });

  it("does not guess at a name of three letters or fewer", () => {
    expect(search("Xqz")).toEqual({ hits: [], more: 0, similarOnly: false });
  });
});

describe("nothing to find", () => {
  it.each(["", "   ", "\t\n", "'", "—"])("returns nothing for %j", (q) => {
    expect(search(q).hits).toEqual([]);
  });

  it("returns nothing for a place that is not here", () => {
    expect(search("Timbuktu").hits).toEqual([]);
  });
});

describe("how many", () => {
  it("lists no more than asked, and says how many it left out", () => {
    const all = search("nyandehun", 10000);
    const some = search("nyandehun", 5);
    expect(some.hits).toHaveLength(5);
    expect(all.more).toBe(0);
    expect(some.more).toBeGreaterThan(20);
  });
});

describe("chiefdoms", () => {
  it("are not offered: the only outlines there are predate 2017", () => {
    expect(units.some((u) => u.level === "adm3" && u.name === "Dea")).toBe(true);
    expect(search("Dea", 500).hits.some((h) => h.type === "unit" && h.unit.level === "adm3")).toBe(
      false,
    );
  });
});

describe("the pieces", () => {
  it("normalises the letters Krio and Mende are written with", () => {
    expect(normalise("Kɔnɔ")).toBe("kono");
    expect(normalise("Ŋala")).toBe("ngala");
    expect(normalise("Pétifu")).toBe("petifu");
  });

  it.each([
    ["kono", "kono", 0],
    ["kono", "kono1", 1],
    ["magbruaka", "magburaka", 1],
    ["abc", "xyz", null],
    ["", "ab", 2],
  ])("edit distance of %j and %j is %j", (a, b, d) => {
    expect(editDistance(a, b, 2)).toBe(d);
    expect(editDistance(b, a, 2)).toBe(d);
  });

  it("names the nearest town, and never the place itself", () => {
    const kroo = places.find((p) => p.id === "kroo-bay")!;
    expect(nearestTown(kroo, places)?.name).toBe("Freetown");
    const bo = places.find((p) => p.id === "bo")!;
    expect(nearestTown(bo, places)?.name).not.toBe("Bo");
  });
});
