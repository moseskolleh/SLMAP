/**
 * The districts as a small drawing, for the pages that show where one is and
 * for the picture a shared link unfurls into. Server only, like the boundary
 * files it reads.
 *
 * The committed outlines are 865 KB, drawn for zooming in on. At the size of
 * a postcard a few hundred points say the same thing, so the lines are thinned
 * first: whole shared borders at a time, or two neighbours would each lose
 * different points and a gap would open between them.
 */
import { feature } from "topojson-client";
import { topology } from "topojson-server";
import type { FeatureCollection } from "geojson";
import type { GeometryCollection, Topology } from "topojson-specification";

import { boundsOf, polygonsOf, unionOf, type AreaGeometry, type Position } from "./geo";
import { unitFeatures } from "./server-data";

export interface Locator {
  width: number;
  height: number;
  districts: { pcode: string; name: string; path: string }[];
  /** Where a longitude and latitude fall on the drawing. */
  at: (p: Position) => Position;
}

const WIDTH = 1000;
/** How far a line may move, in units of the drawing. Under half a pixel at
 *  the sizes it is shown. */
const SLACK = 1.6;

/** Douglas-Peucker: keeps the ends, and any point the rest would miss. */
export function thin(line: Position[], slack: number): Position[] {
  if (line.length < 3) return line;
  const [[ax, ay], [bx, by]] = [line[0], line[line.length - 1]];
  const length = Math.hypot(bx - ax, by - ay);
  let farthest = 0;
  let at = 0;
  for (let i = 1; i < line.length - 1; i++) {
    const [x, y] = line[i];
    const off = length
      ? Math.abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / length
      : Math.hypot(x - ax, y - ay); // a ring starts where it ends
    if (off > farthest) [farthest, at] = [off, i];
  }
  if (farthest <= slack) return [line[0], line[line.length - 1]];
  return [...thin(line.slice(0, at + 1), slack).slice(0, -1), ...thin(line.slice(at), slack)];
}

const drawn = new Map<number, Locator>();

/** `slack` is higher for something the size of an icon, where the detail of a
 *  coastline is only weight. */
export function locator(slack = SLACK): Locator {
  const before = drawn.get(slack);
  if (before) return before;

  const source = unitFeatures("adm2");
  const [w, s, e, n] = unionOf(source.map((f) => boundsOf(f.geometry)));
  // A degree of longitude is shorter than one of latitude, by this much here.
  const squeeze = Math.cos((((s + n) / 2) * Math.PI) / 180);
  const scale = WIDTH / ((e - w) * squeeze);
  const at = ([x, y]: Position): Position => [
    Math.round((x - w) * squeeze * scale),
    Math.round((n - y) * scale),
  ];

  const units: FeatureCollection = {
    type: "FeatureCollection",
    features: source.map((f) => ({
      type: "Feature",
      properties: f.properties,
      geometry: f.geometry,
    })),
  };
  const topo = topology({ units }, 1e5) as Topology<{
    units: GeometryCollection<{ pcode: string; name: string }>;
  }>;
  const { scale: k, translate: t } = topo.transform!;
  topo.arcs = topo.arcs.map((arc) => {
    // Each point is stored as the step from the last; add them up.
    let [x, y] = [0, 0];
    const line = arc.map(([dx, dy]): Position => {
      x += dx;
      y += dy;
      return at([x * k[0] + t[0], y * k[1] + t[1]]);
    });
    return thin(line, slack);
  });
  delete topo.transform;

  const path = (g: AreaGeometry) =>
    polygonsOf(g)
      .flat()
      // An islet thinned down to nothing has nothing to draw.
      .filter((ring) => new Set(ring.map(String)).size > 2)
      .map((ring) => {
        const steps = ring.slice(1, -1).map(([x, y], i) => `${x - ring[i][0]} ${y - ring[i][1]}`);
        return `M${ring[0].join(" ")}l${steps.join(" ")}z`;
      })
      .join("");

  const drawing: Locator = {
    width: WIDTH,
    height: Math.ceil((n - s) * scale),
    districts: feature(topo, topo.objects.units).features.map((f) => ({
      pcode: f.properties.pcode,
      name: f.properties.name,
      path: path(f.geometry as AreaGeometry),
    })),
    at,
  };
  drawn.set(slack, drawing);
  return drawing;
}
