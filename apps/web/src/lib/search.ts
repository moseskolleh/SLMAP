/**
 * Finding a place by typing part of its name. ROADMAP 2.5.
 *
 * Names here have no single spelling. The boundary file says Sussans Bay, the
 * sign says Susan's Bay, and a message says susans bay; Kroo Bay arrives as
 * "Krobay". So a name is compared with its case, accents, punctuation and
 * spaces taken out, and when nothing matches, names one or two letters away
 * are offered instead of an empty list.
 *
 * Districts and provinces are in the index beside the places, by name, by the
 * way people say it ("Kailahun District") and by p-code. Chiefdoms are not:
 * the only chiefdom outlines there are predate 2017, and search should not
 * send someone to a chiefdom that has since been divided. See
 * docs/methods/admin-boundaries.md.
 *
 * And the places of the reported floods, where those lists do not have them:
 * a road, a bridge, a bay with a name of its own. What is found is the reports.
 */
import type { FloodPlace } from "./floods";
import { distanceKm } from "./geo";
import type { Place, PlaceKind } from "./places";
import { fullName, type Unit } from "./units";

export type Hit =
  | { type: "place"; place: Place }
  | { type: "unit"; unit: Unit }
  | { type: "flood"; flood: FloodPlace };

export interface Results {
  hits: Hit[];
  /** How many more match than are listed. */
  more: number;
  /** Nothing has this name; these are the ones spelled most like it. */
  similarOnly: boolean;
}

/** A name with everything that varies between spellings of it taken out. */
export function normalise(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/ɛ/g, "e")
    .replace(/ɔ/g, "o")
    .replace(/ŋ/g, "ng")
    .replace(/['’‘ʼ`]/g, "")
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

interface Entry {
  hit: Hit;
  /** Every name it answers to, normalised. */
  names: string[];
  /** The same without spaces, so "krobay" and "kroo bay" can meet. */
  squashed: string[];
  /** Which of two equally good matches goes first. Smaller is sooner. */
  weight: number;
  /** Words for where it is, so "nyandehun moyamba" narrows sixteen to one
   *  district's worth. */
  where: string[];
  /** p-codes of the units it is in. */
  within: string[];
}

const PLACE_WEIGHT: Record<PlaceKind, number> = {
  city: 0,
  town: 1,
  neighbourhood: 4,
  village: 5,
  hamlet: 6,
};
const UNIT_WEIGHT = { adm2: 2, adm1: 3, adm3: 7 } as const;
/** And no more for a village that has reports: Tombo goes before Tombo Park. */
const FLOOD_WEIGHT = PLACE_WEIGHT.neighbourhood;

const unique = (xs: string[]) => [...new Set(xs)];

function entry(hit: Hit, names: string[], weight: number, areas: Unit[], extra = ""): Entry {
  const normal = unique(names.map(normalise)).filter(Boolean);
  return {
    hit,
    names: normal,
    squashed: unique(normal.map((n) => n.replace(/ /g, ""))),
    weight,
    where: unique(normalise(`${areas.map(fullName).join(" ")} ${extra}`).split(" ")),
    within: areas.map((u) => u.pcode),
  };
}

/** How good a match is; smaller is better. `null` is no match. */
function tier(e: Entry, q: string, squashed: string, words: string[], named: Set<string>) {
  // Villages wait behind the places most people mean: six hamlets are called
  // Bo, and listing them before Bo Waterside would hide it.
  const large = e.weight <= PLACE_WEIGHT.neighbourhood;
  const exact = e.squashed.includes(squashed);
  // Juba is also called Kaningo, and there is a Kaningo beside it.
  if (exact && large) return e.squashed[0] === squashed ? 0 : 1;
  if (large && e.names.some((n) => n.startsWith(`${q} `))) return 2;
  // Someone who types "Kono" gets the district, and then the towns in it:
  // no town is called Kono, and Koidu is what they may be after.
  if (e.weight <= PLACE_WEIGHT.town && e.within.some((code) => named.has(code))) return 3;
  if (exact) return 4;
  if (e.names.some((n) => n.startsWith(q)) || e.squashed.some((n) => n.startsWith(squashed))) {
    return 5;
  }
  if (e.names.some((n) => n.includes(` ${q}`))) return 6;
  if (e.squashed.some((n) => n.includes(squashed))) return 7;
  if (words.length > 1) {
    const own = e.names.flatMap((n) => n.split(" "));
    const starts = (list: string[], w: string) => list.some((x) => x.startsWith(w));
    if (words.some((w) => starts(own, w)) && words.every((w) => starts(own, w) || starts(e.where, w))) {
      return 8;
    }
  }
  return null;
}

/** Letters that may differ before two names are no longer the same name badly
 *  spelled. None in a short one: "Bo" is one letter from a hundred places. */
const allowance = (length: number) => (length <= 3 ? 0 : length <= 6 ? 1 : 2);

/**
 * How many letters must be added, dropped, changed or swapped with their
 * neighbour to turn one name into the other, or null when it is more than
 * `max`. Stops as soon as that is certain, which for nearly every name in the
 * list is within a letter or two.
 */
export function editDistance(a: string, b: string, max: number): number | null {
  if (Math.abs(a.length - b.length) > max) return null;
  let before: number[] = [];
  let last = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    let best = i;
    for (let j = 1; j <= b.length; j++) {
      let d = Math.min(
        last[j] + 1,
        row[j - 1] + 1,
        last[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1),
      );
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
        d = Math.min(d, before[j - 2] + 1);
      }
      row.push(d);
      if (d < best) best = d;
    }
    if (best > max) return null;
    [before, last] = [last, row];
  }
  return last[b.length] <= max ? last[b.length] : null;
}

