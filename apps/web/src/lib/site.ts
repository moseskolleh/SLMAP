/** The project's own addresses, in one place, and how a page of it describes
 *  itself to search engines and to the apps a link is pasted into. */
import type { Metadata } from "next";

export const REPO = "https://github.com/moseskolleh/slmap";
/** Where to say that something is wrong, and where to correct the Krio. Each
 *  opens a short form from .github/ISSUE_TEMPLATE. */
export const ISSUES = `${REPO}/issues/new?template=mistake.yml`;
export const KRIO_ISSUES = `${REPO}/issues/new?template=krio.yml`;

/** The site's public address, from the build. Falls back to localhost so a
 *  development build works; pages.yml always sets it. */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000").replace(/\/$/, "");

/** A page's path as this build serves it. The static export has a folder to a
 *  page, and an address without the slash there is a redirect: one more trip on
 *  a slow connection. <Link> does this by itself. */
export const pagePath = (path: string): string =>
  path + (process.env.SLMAP_STATIC_EXPORT === "1" && path !== "/" ? "/" : "");

/** The whole address of a page. */
export const pageUrl = (path: string): string => SITE_URL + pagePath(path);

/**
 * Metadata for one page. In one function because a page that sets one thing
 * under `openGraph` loses all the rest that the layout set there, and the way
 * that shows is a link in a group chat with no picture.
 *
 * Paths are from the root of the site: Next puts `metadataBase` in front.
 */
export function pageMeta({
  title,
  description,
  path,
  image = "/og/home.png",
}: {
  title: string;
  description: string;
  path: string;
  image?: string;
}): Metadata {
  return {
    title,
    description,
    alternates: { canonical: path },
    openGraph: {
      type: "website",
      siteName: "Salone Watch",
      locale: "en_SL",
      title,
      description,
      url: path,
      images: [{ url: image, width: 1200, height: 630, alt: "" }],
    },
  };
}
