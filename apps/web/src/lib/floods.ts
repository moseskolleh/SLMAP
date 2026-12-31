/**
 * The floods in towns that news and aid reports name, and how each is put into
 * words: the same words on the card over the map and on the page with the whole
 * list. The list is data/reported-floods.json, and docs/methods/reported-floods.md
 * says how it is made.
 *
 * There is no function here that counts a place's floods, and none is wanted.
 * More reports about a place are not more floods there.
 */
import { dayName, periodName, tr, type Key, type Lang } from "./i18n";

/** What a report can say was flooded, and the word for it. */
const THINGS = {
  homes: "flooded_homes",
  shops: "flooded_shops",
  market: "flooded_market",
  school: "flooded_school",
  hospital: "flooded_hospital",
  "health-centre": "flooded_health_centre",
  church: "flooded_church",
  mosque: "flooded_mosque",
  offices: "flooded_offices",
  port: "flooded_port",
  streets: "flooded_streets",
} as const satisfies Record<string, Key>;

/** And what takes a sentence of its own. */
const EVENTS = {
  river: "flooded_river",
  "cut-off": "flooded_cut_off",
} as const satisfies Record<string, Key>;

/** Nothing else is written in the list. */
export const FLOODED = { ...THINGS, ...EVENTS };
export type Flooded = keyof typeof FLOODED;

/** One flood at one place. It has one of `day`, `reported` and `month`, or both
 *  `from` and `to`. */
export interface Flood {
  day?: string;
  /** The day of the report, which does not say when the flood was. */
  reported?: string;
  month?: string;
  /** It was on some day from the one to the other. */
  from?: string;
  to?: string;
  /** The part of the place that the report names. */
  where?: string;
  /** The same in Krio, when there is more in it than names. */
  where_kri?: string;
  flooded?: Flooded[];
  /** Keys of `FloodList.sources`. */
  sources: string[];
}

/** What a mark stands on: the place itself, somewhere along a road or a stream, or
 *  the middle of a town because the reports or our maps have no more. */
export type Position = "place" | "road" | "town";

export interface FloodPlace {
  /** In small letters, as links have it: "kroo-bay". It stays when the name changes. */
  id: string;
  /** With the larger place that it is in, when that is in the list too: "Blackhall,
   *  Kissy". The card of that one then leads to it. */
  name: string;
  /** The town it is in, when it is not one itself. */
  town?: string;
  /** p-code. */
  district: string;
  lng: number;
  lat: number;
  position: Position;
  /** What the search box calls the same place, when that is another id. */
  search?: string;
  /** Newest first. */
  floods: Flood[];
}

export interface Report {
  by: string;
  date: string;
  url: string;
}

export interface FloodList {
  sources: Record<string, Report>;
  places: FloodPlace[];
}

/** "Shellmingo, Bo". Most of the places are in Freetown, and there the town goes
 *  without saying. */
export const fullPlace = ({ name, town }: Pick<FloodPlace, "name" | "town">): string =>
  town && town !== "Freetown" ? `${name}, ${town}` : name;

/** What a mark stands for that is not on the place itself. */
export function markNote({ position }: Pick<FloodPlace, "position">, lang: Lang): string | null {
  if (position === "road") return tr("floodAlong", lang);
  return position === "town" ? tr("floodInTown", lang) : null;
}

/** The places of the list that are in this one, each by the name that it has there:
 *  "Tombo Park, Waterloo" in Waterloo is "Tombo Park". */
export function partsOf(place: FloodPlace, all: FloodPlace[]): { name: string; place: FloodPlace }[] {
  const end = `, ${fullPlace(place)}`;
  return all
    .filter((p) => fullPlace(p).endsWith(end))
    .map((p) => ({ name: fullPlace(p).slice(0, -end.length), place: p }));
}

/** When it was, as far as the report says. */
export function when(f: Flood, lang: Lang): string {
  if (f.day) return dayName(f.day, lang);
  if (f.reported) return tr("floodReportedOn", lang, { day: dayName(f.reported, lang) });
  if (f.month) return periodName(f.month, lang);
  const [from, to] = [f.from!, f.to!];
  // What the two days share is said once: "between 6 and 12 August 2023".
  const [day, month] = dayName(from, lang).split(" ");
  const said = from.slice(0, 7) === to.slice(0, 7) ? day : `${day} ${month}`;
  const next = Date.parse(to) - Date.parse(from) === 864e5;
  return tr(next ? "floodEitherDay" : "floodBetween", lang, {
    from: from.slice(0, 4) === to.slice(0, 4) ? said : dayName(from, lang),
    to: dayName(to, lang),
  });
}

/** What the reports say of it, in sentences. When that is only that the place
 *  flooded, it says so, or the gap would look like ours. */
export function what(f: Flood, lang: Lang): string {
  const flooded = f.flooded ?? [];
  const things = flooded.filter((w) => w in THINGS).map((w) => tr(FLOODED[w], lang));
  const events = flooded.filter((w) => w in EVENTS).map((w) => tr(FLOODED[w], lang));
  const where = lang === "kri" ? (f.where_kri ?? f.where) : f.where;
  return [
    ...(things.length ? [tr("floodedWhat", lang, { what: things.join(", ") })] : []),
    ...events,
    // Not before the name of a part either. "No details", and then one, reads wrong.
    ...(flooded.length || where ? [] : [tr("floodedNoMore", lang)]),
    ...(where ? [tr("floodedWhere", lang, { where })] : []),
  ].join(" ");
}

/** The reports of it, each with a name to link it by. Two of one publisher have
 *  numbers, or two links with the same words would lead to different pages. */
export function reports(f: Flood, all: FloodList["sources"]): (Report & { name: string })[] {
  const found = f.sources.map((id) => all[id]);
  return found.map((r) => {
    const same = found.filter((x) => x.by === r.by);
    return { ...r, name: same.length > 1 ? `${r.by} ${same.indexOf(r) + 1}` : r.by };
  });
}

/** From the first year of some floods to the last: "2005–2026", or "2015". */
export function years(floods: Flood[]): string {
  const all = floods
    .flatMap((f) => [f.day, f.reported, f.month, f.from, f.to])
    .flatMap((d) => d?.slice(0, 4) ?? [])
    .sort();
  return [...new Set([all[0], all[all.length - 1]])].join("–");
}

/** The places in three lists, each from A to Z, so that those outside Freetown
 *  are not lost among the many in it. In no other order: we do not rank them. */
export function byArea<P extends FloodPlace>(places: P[]) {
  const inFreetown = (p: P) => p.town === "Freetown";
  const nearby = (p: P) => !inFreetown(p) && p.district.startsWith("SL04");
  const some = (which: (p: P) => boolean) =>
    places.filter(which).sort((a, b) => a.name.localeCompare(b.name, "en"));
  return [
    { area: "floodsFreetown", places: some(inFreetown) },
    { area: "floodsWesternArea", places: some(nearby) },
    { area: "floodsElsewhere", places: some((p) => !inFreetown(p) && !nearby(p)) },
  ] as const;
}
