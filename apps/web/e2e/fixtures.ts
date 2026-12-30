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

/** The pixels along the square in the middle of the map that is looked at. */
const LOOK = 24;

/** Red, green and blue of each of them. */
export async function pixelsInTheMiddle(page: Page): Promise<number[][]> {
  return amid(page, await page.locator(".map").screenshot(), LOOK);
}

/** What the ramp of the legend ends in, on the right, as it is on the screen: close to the
 *  end, since a few pixels before it the colour is another already, and clear of its line. */
export async function endOfTheLegend(page: Page): Promise<number[]> {
  const { x, y, width, height } = (await page.locator(".ramp").boundingBox())!;
  const clip = { x: x + width - 3, y: y + height / 2 - 1, width: 2, height: 2 };
  return (await amid(page, await page.screenshot({ clip }), 2))[0];
}

/** The pixels amid a picture, so many to a side. */
function amid(page: Page, picture: Buffer, side: number): Promise<number[][]> {
  return page.evaluate(
    async ([data, side]) => {
      const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
      const image = await createImageBitmap(new Blob([bytes]));
      const canvas = new OffscreenCanvas(side, side).getContext("2d")!;
      const from = (whole: number) => Math.floor(whole / 2) - side / 2;
      canvas.drawImage(image, -from(image.width), -from(image.height));
      const { data: rgba } = canvas.getImageData(0, 0, side, side);
      return Array.from({ length: side * side }, (_, i) => [...rgba.slice(i * 4, i * 4 + 3)]);
    },
    [picture.toString("base64"), side] as const,
  );
}

/** What the middle of the map shows, by its colour. The tests' own background
 *  map is made so that this says which of its tiles is there. */
export async function middle(page: Page, theme: "light" | "dark" = "light"): Promise<string> {
  const pixels = await pixelsInTheMiddle(page);
  const hex = (rgb: number[]) => `#${rgb.map((c) => c.toString(16).padStart(2, "0")).join("")}`;
  const { land, water } = INK[theme];
  const { homes, unknown } = GROUND[theme];

  // Lines are a few pixels wide, so the ground is there between them.
  const line = [1, 3, 5].map((i) => parseInt(unknown.slice(i, i + 2), 16));
  const near = pixels.filter((p) => p.every((c, i) => Math.abs(c - line[i]) < 24)).length;
  const between = pixels.filter((p) => hex(p) === homes || hex(p) === land).length;
  if (near > pixels.length / 20 && between > pixels.length / 4) return "no clear view";

  const colour = hex(pixels[(LOOK * LOOK) / 2 + LOOK / 2]);
  return { [water]: "sea", [homes]: "houses", [land]: "no background" }[colour] ?? colour;
}

/** All that lies on the map. */
const OVER = ".unit-readout, .notices, .legend, .pin, .maplibregl-control-container";

/** Where on the map a colour is, in pixels from its top left corner, also under what
 *  lies on the map. Letters are thin, and most of their colour is a little off. */
export async function spots(
  page: Page,
  colour: string,
  { letters = false } = {},
): Promise<[x: number, y: number][]> {
  const picture = await page.locator(".map").screenshot({
    scale: "css",
    style: `${OVER} { visibility: hidden !important; }`,
  });
  return page.evaluate(
    async ([data, colour, off]) => {
      const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
      const image = await createImageBitmap(new Blob([bytes]));
      const { width, height } = image;
      const canvas = new OffscreenCanvas(width, height).getContext("2d")!;
      canvas.drawImage(image, 0, 0);
      const { data: rgba } = canvas.getImageData(0, 0, width, height);
      const rgb = [1, 3, 5].map((i) => parseInt(colour.slice(i, i + 2), 16));
      return Array.from({ length: width * height }, (_, i) => i)
        .filter((i) => rgb.every((c, at) => Math.abs(rgba[i * 4 + at] - c) < off))
        .map((i): [number, number] => [i % width, Math.floor(i / width)]);
    },
    [picture.toString("base64"), colour, letters ? 80 : 12] as const,
  );
}

/** The one colour that the satellite pictures have in the tests. */
export const PICTURE = "#336622";
const TILE = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR4nGMwTlOCIwbiOAAxMwux9EKazQAAAABJRU5ErkJggg==", "base64");

/** Answers for the picture service, which the tests cannot reach, and counts
 *  what it is asked for. */
export async function pictures(page: Page) {
  const service = { asked: 0, broken: false };
  await page.route("https://tiles.maps.eox.at/**", (route) => {
    service.asked += 1;
    if (service.broken) return route.abort();
    return route.fulfill({
      body: TILE,
      contentType: "image/png",
      headers: { "Access-Control-Allow-Origin": "*" },
    });
  });
  return service;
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
      period: { "water-seen": "2015-2025", "water-in-rains": "2018-2026" }[id] ?? "2026-11",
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
