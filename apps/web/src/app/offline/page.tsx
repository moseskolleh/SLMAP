import type { Metadata } from "next";
import { withBase } from "@/lib/base-path";

export const metadata: Metadata = { title: "Offline", robots: { index: false } };

/**
 * What the service worker answers with when a page cannot be fetched and was
 * never saved. ROADMAP 2.7.
 *
 * Deliberately plain: no map, no fonts, no JavaScript that matters. A reader
 * who reaches this page has no connection, and the one thing worth telling
 * them is what they can still do.
 */
export default function Offline() {
  return (
    <main className="prose">
      <h1>You are offline</h1>
      <p>This page is not saved on this device, and it could not be fetched.</p>
      <p>
        {/* Plain anchors, not next/link, on purpose: this page exists because
            the network failed, and a client-side navigation needs JavaScript
            that may never have loaded. An empty href is the address the reader
            asked for, which is the one in the address bar: the worker answers
            with this page without changing it. */}
        <a href="">Try this page again</a>
      </p>
      <h2>What still works</h2>
      <p>
        <a href={withBase("/")}>The map</a>, if you have opened it here before. Districts, towns and
        search work without a connection, and so does any other page of this site you have already
        read. The background map has the places you looked at before, and the rest of the country in
        less detail.
      </p>
    </main>
  );
}
