/**
 * The manifest is the contract between pipeline/publish.py and this app.
 * ROADMAP 0.9, 0.10.
 *
 * Two things are tested here: that the committed manifest matches its schema,
 * and that a broken manifest degrades visibly instead of taking the build down
 * — which is what the old module-load `throw` did.
 */
import { describe, expect, it, vi } from "vitest";
import fs from "node:fs";
import path from "node:path";
import {
  SCHEMA_VERSION,
  adminBlocked,
  basemapUrl,
  levelBlocked,
  levelBlocker,
  bundledManifest,
  cdnUrl,
  getLayer,
  manifestProblems,
  newerOf,
  readyLayers,
  type Manifest,
  type ResolvedManifest,
} from "@/lib/manifest";
import { validateManifest } from "@/lib/manifest-validate";

const clone = (): Manifest => JSON.parse(JSON.stringify(bundledManifest)) as Manifest;

describe("the committed manifest", () => {
  it("matches data/manifest.schema.json", () => {
    expect(validateManifest(bundledManifest)).toEqual([]);
  });

  it("is the schema version this app understands", () => {
    expect(bundledManifest.schemaVersion).toBe(SCHEMA_VERSION);
  });

  it("gives every layer a methods page that exists on disk", () => {
    // docs/methods/README.md: "Every layer needs a page here before it ships.
    // No exceptions, no 'we'll write it later.'" Enforce it.
    const docs = path.join(__dirname, "..", "..", "..", "docs", "methods");
    for (const l of bundledManifest.layers) {
      expect(
        fs.existsSync(path.join(docs, `${l.methods}.md`)),
        `layer ${l.id} points at docs/methods/${l.methods}.md`,
      ).toBe(true);
    }
  });

  it("has unique layer ids", () => {
    const ids = bundledManifest.layers.map((l) => l.id);
    expect(new Set(ids).size).toBe(ids.length);
  });
});

describe("schema validation refuses bad manifests", () => {
  it("rejects an unknown schemaVersion", () => {
    const m = clone();
    m.schemaVersion = 99;
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });

  it("rejects a layer marked ready with no url", () => {
    // The definition-of-done gate, as a machine check.
    const m = clone();
    m.layers[0].status = "ready";
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });

  it("rejects a layer marked ready with no citation", () => {
    const m = clone();
    Object.assign(m.layers[0], {
      status: "ready",
      url: "flood-frequency.pmtiles",
      updated: "2026-01-01T00:00:00Z",
      citation: null,
    });
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });

  it("accepts a layer that has cleared the gate", () => {
    const m = clone();
    Object.assign(m.layers[0], {
      status: "ready",
      url: "flood-frequency.pmtiles",
      updated: "2026-01-01T00:00:00Z",
      citation: "Digital Earth Africa WOfS, CC BY 4.0",
    });
    expect(validateManifest(m)).toEqual([]);
  });

  it("rejects admin.status blocked with no explanation", () => {
    const m = clone();
    m.admin.status = "blocked";
    delete m.admin.blocker;
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });

  it("rejects a level blocked with no explanation", () => {
    const m = clone();
    const adm3 = m.admin.levels.find((l) => l.id === "adm3")!;
    expect(adm3.status).toBe("blocked");
    delete adm3.blocker;
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });

  it("rejects a reader-facing string that has lost its Krio", () => {
    const m = clone();
    // @ts-expect-error deliberately malformed
    delete m.layers[0].title.kri;
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });

  it("rejects an unknown top-level field rather than ignoring it", () => {
    const m = clone() as Manifest & { layersz?: unknown };
    m.layersz = [];
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });
});