const byRank = (a: [number, Entry], b: [number, Entry]) =>
  a[0] - b[0] ||
  a[1].weight - b[1].weight ||
  a[1].names[0].length - b[1].names[0].length ||
  (a[1].names[0] < b[1].names[0] ? -1 : a[1].names[0] > b[1].names[0] ? 1 : 0);

export type Search = (query: string, limit?: number) => Results;

/** Builds the index once and returns the function that searches it. */
export function createSearch(
  units: Unit[],
  places: Place[],
  floods: FloodPlace[] = [],
): Search {
  const byCode = new Map(units.map((u) => [u.pcode, u]));
  const namesOf = (p: Place) => [p.name, ...(p.also ?? [])];
  // The reported places that the lists have too, under the same name. Under
  // another one it is found by that as well: "Culvert", and "Race Course".
  const byId = new Map(places.map((p) => [p.id, p]));
  const listed = new Set(
    floods.flatMap((f) => {
      const p = byId.get(f.search ?? f.id);
      return p && namesOf(p).some((n) => normalise(n) === normalise(f.name)) ? [p.id] : [];
    }),
  );
  const areasOf = (code: string | null): Unit[] => {
    const u = code ? byCode.get(code) : undefined;
    return u ? [u, ...areasOf(u.parent)] : [];
  };

  const entries: Entry[] = [
    ...units
      .filter((u) => u.level !== "adm3")
      .map((u) =>
        entry(
          { type: "unit", unit: u },
          [u.name, fullName(u), u.pcode],
          UNIT_WEIGHT[u.level],
          areasOf(u.parent),
        ),
      ),
    ...places.map((p) =>
      entry(
        { type: "place", place: p },
        namesOf(p),
        listed.has(p.id) ? Math.min(PLACE_WEIGHT[p.kind], FLOOD_WEIGHT) : PLACE_WEIGHT[p.kind],
        areasOf(p.district),
        // Nobody looks for "Kroo Bay, Western Area Urban".
        p.district.startsWith("SL04") ? "Freetown" : "",
      ),
    ),
    ...floods
      .filter((f) => !listed.has(f.search ?? f.id))
      .map((f) =>
        entry({ type: "flood", flood: f }, [f.name], FLOOD_WEIGHT, areasOf(f.district), f.town),
      ),
  ];

  return (query, limit = 8) => {
    const q = normalise(query);
    if (!q) return { hits: [], more: 0, similarOnly: false };
    const squashed = q.replace(/ /g, "");
    const words = q.split(" ");
    const named = new Set(
      entries.flatMap((e) =>
        e.hit.type === "unit" && e.squashed.includes(squashed) ? [e.hit.unit.pcode] : [],
      ),
    );

    const direct: [number, Entry][] = [];
    for (const e of entries) {
      const t = tier(e, q, squashed, words, named);
      if (t !== null) direct.push([t, e]);
    }
    direct.sort(byRank);
    const shown = direct.slice(0, limit).map(([, e]) => e);

    const max = allowance(squashed.length);
    if (shown.length < limit && max > 0) {
      const already = new Set(shown);
      const similar: [number, Entry][] = [];
      for (const e of entries) {
        if (already.has(e)) continue;
        const distances = e.squashed.flatMap((n) => editDistance(squashed, n, max) ?? []);
        if (distances.length) similar.push([Math.min(...distances), e]);
      }
      similar.sort(byRank);
      shown.push(...similar.slice(0, limit - shown.length).map(([, e]) => e));
    }

    return {
      hits: shown.map((e) => e.hit),
      more: Math.max(0, direct.length - limit),
      similarOnly: direct.length === 0 && shown.length > 0,
    };
  };
}

/** The nearest city or town, to tell one Nyandehun from the next. */
export function nearestTown(p: Place, places: Place[]): { name: string; km: number } | null {
  let best: { name: string; km: number } | null = null;
  for (const t of places) {
    if ((t.kind !== "city" && t.kind !== "town") || t.id === p.id) continue;
    const km = distanceKm([p.lng, p.lat], [t.lng, t.lat]);
    if (!best || km < best.km) best = { name: t.name, km };
  }
  return best;
}
