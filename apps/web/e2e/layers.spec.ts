/**
 * A layer of data that is ready: that it can be switched on, that its legend
 * says what the colours mean and which month they are of, that a gap in it is
 * not taken for a value, that neither the legend nor the credits are in the way,
 * and what happens when the file does not come. The tiles are
 * from small-layer.mjs, and `readyLayer` in fixtures.ts makes the site say that
 * the layer is there. What axe makes of it is in a11y.spec.ts, with the rest.
 */
import type { Locator, Page } from "@playwright/test";

import { GROUND } from "../src/lib/basemap";
import { bundledManifest, getLayer, type Layer } from "../src/lib/manifest";
import {
  card,
  endOfTheLegend,
  expect,
  found,
  middle,
  openMap,
  pictures,
  pixelsInTheMiddle,
  query,
  readyLayer,
  searchBox,
  test,
} from "./fixtures";

const LAYER = getLayer(bundledManifest, "vegetation-anomaly")!;
const WORDS = LAYER.legend!;

const ON = `layer=${LAYER.id}`;

/** Two with a taller legend: it says something below the colours too. The second has the
 *  longest credit. */
const SEEN = getLayer(bundledManifest, "water-seen")!;
const RAINS = getLayer(bundledManifest, "water-in-rains")!;
/** One after the other, and the time that each is of in the tests. */
const EACH = [LAYER, SEEN, RAINS];
const TIMES = new Map([[LAYER, "Novɛmba 2026"], [SEEN, "2015–2025"], [RAINS, "2018–2026"]]);
/** How many layers the panel has, whether they are built or not. */
const ALL = bundledManifest.layers.length;
/** What a legend says without being asked. */
const inSight = ({ low, middle, high, note, unknown }: NonNullable<Layer["legend"]>) =>
  [low, middle, high, note, unknown].filter((words) => words !== undefined);
/** The middle of Bo District, where the tests' layer has a colour close by. */
const BO = "lng=-11.74&lat=7.96&z=13";
/** Makali, where it has none. */
const MAKALI = "lng=-11.66&lat=8.63&z=13";

const legend = (page: Page) => page.locator(".legend");
const credit = (page: Page) => page.locator(".maplibregl-ctrl-attrib");
const panel = (page: Page) => page.getByRole("region", { name: "Layers" });
const button = (page: Page) => panel(page).getByRole("button", { name: LAYER.title.en });

/** Which end of the legend the middle of the map is painted with. The layer
 *  lets what is under it through, so its colours are not on the screen as they
 *  are in the legend. Where it is not, this is what `middle` says is there. */
async function painted(page: Page): Promise<string> {
  const colour = await middle(page);
  const rgb = /^#(..)(..)..$/.exec(colour);
  if (!rgb) return colour;
  return parseInt(rgb[1], 16) > parseInt(rgb[2], 16) ? "brown" : "green";
}

test("a layer is switched on from the panel, and off again", async ({ page }) => {
  await readyLayer(page);
  await openMap(page, `?${BO}`);
  await expect(button(page)).toHaveAttribute("aria-pressed", "false");
  await expect(button(page)).toContainText("November 2026");
  await expect(legend(page)).toHaveCount(0);
  await expect.poll(() => painted(page)).toBe("houses");

  await button(page).click();
  await expect(button(page)).toHaveAttribute("aria-pressed", "true");
  await expect(legend(page)).toBeVisible();
  await expect.poll(() => painted(page)).toBe("green");
  expect(query(page).layer).toBe(LAYER.id);

  await button(page).click();
  await expect(button(page)).toHaveAttribute("aria-pressed", "false");
  await expect(legend(page)).toHaveCount(0);
  await expect.poll(() => painted(page)).toBe("houses");
  expect(query(page)).not.toHaveProperty("layer");
});

