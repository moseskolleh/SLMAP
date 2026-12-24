/**
 * The contract. `pipeline/publish.py` writes it, this reads it, and neither
 * side knows anything else about the other. Adding a layer means adding a
 * manifest entry — no component changes.
 *
 * `data/manifest.schema.json` is the authoritative definition of the shape.
 * CI validates against it (ROADMAP 0.3); `manifest-validate.ts` validates a
 * manifest fetched at runtime against the same file, so there is one schema
 * and no chance of the two drifting apart.
 *
 * This module is imported by client components, so it stays dependency-free
 * and, crucially, it does NOT throw. An earlier version threw on a
 * schemaVersion mismatch at module load, which meant a bad manifest crashed
 * the *build* rather than a request. Refusing bad data is right; that blast
 * radius was wrong. Problems are now returned as data, the app degrades to a
 * visible banner, and the hard failure happens in CI where it is legible.
 * ROADMAP 0.10.
 */
import manifestJson from "../../../../data/manifest.json";

export const SCHEMA_VERSION = 1;

export type Lang = "en" | "kri";
export type Localised = Record<Lang, string>;

/** A file behind a layer that a reader can download (ROADMAP 7.4). Written
 *  by publish.py only beside the tiles in `url` it was published with, and
 *  carrying its licence and citation in its own metadata. The data page lists
 *  them once the layer is ready. */
export interface LayerDownload {
  /** Resolved against `cdn` with `cdnUrl`, like the layer's url. */
  url: string;
  format: "COG" | "GeoJSON" | "CSV";
  bytes: number;
  /** Of the whole file, lower-case hex. */
  sha256: string;
  licence: string;
}

