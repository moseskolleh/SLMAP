/**
 * The manifest is the contract between pipeline/publish.py and this app.
 * ROADMAP 0.9, 0.10.
 *
 * Two things are tested here: that the committed manifest matches its schema,
 * and that a broken manifest degrades visibly instead of taking the build down
 * — which is what the old module-load `throw` did.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import {
  SCHEMA_VERSION,
  adminBlocked,
  basemapUrl,
  bundledManifest,
  cdnUrl,
  getLayer,
  manifestProblems,
  readyLayers,
  DEMO_BASEMAP,
  type Manifest,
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
    delete m.admin.blocker;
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

describe("a bad manifest degrades instead of throwing", () => {
  it("reports a schemaVersion mismatch as a problem, not an exception", () => {
    // This is the whole point of ROADMAP 0.10: the old code threw at module
    // load, which killed `next build` rather than one request.
    const m = clone();
    m.schemaVersion = 99;
    const problems = manifestProblems(m);
    expect(problems.join(" ")).toContain("schemaVersion 99");
  });

  it("reports boundaries of the wrong vintage", () => {
    // True of the committed manifest today — ROADMAP 1.1.
    expect(adminBlocked(bundledManifest)).toBe(true);
    expect(manifestProblems(bundledManifest).join(" ")).toMatch(/2017|administrative/i);
  });

  it("reports a count mismatch even when status says ok", () => {
    const m = clone();
    m.admin.status = "ok";
    delete m.admin.blocker;
    expect(adminBlocked(m)).toBe(true);
  });

  it("is quiet when nothing is wrong", () => {
    const m = clone();
    m.admin.status = "ok";
    delete m.admin.blocker;
    for (const l of m.admin.levels) l.count = l.expected;
    expect(manifestProblems(m)).toEqual([]);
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

  it("falls back to the Protomaps demo bucket while the cdn is a placeholder", () => {
    // ROADMAP 2.1: a whole-planet demo bucket with no availability guarantee.
    // Fine for a first boot; the map logs a warning; do not ship it.
    expect(basemapUrl(bundledManifest)).toBe(DEMO_BASEMAP);
  });

  it("uses the published basemap once the cdn is real", () => {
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

  it("reports no ready layers, because none has shipped", () => {
    expect(readyLayers(bundledManifest)).toEqual([]);
  });
});
