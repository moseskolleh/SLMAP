/**
 * Just enough geometry for the interface: how big an area is, where to put its
 * name, how far one place is from another. Plain functions over GeoJSON
 * coordinates, so they run at build time, in a test and in the browser.
 */

/** Longitude, latitude, in degrees. GeoJSON's order, not a reader's. */
export type Position = [number, number];
/** West, south, east, north. */
export type Bounds = [number, number, number, number];

type Ring = Position[];
export type AreaGeometry =
  | { type: "Polygon"; coordinates: Ring[] }
  | { type: "MultiPolygon"; coordinates: Ring[][] };

export const polygonsOf = (g: AreaGeometry): Ring[][] =>
  g.type === "Polygon" ? [g.coordinates] : g.coordinates;

export function boundsOf(g: AreaGeometry): Bounds {
  const b: Bounds = [Infinity, Infinity, -Infinity, -Infinity];
  for (const [outer] of polygonsOf(g)) {
    for (const [x, y] of outer) {
      if (x < b[0]) b[0] = x;
      if (y < b[1]) b[1] = y;
      if (x > b[2]) b[2] = x;
      if (y > b[3]) b[3] = y;
    }
  }
  return b;
}

/** The smallest bounds that hold all of these. */
export function unionOf(all: Bounds[]): Bounds {
  return [
    Math.min(...all.map((b) => b[0])),
    Math.min(...all.map((b) => b[1])),
    Math.max(...all.map((b) => b[2])),
    Math.max(...all.map((b) => b[3])),
  ];
}

export const inBounds = ([x, y]: Position, b: Bounds): boolean =>
  x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3];

/** WGS 84. */
const A_KM = 6378.137;
const E2 = 0.00669437999014;
const E = Math.sqrt(E2);

/** Projects a latitude so that equal areas on the ellipsoid stay equal. */
function authalic(latDeg: number): number {
  const s = Math.sin((latDeg * Math.PI) / 180);
  return (1 - E2) * (s / (1 - E2 * s * s) - Math.log((1 - E * s) / (1 + E * s)) / (2 * E));
}

function ringAreaKm2(ring: Ring): number {
  let sum = 0;
  for (let i = 1; i < ring.length; i++) {
    const [x0, y0] = ring[i - 1];
    const [x1, y1] = ring[i];
    sum += (((x1 - x0) * Math.PI) / 180) * (authalic(y0) + authalic(y1));
  }
  return Math.abs(sum * A_KM * A_KM) / 4;
}

/** Area on the WGS 84 ellipsoid, holes taken out. */
export function areaKm2(g: AreaGeometry): number {
  return polygonsOf(g)
    .map(([outer, ...holes]) =>
      holes.reduce((a, hole) => a - ringAreaKm2(hole), ringAreaKm2(outer)),
    )
    .reduce((a, b) => a + b, 0);
}

/**
 * Where to write the area's name: the centroid of its largest polygon, or,
 * where that falls outside a curved shape, the middle of the widest stretch
 * level with it. The same rule as `representative_point` in
 * pipeline/places/geometry.py.
 */
export function labelPoint(g: AreaGeometry): Position {
  const signed = (r: Ring) => {
    let a = 0;
    for (let i = 1; i < r.length; i++) a += r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1];
    return a / 2;
  };
  const rings = polygonsOf(g).reduce((best, p) =>
    Math.abs(signed(p[0])) > Math.abs(signed(best[0])) ? p : best,
  );
  const outer = rings[0];
  let cx = 0;
  let cy = 0;
  for (let i = 1; i < outer.length; i++) {
    const [x0, y0] = outer[i - 1];
    const [x1, y1] = outer[i];
    const cross = x0 * y1 - x1 * y0;
    cx += (x0 + x1) * cross;
    cy += (y0 + y1) * cross;
  }
  const area = signed(outer);
  cx /= 6 * area;
  cy /= 6 * area;

  const xs: number[] = [];
  for (const ring of rings) {
    for (let i = 1; i < ring.length; i++) {
      const [x0, y0] = ring[i - 1];
      const [x1, y1] = ring[i];
      if (y0 > cy !== y1 > cy) xs.push(x0 + ((cy - y0) * (x1 - x0)) / (y1 - y0));
    }
  }
  xs.sort((a, b) => a - b);
  let widest: Position = [cx, cx];
  for (let i = 0; i + 1 < xs.length; i += 2) {
    if (xs[i] <= cx && cx <= xs[i + 1]) return [cx, cy];
    if (xs[i + 1] - xs[i] > widest[1] - widest[0]) widest = [xs[i], xs[i + 1]];
  }
  return [(widest[0] + widest[1]) / 2, cy];
}

/** Close enough for "12 km from Moyamba": Sierra Leone is three degrees wide. */
export function distanceKm(a: Position, b: Position): number {
  const midLat = (((a[1] + b[1]) / 2) * Math.PI) / 180;
  return Math.hypot((a[0] - b[0]) * 111.32 * Math.cos(midLat), (a[1] - b[1]) * 110.6);
}

/** To about 11 metres, which is what a map of a country needs. */
export const round4 = (n: number): number => Math.round(n * 1e4) / 1e4;
