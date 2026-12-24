/**
 * A new month of a layer, published while readers have the last one. The file
 * keeps its name, and so does its address, so everything that a browser or the
 * service worker has kept is a chance to put the name of one month over the
 * colours of another.
 */
import http from "node:http";
import type { AddressInfo } from "node:net";
import { expect, test as base } from "@playwright/test";

import { PALETTES } from "../src/lib/palettes";
import { middle, openMap } from "./fixtures";
import { smallLayer } from "./small-layer.mjs";

const [BROWN, GREEN] = [PALETTES.diverging[0], PALETTES.diverging.at(-1)!];
/** One colour all over, in a file that is longer than what is read of it at
 *  first, as every real one is. */
const file = (colour: string) => Buffer.concat([smallLayer(colour, colour), Buffer.alloc(50_000)]);
const OCTOBER = { period: "2026-10", generated: "2026-11-14T06:00:00Z", tiles: file(BROWN) };
const NOVEMBER = { period: "2026-11", generated: "2026-12-14T06:00:00Z", tiles: file(GREEN) };

const LAYER = "vegetation-anomaly";
const NO_DATE = '"generated":null';

/** The manifest of a release, as pipeline/site_layers.py makes it. The one that
 *  the scripts carry and the one at /api/manifest are written the same way. */
function released(text: string, { period, generated }: typeof OCTOBER, origin: string): string {
  const [before, after] = text
    .replace(NO_DATE, `"generated":"${generated}"`)
    .split(`"id":"${LAYER}"`);
  if (after === undefined) throw new Error("this is not the manifest");
  return `${before}"id":"${LAYER}"${after
    .replace('"status":"pending"', '"status":"ready"')
    .replace('"url":null', `"url":"${origin}/layers/${LAYER}.pmtiles"`)
    .replace('"updated":null', `"updated":"${generated}","period":"${period}"`)}`;
}

/**
 * The site of the other tests, with a release of this layer on it. `now` is that
 * release, and `worker` whether the service worker is the one from before the
 * manifest came from the network first. `manifest` is what the manifest is
 * still of, when it comes later than the tiles.
 */
interface Release {
  now: typeof OCTOBER;
  manifest?: typeof OCTOBER;
  worker: "as it is" | "from before";
}

