/**
 * The path the site is served under: "" at a domain root (Vercel, a custom
 * domain), "/SLMAP" on a GitHub Pages project site at
 * https://<owner>.github.io/SLMAP/.
 *
 * next.config.mjs hands the same value to Next's `basePath`, which takes care
 * of <Link>, the router and the build's own assets. It does not touch a string
 * given to fetch(), to MapLibre, to history.replaceState or to a plain <a>:
 * those are just strings. Every root-relative URL of that kind goes through
 * `withBase`, or on GitHub Pages it points at the owner's github.io root — a
 * different site — and fails with a 404 that says nothing about why.
 *
 * next.config.mjs refuses a malformed value at build time, so this one can be
 * trusted.
 */
export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

/** Prefix a root-relative path ("/api/manifest") with the base path. */
export function withBase(path: string, base: string = BASE_PATH): string {
  if (!path.startsWith("/")) {
    // A relative path would resolve against whatever page happens to be open,
    // which is the bug this function exists to prevent, so it is refused.
    throw new Error(`withBase expects a root-relative path, got "${path}"`);
  }
  return `${base}${path}`;
}
