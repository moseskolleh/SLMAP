/**
 * The service worker's routing rules. ROADMAP 2.7.
 *
 * `public/sw.js` is not part of the bundle — the browser fetches it whole — so
 * it is loaded here as text and evaluated in a sandbox. The routing decision is
 * the part of a service worker most likely to be quietly wrong, and a wrong
 * rule does not throw: it serves a stale page, or a cached failure, forever.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const ORIGIN = "https://slmap.example";

const source = fs.readFileSync(path.join(__dirname, "..", "public", "sw.js"), "utf8");

interface Worker {
  routeFor: (u: string, r?: Record<string, unknown>) => string;
  staleCaches: (keys: string[]) => string[];
  precache: (cache: { put: (url: string, res: Response) => Promise<void> }, url: string) => Promise<void>;
  VERSION: string;
  BASE: string;
  OFFLINE_URL: string;
}

/**
 * Evaluate the worker as if the browser had fetched it from `scriptUrl`.
 * Omit it for a harness whose `self.location` has no href at all.
 */
function load(scriptUrl?: string, fetchImpl?: (url: string) => Promise<unknown>): Worker {
  // A fresh vm context has only the ECMAScript built-ins. URL, Response and the
  // rest are host globals that a real service worker has and this one does not,
  // so they are supplied here. Leaving URL out is not a harmless omission: the
  // worker catches a URL failure and returns "pass", so every test would go
  // green-ish against a function that was never actually running.
  const location = scriptUrl
    ? { origin: new URL(scriptUrl).origin, href: scriptUrl }
    : { origin: ORIGIN };
  const sandbox: Record<string, unknown> = {
    self: { location, addEventListener: () => {} },
    caches: { open: async () => ({}), match: async () => undefined, keys: async () => [] },
    fetch: fetchImpl ?? (async () => new Response("")),
    URL,
    Response,
    Request,
    Headers,
    module: { exports: {} as Record<string, unknown> },
  };
  vm.createContext(sandbox);
  vm.runInContext(source, sandbox);
  return (sandbox.module as { exports: Worker }).exports;
}

const { routeFor, staleCaches, VERSION } = load();

const route = (url: string, req: Record<string, unknown> = {}) => routeFor(url, req);

describe("the harness itself", () => {
  it("names a version, so activate can drop the old caches", () => {
    expect(VERSION).toMatch(/^slmap-v\d+$/);
  });

  it("actually reaches the routing logic", () => {
    // routeFor returns "pass" when anything goes wrong, which means a broken
    // sandbox would look like a worker that simply handles nothing. Pin one
    // positive result so a harness failure cannot pass for a policy decision.
    expect(route(`${ORIGIN}/api/manifest`)).not.toBe("pass");
  });
});

describe("what the worker handles", () => {
  it("caches boundary GeoJSON — the thing most worth having offline", () => {
    expect(route(`${ORIGIN}/api/boundaries/adm2.json`)).toBe("data");
    expect(route(`${ORIGIN}/api/boundaries/adm3.json`)).toBe("data");
  });

  it("caches the manifest", () => {
    expect(route(`${ORIGIN}/api/manifest`)).toBe("data");
  });

  it("caches the build output and static assets", () => {
    expect(route(`${ORIGIN}/_next/static/chunks/main.js`)).toBe("shell");
    expect(route(`${ORIGIN}/fonts/x.woff2`)).toBe("shell");
    expect(route(`${ORIGIN}/icon.png`)).toBe("shell");
  });

  it("treats a page load as a navigation, so it is network-first", () => {
    // A reader on a working connection must never be shown yesterday's map.
    expect(route(`${ORIGIN}/?place=kroo-bay`, { mode: "navigate" })).toBe("navigate");
    expect(route(`${ORIGIN}/methods/flood-frequency`, { mode: "navigate" })).toBe("navigate");
  });
});

describe("what the worker keeps its hands off", () => {
  it("passes through every other origin", () => {
    // A cross-origin response is opaque: its status cannot be read, so caching
    // one can pin a failure in place with no way to detect it.
    expect(route("https://demo-bucket.protomaps.com/v4.pmtiles")).toBe("pass");
    expect(route("https://data.example.org/flood-frequency.pmtiles")).toBe("pass");
    expect(route("https://protomaps.github.io/basemaps-assets/fonts/x.pbf")).toBe("pass");
  });

  it("passes through range requests", () => {
    // A range read is PMTiles. A 206 cannot be stored with Cache.put, and
    // pretending otherwise would silently drop every tile on the floor.
    expect(route(`${ORIGIN}/basemap.pmtiles`, { range: true })).toBe("pass");
    expect(route(`${ORIGIN}/api/boundaries/adm2.json`, { range: true })).toBe("pass");
  });

  it("passes through anything that is not a GET", () => {
    for (const method of ["POST", "PUT", "DELETE", "HEAD"]) {
      expect(route(`${ORIGIN}/api/manifest`, { method })).toBe("pass");
    }
  });

  it("passes through other API routes, which are per-request", () => {
    expect(route(`${ORIGIN}/api/og?place=bo`)).toBe("pass");
  });

  it("does not choke on a malformed URL", () => {
    expect(route("http://[::malformed")).toBe("pass");
  });
});

