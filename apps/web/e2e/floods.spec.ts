/**
 * The floods in towns that reports name, as marks on the map: that they are off
 * until somebody switches them on, that they are there on every background, what a
 * tap on one opens, that a keyboard can do the same, that a link opens on a place,
 * and that nothing on the map lies on a mark. Which mark stands for which places is
 * in tests/flood-marks.test.ts, and the words are in tests/floods.test.ts.
 */
import type { Page } from "@playwright/test";

import { INK } from "../src/lib/basemap";
import { townMarks } from "../src/lib/flood-marks";
import { fullPlace, type FloodPlace } from "../src/lib/floods";
import { corePlaces, floodList } from "../src/lib/server-data";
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
  spots,
  test,
} from "./fixtures";

const { places } = floodList();
const place = (id: string): FloodPlace => places.find((p) => p.id === id)!;
/** The view with a place in its middle, and all marks on it. */
const at = ({ lng, lat }: { lng: number; lat: number }, zoom: number) =>
  `?lng=${lng}&lat=${lat}&z=${zoom}&floods=all`;
/** The mark of a town, for as long as it has one. */
const townAt = (town: string) => {
  const { freetown, osm } = corePlaces();
  const towns = [...freetown, ...osm].filter((p) => p.kind === "city" || p.kind === "town");
  const [lng, lat] = townMarks(places, towns).find((m) => m.town === town)!.at;
  return { lng, lat };
};
const freetown = townAt("Freetown");

const panel = (page: Page) => page.getByRole("region", { name: "Reported floods", exact: true });
const show = (page: Page) => panel(page).getByRole("checkbox", { name: "Show floods reported in towns" });
const list = (page: Page) => panel(page).getByLabel("Go to a reported place");
const legend = (page: Page) => page.locator(".legend");
const title = (page: Page) => card(page).getByRole("heading");

/** Waits until the middle of the map has this colour. A map with other colours or
 *  another background is built anew, and is not there for a moment. */
const inTheMiddle = (page: Page, colour: string) =>
  expect(async () => expect(await middle(page)).toBe(colour)).toPass({ timeout: 15_000 });

/** Where the map has a colour, in pixels from its middle. */
async function fromTheMiddle(page: Page, colour: string, how?: { letters: boolean }) {
  const { width, height } = (await page.locator(".map").boundingBox())!;
  const found = await spots(page, colour, how);
  return found.map(([x, y]) => ({ x: x - width / 2, y: y - height / 2 }));
}

/** What of all that lies on the map has marks under it, or none when there are no
 *  marks on the map at all. */
async function onMarks(page: Page): Promise<string[]> {
  const found = await spots(page, INK.light.report);
  if (found.length < 200) return ["no marks"];
  return page.evaluate((found) => {
    const map = document.querySelector(".map")!.getBoundingClientRect();
    return [".unit-readout", ".legend", ".maplibregl-ctrl-top-right"].filter((selector) => {
      const box = document.querySelector(selector)?.getBoundingClientRect();
      return found.some(([x, y]) => {
        const [right, down] = [map.left + x, map.top + y];
        return box && right > box.left && right < box.right && down > box.top && down < box.bottom;
      });
    });
  }, found);
}

/** The credit is open for the first few seconds, and where there is no room beside it, the
 *  mark comes before its name. It folds by itself too, and a tap after that opens it. */
async function foldCredit(page: Page) {
  const open = ".maplibregl-ctrl-attrib.maplibregl-compact-show";
  await page.evaluate((open) => {
    document.querySelector<HTMLElement>(`${open} .maplibregl-ctrl-attrib-button`)?.click();
  }, open);
  await expect(page.locator(open)).toHaveCount(0);
}