describe("downloads, ROADMAP 7.4", () => {
  // publish.py writes these beside a layer's tiles. The validator compiles
  // data/manifest.schema.json itself, so the field is accepted with no change
  // to manifest-validate.ts. An app deployed before the schema change would
  // reject such a manifest and fall back to the bundled copy: deploy first.
  const download = {
    url: "downloads/flood-frequency.0123456789abcdef.tif",
    format: "COG" as const,
    bytes: 123456,
    sha256: "ab".repeat(32),
    licence: "CC BY 4.0",
  };
  const withDownloads = (id: string, downloads: unknown[]): Manifest => {
    const m = clone();
    Object.assign(getLayer(m, id)!, { url: `${id}.0123456789abcdef.pmtiles`, downloads });
    return m;
  };

  it("accepts a layer with a download", () => {
    expect(validateManifest(withDownloads("flood-frequency", [download]))).toEqual([]);
  });

  it("rejects a malformed download", () => {
    for (const broken of [
      { ...download, sha256: "AB".repeat(32) },
      { ...download, format: "GTiff" },
      { ...download, bytes: 0 },
      { ...download, citation: "an extra field" },
    ]) {
      expect(
        validateManifest(withDownloads("flood-frequency", [broken])).length,
        JSON.stringify(broken),
      ).toBeGreaterThan(0);
    }
    expect(validateManifest(withDownloads("flood-frequency", [])).length).toBeGreaterThan(0);
  });

  it("rejects a COG behind a vector layer", () => {
    expect(validateManifest(withDownloads("population-exposure", [download])).length)
      .toBeGreaterThan(0);
    const geojson = { ...download, format: "GeoJSON" };
    expect(validateManifest(withDownloads("population-exposure", [geojson]))).toEqual([]);
  });

  it("rejects a ready raster layer with no palette to paint it with", () => {
    const m = clone();
    Object.assign(m.layers[0], {
      status: "ready",
      url: "flood-frequency.0123456789abcdef.pmtiles",
      updated: "2026-01-01T00:00:00Z",
      citation: "Digital Earth Africa WOfS, CC BY 4.0",
    });
    expect(validateManifest(m)).toEqual([]);
    delete m.layers[0].palette;
    expect(validateManifest(m).length).toBeGreaterThan(0);
  });
});

describe("a bad manifest degrades instead of throwing", () => {
  it("reports a schemaVersion mismatch as a problem, not an exception", () => {
    // This is the whole point of ROADMAP 0.10: the old code threw at module
    // load, which killed `next build` rather than one request.
    const m = clone();
    m.schemaVersion = 99;
    const problems = manifestProblems(m);
    expect(problems.join(" ")).toContain("schemaVersion 99");
  });

  it("warns, once, about a layer listed more than once", () => {
    // getLayer returns the first entry, so the Legend would draw the first
    // copy's domain over tiles that may have been rendered for another. The
    // schema cannot say ids are unique, so nothing else catches it.
    const m = clone();
    const twin = { ...m.layers[0], domain: [0, 50] as [number, number] };
    m.layers.push(twin, { ...twin });
    const dupes = manifestProblems(m).filter((p) => p.includes("listed more than once"));
    expect(dupes).toEqual([expect.stringContaining(`Layer "${m.layers[0].id}"`)]);
    expect(manifestProblems(bundledManifest)).toEqual([]);
  });

  it("blocks chiefdoms and nothing else in the committed manifest", () => {
    // COD-AB landed (ROADMAP 1.1): provinces and districts are the 2017
    // structure, chiefdoms are still the 149 pre-2017 ones.
    expect(adminBlocked(bundledManifest)).toBe(false);
    expect(levelBlocked(bundledManifest, "adm1")).toBe(false);
    expect(levelBlocked(bundledManifest, "adm2")).toBe(false);
    expect(levelBlocked(bundledManifest, "adm3")).toBe(true);
    expect(levelBlocker(bundledManifest, "adm3")).toMatch(/190/);
    expect(levelBlocker(bundledManifest, "adm2")).toBeUndefined();
  });

  it("does not put a declared, per-level gap in the global banner", () => {
    // The chiefdom warning belongs on the chiefdom level. A banner saying no
    // figure on the map can be trusted would be false about districts.
    expect(manifestProblems(bundledManifest)).toEqual([]);
  });

  it("treats an undeclared count mismatch as the whole set being unsafe", () => {
    // A level that is the wrong vintage and says it is fine is a data error,
    // not a known gap. Warn everywhere.
    const m = clone();
    const adm2 = m.admin.levels.find((l) => l.id === "adm2")!;
    adm2.count = 14;
    expect(adm2.status).toBe("ok");
    expect(adminBlocked(m)).toBe(true);
    expect(levelBlocked(m, "adm1")).toBe(true);
    expect(manifestProblems(m).join(" ")).toMatch(/2017|administrative/i);
  });

  it("blocks every level when the whole set is declared blocked", () => {
    const m = clone();
    m.admin.status = "blocked";
    m.admin.blocker = "All of it is wrong.";
    expect(levelBlocked(m, "adm2")).toBe(true);
    expect(levelBlocker(m, "adm2")).toBe("All of it is wrong.");
    expect(manifestProblems(m)).toContain("All of it is wrong.");
  });

  it("treats an unknown level as blocked, and says why", () => {
    expect(levelBlocked(bundledManifest, "adm4")).toBe(true);
    expect(levelBlocker(bundledManifest, "adm4")).toMatch(/no boundary level/);
  });

  it("fails closed on a duplicated level id", () => {
    // A shadow "ok" entry ahead of the real, blocked adm3 must not unblock it.
    const m = clone();
    m.admin.levels.splice(2, 0, {
      id: "adm3", label: "Chiefdom", sourceLayer: "adm3", count: 190, expected: 190, status: "ok",
    });
    expect(levelBlocked(m, "adm3")).toBe(true);
    expect(levelBlocker(m, "adm3")).toMatch(/more than once/);
  });

  it("always gives a reason when a level is blocked", () => {
    const m = clone();
    const adm2 = m.admin.levels.find((l) => l.id === "adm2")!;
    adm2.count = 14;
    for (const id of ["adm1", "adm2", "adm3", "adm9"]) {
      expect(levelBlocked(m, id)).toBe(true);
      expect(levelBlocker(m, id)).toBeTruthy();
    }
  });

  it("is quiet when nothing is wrong", () => {
    const m = clone();
    m.admin.status = "ok";
    delete m.admin.blocker;
    for (const l of m.admin.levels) {
      l.count = l.expected;
      l.status = "ok";
      delete l.blocker;
    }
    expect(manifestProblems(m)).toEqual([]);
    expect(levelBlocked(m, "adm3")).toBe(false);
  });

  it("flags a ready layer with nowhere to read bytes from", () => {
    const m = clone();
    m.layers[0].status = "ready";
    expect(manifestProblems(m).join(" ")).toContain("marked ready but has no URL");
  });
});

