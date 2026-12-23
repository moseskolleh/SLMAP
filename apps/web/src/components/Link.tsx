import type { ComponentProps } from "react";
import { withBase } from "@/lib/base-path";
import { pagePath } from "@/lib/site";

/**
 * A link to a page of this site, for the browser to follow. next/link instead
 * fetches what is new on the page and puts it in place of the old, and on a
 * bad connection that is worse in three ways:
 *
 * - When the one request was lost, Next 15 sent the reader on to the file it
 *   had asked for. That is about/index.txt, which is code and not a page.
 * - Until it came, nothing showed that anything was happening. The browser
 *   does show that, and says so when a page cannot be had.
 * - The file is not a page that the service worker could keep.
 */
export default function Link({ href, ...props }: ComponentProps<"a"> & { href: string }) {
  const [path] = href.split(/[?#]/);
  return <a {...props} href={withBase(pagePath(path) + href.slice(path.length))} />;
}
