/**
 * One codebase, two ways to serve it. docs/hosting.md has the trade-offs.
 *
 * Default: a Next.js server (Vercel). /api/manifest re-fetches the published
 * manifest every hour, and /api/og renders a card for whatever place is in
 * the query string.
 *
 * SLMAP_STATIC_EXPORT=1: plain files in out/, for GitHub Pages. Everything that
 * can be made once, at build time, is: every page, the downloads, the cards for
 * the districts, the manifest, the outlines. The manifest is then fixed until
 * the next build, so new data needs a rebuild rather than an hour. /api/og is
 * left out because it renders per request, and there is no request in a static
 * file.
 * `.github/workflows/pages.yml` builds this mode.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const STATIC_EXPORT = process.env.SLMAP_STATIC_EXPORT === "1";
const APP = path.dirname(fileURLToPath(import.meta.url));
const REPOSITORY = path.join(APP, "..", "..");

/**
 * The path the site is served under. Empty at a domain root (Vercel, a custom
 * domain); "/SLMAP" on https://<owner>.github.io/SLMAP/. Next rewrites <Link>
 * and its own assets with it. Strings handed to fetch, MapLibre, history or a
 * plain <a> go through `withBase` in src/lib/base-path.ts, which reads the
 * same variable.
 *
 * Checked here rather than trusted: a stray trailing slash would make every
 * fetch go to "//api/manifest", which is a different host, and nothing would
 * say why.
 */
const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
if (BASE_PATH !== "" && !/^\/[^/]+(\/[^/]+)*$/.test(BASE_PATH)) {
  throw new Error(
    `NEXT_PUBLIC_BASE_PATH must be empty or look like "/SLMAP" — ` +
      `a leading slash and no trailing one. Got "${BASE_PATH}".`,
  );
}

/**
 * The background map, when `npm run basemap` has put one in public/. It is
 * 97 MB and new every day, so it is made before a build and never committed.
 * An address that was set by hand comes first. With neither, the map draws
 * the districts and the towns without a background: lib/manifest.ts.
 */
const BASEMAP = "sierra-leone-basemap.pmtiles";
const hasBasemap = fs.existsSync(path.join(APP, "public", BASEMAP));
const NEXT_PUBLIC_BASEMAP_URL =
  process.env.NEXT_PUBLIC_BASEMAP_URL || (hasBasemap ? `${BASE_PATH}/${BASEMAP}` : "");

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // maplibre-gl ships its own worker; leave it alone.
  transpilePackages: ["maplibre-gl"],
  basePath: BASE_PATH,
  // The second one says whether addresses end in a slash: pagePath() in
  // src/lib/site.ts, which also makes links in the browser.
  env: { NEXT_PUBLIC_BASEMAP_URL, SLMAP_STATIC_EXPORT: STATIC_EXPORT ? "1" : "" },
  // A route that only works with a server at request time is named
  // `route.dynamic.tsx`. The server build adds that extension, so it sees the
  // route; the static export does not, so it is left out rather than failing
  // the build. Today that is /api/og alone. Next 15 does not cope with every
  // segment config in such a file — `runtime = "edge"` fails the build — so
  // `npm run build` is the test of any change to one.
  // That route reads data/ while it answers, so on Vercel those files have to
  // go along with it. They are outside this folder, hence the wider root.
  outputFileTracingRoot: REPOSITORY,
  outputFileTracingIncludes: {
    "/api/og": ["../../data/sle-*.geojson", "../../data/places-*.json"],
  },
  pageExtensions: STATIC_EXPORT ? ["tsx", "ts"] : ["dynamic.tsx", "tsx", "ts"],
  ...(STATIC_EXPORT
    ? {
        output: "export",
        // Each page becomes a directory with an index.html, and links end in
        // a slash. GitHub Pages redirects the slashless form of any of these
        // URLs, so an old link still lands.
        trailingSlash: true,
      }
    : {
        async headers() {
          return [
            {
              // The manifest is the contract. Cache it briefly, revalidate often.
              // This header was inert until ROADMAP 0.5: it named a route that did
              // not exist, while lib/manifest.ts imported the JSON statically, so
              // every pipeline run needed a redeploy to reach a reader. The route
              // exists now, and its own handler sets the same value for deployments
              // that do not go through Vercel's edge.
              //
              // Not set in the static export, which cannot send headers at all:
              // GitHub Pages decides its own caching.
              source: "/api/manifest",
              headers: [
                { key: "Cache-Control", value: "public, s-maxage=3600, stale-while-revalidate=86400" },
              ],
            },
          ];
        },
      }),
};
export default nextConfig;
