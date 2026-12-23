/**
 * GET /districts.svg: a drawing of the sixteen districts.
 *
 * The front page shows it until the map has arrived, and in place of the map
 * on a phone that cannot draw one. It is also a picture to put in a report,
 * so it carries its own source and names every shape.
 */
import { INK } from "@/lib/basemap";
import { bundledManifest } from "@/lib/manifest";
import { locator } from "@/lib/locator";
import { COUNTRY } from "@/lib/url-state";

export const dynamic = "force-static";

const escape = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");

export function GET(): Response {
  const { districts, at } = locator();
  // The frame the map opens with, so that the one lies on the other.
  const [w, s, e, n] = COUNTRY;
  const [left, top] = at([w, n]);
  const [right, bottom] = at([e, s]);
  const { light, dark } = INK;

  const svg = [
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${left} ${top} ${right - left} ${bottom - top}">`,
    "<title>The sixteen districts of Sierra Leone</title>",
    `<desc>${escape(bundledManifest.admin.source)}. Simplified for drawing: not for measuring.</desc>`,
    "<style>",
    `path{fill:${light.land};stroke:${light.line};stroke-opacity:.55;stroke-width:1.1px;stroke-linejoin:round;vector-effect:non-scaling-stroke}`,
    `@media(prefers-color-scheme:dark){path{fill:${dark.land};stroke:${dark.line}}}`,
    "</style>",
    ...districts.map(
      (d) => `<path id="${d.pcode}" d="${d.path}"><title>${escape(d.name)}</title></path>`,
    ),
    "</svg>",
  ].join("\n");

  return new Response(svg, { headers: { "Content-Type": "image/svg+xml; charset=utf-8" } });
}