/** Clicks the middle of the map, or so many pixels under it. */
async function tapMiddle(page: Page, down = 0, right = 0) {
  const box = (await page.locator(".map").boundingBox())!;
  await page.mouse.click(box.x + box.width / 2 + right, box.y + box.height / 2 + down);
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
  for (const where of [
    at(freetown, 7.9),
    at(place("rogbere"), 10.5),
    at(place("kroo-bay"), 15),
  ]) {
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

test("a mark shows how well its place is known, and has its name", async ({ page }) => {
  const { report, text } = INK.light;
  const near = (some: { x: number; y: number }[], x: number, y: number, by: number) =>
    some.filter((p) => Math.abs(p.x - x) < by && Math.abs(p.y - y) < by).length;

  // On the place itself, with its name beside it in the same colour.
  await openMap(page, at(place("rogbere"), 15));
  await inTheMiddle(page, report);
  await expect.poll(async () => near(await fromTheMiddle(page, report), 0, 0, 3)).toBeGreaterThan(20);
  const letters = (await fromTheMiddle(page, report, { letters: true })).filter(
    ({ x, y }) => x > 16 && x < 140 && Math.abs(y) < 20,
  );
  expect(letters.length).toBeGreaterThan(100);

  // Somewhere along a road, so there is a hole in it.
  await openMap(page, at(place("lower-parsonage"), 15));
  await expect.poll(async () => near(await fromTheMiddle(page, report), 0, 0, 12)).toBeGreaterThan(30);
  expect(near(await fromTheMiddle(page, report), 0, 0, 3)).toBeLessThan(10);

  // Of a whole town, over its name, as it is from further off.
  for (const zoom of [9.5, 13]) {
    await openMap(page, at(place("makeni"), zoom));
    await expect
      .poll(async () => near(await fromTheMiddle(page, report), 0, -21, 12), `at zoom ${zoom}`)
      .toBeGreaterThan(30);
    expect(near(await fromTheMiddle(page, report), 0, 0, 8)).toBe(0);
    expect(near(await fromTheMiddle(page, text, { letters: true }), 0, 0, 8)).toBeGreaterThan(20);
  }
});

test("a town has its name on the satellite picture, however close", async ({ page }) => {
  await pictures(page);
  for (const zoom of [9.5, 10.5, 13]) {
    await openMap(page, `${at(place("kailahun"), zoom)}&bg=satellite`);
    // On the point, where nothing else is on a picture.
    const name = async () =>
      (await fromTheMiddle(page, INK.pictures.text, { letters: true })).filter(
        ({ x, y }) => Math.abs(x) < 24 && Math.abs(y) < 8,
      ).length;
    await expect.poll(name, `at zoom ${zoom}`).toBeGreaterThan(60);
  }
});

test("a mark lies on the name of a town, and not under it", async ({ page }) => {
  // The page draws the names of the towns when the background does not come. That of
  // Freetown is to the right of its dot, and at this zoom Susan's Bay is in the word.
  await page.route(/\.pmtiles$/, (route) => route.abort());
  await openMap(page, at(place("susans-bay"), 11.8));
  const letters = async () =>
    (await fromTheMiddle(page, INK.light.text, { letters: true })).filter(
      ({ x, y }) => Math.abs(x) < 40 && Math.abs(y) < 7,
    ).length;
  await expect.poll(letters).toBeGreaterThan(60);
  const mark = (await fromTheMiddle(page, INK.light.report)).filter(
    ({ x, y }) => Math.abs(x) + Math.abs(y) < 5,
  );
  // Under the letters and their edge there is next to nothing of it.
  expect(mark.length).toBeGreaterThan(30);
});

test("a tap goes closer to a town, and opens the reports of a place", async ({ page }) => {
  await openMap(page, `${at(freetown, 7.9)}&unit=SL0402`);
  await expect(card(page)).toHaveCount(1);
  await tapMiddle(page);
  // Sixty places are behind it, so the map goes to where each has a mark, and away
  // from what the card was about.
  await expect.poll(() => Number(query(page).z)).toBeGreaterThanOrEqual(10);
  await expect(card(page)).toHaveCount(0);
  expect(query(page).floods).toBe("all");
  expect(query(page)).not.toHaveProperty("unit");

  await openMap(page, at(place("kroo-bay"), 15));
  await tapMiddle(page);
  await expect(title(page)).toHaveText("Kroo Bay");
  await expect(card(page)).toContainText("31 July 2025.");
  await expect(page.locator(".pin")).toHaveText("Kroo Bay");
  expect(query(page)).toMatchObject({ floods: "kroo-bay" });
  expect(query(page)).not.toHaveProperty("unit");
  await expect(list(page)).toHaveValue("kroo-bay");
  // On the one that is open, a tap keeps it.
  await page.locator(".pin.flood span").click({ force: true });
  await tapMiddle(page);
  await expect(title(page)).toHaveText("Kroo Bay");
  expect(query(page)).toMatchObject({ floods: "kroo-bay" });
});

test("a finger that is on two towns means the nearer", async ({ page, isMobile }) => {
  test.skip(!isMobile, "a mouse is on one of them");
  // Too far from each other for a phone to go to where every place has its mark.
  const [makeni, bumbuna] = [townAt("Makeni"), townAt("Bumbuna")];
  const between = {
    lng: (makeni.lng + bumbuna.lng) / 2,
    lat: (makeni.lat + bumbuna.lat) / 2,
  };
  for (const [right, nearer] of [[-3, "Makeni"], [3, "Bumbuna"]] as const) {
    // They are 35 pixels apart, and a finger reaches 22.
    await openMap(page, at(between, 6.2));
    await tapMiddle(page, 0, right);
    await expect(title(page)).toHaveText(nearer);
  }
});

test("a mark can be tapped while the outlines are still on their way", async ({ page }) => {
  await page.route("**/api/outlines/*", () => undefined);
  await openMap(page, at(place("rogbere"), 15), null);
  await inTheMiddle(page, INK.light.report);
  await tapMiddle(page);
  const name = fullPlace(place("rogbere"));
  await expect(title(page)).toHaveText(name);
  // Nobody knows what is beside it yet, so that lets go of nothing.
  await tapMiddle(page, 120);
  await page.waitForTimeout(300);
  await expect(title(page)).toHaveText(name);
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
    ["makeni", "The mark stands for the whole town.", true],
  ] as const) {
    await openMap(page, `?floods=${id}`);
    await expect(title(page)).toHaveText(fullPlace(place(id)));
    await expect(card(page)).toContainText(words);
    await expect(card(page)).toContainText("There may have been more.");
    await expect(page.locator(hole ? ".pin.flood.near" : ".pin.flood:not(.near)")).toHaveCount(1);
  }
});

