/**
 * The satellite pictures, which are the one thing the map takes from another
 * site. So most of this is about when it does not: not until a reader asks,
 * and never in somebody else's page. ROADMAP 2.8.
 */
import type { Page } from "@playwright/test";

import { expect, middle, openMap, query, test } from "./fixtures";

const PICTURE = "#336622";
const TILE = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR4nGMwTlOCIwbiOAAxMwux9EKazQAAAABJRU5ErkJggg==", "base64");

/** Answers for the picture service, which the tests cannot reach, and counts
 *  what it is asked for. */
async function pictures(page: Page) {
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

const press = (page: Page, name: string) =>
  page.getByRole("group", { name: "Background" }).getByRole("button", { name }).click();
const credit = (page: Page) => page.getByRole("region", { name: "Background" }).getByRole("paragraph");

// The middle of Bo District, away from every line and name.
const BO = "?lng=-11.74&lat=7.96&z=13";

test("the pictures come when they are chosen, and not before", async ({ page }) => {
  const service = await pictures(page);
  await openMap(page, BO);
  await expect.poll(() => middle(page)).toBe("houses");
  expect(service.asked).toBe(0);
  await expect(credit(page)).toHaveCount(0);

  await press(page, "Satellite");
  await expect.poll(() => middle(page)).toBe(PICTURE);
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
  // Where the reader was, and in the link they would send.
  expect(query(page)).toEqual({ lng: "-11.7400", lat: "7.9600", z: "13.0", bg: "satellite" });
  // What the pictures are, and whose, for as long as they are there.
  await expect(credit(page)).toContainText("Not a picture of today");
  await expect(credit(page)).toContainText("EOX IT Services GmbH (Contains modified Copernicus");

  await press(page, "Map");
  await expect.poll(() => middle(page)).toBe("houses");
  expect(query(page)).not.toHaveProperty("bg");
});

test("a link opens on the pictures, with a district marked on them", async ({ page }) => {
  await pictures(page);
  await openMap(page, "?unit=SL0301&bg=hybrid");
  await expect(page.locator(".unit-readout")).toContainText("Bo");
  await expect(
    page.getByRole("button", { name: "Hybrid", pressed: true }),
  ).toBeVisible();
  expect(query(page)).toEqual({ unit: "SL0301", bg: "hybrid" });
  await expect(page.locator(".notices")).toBeEmpty();
});

test("pictures that fail are said, and come when tried again", async ({ page }) => {
  const service = await pictures(page);
  service.broken = true;
  await openMap(page, `${BO}&bg=satellite`);
  const notice = page.locator(".notices");
  await expect(notice).toContainText("Some of the satellite picture could not be loaded");
  service.broken = false;
  await notice.getByRole("button", { name: "Try again" }).click();
  await expect(notice).toBeEmpty();
  await expect.poll(() => middle(page)).toBe(PICTURE);
});

test("a reader who goes back to the map is not told about the pictures", async ({ page }) => {
  const service = await pictures(page);
  service.broken = true;
  await openMap(page, `${BO}&bg=satellite`);
  await expect(page.locator(".notices")).toContainText("satellite");
  await press(page, "Map");
  await expect.poll(() => middle(page)).toBe("houses");
  await expect(page.locator(".notices")).toBeEmpty();
});

test("somebody else's page never gets them", async ({ page }) => {
  const service = await pictures(page);
  await openMap(page, `embed/${BO}&bg=satellite`);
  await expect.poll(() => middle(page)).toBe("houses");
  expect(service.asked).toBe(0);

  // Nor does the code for it ask, and it says why.
  await openMap(page, `${BO}&bg=satellite`);
  await page.getByText("Put this map on your own page").click();
  const code = page.locator(".embed-code");
  await expect(code).toContainText("not the satellite picture");
  expect(await code.locator("textarea").inputValue()).not.toContain("bg=");
});
