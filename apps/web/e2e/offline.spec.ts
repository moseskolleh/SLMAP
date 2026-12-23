import { card, expect, found, openMap, searchBox, test } from "./fixtures";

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

  // A village, which the first visit never asked for.
  await searchBox(page).fill("Mabonto");
  await expect(found(page).first()).toContainText("Mabonto");
  await found(page).first().click();
  await expect(card(page).getByRole("heading")).toHaveText("Mabonto");

  // A page that was not read before is not there, and says so.
  await page.goto("./methods/flood-frequency/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("You are offline");
  await context.setOffline(false);
  await page.getByRole("link", { name: "Try this page again" }).click();
  await expect(page.getByRole("heading", { level: 1 })).not.toHaveText("You are offline");
});
