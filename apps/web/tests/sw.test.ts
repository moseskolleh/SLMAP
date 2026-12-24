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

import { FakeCaches } from "./cache-storage";

const ORIGIN = "https://slmap.example";

const source = fs.readFileSync(path.join(__dirname, "..", "public", "sw.js"), "utf8");

interface Worker {
  routeFor: (u: string, r?: Record<string, unknown>) => string;
  staleCaches: (keys: string[]) => string[];
  precache: (cache: { put: (url: string, res: Response) => Promise<void> }, url: string) => Promise<void>;
  precacheAll: () => Promise<void>;
  navigate: (r: Request, patience?: number) => { answer: Promise<Response>; done: Promise<void> };
  networkFirst: (r: Request, cacheName: string) => Promise<Response>;
  keep: (urls: string[]) => Promise<void>;
  VERSION: string;
  BASE: string;
  OFFLINE_URL: string;
  PAGES: string;
  SHELL: string;
  DATA: string;
  MOST_SCRIPTS: number;
}

type Fetch = (url: string | Request) => Promise<unknown>;

/** The pages that are open. None has a worker, so they have to be asked for. */
const tabs = (...urls: string[]) => ({
  matchAll: async (o?: { includeUncontrolled?: boolean }) =>
    o?.includeUncontrolled ? urls.map((url) => ({ url })) : [],
});

/**
 * Evaluate the worker as if the browser had fetched it from `scriptUrl`.
 * Omit it for a harness whose `self.location` has no href at all.
 */
