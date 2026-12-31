/**
 * Checks the static export in out/ before it is published to GitHub Pages.
 *
 * `next build` already fails on anything that cannot be exported. What it does
 * not catch is a page that exports fine and then breaks under a base path: a
 * plain href="/methods/x" in server-rendered HTML is valid at a domain root and
 * a 404 at https://<owner>.github.io/SLMAP/. That is the bug this checks for,
 * along with the files the map cannot work without.
 *
 * Run after `npm run build:pages`, with the same NEXT_PUBLIC_BASE_PATH.
 * Exits non-zero, with every problem listed, if anything is wrong.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const APP = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(APP, "out");
const REPOSITORY = path.join(APP, "..", "..");
const METHODS = path.join(REPOSITORY, "docs", "methods");
const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

const problems = [];
const read = (rel) => fs.readFileSync(path.join(OUT, rel), "utf8");
const exists = (rel) => fs.existsSync(path.join(OUT, rel));

if (!fs.existsSync(OUT)) {
  console.error(`No export at ${OUT}. Run \`npm run build:pages\` first.`);
  process.exit(1);
}

// --- the files the site cannot work without --------------------------------
const methods = fs
  .readdirSync(METHODS)
  .filter((f) => f.endsWith(".md") && f !== "README.md")
  .map((f) => `methods/${f.replace(/\.md$/, "")}/index.html`);

const LEVELS = ["adm1", "adm2", "adm3"];
const districts = JSON.parse(
  fs.readFileSync(path.join(REPOSITORY, "data", "sle-adm2.geojson"), "utf8"),
).features.map((f) => f.properties.pcode);

const required = [
  "index.html",
  "404.html",
  "offline/index.html",
  "embed/index.html",
  "about/index.html",
  "data/index.html",
  "districts/index.html",
  "floods/index.html",
  "methods/index.html",
  ...methods,
  ...districts.map((pcode) => `districts/${pcode}/index.html`),
  // What the map is drawn from.
  "sw.js",
  "api/manifest",
  "api/places.json",
  "districts.svg",
  ...LEVELS.map((level) => `api/outlines/${level}.json`),
  // What people take away.
  ...LEVELS.map((level) => `api/boundaries/${level}.json`),
  "downloads/districts.csv",
  "downloads/places-osm.csv",
  "downloads/places-freetown.csv",
  "downloads/reported-floods.csv",
  // What other machines read.
  "manifest.webmanifest",
  "robots.txt",
  "sitemap.xml",
  "icons/icon.svg",
  "icons/icon-192.png",
  "icons/icon-512.png",
  "icons/maskable-512.png",
  "icons/apple-touch-icon.png",
  "og/home.png",
  ...districts.map((pcode) => `og/${pcode}.png`),
];
for (const rel of required) {
  if (!exists(rel)) problems.push(`missing ${rel}`);
}

// --- the data is what the map expects ----------------------------------------
if (exists("api/manifest")) {
  try {
    const resolved = JSON.parse(read("api/manifest"));
    if (typeof resolved?.manifest?.schemaVersion !== "number") {
      problems.push("api/manifest is not a resolved manifest: no manifest.schemaVersion");
    }
  } catch (e) {
    problems.push(`api/manifest is not JSON: ${e.message}`);
  }
}
for (const level of LEVELS) {
  const rel = `api/boundaries/${level}.json`;
  if (!exists(rel)) continue;
  try {
    const gj = JSON.parse(read(rel));
    if (gj.type !== "FeatureCollection" || !gj.features?.length) {
      problems.push(`${rel} is not a non-empty FeatureCollection`);
    }
  } catch (e) {
    problems.push(`${rel} is not JSON: ${e.message}`);
  }
}

// --- the background map, when this build was given one ---------------------------
// Without it the site still works, so that is not a problem, only worth saying.
// A file that is there and is no map, or that the app was not told about, is one.
const BASEMAP = "sierra-leone-basemap.pmtiles";
const CHUNKS = path.join("_next", "static", "chunks");
const scripts = exists(CHUNKS)
  ? fs.readdirSync(path.join(OUT, CHUNKS)).filter((f) => f.endsWith(".js")).map((f) => path.join(CHUNKS, f))
  : [];
let background = "none in out/";
if (exists(BASEMAP)) {
  const file = fs.openSync(path.join(OUT, BASEMAP));
  const head = Buffer.alloc(127);
  fs.readSync(file, head);
  fs.closeSync(file);
  // PMTiles, the third version, and vector tiles in it.
  if (head.toString("latin1", 0, 7) !== "PMTiles" || head[7] !== 3 || head[99] !== 1) {
    problems.push(`${BASEMAP} is not a file of vector tiles`);
  }
  if (!scripts.some((rel) => read(rel).includes(`${BASE}/${BASEMAP}`))) {
    problems.push(`${BASEMAP} is there, but no script asks for it — see next.config.mjs`);
  }
  const size = fs.statSync(path.join(OUT, BASEMAP)).size;
  background = `${Math.round(size / 1e6)} MB, zoom ${head[100]} to ${head[101]}`;
}

// --- every link in the HTML leads somewhere on the site ------------------------
function* htmlFiles(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* htmlFiles(full);
    else if (entry.name.endsWith(".html")) yield path.relative(OUT, full);
  }
}
const pages = new Map([...htmlFiles(OUT)].map((rel) => [rel, read(rel)]));

/** What is wrong with a link on the page `from`, if anything is. */
function wrong(url, from) {
  // "//host/x" is protocol-relative: another site, not a path on this one.
  if (url.startsWith("//")) return;
  let target = from;
  if (url.startsWith("/")) {
    if (BASE && url !== BASE && !url.startsWith(`${BASE}/`)) {
      return (
        `is outside ${BASE}/ — a plain href or src needs withBase() ` +
        `from src/lib/base-path.ts`
      );
    }
    target = decodeURIComponent(url.slice(BASE.length).replace(/[?#].*$/, "")).slice(1);
    if (target === "" || target.endsWith("/")) target += "index.html";
    if (!exists(target)) return "leads to nothing";
    if (fs.statSync(path.join(OUT, target)).isDirectory()) {
      return "is a redirect to the same address with a slash — see pagePath() in src/lib/site.ts";
    }
  }
  const id = /#(.+)$/.exec(url)?.[1];
  if (id && !pages.get(target)?.includes(`id="${id}"`)) return `has no id="${id}" at the end of it`;
}

// `content` holds a path in some <meta> elements, and a colour in others.
const ATTR = /\b(?:(?:href|src|action)="([/#][^"]*)"|content="(\/[^"]*)")/g;
let links = 0;
for (const [from, html] of pages) {
  for (const url of new Set([...html.matchAll(ATTR)].map((m) => m[1] ?? m[2]))) {
    links += 1;
    const what = wrong(url, from);
    if (what) problems.push(`${from}: "${url}" ${what}`);
  }
}

// --- what the map costs to open, compressed ------------------------------------
// ROADMAP 9.3. Whoever this is for pays by the megabyte and may be on 2G, where
// 100 KB is some twenty seconds. The limits are a little over what each weighs
// today: they are there to make somebody notice, not to be met by raising them.
const KB = 1000;
const weigh = (rel) => gzipSync(fs.readFileSync(path.join(OUT, rel))).length / KB;
const weights = [];
if (exists("index.html")) {
  const front = pages.get("index.html");
  const parts = new Set();
  for (const [tag] of front.matchAll(/<(?:script|link)\b[^>]*>/g)) {
    // `nomodule` is for browsers too old to run the rest.
    const url = /(?:src|href)="([^"]+\.(?:js|css))"/.exec(tag)?.[1];
    if (url && !/nomodule/i.test(tag)) parts.add(decodeURIComponent(url.slice(BASE.length + 1)));
  }
  const library = scripts.find((rel) => read(rel).includes("maplibregl-canvas"));
  weights.push(
    { what: "the front page", limit: 160, is: [...parts].reduce((n, p) => n + weigh(p), weigh("index.html")) },
    { what: "the map library", limit: 300, is: library ? weigh(library) : Infinity },
    { what: "the districts", limit: 100, is: weigh("api/outlines/adm2.json") },
  );
  for (const { what, is, limit } of weights) {
    if (is > limit) problems.push(`${what}: ${Math.round(is)} KB compressed, and the limit is ${limit}`);
  }
}

if (problems.length) {
  console.error(`The export in out/ is not ready to publish:\n  ${problems.join("\n  ")}`);
  process.exit(1);
}
console.log(
  `Export OK: ${required.length} required files present, ${links} links on ${pages.size} pages ` +
    `lead somewhere${BASE ? ` under ${BASE}/` : ""}.\n` +
    `Compressed: ${weights.map((w) => `${w.what} ${Math.round(w.is)} KB`).join(", ")}.\n` +
    `Background map: ${background}.`,
);
