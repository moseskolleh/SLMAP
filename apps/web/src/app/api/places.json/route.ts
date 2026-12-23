/**
 * The villages and hamlets, for the search box. ROADMAP 2.5.
 *
 * A file of its own, and not part of the page, for two reasons. It is 76 KB
 * compressed, and most readers never look for a village; the search box asks
 * for it when someone starts typing. And it is OpenStreetMap data under a
 * share-alike licence, so it travels with its own licence and credit and is
 * not mixed into anything else here.
 *
 * lib/places.ts says how it is packed. For the data in a form meant for other
 * people to use, see data/places-osm.json.
 */
import { NextResponse } from "next/server";
import { packPlaces } from "@/lib/places";
import { isCore, osmPlaces, placeFile } from "@/lib/server-data";

/** It changes when a new gazetteer is committed, which is a deploy. */
export const dynamic = "force-static";

export function GET() {
  const { licence, attribution, snapshot = "" } = placeFile("osm");
  const rest = osmPlaces().filter((p) => !isCore(p));
  return NextResponse.json(packPlaces(rest, { licence, attribution, snapshot }), {
    headers: { "Cache-Control": "public, s-maxage=86400, stale-while-revalidate=604800" },
  });
}