test("a link opens on the layer, and the legend says what is on the map", async ({ page }) => {
  await readyLayer(page);
  await openMap(page, `?${BO}&${ON}`);
  await expect.poll(() => painted(page)).toBe("green");
  await expect(button(page)).toHaveAttribute("aria-pressed", "true");
  // Evenly: no lines come through from below where there is a value.
  await expect(credit(page)).toContainText(LAYER.citation!);
  await page.waitForTimeout(500);
  const colours = await pixelsInTheMiddle(page);
  for (const c of [0, 1, 2]) {
    const all = colours.map((rgb) => rgb[c]);
    expect(Math.max(...all) - Math.min(...all)).toBeLessThan(6);
  }

  await expect(legend(page)).toContainText(LAYER.title.en);
  // The month it shows, and not the day it was made, which is in December.
  await expect(legend(page)).toContainText("November 2026");
  // Each end in words too, and the low one on the left, as its number is. And
  // the pale middle, which nobody is to take for a gap. The minus is a minus.
  await expect(legend(page)).toContainText("\u22120.15NDVI+0.15");
  const at = [];
  for (const words of [WORDS.low, WORDS.middle!, WORDS.high]) {
    at.push((await legend(page).getByText(words.en, { exact: true }).boundingBox())!);
  }
  for (const i of [1, 2]) expect(at[i - 1].x + at[i - 1].width).toBeLessThanOrEqual(at[i].x);

  // Shut until somebody asks: the map is what they came for.
  const blank = legend(page).getByText(WORDS.blank.en);
  await expect(blank).toBeHidden();
  await legend(page).getByText(WORDS.unknown!.en, { exact: true }).click();
  await expect(blank).toBeVisible();

  // Whose numbers they are, on the map itself.
  await expect(credit(page)).toContainText(LAYER.citation!);
  await expect(page.locator(".notices")).toBeEmpty();
});

test("the legend has the colours of the map, whatever is under them", async ({ page }) => {
  await readyLayer(page);
  await pictures(page);
  for (const background of ["map", "satellite"]) {
    await openMap(page, `?${BO}&${ON}&bg=${background}`);
    const apart = async () => {
      const [there] = await pixelsInTheMiddle(page);
      const here = await endOfTheLegend(page);
      return Math.max(...here.map((c, i) => Math.abs(c - there[i])));
    };
    // What is under the layer here, houses or the picture, is one colour, and not quite the one
    // that the legend lies on.
    await expect.poll(apart, background).toBeLessThan(14);
  }
});

test("a gap in which nobody can say has lines, and the legend has them", async ({ page }) => {
  await readyLayer(page, LAYER.id, { gap: true });
  // With the boundaries and without: the outlines on the map may be gone.
  for (const [adm, level] of [["adm2", "adm2"], ["none", null]] as const) {
    await openMap(page, `?${BO}&${ON}&adm=${adm}`, level);
    await expect.poll(() => painted(page), adm).toBe("no clear view");
  }
  const line = legend(page).getByText(WORDS.unknown!.en, { exact: true });
  await expect(line).toBeVisible();
  const swatch = () => line.evaluate((e) => getComputedStyle(e, "::after").background);
  const css = (hex: string) =>
    `rgb(${[1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(", ")})`;
  expect(await swatch()).toContain("repeating-linear-gradient");
  expect(await swatch()).toContain(css(GROUND.light.unknown));

  // It goes with the layer.
  await button(page).click();
  await expect.poll(() => painted(page)).toBe("houses");

  // And in the dark they are others.
  await page.emulateMedia({ colorScheme: "dark" });
  await openMap(page, `?${BO}&${ON}`);
  await expect.poll(() => middle(page, "dark")).toBe("no clear view");
  expect(await swatch()).toContain(css(GROUND.dark.unknown));
});

