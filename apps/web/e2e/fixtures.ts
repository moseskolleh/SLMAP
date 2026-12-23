import { expect, test as base, type Page } from "@playwright/test";

import { GROUND, INK } from "../src/lib/basemap";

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
  return (
    { [water]: "sea", [GROUND.light.homes]: "houses", [land]: "no background" }[colour] ?? colour
  );
}