function load(scriptUrl?: string, fetchImpl?: Fetch, more: Record<string, unknown> = {}): Worker {
  // A fresh vm context has only the ECMAScript built-ins. URL, Response and the
  // rest are host globals that a real service worker has and this one does not,
  // so they are supplied here. Leaving URL out is not a harmless omission: the
  // worker catches a URL failure and returns "pass", so every test would go
  // green-ish against a function that was never actually running.
  const location = scriptUrl
    ? { origin: new URL(scriptUrl).origin, href: scriptUrl }
    : { origin: ORIGIN };
  const sandbox: Record<string, unknown> = {
    self: { location, addEventListener: () => {}, clients: tabs() },
    caches: { open: async () => ({}), match: async () => undefined, keys: async () => [] },
    fetch: fetchImpl ?? (async () => new Response("")),
    URL,
    Response,
    Request,
    Headers,
    setTimeout,
    module: { exports: {} as Record<string, unknown> },
    ...more,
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
  it("caches the outlines and the places the map draws from", () => {
    expect(route(`${ORIGIN}/api/outlines/adm2.json`)).toBe("data");
    expect(route(`${ORIGIN}/api/places.json`)).toBe("data");
  });

  it("wants the latest manifest: it says which month the tiles are of", () => {
    // And the tiles are never kept, so that yesterday's copy of it would put
    // the name of one month over the colours of the next.
    expect(route(`${ORIGIN}/api/manifest`)).toBe("latest");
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
    expect(route("https://data.example.org/flood-frequency.pmtiles")).toBe("pass");
    expect(route("https://data.example.org/icon.png")).toBe("pass");
  });

  it("passes through range requests", () => {
    // A range read is PMTiles. A 206 cannot be stored with Cache.put, and
    // pretending otherwise would silently drop every tile on the floor. What
    // is kept of the background map, the page keeps: lib/tiles.ts.
    expect(route(`${ORIGIN}/sierra-leone-basemap.pmtiles`, { range: true })).toBe("pass");
    expect(route(`${ORIGIN}/api/outlines/adm2.json`, { range: true })).toBe("pass");
  });

  it("passes through anything that is not a GET", () => {
    for (const method of ["POST", "PUT", "DELETE", "HEAD"]) {
      expect(route(`${ORIGIN}/api/manifest`, { method })).toBe("pass");
    }
  });

  it("passes through the downloads, so that nobody is handed last year's file", () => {
    expect(route(`${ORIGIN}/api/boundaries/adm2.json`)).toBe("pass");
    expect(route(`${ORIGIN}/downloads/places-osm.csv`)).toBe("pass");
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
    expect(at("/SLMAP/api/manifest")).toBe("latest");
    expect(at("/SLMAP/api/outlines/adm2.json")).toBe("data");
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

// --- what a reader gets when the network is good, bad and gone ------------------

const html = (body: string, init: ResponseInit = {}) =>
  new Response(body, { headers: { "Content-Type": "text/html; charset=utf-8" }, ...init });
const gone = () => Promise.reject(new TypeError("Failed to fetch"));

/**
 * A worker on a site made of `files`, whose network can be cut. `asked` is
 * every path it went to the network for.
 */
function site(files: Record<string, () => Response | Promise<Response>>, more = {}) {
  const storage = new FakeCaches(ORIGIN);
  const net = { up: true, asked: [] as string[] };
  const worker = load(
    `${ORIGIN}/sw.js`,
    async (r) => {
      const path = new URL(typeof r === "string" ? r : r.url, ORIGIN).pathname;
      net.asked.push(path);
      if (!net.up) return gone();
      return files[path] ? files[path]() : html("not found", { status: 404 });
    },
    { caches: storage, ...more },
  );
  /** Opens a page, and waits until what follows it is done. */
  const open = async (path: string, patience?: number) => {
    const { answer, done } = worker.navigate(new Request(ORIGIN + path), patience);
    const res = await answer;
    await done;
    return { status: res.status, body: await res.text() };
  };
  return { storage, net, worker, open };
}

const SITE = {
  "/": () => html('<script src="/_next/static/a.js"></script>the map'),
  "/offline": () => html("you are offline"),
  "/districts/": () => html('<link href="/_next/static/b.css"/>the districts'),
  "/_next/static/a.js": () => new Response("a"),
  "/_next/static/b.css": () => new Response("b"),
  "/_next/static/map.js": () => new Response("map"),
  "/api/manifest": () => Response.json({}),
  "/api/outlines/adm2.json": () => Response.json({}),
  "/api/places.json": () => Response.json({}),
};

describe("after one visit", () => {
  it("the map's page is kept with its scripts, its data and the villages", async () => {
    const { storage, worker } = site(SITE);
    await worker.precacheAll();
    expect(storage.paths(worker.PAGES).sort()).toEqual(["/", "/offline/"]);
    expect(storage.paths(worker.SHELL)).toEqual(["/_next/static/a.js"]);
    expect(storage.paths(worker.DATA).sort()).toEqual([
      "/api/manifest",
      "/api/outlines/adm2.json",
      "/api/places.json",
    ]);
  });

  it("the page it began on is kept as well, and none is fetched twice", async () => {
    const { net, storage, worker } = site(SITE, {
      self: {
        location: { origin: ORIGIN, href: `${ORIGIN}/sw.js` },
        addEventListener: () => {},
        clients: tabs(`${ORIGIN}/districts/?fbclid=1#facts`, `${ORIGIN}/?unit=SL0206`),
      },
    });
    await worker.precacheAll();
    expect(storage.paths(worker.PAGES).sort()).toEqual(["/", "/districts/", "/offline/"]);
    expect(storage.paths(worker.SHELL)).toContain("/_next/static/b.css");
    expect(net.asked.filter((path) => path === "/")).toHaveLength(1);
  });

  it("a page of the owner's that is not this site is left alone", async () => {
    const asked: string[] = [];
    const w = load(
      "https://owner.github.io/SLMAP/sw.js",
      async (url) => {
        asked.push(String(url));
        return html("");
      },
      {
        self: {
          location: { origin: "https://owner.github.io", href: "https://owner.github.io/SLMAP/sw.js" },
          addEventListener: () => {},
          clients: tabs("https://owner.github.io/other-project/", "https://owner.github.io/SLMAP/about/"),
        },
        caches: new FakeCaches("https://owner.github.io"),
      },
    );
    await w.precacheAll();
    expect(asked).toContain("/SLMAP/about/");
    expect(asked.filter((url) => !url.startsWith("/SLMAP/"))).toEqual([]);
  });

  it("the villages are left out when the reader has asked to save data", async () => {
    const { net, worker } = site(SITE, {
      self: {
        location: { origin: ORIGIN, href: `${ORIGIN}/sw.js` },
        addEventListener: () => {},
        clients: tabs(),
        navigator: { connection: { saveData: true } },
      },
    });
    await worker.precacheAll();
    expect(net.asked).toContain("/api/outlines/adm2.json");
    expect(net.asked).not.toContain("/api/places.json");
  });

  it("one file that fails does not cost the rest", async () => {
    const { storage, worker } = site({ ...SITE, "/api/manifest": gone });
    await worker.precacheAll();
    expect(storage.paths(worker.PAGES)).toContain("/");
    expect(storage.paths(worker.DATA)).toContain("/api/places.json");
  });

  it("keeps the script that draws the map, which no page names", async () => {
    const { storage, worker } = site(SITE);
    await worker.keep([
      `${ORIGIN}/_next/static/map.js`,
      `${ORIGIN}/api/og?place=bo`, // drawn per request
      // Read in parts by the page. All of it would be a hundred megabytes.
      `${ORIGIN}/sierra-leone-basemap.pmtiles`,
      "https://data.example.org/flood-frequency.pmtiles", // not ours
    ]);
    expect(storage.paths(worker.SHELL)).toEqual(["/_next/static/map.js"]);
    expect(storage.paths(worker.DATA)).toEqual([]);
  });

  it("leaves out the script for browsers that are too old to have a worker", async () => {
    // Next puts it on every page, and it is 39 KB that nobody here would run.
    const { net, storage, worker } = site({
      ...SITE,
      "/": () =>
        html(
          '<link rel="stylesheet" href="/_next/static/b.css" data-precedence="next"/>' +
            '<script src="/_next/static/old.js" noModule=""></script>' +
            '<script src="/_next/static/a.js" async=""></script>the map',
        ),
    });
    await worker.precacheAll();
    expect(storage.paths(worker.SHELL).sort()).toEqual(["/_next/static/a.js", "/_next/static/b.css"]);
    expect(net.asked).not.toContain("/_next/static/old.js");
    expect(storage.paths(worker.PAGES)).toContain("/");
  });

  it("throws out the oldest scripts, but none this page is using", async () => {
    const { storage, worker } = site(SITE);
    const shell = await storage.open(worker.SHELL);
    // The first one saved is still in use: it has not changed in years.
    for (let i = 0; i < worker.MOST_SCRIPTS + 5; i++) {
      await shell.put(`/_next/static/${i}.js`, new Response(""));
    }
    await worker.keep([`${ORIGIN}/_next/static/0.js`]);
    const left = storage.paths(worker.SHELL);
    expect(left).toHaveLength(worker.MOST_SCRIPTS);
    expect(left.slice(0, 2)).toEqual(["/_next/static/0.js", "/_next/static/6.js"]);
  });
});

describe("opening a page", () => {
  it("comes from the network while there is one", async () => {
    let edition = 1;
    const { open } = site({ ...SITE, "/districts/": () => html(`edition ${edition}`) });
    expect((await open("/districts/")).body).toBe("edition 1");
    edition = 2;
    expect((await open("/districts/")).body).toBe("edition 2");
  });

  it("comes from the saved copy without one, whatever follows the question mark", async () => {
    const { net, open } = site(SITE);
    await open("/?place=kroo-bay");
    await open("/districts/");
    net.up = false;
    expect((await open("/?unit=SL0206")).body).toContain("the map");
    expect((await open("/districts")).body).toContain("the districts");
  });

  it("is the offline page when it was never saved", async () => {
    const { net, open, worker } = site(SITE);
    await worker.precacheAll();
    net.up = false;
    expect((await open("/districts/")).body).toBe("you are offline");
  });

  it("does not wait for ever when there is a saved copy", async () => {
    const files: typeof SITE = { ...SITE };
    const { open } = site(files);
    await open("/");
    let arrive = (_: Response) => {};
    const slow = new Promise<Response>((resolve) => (arrive = resolve));
    (files as Record<string, () => Response | Promise<Response>>)["/"] = () => slow;
    setTimeout(() => arrive(html("late")), 60);
    expect((await open("/", 5)).body).toContain("the map");
    // It did arrive in the end, and is what the next visit gets.
    expect((await open("/")).body).toBe("late");
  });

  it("waits for as long as it takes when there is none", async () => {
    const { open } = site({
      ...SITE,
      "/": () => new Promise((resolve) => setTimeout(() => resolve(html("late")), 40)),
    });
    expect((await open("/", 5)).body).toBe("late");
  });

  it("comes from the saved copy when the server is broken", async () => {
    let broken = false;
    const { open } = site({
      ...SITE,
      "/": () => (broken ? html("oops", { status: 503 }) : html("the map")),
    });
    await open("/");
    broken = true;
    expect(await open("/")).toEqual({ status: 200, body: "the map" });
  });

  it("says when there is no such page, and does not keep that", async () => {
    const { open, storage, worker } = site(SITE);
    expect((await open("/nowhere/")).status).toBe(404);
    expect(storage.paths(worker.PAGES)).toEqual([]);
  });

  it("does not keep a download as a page", async () => {
    const { open, storage, worker } = site(SITE);
    await open("/api/places.json");
    expect(storage.paths(worker.PAGES)).toEqual([]);
  });

  it("is not saved without its scripts: the last copy that works stays", async () => {
    const files: Record<string, () => Response | Promise<Response>> = { ...SITE };
    const { net, open } = site(files);
    await open("/");
    // A new version of the site, and the connection drops half way through.
    files["/"] = () => html('<script src="/_next/static/new.js"></script>the new map');
    files["/_next/static/new.js"] = gone;
    expect((await open("/")).body).toContain("the new map");
    net.up = false;
    expect((await open("/")).body).toContain("a.js");
  });
});

describe("the manifest", () => {
  const MANIFEST = `${ORIGIN}/api/manifest`;
  /** A site with one, a visit to it, and the next answer that the page gets. */
  async function visited() {
    const files: Record<string, () => Response | Promise<Response>> = {
      ...SITE,
      "/api/manifest": () => Response.json("October"),
    };
    const it = site(files);
    await it.worker.precacheAll();
    const answer = async () =>
      (await it.worker.networkFirst(new Request(MANIFEST), it.worker.DATA)).json();
    return { ...it, files, answer };
  }

  it("is the one that the server has now, and that is the one that is kept", async () => {
    const { files, net, answer } = await visited();
    files["/api/manifest"] = () => Response.json("November");
    expect(await answer()).toBe("November");
    net.up = false;
    expect(await answer()).toBe("November");
  });

  it("is the saved one when there is no connection, or the server is broken", async () => {
    const { files, net, answer } = await visited();
    files["/api/manifest"] = () => html("oops", { status: 503 });
    expect(await answer()).toBe("October");
    net.up = false;
    expect(await answer()).toBe("October");
  });

  it("is a failure when there is neither, and not something else", async () => {
    const { net, worker } = site(SITE);
    net.up = false;
    await expect(worker.networkFirst(new Request(MANIFEST), worker.DATA)).rejects.toThrow();
  });
});
