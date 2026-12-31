import { card, expect, found, middle, openMap, searchBox, test } from "./fixtures";
import { SHELF } from "../src/lib/tiles";

test.use({ serviceWorkers: "allow" });

/** Everything this page has loaded is in the worker's caches, and the villages. */
const allKept = () =>
  Promise.all([
    ...performance
      .getEntriesByType("resource")
      .map((e) => e.name)
      .filter((url) => url.startsWith(location.origin) && /_next\/static|\/api\//.test(url)),
    `${location.pathname}api/places.json`,
  ].map((url) => caches.match(url))).then((found) => found.length > 5 && found.every(Boolean));

test("after one visit the map works without a connection", async ({ page, context }) => {
  await openMap(page);
  await expect.poll(() => page.evaluate(allKept)).toBe(true);
  await context.setOffline(true);

  // Another link than the one that was opened, as if from a message.
  await openMap(page, "?unit=SL0206");
  await expect(card(page).getByRole("heading")).toHaveText("Falaba");
  await expect(page.locator(".notices")).toContainText("You are offline");

  // The reported floods, which are in the page itself.
  await openMap(page, "?floods=makeni");
  await expect(card(page)).toContainText("Reported floods, ");

  // A village, which the first visit never asked for.
  await searchBox(page).fill("Mabonto");
  await expect(found(page).first()).toContainText("Mabonto");
  await found(page).first().click();
  await expect(card(page).getByRole("heading")).toHaveText("Mabonto");

  // A page that was not read before is not there, and says so, at its address.
  await page.getByRole("link", { name: /Flood frequency/ }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("You are offline");
  await expect(page).toHaveURL(/\/methods\/flood-frequency\/$/);
  await context.setOffline(false);
  await page.getByRole("link", { name: "Try this page again" }).click();
  await expect(page.getByRole("heading", { level: 1 })).not.toHaveText("You are offline");
});

test("a page that has been read is there without a connection", async ({ page, context }) => {
  const heading = page.getByRole("heading", { level: 1 });
  const kept = () => page.evaluate(() => caches.match(location.pathname).then(Boolean));

  // The first one, opened from a search or a message, was here before the
  // worker was.
  await page.goto("./districts/SL0402/");
  await expect(heading).toHaveText(/^Western Area Urban/);
  await expect.poll(kept).toBe(true);
  // One that a link in the site leads to. The map's own scripts are kept once
  // the worker has been told of them, and on a busy machine that takes a while.
  await openMap(page);
  await expect.poll(() => page.evaluate(allKept)).toBe(true);
  await page.getByRole("link", { name: "About this site" }).click();
  await expect(heading).toHaveText(/^About/);
  await expect.poll(kept).toBe(true);
  await context.setOffline(true);

  await page.reload();
  await expect(heading).toHaveText(/^About/);
  await page.goto("./districts/SL0402/");
  await expect(heading).toHaveText(/^Western Area Urban/);
  // By the link again, which now finds no network.
  await openMap(page);
  await page.getByRole("link", { name: "About this site" }).click();
  await expect(heading).toHaveText(/^About/);
});

test("what was looked at of the background map is there without a connection", async ({
  page,
  context,
}) => {
  const bo = "?lng=-11.74&lat=7.96&z=13";
  await openMap(page, bo);
  await expect.poll(() => middle(page)).toBe("houses");
  await expect.poll(() => page.evaluate(allKept)).toBe(true);
  // Its index, the tiles of this view, and one with the whole country.
  const parts = (shelf: string) =>
    caches.open(shelf).then(async (kept) => (await kept.keys()).length);
  await expect.poll(() => page.evaluate(parts, SHELF)).toBe(3);
  await context.setOffline(true);

  await openMap(page, bo);
  await expect.poll(() => middle(page)).toBe("houses");
  // Kabala, which was never looked at, has the country's own tile under it.
  await openMap(page, "?lng=-11.55&lat=9.58&z=13");
  await expect.poll(() => middle(page)).toBe("sea");
});