describe("url helpers", () => {
  it("resolves a relative path against the manifest cdn", () => {
    expect(cdnUrl(bundledManifest, "flood.pmtiles")).toBe(
      `${bundledManifest.cdn}/flood.pmtiles`,
    );
  });

  it("does not double a slash", () => {
    const m = clone();
    m.cdn = "https://data.example.org/";
    expect(cdnUrl(m, "/flood.pmtiles")).toBe("https://data.example.org/flood.pmtiles");
  });

  it("leaves an absolute url alone", () => {
    expect(cdnUrl(bundledManifest, "https://other.example/x.tif")).toBe(
      "https://other.example/x.tif",
    );
  });

  it("returns null for null", () => {
    expect(cdnUrl(bundledManifest, null)).toBeNull();
  });

  it("knows of no background map while the cdn is a placeholder", () => {
    // Not somebody else's demo file: that was taken down one day, and the map
    // with it. Without an address the app draws the towns by itself.
    expect(basemapUrl(bundledManifest)).toBeNull();
  });

  it("uses the background map this build was made with", () => {
    vi.stubEnv("NEXT_PUBLIC_BASEMAP_URL", "/SLMAP/sierra-leone-basemap.pmtiles");
    expect(basemapUrl(bundledManifest)).toBe("/SLMAP/sierra-leone-basemap.pmtiles");
    vi.unstubAllEnvs();
  });

  it("uses the published one once the cdn is real", () => {
    const m = clone();
    m.cdn = "https://data.slmap.org";
    expect(basemapUrl(m)).toBe("https://data.slmap.org/sierra-leone-basemap.pmtiles");
  });
});

describe("layer lookup", () => {
  it("finds a layer by id", () => {
    expect(getLayer(bundledManifest, "flood-frequency")?.kind).toBe("raster");
  });

  it("returns undefined for an unknown id", () => {
    expect(getLayer(bundledManifest, "nope")).toBeUndefined();
  });

  it("reports no ready layers: they are made before a deployment, and not committed", () => {
    // pipeline/site_layers.py writes them into data/manifest.json. After a run
    // of it on your own machine this fails, until the file is as it was.
    expect(readyLayers(bundledManifest)).toEqual([]);
  });
});