test("where a tile did not come there are no lines, whatever came before it", async ({
  page,
  context,
}) => {
  test.slow(); // three times the map, and a read is only given up after the third try
  const file = await readyLayer(page, LAYER.id, { gap: true });
  for (const then of ["there", "lost", "offline"] as const) {
    file.is = "there";
    await context.setOffline(false);
    await openMap(page, `?${MAKALI}&${ON}`);
    await expect.poll(() => painted(page), then).toBe("sea");
    // From here to Bo, where there is a gap.
    if (then !== "there") file.is = "lost";
    if (then === "offline") await context.setOffline(true);
    await searchBox(page).fill("Bo");
    await found(page).filter({ hasText: "City" }).first().click();
    await expect(page.locator(".pin")).toBeVisible();
    await page.waitForTimeout(1200); // the flight there
    // The pin is in the middle, and goes with the card.
    await card(page).getByRole("button", { name: "Close" }).click();
    await expect(page.locator(".pin")).toHaveCount(0);
    if (then === "there") {
      await expect.poll(() => painted(page)).toBe("no clear view");
      continue;
    }
    const notices = page.locator(".notices");
    await expect(notices).toContainText("This layer could not be loaded", { timeout: 15_000 });
    if (then === "offline") await expect(notices).toContainText("You are offline");
    // Every time the map moves, MapLibre asks for a coarser one in its place.
    // In the end it asks for some that are coarser than the layer has.
    for (let i = 0; i < 4; i++) {
      for (const way of ["in", "out"]) {
        await page.getByRole("button", { name: `Zoom ${way}` }).click();
        await page.waitForTimeout(400);
      }
    }
    expect(["houses", "no background"], then).toContain(await painted(page));
  }
});

test("a gap that is an answer has no lines, and nor has the ground from above", async ({ page }) => {
  const LOW = getLayer(bundledManifest, "terrain-susceptibility")!;
  await readyLayer(page, LOW.id, { gap: true });
  await openMap(page, `?${BO}&layer=${LOW.id}`);
  await expect(credit(page)).toContainText(LOW.citation!);
  const title = legend(page).getByText("Where there is no colour", { exact: true });
  await expect(title).toBeVisible();
  await expect.poll(() => painted(page)).toBe("houses");

  // Over the pictures the gap has the ground itself, whatever the layer.
  await readyLayer(page, LAYER.id, { gap: true });
  await openMap(page, `?${BO}&${ON}&bg=satellite`);
  await expect(credit(page)).toContainText(LAYER.citation!);
  await expect(title).toBeVisible();
  await expect(legend(page)).not.toContainText(WORDS.unknown!.en);
  expect(await painted(page)).not.toBe("no clear view");
});

test("where the layer has no value over water, there is the water", async ({ page }) => {
  await readyLayer(page);
  await openMap(page, `?${MAKALI}&${ON}`);
  await expect(credit(page)).toContainText(LAYER.citation!);
  await expect.poll(() => painted(page)).toBe("sea");
  // On the same map, not far away, there is a colour.
  await openMap(page, `?${BO}&${ON}`);
  await expect.poll(() => painted(page)).toBe("green");
  await expect(page.locator(".notices")).toBeEmpty();
});

test("the other layers still say that they are not built", async ({ page }) => {
  await readyLayer(page);
  await openMap(page, `?${ON}`);
  await expect(button(page)).toBeVisible();
  await expect(panel(page).getByRole("button")).toHaveCount(1);
  await expect(panel(page).getByRole("listitem")).toHaveCount(ALL);
  const others = panel(page).getByRole("listitem").filter({ hasText: "Not built yet" });
  await expect(others).toHaveCount(ALL - 1);
  await expect(others.filter({ hasText: LAYER.title.en })).toHaveCount(0);
  await expect(panel(page)).not.toContainText("None of these is published yet");
});

test("a link to a layer that is not built opens on the map without it", async ({ page }) => {
  await openMap(page, `?${ON}`);
  await expect(panel(page).getByRole("listitem")).toHaveCount(ALL);
  await expect(legend(page)).toHaveCount(0);
  await expect(page.locator(".notices")).toBeEmpty();
});

/** Where the legend is, and everything it could be in the way of. */
const places = (page: Page) =>
  page.evaluate(() => {
    const box = (selector: string) => {
      const { left, top, right, bottom } = document.querySelector(selector)!.getBoundingClientRect();
      return { left, top, right, bottom };
    };
    // The credits are as tall as they are, and scroll in their corner.
    const [credit, corner] = [box(".maplibregl-ctrl-attrib"), box(".maplibregl-ctrl-bottom-right")];
    return {
      legend: box(".legend"),
      map: box(".map"),
      credit: {
        ...credit,
        top: Math.max(credit.top, corner.top),
        bottom: Math.min(credit.bottom, corner.bottom),
      },
      scale: box(".maplibregl-ctrl-scale"),
      buttons: box(".maplibregl-ctrl-top-right"),
    };
  });
