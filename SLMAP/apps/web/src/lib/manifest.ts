/**
 * The contract. `pipeline/publish.py` writes it, this reads it, and neither side
 * knows anything else about the other. Adding a layer means adding a manifest
 * entry — no component changes.
 */
import manifestJson from "../../../../data/manifest.json";

export const SCHEMA_VERSION = 1;

export type Lang = "en" | "kri";
export type Localised = Record<Lang, string>;

export interface Layer {
  id: string;
  title: Localised;
  blurb: Localised;
  kind: "raster" | "vector";
  url: string | null;
  sourceLayer?: string;
  methods: string;
  unit: string;
  domain?: [number, number];
  palette?: string;
  updated: string | null;
  /** `pending` layers render greyed out with a live methods link. The site is
   *  honest about what isn't built instead of hiding it. */
  status: "ready" | "pending" | "retired";
  citation: string | null;
}

export interface AdminLevel {
  id: string;
  label: string;
  sourceLayer: string;
  /** What the current boundary file actually contains. */
  count: number;
  /** What Sierra Leone actually has, post-2017. If these differ, the boundary
   *  file is the wrong vintage — see docs/methods/admin-boundaries.md */
  expected: number;
}

export interface Manifest {
  schemaVersion: number;
  generated: string | null;
  cdn: string;
  basemap: {
    url: string;
    attribution: string;
    bounds: [number, number, number, number];
    center: [number, number];
    minzoom: number;
    maxzoom: number;
  };
  admin: {
    url: string;
    levels: AdminLevel[];
    source: string;
    licence: string;
    vintage?: string;
    blocker?: string;
    status?: "ok" | "blocked";
  };
  layers: Layer[];
  stats: { url: string | null };
}

const raw = manifestJson as unknown as Manifest;

if (raw.schemaVersion !== SCHEMA_VERSION) {
  // Refuse an unknown version rather than rendering something wrong.
  throw new Error(
    `manifest schemaVersion ${raw.schemaVersion} != expected ${SCHEMA_VERSION}. ` +
      `Update apps/web or regenerate the manifest.`,
  );
}

export const manifest = raw;

const CDN = process.env.NEXT_PUBLIC_CDN_BASE ?? raw.cdn;

/** Resolve a manifest-relative path against the CDN. */
export function cdnUrl(path: string | null): string | null {
  if (!path) return null;
  if (path.startsWith("http")) return path;
  return `${CDN.replace(/\/$/, "")}/${path.replace(/^\//, "")}`;
}

/**
 * Basemap source. Falls back to the Protomaps public demo bucket so a fresh
 * clone shows a live map of Sierra Leone with no cloud account configured.
 */
export function basemapUrl(): string {
  return (
    process.env.NEXT_PUBLIC_BASEMAP_URL ??
    "https://demo-bucket.protomaps.com/v4.pmtiles"
  );
}

/** True when the boundary file's vintage doesn't match the current structure.
 *  Every per-unit statistic is unsafe to publish while this is true. */
export const adminBlocked = () =>
  manifest.admin.status === "blocked" ||
  manifest.admin.levels.some((l) => l.count !== l.expected);

export const readyLayers = () => manifest.layers.filter((l) => l.status === "ready");
export const getLayer = (id: string) => manifest.layers.find((l) => l.id === id);
