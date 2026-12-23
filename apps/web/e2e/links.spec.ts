/**
 * A shared link opens on what was shared. lib/url-state.ts has the reasons.
 */
import type { Page } from "@playwright/test";

import { unpackPlaces } from "../src/lib/places";
import { card, drag, expect, found, openMap, query, searchBox, test } from "./fixtures";

test("the front page opens on the whole country, and its address stays clean", async ({ page }) => {
  await openMap(page);
  expect(query(page)).toEqual({});
  await expect(card(page)).toHaveCount(0);

  // Move it, and the address says where it is.
  await drag(page, 60, 20);
  await expect.poll(() => query(page)).toHaveProperty("lng");
  const { lng, lat, z } = query(page);
  expect(Number(lng)).toBeGreaterThan(-12.8);
  expect(Number(lng)).toBeLessThan(-11.4);
  expect(Number(lat)).toBeGreaterThan(8);
  expect(Number(lat)).toBeLessThan(9);
  expect(Number(z)).toBeGreaterThanOrEqual(6);
});

test("a link to a district names it and frames it", async ({ page }) => {
  await openMap(page, "?unit=SL0206");
  await expect(card(page).getByRole("heading")).toHaveText("Falaba");
  await expect(card(page)).toContainText("SL0206");
  await expect(page.getByLabel("Go to a district")).toHaveValue("SL0206");
  expect(query(page)).toEqual({ unit: "SL0206" });

  // Falaba is in the far north-east, and the map must have gone there.
  await drag(page, 12, 0);
  await expect.poll(() => query(page)).toHaveProperty("lng");
  const { lng, lat, z } = query(page);
  expect(Number(lng)).toBeGreaterThan(-12);
  expect(Number(lat)).toBeGreaterThan(9);
  // Closer than the whole country, which a phone shows at about 6.2.
  expect(Number(z)).toBeGreaterThan(6.6);
});

test("a link to a chiefdom opens on the chiefdoms, with their warning", async ({ page }) => {
  await openMap(page, "?unit=SL010101", "adm3");
  await expect(card(page)).toContainText("Chiefdom");
  await expect(card(page)).toContainText("No figure may be reported");
  await expect(page.getByRole("button", { name: /^Chiefdom/ })).toHaveAttribute("aria-pressed", "true");
});

test("a link to a place marks it, until the reader moves away from it", async ({ page }) => {
  await openMap(page, "?place=kroo-bay");
  await expect(card(page).getByRole("heading")).toHaveText("Kroo Bay");
  await expect(page.locator(".pin")).toHaveText("Kroo Bay");
  expect(query(page)).toEqual({ place: "kroo-bay" });

  // A small move keeps it. The link is then to this view, and the place.
  await drag(page, 30, 10);
  await expect.poll(() => query(page)).toHaveProperty("lng");
  expect(query(page).place).toBe("kroo-bay");

  const { width } = page.viewportSize()!;
  await drag(page, width / 2.2, 0);
  await drag(page, width / 2.2, 0);
  await expect.poll(() => query(page)).not.toHaveProperty("place");
  await expect(card(page)).toHaveCount(0);
});

test("the position in a link comes before the place in it", async ({ page }) => {
  // What someone shares after finding Kroo Bay and then looking at Bo.
  await openMap(page, "?lng=-11.7383&lat=7.9552&z=13&place=kroo-bay");
  await drag(page, 10, 0);
  await expect.poll(() => query(page)).not.toHaveProperty("place");
  expect(Number(query(page).lng)).toBeCloseTo(-11.74, 1);
  expect(Number(query(page).lat)).toBeCloseTo(7.96, 1);
});

test("a link to a village fetches the villages to find it", async ({ page }) => {
  const packed = await (await page.request.get("./api/places.json")).json();
  // The first one is a node, and its number is written out in full.
  const id = `n${packed.ids.find((v: unknown) => typeof v === "number")}`;
  const name = packed.names.split("\n")[packed.ids.findIndex((v: unknown) => typeof v === "number")];

  await openMap(page, `?place=${id}`);
  await expect(card(page).getByRole("heading")).toHaveText(name);
  expect(query(page)).toEqual({ place: id });
});

test.describe("a village that arrives late does not take back a reader who", () => {
  // The list of villages is 76 KB, and on a slow connection the last to come.
  // Until then the map can be used, and a reader does not have to wait for it.
  const open = async (page: Page) => {
    // Without the flight, so that where the map is does not depend on when.
    await page.emulateMedia({ reducedMotion: "reduce" });
    const villages = unpackPlaces(await (await page.request.get("./api/places.json")).json());
    const south = villages.find((p) => p.lat < 7.2)!;
    let send = () => {};
    const sent = new Promise<void>((resolve) => (send = resolve));
    await page.route("**/api/places.json", async (route) => {
      await sent;
      await route.fallback();
    });
    await openMap(page, `?place=${south.id}`);
    return { south, send };
  };
  /** Where the map is. The address only says so once a reader has moved it. */
  const where = async (page: Page) => {
    await drag(page, 12, 0);
    await expect.poll(() => query(page)).toHaveProperty("lng");
    const { lat, z } = query(page);
    return { lat: Number(lat), zoom: Number(z) };
  };

  test("has chosen a district", async ({ page }) => {
    const { south, send } = await open(page);
    await page.getByLabel("Go to a district").selectOption("SL0206");
    send();
    // It is here once the search knows it.
    await searchBox(page).fill(south.name);
    await expect(found(page).first()).toContainText(south.name);
    await searchBox(page).press("Escape");
    await expect(card(page).getByRole("heading")).toHaveText("Falaba");
    expect((await where(page)).lat).toBeGreaterThan(9);
  });

  test("has gone back to the whole country", async ({ page }) => {
    const { south, send } = await open(page);
    await page.getByRole("button", { name: "Show the whole country" }).click();
    send();
    await searchBox(page).fill(south.name);
    await expect(found(page).first()).toContainText(south.name);
    await searchBox(page).press("Escape");
    await expect(card(page)).toHaveCount(0);
    expect((await where(page)).zoom).toBeLessThan(9);
  });

  test("has moved the map", async ({ page }) => {
    const { south, send } = await open(page);
    await drag(page, 60, 20);
    await expect.poll(() => query(page)).toHaveProperty("lng");
    const before = query(page);
    send();
    // The link was about it, so it is named. The map stays where it was put.
    await expect(card(page).getByRole("heading")).toHaveText(south.name);
    await page.waitForTimeout(300);
    expect(query(page)).toEqual(before);
  });
});

test.describe("a link that makes no sense", () => {
  // The first took the whole page down: "Application error", and nothing else.
  for (const bad of ["?lat=100&lng=-12&z=9", "?lng=8.48&lat=-13.23", "?z=banana", "?lng=&lat="]) {
    test(`opens on the country: ${bad}`, async ({ page }) => {
      await openMap(page, bad);
      await expect(page.getByRole("heading", { name: "Salone Watch" })).toBeVisible();
      expect(query(page)).toEqual({});
    });
  }

  test("says so when it names a district or a place that is not on the map", async ({ page }) => {
    await openMap(page, "?unit=SL9999");
    await expect(page.locator(".notices")).toContainText("names “SL9999”, which is not on this map");
    expect(query(page)).toEqual({});

    await openMap(page, "?place=atlantis");
    await expect(page.locator(".notices")).toContainText("names “atlantis”, which is not on this map");
    await page.getByRole("status").getByRole("button", { name: "Close" }).click();
    await expect(page.locator(".notices")).not.toContainText("atlantis");
  });
});
