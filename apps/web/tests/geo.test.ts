/**
 * The geometry the interface leans on: a district's area is printed on its
 * page, its label point is where the map writes its name, and its bounds are
 * where a shared link zooms to.
 */
import { describe, expect, it } from "vitest";
import { areaKm2, boundsOf, distanceKm, inBounds, labelPoint, unionOf, type AreaGeometry } from "@/lib/geo";
import { unitFeatures, unitIndex } from "@/lib/server-data";

const square = (w: number, s: number, e: number, n: number): [number, number][] => [
  [w, s], [e, s], [e, n], [w, n], [w, s],
];

describe("areaKm2", () => {
  it("measures one degree by one degree at the equator", () => {
    // 12,308.8 km² on WGS 84. A sphere gives 12,363.
    expect(areaKm2({ type: "Polygon", coordinates: [square(0, 0, 1, 1)] })).toBeCloseTo(12308.8, 0);
  });

  it("takes holes out and adds parts up", () => {
    const whole = areaKm2({ type: "Polygon", coordinates: [square(0, 0, 1, 1)] });
    const hole = areaKm2({ type: "Polygon", coordinates: [square(0.4, 0.4, 0.6, 0.6)] });
    const ring: AreaGeometry = {
      type: "Polygon",
      coordinates: [square(0, 0, 1, 1), square(0.4, 0.4, 0.6, 0.6)],
    };
    expect(areaKm2(ring)).toBeCloseTo(whole - hole, 6);
    const two: AreaGeometry = {
      type: "MultiPolygon",
      coordinates: [[square(0, 0, 1, 1)], [square(2, 0, 3, 1)]],
    };
    expect(areaKm2(two)).toBeCloseTo(2 * whole, 6);
  });

  it("gives Sierra Leone its size", () => {
    const total = unitFeatures("adm2").reduce((a, f) => a + areaKm2(f.geometry), 0);
    // Published figures run from 71,740 to 72,300 km², depending on the coast.
    expect(total).toBeGreaterThan(71_500);
    expect(total).toBeLessThan(73_000);
  });
});

describe("labelPoint", () => {
  it("is the centre of a plain shape", () => {
    const [x, y] = labelPoint({ type: "Polygon", coordinates: [square(-12, 8, -11, 9)] });
    expect(x).toBeCloseTo(-11.5, 9);
    expect(y).toBeCloseTo(8.5, 9);
  });

  it("stays inside a shape whose centre is outside it", () => {
    const horseshoe: [number, number][] = [
      [0, 0], [10, 0], [10, 10], [9, 10], [9, 1], [1, 1], [1, 10], [0, 10], [0, 0],
    ];
    const [x] = labelPoint({ type: "Polygon", coordinates: [horseshoe] });
    expect(x < 1 || x > 9).toBe(true);
  });
});

describe("the unit index", () => {
  const units = unitIndex();

  it("has every unit once", () => {
    expect(units).toHaveLength(5 + 16 + 167);
    expect(new Set(units.map((u) => u.pcode)).size).toBe(units.length);
  });

  it("puts each name inside its own bounds, and each unit inside its parent's", () => {
    const byCode = new Map(units.map((u) => [u.pcode, u]));
    for (const u of units) {
      expect(inBounds(u.at, u.bounds), u.pcode).toBe(true);
      if (!u.parent) continue;
      const p = byCode.get(u.parent)!;
      expect(inBounds(u.at, p.bounds), `${u.pcode} in ${u.parent}`).toBe(true);
    }
  });
});

describe("the small ones", () => {
  it("bounds and unions", () => {
    const a = boundsOf({ type: "Polygon", coordinates: [square(-13, 7, -12, 8)] });
    expect(a).toEqual([-13, 7, -12, 8]);
    expect(unionOf([a, [-11, 6, -10, 9]])).toEqual([-13, 6, -10, 9]);
  });

  it("measures Freetown to Bo", () => {
    // 175 km as the crow flies.
    expect(distanceKm([-13.2342, 8.49], [-11.7366, 7.9621])).toBeCloseTo(175, -1);
  });
});
