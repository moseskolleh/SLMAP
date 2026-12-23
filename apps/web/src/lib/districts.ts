/**
 * What can be said about each district from the files in data/: where it is,
 * how big, what it borders and which towns are in it. Server only.
 *
 * No population. The official tables still count the fourteen districts there
 * were before 2017, under codes that look like these: "A second trap" in
 * docs/methods/admin-boundaries.md.
 */
import type { FeatureCollection } from "geojson";
import { neighbors } from "topojson-client";
import { topology } from "topojson-server";
import type { GeometryCollection } from "topojson-specification";

import { areaKm2 } from "./geo";
import type { Place, PlaceKind } from "./places";
import { freetownPlaces, osmPlaces, unitFeatures, unitIndex } from "./server-data";
import type { Unit } from "./units";

export interface District {
  unit: Unit;
  province: Unit;
  areaKm2: number;
  /** The districts it shares a border with. */
  neighbours: Unit[];
  /** Cities first, then towns, then the neighbourhoods of Freetown. */
  places: Place[];
  /** How many of each kind are on the map, the ones in `places` included. */
  count: Record<PlaceKind, number>;
}

const SIZE: PlaceKind[] = ["city", "town", "neighbourhood", "village", "hamlet"];

let known: District[] | undefined;

/** All sixteen, by p-code. */
export function districts(): District[] {
  if (known) return known;

  const units = new Map(unitIndex().map((u) => [u.pcode, u]));
  const features = unitFeatures("adm2");
  const collection: FeatureCollection = {
    type: "FeatureCollection",
    features: features.map((f) => ({ type: "Feature", properties: null, geometry: f.geometry })),
  };
  const shapes = topology({ collection }).objects.collection as GeometryCollection;
  const beside = neighbors(shapes.geometries);
  const places = [...osmPlaces(), ...freetownPlaces()];

  known = features.map((f, i) => {
    const unit = units.get(f.properties.pcode)!;
    const here = places.filter((p) => p.district === unit.pcode);
    const count = Object.fromEntries(
      SIZE.map((kind) => [kind, here.filter((p) => p.kind === kind).length]),
    ) as Record<PlaceKind, number>;
    return {
      unit,
      province: units.get(unit.parent!)!,
      areaKm2: Math.round(areaKm2(f.geometry)),
      neighbours: beside[i]
        .map((j) => units.get(features[j].properties.pcode)!)
        .sort((a, b) => a.name.localeCompare(b.name)),
      places: here
        .filter((p) => p.kind !== "village" && p.kind !== "hamlet")
        .sort((a, b) => SIZE.indexOf(a.kind) - SIZE.indexOf(b.kind) || a.name.localeCompare(b.name)),
      count,
    };
  });
  return known;
}

/** "Bo, Kenema and Pujehun". */
export const listed = (names: string[]): string =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

export const thousands = (n: number): string => n.toLocaleString("en-GB");
