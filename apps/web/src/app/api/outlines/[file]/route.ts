/**
 * The outlines the map draws, as TopoJSON. ROADMAP 9.3.
 *
 * The same boundaries as /api/boundaries, at a third of the size: 85 KB
 * compressed for the districts, against 271 KB of GeoJSON. In GeoJSON a line
 * between two districts is written out twice, once for each; here it is
 * written once, and the two share it. Coordinates are rounded to a grid of
 * 100,000 steps across the country, which moves a point by less than three
 * metres. The boundaries themselves are not that certain.
 *
 * /api/boundaries stays as it is. It is the file to download and join to, and
 * it has every digit the source has.
 */
import { NextResponse } from "next/server";
import { topology } from "topojson-server";
import type { FeatureCollection } from "geojson";

import { unitFeatures } from "@/lib/server-data";
import { ADMIN_LEVELS } from "@/lib/url-state";

const STEPS = 1e5;

/** Outlines change when a new boundary file lands, which is a deploy. */
export const dynamic = "force-static";

export function generateStaticParams() {
  return ADMIN_LEVELS.map((level) => ({ file: `${level}.json` }));
}

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ file: string }> },
) {
  const { file } = await params;
  // The name comes from the URL and goes on to name a file. Only these three.
  const level = ADMIN_LEVELS.find((id) => file === `${id}.json`);
  if (!level) {
    return NextResponse.json({ error: `no outlines "${file}"` }, { status: 404 });
  }

  const units: FeatureCollection = {
    type: "FeatureCollection",
    features: unitFeatures(level).map(({ geometry, properties: { pcode, name } }) => ({
      type: "Feature",
      properties: { pcode, name },
      geometry,
    })),
  };
  return NextResponse.json(topology({ units }, STEPS), {
    headers: { "Cache-Control": "public, s-maxage=86400, stale-while-revalidate=604800" },
  });
}
