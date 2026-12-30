/**
 * The floods in towns that reports name, as marks on the map: that they are off
 * until somebody switches them on, that they are there on every background, what a
 * tap on one opens, that a keyboard can do the same, that a link opens on a place,
 * and that the card leaves its mark in sight. Which mark stands for which places is
 * in tests/flood-marks.test.ts, and the words are in tests/floods.test.ts.
 */
import type { Page } from "@playwright/test";

import { INK } from "../src/lib/basemap";
import { townMarks } from "../src/lib/flood-marks";
import { fullPlace, type FloodPlace } from "../src/lib/floods";
import { floodList } from "../src/lib/server-data";
import {
  card,
  drag,
  expect,
  found,
  middle,
  openMap,
  PICTURE,
  pictures,
  query,
  readyLayer,
  searchBox,
  test,
} from "./fixtures";

const { places } = floodList();
const place = (id: string): FloodPlace => places.find((p) => p.id === id)!;
/** The view with a place in its middle, and all marks on it. */
const at = ({ lng, lat }: { lng: number; lat: number }, zoom: number) =>
  `?lng=${lng}&lat=${lat}&z=${zoom}&floods=all`;
const [lng, lat] = townMarks(places, []).find((m) => m.town === "Freetown")!.at;
const freetown = { lng, lat };

const panel = (page: Page) => page.getByRole("region", { name: "Reported floods", exact: true });
const show = (page: Page) => panel(page).getByRole("checkbox", { name: "Show floods reported in towns" });
const list = (page: Page) => panel(page).getByLabel("Go to a reported place");
const legend = (page: Page) => page.locator(".legend");
const title = (page: Page) => card(page).getByRole("heading");

/** Waits until the middle of the map has this colour. A map with other colours or
 *  another background is built anew, and is not there for a moment. */
const inTheMiddle = (page: Page, colour: string) =>
  expect(async () => expect(await middle(page)).toBe(colour)).toPass({ timeout: 15_000 });

/** Clicks the middle of the map, or so many pixels under it. */
async function tapMiddle(page: Page, down = 0) {
  const box = (await page.locator(".map").boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2 + down);
}

test("the marks are off until somebody switches them on, and then in the link", async ({ page }) => {
  await openMap(page);
  await expect(show(page)).not.toBeChecked();
  await expect(legend(page)).toHaveCount(0);
  await expect(list(page)).toHaveCount(0);

  await show(page).check();
  // What they are not, on the map itself, for whoever sees them.
  await expect(legend(page)).toContainText("Flood reported, 2005–");
  await expect(legend(page)).toContainText("Not a warning. A place with no mark may flood too.");
  await expect(list(page).locator("option:not([disabled])")).toHaveCount(places.length);
  expect(query(page)).toEqual({ floods: "all" });

  await show(page).uncheck();
  await expect(legend(page)).toHaveCount(0);
  expect(query(page)).toEqual({});
});

test("a mark is there on every background, from afar and close by", async ({ page }) => {
  const service = await pictures(page);
  // From afar the one in the middle is Freetown's, and stands for sixty places.
  for (const where of [at(freetown, 7.9), at(place("kroo-bay"), 15)]) {
    await openMap(page, where);
    await inTheMiddle(page, INK.light.report);
  }
  await page.emulateMedia({ colorScheme: "dark" });
  await inTheMiddle(page, INK.dark.report);
  await page.emulateMedia({ colorScheme: "light" });
  await inTheMiddle(page, INK.light.report);
  await page.getByRole("button", { name: "Hybrid" }).click();
  await inTheMiddle(page, INK.pictures.report);
  expect(service.asked).toBeGreaterThan(0);

  await show(page).uncheck();
  await inTheMiddle(page, PICTURE);
});

test("a tap goes closer to a town, and opens the reports of a place", async ({ page }) => {
  await openMap(page, at(freetown, 7.9));
  await tapMiddle(page);
  // Sixty places are behind it, so the map goes to where each has a mark.
  await expect.poll(() => Number(query(page).z)).toBeGreaterThanOrEqual(10);
  await expect(card(page)).toHaveCount(0);
  expect(query(page).floods).toBe("all");

  await openMap(page, at(place("kroo-bay"), 15));
  await tapMiddle(page);
  await expect(title(page)).toHaveText("Kroo Bay");
  await expect(card(page)).toContainText("31 July 2025.");
  await expect(page.locator(".pin")).toHaveText("Kroo Bay");
  expect(query(page)).toMatchObject({ floods: "kroo-bay" });
  expect(query(page)).not.toHaveProperty("unit");
  await expect(list(page)).toHaveValue("kroo-bay");
});

