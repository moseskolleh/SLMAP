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

const APP = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(APP, "out");
const METHODS = path.join(APP, "..", "..", "docs", "methods");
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

const required = [
  "index.html",
  "404.html",
  "offline/index.html",
  "sw.js",
  "api/manifest",
  "api/boundaries/adm1.json",
  "api/boundaries/adm2.json",
  "api/boundaries/adm3.json",
  ...methods,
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
for (const level of ["adm1", "adm2", "adm3"]) {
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

// --- every root-relative URL in the HTML is inside the site -------------------
function* htmlFiles(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* htmlFiles(full);
    else if (entry.name.endsWith(".html")) yield full;
  }
}
if (BASE) {
  const ATTR = /\b(?:href|src|action|content)="(\/[^"]*)"/g;
  for (const file of htmlFiles(OUT)) {
    const html = fs.readFileSync(file, "utf8");
    for (const [, url] of html.matchAll(ATTR)) {
      // "//host/x" is protocol-relative: another site, not a path on this one.
      if (url.startsWith("//")) continue;
      if (url === BASE || url.startsWith(`${BASE}/`)) continue;
      problems.push(
        `${path.relative(OUT, file)}: "${url}" is outside ${BASE}/ — ` +
          `a plain href or src needs withBase() from src/lib/base-path.ts`,
      );
    }
  }
}

if (problems.length) {
  console.error(`The export in out/ is not ready to publish:\n  ${problems.join("\n  ")}`);
  process.exit(1);
}
console.log(
  `Export OK: ${required.length} required files present` +
    (BASE ? `, every root-relative URL under ${BASE}/` : ", served from the domain root"),
);