test("the card of a town leads to the places inside it", async ({ page }) => {
  await openMap(page, "?floods=waterloo");
  const parts = card(page).getByText("Also on the map, in Waterloo:");
  await expect(parts).toContainText("Old Road market");
  await parts.getByRole("button", { name: "Tombo Park" }).click();
  await expect(title(page)).toHaveText("Tombo Park, Waterloo");
  // The button has gone with the card that it was on.
  await expect(title(page)).toBeFocused();
  await expect(card(page)).not.toContainText("Also on the map");
  expect(query(page)).toEqual({ floods: "waterloo-tombo-park" });
});

test("the open mark has its hole or none also in the reader's own colours", async ({ page }) => {
  await page.emulateMedia({ forcedColors: "active" });
  for (const [id, hole] of [["kroo-bay", false], ["makeni", true]] as const) {
    await openMap(page, `?floods=${id}`);
    const [colour, inside] = await page.locator(".pin.flood").evaluate((pin) => {
      const { backgroundColor, backgroundImage } = getComputedStyle(pin, "::after");
      return [backgroundColor, backgroundImage];
    });
    expect(colour).toBe("rgb(112, 26, 117)");
    expect(inside !== "none", id).toBe(hole);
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

  // And the card has its own way to the district. The button goes away when it is
  // pressed, and whoever uses a keyboard is on what came in its place.
  await list(page).selectOption("Makeni");
  await card(page).getByRole("button", { name: "Bombali District" }).click();
  await expect(card(page)).toContainText("SL0201");
  await expect(title(page).first()).toBeFocused();
  expect(query(page)).toEqual({ floods: "all", unit: "SL0201" });
  await card(page).getByRole("button", { name: "Close" }).click();
  await expect(card(page)).toHaveCount(0);
  await expect(page.locator(".map canvas")).toBeFocused();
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

test("the search finds a reported place that no other list has", async ({ page }) => {
  await openMap(page);
  await searchBox(page).fill("docot");
  const first = found(page).first();
  await expect(first).toHaveText(/^Docoty\s*Reported floods · Western Area Urban District$/);
  await first.click();
  await expect(searchBox(page)).toHaveValue("Docoty");
  await expect(title(page)).toHaveText("Docoty");
  await expect(show(page)).toBeChecked();
  expect(query(page)).toEqual({ floods: "docoty" });
});

test("a map of water, which leaves towns blank, leads to the reports", async ({ page }) => {
  await readyLayer(page, "water-seen");
  await openMap(page, "?layer=water-seen");
  await legend(page).getByText("Not known", { exact: true }).click();
  await legend(page).getByRole("button", { name: "Show floods reported in towns" }).click();
  await expect(show(page)).toBeChecked();
  // The button has gone, and the switch does the same.
  await expect(show(page)).toBeFocused();
  await expect(legend(page)).toContainText("Flood reported, ");
  await expect(legend(page)).toContainText("Where water has been seen");
  expect(query(page)).toEqual({ layer: "water-seen", floods: "all" });
  // The legend is larger with them, and the country moves out from under it.
  await expect.poll(() => onMarks(page)).toEqual([]);
});

test("what the marks are is not scrolled away when the legend's button shows them", async ({
  page,
  isMobile,
}) => {
  test.skip(!isMobile, "on a desk all of the legend is there");
  await page.setViewportSize({ width: 360, height: 640 });
  await readyLayer(page, "water-seen");
  await openMap(page, "?layer=water-seen");
  await legend(page).getByText("Not known", { exact: true }).click();
  // It is at the end, and what the marks are at the beginning.
  await legend(page).getByRole("button", { name: "Show floods reported in towns" }).click();
  await expect(legend(page).locator(".legend-marks")).toBeInViewport({ ratio: 1 });
});

test("switched on with all of the country in view, the marks have the legend beside them", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "there the legend is under the map");
  await openMap(page);
  await show(page).check();
  await expect(async () => {
    const [map, box] = [await page.locator(".map").boundingBox(), await legend(page).boundingBox()];
    const found = await spots(page, INK.light.report);
    expect(found.length).toBeGreaterThan(200);
    expect(map!.x + Math.min(...found.map(([x]) => x))).toBeGreaterThan(box!.x + box!.width);
  }).toPass({ timeout: 15_000 });
});

test("switched on after a search, the marks leave the map where it is", async ({ page }) => {
  await readyLayer(page, "water-seen");
  await openMap(page, "?layer=water-seen");
  const scale = page.locator(".maplibregl-ctrl-scale");
  await searchBox(page).fill("Makeni");
  await found(page).first().click();
  await expect(scale).toHaveText("1 km");
  await card(page).getByRole("button", { name: "Close" }).click();

  /** All of the flight that there was, and more. */
  const stays = async () => {
    await page.waitForTimeout(1500);
    await expect(scale).toHaveText("1 km");
    expect(query(page)).toEqual({ layer: "water-seen", floods: "all" });
  };
  await show(page).check();
  await stays();
  await show(page).uncheck();
  await legend(page).getByText("Not known", { exact: true }).click();
  await legend(page).getByRole("button", { name: "Show floods reported in towns" }).click();
  await stays();
});

test("in a frame of any width the marks are beside the legend", async ({ page, isMobile }) => {
  test.skip(isMobile, "sizes of its own");
  await readyLayer(page, "water-seen");
  for (const width of [600, 700, 800, 1000]) {
    await page.setViewportSize({ width, height: 480 });
    await openMap(page, "embed/?floods=all&layer=water-seen");
    await expect(legend(page)).toBeVisible();
    await expect.poll(() => onMarks(page), `${width} pixels wide`).toEqual([]);
  }
});

for (const [width, height] of [
  [360, 560],
  [360, 640],
  [390, 844],
  // A phone on its side, a laptop with its text twice as large, and a tablet.
  [740, 360],
  [640, 400],
  [1024, 600],
]) {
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
        if (width === 640) await foldCredit(page);
        await expect.poll(() => hidden(page), `${id}, ${lang}`).toEqual([]);
        const text = await card(page).evaluate((el) => {
          // In a low window the head goes up with the rest.
          const [all, head] = [".report-all", ".report-head"].map((s) => el.querySelector(s)!);
          const scrolls = getComputedStyle(all).overflowY === "auto";
          return el.clientHeight - (scrolls ? 0 : head.getBoundingClientRect().height);
        });
        expect(text, `the text of the card, ${id}, ${lang}`).toBeGreaterThan(75);
        // What the marks are not is there without scrolling.
        const note = lang === "en" ? "Not a warning." : "I nɔ to wɔnin.";
        await expect(legend(page).getByText(note)).toBeInViewport({ ratio: 1 });
      }
    }
  });
}