type Box = Awaited<ReturnType<typeof places>>["map"];
const touch = (a: Box, b: Box) =>
  a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

for (const layer of EACH) {
  test(`${layer.id}: the legend covers no credit, and on a phone none of the map`, async ({ page, isMobile }) => {
    await readyLayer(page, layer.id);
    await openMap(page, `?layer=${layer.id}`);
    // It folds itself away after a while, but not while somebody is reading it.
    await credit(page).getByRole("link").first().focus();
    await expect(credit(page)).toContainText(layer.citation!);

    for (const opened of [false, true]) {
      if (opened) {
        await legend(page).getByText(layer.legend!.unknown!.en, { exact: true }).click();
        await expect(legend(page).getByText(layer.legend!.blank.en)).toBeVisible();
      }
      await expect(credit(page).getByRole("link").first()).toBeVisible();
      const at = await places(page);
      for (const part of ["credit", "scale", "buttons"] as const) {
        expect(touch(at.legend, at[part]), `the legend over the ${part}`).toBe(false);
      }
      expect(touch(at.credit, at.scale), "the credit over the scale").toBe(false);
      if (isMobile) expect(touch(at.legend, at.map), "the legend over the map").toBe(false);
      // All of it is on the screen, with room left for the map.
      const { width, height } = page.viewportSize()!;
      expect(at.legend.left).toBeGreaterThanOrEqual(0);
      expect(at.legend.right).toBeLessThanOrEqual(width);
      expect(at.legend.bottom).toBeLessThanOrEqual(height);
      expect(at.map.bottom - at.map.top).toBeGreaterThan(height / 4);
    }
  });
}

for (const layer of EACH) {
  test(`${layer.id}: the map in a frame has the legend and the credit too`, async ({ page, isMobile }) => {
    await readyLayer(page, layer.id);
    // As it is in a column of a newspaper, on whatever screen.
    if (!isMobile) await page.setViewportSize({ width: 360, height: 480 });
    await openMap(page, `embed/?layer=${layer.id}&lang=kri`);
    await expect(legend(page)).toContainText(layer.title.kri);
    await expect(legend(page)).toContainText(TIMES.get(layer)!);
    for (const words of inSight(layer.legend!)) {
      await expect(legend(page)).toContainText(words.kri!);
    }
    await expect(credit(page)).toContainText(layer.citation!);
    const at = await places(page);
    expect(touch(at.legend, at.credit), "the legend over the credit").toBe(false);
    expect(touch(at.legend, at.map), "the legend over the map").toBe(false);
  });
}

// A connection that drops is tried again for some seconds before a reader hears
// of it. A file that is not there is not.
for (const [is, what] of [
  ["lost", "a layer that is lost on the way"],
  ["gone", "a layer that is not on the server"],
  ["index", "a layer that loses its tiles on the way"],
] as const) {
  test(`${what} is said, and comes when tried again`, async ({ page }) => {
    const file = await readyLayer(page);
    file.is = is;
    await openMap(page, `?${BO}&${ON}`);
    const notice = page.locator(".notices");
    await expect(notice).toContainText("This layer could not be loaded");
    // The rest of the map goes on without it.
    await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
    await expect.poll(() => painted(page)).toBe("houses");

    file.is = "there";
    await notice.getByRole("button", { name: "Try again" }).click();
    await expect(notice).toBeEmpty();
    await expect.poll(() => painted(page)).toBe("green");
  });
}

test("a reader who switches off a layer that failed is not told about it", async ({ page }) => {
  const file = await readyLayer(page);
  file.is = "gone";
  await openMap(page, `?${ON}`);
  await expect(page.locator(".notices")).toContainText("This layer could not be loaded");
  await button(page).click();
  await expect(page.locator(".notices")).toBeEmpty();
  await expect(legend(page)).toHaveCount(0);
});