// Not the test of fixtures.ts, which stands between the page and the network:
// that switches off the browser's own cache, and what is in there is half of
// what can go wrong here.
const test = base.extend<{ release: Release; errors: string[] }>({
  // The pages were written when no layer was ready, and the scripts here say
  // that one is. React minds, and draws them again. On the real site both are
  // from the same build.
  errors: [
    async ({ page }, run) => {
      const errors: string[] = [];
      page.on("pageerror", (e) => {
        if (!/React error #418/.test(e.message)) errors.push(e.message);
      });
      await run(errors);
      expect(errors, "the page threw").toEqual([]);
    },
    { auto: true },
  ],
  release: async ({}, run) => {
    await run({ now: OCTOBER, worker: "as it is" });
  },
  baseURL: async ({ baseURL, release }, run) => {
    const site = new URL(baseURL!);
    /** The scripts with the manifest in them. Their names change with it. */
    const carriers = new Set<string>();

    const answer = async (req: http.IncomingMessage, res: http.ServerResponse) => {
      const { now } = release;
      const name = `.${now.period}.js`;
      if (req.url === `/layers/${LAYER}.pmtiles`) return tiles(req, res, now.tiles);

      const range = req.headers.range;
      const upstream = await fetch(new URL(req.url!.replace(name, ".js"), site), {
        headers: range ? { range } : {},
        redirect: "manual",
      });
      let body: Buffer | string = Buffer.from(await upstream.arrayBuffer());
      const type = upstream.headers.get("content-type") ?? "";
      if (type.startsWith("text/html")) {
        body = body.toString();
        for (const [script] of body.matchAll(/static\/chunks\/[\w./-]+\.js/g)) {
          if (carriers.has(script)) continue;
          const source = await (await fetch(new URL(`_next/${script}`, site))).text();
          if (source.includes(NO_DATE)) carriers.add(script);
        }
        for (const script of carriers) body = body.replaceAll(script, script.replace(/\.js$/, name));
      } else if (req.url!.endsWith(name) || req.url!.endsWith("/api/manifest")) {
        body = released(body.toString(), release.manifest ?? now, `http://${req.headers.host}`);
      } else if (req.url!.endsWith("/sw.js") && release.worker === "from before") {
        body = body.toString();
        expect(body).toContain('return "latest"');
        body = body.replace('return "latest"', 'return "data"');
      }
      const headers: Record<string, string> = { "Cache-Control": "max-age=0" };
      for (const h of ["content-type", "content-range", "location"]) {
        const value = upstream.headers.get(h);
        if (value) headers[h] = value;
      }
      res.writeHead(upstream.status, headers);
      res.end(body);
    };

    const server = http.createServer((req, res) => {
      answer(req, res).catch((e: unknown) => res.destroy(e as Error));
    });
    await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
    await run(`http://127.0.0.1:${(server.address() as AddressInfo).port}${site.pathname}`);
    server.closeAllConnections();
    server.close();
  },
});

/**
 * As GitHub Pages sends a file: a part of it, or all of it to a browser that
 * wants the part only if the file is still the one that it has parts of.
 *
 * When a browser says so depends on what it has kept, and changes with its
 * version. So the start of the new file is treated here as if it always did,
 * until it asks past what it has kept.
 */
function tiles(req: http.IncomingMessage, res: http.ServerResponse, file: Buffer) {
  const etag = `"${file === OCTOBER.tiles ? "october" : "november"}"`;
  const headers = { ETag: etag, "Cache-Control": "max-age=0", "Accept-Ranges": "bytes" };
  const wanted = /^bytes=(\d+)-(\d+)$/.exec(req.headers.range ?? "");
  const condition = req.headers["if-range"];
  const hasTheOld =
    file === NOVEMBER.tiles && wanted?.[1] === "0" && req.headers["cache-control"] !== "no-cache";
  if (!wanted || hasTheOld || (condition && condition !== etag)) {
    res.writeHead(200, { ...headers, "Content-Length": file.length });
    return res.end(file);
  }
  const start = Number(wanted[1]);
  const part = file.subarray(start, Number(wanted[2]) + 1);
  res.writeHead(206, {
    ...headers,
    "Content-Length": part.length,
    "Content-Range": `bytes ${start}-${start + part.length - 1}/${file.length}`,
  });
  return res.end(part);
}

test.use({ serviceWorkers: "allow" });

const BO = `?lng=-11.74&lat=7.96&z=13&layer=${LAYER}`;

/** Which month the middle of the map has the colour of. */
const month = async (page: Parameters<typeof middle>[0]) => {
  const rgb = /^#(..)(..)..$/.exec(await middle(page));
  if (!rgb) return "none";
  return parseInt(rgb[1], 16) > parseInt(rgb[2], 16) ? "October" : "November";
};

for (const worker of ["as it is", "from before"] as const) {
  test(`a reader who comes back gets the new month and its name, with the worker ${worker}`, async ({
    context,
    page,
    release,
  }) => {
    release.worker = worker;
    // In a tab of its own. The same address again in the same tab is a reload,
    // for which a browser does not go by what it has.
    const lastTime = await context.newPage();
    await openMap(lastTime, BO);
    await expect(lastTime.locator(".legend")).toContainText("October 2026");
    await expect.poll(() => month(lastTime)).toBe("October");
    // The worker is there, and has what the first visit needed.
    const kept = () => caches.match(`${location.pathname}api/manifest`).then(Boolean);
    await expect.poll(() => lastTime.evaluate(kept)).toBe(true);
    await lastTime.evaluate(() => navigator.serviceWorker.ready.then(() => {}));
    await lastTime.close();

    release.now = NOVEMBER;
    await page.addInitScript(() => {
      const said = ((window as unknown as { said: string[] }).said = [] as string[]);
      new MutationObserver(() => {
        const month = /[A-Z][a-z]+ 20\d\d/.exec(document.querySelector(".legend")?.textContent ?? "");
        if (month && said.at(-1) !== month[0]) said.push(month[0]);
      }).observe(document, { subtree: true, childList: true, characterData: true });
    });
    const answered = page.waitForResponse("**/api/manifest");
    await openMap(page, BO);
    await expect.poll(() => month(page)).toBe("November");
    const { manifest } = (await (await answered).json()) as { manifest: { generated: string } };
    expect(manifest.generated).toBe((worker === "as it is" ? NOVEMBER : OCTOBER).generated);
    // Not even for a moment does it have the old name, whoever sent the manifest.
    await page.waitForTimeout(500);
    const said = () => (window as unknown as { said: string[] }).said;
    expect(await page.evaluate(said)).toEqual(["November 2026"]);
    await expect(page.locator(".notices")).toBeEmpty();
  });
}

test("a page that is open takes the new month's name with its tiles", async ({ page, release }) => {
  await openMap(page, BO);
  const legend = page.locator(".legend");
  await expect(legend).toContainText("October 2026");
  await expect.poll(() => month(page)).toBe("October");

  release.now = NOVEMBER;
  // From further away it needs another tile, and that is of the new file.
  for (let i = 0; i < 5; i++) await page.getByRole("button", { name: "Zoom out" }).click();
  await expect(legend).toContainText("November 2026");
  // Close by again, where it had October's.
  for (let i = 0; i < 5; i++) await page.getByRole("button", { name: "Zoom in" }).click();
  await expect.poll(() => month(page)).toBe("November");
  await expect(page.locator(".notices")).toBeEmpty();
});

test("the months are not mixed on the map while the manifest is late", async ({ page, release }) => {
  await openMap(page, BO);
  await expect.poll(() => month(page)).toBe("October");
  release.now = NOVEMBER;
  release.manifest = OCTOBER;
  for (let i = 0; i < 5; i++) await page.getByRole("button", { name: "Zoom out" }).click();
  await expect.poll(() => month(page)).toBe("November");
  // Where it had October's tile, there is November's now.
  for (let i = 0; i < 5; i++) await page.getByRole("button", { name: "Zoom in" }).click();
  await expect.poll(() => month(page)).toBe("November");
  await expect(page.locator(".legend")).toContainText("October 2026");
});
