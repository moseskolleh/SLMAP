"use client";

import { useEffect } from "react";

import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { ISSUES } from "@/lib/site";

/** What a page is replaced by when it fails, in place of a white screen. */
export default function PageError({ error, reset }: { error: Error; reset: () => void }) {
  useEffect(() => console.error(error), [error]);
  return (
    <TextPage>
      <h1>This page stopped working</h1>
      <p>That is a fault in the site. You did nothing wrong.</p>
      <p>
        <button type="button" className="button" onClick={reset}>
          Try again
        </button>
      </p>
      <p>
        <Link href="/districts">The sixteen districts</Link> and <Link href="/data">the data</Link>{" "}
        do not need the map. If this happens again, <a href={ISSUES}>please tell us</a> what you
        were doing.
      </p>
    </TextPage>
  );
}
