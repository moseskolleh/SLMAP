import type { Page } from "@playwright/test";

import { card, drag, expect, middle, openMap, query, test } from "./fixtures";

/** Clicks the map below its middle, where no card covers it. */
async function tap(page: Page) {
  const box = (await page.locator(".map").boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height * 0.7);
}

test("a tap on a district says which it is, and a tap on the sea lets go", async ({ page }) => {
  // Bo District fills the middle of this view.
  await openMap(page, "?lng=-11.74&lat=7.96&z=9");
  await tap(page);
  await expect(card(page).getByRole("heading")).toHaveText("Bo");
  await expect(page.getByLabel("Go to a district")).toHaveValue("SL0301");
  expect(query(page).unit).toBe("SL0301");

  await openMap(page, "?lng=-13.35&lat=7.6&z=10&unit=SL0301");
  await tap(page);
  await expect(card(page)).toHaveCount(0);
  expect(query(page)).not.toHaveProperty("unit");
});

test("everything a tap does, the list does: no pointer needed", async ({ page }) => {
  await openMap(page);
  const list = page.getByLabel("Go to a district");
  await expect(list.locator("option:not([disabled])")).toHaveCount(16);
  await expect(list.locator("optgroup").first()).toHaveAttribute("label", "Eastern Province");

  await list.selectOption("Karene");
  await expect(card(page).getByRole("heading")).toHaveText("Karene");
  expect(query(page)).toEqual({ unit: "SL0502" });

  await card(page).getByRole("button", { name: "Close" }).click();
  await expect(card(page)).toHaveCount(0);
  expect(query(page)).toEqual({});
});

test("choosing another level of boundary draws it", async ({ page }) => {
  await openMap(page, "?unit=SL0301");
  await page.getByRole("button", { name: /^Province/ }).click();
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm1");
  // Bo is a district. With provinces on the map it is not there to be marked.
  await expect(card(page)).toHaveCount(0);
  expect(query(page)).toEqual({ adm: "adm1" });

  await page.getByRole("button", { name: "None" }).click();
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "");
  expect(query(page)).toEqual({ adm: "none" });
});

test("the background map is drawn, and past its edge the coarser tile", async ({ page }) => {
  // Bo, which the tests' map has close by. "no background" here means that the
  // build was not told there is one: see playwright.config.ts.
  await openMap(page, "?lng=-11.74&lat=7.96&z=13");
  await expect.poll(() => middle(page)).toBe("houses");
  // Makali, which it has only from afar.
  await openMap(page, "?lng=-11.66&lat=8.63&z=13");
  await expect.poll(() => middle(page)).toBe("sea");
  await expect(page.locator(".notices")).toBeEmpty();
});

test("a background map that fails is said, and comes when tried again", async ({ page }) => {
  let broken = true;
  await page.route(/\.pmtiles$/, (route) => (broken ? route.abort() : route.fallback()));
  await openMap(page, "?lng=-11.74&lat=7.96&z=13");
  const notice = page.locator(".notices");
  await expect(notice).toContainText("The background map is not loading");
  expect(await middle(page)).toBe("no background");
  // pmtiles remembers that it failed. This is the test that it is made to forget.
  broken = false;
  await notice.getByRole("button", { name: "Try again" }).click();
  await expect(notice).toBeEmpty();
  await expect.poll(() => middle(page)).toBe("houses");
});

test("boundaries that fail are said, and come when tried again", async ({ page }) => {
  let broken = true;
  await page.route("**/api/outlines/*", (route) => (broken ? route.abort() : route.fallback()));
  await openMap(page, "", null);
  const notice = page.locator(".notices");
  await expect(notice).toContainText("The boundaries could not be loaded");
  broken = false;
  await notice.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
  await expect(notice).not.toContainText("boundaries");
});

test("the button with the house goes back to the whole country", async ({ page }) => {
  await openMap(page, "?place=bo");
  await drag(page, 20, 20);
  await expect.poll(() => query(page)).toHaveProperty("lng");
  await page.getByRole("button", { name: "Show the whole country" }).click();
  await expect.poll(() => query(page)).toEqual({});
  await expect(card(page)).toHaveCount(0);
});

test("the map can be moved from the keyboard", async ({ page }) => {
  await openMap(page, "?lng=-11.74&lat=7.96&z=10");
  const map = page.getByRole("region", { name: /^Map of Sierra Leone/ });
  await map.focus();
  await page.keyboard.press("ArrowUp");
  await expect.poll(() => Number(query(page).lat)).toBeGreaterThan(7.97);
});

test("a layer that is not ready is described, and not offered as a button", async ({ page }) => {
  await openMap(page);
  const layers = page.getByRole("region", { name: "Layers" });
  await expect(layers.getByRole("listitem")).toHaveCount(4);
  await expect(layers.getByRole("button")).toHaveCount(0);
  await expect(layers.getByRole("link", { name: /Flood frequency/ })).toBeVisible();
});
