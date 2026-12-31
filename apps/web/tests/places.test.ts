/**
 * The gazetteer as the interface receives it. ROADMAP 2.5.
 *
 * pipeline/tests/test_build_gazetteer.py checks the files themselves. This
 * checks what happens to them on the way to a reader: which places come with
 * the page, and that the rest survive being packed.
 */
import { describe, expect, it } from "vitest";
import { GET } from "@/app/api/places.json/route";
import { packPlaces, unpackPlaces, ZOOM, type PackedPlaces, type Place } from "@/lib/places";
import { corePlaces, isCore, osmPlaces, unitIndex } from "@/lib/server-data";

const core = corePlaces();
const inPage = [...core.osm, ...core.freetown];
const byId = (a: Place, b: Place) => (a.id < b.id ? -1 : 1);

describe("the places that come with the page", () => {
  it("include every id a shared link could carry before the gazetteer existed", () => {
    // A link sent in 2026 has to open where it said it would.
    const old = (
      "kroo-bay susans-bay dworzark culvert lumley regent congo-town aberdeen kissy wellington " +
      "goderich hastings waterloo freetown bo kenema makeni koidu port-loko bonthe kabala " +
      "kailahun moyamba pujehun magburaka lungi kambia"
    ).split(" ");
    const ids = new Set(inPage.map((p) => p.id));
    expect(old.filter((id) => !ids.has(id))).toEqual([]);
  });

  it("are few enough to put in the page", () => {
    expect(inPage.length).toBeGreaterThan(100);
    expect(inPage.length).toBeLessThan(200);
  });

  it("include a town in every district, Falaba and Karene too", () => {
    const covered = new Set(
      inPage.filter((p) => p.kind === "city" || p.kind === "town").map((p) => p.district),
    );
    const districts = unitIndex().filter((u) => u.level === "adm2").map((u) => u.pcode);
    expect(districts.filter((d) => !covered.has(d))).toEqual([]);
  });

  it("have Culvert where it is, by Cline Bay", () => {
    // It was 3 km to the south-east of this until December 2026.
    const [culvert] = inPage.filter((p) => p.id === "culvert");
    expect([culvert.lng, culvert.lat]).toEqual([-13.2061, 8.4859]);
  });

  it("are inside Sierra Leone's bounding box, every one", () => {
    // Same box as pipeline/config.py BBOX. A transposed lat/lng lands a place
    // in the Gulf of Guinea.
    for (const p of [...inPage, ...osmPlaces()]) {
      expect(p.lng > -13.4 && p.lng < -10.25 && p.lat > 6.85 && p.lat < 10.05, p.id).toBe(true);
    }
  });
});

describe("the villages, which are fetched when someone searches", () => {
  const rest = osmPlaces().filter((p) => !isCore(p));

  it("survive the journey exactly", async () => {
    const res = GET();
    expect(res.status).toBe(200);
    const packed = (await res.json()) as PackedPlaces;
    expect(unpackPlaces(packed).sort(byId)).toEqual([...rest].sort(byId));
  });

  it("carry their licence and credit with them", async () => {
    const packed = (await GET().json()) as PackedPlaces;
    expect(packed.licence).toBe("ODbL-1.0");
    expect(packed.attribution).toContain("OpenStreetMap");
    expect(packed.snapshot).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("do not overlap with the page's own", () => {
    const ids = new Set(inPage.map((p) => p.id));
    expect(rest.filter((p) => ids.has(p.id))).toEqual([]);
  });

  it("are worth packing: under half the bytes of the plain list", () => {
    const source = { licence: "x", attribution: "x", snapshot: "x" };
    const packed = JSON.stringify(packPlaces(rest, source)).length;
    expect(packed).toBeLessThan(JSON.stringify(rest).length / 2);
  });
});

describe("packing", () => {
  const source = { licence: "ODbL-1.0", attribution: "©", snapshot: "2026-12-01" };
  const round = (places: Place[]) =>
    unpackPlaces(JSON.parse(JSON.stringify(packPlaces(places, source))) as PackedPlaces);

  it("keeps ids that are not nodes, wherever they fall in the order", () => {
    const places: Place[] = [
      { id: "n5", name: "A", kind: "village", district: "SL0101", lng: -10.5, lat: 8 },
      { id: "w7", name: "B", kind: "hamlet", district: "SL0301", lng: -11.1234, lat: 7.5 },
      { id: "n9", name: "Ŋala", kind: "hamlet", district: "SL0101", lng: -10.6, lat: 8.0001 },
    ];
    expect(round([...places].reverse()).sort(byId)).toEqual([...places].sort(byId));
  });

  it("has a zoom for every kind of place", () => {
    for (const p of osmPlaces()) expect(ZOOM[p.kind]).toBeGreaterThan(10);
  });
});