test("a layer that is not for business stays out of other people's pages", async ({ page }) => {
  const LOW = getLayer(bundledManifest, "terrain-susceptibility")!;
  await readyLayer(page, LOW.id);
  const asked: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/layers/")) asked.push(r.url());
  });
  await openMap(page, `embed/?${BO}&layer=${LOW.id}`);
  await expect.poll(() => middle(page)).toBe("houses");
  await expect(legend(page)).toHaveCount(0);
  expect(asked).toEqual([]);

  // On the site itself it is there, and the code for another page says why the
  // frame will be without.
  await openMap(page, `?${BO}&layer=${LOW.id}`);
  await expect(legend(page)).toContainText(LOW.legend!.low.en);
  await page.getByText("Put this map on your own page").click();
  const code = page.locator(".embed-code");
  await expect(code).toContainText("Low ground is not in it");
  expect(await code.locator("textarea").inputValue()).not.toContain("layer=");
});

for (const layer of EACH) {
  test(`${layer.id}: in a low window the district's card and the legend are both to be read`, async ({
    page,
    isMobile,
  }) => {
    test.skip(isMobile, "the window is made low here, whatever the device");
    await readyLayer(page, layer.id);
    for (const [width, height] of [[839, 380], [1024, 500]]) {
      await page.setViewportSize({ width, height });
      await openMap(page, `?unit=SL0206&layer=${layer.id}`);
      await expect(legend(page)).toBeVisible();
      const [card, key] = await page.evaluate(() =>
        [".unit-readout", ".legend"].map((s) => document.querySelector(s)!.getBoundingClientRect().toJSON()),
      );
      expect(card.bottom, `${width} by ${height}`).toBeLessThanOrEqual(key.top);
      expect(card.height).toBeGreaterThan(60);
      // What the colours mean is there with the card open, and what the lines mean.
      for (const words of inSight(layer.legend!)) {
        if (words === layer.legend!.middle) continue;
        await expectInSight(legend(page).getByText(words.en, { exact: true }));
      }
    }
  });
}

/** That a reader sees it, and a finger finds it: nothing lies over its middle,
 *  and it is not scrolled away. */
const expectInSight = (what: Locator) =>
  expect
    .poll(() =>
      what.evaluate((e) => {
        const { left, top, width, height } = e.getBoundingClientRect();
        const there = document.elementFromPoint(left + width / 2, top + height / 2);
        return there !== null && (e.contains(there) || there.contains(e));
      }),
    )
    .toBe(true);

for (const layer of EACH) {
  test(`${layer.id}: the legend keeps its words beside a card, in a frame and in a low window`, async ({
    page,
    isMobile,
  }) => {
    test.skip(isMobile, "the window is made low here, whatever the device");
    await readyLayer(page, layer.id);
    for (const lang of ["en", "kri"] as const) {
      // The frame is the size that the site's own code gives it.
      for (const [path, width, height] of [["embed/", 680, 480], ["", 1280, 600]] as const) {
        await page.setViewportSize({ width, height });
        await openMap(page, `${path}?unit=SL0206&lang=${lang}&layer=${layer.id}`);
        await expect(page.locator(".unit-readout")).toBeVisible();
        for (const words of inSight(layer.legend!)) {
          await expectInSight(legend(page).getByText(words[lang]!, { exact: true }));
        }
        const [card, key] = await page.evaluate(() =>
          [".unit-readout", ".legend"].map((s) =>
            document.querySelector(s)!.getBoundingClientRect().toJSON(),
          ),
        );
        expect(card.bottom, `${width} by ${height}, ${lang}`).toBeLessThanOrEqual(key.top);
      }
    }
  });
}

test("in a frame the card gives way, and not the way to the full map", async ({ page, isMobile }) => {
  test.skip(isMobile, "the frame has its size, whatever the device");
  await readyLayer(page);
  // The first is the size that the site's own code gives it.
  for (const [width, height] of [[680, 480], [640, 360]]) {
    await page.setViewportSize({ width, height });
    for (const lang of ["en", "kri"] as const) {
      // A chiefdom, which has the longest card.
      await openMap(page, `embed/?unit=SL020601&lang=${lang}&${ON}`, "adm3");
      await expect(page.locator(".unit-readout")).toBeVisible();
      const bar = page.locator(".embed-bar");
      const inside = async (when: string) => {
        const size = `${width} by ${height}, ${lang}, ${when}`;
        const { y, height: tall } = (await bar.boundingBox())!;
        expect(y + tall, size).toBeLessThanOrEqual(height);
        expect((await legend(page).boundingBox())!.y, size).toBeGreaterThanOrEqual(0);
        expect(await page.evaluate(() => document.documentElement.scrollHeight), size).toBe(height);
      };
      await inside("shut");
      await legend(page).getByText(WORDS.unknown![lang]!, { exact: true }).click();
      await inside("open");
    }
  }
});