describe("the boundary between navigation and asset", () => {
  it("does not treat a page path as a shell asset when it is not a navigation", () => {
    // A same-origin sub-resource fetch of a page path (a prefetch, say) must
    // not land in the shell cache and start being served for navigations.
    expect(route(`${ORIGIN}/methods/flood-frequency`)).toBe("pass");
  });
});

describe("a site served under a base path, as on GitHub Pages", () => {
  // https://<owner>.github.io/SLMAP/ — one project site on an origin the owner
  // shares with all their others.
  const PAGES = "https://owner.github.io";
  const w = load(`${PAGES}/SLMAP/sw.js`);
  const at = (p: string, req: Record<string, unknown> = {}) => w.routeFor(`${PAGES}${p}`, req);

  it("reads the base from its own URL", () => {
    expect(w.BASE).toBe("/SLMAP");
    expect(w.OFFLINE_URL).toBe("/SLMAP/offline");
  });

  it("is at the root when served from the root", () => {
    expect(load(`${ORIGIN}/sw.js`).BASE).toBe("");
    expect(load().BASE).toBe("");
  });

  it("applies the same rules inside the base", () => {
    expect(at("/SLMAP/api/manifest")).toBe("data");
    expect(at("/SLMAP/api/boundaries/adm2.json")).toBe("data");
    expect(at("/SLMAP/_next/static/chunks/main.js")).toBe("shell");
    expect(at("/SLMAP/?place=kroo-bay", { mode: "navigate" })).toBe("navigate");
    expect(at("/SLMAP", { mode: "navigate" })).toBe("navigate");
    expect(at("/SLMAP/api/og?place=bo")).toBe("pass");
    expect(at("/SLMAP/api/manifest", { range: true })).toBe("pass");
  });

  it("keeps its hands off the owner's other sites on the same origin", () => {
    // Same origin, so the origin check alone would let these through.
    expect(at("/other-project/_next/static/chunks/main.js")).toBe("pass");
    expect(at("/other-project/api/manifest")).toBe("pass");
    expect(at("/_next/static/chunks/main.js")).toBe("pass");
    expect(at("/SLMAP-old/app.js")).toBe("pass");
    expect(at("/other-project/", { mode: "navigate" })).toBe("pass");
  });
});

describe("which caches an update deletes", () => {
  it("deletes this site's caches from older versions", () => {
    expect(staleCaches(["slmap-v1-shell", "slmap-v1-data"])).toEqual([
      "slmap-v1-shell",
      "slmap-v1-data",
    ]);
  });

  it("keeps the current version's caches", () => {
    expect(staleCaches([`${VERSION}-shell`, `${VERSION}-data`])).toEqual([]);
  });

  it("does not take a later version for the current one", () => {
    // "slmap-v2" is a prefix of "slmap-v20"; the separator is what tells them apart.
    expect(staleCaches([`${VERSION}0-shell`])).toEqual([`${VERSION}0-shell`]);
  });

  it("never deletes a cache it did not make", () => {
    // On github.io every project site of an owner shares one Cache Storage. The
    // first version of this worker deleted every cache not named for itself,
    // which there would have meant every other site's offline copy.
    expect(staleCaches(["workbox-precache-v2", "other-site-v1", "pages-cache"])).toEqual([]);
  });
});

describe("the precache", () => {
  /** A cache that records what was put in it. */
  const recorder = () => {
    const stored = new Map<string, Response>();
    return { stored, put: async (url: string, res: Response) => void stored.set(url, res) };
  };

  it("stores a redirected response as a clean copy, under the URL it asked for", async () => {
    // /offline → /offline/ on GitHub Pages. A Response built by hand cannot
    // claim redirected: true, so the network's answer is faked as a plain object.
    const w = load(`${ORIGIN}/SLMAP/sw.js`, async () => ({
      ok: true,
      redirected: true,
      status: 200,
      statusText: "OK",
      headers: new Headers({ "Content-Type": "text/html" }),
      blob: async () => new Blob(["<h1>You are offline</h1>"]),
    }));
    const cache = recorder();
    await w.precache(cache, w.OFFLINE_URL);

    const res = cache.stored.get("/SLMAP/offline");
    expect(res).toBeInstanceOf(Response);
    // The whole point: a response with this flag set cannot answer a navigation.
    expect(res!.redirected).toBe(false);
    expect(res!.headers.get("Content-Type")).toBe("text/html");
    expect(await res!.text()).toBe("<h1>You are offline</h1>");
  });

  it("stores a direct response as it came", async () => {
    const direct = new Response("<h1>You are offline</h1>");
    const w = load(`${ORIGIN}/sw.js`, async () => direct);
    const cache = recorder();
    await w.precache(cache, w.OFFLINE_URL);
    expect(cache.stored.get("/offline")).toBe(direct);
  });

  it("refuses to store a failure as the offline page", async () => {
    const w = load(`${ORIGIN}/sw.js`, async () => new Response("gone", { status: 404 }));
    const cache = recorder();
    await expect(w.precache(cache, w.OFFLINE_URL)).rejects.toThrow(/404/);
    expect(cache.stored.size).toBe(0);
  });
});
