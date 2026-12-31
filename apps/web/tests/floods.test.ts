/**
 * How a reported flood is put into words. A date says as much as the report
 * does and no more, in both languages.
 */
import { describe, expect, it } from "vitest";

import {
  byArea,
  FLOODED,
  fullPlace,
  markNote,
  partsOf,
  reports,
  what,
  when,
  years,
  type Flood,
  type FloodPlace,
} from "@/lib/floods";
import { corePlaces, floodFile, floodList, osmPlaces } from "@/lib/server-data";
import { ALL_FLOODS } from "@/lib/url-state";

const flood = (f: Partial<Flood>): Flood => ({ sources: ["x"], ...f });

describe("the date of a reported flood", () => {
  it.each<[Partial<Flood>, string, string]>([
    [{ day: "2025-07-31" }, "31 July 2025", "31 Julay 2025"],
    [{ month: "2019-08" }, "August 2019", "Ɔgɔst 2019"],
    [
      { reported: "2024-07-08" },
      "Reported on 8 July 2024, day not given",
      "Dɛn ripɔt am 8 Julay 2024, dɛn nɔ tɔk di de",
    ],
    [
      { from: "2015-09-15", to: "2015-09-16" },
      "15 or 16 September 2015",
      "15 ɔ 16 Sɛptɛmba 2015",
    ],
    // Three days, and not the first or the last of them.
    [
      { from: "2019-06-01", to: "2019-06-03" },
      "Between 1 and 3 June 2019",
      "Bitwin 1 ɛn 3 Jun 2019",
    ],
    [
      { from: "2023-08-06", to: "2023-08-12" },
      "Between 6 and 12 August 2023",
      "Bitwin 6 ɛn 12 Ɔgɔst 2023",
    ],
    [
      { from: "2026-05-29", to: "2026-06-12" },
      "Between 29 May and 12 June 2026",
      "Bitwin 29 Me ɛn 12 Jun 2026",
    ],
    [
      { from: "2025-12-31", to: "2026-01-01" },
      "31 December 2025 or 1 January 2026",
      "31 Disɛmba 2025 ɔ 1 Janwari 2026",
    ],
  ])("%o", (f, en, kri) => {
    expect(when(flood(f), "en")).toBe(en);
    expect(when(flood(f), "kri")).toBe(kri);
  });

  it("gives the first and the last year of some floods", () => {
    expect(years([flood({ day: "2025-07-31" }), flood({ month: "2007-08" })])).toBe("2007–2025");
    expect(years([flood({ from: "2015-09-15", to: "2015-09-16" })])).toBe("2015");
    expect(years([flood({ from: "2025-12-31", to: "2026-01-01" })])).toBe("2025–2026");
  });
});

describe("what was flooded", () => {
  it.each<[Partial<Flood>, string]>([
    [{ flooded: ["homes", "streets"] }, "Flooded: homes, streets."],
    // Neither of these is a thing that water can be in.
    [{ flooded: ["river"] }, "The river came over its banks."],
    [
      { flooded: ["cut-off", "homes"], where: "Mango Street" },
      "Flooded: homes. People were cut off by the water. Named in the reports: Mango Street.",
    ],
    [{ where: "Mango Street" }, "Named in the reports: Mango Street."],
    // Without a word the reader would think that we had left it out.
    [{}, "No details of what was flooded."],
  ])("%o", (f, en) => expect(what(flood(f), "en")).toBe(en));

  it("is in Krio too, with the part of the place in Krio where there is one", () => {
    expect(what(flood({ flooded: ["school"] }), "kri")).toBe("Wata bin de na: skul.");
    const f = flood({ where: "around the bridge", where_kri: "nia di brij" });
    expect(what(f, "kri")).toContain("nia di brij.");
    expect(what(f, "en")).toContain("around the bridge.");
  });

  it("has a word for everything in the list", () => {
    const { places, not_on_map } = floodFile();
    const said = [...places, ...not_on_map].flatMap((p) => p.floods.flatMap((f) => f.flooded ?? []));
    for (const word of said) expect(Object.keys(FLOODED)).toContain(word);
  });
});

it("says of a mark that is not on the place itself what it stands for", () => {
  expect(markNote({ position: "place" }, "en")).toBe(null);
  expect(markNote({ position: "road" }, "en")).toContain("along it");
  expect(markNote({ position: "town" }, "en")).toContain("the whole town");
});

