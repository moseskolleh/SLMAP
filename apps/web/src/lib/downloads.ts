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
import { bundledManifest, levelBlocker } from "./manifest";
import { DATA_DIR, freetownPlaces, osmPlaces, placeFile, type UnitFeature } from "./server-data";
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
      // "n3072025742" is node/3072025742: openstreetmap.org has a page for it.
      const id = file.places[i][ref] as string;
      return [
        p.name,
        (p.also ?? []).join("; "),
        p.kind,
        p.district,
        names.get(p.district) ?? "",
        p.lat,
        p.lng,
        `${id[0] === "n" ? "node" : "way"}/${id.slice(1)}`,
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
    [...PLACE_COLUMNS, "position", "source", "licence"],
    freetownPlaces().map((p, i) => [
      p.name,
      (p.also ?? []).join("; "),
      p.kind,
      p.district,
      names.get(p.district) ?? "",
      p.lat,
      p.lng,
      p.approximate ? "approximate" : "",
      file.places[i][from] as string,
      file.licence,
    ]),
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
  ];
  return made;
}

/** "387 KB", as a reader's phone would count it. */
export const sizeOf = (d: Download): string =>
  size(new TextEncoder().encode(d.body).length);

export const size = (bytes: number): string =>
  bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1e3))} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
