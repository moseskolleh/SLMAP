/**
 * The boxes that open over the map keep their scrolling apart from their
 * rounded, opaque card.
 *
 * A box over the WebGL map that is rounded, has a background and actually
 * scrolls makes Chromium leave out a piece of the map canvas the size of that
 * box, mirrored top to bottom, so the page shows through as a blank
 * rectangle. On a phone, tapping a district did exactly that. The unit readout,
 * the search results and the legend are each built as a card that never scrolls,
 * holding a scroller that paints no background of its own; see `.unit-body` in
 * globals.css. The credits are the other way round: a card in a corner that
 * scrolls. Only a browser shows the bug itself. This test keeps the CSS
 * that avoids it from being folded back into one element.
 */
import { describe, expect, it } from "vitest";
import fs from "node:fs";
import path from "node:path";

const css = fs
  .readFileSync(path.join(__dirname, "..", "src", "app", "globals.css"), "utf8")
  .replace(/\/\*[\s\S]*?\*\//g, "");

/** The body of every rule for `selector`, wherever it is said to be: media queries
 *  are included, and so is the scroller of the one card that has rules of its own. */
function rules(selector: string): string[] {
  const out: string[] = [];
  for (const [, selectors, body] of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const some = selectors.split(",").map((s) => s.trim());
    if (some.some((s) => s === selector || s.endsWith(` ${selector}`))) out.push(body);
  }
  return out;
}

const properties = (body: string) =>
  body
    .split(";")
    .map((d) => d.split(":")[0].trim())
    .filter(Boolean);

const PAIRS: [card: string, scroller: string][] = [
  [".unit-readout", ".unit-body"],
  // In a low window all of the card scrolls: the head with the body.
  [".unit-readout", ".report-all"],
  [".search-results", ".search-results ul"],
  [".legend", ".legend-body"],
  [".map .maplibregl-ctrl.maplibregl-ctrl-attrib", ".map .maplibregl-ctrl-bottom-right"],
];

describe.each(PAIRS)("%s and %s", (card, scroller) => {
  it("the card does not scroll", () => {
    const found = rules(card);
    expect(found.length).toBeGreaterThan(0);
    for (const body of found) {
      expect(properties(body).filter((p) => p.startsWith("overflow"))).toEqual([]);
    }
  });

  it("the scroller scrolls, and has no background or rounded corners", () => {
    const found = rules(scroller);
    expect(found.some((body) => /overflow-y:\s*auto/.test(body))).toBe(true);
    for (const body of found) {
      expect(
        properties(body).filter((p) => p.startsWith("background") || p === "border-radius"),
      ).toEqual([]);
    }
  });
});
