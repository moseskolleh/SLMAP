/**
 * The route that serves boundary GeoJSON to the map. ROADMAP 2.4.
 *
 * A route handler is an ordinary function, so it can be called directly. The
 * thing worth testing is the level parameter: it comes from the URL and is
 * used to build a file path.
 */
import { describe, expect, it } from "vitest";
import { GET, generateStaticParams } from "@/app/api/boundaries/[level]/route";

const call = (level: string) =>
  GET(new Request(`http://localhost/api/boundaries/${level}`), {
    params: Promise.resolve({ level }),
  });

describe("GET /api/boundaries/[level]", () => {
  it.each(["adm1", "adm2", "adm3"])("serves %s as GeoJSON", async (level) => {
    const res = await call(level);
    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Type")).toBe("application/geo+json");
    const gj = JSON.parse(await res.text()) as { type: string; features: unknown[] };
    expect(gj.type).toBe("FeatureCollection");
    expect(gj.features.length).toBeGreaterThan(0);
  });

  it("caches for a day — boundaries change on a deploy, not on a request", () => {
    return call("adm2").then((res) => {
      expect(res.headers.get("Cache-Control")).toContain("s-maxage=86400");
    });
  });

  it.each(["adm4", "adm0", "ADM2", "", "districts"])(
    "refuses %s rather than touching the filesystem",
    async (level) => {
      expect((await call(level)).status).toBe(404);
    },
  );

  it.each(["../manifest", "../../package", "..%2F..%2Fpackage", "adm2/../../manifest"])(
    "refuses the traversal attempt %s",
    async (level) => {
      // The allowlist is checked before the path is built, so nothing here
      // ever reaches path.join.
      const res = await call(level);
      expect(res.status).toBe(404);
      expect(res.headers.get("Content-Type")).not.toBe("application/geo+json");
    },
  );

  it("pre-renders exactly the three levels", () => {
    expect(generateStaticParams().map((p) => p.level).sort()).toEqual(["adm1", "adm2", "adm3"]);
  });
});