test("the mark is in sight again when the phone is turned, or a notice comes", async ({
  page,
  context,
  isMobile,
}) => {
  test.skip(!isMobile, "a desk stays as it is");
  await readyLayer(page, "water-seen");
  await openMap(page, "?floods=kroo-bay&layer=water-seen");
  await expect.poll(() => hidden(page)).toEqual([]);
  const { width, height } = page.viewportSize()!;
  await page.setViewportSize({ width: height, height: width });
  await expect.poll(() => hidden(page), "lying").toEqual([]);
  await page.setViewportSize({ width, height });
  await expect.poll(() => hidden(page), "upright again").toEqual([]);
  // Where the notice comes just where the mark is.
  await page.setViewportSize({ width: 360, height: 560 });
  await expect.poll(() => hidden(page), "on a small screen").toEqual([]);
  await context.setOffline(true);
  await expect(page.locator(".notices")).toContainText("You are offline");
  await expect.poll(() => hidden(page), "with a notice").toEqual([]);
});

test("a link from a desk has the place in sight on a phone", async ({ page, isMobile }) => {
  test.skip(!isMobile, "about a small screen");
  // Far to the left on a wide map, which is out of a narrow one.
  const { lng, lat } = place("makeni");
  await openMap(page, `?floods=makeni&lng=${lng + 0.04}&lat=${lat}&z=13`);
  await expect(title(page)).toHaveText("Makeni");
  await expect.poll(() => hidden(page)).toEqual([]);
  expect(query(page).floods).toBe("makeni");
});

