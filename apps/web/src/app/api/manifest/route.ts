/**
 * Serves the manifest over HTTP so the pipeline can publish new data without
 * redeploying the app. ROADMAP 0.5.
 *
 * Before this route existed, `next.config.mjs` set Cache-Control headers for
 * "/api/manifest" and no such route existed, while lib/manifest.ts imported the
 * JSON statically — so the header was inert AND every pipeline run required a
 * Vercel redeploy to surface new data. docs/architecture.md describes the app
 * as fetching the manifest and revalidating hourly. This is that.
 *
 * Order of preference:
 *   1. The manifest published at ${CDN}/manifest.json, if it fetches and
 *      validates against data/manifest.schema.json.
 *   2. The copy committed to the repo.
 *
 * Falling back is never silent: the response says which source was used and
 * why, and the interface shows the reader a banner.
 */
import { NextResponse } from "next/server";
import {
  bundledManifest,
  manifestProblems,
  type Manifest,
  type ResolvedManifest,
} from "@/lib/manifest";
import { validateManifest } from "@/lib/manifest-validate";

/** Matches the s-maxage in next.config.mjs. Both are one hour on purpose. */
export const revalidate = 3600;

const CDN = process.env.NEXT_PUBLIC_CDN_BASE ?? bundledManifest.cdn;
const PLACEHOLDER_CDN = "https://data.example.org";

async function fromCdn(): Promise<{ manifest: Manifest; problems: string[] } | null> {
  // An unconfigured checkout still points at the placeholder domain. Don't
  // waste a request, and don't make a fresh clone wait for a DNS failure.
  if (!CDN || CDN.startsWith(PLACEHOLDER_CDN)) return null;

  const url = `${CDN.replace(/\/$/, "")}/manifest.json`;
  try {
    const res = await fetch(url, { next: { revalidate } });
    if (!res.ok) {
      return { manifest: bundledManifest, problems: [`${url} returned HTTP ${res.status}.`] };
    }
    const body: unknown = await res.json();
    const errors = validateManifest(body);
    if (errors.length) {
      // A published manifest that does not match the schema is refused
      // outright. Drawing half of it would be worse than drawing the copy we
      // know is well-formed.
      return {
        manifest: bundledManifest,
        problems: [`${url} does not match the manifest schema: ${errors.slice(0, 5).join("; ")}`],
      };
    }
    return { manifest: body as Manifest, problems: [] };
  } catch (e) {
    return {
      manifest: bundledManifest,
      problems: [`Could not fetch ${url}: ${e instanceof Error ? e.message : String(e)}`],
    };
  }
}

export async function GET() {
  const fetched = await fromCdn();
  const live = fetched?.problems.length === 0;

  const resolved: ResolvedManifest = {
    manifest: live ? fetched!.manifest : bundledManifest,
    source: live ? "cdn" : "bundled",
    problems: [
      ...(fetched?.problems ?? []),
      ...manifestProblems(live ? fetched!.manifest : bundledManifest),
    ],
  };

  return NextResponse.json(resolved, {
    headers: {
      // Belt and braces with next.config.mjs: that block only applies on
      // Vercel's edge, this applies wherever the route is served from.
      "Cache-Control": "public, s-maxage=3600, stale-while-revalidate=86400",
    },
  });
}
