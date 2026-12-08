import type { Metadata } from "next";
import { withBase } from "@/lib/base-path";

export const metadata: Metadata = { title: "Offline" };

/**
 * Shown when a navigation fails and the service worker has nothing fresher.
 * ROADMAP 2.7.
 *
 * Deliberately plain: no map, no fonts, no JavaScript that matters. A reader
 * who reaches this page has no connection, and the one thing worth telling
 * them is which parts of what they already loaded still work.
 */
export default function Offline() {
  return (
    <article className="prose">
      <h1>You are offline</h1>
      <p>
        Salone Watch could not reach the network. Anything you have already
        opened in this browser — the map interface, the layer list and the
        district boundaries — is stored on this device and will still work.
      </p>
      <p>
        The basemap tiles are not stored, so the map may appear blank until you
        are back online.
      </p>
      <p>
        {/* A plain anchor, not next/link, on purpose: this page exists because
            the network failed, and what the reader needs is a full document
            request that re-tries it. A client-side navigation would be handled
            by a router that is in the same offline state, and it needs the
            JavaScript bundle to have loaded at all. This link works with none.
            Being a plain anchor, it does not get Next's basePath; withBase adds it. */}
        <a href={withBase("/")}>Try again</a>
      </p>
    </article>
  );
}
