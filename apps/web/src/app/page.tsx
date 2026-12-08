import { Suspense } from "react";
import Explorer from "@/components/Explorer";

/**
 * Rendered once, at build time. Nothing here depends on the request: Explorer
 * reads the query string in the browser, after hydration. That is what lets the
 * GitHub Pages export ship this page as a plain index.html, and on a server it
 * means the shell comes from a cache instead of a render per visit.
 */
export default function Home() {
  return (
    <Suspense fallback={<div className="map map-loading" />}>
      <Explorer />
    </Suspense>
  );
}
