/**
 * The background map's style: what a reader can read on it, and what comes
 * before what. ROADMAP 2.1, 2.6.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import type { SymbolLayerSpecification } from "maplibre-gl";

import {
  BASEMAP,
  basemapStyle,
  COUNTRY_BORDER,
  GROUND,
  IMAGERY,
  INK,
  inkOn,
  LAST_OF_LAND,
  MAIN_TOWNS,
} from "@/lib/basemap";
import { bundledManifest, type Manifest } from "@/lib/manifest";
import { contrast } from "@/lib/palettes";

const withMap = (): Manifest => ({ ...bundledManifest, cdn: "https://data.slmap.org" });
const styles = (["light", "dark"] as const).map(
  (theme) => [theme, basemapStyle(withMap(), theme === "dark")] as const,
);

describe.each(["light", "dark"] as const)("the %s colours", (theme) => {
  const ink = INK[theme];
  const { homes, wetland, green, building, works, care, learning, sand } = GROUND[theme];

  it("can be read: every name against all that it can lie on", () => {
    const grounds = { land: ink.land, homes, wetland, green, building, works, care, learning, sand };
    for (const name of ["text", "area", "quiet"] as const) {
      for (const [what, colour] of Object.entries({ halo: ink.halo, ...grounds })) {
        expect(contrast(ink[name], colour), `${name} on ${what}`).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(contrast(ink.river, ink.water), "river on water").toBeGreaterThanOrEqual(4.5);
  });

  it("have marks of the reported floods that can be seen on any ground", () => {
    // Whatever is under it, a picture too, either the mark or the edge around it
    // stands out by the square root of this. The names beside the marks are
    // letters of the same colour with the same edge.
    for (const on of [ink, INK.pictures]) {
      expect(Math.sqrt(contrast(on.report, on.halo))).toBeGreaterThanOrEqual(3);
    }
    expect(contrast(ink.report, ink.land)).toBeGreaterThanOrEqual(4.5);
    // And they are not taken for the names of districts, or for what is chosen.
    const css = fs.readFileSync(path.join(__dirname, "..", "src", "app", "globals.css"), "utf8");
    const inCss = (name: string) =>
      [...css.matchAll(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, "g"))].map((m) => m[1]);
    // Light, dark, and on the pictures: the legend's marks and the chosen one's.
    expect(inCss("mark")).toEqual([INK.light.report, INK.dark.report, INK.pictures.report]);
    expect(inCss("mark-edge")).toEqual([INK.light.halo, INK.dark.halo, INK.pictures.halo]);
  });

  it("have the sea apart from the land", () => {
    // Far less than a letter needs, for an area this size. In the dark there
    // is not much more to be had.
    expect(contrast(ink.land, ink.water)).toBeGreaterThan(1.3);
  });

  it("are the page's too, where there is nothing to show, and in the legend", () => {
    const css = fs.readFileSync(path.join(__dirname, "..", "src", "app", "globals.css"), "utf8");
    const inCss = (name: string) =>
      [...css.matchAll(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, "g"))].map((m) => m[1]);
    expect(inCss("ground")[theme === "light" ? 0 : 1]).toBe(ink.ground);
    expect(inCss("land")[theme === "light" ? 0 : 1]).toBe(ink.land);
    expect(inCss("unknown")[theme === "light" ? 0 : 1]).toBe(GROUND[theme].unknown);
  });

  it("have lines that can be seen where a layer cannot say", () => {
    // By their lightness, as they are all that tells a gap from a usual month,
    // on a grey print and to a reader who is colour-blind too.
    const { unknown, homes } = GROUND[theme];
    expect(contrast(unknown, ink.land)).toBeGreaterThan(3);
    expect(contrast(unknown, homes)).toBeGreaterThan(2.8);
  });
});

describe.each(styles)("the %s style", (_, style) => {
  const ids = style.layers.map((l) => l.id);
  const symbols = style.layers.filter((l): l is SymbolLayerSpecification => l.type === "symbol");

  it("needs nothing but the tiles", () => {
    // No font server and no sheet of icons: see the top of lib/basemap.ts.
    expect(style.glyphs).toBeUndefined();
    expect(style.sprite).toBeUndefined();
    expect(Object.keys(style.sources)).toEqual([BASEMAP]);
  });

  it("has the water, the roads and the names after the last of the land", () => {
    // MapView puts the grey for "nobody can say" between the two.
    const end = ids.indexOf(LAST_OF_LAND) + 1;
    expect(ids.slice(0, end)).toEqual(["background", "earth", "reserves", "wetland", "homes", "grounds"]);
    expect(ids.slice(end)).toEqual(expect.arrayContaining(["water", "roads_highway", "towns"]));
  });

  it("gives the main towns their room first", () => {
    // MapLibre finds room for the last layer first.
    expect(ids.at(-1)).toBe(MAIN_TOWNS);
  });

  it("has every name over everything else", () => {
    const first = style.layers.findIndex((l) => l.type === "symbol");
    expect(style.layers.slice(first).map((l) => l.id)).toEqual(symbols.map((l) => l.id));
  });

  it("leaves the inner borders to the government's own", () => {
    expect(ids).not.toContain("boundaries");
    expect(ids).toContain(COUNTRY_BORDER);
  });

  it("does not colour in what volunteers mapped in one place and not in the next", () => {
    // Woods and fields: with a layer about vegetation on top, the gaps would
    // be taken for a finding.
    const said = JSON.stringify(style.layers);
    for (const kind of ["forest", "wood", "farmland", "orchard", "grassland", "scrub"]) {
      expect(said).not.toContain(`"${kind}"`);
    }
    expect(ids).not.toContain("landcover");
  });

  it("has a colour for everything it draws", () => {
    // A key that the package has and we do not pass on comes out as this.
    expect(JSON.stringify(style.layers)).not.toMatch(/undefined|null|NaN/);
  });

  it("gives OpenStreetMap its credit, with the link to the licence", () => {
    const source = style.sources[BASEMAP] as { attribution: string };
    expect(source.attribution).toContain('href="https://www.openstreetmap.org/copyright"');
    expect(source.attribution).toContain("OpenStreetMap contributors");
  });
});

describe("with no background map", () => {
  it("the style is one plain colour, and asks for nothing", () => {
    const { sources, layers } = basemapStyle(bundledManifest, false);
    expect(sources).toEqual({});
    expect(layers.map((l) => l.type)).toEqual(["background"]);
  });
});

describe("over the satellite pictures", () => {
  const hybrid = basemapStyle(withMap(), false, "hybrid");
  const satellite = basemapStyle(withMap(), false, "satellite");

  it("has the pictures under everything, and nothing that covers them", () => {
    for (const { layers } of [hybrid, satellite]) {
      expect(layers.map((l) => l.id).slice(0, 2)).toEqual(["background", IMAGERY]);
      expect(layers.slice(2).filter((l) => l.type !== "line" && l.type !== "symbol")).toEqual([]);
    }
  });

  it("draws the roads, the border and the names on them in one, and none in the other", () => {
    const ids = hybrid.layers.map((l) => l.id);
    expect(ids).toContain("roads_highway");
    expect(ids).toContain(COUNTRY_BORDER);
    expect(ids.at(-1)).toBe(MAIN_TOWNS);
    expect(satellite.layers).toHaveLength(2);
    expect(Object.keys(satellite.sources)).toEqual([IMAGERY]);
  });

  it("does without the map, when there is none", () => {
    const { sources, layers } = basemapStyle(bundledManifest, false, "hybrid");
    expect(Object.keys(sources)).toEqual([IMAGERY]);
    expect(layers).toHaveLength(2);
  });

  it("credits who made them, in the words they ask for", () => {
    const { attribution } = hybrid.sources[IMAGERY] as { attribution: string };
    expect(attribution.replace(/<[^>]+>/g, "")).toMatch(
      /^EOxCloudless https:\/\/cloudless\.eox\.at by EOX IT Services GmbH \(Contains modified Copernicus Sentinel data 20\d\d\)$/,
    );
    expect(attribution).toContain('href="https://cloudless.eox.at"');
  });

  it("writes in one set of colours, light on a dark edge, whatever the device is set to", () => {
    expect(inkOn(false, "hybrid")).toBe(inkOn(true, "satellite"));
    const ink = INK.pictures;
    for (const name of ["text", "area", "quiet", "river"] as const) {
      expect(contrast(ink[name], ink.halo), name).toBeGreaterThanOrEqual(12);
    }
  });
});
