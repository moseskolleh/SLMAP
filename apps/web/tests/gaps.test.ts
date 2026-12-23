/**
 * Where the lines go that say "nobody could see". That they are drawn, and only
 * where a tile has come and is empty, is in e2e/layers.spec.ts: it takes a
 * browser to draw.
 */
import { describe, expect, it } from "vitest";

import { ringsAt, ringsOf } from "@/lib/gaps";
import { COUNTRY_TILES } from "@/lib/tiles";

/** A square, from its north-west corner. */
const box = (west: number, north: number, side: number) => [
  [west, north],
  [west + side, north],
  [west + side, north - side],
  [west, north - side],
  [west, north],
];

describe("the outline that the lines are kept inside of", () => {
  it("is put where a web map has it", () => {
    const [ring] = ringsOf({ type: "MultiPolygon", coordinates: [[box(-11.25, 0, 11.25)]] });
    expect(ring.points[0]).toEqual([0.46875, 0.5]);
    expect(ring.points[1]).toEqual([0.5, 0.5]);
    // 11.25° south is a little more than 1/32 down: the map widens there.
    expect(ring.bottom).toBeCloseTo(0.5314528, 6);
    expect([ring.left, ring.top, ring.right]).toEqual([0.46875, 0.5, 0.5]);
  });

  it("is looked for only on the tiles that it is on", () => {
    const rings = ringsOf({
      type: "MultiPolygon",
      // Around Bo, with a hole in it, and an island well out to sea.
      coordinates: [[box(-12, 8.2, 0.5), box(-11.8, 8, 0.1)], [box(-13.2, 7.6, 0.05)]],
    });
    expect(rings).toHaveLength(3);
    const [bo, hole, island] = rings;
    const at = (tile: string) => ringsAt(rings, ...(tile.split("/").map(Number) as [number, number, number]));
    // The country is on two tiles from afar, and all of these are on the first.
    expect(COUNTRY_TILES.map(at)).toEqual([[bo, hole, island], []]);
    expect(at("9/239/244")).toEqual([bo, hole]);
    expect(at("9/237/245")).toEqual([island]);
    expect(at("9/200/200")).toEqual([]);
    // Well inside there is no line of it, and it is on the tile all the same.
    expect(at("14/7655/7830")).toEqual([bo]);
  });
});
