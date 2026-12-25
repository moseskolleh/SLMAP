/**
 * The contrast audit of the legend palettes, as a check rather than an
 * opinion. ROADMAP 2.6.
 *
 * The reader this is built for is on a cheap phone, often in sunlight, and
 * roughly one male reader in twelve has a red-green colour vision deficiency.
 * A ramp that is only distinguishable by hue is one some of them cannot read
 * at all — so every sequential ramp has to move in one direction through
 * lightness, which is the property that survives greyscale.
 */
import { describe, expect, it } from "vitest";
import { INK } from "@/lib/basemap";
import {
  LAYER_OPACITY,
  PALETTES,
  SEQUENTIAL,
  contrast,
  luminance,
  paletteFor,
  type PaletteId,
} from "@/lib/palettes";
import { bundledManifest } from "@/lib/manifest";

const ids = Object.keys(PALETTES) as PaletteId[];

describe("luminance", () => {
  it("matches the WCAG reference points", () => {
    expect(luminance("#000000")).toBeCloseTo(0, 5);
    expect(luminance("#ffffff")).toBeCloseTo(1, 5);
  });

  it("computes the canonical contrast ratios", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 1);
    expect(contrast("#ffffff", "#ffffff")).toBeCloseTo(1, 5);
  });
});

describe("every palette", () => {
  it.each(ids)("%s has well-formed stops, and one in the middle", (id) => {
    expect(PALETTES[id].length % 2).toBe(1);
    for (const stop of PALETTES[id]) expect(stop).toMatch(/^#[0-9a-f]{6}$/);
  });

  it.each(SEQUENTIAL)("%s spans enough range to be readable end to end", (id) => {
    // 3:1 is the WCAG minimum for non-text graphics. A sequential ramp whose
    // ends do not clear it is a ramp whose ends look the same.
    //
    // This rule does NOT apply to a diverging ramp: both of its arms are dark
    // by design, so its ends are close in lightness on purpose. That arm has
    // its own check below.
    const stops = PALETTES[id];
    expect(contrast(stops[0], stops[stops.length - 1])).toBeGreaterThanOrEqual(3);
  });

  it.each(ids)("%s has no two adjacent stops that read as one", (id) => {
    const stops = PALETTES[id];
    for (let i = 1; i < stops.length; i++) {
      expect(
        Math.abs(luminance(stops[i]) - luminance(stops[i - 1])),
        `${id}: stops ${i - 1} and ${i} are too close in lightness`,
      ).toBeGreaterThan(0.02);
    }
  });
});

describe("sequential palettes survive greyscale", () => {
  it.each(SEQUENTIAL)("%s moves in one direction through lightness", (id) => {
    const l = PALETTES[id].map(luminance);
    const rising = l.every((v, i) => i === 0 || v > l[i - 1]);
    const falling = l.every((v, i) => i === 0 || v < l[i - 1]);
    expect(rising || falling, `${id} lightness: ${l.map((v) => v.toFixed(3)).join(" ")}`).toBe(true);
  });
});

describe("on the map, where the land comes through", () => {
  const land = [INK.light.land, INK.dark.land];
  /** A colour as the map paints it over another. */
  const over = (colour: string, ground: string) => {
    const part = (hex: string, i: number) => parseInt(hex.slice(i, i + 2), 16);
    const mixed = [1, 3, 5].map((i) =>
      Math.round(LAYER_OPACITY * part(colour, i) + (1 - LAYER_OPACITY) * part(ground, i)),
    );
    return `#${mixed.map((c) => c.toString(16).padStart(2, "0")).join("")}`;
  };

  it.each(SEQUENTIAL)("%s still has two ends that can be told apart", (id) => {
    // `seasons` cannot have the 3:1 here that is asked of the colours by themselves. A dark
    // end that is far enough from the pale one on the light map is lost on the dark one, and
    // there "all nine seasons" would look like no colour.
    const least = id === "seasons" ? 2.4 : 3;
    for (const ground of land) {
      const ends = [PALETTES[id][0], PALETTES[id].at(-1)!].map((stop) => over(stop, ground));
      expect(contrast(ends[0], ends[1]), ground).toBeGreaterThan(least);
    }
  });

  it("has every end of seasons clear of the land, since both of them are water", () => {
    for (const ground of land) {
      for (const stop of [PALETTES.seasons[0], PALETTES.seasons.at(-1)!]) {
        expect(contrast(over(stop, ground), ground), `${stop} on ${ground}`).toBeGreaterThan(1.5);
      }
    }
  });
});

describe("the diverging palette", () => {
  it("is lightest in the middle, so neutral reads as neutral", () => {
    // BrBG. A diverging ramp whose midpoint is not the lightest point makes
    // "no anomaly" look like an extreme.
    const l = PALETTES.diverging.map(luminance);
    const mid = Math.floor(l.length / 2);
    expect(Math.max(...l)).toBe(l[mid]);
  });

  it("gives each arm enough range against the neutral midpoint", () => {
    const stops = PALETTES.diverging;
    const mid = stops[Math.floor(stops.length / 2)];
    expect(contrast(stops[0], mid)).toBeGreaterThanOrEqual(3);
    expect(contrast(stops[stops.length - 1], mid)).toBeGreaterThanOrEqual(3);
  });

  it("is still pale a third of the way out, where a difference says nothing yet", () => {
    // Of vegetation's 0.15 that is 0.05, about the doubt in what is usual. With
    // the five colours of this scheme that much was a clear green already, and
    // most of a map that showed next to nothing looked green.
    const stops = PALETTES.diverging;
    const mid = Math.floor(stops.length / 2);
    for (const step of [-1, 1]) {
      expect(mid / 3).toBe(1);
      expect(contrast(stops[mid + step], stops[mid])).toBeLessThan(1.25);
      expect(contrast(stops[mid + 2 * step], stops[mid])).toBeGreaterThan(1.7);
    }
  });

  it("cannot distinguish its two arms by lightness — a known limitation", () => {
    // Both arms are dark by design, so a greyscale screenshot makes a place
    // much greener than usual and one much browner look the same. That is so in every
    // diverging scheme, not a fault in this one. It is why the sign has to be
    // stated in the readout and the legend labels, never carried by colour
    // alone. This test exists so the constraint is written down somewhere that
    // fails if someone "fixes" the palette without fixing the labelling.
    const [low] = PALETTES.diverging;
    const high = PALETTES.diverging[PALETTES.diverging.length - 1];
    expect(Math.abs(luminance(low) - luminance(high))).toBeLessThan(0.1);
  });
});

describe("the manifest only asks for palettes that exist", () => {
  it.each(bundledManifest.layers.filter((l) => l.palette))("$id", (layer) => {
    expect(ids).toContain(layer.palette);
  });

  it("falls back to water for an unknown or missing palette", () => {
    expect(paletteFor(undefined)).toBe(PALETTES.water);
    expect(paletteFor("chartreuse")).toBe(PALETTES.water);
  });
});
