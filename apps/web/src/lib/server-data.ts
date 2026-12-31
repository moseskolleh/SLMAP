/**
 * Reads data/ at build time, for the pages and routes that are made of it.
 * Server only: it touches the file system, so importing it from a client
 * component fails the build, which is the right answer. The files are large
 * and the browser should get the part it needs.
 */
import fs from "node:fs";
import path from "node:path";

import type { FloodList, FloodPlace } from "./floods";
import { boundsOf, labelPoint, round4, type AreaGeometry, type Bounds } from "./geo";
import type { Place, PlaceKind } from "./places";
import type { Unit } from "./units";
import { ADMIN_LEVELS, type AdminLevelId } from "./url-state";

export const DATA_DIR = path.join(process.cwd(), "..", "..", "data");

const readJson = <T>(name: string): T =>
  JSON.parse(fs.readFileSync(path.join(DATA_DIR, name), "utf8")) as T;

export interface UnitFeature {
  type: "Feature";
  properties: { pcode: string; name: string; parent: string | null; level: AdminLevelId };
  geometry: AreaGeometry;
}

/** The committed outlines of one level, sorted by p-code. */
export function unitFeatures(level: AdminLevelId): UnitFeature[] {
  const gj = readJson<{ features: UnitFeature[] }>(`sle-${level}.geojson`);
  return [...gj.features].sort((a, b) => (a.properties.pcode < b.properties.pcode ? -1 : 1));
}

function toUnit({ properties: p, geometry }: UnitFeature): Unit {
  const [w, s, e, n] = boundsOf(geometry);
  const down = (v: number) => Math.floor(v * 1e4) / 1e4;
  const up = (v: number) => Math.ceil(v * 1e4) / 1e4;
  const bounds: Bounds = [down(w), down(s), up(e), up(n)];
  const at = labelPoint(geometry);
  return {
    pcode: p.pcode,
    name: p.name,
    level: p.level,
    parent: p.parent,
    bounds,
    at: [round4(at[0]), round4(at[1])],
  };
}

/** Every province, district and chiefdom in the committed boundary files. */
export const unitIndex = (): Unit[] =>
  ADMIN_LEVELS.flatMap((level) => unitFeatures(level).map(toUnit));

interface PlaceFile {
  source: string;
  url: string;
  sha256: string;
  snapshot?: string;
  licence: string;
  licence_url: string;
  attribution: string;
  changes: string;
  columns: string[];
  places: unknown[][];
}

export const placeFile = (name: "osm" | "freetown"): PlaceFile =>
  readJson<PlaceFile>(`places-${name}.json`);

function rowsOf(file: PlaceFile): Record<string, unknown>[] {
  return file.places.map((row) =>
    Object.fromEntries(row.map((value, i) => [file.columns[i], value])),
  );
}

function toPlace(r: Record<string, unknown>): Place {
  const also = (r.also as string[] | undefined) ?? [];
  return {
    id: (r.id as string | undefined) ?? (r.osm as string),
    name: r.name as string,
    kind: r.kind as PlaceKind,
    district: r.district as string,
    lng: r.lng as number,
    lat: r.lat as number,
    ...(also.length ? { also } : {}),
  };
}

/** Freetown and its neighbourhoods. CC BY-IGO. */
export const freetownPlaces = (): Place[] => rowsOf(placeFile("freetown")).map(toPlace);

/** Every settlement from OpenStreetMap. ODbL. */
export const osmPlaces = (): Place[] => rowsOf(placeFile("osm")).map(toPlace);

const SMALL: PlaceKind[] = ["village", "hamlet"];

/** What the page is built with: the places most people search for. `regent` is
 *  a village, and shared links have always been able to name it, so anything
 *  with a word for an id is here whatever its size. */
export const isCore = (p: Place): boolean => !SMALL.includes(p.kind) || !/^[nw]\d+$/.test(p.id);

export interface CorePlaces {
  osm: Place[];
  freetown: Place[];
}

/** Two lists, not one, for the reason given in places.ts. */
export const corePlaces = (): CorePlaces => ({
  osm: osmPlaces().filter(isCore),
  freetown: freetownPlaces(),
});

/** data/reported-floods.json, as it is. The browser gets less of it: see
 *  `floodList`. */
export interface FloodFile extends FloodList {
  title: string;
  note: string;
  /** The day the list was last gone through. */
  checked: string;
  licence: string;
  licence_url: string;
  attribution: string;
  places: (FloodPlace & {
    /** What its position is from: the object in OpenStreetMap, with `n` before the
     *  number of a node and `w` before that of a way. For one place it is the p-code
     *  of a section in OCHA's boundaries. */
    ref: string;
    /** For the reader, where the report or the position needs a word. */
    note?: string;
  })[];
  /** Places that reports name and that have no mark. `why` is there when it is
   *  not that we did not find the name on a map. */
  not_on_map: (Pick<FloodPlace, "name" | "town" | "floods"> & { why?: string })[];
}

export const floodFile = (): FloodFile => readJson<FloodFile>("reported-floods.json");

/** What the map needs of it. ODbL, and a list of its own for that reason. */
export function floodList(): FloodList {
  const { sources, places } = floodFile();
  return {
    // Only the reports that a mark links to.
    sources: Object.fromEntries(
      Object.entries(sources).filter(([id]) =>
        places.some((p) => p.floods.some((f) => f.sources.includes(id))),
      ),
    ),
    // Without where each position is from, which the download has.
    places: places.map(({ ref: _ref, note: _note, ...p }) => p),
  };
}