test("a browser that does not know :has() has the legend clear of the card", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "there the legend was never beside the card");
  await page.route("**/*.css", async (route) => {
    const css = await (await route.fetch()).text();
    // Such a browser passes over the whole rule.
    await route.fulfill({ contentType: "text/css", body: css.replaceAll(":has(", ":knows-not(") });
  });
  await readyLayer(page);
  await openMap(page, `?unit=SL0206&${ON}`);
  const [card, key] = await Promise.all(
    [page.locator(".unit-readout"), legend(page)].map(async (e) => (await e.boundingBox())!),
  );
  expect(card.y + card.height).toBeLessThanOrEqual(key.y);
});

for (const [held, sizes] of [
  ["on its side", [[568, 320], [640, 360], [740, 360]]],
  ["upright", [[360, 640], [360, 560], [390, 844]]],
] as const) {
  test(`on a small phone ${held} the open credits leave the buttons free`, async ({ page }) => {
    await readyLayer(page);
    // The pictures have a credit of their own, with an address in it.
    for (const [width, height, bg] of sizes.flatMap(([w, h]) =>
      (["map", "satellite"] as const).map((b) => [w, h, b] as const),
    )) {
      await page.setViewportSize({ width, height });
      await openMap(page, `?${ON}&bg=${bg}`);
      await expect(credit(page)).toContainText(LAYER.citation!);
      // Open, as they are when the map opens, and to stay so while we look.
      await credit(page).getByRole("link").first().focus();
      await expect(credit(page)).toHaveClass(/maplibregl-compact-show/);
      for (const button of await page.locator(".maplibregl-ctrl-top-right button").all()) {
        await expectInSight(button);
      }
      const at = await places(page);
      const size = `${width} by ${height}, ${bg}`;
      expect(touch(at.credit, at.buttons), size).toBe(false);
      expect(touch(at.credit, at.legend), size).toBe(false);
      expect(touch(at.credit, at.scale), size).toBe(false);
      // Enough of them to read, and the rest by scrolling.
      expect(at.credit.bottom - at.credit.top, size).toBeGreaterThan(40);
      const nothing = bg === "map" ? WORDS.unknown!.en : "Where there is no colour";
      await expectInSight(legend(page).getByText(nothing, { exact: true }));
    }
  });
}

for (const layer of EACH) {
  test(`${layer.id}: on a small phone every button of the map is in sight`, async ({ page }) => {
    await readyLayer(page, layer.id);
    const { note, unknown } = layer.legend!;
    for (const [width, height, lang] of [[360, 560, "en"], [360, 560, "kri"], [320, 568, "en"]] as const) {
      await page.setViewportSize({ width, height });
      await openMap(page, `?unit=SL0206&lang=${lang}&layer=${layer.id}`);
      await expect(legend(page)).toBeVisible();
      const [buttons, map, key, sheet] = await page.evaluate(() =>
        [".maplibregl-ctrl-top-right", ".map", ".legend", ".sidebar"].map((s) =>
          document.querySelector(s)!.getBoundingClientRect().toJSON(),
        ),
      );
      expect(buttons.bottom).toBeLessThanOrEqual(map.bottom);
      expect(key.top).toBeGreaterThanOrEqual(map.bottom);
      expect(key.height).toBeGreaterThan(60);
      // There is still a sheet under them to get at the rest with.
      expect(Math.min(sheet.bottom, height) - sheet.top).toBeGreaterThan(80);
      // And, without scrolling, the last lines of the legend: what the colours do not
      // mean, and what the lines do.
      for (const words of [note, unknown]) {
        if (words) await expectInSight(legend(page).getByText(words[lang]!, { exact: true }));
      }
    }
  });
}
