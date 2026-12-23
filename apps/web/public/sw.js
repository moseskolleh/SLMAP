/**
 * Service worker. ROADMAP 2.7.
 *
 * What it is for: someone opens the map in Freetown and looks at it again on
 * the road to Kabala. The page, its scripts, the outlines and the names of
 * places are kept from the first visit, so the map opens, finds a village and
 * says which district it is in with no connection at all.
 *
 *   pages (HTML)            the network, or the saved copy when the network
 *                           fails or takes longer than PATIENCE_MS
 *   /_next/static/*         the saved copy: the name changes with the content
 *   other scripts, images   the saved copy, refreshed behind it
 *   /api/manifest           the network, or the saved copy when that fails: it
 *                           says which month the tiles are of, and the tiles are
 *                           never kept here, so they are always today's
 *   outlines, places        the saved copy, refreshed behind it
 *   downloads               not handled: whoever takes a file away to work with
 *                           wants today's, and not the one from last time
 *
 * What is NOT kept here: the background map. It is read in parts, and a part of
 * a file (206) is something Cache.put rejects outright. The page keeps those
 * itself, in a cache of its own: lib/tiles.ts. Where it has none, the map draws
 * the country, its districts and its towns from the files above.
 */

/**
 * Every cache this worker owns starts with this. On a GitHub Pages project
 * site the origin is <owner>.github.io, shared with every other project site
 * that owner has, and so is the Cache Storage — so the prefix is the only
 * thing that says which caches are ours to delete.
 */
const PREFIX = "slmap-";
// v2: the base path, and boundary URLs that end in .json.
// v3: pages are kept, and the outlines and places the map now draws from.
const VERSION = `${PREFIX}v3`;
const PAGES = `${VERSION}-pages`;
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
const HOME_URL = `${BASE}/`;

/** What the map draws from when there is nothing else. */
const MAP_DATA = [`${BASE}/api/manifest`, `${BASE}/api/outlines/adm2.json`];
/** 76 KB, for searching the villages. The page fetches it only when someone
 *  types; offline is too late for that, so the worker does it in advance. */
const VILLAGES = `${BASE}/api/places.json`;

/** How long a page may keep a reader waiting when there is a saved copy. */
const PATIENCE_MS = 4000;

/** Scripts from old versions of the site pile up: each has its own name. One
 *  version has about forty. */
const MOST_SCRIPTS = 160;

/**
 * Which strategy a request gets. Pure, and exported for tests — the routing
 * rules are the part of a service worker most likely to be quietly wrong, and
 * a wrong rule here serves a stale page forever.
 *
 * @param {string} rawUrl
 * @param {{method?: string, mode?: string, sameOrigin?: boolean}} req
 * @returns {"pass"|"shell"|"data"|"latest"|"navigate"}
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

  // Never touch another origin. What comes from there is opaque: caching it
  // burns quota and can serve a failure forever, because its status is not
  // readable.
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

  if (path.startsWith("/api/outlines/")) return "data";
  if (path === "/api/places.json") return "data";
  if (path === "/api/manifest") return "latest";
  // The boundary files, which are downloads, and what is drawn per request.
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
 * The response, without the mark that it came through a redirect.
 *
 * The GitHub Pages export puts the offline page at /offline/, and /offline
 * redirects there. A response that came through a redirect cannot answer a
 * navigation — the browser refuses it with a network error — so the offline
 * page would fail at the one moment it exists for. A fresh copy of the body
 * carries no redirect. (`cache.addAll` would store the original.)
 */
async function clean(res) {
  if (!res.redirected) return res;
  return new Response(await res.blob(), {
    status: res.status,
    statusText: res.statusText,
    headers: res.headers,
  });
}

/** Fetches `url`. An error page is not the thing that was asked for. */
async function fetchOk(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`precache: ${url} returned HTTP ${res.status}`);
  return clean(res);
}

/**
 * Fetch `url` and store it in `cache` under that same URL.
 *
 * @param {Cache} cache
 * @param {string} url
 */
async function precache(cache, url) {
  await cache.put(url, await fetchOk(url));
}

/** Only a complete answer, from this site, that worked, is worth keeping. */
const worthKeeping = (res) => res.ok && res.status === 200 && res.type !== "opaque";

async function save(cacheName, key, res) {
  try {
    await (await caches.open(cacheName)).put(key, res);
  } catch {
    // The disk is full, or storage is off. The reader still gets the answer.
  }
}

/**
 * The saved copy at once, and a new one fetched behind it for next time.
 * `done` settles when that has been stored, to keep the worker alive.
 */
function staleWhileRevalidate(request, cacheName) {
  const network = fetch(request).then(async (res) => {
    if (worthKeeping(res)) await save(cacheName, request, res.clone());
    return res;
  });
  const answer = caches
    .open(cacheName)
    .then((cache) => cache.match(request))
    .then((saved) => saved ?? network);
  return { answer, done: network.catch(() => {}) };
}

/**
 * What the server has now, however long that takes, and the saved copy only when
 * there is no good answer. The page draws from the one it came with until then,
 * so nobody is waiting.
 */
async function networkFirst(request, cacheName) {
  const saved = async () => (await caches.open(cacheName)).match(request);
  let res;
  try {
    res = await fetch(request);
  } catch (e) {
    const copy = await saved();
    if (copy) return copy;
    throw e;
  }
  if (!worthKeeping(res)) return (await saved()) ?? res;
  await save(cacheName, request, res.clone());
  return res;
}

/** The saved copy, and the network only when there is none. */
async function cacheFirst(request, cacheName) {
  const saved = await (await caches.open(cacheName)).match(request);
  if (saved) return saved;
  const res = await fetch(request);
  if (worthKeeping(res)) await save(cacheName, request, res.clone());
  return res;
}

