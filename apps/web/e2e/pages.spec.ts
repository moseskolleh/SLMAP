import type { Page } from "@playwright/test";

import { card, expect, openMap, test } from "./fixtures";

/** Every page the site tells a search engine about. */
async function pages(page: Page, baseURL: string): Promise<string[]> {
  const xml = await (await page.request.get("./sitemap.xml")).text();
  const locations = [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map(([, loc]) => loc);
  // The first is the front page. The rest are moved from where they will be on
  // the web to where they are being tested.
  return locations.map((loc) => baseURL + loc.slice(locations[0].length));
}

// That every link leads somewhere is checked without a browser, before each
// publish: scripts/check-export.mjs.
test("every page says what it is", async ({ page, baseURL, isMobile }) => {
  test.skip(isMobile, "the same pages");
  const all = await pages(page, baseURL!);
  expect(all.length).toBeGreaterThan(25);

  const titles = new Map<string, string>();
  for (const url of all) {
    const res = await page.request.get(url, { maxRedirects: 0 });
    expect(res.status(), url).toBe(200);
    const said = await page.evaluate((html) => {
      const doc = new DOMParser().parseFromString(html, "text/html");
      return {
        title: doc.title,
        description: doc.querySelector<HTMLMetaElement>('meta[name="description"]')?.content ?? "",
        canonical: doc.querySelector<HTMLLinkElement>('link[rel="canonical"]')?.href,
        picture: doc.querySelector<HTMLMetaElement>('meta[property="og:image"]')?.content ?? "",
        headings: doc.querySelectorAll("h1").length,
        lang: doc.documentElement.lang,
      };
    }, await res.text());

    expect(said.headings, `one h1 on ${url}`).toBe(1);
    expect(said.lang, url).toBe("en");
    expect(said.description.length, `the description of ${url}`).toBeGreaterThan(40);
    expect(said.picture, `the picture of ${url}`).toMatch(/^https?:\/\/.+\/og\/\w+\.png$/);
    // The one address search engines should keep is the one in the sitemap.
    expect(said.canonical?.endsWith(url.slice(baseURL!.length - 1)), url).toBe(true);
    expect(titles.get(said.title), `${url} has the title of another page`).toBeUndefined();
    titles.set(said.title, url);
  }
});

test("no page runs off the side of a phone", async ({ page, baseURL, isMobile }) => {
  test.skip(!isMobile, "about phones");
  const all = await pages(page, baseURL!);
  const some = all.filter((url) => !/\/districts\/SL/.test(url) || /SL0402|SL0206/.test(url));
  for (const url of some) {
    await page.goto(url);
    const over = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(over, url).toBeLessThanOrEqual(0);
  }
});

test("an address with nothing at it says so, and offers the way back", async ({ page }) => {
  const res = await page.goto("./districts/SL9999/");
  expect(res!.status()).toBe(404);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("There is no page at this address");
  await page.getByRole("link", { name: "The sixteen districts" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("The sixteen districts");
});

test("the districts lead from the map to a page and back to the map", async ({ page }) => {
  await openMap(page, "?unit=SL0206");
  await card(page).getByRole("link", { name: "About this district" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Falaba District");
  await expect(page.locator(".facts")).toContainText("6,557 km²");

  await page.locator(".facts").getByRole("link", { name: "Kono" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Kono District");
  await page.getByRole("link", { name: "Open it on the map" }).click();
  await expect(card(page)).toContainText("Kono");
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");

  // And from a town on it to that town.
  await page.goBack();
  await page.getByRole("link", { name: "Koidu", exact: true }).click();
  await expect(card(page)).toContainText("Koidu");
  await expect(page.locator(".pin")).toBeVisible();
});

test("a link asks for the page, and depends on nothing else", async ({ page }) => {
  // Next's own links ask for what is new on the page, a file that ends in
  // .txt. When it was lost on the way, that file is where they led.
  await page.route(/\.txt/, (route) => route.abort());
  await openMap(page);
  await page.getByRole("link", { name: "About this site" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("About Salone Watch");
  await expect(page).toHaveURL(/\/about\/$/);
});

test("a district on the drawing can be pressed", async ({ page }) => {
  await page.goto("./districts/");
  // The middle of its name, which is over it and must not be in the way.
  const name = page.locator(".district-map text", { hasText: "Moyamba" });
  const box = (await name.boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Moyamba District");
});

test("a file is saved under a name that says what it is", async ({ page }) => {
  await page.goto("./data/");
  for (const [link, name] of [
    ["Districts, as a table", "sierra-leone-districts.csv"],
    ["Chiefdoms before 2017, as a map", "sierra-leone-chiefdoms-before-2017.geojson"],
    ["Floods in towns that reports name", "sierra-leone-reported-town-floods.csv"],
  ]) {
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: link }).click();
    expect((await download).suggestedFilename()).toBe(name);
  }
});

test("a keyboard can go straight to the text", async ({ page, isMobile }) => {
  test.skip(isMobile, "about keyboards");
  await page.goto("./about/");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to the text" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeInViewport();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  // The first link of the text, not of the header.
  expect(await page.evaluate(() => document.activeElement?.closest("main")?.id)).toBe("content");
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("the pages can be read and the files taken", async ({ page }) => {
    await page.goto("./districts/SL0402/");
    await expect(page.locator(".district-map")).toBeVisible();
    await expect(page.getByRole("link", { name: "Kroo Bay" })).toBeVisible();
    await page.getByRole("link", { name: "Data", exact: true }).click();
    await expect(page.getByRole("link", { name: "Districts, as a table" })).toBeVisible();
    await page.getByRole("link", { name: "Floods", exact: true }).click();
    await page.getByRole("link", { name: "Makeni", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Makeni", exact: true })).toBeInViewport();
  });
});
