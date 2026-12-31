/**
 * What a machine can find of what stands in the way of people who use a
 * keyboard, a screen reader or large type: axe, on every kind of page and every
 * state of the map, light and dark. It finds perhaps a third of what is wrong,
 * and the tests by keyboard in the other files find some more. ROADMAP 2.6.
 */
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

import { card, expect, found, openMap, readyLayer, searchBox, test } from "./fixtures";

async function check(page: Page, what: string) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  const told = violations.flatMap((v) =>
    v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}\n    ${n.failureSummary}`),
  );
  expect(told, what).toEqual([]);
}

const PAGES = [
  "districts/",
  "districts/SL0402/",
  "methods/",
  "methods/places/",
  "methods/water-seen/",
  "methods/water-in-rains/",
  "methods/flood-frequency/",
  "methods/reported-floods/",
  "methods/vegetation-anomaly/",
  "floods/",
  "data/",
  "about/",
  "offline/",
  "nowhere/",
];

for (const colorScheme of ["light", "dark"] as const) {
  test.describe(`in ${colorScheme} colours`, () => {
    test.use({ colorScheme });

    test("the text pages", async ({ page }) => {
      for (const path of PAGES) {
        await page.goto(`./${path}`);
        await check(page, path);
      }
    });

    test("the map, as it opens", async ({ page }) => {
      await openMap(page);
      await check(page, "the whole country");
    });

    test("the map, with a district chosen", async ({ page }) => {
      await openMap(page, "?unit=SL0206");
      await expect(card(page)).toBeVisible();
      await check(page, "a district");
    });

    test("the map, over the satellite pictures", async ({ page }) => {
      await openMap(page, "?bg=hybrid");
      await check(page, "over the pictures");
    });

    test("the map, with a layer of data on it", async ({ page }) => {
      await readyLayer(page);
      await openMap(page, "?layer=vegetation-anomaly");
      const legend = page.locator(".legend");
      await expect(legend).toBeVisible();
      await check(page, "a layer");
      await legend.getByText("No clear view", { exact: true }).click();
      await check(page, "a layer, and what it means where there is none of it");
      await openMap(page, "embed/?layer=vegetation-anomaly");
      await expect(legend).toBeVisible();
      await check(page, "a layer in a frame");
    });

    test("the map, with the floods that reports name", async ({ page }) => {
      await openMap(page, "?floods=all");
      await expect(page.locator(".legend")).toBeVisible();
      await check(page, "the marks");
      await openMap(page, "?floods=makeni&lang=kri&bg=hybrid");
      await expect(card(page)).toBeVisible();
      await check(page, "the reports of a town, over the pictures");
      await openMap(page, "embed/?floods=kroo-bay");
      await expect(card(page)).toBeVisible();
      await check(page, "the reports of a place, in a frame");
    });

    test("the map, with a chiefdom chosen, in Krio", async ({ page }) => {
      await openMap(page, "?unit=SL020601&lang=kri", "adm3");
      await expect(card(page)).toBeVisible();
      await check(page, "a chiefdom");
    });

    test("the search, with something found and with nothing", async ({ page }) => {
      await openMap(page);
      await searchBox(page).fill("kono");
      await expect(found(page).first()).toBeVisible();
      await check(page, "found");
      await searchBox(page).fill("qqqqqq");
      await expect(page.locator(".search-results")).toContainText("Nothing called");
      await check(page, "nothing found");
    });

    test("the map in a frame, and the code for it", async ({ page }) => {
      await page.goto("./embed/?unit=SL0206");
      await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
      await check(page, "the frame");
      await openMap(page);
      await page.getByText("Put this map on your own page").click();
      await check(page, "the code");
    });
  });
}