test("a mark comes before the district under it, and beside it is the district", async ({ page }) => {
  const makeni = place("makeni");
  // The mark of a town is over its name, 21 pixels up.
  for (const borders of ["", "&adm=none"]) {
    await openMap(page, at(makeni, 13) + borders, borders ? "" : "adm2");
    await tapMiddle(page, -21);
    await expect(title(page)).toHaveText("Makeni");
    await expect(card(page)).toContainText("Reported floods, ");
  }
  await openMap(page, at(makeni, 13));
  await tapMiddle(page, 60);
  await expect(title(page)).toHaveText("Bombali");
  // The marks stay, and only one card is there.
  expect(query(page)).toMatchObject({ unit: place("makeni").district, floods: "all" });
  await tapMiddle(page, -21);
  await expect(title(page)).toHaveText("Makeni");
  expect(query(page)).not.toHaveProperty("unit");
});

test("everything a tap does, the list does, and a keyboard finds the card and back", async ({
  page,
}) => {
  await openMap(page);
  await show(page).focus();
  await page.keyboard.press("Space");
  await expect(show(page)).toBeChecked();
  await list(page).selectOption("Makeni");
  await expect(title(page)).toHaveText("Makeni");
  expect(query(page)).toEqual({ floods: "makeni" });
  // Said to a screen reader, which is still at the list.
  await expect(page.locator(".map-top > [role=status]").first()).toContainText("Makeni");

  await list(page).focus();
  await page.keyboard.press("Tab");
  await expect(panel(page).getByRole("button", { name: "Read the reports: Makeni" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(title(page)).toBeFocused();
  await page.keyboard.press("Tab");
  const close = card(page).getByRole("button", { name: "Close" });
  await expect(close).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(card(page).getByRole("link").first()).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(card(page)).toHaveCount(0);
  await expect(show(page)).toBeFocused();
  expect(query(page)).toEqual({ floods: "all" });
});

test("a link opens on the reports of a place, until the reader moves away from it", async ({
  page,
}) => {
  await openMap(page, "?floods=kroo-bay");
  await expect(title(page)).toHaveText("Kroo Bay");
  await expect(page.locator(".pin")).toHaveText("Kroo Bay");
  await expect(show(page)).toBeChecked();
  expect(query(page)).toEqual({ floods: "kroo-bay" });
  // Each flood has its report behind it, on the site of whoever wrote it.
  const reports = card(page).locator(".floods li");
  await expect(reports).toHaveCount(place("kroo-bay").floods.length);
  for (const report of await reports.all()) {
    await expect(report.getByRole("link").first()).toHaveAttribute("href", /^https:\/\//);
  }

  await drag(page, 30, 10);
  await expect.poll(() => query(page)).toHaveProperty("lng");
  expect(query(page).floods).toBe("kroo-bay");
  const { width } = page.viewportSize()!;
  await drag(page, width / 2.2, 0);
  await drag(page, width / 2.2, 0);
  await expect.poll(() => query(page).floods).toBe("all");
  await expect(card(page)).toHaveCount(0);
});

test("a link that names what is not in the list, or two things, still opens", async ({ page }) => {
  await openMap(page, "?floods=atlantis");
  await expect(page.locator(".notices")).toContainText("names “atlantis”, which is not on this map");
  await expect(show(page)).toBeChecked();
  expect(query(page)).toEqual({ floods: "all" });

  // There is one card, and it is that of the flood.
  await openMap(page, "?floods=makeni&unit=SL0206&place=bo");
  await expect(card(page)).toHaveCount(1);
  await expect(title(page)).toHaveText("Makeni");
  expect(query(page)).toEqual({ floods: "makeni" });
});

test("the card says what its mark does not show", async ({ page }) => {
  for (const [id, words, hole] of [
    ["kroo-bay", "The mark shows the place, and not how far the water came.", false],
    ["lower-parsonage", "It does not show where along it the water was.", true],
    ["makeni", "The mark is in the middle of the town.", true],
  ] as const) {
    await openMap(page, `?floods=${id}`);
    await expect(title(page)).toHaveText(fullPlace(place(id)));
    await expect(card(page)).toContainText(words);
    await expect(card(page)).toContainText("There may have been more floods.");
    await expect(page.locator(hole ? ".pin.flood.near" : ".pin.flood:not(.near)")).toHaveCount(1);
  }
});

test("something else on the card leaves the marks on the map", async ({ page }) => {
  await openMap(page, "?floods=kroo-bay");
  await page.getByLabel("Go to a district").selectOption("Karene");
  await expect(title(page)).toHaveText("Karene");
  expect(query(page)).toEqual({ floods: "all", unit: "SL0502" });
  await page.getByRole("button", { name: "Show the whole country" }).click();
  await expect(card(page)).toHaveCount(0);
  expect(query(page)).toEqual({ floods: "all" });

  // And the card has its own way to the district.
  await list(page).selectOption("Makeni");
  await card(page).getByRole("button", { name: "Bombali District" }).click();
  await expect(card(page)).toContainText("SL0201");
  expect(query(page)).toEqual({ floods: "all", unit: "SL0201" });
});

test("the search finds the reports when the marks are on, and the place when not", async ({ page }) => {
  await openMap(page);
  const go = async () => {
    await searchBox(page).fill("Kroo Bay");
    await expect(found(page).first()).toContainText("Kroo Bay");
    await found(page).first().click();
    await expect(title(page)).toHaveText("Kroo Bay");
  };
  await go();
  expect(query(page)).toEqual({ place: "kroo-bay" });
  await show(page).check();
  await go();
  await expect(card(page)).toContainText("Reported floods, ");
  expect(query(page)).toEqual({ floods: "kroo-bay" });
});

test("a map of water, which leaves towns blank, leads to the reports", async ({ page }) => {
  await readyLayer(page, "water-seen");
  await openMap(page, "?layer=water-seen");
  await legend(page).getByText("Not known", { exact: true }).click();
  await legend(page).getByRole("button", { name: "Show floods reported in towns" }).click();
  await expect(show(page)).toBeChecked();
  await expect(legend(page)).toContainText("Flood reported, ");
  await expect(legend(page)).toContainText("Where water has been seen");
  expect(query(page)).toEqual({ layer: "water-seen", floods: "all" });
});

for (const [width, height] of [[360, 560], [360, 640], [390, 844], [740, 360], [1024, 600]]) {
  test(`the card leaves the mark in sight, and something of itself: ${width} by ${height}`, async ({
    page,
    isMobile,
  }) => {
    test.skip(!isMobile, "with the larger controls that a finger needs");
    await page.setViewportSize({ width, height });
    await readyLayer(page, "water-seen");
    for (const lang of ["en", "kri"]) {
      // One with a long list, and one with a note before it.
      for (const id of ["kroo-bay", "makeni"]) {
        await openMap(page, `?floods=${id}&layer=water-seen&lang=${lang}`);
        await expect(legend(page)).toBeVisible();
        await expect.poll(() => hidden(page), `${id}, ${lang}`).toEqual([]);
        const text = (await card(page).locator(".unit-body").boundingBox())!;
        expect(text.height, `the text of the card, ${id}, ${lang}`).toBeGreaterThan(75);
        // What the marks are not is there without scrolling.
        const note = lang === "en" ? "Not a warning." : "I nɔ to wɔnin.";
        await expect(legend(page).getByText(note)).toBeInViewport({ ratio: 1 });
      }
    }
  });
}

/** What lies over the mark of the chosen place or its name, or cuts them off. */
const hidden = (page: Page) =>
  page.evaluate(() => {
    const box = (selector: string) => document.querySelector(selector)!.getBoundingClientRect();
    const [name, pin, map] = [".pin.flood span", ".pin.flood", ".map"].map(box);
    // The diamond is on the point that the name is over.
    const mark = { left: name.left, right: name.right, top: name.top, bottom: pin.bottom + 10 };
    const over = [".unit-readout", ".legend", ".maplibregl-ctrl-top-right"].filter((selector) => {
      const { left, right, top, bottom } = box(selector);
      return mark.left < right && left < mark.right && mark.top < bottom && top < mark.bottom;
    });
    const inside =
      mark.left >= map.left &&
      mark.right <= map.right &&
      mark.top >= map.top &&
      mark.bottom <= map.bottom;
    return inside ? over : [...over, "the edge of the map"];
  });

test("in a frame the card is there, its links open beside the article, and it closes", async ({
  page,
}) => {
  await openMap(page, "embed/?floods=makeni");
  await expect(title(page)).toHaveText("Makeni");
  await expect(panel(page)).toHaveCount(0);
  for (const link of await page.locator(".unit-readout a, .legend a").all()) {
    await expect(link).toHaveAttribute("target", "_blank");
  }
  await expect(legend(page).getByRole("link", { name: "See the list, with sources" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open the full map" })).toHaveAttribute(
    "href",
    /\?floods=makeni$/,
  );
  await card(page).getByRole("button", { name: "Close" }).click();
  await expect(card(page)).toHaveCount(0);
  await expect(page.getByRole("region", { name: /^Map of Sierra Leone/ })).toBeFocused();
  // The marks are what whoever wrote the article wanted on it.
  await expect(legend(page)).toContainText("Flood reported, ");
});

test("the card leads to the list, and the list back to the map", async ({ page }) => {
  await openMap(page, "?floods=kroo-bay");
  await card(page).getByRole("link", { name: "Kroo Bay in the list" }).click();
  await expect(page).toHaveURL(/\/floods\/#kroo-bay$/);
  const heading = page.getByRole("heading", { name: "Kroo Bay", exact: true });
  await expect(heading).toBeInViewport();
  await page.getByRole("link", { name: "Makeni on the map" }).click();
  await expect(title(page)).toHaveText("Makeni");
  expect(query(page)).toEqual({ floods: "makeni" });
});
