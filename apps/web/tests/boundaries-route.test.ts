/**
 * The route that serves boundary GeoJSON to the map. ROADMAP 2.4.
 *
 * A route handler is an ordinary function, so it can be called directly. The
 * thing worth testing is the level parameter: it comes from the URL and is
 * used to build a file path.
 */
import { describe, expect, it } from "vitest";
import { GET, generateStaticParams } from "@/app/api/boundaries/[file]/route";

const call = (file: string) =>
  GET(new Request(`http://localhost/api/boundaries/${file}`), {
    params: Promise.resolve({ file }),
  });

describe("GET /api/boundaries/[file]", () => {
  it.each(["adm1.json", "adm2.json", "adm3.json"])("serves %s as GeoJSON", async (file) => {
    const res = await call(file);
    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Type")).toBe("application/geo+json");
    const gj = JSON.parse(await res.text()) as { type: string; features: unknown[] };
    expect(gj.type).toBe("FeatureCollection");
    expect(gj.features.length).toBeGreaterThan(0);
  });

  it("caches for a day — boundaries change on a deploy, not on a request", () => {
    return call("adm2.json").then((res) => {
      expect(res.headers.get("Cache-Control")).toContain("s-maxage=86400");
    });
  });

  it.each(["adm4.json", "adm0.json", "ADM2.json", "", "districts", "adm2.geojson"])(
    "refuses %s rather than touching the filesystem",
    async (file) => {
      expect((await call(file)).status).toBe(404);
    },
  );

  it("refuses the bare level, which was the URL before the static export", () => {
    // Without the extension, GitHub Pages would serve the file as
    // application/octet-stream. One URL per file, so there is one answer.
    return call("adm2").then((res) => expect(res.status).toBe(404));
  });

  it.each(["../manifest", "../../package", "..%2F..%2Fpackage", "adm2.json/../../manifest"])(
    "refuses the traversal attempt %s",
    async (file) => {
      // The allowlist is checked before the path is built, so nothing here
      // ever reaches path.join.
      const res = await call(file);
      expect(res.status).toBe(404);
      expect(res.headers.get("Content-Type")).not.toBe("application/geo+json");
    },
  );

  it("pre-renders exactly the three levels, as .json files", () => {
    expect(generateStaticParams().map((p) => p.file).sort()).toEqual([
      "adm1.json",
      "adm2.json",
      "adm3.json",
    ]);
  });
});