test("the longest names are not cut by the edge of a phone", async ({ page, isMobile }) => {
  test.skip(!isMobile, "about a small screen");
  await page.setViewportSize({ width: 360, height: 640 });
  await readyLayer(page, "water-seen");
  for (const id of ["brookfields", "rogbere", "hill-side-bye-pass"]) {
    await openMap(page, `?floods=${id}&layer=water-seen`);
    await foldCredit(page);
    await expect.poll(() => hidden(page), id).toEqual([]);
  }
});

test("plus and minus keep the place that is open, and the arrows move the map", async ({
  page,
  isMobile,
}) => {
  // A small phone, and a laptop with its text twice as large.
  await page.setViewportSize(isMobile ? { width: 360, height: 640 } : { width: 640, height: 400 });
  await readyLayer(page, "water-seen");
  await openMap(page, "?floods=kroo-bay&layer=water-seen");
  await expect.poll(() => hidden(page)).toEqual([]);
  const canvas = page.locator(".map canvas");
  const zoom = () => Number(query(page).z);
  const press = async (key: "+" | "-") => {
    if (!isMobile) return canvas.press(key);
    await page.getByRole("button", { name: key === "+" ? "Zoom in" : "Zoom out" }).tap();
  };
  let last = 14.5;
  // About the middle of the map, one is enough to lose it.
  for (const key of ["+", "+", "-", "-", "-", "-"] as const) {
    await press(key);
    last += key === "+" ? 1 : -1;
    await expect.poll(zoom).toBe(last);
    await expect(title(page)).toHaveText("Kroo Bay");
    await expect.poll(() => hidden(page), `zoom ${last}`).toEqual([]);
  }
  if (isMobile) return;
  const { lng } = query(page);
  await canvas.press("ArrowRight");
  await expect.poll(() => Number(query(page).lng)).toBeGreaterThan(Number(lng) + 0.005);
  expect(zoom()).toBe(last);
});

/** Presses plus, and waits until the map is there. */
async function closer(page: Page, zoom: number) {
  await page.getByRole("button", { name: "Zoom in" }).click();
  await expect.poll(() => Number(query(page).z)).toBe(zoom);
}

/** Presses "Show where I am", and gives how far the dot is from the middle of the map. The
 *  flight can take some seconds, and only at its end is the dot just there. */
