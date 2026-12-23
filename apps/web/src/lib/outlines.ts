/**
 * Fetches the outlines of one administrative level and turns them back into
 * GeoJSON for the map. Each level is fetched once per visit.
 */
import type { FeatureCollection } from "geojson";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";

import { withBase } from "./base-path";
import type { AdminLevelId } from "./url-state";

export type OutlineTopology = Topology<{ units: GeometryCollection<{ pcode: string; name: string }> }>;

export const decodeOutlines = (t: OutlineTopology): FeatureCollection => feature(t, t.objects.units);

const loading = new Map<AdminLevelId, Promise<FeatureCollection>>();

export function loadOutlines(level: AdminLevelId): Promise<FeatureCollection> {
  const known = loading.get(level);
  if (known) return known;

  const request = fetch(withBase(`/api/outlines/${level}.json`)).then(async (res) => {
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return decodeOutlines((await res.json()) as OutlineTopology);
  });
  loading.set(level, request);
  // Remember an answer, never a failure, or "Try again" would replay it.
  request.catch(() => loading.delete(level));
  return request;
}