export interface Layer {
  id: string;
  title: Localised;
  blurb: Localised;
  kind: "raster" | "vector";
  url: string | null;
  sourceLayer?: string;
  /** The admin level a per-unit layer's numbers are keyed on. */
  adminLevel?: string;
  methods: string;
  unit: string;
  domain?: [number, number];
  palette?: string;
  /** The legend in words: what each end of the ramp means, and what it means
   *  where the layer has no colour. `middle` is there when the ramp has two
   *  arms, for the pale colour between them. `unknown` is there when no colour
   *  is "nobody can say": a few words for the lines that the map then has in
   *  the gaps. `note` is one sentence against a likely mistake, and is not folded
   *  away, so that a picture of the map has it too. */
  legend?: {
    low: Localised;
    middle?: Localised;
    high: Localised;
    blank: Localised;
    unknown?: Localised;
    note?: Localised;
  };
  /** The month, the year or the years the layer shows: "2026-11", "2021" or
   *  "2010-2014". Not the day it was made, which is `updated`. */
  period?: string;
  updated: string | null;
  /** `pending` layers are marked as not built yet, with a live methods link.
   *  The site is honest about what isn't built instead of hiding it. */
  status: "ready" | "pending" | "retired";
  citation: string | null;
  /** False when what it is made from may not be used commercially. */
  commercialUse?: false;
  downloads?: LayerDownload[];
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
  /** Per level, because a boundary set can be current at one level and not
   *  another: COD-AB's districts are the 2017 structure, its chiefdoms are not. */
  status?: "ok" | "blocked";
  /** Why this level is blocked, in prose a reader can act on. */
  blocker?: string;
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

/** Where a resolved manifest came from. Surfaced in the UI so nobody has to
 *  guess whether they are looking at live data or the committed fallback. */
export type ManifestSource = "cdn" | "bundled";

export interface ResolvedManifest {
  manifest: Manifest;
  source: ManifestSource;
  /** Empty when everything is fine. Non-empty renders a banner. */
  problems: string[];
}

/** The copy committed to the repo. Always present, so a fresh clone with no
 *  cloud account still renders, and a CDN outage degrades instead of blanking. */
export const bundledManifest = manifestJson as unknown as Manifest;

/**
 * Which of two manifests to go by: the one in use, or the one that was fetched.
 *
 * The page comes with the manifest of its own build. What /api/manifest answers
 * can be from an earlier one: out of the browser's cache, or from a service
 * worker that hands out what it saved at the last visit. The files of the layers
 * keep their names from one build to the next, so an older manifest puts the
 * name of an old month over the tiles of a new one. It is therefore refused, and
 * so is one with no date against one with a date: that is from before there were
 * any layers. With no date on the one in use, there is nothing to go by.
 *
 * When the two are the same, this is the one in use, the object itself. The map
 * takes any other to be news, and draws its layers again.
 */
export function newerOf(inUse: ResolvedManifest, fetched: ResolvedManifest): ResolvedManifest {
  const [mine, theirs] = [inUse.manifest.generated, fetched.manifest.generated];
  if (mine && !(theirs && Date.parse(theirs) >= Date.parse(mine))) return inUse;
  return JSON.stringify(fetched) === JSON.stringify(inUse) ? inUse : fetched;
}

/**
 * The checks the *interface* needs in order to render safely. Deliberately
 * narrow: this is not a schema validator, it is the list of conditions under
 * which the UI must warn the reader rather than quietly draw something wrong.
 * The exhaustive structural check lives in `manifest-validate.ts` against
 * `data/manifest.schema.json`.
 */
export function manifestProblems(m: Manifest): string[] {
  const problems: string[] = [];

  if (m.schemaVersion !== SCHEMA_VERSION) {
    problems.push(
      `Manifest schemaVersion ${m.schemaVersion} is not the ${SCHEMA_VERSION} this app understands. ` +
        `Layers may be missing or drawn wrongly. Update apps/web or regenerate the manifest.`,
    );
  }

  if (adminBlocked(m)) {
    problems.push(m.admin.blocker ?? DEFAULT_ADMIN_BLOCKER);
  }

  for (const l of m.layers) {
    if (l.status === "ready" && !l.url) {
      problems.push(`Layer "${l.id}" is marked ready but has no URL, so it cannot be drawn.`);
    }
  }

  // getLayer takes the first entry with an id, so the Legend draws that
  // entry's palette and domain whichever entry the tiles were rendered for.
  // publish.py refuses such a manifest; one edited by hand still gets here.
  const ids = m.layers.map((l) => l.id);
  for (const id of new Set(ids.filter((id, i) => ids.indexOf(id) !== i))) {
    problems.push(
      `Layer "${id}" is listed more than once in the manifest. Which entry its tiles ` +
        `belong to cannot be known, so its legend may not describe what is on the map.`,
    );
  }

  return problems;
}

/** Resolve a manifest-relative path against the CDN. */
export function cdnUrl(m: Manifest, path: string | null): string | null {
  if (!path) return null;
  if (path.startsWith("http")) return path;
  const base = process.env.NEXT_PUBLIC_CDN_BASE ?? m.cdn;
  return `${base.replace(/\/$/, "")}/${path.replace(/^\//, "")}`;
}

/**
 * Where the background map is, or null when there is none.
 *
 * `npm run basemap` cuts one out of the world's and puts it in public/, and a
 * build that finds it there names it here: see next.config.mjs. A build that
 * does not takes the published one, once the manifest names a real bucket.
 * Failing both, the app draws the country, its districts and its towns by
 * itself. It used to turn to a demo file of Protomaps, and the day that was
 * taken down the whole map went grey. ROADMAP 2.1.
 */
export function basemapUrl(m: Manifest): string | null {
  const configured = process.env.NEXT_PUBLIC_BASEMAP_URL;
  if (configured) return configured;
  const published = cdnUrl(m, m.basemap.url);
  return published?.startsWith("https://data.example.org") ? null : published;
}

/**
 * True when the boundary set as a whole cannot be trusted: the manifest says
 * so, or some level is the wrong vintage and nothing declares it. The second
 * case is a data error, not a known gap, so it blocks everything — the reader
 * is warned everywhere rather than shown a number in the wrong place.
 */
export const adminBlocked = (m: Manifest) =>
  m.admin.status === "blocked" ||
  m.admin.levels.some((l) => l.count !== l.expected && l.status !== "blocked");

/**
 * True when no figure may be reported against this level. A blocked level may
 * still be drawn, for orientation, with a warning. An unknown level is blocked:
 * there is nothing to join to. So is an id that appears more than once — which
 * entry is meant cannot be known, so fail closed. The same rule as
 * `level_blocked` in pipeline/publish.py.
 */
export function levelBlocked(m: Manifest, id: string): boolean {
  const ls = m.admin.levels.filter((x) => x.id === id);
  return (
    ls.length !== 1 ||
    adminBlocked(m) ||
    ls.some((l) => l.status === "blocked" || l.count !== l.expected)
  );
}

export const DEFAULT_ADMIN_BLOCKER =
  "The administrative boundary file does not match Sierra Leone's current structure. " +
  "No per-unit statistic on this map can be trusted.";

/** Why `levelBlocked` says what it does, for the reader. Never empty while
 *  `levelBlocked` is true. */
export function levelBlocker(m: Manifest, id: string): string | undefined {
  if (!levelBlocked(m, id)) return undefined;
  const ls = m.admin.levels.filter((x) => x.id === id);
  if (ls.length === 0) {
    return `There is no boundary level "${id}" in the manifest, so there is nothing to join a figure to.`;
  }
  if (ls.length > 1) {
    return `The manifest lists boundary level "${id}" more than once, so which one is meant cannot be known.`;
  }
  return ls[0].blocker ?? m.admin.blocker ?? DEFAULT_ADMIN_BLOCKER;
}

export const readyLayers = (m: Manifest) => m.layers.filter((l) => l.status === "ready");
export const getLayer = (m: Manifest, id: string) => m.layers.find((l) => l.id === id);
