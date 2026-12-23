import { expect, test as base, type Page } from "@playwright/test";

import { GROUND, INK } from "../src/lib/basemap";
import type { ResolvedManifest } from "../src/lib/manifest";
import { PALETTES } from "../src/lib/palettes";
import { smallLayer } from "./small-layer.mjs";

/**
 * A page that can reach nothing but the site, and that fails its test when
 * the site throws. `errors` is what it threw.
 */
export const test = base.extend<{ errors: string[] }>({
  context: async ({ context, baseURL }, run) => {
    const { origin } = new URL(baseURL!);
    await context.route(
      (url) => url.protocol.startsWith("http") && url.origin !== origin,
      (route) => route.abort("internetdisconnected"),
    );
    await run(context);
  },
  errors: [
    async ({ page }, run) => {
      const errors: string[] = [];
      page.on("pageerror", (e) => errors.push(e.message));
      await run(errors);
      expect(errors, "the page threw").toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };

/** Opens a view of the map and waits until its outlines are drawn. */
export async function openMap(page: Page, query = "", level: string | null = "adm2") {
  await page.goto(`./${query}`);
  await expect(page.locator(".map")).toHaveAttribute("data-ready", "true");
  if (level) await expect(page.locator(".map")).toHaveAttribute("data-drawn", level);
}

/** Moves the map as a reader would, by dragging it. */
export async function drag(page: Page, dx: number, dy: number) {
  const box = (await page.locator(".map").boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + box.height * 0.65];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx, y + dy, { steps: 6 });
  await page.waitForTimeout(120); // no flick at the end, so it stops where it is
  await page.mouse.up();
}

/** The parameters in the address bar. */
export const query = (page: Page) => Object.fromEntries(new URL(page.url()).searchParams);

export const card = (page: Page) => page.locator(".unit-readout");

export const searchBox = (page: Page) =>
  page.getByRole("combobox", { name: "Search for a place" });

/** What it found. The list of districts has options too, so not just any. */
export const found = (page: Page) => page.getByRole("listbox").getByRole("option");

/** What the middle of the map shows, by its colour. The tests' own background
 *  map is made so that this says which of its tiles is there. */
export async function middle(page: Page): Promise<string> {
  const png = (await page.locator(".map").screenshot()).toString("base64");
  const [r, g, b] = await page.evaluate(async (data) => {
    const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    const image = await createImageBitmap(new Blob([bytes]));
    const canvas = new OffscreenCanvas(1, 1).getContext("2d")!;
    canvas.drawImage(image, -Math.floor(image.width / 2), -Math.floor(image.height / 2));
    return [...canvas.getImageData(0, 0, 1, 1).data];
  }, png);
  const colour = `#${[r, g, b].map((c) => c.toString(16).padStart(2, "0")).join("")}`;
  const { land, water } = INK.light;
  const { homes, unknown } = GROUND.light;
  return (
    { [water]: "sea", [homes]: "houses", [land]: "no background", [unknown]: "no clear view" }[
      colour
    ] ?? colour
  );
}

/** In the two ends of the legend: from afar all of it is the first, and close by
 *  the square around Bo is the second. */
const TILES = smallLayer(PALETTES.diverging[0], PALETTES.diverging.at(-1)!);
/** The same with nothing in the square, where there is land and not the sea. */
const WITH_A_GAP = smallLayer(PALETTES.diverging[0]);

/**
 * A site on which a layer is ready, vegetation health if no other is named. In
 * the repository it never is: pipeline/site_layers.py makes it before a
 * deployment, and writes into the manifest what is written into it here. The
 * tiles are the tests' own, under a name that no real layer has. With `gap`,
 * there is no value around Bo.
 *
 * What it returns says what becomes of the file: it is "there", the connection
 * is "lost" on every read of it, it is "gone" from the server, or the reads of
 * its tiles are lost and only its "index" comes.
 */
export async function readyLayer(page: Page, id = "vegetation-anomaly", { gap = false } = {}) {
  const tiles = gap ? WITH_A_GAP : TILES;
  const file: { is: "there" | "lost" | "gone" | "index" } = { is: "there" };
  await page.route("**/api/manifest", async (route) => {
    const resolved = (await (await route.fetch()).json()) as ResolvedManifest;
    Object.assign(resolved.manifest.layers.find((l) => l.id === id)!, {
      status: "ready",
      url: new URL("../layers/of-the-tests.pmtiles", route.request().url()).href,
      period: "2026-11",
      updated: "2026-12-05T00:20:39Z",
    });
    await route.fulfill({ json: resolved });
  });
  await page.route("**/layers/of-the-tests.pmtiles", (route) => {
    if (file.is === "lost") return route.abort("connectionreset");
    if (file.is === "gone") return route.fulfill({ status: 404, body: "no such file" });
    const range = /^bytes=(\d+)-(\d+)$/.exec(route.request().headers().range ?? "");
    if (!range) return route.fulfill({ status: 400, body: "asked for all of it" });
    if (file.is === "index" && range[1] !== "0") return route.abort("connectionreset");
    const part = tiles.subarray(Number(range[1]), Number(range[2]) + 1);
    return route.fulfill({
      status: 206,
      contentType: "application/octet-stream",
      headers: {
        "Content-Range": `bytes ${range[1]}-${Number(range[1]) + part.length - 1}/${tiles.length}`,
        ETag: '"of-the-tests"',
      },
      body: part,
    });
  });
  return file;
}