async function findMe(page: Page) {
  await page.getByRole("button", { name: "Show where I am" }).click();
  const away = () =>
    page.evaluate(() => {
      const [map, me] = [".map", ".maplibregl-user-location-dot"].map((selector) =>
        document.querySelector(selector)?.getBoundingClientRect(),
      );
      if (!map || !me) return Infinity;
      const [x, y] = [map.left + map.width / 2, map.top + map.height / 2];
      return Math.hypot(me.left + me.width / 2 - x, me.top + me.height / 2 - y);
    });
  await expect.poll(away).toBeLessThan(1);
  return away;
}

/** Looks for a place in the search box, and goes there. */
async function goTo(page: Page, name: string) {
  await searchBox(page).fill(name);
  await expect(found(page).first()).toContainText(name);
  await page.keyboard.press("Enter");
}

const lay = (page: Page, background: string) =>
  page.getByRole("button", { name: background, exact: true }).click();

test("where the reader is can be found with a card open, and the map stays there", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["geolocation"]);
  await context.setGeolocation({ latitude: 7.96, longitude: -11.74 });
  await openMap(page, "?floods=kroo-bay");
  const away = await findMe(page);
  // The scale is another there, and has another size. For that the map went back.
  await page.waitForTimeout(3000);
  expect(await away()).toBeLessThan(1);
  // It is not in the link, which is still about the place.
  await expect(title(page)).toHaveText("Kroo Bay");
  expect(query(page)).toEqual({ floods: "kroo-bay" });
  // Back at the place, plus keeps that, as before.
  await goTo(page, "Kroo Bay");
  await expect.poll(() => hidden(page)).toEqual([]);
  for (const zoom of [15.5, 16.5, 17]) {
    await closer(page, zoom);
    await expect.poll(() => hidden(page)).toEqual([]);
  }
});

test("plus is about the reader who has asked where they are, and not about the place", async ({
  page,
  context,
}) => {
  await pictures(page);
  // One kilometre from the place, which is on the map with them.
  const me = { latitude: 8.489, longitude: -13.231 };
  await context.grantPermissions(["geolocation"]);
  await context.setGeolocation(me);
  await openMap(page, "?floods=kroo-bay");
  const away = await findMe(page);
  await expect(page.locator(".pin.flood")).toBeInViewport();
  for (const zoom of [14, 15]) {
    await closer(page, zoom);
    expect(await away()).toBeLessThan(1);
  }
  // It is so over pictures too, on which they may want to see their street.
  await goTo(page, "Kroo Bay");
  await expect.poll(() => hidden(page)).toEqual([]);
  await findMe(page);
  await lay(page, "Satellite");
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
  await expect(title(page)).toHaveText("Kroo Bay");
  await closer(page, 14);
  expect(Number(query(page).lng)).toBeCloseTo(me.longitude, 3);
  expect(Number(query(page).lat)).toBeCloseTo(me.latitude, 3);
});

test("another background still goes to the place that the map was going to", async ({ page }) => {
  await pictures(page);
  /** At the mark that is open, and as close to it as ever. */
  const there = async () => {
    await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
    await expect.poll(() => hidden(page)).toEqual([]);
    await expect(page.locator(".maplibregl-ctrl-scale")).toHaveText(/^\d+\sm$/);
  };
  /** At a place of any other kind, which is in the middle. */
  const about = async (name: string) => {
    await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
    await expect(page.locator(".pin")).toHaveText(name);
    const away = () =>
      page.evaluate(() => {
        const [map, pin] = [".map", ".pin"].map((selector) =>
          document.querySelector(selector)?.getBoundingClientRect(),
        );
        return map && pin ? Math.abs(pin.left + pin.width / 2 - map.left - map.width / 2) : NaN;
      });
    await expect.poll(away).toBeLessThan(2);
  };
  // The page can be used before the map has come, which takes a slow phone some seconds.
  // The second link has the view of somebody with a larger screen.
  for (const view of ["", "&lng=-13.215&lat=8.489&z=14"]) {
    let come = () => {};
    const held = new Promise<void>((resolve) => (come = resolve));
    await page.route(/\/_next\/static\/chunks\/.*\.js$/, async (route) => {
      const response = await route.fetch();
      const body = await response.text();
      if (body.includes("maplibregl-canvas")) await held;
      return route.fulfill({ response, body });
    });
    await page.goto(`./?floods=kroo-bay${view}`);
    await lay(page, "Satellite");
    await expect.poll(() => query(page)).toHaveProperty("bg", "satellite");
    come();
    await there();
  }
  // While the map is on its way, and twice while it is.
  await list(page).selectOption("makeni");
  await lay(page, "Hybrid");
  await lay(page, "Map");
  await there();
  await expect(title(page)).toHaveText("Makeni");
  // The evening does the same to it as the reader.
  await list(page).selectOption("kroo-bay");
  await page.emulateMedia({ colorScheme: "dark" });
  await there();
  await goTo(page, "Kenema");
  await page.emulateMedia({ colorScheme: "light" });
  await about("Kenema");
  await goTo(page, "Moyamba");
  await lay(page, "Satellite");
  await about("Moyamba");
});

