import type { ReactNode } from "react";

import Link from "./Link";
import { ISSUES, REPO } from "@/lib/site";

const NAV = [
  ["/", "Map"],
  ["/districts", "Districts"],
  ["/floods", "Floods"],
  ["/methods", "Methods"],
  ["/data", "Data"],
  ["/about", "About"],
] as const;

/** Every page but the map: whose site this is, where else to go on it, and who
 *  to tell when something in it is wrong. */
export default function TextPage({
  section,
  children,
}: {
  /** Which of the six this page is, or is part of. */
  section?: (typeof NAV)[number][0];
  children: ReactNode;
}) {
  return (
    <>
      <a className="skip" href="#content">
        Skip to the text
      </a>
      <header className="site-header">
        <Link className="wordmark" href="/">
          Salone Watch
        </Link>
        <nav aria-label="Site">
          {NAV.map(([href, label]) => (
            <Link key={href} href={href} aria-current={href === section ? "true" : undefined}>
              {label}
            </Link>
          ))}
        </nav>
      </header>
      <main className="prose" id="content">
        {children}
      </main>
      <footer className="site-footer">
        <p>
          Salone Watch shows what has been observed. It is not a forecast and not a flood model.
        </p>
        <p>
          Free to use and to cite. <Link href="/data#sources">Sources and licences</Link>.{" "}
          <a href={ISSUES}>Report a mistake</a>. <a href={REPO}>Code</a>.
        </p>
      </footer>
    </>
  );
}
