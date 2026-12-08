/**
 * Service worker. ROADMAP 2.7.
 *
 * docs/architecture.md claimed PMTiles "caches cleanly in a service worker,
 * which is what makes the offline story plausible for a user in Kenema on 3G."
 * No service worker existed. This is the part of that claim that is true, and
 * the doc has been amended to match what is actually here.
 *
 * What is cached, and why that is the useful half:
 *
 *   app shell (HTML, JS, CSS)  stale-while-revalidate
 *   /api/manifest              stale-while-revalidate
 *   /api/boundaries/*          stale-while-revalidate, they change on a deploy
 *
 * What is NOT cached: PMTiles tile reads. They are HTTP Range requests, and a
 * 206 Partial Content response cannot be stored with Cache.put — the Cache API
 * rejects it outright. It is possible to work around that by reconstructing a
 * 200 from the body and keying the entry on the byte range, but there is no
 * point yet: the basemap is still the Protomaps public demo bucket (ROADMAP
 * 2.1), which is cross-origin, so the response is opaque and there is nothing
 * to read or store. Revisit when 2.1 and 2.2 put a Sierra Leone basemap on our
 * own domain with CORS configured for range requests.
 *
 * So: the interface, the manifest and the district boundaries survive a
 * tunnel. The basemap tiles do not. Saying that plainly is worth more than a
 * claim that does not hold.
 */
/**
 * Every cache this worker owns starts with this. On a GitHub Pages project
 * site the origin is <owner>.github.io, shared with every other project site
 * that owner has, and so is the Cache Storage — so the prefix is the only
 * thing that says which caches are ours to delete.
 */
const PREFIX = "slmap-";
// v2: the base path, and boundary URLs that end in .json.
const VERSION = `${PREFIX}v2`;
const SHELL = `${VERSION}-shell`;
const DATA = `${VERSION}-data`;

/**
 * The path the site is served under: "" at a domain root, "/SLMAP" on a
 * GitHub Pages project site. The worker is served from the root of the site,
 * so the base is the directory of its own URL — the one thing a worker always
 * knows, and it cannot disagree with where the pages actually are.
 */
const BASE = new URL("./", self.location?.href ?? "http://localhost/").pathname.replace(/\/$/, "");
const OFFLINE_URL = `${BASE}/offline`;

/** Cached on install so the first offline visit has something to render. */
const PRECACHE = [OFFLINE_URL];

/**
 * Which strategy a request gets. Pure, and exported for tests — the routing
 * rules are the part of a service worker most likely to be quietly wrong, and
 * a wrong rule here serves a stale page forever.
 *
 * @param {string} rawUrl
 * @param {{method?: string, mode?: string, sameOrigin?: boolean}} req
 * @returns {"pass"|"shell"|"data"|"navigate"}
 */
function routeFor(rawUrl, req = {}) {
  const method = req.method ?? "GET";
  if (method !== "GET") return "pass";

  let url;
  try {
    url = new URL(rawUrl, self.location?.origin ?? "http://localhost");
  } catch {
    return "pass";
  }

  // Never touch another origin. Basemap and data tiles are cross-origin and
  // opaque; caching an opaque response burns quota and can serve a failure
  // forever, because its status is not readable.
  const sameOrigin = req.sameOrigin ?? url.origin === (self.location?.origin ?? url.origin);
  if (!sameOrigin) return "pass";

  // Nor another site on this origin. On github.io, /SLMAP/ is one project
  // site among the owner's others, and those are not ours to cache.
  if (BASE && url.pathname !== BASE && !url.pathname.startsWith(`${BASE}/`)) return "pass";
  // Every rule below is written against the path inside the site.
  const path = url.pathname.slice(BASE.length) || "/";

  // A range request is a PMTiles read. See the header comment.
  if (req.range) return "pass";

  if (req.mode === "navigate") return "navigate";

  if (path.startsWith("/api/boundaries/")) return "data";
  if (path === "/api/manifest") return "data";
  // Anything else server-rendered per request stays live.
  if (path.startsWith("/api/")) return "pass";

  if (path.startsWith("/_next/") || /\.(css|js|woff2?|png|svg|ico)$/.test(path)) {
    return "shell";
  }

  return "pass";
}

/**
 * The caches an activating worker should delete: ours, from an older version.
 * Never anything without the prefix — see PREFIX. Pure, and exported for tests.
 *
 * @param {string[]} keys
 * @returns {string[]}
 */
function staleCaches(keys) {
  return keys.filter((k) => k.startsWith(PREFIX) && !k.startsWith(`${VERSION}-`));
}

/**
 * Fetch `url` and store it in `cache` under that same URL, for the precache.
 *
 * Not `cache.addAll`, because of redirects. The GitHub Pages export puts the
 * offline page at /offline/, and /offline redirects there. A response that
 * came through a redirect cannot answer a navigation — the browser refuses it
 * with a network error — so the offline page would fail at the one moment it
 * exists for. A redirected response is stored as a fresh copy of its body,
 * which carries no redirect.
 *
 * @param {Cache} cache
 * @param {string} url
 */
async function precache(cache, url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`precache: ${url} returned HTTP ${res.status}`);
  const clean = res.redirected
    ? new Response(await res.blob(), {
        status: res.status,
        statusText: res.statusText,
        headers: res.headers,
      })
    : res;
  await cache.put(url, clean);
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  const network = fetch(request)
    .then((res) => {
      // Only a complete, successful, non-opaque response is worth keeping.
      if (res.ok && res.status === 200 && res.type !== "opaque") {
        cache.put(request, res.clone()).catch(() => {});
      }
      return res;
    })
    .catch(() => cached);
  return cached ?? network;
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL)
      .then((cache) => Promise.all(PRECACHE.map((url) => precache(cache, url))))
      .catch(() => {})
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(staleCaches(keys).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const route = routeFor(request.url, {
    method: request.method,
    mode: request.mode,
    range: request.headers.has("range"),
  });

  if (route === "pass") return;

  if (route === "navigate") {
    // Network-first for pages: a reader on a working connection should never
    // be shown yesterday's map. The offline page is the floor, not the default.
    event.respondWith(
      fetch(request).catch(async () => (await caches.match(OFFLINE_URL)) ?? Response.error()),
    );
    return;
  }

  event.respondWith(staleWhileRevalidate(request, route === "shell" ? SHELL : DATA));
});

// Exported for tests; harmless in a worker.
if (typeof module !== "undefined") {
  module.exports = { routeFor, staleCaches, precache, VERSION, BASE, OFFLINE_URL };
}
