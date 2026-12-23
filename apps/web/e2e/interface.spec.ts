import { expect, found, openMap, query, searchBox, test } from "./fixtures";

test.describe("the language", () => {
  test("is set for the whole page, and is remembered", async ({ page }) => {
    await openMap(page);
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await page.getByRole("button", { name: "Krio" }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "kri");
    expect(query(page)).toEqual({ lang: "kri" });
    await expect(page.getByRole("region", { name: /^Map fɔ Salone/ })).toBeVisible();
    // Unreviewed, and said to be, on the page. ROADMAP 9.1.
    await expect(page.getByRole("note").first()).toContainText("mashin");

    await openMap(page);
    await expect(page.locator("html")).toHaveAttribute("lang", "kri");
    // A link decides for itself.
    await openMap(page, "?lang=en");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
  });
});

test.describe("copying the link", () => {
  test.use({ permissions: ["clipboard-read", "clipboard-write"] });

  test("copies the address of the view", async ({ page, isMobile }) => {
    test.skip(isMobile, "a phone gets its own share sheet");
    await openMap(page, "?unit=SL0206");
    await page.getByRole("button", { name: "Copy link" }).click();
    await expect(page.getByRole("button", { name: "Link copied" })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(page.url());
  });

  test("shows the address when the browser refuses", async ({ page }) => {
    // Inside another app's browser there is often neither.
    await page.addInitScript(() => {
      const no = () => Promise.reject(new DOMException("denied", "NotAllowedError"));
      Object.defineProperty(navigator, "share", { value: undefined });
      Object.defineProperty(navigator, "clipboard", { value: { writeText: no } });
    });
    await openMap(page, "?unit=SL0206");
    await page.getByRole("button", { name: "Copy link" }).click();
    const field = page.getByLabel("This browser would not copy the link");
    await expect(field).toHaveValue(page.url());
    await expect(field).toBeFocused();
  });

  test("hands the address to the phone's share sheet", async ({ page, isMobile }) => {
    test.skip(!isMobile, "a computer gets the clipboard");
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "share", {
        value: async (data: ShareData) => void Object.assign(window, { shared: data.url }),
      });
    });
    await openMap(page, "?place=kroo-bay");
    await page.getByRole("button", { name: "Share" }).click();
    expect(await page.evaluate(() => (window as unknown as { shared: string }).shared)).toBe(page.url());
  });
});

test.describe("the layout", () => {
  test("nothing runs off the side, and nothing covers the controls", async ({ page }) => {
    await openMap(page, "?unit=SL0206");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);

    // What is really at the middle of each control: itself, not a card over it.
    for (const name of ["Zoom in", "Zoom out", "Show the whole country", "Show where I am", "English"]) {
      const button = page.getByRole("button", { name, exact: true });
      const onTop = await button.evaluate((el) => {
        const r = el.getBoundingClientRect();
        const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return el === hit || el.contains(hit);
      });
      expect(onTop, name).toBe(true);
    }
  });

  test("the buttons on the map have an edge to find them by", async ({ page }) => {
    await openMap(page);
    // MapLibre's stylesheet is loaded after ours, and wins when they tie.
    const [shadow, edge] = await page.locator(".maplibregl-ctrl-group").first().evaluate((el) => {
      const probe = document.body.appendChild(document.createElement("i"));
      probe.style.color = "var(--edge)";
      return [getComputedStyle(el).boxShadow, getComputedStyle(probe).color];
    });
    expect(shadow).toContain(edge);
  });

  test("the credit stays open long enough to read, and then makes room", async ({ page }) => {
    await openMap(page);
    const credit = page.locator(".maplibregl-ctrl-attrib");
    const licence = credit.getByRole("link", { name: "© OpenStreetMap contributors" });
    await expect(licence).toBeVisible();
    await page.waitForTimeout(5000); // the least that OpenStreetMap asks for
    await expect(licence).toBeVisible();
    await expect(licence).toBeHidden();
    await expect(credit).not.toHaveAttribute("open");
    await credit.locator("summary").click();
    await expect(licence).toBeVisible();
    await expect(licence).toHaveAttribute("href", "https://www.openstreetmap.org/copyright");
  });

  test("a phone on its side keeps the map beside the panel", async ({ page, isMobile }) => {
    test.skip(!isMobile, "about phones");
    await page.setViewportSize({ width: 839, height: 380 });
    await openMap(page);
    const map = (await page.locator(".map-wrap").boundingBox())!;
    expect(map.height).toBeGreaterThan(300);
    expect(map.width).toBeGreaterThan(500);
  });
});

test("a browser that cannot draw the map keeps everything else", async ({ page }) => {
  await page.addInitScript(() => {
    HTMLCanvasElement.prototype.getContext = () => null;
  });
  await page.goto("./");
  await expect(page.locator(".notices")).toContainText("This browser cannot draw the map");
  await searchBox(page).fill("kenema");
  await expect(found(page).first()).toContainText("Kenema");
});

test("a map script that is lost on the way does not take the page with it", async ({ page }) => {
  // The library that draws the map is in a file of its own, the largest.
  let lost = 0;
  await page.route(/\/_next\/static\/chunks\/.*\.js$/, async (route) => {
    const res = await route.fetch();
    const body = await res.text();
    if (!body.includes("maplibregl-canvas") || lost > 0) return route.fulfill({ response: res, body });
    lost += 1;
    return route.abort("connectionreset");
  });
  await page.goto("./");
  const notice = page.locator(".notices");
  await expect(notice).toContainText("The map could not be loaded.");
  await searchBox(page).fill("kenema");
  await expect(found(page).first()).toContainText("Kenema");
  await page.keyboard.press("Escape");

  await notice.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator(".map")).toHaveAttribute("data-drawn", "adm2");
  await expect(notice).not.toContainText("could not be loaded");
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("the page shows the country and says where else to go", async ({ page }) => {
    await page.goto("./");
    await expect(page.locator(".notices").filter({ hasText: "need JavaScript" })).toBeVisible();
    const drawing = await page
      .locator(".sketch")
      .evaluate((el) => getComputedStyle(el).backgroundImage);
    expect(drawing).toContain("/districts.svg");
  });
});
