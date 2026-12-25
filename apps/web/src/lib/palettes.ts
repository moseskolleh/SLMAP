/**
 * The colour ramps the legend and the map paint with.
 *
 * Extracted from Legend.tsx so they can be checked rather than eyeballed
 * (ROADMAP 2.6). Two properties matter and both are machine-checkable:
 *
 *  - A **sequential** ramp must move in one direction through lightness. That
 *    is what makes it survive a greyscale screenshot, a cheap phone in
 *    sunlight, and the ~8% of male readers with a red-green colour vision
 *    deficiency. A ramp that is only distinguishable by hue is a ramp that
 *    some readers cannot read at all.
 *  - A **diverging** ramp must be lightest in the middle, so the neutral point
 *    reads as neutral rather than as an extreme.
 *
 * `water` is a light-to-dark blue, and so is `seasons`, which has no pale end: its
 * lowest value is water too; `terrain` runs dark green to white, low
 * ground dark; `diverging` is ColorBrewer BrBG, which is the standard choice
 * for a signed anomaly and is colour-blind safe by construction.
 */
import palettesJson from "../../../../data/palettes.json";

/**
 * The ramps live in data/palettes.json, not here. The pipeline reads the same
 * file to colour raster tiles (pipeline/palettes.py), so the legend and the
 * pixels under it cannot drift apart: there is one copy. Same import pattern
 * as manifest.ts uses for data/manifest.json.
 */
export type PaletteId = keyof typeof palettesJson.palettes;

export const PALETTES: Record<PaletteId, string[]> = palettesJson.palettes;

/** Ramps whose lightness must be monotonic. `diverging` is not one of them. */
export const SEQUENTIAL = palettesJson.sequential as PaletteId[];

/**
 * How stops are interpolated. The legend is a CSS linear-gradient over
 * unpositioned legacy-hex stops, which browsers interpolate per channel in
 * gamma-encoded sRGB; the pipeline implements exactly that and refuses any
 * other value here.
 */
export const INTERPOLATION = palettesJson.interpolation;

/** How much of a layer covers what is under it, on the map and in the legend. With pure
 *  colours in the legend and mixed ones on the map, a reader who goes by the colour would
 *  read four rainy seasons as one on the map, and one as three on the pictures. */
export const LAYER_OPACITY = 0.75;

/** Relative luminance, WCAG 2.x definition. 0 is black, 1 is white. */
export function luminance(hex: string): number {
  const n = hex.replace("#", "");
  const channel = (i: number) => {
    const v = parseInt(n.slice(i * 2, i * 2 + 2), 16) / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(0) + 0.7152 * channel(1) + 0.0722 * channel(2);
}

/** WCAG contrast ratio between two colours, 1:1 to 21:1. */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

export const paletteFor = (id: string | undefined): string[] =>
  PALETTES[(id ?? "water") as PaletteId] ?? PALETTES.water;
