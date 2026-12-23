/**
 * The browser tests. They run against the static export, which is what
 * readers are served, under the base path it has on GitHub Pages:
 *
 *   export NEXT_PUBLIC_BASE_PATH=/SLMAP
 *   export NEXT_PUBLIC_BASEMAP_URL=/SLMAP/sierra-leone-basemap.pmtiles
 *   npm run build:pages
 *   npm run e2e
 *
 * The second line tells the build that there will be a background map. The
 * tests bring a small one of their own, e2e/small-map.mjs, and use that even
 * where `npm run basemap` has made the real one.
 *
 * Nothing leaves the machine: e2e/fixtures.ts refuses every other host.
 */
import { defineConfig, devices } from "@playwright/test";

const PORT = 4173;
const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const url = `http://localhost:${PORT}${BASE}/`;

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  reporter: "list",
  timeout: 45_000,
  // The map is drawn in software on a CI machine, and takes its time.
  expect: { timeout: 15_000 },
  use: {
    baseURL: url,
    trace: "off",
    // What a test answers a request with has to reach the page. The worker
    // would be in between, so it is let in only where it is what is tested.
    serviceWorkers: "block",
    launchOptions: {
      // A Chromium that is already installed, where there is one.
      executablePath: process.env.CHROMIUM_PATH || undefined,
      args: ["--enable-unsafe-swiftshader"],
    },
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1280, height: 800 } } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: {
    command: "node e2e/pages-server.mjs",
    url,
    env: { PORT: String(PORT), NEXT_PUBLIC_BASE_PATH: BASE, SMALL_BASEMAP: "1" },
    reuseExistingServer: !process.env.CI,
  },
});
