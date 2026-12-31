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
  const parts = card(page).getByText("Also in the list, in Waterloo:");
  await expect(parts).toHaveText("Also in the list, in Waterloo: Tombo Park, Old Road market");
  await parts.getByRole("button", { name: "Tombo Park" }).click();
  await expect(title(page)).toHaveText("Tombo Park, Waterloo");
  // The button has gone with the card that it was on.
  await expect(title(page)).toBeFocused();
  await expect(card(page)).not.toContainText("Also in the list");
  expect(query(page)).toEqual({ floods: "waterloo-tombo-park" });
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
