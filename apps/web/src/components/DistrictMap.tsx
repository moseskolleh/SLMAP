import Link from "./Link";
import { locator } from "@/lib/locator";
import { unitIndex } from "@/lib/server-data";

/** Room in the sea for the names of the two districts too small to hold them,
 *  and the height each is written at. */
const SEA = 262;
const AT_SEA: Record<string, number> = { SL0402: 476, SL0401: 566 };

/** Smaller than this, a district has to be pointed out. */
const EASY_TO_MISS = 140;

/**
 * The districts as a drawing, each of them a link. The page around it has the
 * same links in words, so a keyboard or a screen reader is given those and not
 * the drawing as well.
 */
export default function DistrictMap({ here, names = false }: { here?: string; names?: boolean }) {
  const { width, height, districts, at } = locator();
  const units = new Map(unitIndex().map((u) => [u.pcode, u]));
  const left = names ? SEA : 8;

  const shown = here ? units.get(here) : undefined;
  let ring = null;
  if (shown) {
    const [w, s, e, n] = shown.bounds;
    const [[x1, y1], [x2, y2]] = [at([w, n]), at([e, s])];
    if (Math.max(x2 - x1, y2 - y1) < EASY_TO_MISS) {
      ring = <circle cx={(x1 + x2) / 2} cy={(y1 + y2) / 2} r={EASY_TO_MISS * 0.62} />;
    }
  }
  return (
    <svg
      className="district-map"
      viewBox={`${-left - (ring ? 40 : 0)} -8 ${width + left + 8 + (ring ? 40 : 0)} ${height + 16}`}
      aria-hidden="true"
    >
      {districts.map((d) => (
        <Link key={d.pcode} href={`/districts/${d.pcode}`} tabIndex={-1}>
          <path d={d.path} className={d.pcode === here ? "here" : undefined}>
            <title>{d.name}</title>
          </path>
        </Link>
      ))}
      {ring}
      {/* After all the shapes, or the next district is painted over them. */}
      {names &&
        districts.map((d) => {
          const y = AT_SEA[d.pcode];
          if (y === undefined) {
            const [x, middle] = at(units.get(d.pcode)!.at);
            return (
              <text key={d.pcode} x={x} y={middle}>
                {d.name}
              </text>
            );
          }
          return (
            <text key={d.pcode} className="at-sea" y={y}>
              <tspan x={-14}>Western Area</tspan>
              <tspan x={-14} dy="1.05em">
                {d.name.replace("Western Area ", "")}
              </tspan>
            </text>
          );
        })}
    </svg>
  );
}