/**
 * The name a page is kept under: its path and nothing else. ?unit=SL0206 is
 * the same document as the front page, read by the script inside it; and the
 * same page may be asked for with or without the slash at the end.
 */
const pageKey = (url) => `${new URL(url, self.location?.origin).pathname.replace(/\/+$/, "")}/`;

/** The scripts and styles a page names. Not those marked noModule, which are
 *  for browsers that are too old to have a worker. */
const assetsIn = (html) => {
  const names = html.matchAll(/<[^>]*?(?:src|href)="([^"]*\/_next\/static\/[^"]+)"[^>]*>/g);
  return [...new Set([...names].filter(([tag]) => !/ nomodule/i.test(tag)).map((m) => m[1]))];
};

/**
 * Saves a page, once the scripts and styles it names are saved. A page without
 * them is a page that does not work, and until they are here the last good
 * copy stays. The page is asking for the same files at the same moment, and
 * the browser fetches each of them once.
 */
async function savePage(key, res) {
  const html = await res.clone().text();
  const shell = await caches.open(SHELL);
  await Promise.all(
    assetsIn(html).map(async (url) => {
      if (!(await shell.match(url))) await precache(shell, url);
    }),
  );
  await save(PAGES, key, res);
}

/** Fetches a page to save it. */
const keepPage = async (url) => savePage(pageKey(url), await fetchOk(url));

const isPage = (res) =>
  worthKeeping(res) && (res.headers.get("Content-Type") ?? "").startsWith("text/html");

/**
 * A page, network first: a reader on a working connection should not be shown
 * yesterday's. When the network fails, breaks, or is so slow that the page may
 * as well not be coming, the saved copy. The offline page is the floor.
 */
function navigate(request, patience = PATIENCE_MS) {
  const key = pageKey(request.url);
  const saved = async (name) => (await caches.open(PAGES)).match(name);

  const network = fetch(request);
  const kept = network.then((res) => (isPage(res) ? savePage(key, res.clone()) : undefined));
  const enough = new Promise((resolve) => setTimeout(resolve, patience));

  const answer = (async () => {
    try {
      const res = await Promise.race([network, enough]);
      if (res && res.status < 500) return res;
      return (await saved(key)) ?? (await network);
    } catch {
      return (await saved(key)) ?? (await saved(pageKey(OFFLINE_URL))) ?? Response.error();
    }
  })();
  // A page that arrives after we stopped waiting is still kept for next time.
  return { answer, done: kept.catch(() => {}) };
}

/** The pages that are open as the worker arrives. The browser asked for them
 *  before there was a worker to see it. */
async function openPages() {
  const tabs = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  return tabs
    .filter(({ url }) => routeFor(url, { mode: "navigate" }) === "navigate")
    .map(({ url }) => new URL(url).pathname);
}

/**
 * On the first visit: the page the reader is on, the map's own page and the
 * offline page, with what they are made of, and the data the map draws from.
 * What the reader has seen of it is in the browser's own cache, so they do not
 * pay for that twice. Someone who has asked for less data does not get the
 * villages, which they have not.
 */
async function precacheAll() {
  const pages = new Set([HOME_URL, OFFLINE_URL, ...(await openPages())]);
  const data = await caches.open(DATA);
  const files = self.navigator?.connection?.saveData ? MAP_DATA : [...MAP_DATA, VILLAGES];
  // Kept in part is better than not at all; the rest comes with use.
  await Promise.allSettled([
    ...[...pages].map(keepPage),
    ...files.map((url) => precache(data, url)),
  ]);
}

/**
 * Keeps what the page has loaded, and `urls` is all of it. On a first visit
 * everything arrived before there was a worker to see it, and the script that
 * draws the map is named by no page. components/ServiceWorker.tsx sends the
 * list.
 */
async function keep(urls) {
  await Promise.all(
    urls.map(async (url) => {
      const route = routeFor(url);
      if (route === "pass" || route === "navigate") return;
      const cache = await caches.open(route === "shell" ? SHELL : DATA);
      if (!(await cache.match(url))) await precache(cache, url).catch(() => {});
    }),
  );
  // Oldest first, but never one that this page is using.
  const shell = await caches.open(SHELL);
  const scripts = (await shell.keys()).filter((r) => r.url.includes("/_next/static/"));
  const inUse = new Set(urls);
  const spare = scripts.filter((r) => !inUse.has(r.url));
  await Promise.all(
    spare.slice(0, Math.max(0, scripts.length - MOST_SCRIPTS)).map((r) => shell.delete(r)),
  );
}

self.addEventListener("install", (event) => {
  event.waitUntil(precacheAll().then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(staleCaches(keys).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("message", (event) => {
  if (Array.isArray(event.data?.keep)) event.waitUntil(keep(event.data.keep));
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const route = routeFor(request.url, {
    method: request.method,
    mode: request.mode,
    range: request.headers.has("range"),
  });

  if (route === "pass") return;

  if (route === "shell" && request.url.includes("/_next/static/")) {
    event.respondWith(cacheFirst(request, SHELL));
    return;
  }
  if (route === "latest") {
    event.respondWith(networkFirst(request, DATA));
    return;
  }
  const { answer, done } =
    route === "navigate"
      ? navigate(request)
      : staleWhileRevalidate(request, route === "shell" ? SHELL : DATA);
  event.respondWith(answer);
  event.waitUntil(done);
});

// Exported for tests; harmless in a worker.
if (typeof module !== "undefined") {
  module.exports = {
    routeFor, staleCaches, precache, precacheAll, navigate, networkFirst, keep,
    VERSION, BASE, OFFLINE_URL, PAGES, SHELL, DATA, MOST_SCRIPTS,
  };
}
