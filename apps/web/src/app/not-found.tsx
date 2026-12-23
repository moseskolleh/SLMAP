import type { Metadata } from "next";

import Link from "@/components/Link";
import TextPage from "@/components/TextPage";
import { ISSUES } from "@/lib/site";

export const metadata: Metadata = { title: "Not found" };

export default function NotFound() {
  return (
    <TextPage>
      <h1>There is no page at this address</h1>
      <p>The link may be cut short or out of date. What you were looking for may be here:</p>
      <ul>
        <li>
          <Link href="/">The map</Link>, with a search for any town, village or district
        </li>
        <li>
          <Link href="/districts">The sixteen districts</Link>
        </li>
        <li>
          <Link href="/data">The data to download</Link>
        </li>
        <li>
          <Link href="/methods">How everything is made</Link>
        </li>
      </ul>
      <p>
        If a link on this site brought you here, <a href={ISSUES}>please tell us</a>.
      </p>
    </TextPage>
  );
}
