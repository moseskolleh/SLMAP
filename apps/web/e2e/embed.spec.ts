/**
 * The map in a frame on another site. ROADMAP 7.3.
 */
import http from "node:http";
import type { AddressInfo } from "node:net";
import type { Page } from "@playwright/test";

import { expect, openMap, readyLayer, test } from "./fixtures";

/** The other site, for as long as a test takes. A real one, on a port of its
 *  own: a browser does not let a page it was only told about frame a server on
 *  this machine. */
let article = "";
const news = http.createServer((_, res) => {
  res.setHeader("Content-Type", "text/html; charset=utf-8");
  res.end(article);
});
let address = "";

test.beforeAll(async () => {
  await new Promise<void>((done) => news.listen(0, "127.0.0.1", done));
  address = `http://127.0.0.1:${(news.address() as AddressInfo).port}/`;
});
test.afterAll(() => {
  news.closeAllConnections();
  news.close();
});

/** Opens an article with `code` in the middle of it. */
async function publish(page: Page, code: string) {
  article = `<!doctype html><title>An article</title>
    <meta name="viewport" content="width=device-width">
    <link rel="icon" href="data:,">
    <p>Before the map.</p>${code}<p>After it.</p><div style="height:2000px"></div>`;
  await page.route(address, (route) => route.continue());
  await page.goto(address);
  const frame = page.frameLocator("iframe");
  await expect(frame.locator(".map")).toHaveAttribute("data-drawn", /^adm/);
  return frame;
}

const code = (baseURL: string, query = "") =>
  `<iframe src="${baseURL}embed/${query}" title="Map" width="100%" height="480"></iframe>`;

test("the code on the map puts the same view into another page", async ({ page, baseURL }) => {
  await openMap(page, "?unit=SL0206&lang=kri");
  await page.getByText("Put dis map na yu yon pej").click();
  const html = await page.locator(".embed-code textarea").inputValue();
  expect(html).toContain(`src="${baseURL}embed/?`);

  const frame = await publish(page, html);
  await expect(frame.locator(".unit-readout")).toContainText("Falaba");
  await expect(frame.locator("html")).toHaveAttribute("lang", "kri");
  // Unreviewed Krio is marked as that wherever it goes.
  await expect(frame.getByRole("note")).toContainText("mashin");
  // The site around the map stays at home.
  for (const part of [".topbar", ".sidebar"]) await expect(frame.locator(part)).toHaveCount(0);
});

test("the way to the whole site opens beside the article, on the same view", async ({
  page,
  baseURL,
  context,
}) => {
  const frame = await publish(page, code(baseURL!, "?place=kroo-bay"));
  await expect(frame.locator(".unit-readout")).toContainText("Kroo Bay");
  const opened = context.waitForEvent("page");
  await frame.getByRole("link", { name: "Open the full map" }).click();
  const site = await opened;
  await expect(site.locator(".unit-readout")).toContainText("Kroo Bay");
  expect(page.url()).toBe(address);
});

test("the address of the main page, put into a frame, is the map for a frame", async ({
  page,
  baseURL,
}) => {
  // Neither low ground nor the satellite pictures may be used by a business, and
  // nobody knows whose page this is.
  await readyLayer(page, "terrain-susceptibility");
  const asked: string[] = [];
  page.on("request", (r) => asked.push(r.url()));
  const view = "?unit=SL0206&layer=terrain-susceptibility&bg=satellite&lang=kri";
  const frame = await publish(page, `<iframe src="${baseURL}${view}" title="Map" width="100%" height="480"></iframe>`);

  await expect(frame.locator(".unit-readout")).toContainText("Falaba");
  await expect(frame.locator("html")).toHaveAttribute("lang", "kri");
  await expect(frame.locator(".embed-bar")).toBeVisible();
  expect(await frame.locator("html").evaluate(() => location.href)).toBe(`${baseURL}embed/${view}`);
  for (const part of [".topbar", ".sidebar", ".legend"]) {
    await expect(frame.locator(part)).toHaveCount(0);
  }
  const ours = [new URL(baseURL!).origin, new URL(address).origin];
  expect(asked.filter((url) => url.includes("/layers/"))).toEqual([]);
  expect(asked.filter((url) => url.startsWith("http") && !ours.includes(new URL(url).origin))).toEqual([]);

  // Outside a frame it is itself.
  await openMap(page, view, "adm2");
  await expect(page.locator(".topbar")).toBeVisible();
});

test("a wheel on its way down the article is not caught by the map", async ({
  page,
  baseURL,
  isMobile,
}) => {
  test.skip(isMobile, "about mice");
  const frame = await publish(page, code(baseURL!));
  const box = (await page.locator("iframe").boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.wheel(0, 400);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(200);
  // It says what to do instead, for as long as the wheel turns.
  await expect(frame.locator(".maplibregl-cooperative-gesture-screen")).toContainText(
    "scroll to zoom the map",
  );
});

test("the credit and the scale are both readable in a narrow frame", async ({
  page,
  baseURL,
  isMobile,
}) => {
  // Chromium pretending to be a phone divides the width of a frame from another
  // site by the pixel ratio a second time. Narrow is narrow on any screen.
  test.skip(isMobile, "the frame is given the wrong width there");
  await page.setViewportSize({ width: 360, height: 740 });
  const frame = await publish(page, code(baseURL!));
  await expect(frame.locator(".maplibregl-ctrl-attrib")).toContainText("OCHA COD-AB");
  const [scale, credit] = await frame.locator(".map").evaluate((map) =>
    [".maplibregl-ctrl-scale", ".maplibregl-ctrl-attrib"].map((part) => {
      const { left, right } = map.querySelector(part)!.getBoundingClientRect();
      return { left, right };
    }),
  );
  expect(credit.left).toBeGreaterThanOrEqual(scale.right);
});
