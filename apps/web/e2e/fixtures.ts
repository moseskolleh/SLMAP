import { expect, test as base, type Page } from "@playwright/test";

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

/**
 * The smallest file that is a PMTiles archive: a header and an empty index. As
 * a background it draws nothing, and it loads, which is what is being tested.
 */
export function emptyTiles(): Buffer {
  const file = Buffer.alloc(128);
  file.write("PMTiles", 0, "latin1");
  file.writeUInt8(3, 7);
  file.writeBigUInt64LE(127n, 8); // the index starts after the header
  file.writeBigUInt64LE(1n, 16); // and is one byte: no entries
  file.writeUInt8(1, 97); // nothing is compressed
  file.writeUInt8(1, 98);
  file.writeUInt8(1, 99); // vector tiles
  file.writeUInt8(14, 101); // from zoom 0 to 14
  [-134, 68, -102, 101].forEach((v, i) => file.writeInt32LE(v * 1e6, 102 + i * 4));
  return file;
}
