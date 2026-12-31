/**
 * Where the marks of the reported floods are on the map, and which of them a tap
 * is meant for. What they are is lib/floods.ts, what they look like lib/basemap.ts,
 * and MapView draws them.
 *
 * A mark says that floods were reported here, and nothing else. It has one size
 * and one colour, and no number: most floods are in no report, so more of them
 * at one place would only say where there are more reporters.
 */
import type { FloodPlace } from "./floods";
import { distanceKm, type Bounds, type Position } from "./geo";
import type { Place, PlaceKind } from "./places";

/** A mark, and the places that it stands for. */
export interface Mark {
  at: Position;
  /** How far below its point it is drawn, in pixels. Where a town has its name the
   *  mark is over it, or the one would hide the other. */
  down: number;
  /** The town whose name is to be under it. The background map does not name every
   *  town, and a name that it has gives way to the mark. */
  town?: string;
  /** The background map has that name elsewhere, and will show both of them once
   *  they are apart. */
  apart?: boolean;
  places: FloodPlace[];
}

/** The mark of a town, in place of those of its places. */
export interface TownMark extends Mark {
  town: string;
}

/** From this zoom on, every place has a mark of its own. */
export const OWN_MARKS = 10;
/** From this one, a tap on several marks means the nearest. Before it, the map
 *  goes closer, until they are apart. */
export const APART = 14;
/** And from this one, a mark is free of the name that its town has elsewhere. */
export const FREE_OF_THE_NAME = 11;
/** How close the map goes to a place that was chosen: less where we only know the
 *  road or the town. */
export const CLOSE = { place: 14.5, road: 14, town: 13 } as const;

/** From this zoom on, the background map has a town's name on the town, and no
 *  longer beside a dot. */
export const NAME_ON_TOWN = 8;
/** What leaves the name free, over it and under it. */
const OVER = -21;
const UNDER = 21;

/** Where OpenStreetMap, and with it the background map, has the name of Freetown.
 *  Our own list is from elsewhere, and has the city 4 km to the east. */
const FREETOWN: Position = [-13.2681, 8.4792];

/** What is this close to a town goes with it. */
const ONE_TOWN_KM = 12;
/** The larger one of two towns has the mark, and a village only where there is none. */
const SIZE: Partial<Record<PlaceKind, number>> = { city: 0, town: 1 };
/** And further than this from its name, a mark is somewhere else in the town. */
const ON_THE_NAME_KM = 1;

export function ownMarks(places: FloodPlace[], towns: Place[]): Mark[] {
  return places.map((p) => {
    const at: Position = [p.lng, p.lat];
    if (p.position !== "town") return { at, down: 0, places: [p] };
    const town = towns.find((t) => t.name === p.name);
    // Kailahun's is at the market, 2 km from its name.
    const apart = town && distanceKm(at, [town.lng, town.lat]) > ON_THE_NAME_KM;
    return { at, down: OVER, town: p.name, ...(apart && { apart }), places: [p] };
  });
}

/**
 * One mark to a town, for as long as the map shows much of the country. Freetown's
 * sixty would lie on top of each other there, and make it look like the one place
 * in the country that floods.
 */
export function townMarks(places: FloodPlace[], towns: Place[]): TownMark[] {
  const marks: TownMark[] = [];
  const inTowns = places.map((p) => {
    // "Rogbere Junction (Gbereh Junction)" is one place with two names.
    const [town] = (p.town ?? p.name).split(" (");
    const known = towns.find((t) => t.name === town);
    return { p, town, known, size: (known && SIZE[known.kind]) ?? 2 };
  });
  for (const { p, town, known } of inTowns.sort((a, b) => a.size - b.size)) {
    const { lng, lat } = known ?? p;
    const at: Position = town === "Freetown" ? FREETOWN : [lng, lat];
    const near = marks.find((m) => distanceKm(m.at, at) < ONE_TOWN_KM);
    if (near) near.places.push(p);
    // Over the name of Freetown there is the sea.
    else marks.push({ at, down: town === "Freetown" ? UNDER : OVER, town, places: [p] });
  }
  return marks;
}

