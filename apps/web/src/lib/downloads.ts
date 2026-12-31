/**
 * The files a reader can take away. ROADMAP 7.4. Server only.
 *
 * Every one says inside itself where it came from and on what terms, because
 * a file is passed on without the page it was on. One licence to a file: the
 * places from OpenStreetMap are share-alike and stay apart from the rest.
 */
import fs from "node:fs";
import path from "node:path";

import { csv } from "./csv";
import { districts, thousands } from "./districts";
import type { Flood, Report } from "./floods";
import { bundledManifest, levelBlocker } from "./manifest";
import {
  DATA_DIR,
  floodFile,
  freetownPlaces,
  osmPlaces,
  placeFile,
  type UnitFeature,
} from "./server-data";
import type { AdminLevelId } from "./url-state";

export const CC_BY_IGO = {
  name: "CC BY-IGO",
  url: "https://creativecommons.org/licenses/by/3.0/igo/",
};
export const ODBL = { name: "ODbL 1.0", url: "https://opendatacommons.org/licenses/odbl/1-0/" };

const OCHA = "OCHA COD-AB; Government of Sierra Leone";

export interface Download {
  /** Its address on this site. */
  href: string;
  /** What the browser saves it as. */
  saveAs: string;
  format: "GeoJSON" | "CSV";
  title: string;
  about: string;
  /** Read this before you use it. */
  warning?: string;
  licence: { name: string; url: string };
  credit: string;
  body: string;
}

/** The committed outlines of one level, exactly as they are, under a heading
 *  that says what they are. */
export function boundaryFile(level: AdminLevelId): string {
  const { admin } = bundledManifest;
  const warning = levelBlocker(bundledManifest, level);
  const { features } = JSON.parse(
    fs.readFileSync(path.join(DATA_DIR, `sle-${level}.geojson`), "utf8"),
  ) as { features: UnitFeature[] };
  return JSON.stringify({
    type: "FeatureCollection",
    name: `sle-${level}`,
    source: admin.source,
    licence: admin.licence,
    licence_url: CC_BY_IGO.url,
    vintage: admin.vintage,
    ...(warning ? { warning } : {}),
    features,
  });
}

function districtsCsv(): string {
  return csv(
    ["pcode", "district", "province_pcode", "province", "area_km2", "source", "licence"],
    districts().map((d) => [
      d.unit.pcode,
      d.unit.name,
      d.province.pcode,
      d.province.name,
      d.areaKm2,
      OCHA,
      CC_BY_IGO.name,
    ]),
  );
}

const districtNames = () => new Map(districts().map((d) => [d.unit.pcode, d.unit.name]));

const PLACE_COLUMNS = ["name", "other_names", "kind", "district_pcode", "district", "lat", "lng"];

function osmCsv(): string {
  const names = districtNames();
  const file = placeFile("osm");
  const ref = file.columns.indexOf("osm");
  return csv(
    [...PLACE_COLUMNS, "osm_id", "source", "licence"],
    osmPlaces().map((p, i) => {
      return [
        p.name,
        (p.also ?? []).join("; "),
        p.kind,
        p.district,
        names.get(p.district) ?? "",
        p.lat,
        p.lng,
        osmId(file.places[i][ref] as string),
        file.attribution,
        file.licence,
      ];
    }),
  );
}

function freetownCsv(): string {
  const names = districtNames();
  const file = placeFile("freetown");
  const from = file.columns.indexOf("source");
  return csv(
    [...PLACE_COLUMNS, "source", "licence"],
    freetownPlaces().map((p, i) => [
      p.name,
      (p.also ?? []).join("; "),
      p.kind,
      p.district,
      names.get(p.district) ?? "",
      p.lat,
      p.lng,
      file.places[i][from] as string,
      file.licence,
    ]),
  );
}

/** "n3072025742" is node/3072025742: openstreetmap.org has a page for it. */
const osmId = (ref: string) => `${ref[0] === "n" ? "node" : "way"}/${ref.slice(1)}`;

/** The first and the last day on which a flood can have been. A report that
 *  does not say when leaves the first one open: it may have been any day before. */
function span(f: Flood, reports: Report[]): [kind: string, from: string, to: string] {
  if (f.day) return ["day", f.day, f.day];
  if (f.reported) return ["reported", "", f.reported];
  if (f.month) {
    const [y, m] = f.month.split("-").map(Number);
    const last = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
    // Or the day of a report that did not wait for the end of the month.
    const [to] = [last, ...reports.map((r) => r.date)].sort();
    return ["month", `${f.month}-01`, to];
  }
  return ["between", f.from!, f.to!];
}

