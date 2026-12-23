/**
 * Serves the committed boundary GeoJSON, for people to download and join their
 * own tables to. ROADMAP 7.4. The page that offers it is /data. The map does
 * not draw from here: it uses /api/outlines, the same boundaries at a third of
 * the size.
 *
 * Why the URL ends in `.json`: the static export (next.config.mjs) writes each
 * response to a file named after its URL, and GitHub Pages picks the
 * Content-Type from the extension. With none, the file goes out as
 * application/octet-stream, and there is no reason to count on that being
 * compressed: 865 KB for the district file, where gzip sends 275 KB. On the
 * connection this is built for, that is the difference that matters.
 */
import { NextResponse } from "next/server";

import { boundaryFile } from "@/lib/downloads";
import type { AdminLevelId } from "@/lib/url-state";

/** URL file name → admin level. The only names this route answers to. */
const FILES = new Map<string, AdminLevelId>([
  ["adm1.json", "adm1"],
  ["adm2.json", "adm2"],
  ["adm3.json", "adm3"],
]);

/** Boundaries change when someone lands a new vintage, which is a deploy. So
 *  the answer is fixed at build time. It used to be made again every day, on a
 *  server that may not have data/ beside it. */
export const dynamic = "force-static";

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

  return new NextResponse(boundaryFile(level), {
    headers: {
      "Content-Type": "application/geo+json",
      "Cache-Control": "public, s-maxage=86400, stale-while-revalidate=604800",
    },
  });
}
