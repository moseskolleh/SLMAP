/** The project's own addresses, in one place. */

export const REPO = "https://github.com/moseskolleh/slmap";
/** Where to say that something is wrong. */
export const ISSUES = `${REPO}/issues/new`;

/** The site's public address, from the build. Falls back to localhost so a
 *  development build works; pages.yml always sets it. */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000").replace(/\/$/, "");
