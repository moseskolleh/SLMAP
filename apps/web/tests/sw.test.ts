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
// A fresh vm context has only the ECMAScript built-ins. URL, Response and the
// rest are host globals that a real service worker has and this one does not,
// so they are supplied here. Leaving URL out is not a harmless omission: the
// worker catches a URL failure and returns "pass", so every test would go
// green-ish against a function that was never actually running.
const sandbox: Record<string, unknown> = {
  self: { location: { origin: ORIGIN }, addEventListener: () => {} },
  caches: { open: async () => ({}), match: async () => undefined, keys: async () => [] },
  fetch: async () => new Response(""),
  URL,
  Response,
  Request,
  Headers,
  module: { exports: {} as Record<string, unknown> },
};
vm.createContext(sandbox);
vm.runInContext(source, sandbox);

const { routeFor, VERSION } = (
  sandbox.module as {
    exports: { routeFor: (u: string, r?: Record<string, unknown>) => string; VERSION: string };
  }
).exports;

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
    expect(route(`${ORIGIN}/api/boundaries/adm2`)).toBe("data");
    expect(route(`${ORIGIN}/api/boundaries/adm3`)).toBe("data");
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
    expect(route(`${ORIGIN}/api/boundaries/adm2`, { range: true })).toBe("pass");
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
