/**
 * The background map's style. ROADMAP 2.1, 9.3.
 *
 * It needs nothing but the tiles. The Protomaps style normally fetches its
 * fonts and icons from protomaps.github.io, a second host that the map cannot
 * do without: when it is slow or blocked, every label is missing. Here the
 * style names no font server, so MapLibre draws the letters with the fonts
 * already on the device, and the two icons that matter are drawn below.
 */
import type maplibregl from "maplibre-gl";
import { layers as protomapsLayers, namedFlavor } from "@protomaps/basemaps";

import { basemapUrl, type Manifest } from "./manifest";

export const BASEMAP = "protomaps";

/** Colours for everything we draw on top, for a light and a dark background. */
export const INK = {
  light: {
    line: "#1f2937",
    accent: "#0369a1",
    /** The names of districts and the rest. */
    area: "#075985",
    text: "#374151",
    halo: "#ffffff",
    land: "#f6f5f1",
    /** Everywhere there is nothing to show. --ground in globals.css. */
    ground: "#d9dfe5",
  },
  dark: {
    line: "#cbd5e1",
    accent: "#38bdf8",
    area: "#7dd3fc",
    text: "#e2e8f0",
    halo: "#0d1117",
    land: "#1f2733",
    ground: "#2a3038",
  },
} as const;
export type Ink = (typeof INK)[keyof typeof INK];

export const basemapSource = (m: Manifest) => `pmtiles://${basemapUrl(m)}`;

export function basemapStyle(m: Manifest, dark: boolean): maplibregl.StyleSpecification {
  return {
    version: 8,
    sources: {
      [BASEMAP]: { type: "vector", url: basemapSource(m), attribution: m.basemap.attribution },
    },
    layers: protomapsLayers(
      BASEMAP,
      { ...namedFlavor(dark ? "dark" : "light"), background: (dark ? INK.dark : INK.light).ground },
      { lang: "en" },
    ) as maplibregl.LayerSpecification[],
  };
}

/** What the style asks for by name and we answer for: the dot beside a town
 *  and the ringed dot beside the capital. */
const DOTS: Record<string, { ring: boolean }> = {
  townspot: { ring: false },
  capital: { ring: true },
};

/**
 * Supplies an icon the style asked for and has no sheet to take it from. Any
 * other (road shields, one-way arrows) becomes an empty image: at this scale
 * they are decoration, and an unanswered request logs a warning per tile.
 */
export function addMissingIcon(map: maplibregl.Map, id: string, ink: Ink): void {
  if (map.hasImage(id)) return;
  const dot = DOTS[id];
  if (!dot) {
    map.addImage(id, { width: 1, height: 1, data: new Uint8Array(4) });
    return;
  }
  const ratio = 2;
  const size = 10 * ratio;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const g = canvas.getContext("2d");
  if (!g) return;
  const c = size / 2;
  g.fillStyle = ink.halo;
  g.strokeStyle = ink.text;
  g.lineWidth = 1.5 * ratio;
  g.beginPath();
  g.arc(c, c, 3 * ratio, 0, 2 * Math.PI);
  g.fill();
  g.stroke();
  if (dot.ring) {
    g.fillStyle = ink.text;
    g.beginPath();
    g.arc(c, c, 1.4 * ratio, 0, 2 * Math.PI);
    g.fill();
  }
  map.addImage(id, g.getImageData(0, 0, size, size), { pixelRatio: ratio });
}
