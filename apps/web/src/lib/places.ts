/**
 * The places the search box knows, and how the long tail of them travels.
 *
 * The data is data/places-osm.json and data/places-freetown.json, written by
 * pipeline/places/build_gazetteer.py. Two files because they carry two
 * licences: OpenStreetMap's is share-alike. They stay apart on their way here,
 * and are joined in the reader's browser.
 *
 * The page itself carries the 135 cities, towns and Freetown neighbourhoods.
 * The other 8,640 are villages and hamlets, 76 KB compressed, and are fetched
 * once, when someone starts a search.
 */
export const KINDS = ["city", "town", "neighbourhood", "village", "hamlet"] as const;
export type PlaceKind = (typeof KINDS)[number];

export interface Place {
  /** Goes in shared links as ?place=. A word for the places people know by
   *  name ("kroo-bay"), an OpenStreetMap id ("n2934144302") for the rest. */
  id: string;
  name: string;
  kind: PlaceKind;
  /** p-code of the district it is in. */
  district: string;
  lng: number;
  lat: number;
  /** Other names people search for it by. */
  also?: string[];
  /** Its position has no source; the interface says so. */
  approximate?: boolean;
}

/** How close to go when someone picks a place: a village fills the screen at a
 *  zoom that would lose a city. */
export const ZOOM: Record<PlaceKind, number> = {
  city: 12.5,
  town: 13,
  neighbourhood: 14.5,
  village: 14.5,
  hamlet: 15,
};

/**
 * The village file as it travels: a column per field, and each number as the
 * difference from the one before. 76 KB compressed, against 134 KB for a list
 * of rows. The reader this is for pays for data by the megabyte.
 */
export interface PackedPlaces {
  licence: string;
  attribution: string;
  /** Date of the OpenStreetMap data. */
  snapshot: string;
  /** p-codes; `district` holds one base-36 digit per place, an index into it. */
  districts: string[];
  district: string;
  /** One digit per place, an index into KINDS. */
  kind: string;
  /** Newline-separated. */
  names: string;
  /** Differences, in ten-thousandths of a degree. */
  lng: number[];
  lat: number[];
  /** Differences between OpenStreetMap ids. A string is an id that is not a
   *  node ("w43317204") and stands outside the sequence. */
  ids: (number | string)[];
}

export function packPlaces(
  places: Place[],
  source: Pick<PackedPlaces, "licence" | "attribution" | "snapshot">,
): PackedPlaces {
  // In id order the differences are small, which is what makes them compress.
  const number = (p: Place) => Number(p.id.slice(1));
  const sorted = [...places].sort((a, b) => number(a) - number(b));
  const districts = [...new Set(sorted.map((p) => p.district))].sort();
  if (districts.length > 36) throw new Error("more districts than one base-36 digit can index");

  const packed: PackedPlaces = {
    ...source,
    districts,
    district: sorted.map((p) => districts.indexOf(p.district).toString(36)).join(""),
    kind: sorted.map((p) => KINDS.indexOf(p.kind)).join(""),
    names: sorted.map((p) => p.name).join("\n"),
    lng: [],
    lat: [],
    ids: [],
  };
  let [x, y, n] = [0, 0, 0];
  for (const p of sorted) {
    const [px, py] = [Math.round(p.lng * 1e4), Math.round(p.lat * 1e4)];
    packed.lng.push(px - x);
    packed.lat.push(py - y);
    [x, y] = [px, py];
    if (p.id.startsWith("n")) {
      packed.ids.push(number(p) - n);
      n = number(p);
    } else {
      packed.ids.push(p.id);
    }
  }
  return packed;
}

export function unpackPlaces(packed: PackedPlaces): Place[] {
  let [x, y, n] = [0, 0, 0];
  return packed.names.split("\n").map((name, i) => {
    x += packed.lng[i];
    y += packed.lat[i];
    const id = packed.ids[i];
    if (typeof id === "number") n += id;
    return {
      id: typeof id === "number" ? `n${n}` : id,
      name,
      kind: KINDS[Number(packed.kind[i])],
      district: packed.districts[parseInt(packed.district[i], 36)],
      lng: x / 1e4,
      lat: y / 1e4,
    };
  });
}
