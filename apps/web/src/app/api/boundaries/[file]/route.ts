/**
 * Serves the committed boundary GeoJSON. ROADMAP 2.4.
 *
 * This is the *fallback* path. Once the pipeline publishes vector PMTiles
 * (ROADMAP 1.4), `manifest.admin.url` points at them and the map reads those
 * instead: one file on object storage, HTTP range requests, no whole-country
 * download. Until then a reader still needs to see district lines, and the
 * files in data/ are the only boundaries that exist.
 *
 * Why a route rather than an import: importing the GeoJSON would bundle a
 * megabyte of chiefdom geometry into the JavaScript every visitor downloads,
 * whether or not they ever switch the level on. Behind a route it is a
 * separate, cacheable request the browser can skip.
 *
 * Why the URL ends in `.json`: the static export (next.config.mjs) writes each
 * response to a file named after its URL, and GitHub Pages picks the
 * Content-Type from the extension. With none, the file goes out as
 * application/octet-stream, and there is no reason to count on that being
 * compressed: 865 KB for the district file, where gzip sends 275 KB. On the
 * connection this is built for, that is the difference that matters.
 */
import fs from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";

/** URL file name → admin level. The only names this route answers to. */
const FILES = new Map([
  ["adm1.json", "adm1"],
  ["adm2.json", "adm2"],
  ["adm3.json", "adm3"],
]);
const DATA = path.join(process.cwd(), "..", "..", "data");

/** Boundaries change when someone lands a new vintage, which is a deploy. */
export const revalidate = 86400;

export function generateStaticParams() {
  return [...FILES.keys()].map((file) => ({ file }));
}

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ file: string }> },
) {
  const { file } = await params;
  // The name comes from the URL. Reject anything that is not one of the three
  // rather than letting it near a path join.
  const level = FILES.get(file);
  if (!level) {
    return NextResponse.json({ error: `no boundary file "${file}"` }, { status: 404 });
  }

  let body: string;
  try {
    body = await fs.readFile(path.join(DATA, `sle-${level}.geojson`), "utf8");
  } catch {
    return NextResponse.json({ error: `no boundary file for ${level}` }, { status: 404 });
  }

  return new NextResponse(body, {
    headers: {
      "Content-Type": "application/geo+json",
      "Cache-Control": "public, s-maxage=86400, stale-while-revalidate=604800",
    },
  });
}