/** A row to a flood, with the places that are on no map as well. What a reader
 *  must know is in every row, since rows are what gets copied. */
function floodsCsv(): string {
  const names = districtNames();
  const file = floodFile();
  const places = [
    ...file.places,
    ...file.not_on_map.map(({ why, ...p }) => ({
      ...p,
      position: "none",
      note: why ?? "Not found on a map.",
    })),
  ];
  return csv(
    [
      ...["id", "place", "town", "district_pcode", "district", "lat", "lng", "position"],
      ...["position_note", "osm_id"],
      ...["date_kind", "earliest_day", "latest_day", "flooded", "parts_named"],
      ...["reported_by", "report_dates", "report_links", "read_first", "source", "licence"],
    ],
    places.flatMap((p) =>
      p.floods.map((f) => {
        const reports = f.sources.map((id) => file.sources[id]);
        const { id = "", district = "", lat = "", lng = "", ref = "" } = p as Partial<
          (typeof file.places)[number]
        >;
        const ocha = ref.startsWith("SL");
        return [
          id,
          p.name,
          p.town ?? "",
          district,
          names.get(district) ?? "",
          lat,
          lng,
          p.position,
          p.note ?? "",
          ref && !ocha ? osmId(ref) : "",
          ...span(f, reports),
          (f.flooded ?? []).join("; "),
          f.where ?? "",
          reports.map((r) => r.by).join("; "),
          reports.map((r) => r.date).join("; "),
          reports.map((r) => r.url).join(" "),
          file.note,
          ref ? (ocha ? OCHA : file.attribution) : "",
          file.licence,
        ];
      }),
    ),
  );
}

let made: Download[] | undefined;

export function downloads(): Download[] {
  if (made) return made;
  const ocha = { licence: CC_BY_IGO, credit: OCHA };
  made = [
    {
      href: "/downloads/districts.csv",
      saveAs: "sierra-leone-districts.csv",
      format: "CSV",
      title: "Districts, as a table",
      about: "The sixteen districts with their p-codes, their provinces and their area.",
      ...ocha,
      body: districtsCsv(),
    },
    {
      href: "/api/boundaries/adm2.json",
      saveAs: "sierra-leone-districts.geojson",
      format: "GeoJSON",
      title: "Districts, as a map",
      about: "Their borders since 2017.",
      ...ocha,
      body: boundaryFile("adm2"),
    },
    {
      href: "/api/boundaries/adm1.json",
      saveAs: "sierra-leone-provinces.geojson",
      format: "GeoJSON",
      title: "Provinces, as a map",
      about: "The five provinces, with North Western.",
      ...ocha,
      body: boundaryFile("adm1"),
    },
    {
      href: "/api/boundaries/adm3.json",
      saveAs: "sierra-leone-chiefdoms-before-2017.geojson",
      format: "GeoJSON",
      title: "Chiefdoms before 2017, as a map",
      about: "To find your way by, and for nothing else.",
      warning:
        "Sierra Leone has 190 chiefdoms now. This file has the 149 there were before 2017, and " +
        "the towns and wards between them. Do not publish a figure for a chiefdom with it.",
      ...ocha,
      body: boundaryFile("adm3"),
    },
    {
      href: "/downloads/places-osm.csv",
      saveAs: "sierra-leone-places-openstreetmap.csv",
      format: "CSV",
      title: "Cities, towns, villages and hamlets",
      about:
        `${thousands(osmPlaces().length)} places with their position and district, from ` +
        "OpenStreetMap. What you make from it carries the same licence.",
      licence: ODBL,
      credit: "© OpenStreetMap contributors",
      body: osmCsv(),
    },
    {
      href: "/downloads/places-freetown.csv",
      saveAs: "freetown-neighbourhoods.csv",
      format: "CSV",
      title: "Neighbourhoods of Freetown",
      about: `${freetownPlaces().length} of them, with their position. Each row names its source.`,
      ...ocha,
      body: freetownCsv(),
    },
    {
      href: "/downloads/reported-floods.csv",
      saveAs: "sierra-leone-reported-town-floods.csv",
      format: "CSV",
      title: "Floods reported in towns",
      about:
        "One row for each flood at each place: the day, or the days between which it was, what " +
        "was flooded where the report says so, who reported it, and the link. What you make " +
        "from it carries the same licence.",
      warning: floodFile().note,
      licence: ODBL,
      credit: `© OpenStreetMap contributors, and for one position ${OCHA}`,
      body: floodsCsv(),
    },
  ];
  return made;
}

/** "387 KB", as a reader's phone would count it. */
export const sizeOf = (d: Download): string =>
  size(new TextEncoder().encode(d.body).length);

export const size = (bytes: number): string =>
  bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1e3))} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