test("another background has the place clear of the credit and the notice that it comes with", async ({
  page,
  isMobile,
}) => {
  test.skip(!isMobile, "on a desk they are not in its way");
  await page.setViewportSize({ width: 360, height: 640 });
  const service = await pictures(page);
  await openMap(page, "?floods=makeni");
  for (const [background, came] of [
    // Open for the first seconds, and then it folds.
    ["Satellite", ".maplibregl-ctrl-attrib.maplibregl-compact-show"],
    // And this stays.
    ["Hybrid", ".notices p"],
  ]) {
    await foldCredit(page);
    await goTo(page, "Kroo Bay");
    await expect.poll(() => hidden(page)).toEqual([]);
    service.broken = background === "Hybrid";
    await lay(page, background);
    await expect(async () => {
      expect(await hidden(page)).toEqual([]);
      expect(await page.locator(came).count()).toBeGreaterThan(0);
    }).toPass({ timeout: 15_000 });
    await lay(page, "Map");
    await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
  }
});

test("another background leaves the map where the reader has put it", async ({ page, isMobile }) => {
  await pictures(page);
  await openMap(page, "?floods=kroo-bay");
  // The mark goes behind the card, and is to stay there.
  if (isMobile) await drag(page, 0, -200);
  else await drag(page, -250, 0);
  // A map that is let go over the card knows of it when the mouse moves again.
  await page.mouse.move(5, 5);
  await expect.poll(() => query(page)).toHaveProperty("lng");
  const { lng, lat } = query(page);
  expect(await hidden(page)).toContain(".unit-readout");
  await lay(page, "Hybrid");
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
  await page.waitForTimeout(1500);
  expect(query(page)).toMatchObject({ lng, lat, bg: "hybrid" });
  expect(await hidden(page)).toContain(".unit-readout");
});

/** What lies over the mark of the chosen place, or over its name, or cuts them off. */
const hidden = (page: Page) =>
  page.evaluate(() => {
    const box = (selector: string) => document.querySelector(selector)?.getBoundingClientRect();
    const [name, pin, map] = [".pin.flood span", ".pin.flood", ".map"].map((s) => box(s)!);
    // The diamond is on the point that the name is over.
    const mark = { left: name.left, right: name.right, top: name.top, bottom: pin.bottom + 10 };
    const diamond = {
      left: (pin.left + pin.right) / 2 - 10,
      right: (pin.left + pin.right) / 2 + 10,
      top: pin.bottom - 10,
      bottom: pin.bottom + 10,
    };
    const on = (what: typeof mark) => (selector: string) => {
      const b = box(selector);
      if (!b?.height) return false;
      return what.left < b.right && b.left < what.right && what.top < b.bottom && b.top < what.bottom;
    };
    const over = [
      ...[".unit-readout", ".legend", ".maplibregl-ctrl-top-right"].filter(on(mark)),
      // On the smallest screens there is not room for the name as well.
      ...[".notices p", ".maplibregl-ctrl-attrib", ".maplibregl-ctrl-scale"].filter(on(diamond)),
    ];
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
  const all = legend(page).getByRole("link", { name: "See the list, with sources" });
  const size = page.viewportSize()!;
  for (const [width, height] of [[680, 480], [600, 400], [320, 480], [size.width, size.height]]) {
    await page.setViewportSize({ width, height });
    await expect(all, `${width} by ${height}`).toBeInViewport({ ratio: 1 });
  }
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
