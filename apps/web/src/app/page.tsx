import type { Metadata } from "next";

import Explorer from "@/components/Explorer";
import { corePlaces, floodList, unitIndex } from "@/lib/server-data";

/** Every view of the map is this page with something after the "?". */
export const metadata: Metadata = { alternates: { canonical: "/" } };

/**
 * Rendered once, at build time. Nothing here depends on the request: Explorer
 * reads the query string in the browser, after hydration. That is what lets the
 * GitHub Pages export ship this page as a plain index.html, and on a server it
 * means the shell comes from a cache instead of a render per visit.
 *
 * What it does carry is the names, bounds and p-codes of the areas, the towns,
 * and the floods that reports name, so that search, the district list and a
 * shared link work before anything else has been downloaded, and without a
 * network at all.
 */
export default function Home() {
  return <Explorer units={unitIndex()} places={corePlaces()} floods={floodList()} />;
}
