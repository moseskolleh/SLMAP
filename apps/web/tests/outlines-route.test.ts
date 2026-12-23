/**
 * The outlines the map draws are a smaller copy of the boundary files. They
 * must be the same units in the same places.
 */
import { describe, expect, it } from "vitest";
import { gzipSync } from "node:zlib";
import { GET, generateStaticParams } from "@/app/api/outlines/[file]/route";
import { areaKm2, boundsOf, type AreaGeometry } from "@/lib/geo";
import { decodeCountry, decodeOutlines, type OutlineTopology } from "@/lib/outlines";
import { unitFeatures } from "@/lib/server-data";
import { ADMIN_LEVELS } from "@/lib/url-state";

const call = (file: string) =>
  GET(new Request(`http://localhost/api/outlines/${file}`), { params: Promise.resolve({ file }) });

describe.each(ADMIN_LEVELS)("the outlines of %s", (level) => {
  const source = unitFeatures(level);
  const drawn = async () =>
    decodeOutlines((await (await call(`${level}.json`)).json()) as OutlineTopology);

  it("are the same units, with the p-code the map keys them on", async () => {
    const got = (await drawn()).features.map((f) => f.properties);
    expect(got).toEqual(
      source.map((f) => ({ pcode: f.properties.pcode, name: f.properties.name })),
    );
  });

  it("are in the same place, to within a few metres", async () => {
    const fc = await drawn();
    fc.features.forEach((f, i) => {
      const [a, b] = [f.geometry as AreaGeometry, source[i].geometry];
      const code = source[i].properties.pcode;
      boundsOf(a).forEach((v, k) => {
        // 0.00004 of a degree is 4.4 metres.
        expect(Math.abs(v - boundsOf(b)[k]), code).toBeLessThan(4e-5);
      });
      expect(areaKm2(a) / areaKm2(b), code).toBeCloseTo(1, 3);
    });
  });
});

describe("the whole country", () => {
  it("is its districts put together, with no lines between them", async () => {
    const districts = (await (await call("adm2.json")).json()) as OutlineTopology;
    const country = decodeCountry(districts) as AreaGeometry;
    const parts = decodeOutlines(districts).features.map((f) => f.geometry as AreaGeometry);
    const sum = parts.reduce((km2, part) => km2 + areaKm2(part), 0);
    expect(areaKm2(country) / sum).toBeCloseTo(1, 4);
    const points = (g: AreaGeometry) => g.coordinates.flat(g.type === "Polygon" ? 1 : 2).length;
    expect(points(country)).toBeLessThan(parts.reduce((n, part) => n + points(part), 0) * 0.8);
  });
});

describe("GET /api/outlines/[file]", () => {
  it("is what a phone on 3G should download: the districts in under 100 KB", async () => {
    const bytes = gzipSync(await (await call("adm2.json")).text()).length;
    expect(bytes).toBeLessThan(100_000);
  });

  it("pre-renders exactly the three levels, as .json files", () => {
    expect(generateStaticParams().map((p) => p.file)).toEqual(["adm1.json", "adm2.json", "adm3.json"]);
  });

  it.each(["adm4.json", "adm2", "ADM2.json", "", "../manifest", "adm2.json/../../manifest"])(
    "refuses %j",
    async (file) => {
      expect((await call(file)).status).toBe(404);
    },
  );
});