describe("a manifest that was fetched, against the one the page came with", () => {
  const of = (generated: string | null, period = "2026-11"): ResolvedManifest => {
    const manifest = { ...clone(), generated };
    getLayer(manifest, "vegetation-anomaly")!.period = period;
    return { manifest, source: "cdn", problems: [] };
  };
  const NOVEMBER = "2026-12-14T06:00:00Z";
  const DECEMBER = "2027-01-14T06:00:00Z";

  it("is taken when it is newer", () => {
    const next = of(DECEMBER, "2026-12");
    expect(newerOf(of(NOVEMBER), next)).toBe(next);
  });

  it("is refused when it is older, or from before there was a date", () => {
    // The tiles keep their name, so it would call December's November.
    const inUse = of(DECEMBER, "2026-12");
    expect(newerOf(inUse, of(NOVEMBER))).toBe(inUse);
    expect(newerOf(inUse, of(null))).toBe(inUse);
    expect(newerOf(inUse, of("yesterday"))).toBe(inUse);
  });

  it("is taken when the page's own has no date, for then nobody can tell", () => {
    const [dated, undated] = [of(NOVEMBER), of(null, "2026-10")];
    expect(newerOf(of(null), dated)).toBe(dated);
    expect(newerOf(of(null), undated)).toBe(undated);
  });

  it("is no news when it is the same: the map would draw its layers again", () => {
    const inUse = of(NOVEMBER);
    expect(newerOf(inUse, of(NOVEMBER))).toBe(inUse);
    // The same day's, put right by hand.
    const corrected = of(NOVEMBER, "2026-10");
    expect(newerOf(inUse, corrected)).toBe(corrected);
  });
});

describe("the middle of a ramp with two arms", () => {
  it("has words of its own, and the middle of any other has none", () => {
    // It is pale, and pale is what a reader takes for "nothing here".
    for (const { id, palette, legend } of bundledManifest.layers) {
      expect(Boolean(legend?.middle), id).toBe(palette === "diverging");
    }
  });
});

describe("what the water layers are called", () => {
  it.each(["water-seen", "water-in-rains"])(
    "is not a flood map, in the name, the address or the legend of %s", (which) => {
      const { id, title, unit, legend } = getLayer(bundledManifest, which)!;
      const { low, high, note, unknown } = legend!;
      const words = JSON.stringify([id, title, unit, low, high, note, unknown]);
      expect(words).not.toMatch(/flo+d/i);
    },
  );

  it("quotes the words of its own legend in the note", () => {
    const { low, note } = getLayer(bundledManifest, "water-seen")!.legend!;
    for (const lang of ["en", "kri"] as const) expect(note![lang]).toContain(`“${low[lang]}”`);
  });
});

describe("what a gap in a layer is", () => {
  const unknown = (id: string) => getLayer(bundledManifest, id)!.legend?.unknown;

  it("is grey where nobody could see, and the map where the gap is an answer", () => {
    expect(unknown("vegetation-anomaly")).toEqual({ en: "No clear view", kri: expect.any(String) });
    expect(unknown("terrain-susceptibility")).toBeUndefined();
  });

  it("is not known, where water could not be seen or is known to be missing", () => {
    const { blank, note, unknown } = getLayer(bundledManifest, "water-seen")!.legend!;
    expect(unknown).toEqual({ en: "Not known", kri: expect.any(String) });
    expect(blank.en).toMatch(
      /^The satellites did not see the floods that we checked in towns, so towns and larger villages, as they were in 2019, are left blank/,
    );
    // Always in sight, so that a picture of the map has it as well.
    expect(note).toEqual({
      en: "“Never seen wet” does not mean it stays dry.",
      kri: expect.any(String),
    });
  });

  it("is not known either where radar saw no water, and that is always in sight", () => {
    const { blank, note, unknown } = getLayer(bundledManifest, "water-in-rains")!.legend!;
    expect(unknown).toEqual(getLayer(bundledManifest, "water-seen")!.legend!.unknown);
    expect(blank.en).toMatch(/^Only ground where radar saw water has a colour\. It misses /);
    // On the satellite pictures there are no lines, and so no "not known" to speak of.
    expect(note).toEqual({
      en: "No colour does not mean it stays dry.",
      kri: expect.any(String),
    });
  });

  it("is told in both languages with how high low ground goes", () => {
    const { blank } = getLayer(bundledManifest, "terrain-susceptibility")!.legend!;
    // Most of a pixel, and not all of it: narrow valleys are lost from afar.
    expect(blank.en).toMatch(/most of the ground is more than 25 m/);
    expect(blank.kri).toContain("25 m");
  });
});