/** As the map takes them, with what `about` has to say of each. */
export const asPoints = <M extends Mark>(
  marks: M[],
  about: (m: M) => GeoJSON.GeoJsonProperties,
): GeoJSON.FeatureCollection => ({
  type: "FeatureCollection",
  features: marks.map((m) => ({
    type: "Feature",
    properties: { off: [0, m.down], ...about(m) },
    geometry: { type: "Point", coordinates: m.at },
  })),
});

/** On the screen, in pixels from the map's upper left corner. */
export interface Point {
  x: number;
  y: number;
}
export interface Size {
  width: number;
  height: number;
}

/** The marks that a tap is on, or, when it is on none, those within `reach`. The
 *  nearest first. */
export function under<T extends Point>(tap: Point, marks: T[], reach: number): T[] {
  const far = (m: T) => Math.hypot(m.x - tap.x, m.y - tap.y);
  const some = (within: number) =>
    marks.filter((m) => far(m) <= within).sort((a, b) => far(a) - far(b));
  const on = some(8);
  return on.length ? on : some(reach);
}

/** What holds all of these places. */
export const around = (places: FloodPlace[]): Bounds => [
  Math.min(...places.map((p) => p.lng)),
  Math.min(...places.map((p) => p.lat)),
  Math.max(...places.map((p) => p.lng)),
  Math.max(...places.map((p) => p.lat)),
];

/** Left, top, right, bottom, in pixels. */
export type Box = [number, number, number, number];

/** What the mark of a chosen place takes up around its point. */
const MARK: Box = [-14, -14, 14, 14];
/** And with its name over it, which has this size. */
export const withName = ({ width, height }: Size): Box =>
  [-width / 2, -height - 20, width / 2, 14];

/** How far it is between two boxes. Less than nothing when one is on the other. */
const between = (a: Box, b: Box) =>
  Math.max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3]);

/** How far it is from what is `around` a point to the nearest edge of the map, or to
 *  the nearest thing that lies on the map. */
function room({ x, y }: Point, around: Box, { width, height }: Size, on: Box[]): number {
  const box: Box = [x + around[0], y + around[1], x + around[2], y + around[3]];
  const edge = Math.min(box[0], box[1], width - box[2], height - box[3]);
  return Math.min(edge, ...on.map((other) => between(box, other)));
}

/** Whether a mark at this point of the map can be seen whole: what it takes up with its
 *  name, or if that is not given, the mark alone. */
export const isClear = (at: Point, size: Size, on: Box[], whole = MARK) =>
  room(at, whole, size, on) >= 0;

/**
 * Where on the map to put a mark so that nothing that lies on the map is over it:
 * the card, the legend, the buttons. As near to `from` as there is room to all
 * sides. On a small screen there may not be, and then the mark comes before its
 * name, which is on the card too. `whole` is the two together.
 */
export function clearing(size: Size, on: Box[], whole: Box, from?: Point): Point {
  const { x, y } = from ?? { x: size.width / 2, y: size.height / 2 };
  let best = { x, y };
  let worth = [-Infinity, -Infinity, -Infinity];
  for (let y0 = 4; y0 < size.height; y0 += 8) {
    for (let x0 = 4; x0 < size.width; x0 += 8) {
      const at = { x: x0, y: y0 };
      const is = [
        Math.min(0, room(at, MARK, size, on)),
        Math.min(24, room(at, whole, size, on)),
        -Math.hypot(x0 - x, y0 - y),
      ];
      const differs = is.findIndex((v, i) => v !== worth[i]);
      if (differs >= 0 && is[differs] > worth[differs]) [best, worth] = [at, is];
    }
  }
  return best;
}

/**
 * The point of the map about which to make everything `times` as large, so that a
 * mark is still in sight afterwards: the middle, as on any map, or the nearest to it
 * that does it. A mark that has stepped aside for its card is near the edge of a small
 * map, and about the middle, one press of the plus button would take it off the map.
 */
export function zoomAbout(times: number, at: Point, size: Size, on: Box[], whole: Box): Point {
  const middle = { x: size.width / 2, y: size.height / 2 };
  const then = {
    x: middle.x + (at.x - middle.x) * times,
    y: middle.y + (at.y - middle.y) * times,
  };
  if (times === 1 || isClear(then, size, on, whole)) return middle;
  const to = clearing(size, on, whole, then);
  // What stays where it is while the mark goes from the one point to the other.
  return { x: (to.x - at.x * times) / (1 - times), y: (to.y - at.y * times) / (1 - times) };
}
