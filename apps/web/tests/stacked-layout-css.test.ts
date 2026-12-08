/**
 * On a phone the map and the layer sheet are stacked in .body, under the top
 * bar, and they have to fit in what .body has. ROADMAP 2.6.
 *
 * They used to be sized in vh: the map 58vh, the sheet up to 42vh. That is the
 * whole screen, with nothing left for the top bar, so the pair overflowed
 * .body; and because .body is column-reverse there, the overflow went upward
 * and the map lay over the search box, the language switch and Copy link, and
 * took their taps. Only a browser shows the overlap itself. This test keeps
 * the sizing from going back to the viewport.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";

const css = fs
  .readFileSync(path.join(__dirname, "..", "src", "app", "globals.css"), "utf8")
  .replace(/\/\*[\s\S]*?\*\//g, "");

/** The text between the braces of each `@media` block, with its query. */
function mediaBlocks(source: string): { query: string; body: string }[] {
  const out: { query: string; body: string }[] = [];
  for (const m of source.matchAll(/@media([^{]*)\{/g)) {
    let depth = 1;
    let i = m.index! + m[0].length;
    const start = i;
    for (; depth > 0 && i < source.length; i++) {
      if (source[i] === "{") depth++;
      else if (source[i] === "}") depth--;
    }
    out.push({ query: m[1].trim(), body: source.slice(start, i - 1) });
  }
  return out;
}

/** The declarations of every rule in `source` whose selector list names
 *  `selector` exactly, as property → value. */
function rules(source: string, selector: string): Record<string, string>[] {
  const out: Record<string, string>[] = [];
  for (const [, selectors, body] of source.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (!selectors.split(",").map((s) => s.trim()).includes(selector)) continue;
    const decls: Record<string, string> = {};
    for (const d of body.split(";")) {
      const at = d.indexOf(":");
      if (at > 0) decls[d.slice(0, at).trim()] = d.slice(at + 1).trim();
    }
    out.push(decls);
  }
  return out;
}

/** The last value a block gives `property` on `selector`, as the cascade would. */
const last = (source: string, selector: string, property: string) =>
  rules(source, selector)
    .map((r) => r[property])
    .filter((v) => v !== undefined)
    .at(-1);

const growOf = (flex: string | undefined) => (flex ? Number(flex.split(/\s+/)[0]) : NaN);

const VIEWPORT_UNIT = /\d(?:[sld]?vh|[sld]?vmin|[sld]?vmax)\b/;

describe("the stacked map and layer sheet", () => {
  it("are not sized against the viewport anywhere", () => {
    for (const selector of [".body", ".map-wrap", ".sidebar"]) {
      const found = rules(css, selector);
      expect(found.length).toBeGreaterThan(0);
      for (const decls of found) {
        for (const [property, value] of Object.entries(decls)) {
          expect(`${selector} { ${property}: ${value} }`).not.toMatch(VIEWPORT_UNIT);
        }
      }
    }
  });

  const stacked = mediaBlocks(css).filter(
    (b) => last(b.body, ".body", "flex-direction") === "column-reverse",
  );

  it("are stacked in at least one media query", () => {
    expect(stacked.length).toBeGreaterThan(0);
  });

  describe.each(stacked.map((b) => [b.query, b.body]))("@media %s", (_query, body) => {
    it("split .body between them, the map taking the larger share", () => {
      const map = growOf(last(body, ".map-wrap", "flex"));
      const sheet = growOf(last(body, ".sidebar", "flex"));
      expect(map).toBeGreaterThan(sheet);
      expect(sheet).toBeGreaterThan(0);
    });

    it("can each shrink to their share, whatever their content", () => {
      expect(last(body, ".map-wrap", "min-height")).toBe("0");
      expect(last(body, ".sidebar", "min-height")).toBe("0");
    });
  });
});
