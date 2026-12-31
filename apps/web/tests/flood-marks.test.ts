/**
 * Where the marks of the reported floods are, which of them a tap means, and where
 * the map puts the one that was chosen. How they look and move is in e2e/floods.spec.ts.
 */
import { describe, expect, it } from "vitest";

import {
  around,
  asPoints,
  clearing,
  isClear,
  ownMarks,
  townMarks,
  under,
  type Box,
} from "@/lib/flood-marks";
import type { FloodPlace } from "@/lib/floods";
import { distanceKm } from "@/lib/geo";
import type { Place } from "@/lib/places";
import { corePlaces, floodList } from "@/lib/server-data";

const { places } = floodList();
const core = corePlaces();
/** As Explorer picks them. */
const towns = [...core.freetown, ...core.osm].filter((p) => p.kind === "city" || p.kind === "town");
const ids = (some: FloodPlace[]) => some.map((p) => p.id).sort();

describe("a mark for each place", () => {
  const marks = ownMarks(places, towns);

  it("is on the point that the list has", () => {
    expect(marks.map((m) => m.places.map((p) => p.id))).toEqual(places.map((p) => [p.id]));
    for (const { at, places: [p] } of marks) expect(at).toEqual([p.lng, p.lat]);
  });

  it("leaves the name of a town to be read, and moves for nothing else", () => {
    for (const { down, places: [p] } of marks) {
      if (p.position === "town") expect(down, p.id).toBeLessThan(0);
      else expect(down, p.id).toBe(0);
    }
  });

  it("has the name of a town with it, and knows when the map has that elsewhere", () => {
    for (const { town, places: [p] } of marks) {
      expect(town, p.id).toBe(p.position === "town" ? p.name : undefined);
    }
    const apart = marks.filter((m) => m.apart).map((m) => m.town);
    // At its market, 2 km from the name. The mark of Bumbuna is on the name.
    expect(apart).toContain("Kailahun");
    expect(apart).not.toContain("Bumbuna");
  });
});

describe("a mark for each town, seen from afar", () => {
  const marks = townMarks(places, towns);
  const mark = (town: string) => marks.find((m) => m.town === town)!;

  it("stands for every place once", () => {
    expect(ids(marks.flatMap((m) => m.places))).toEqual(ids(places));
  });

  it("is there for each town with a place in the list, by its name", () => {
    const names = marks.map((m) => m.town);
    expect(new Set(names).size).toBe(names.length);
    for (const name of ["Freetown", "Waterloo", "Tombo", "Bo", "Makeni", "Kailahun"]) {
      expect(names).toContain(name);
    }
    // It has two names in the list, and room for one on the map.
    expect(names).toContain("Rogbere Junction");
  });

  it("does not lie on the next town's", () => {
    for (const a of marks) {
      for (const b of marks) {
        if (a !== b) expect(distanceKm(a.at, b.at), `${a.town}, ${b.town}`).toBeGreaterThan(12);
      }
    }
  });

  it("is on the town, and not on one of its neighbourhoods", () => {
    for (const { town, at } of marks) {
      const known = towns.find((t) => t.name === town);
      // Freetown's is where the background map has its name, 4 km from our own.
      if (known) expect(distanceKm(at, [known.lng, known.lat]), town).toBeLessThan(5);
    }
    expect(distanceKm(mark("Freetown").at, [-13.2681, 8.4792])).toBeLessThan(0.1);
  });

  it("has the suburbs of Freetown in Freetown's, and Tombo by itself", () => {
    const inFreetown = ids(mark("Freetown").places);
    for (const id of ["kroo-bay", "goderich", "regent", "hamilton"]) expect(inFreetown).toContain(id);
    expect(inFreetown).not.toContain("tombo");
    expect(ids(mark("Tombo").places)).toContain("tombo");
  });

  it("is over the town's name, and under Freetown's, over which is the sea", () => {
    expect(mark("Freetown").down).toBeGreaterThan(0);
    for (const m of marks) if (m.town !== "Freetown") expect(m.down, m.town).toBeLessThan(0);
  });

  it("is the larger town's when two of them are close together", () => {
    const at = (town: string) => {
      const { lng, lat } = towns.find((t) => t.name === town)!;
      return { town, lng, lat };
    };
    const market = { id: "m", name: "A market", ...at("Hastings") } as FloodPlace;
    const [only, ...others] = townMarks(
      [market, { id: "w", name: "A bridge", ...at("Waterloo") } as FloodPlace],
      towns,
    );
    expect(others).toEqual([]);
    expect(only.town).toBe("Waterloo");
    expect(ids(only.places)).toEqual(["m", "w"]);
    // And its own when the other has none.
    expect(townMarks([market], towns)[0].town).toBe("Hastings");
  });

  it("is the town's when the first place in the list is not", () => {
    const at = { lng: -11.7383, lat: 7.9552 };
    const bo = { name: "Bo", kind: "city", ...at } as Place;
    const near = { id: "a", name: "A junction", lng: at.lng, lat: at.lat + 0.02 } as FloodPlace;
    const inside = { id: "b", name: "A market", town: "Bo", ...at, lat: at.lat + 0.01 } as FloodPlace;
    const [only, ...others] = townMarks([near, inside], [bo]);
    expect(others).toEqual([]);
    expect(only.town).toBe("Bo");
    expect(only.at).toEqual([at.lng, at.lat]);
    expect(ids(only.places)).toEqual(["a", "b"]);
  });
});

