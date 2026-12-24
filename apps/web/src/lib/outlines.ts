/**
 * Fetches the outlines of one administrative level and turns them back into
 * GeoJSON for the map. Each level is fetched once per visit.
 */
import type { FeatureCollection, MultiPolygon } from "geojson";
import { feature, merge } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";

import { withBase } from "./base-path";
import type { AdminLevelId } from "./url-state";

export type OutlineTopology = Topology<{ units: GeometryCollection<{ pcode: string; name: string }> }>;

export const decodeOutlines = (t: OutlineTopology): FeatureCollection => feature(t, t.objects.units);

/** All the units as one shape, without the lines between them. */
export const decodeCountry = (t: OutlineTopology): MultiPolygon =>
  merge(t, t.objects.units.geometries as Parameters<typeof merge>[1]);

const loading = new Map<AdminLevelId, Promise<OutlineTopology>>();

function load(level: AdminLevelId): Promise<OutlineTopology> {
  const known = loading.get(level);
  if (known) return known;

  const request = fetch(withBase(`/api/outlines/${level}.json`)).then(async (res) => {
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as OutlineTopology;
  });
  loading.set(level, request);
  // Remember an answer, never a failure, or "Try again" would replay it.
  request.catch(() => loading.delete(level));
  return request;
}

export const loadOutlines = (level: AdminLevelId): Promise<FeatureCollection> =>
  load(level).then(decodeOutlines);

/** The whole country. It is made of the districts, which nearly every visit has
 *  on the map already, and the service worker keeps for when there is no
 *  connection. */
export const loadCountry = (): Promise<MultiPolygon> => load("adm2").then(decodeCountry);