describe("who reported it", () => {
  const all = {
    a: { by: "FloodList", date: "2022-08-17", url: "https://a" },
    b: { by: "Sierraloaded", date: "2022-08-15", url: "https://b" },
    c: { by: "Sierraloaded", date: "2022-08-16", url: "https://c" },
  };

  it("has a number only where one publisher has two links", () => {
    const names = (sources: string[]) => reports(flood({ sources }), all).map((r) => r.name);
    expect(names(["a", "b"])).toEqual(["FloodList", "Sierraloaded"]);
    expect(names(["b", "a", "c"])).toEqual(["Sierraloaded 1", "FloodList", "Sierraloaded 2"]);
  });
});

describe("the list the map gets", () => {
  const list = floodList();
  const both = ["en", "kri"] as const;

  it("has every report that a mark links to, and no other", () => {
    const linked = list.places.flatMap((p) => p.floods.flatMap((f) => f.sources));
    expect(new Set(Object.keys(list.sources))).toEqual(new Set(linked));
  });

  it("leaves out what only the table has", () => {
    for (const p of list.places) {
      expect(Object.keys(p)).not.toContain("ref");
      expect(Object.keys(p)).not.toContain("note");
    }
  });

  it("puts every flood into words in both languages, and no two of a place the same", () => {
    for (const p of list.places) {
      for (const lang of both) {
        const said = p.floods.map((f) => when(f, lang));
        expect(new Set(said).size, p.id).toBe(said.length);
        for (const f of p.floods) {
          expect(when(f, lang)).toMatch(/\d{4}/);
          expect(`${when(f, lang)} ${what(f, lang)}`).not.toMatch(/undefined|NaN|[{}]/);
        }
      }
    }
  });

  it("names each place so that no other has the same name", () => {
    const names = list.places.map(fullPlace);
    expect(new Set(names).size).toBe(names.length);
    const named = (id: string) => fullPlace(list.places.find((p) => p.id === id)!);
    expect(named("kroo-bay")).toBe("Kroo Bay");
    expect(named("bo-shellmingo")).toBe("Shellmingo, Bo");
    expect(named("kailahun")).toBe("Kailahun");
  });

  // Its card says that the list has no other floods under this name, and it has some
  // in places that are in it.
  it("knows which of its places are in another one", () => {
    const parts = (id: string) =>
      partsOf(list.places.find((p) => p.id === id)!, list.places).map((p) => p.name);
    expect(parts("waterloo")).toContain("Tombo Park");
    expect(parts("kissy")).toContain("Blackhall");
    expect(parts("wellington")).toContain("Bottom Oku");
    expect(parts("goderich")).toContain("Femi Turner Drive");
    expect(parts("tombo")).not.toContain("Tombo Park");
    for (const p of list.places) {
      for (const { name, place } of partsOf(p, list.places)) {
        expect(`${name}, ${fullPlace(p)}`).toBe(fullPlace(place));
      }
      // Each place in a town is on the card of the town, where the town has one.
      const town = list.places.find((t) => fullPlace(t) === p.town);
      if (town) expect(partsOf(town, list.places).map((x) => x.place)).toContain(p);
    }
  });

  it("has an id for each that a link and a page can use", () => {
    for (const { id } of list.places) {
      expect(id).toMatch(/^[a-z][a-z0-9]*(-[a-z0-9]+)*$/);
      // What the link means with none of them open, and the ids that the page
      // with the list has already.
      expect([ALL_FLOODS, "content", "places", "not-on-the-map"]).not.toContain(id);
    }
  });

  it("ties a place to the search box only by an id that the search box has", () => {
    const core = corePlaces();
    const known = new Set([...core.freetown, ...osmPlaces()].map((p) => p.id));
    const tied = list.places.filter((p) => p.search);
    expect(tied.length).toBeGreaterThan(5);
    for (const p of tied) {
      expect(known, p.id).toContain(p.search);
      expect(p.search, p.id).not.toBe(p.id);
    }
    // And no two of them to the same.
    const all = list.places.map((p) => p.search ?? p.id);
    expect(new Set(all).size).toBe(all.length);
  });

  it("is in three parts, and each place in one of them", () => {
    const areas = byArea(list.places);
    expect(areas.flatMap((a) => a.places).length).toBe(list.places.length);
    const [freetown, near, elsewhere] = areas.map((a) => new Set(a.places.map((p) => p.id)));
    expect(freetown).toContain("kroo-bay");
    // In the rural half of the Western Area by its district, and in Freetown by
    // what the reports and everyone there say.
    expect(freetown).toContain("goderich");
    expect(near).toContain("tombo");
    expect(elsewhere).toContain("makeni");
    for (const { places } of areas) {
      const names = places.map((p: FloodPlace) => p.name);
      expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b, "en")));
    }
  });
});