it("gives the map each mark with how far beside its point it is drawn", () => {
  const { features } = asPoints(townMarks(places, towns), (m) => ({ name: m.town }));
  const freetown = features.find((f) => f.properties!.name === "Freetown")!;
  expect(freetown.properties!.off[0]).toBe(0);
  expect(freetown.properties!.off[1]).toBeGreaterThan(0);
  expect(freetown.geometry).toEqual({ type: "Point", coordinates: [-13.2681, 8.4792] });
});

describe("what a tap means", () => {
  const marks = [
    { name: "left", x: 100, y: 100 },
    { name: "right", x: 112, y: 100 },
    { name: "far", x: 200, y: 100 },
  ];
  const names = (x: number, y: number, reach: number) =>
    under({ x, y }, marks, reach).map((m) => m.name);

  it("is the mark that it is on", () => {
    expect(names(99, 101, 22)).toEqual(["left"]);
    expect(names(113, 99, 22)).toEqual(["right"]);
  });

  it("is both when it is on both, the nearest first", () => {
    expect(names(105, 100, 22)).toEqual(["left", "right"]);
    expect(names(107, 100, 22)).toEqual(["right", "left"]);
  });

  it("is what is near when it is on none, as far as a finger is wide", () => {
    expect(names(100, 118, 22)).toEqual(["left", "right"]);
    expect(names(100, 118, 10)).toEqual([]);
    expect(names(150, 100, 22)).toEqual([]);
  });
});

it("goes closer to all the marks that a tap was on", () => {
  const [west, south, east, north] = around(places);
  for (const p of places) {
    expect(p.lng).toBeGreaterThanOrEqual(west);
    expect(p.lng).toBeLessThanOrEqual(east);
    expect(p.lat).toBeGreaterThanOrEqual(south);
    expect(p.lat).toBeLessThanOrEqual(north);
  }
  const [one] = places;
  expect(around([one])).toEqual([one.lng, one.lat, one.lng, one.lat]);
});

describe("where the map puts the mark of a chosen place", () => {
  const desk = { width: 940, height: 740 };
  const card: Box = [12, 12, 290, 500];
  const legend: Box = [12, 590, 252, 700];
  const buttons: Box = [888, 0, 940, 180];

  it("is the middle when nothing is there", () => {
    const { x, y } = clearing(desk, []);
    expect(Math.hypot(x - 470, y - 370)).toBeLessThan(8);
  });

  it("is where it was, when it can be seen there", () => {
    expect(isClear({ x: 700, y: 300 }, desk, [card, legend, buttons])).toBe(true);
    expect(isClear({ x: 200, y: 300 }, desk, [card, legend, buttons])).toBe(false);
    // Its name reaches further to the sides than it does, and lies over it.
    expect(isClear({ x: 330, y: 300 }, desk, [card, legend, buttons])).toBe(false);
    expect(isClear({ x: 700, y: 30 }, desk, [card, legend, buttons])).toBe(false);
    expect(isClear({ x: 700, y: 735 }, desk, [card, legend, buttons])).toBe(false);
  });

  it("is beside the card where there is room, and as near as that allows", () => {
    const at = clearing(desk, [card, legend, buttons], { x: 200, y: 300 });
    expect(isClear(at, desk, [card, legend, buttons])).toBe(true);
    expect(at.x).toBeLessThan(420);
    expect(Math.abs(at.y - 300)).toBeLessThan(40);
  });

  // The map on a phone, with a card of 46 per cent of it, the buttons beside that and
  // the legend under the map. The last is the smallest that the site is made for.
  it.each([
    [412, 471, [8, 8, 352, 258]],
    [360, 316, [8, 8, 300, 186]],
    [360, 253, [8, 8, 300, 158]],
  ] as [number, number, Box][])("is under the card on a phone: %i by %i", (width, height, over) => {
    const on: Box[] = [over, [width - 52, 0, width, 193]];
    const at = clearing({ width, height }, on);
    expect(isClear(at, { width, height }, on)).toBe(true);
    expect(at.y).toBeGreaterThan(over[3]);
  });

  it("shows the mark when there is no room for its name", () => {
    const size = { width: 360, height: 200 };
    const on: Box[] = [[8, 8, 300, 160], [308, 0, 360, 193]];
    const { x, y } = clearing(size, on);
    expect(isClear({ x, y }, size, on)).toBe(false);
    expect(y - 14).toBeGreaterThanOrEqual(160);
    expect(y + 14).toBeLessThanOrEqual(200);
  });
});
