#!/usr/bin/env python3
"""Low ground: how far is this spot above the water that it drains to?

Height above the nearest drainage, HAND for short, from FABDEM. For every cell
of 30 m: follow the water down to the first stream, or to the sea, and take the
difference in height. docs/methods/terrain-susceptibility.md is the page for it.

    python3 pipeline/terrain/hand.py --sensitivity

prints that page's table: what the map would say if a stream began at another
size. The answer depends on that number more than on any other.

What it does, in order:

  1. The ground, a little further out than the country, so that a stream at the
     border has the water that comes to it from the other side.
  2. Which way each cell drains (kernels.route), and how many drain through it.
  3. A stream is a cell that HAND_ACCUMULATION_THRESHOLD cells drain through.
  4. How high the stream is there (kernels.bed): it never climbs, whatever
     bridges and trees are in the way.
  5. Each cell's own height less the height of the stream it comes to. Ground
     lower than its stream, behind a dam or in a hollow, counts as level with
     it: 0 is as low as it gets.

Ground more than HAND_MAX_M above its stream, where the legend ends, has no
colour. It is not "25 m" and it is not missing; it is out of the reach of the
question, and the words beside the legend say so.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import fields  # noqa: E402
from terrain import fabdem  # noqa: E402

LAYER = "terrain-susceptibility"
BAND = "hand"

#: The years in which the satellites behind FABDEM measured the ground.
PERIOD = "2010-2014"

#: Degrees around the country, some sixteen kilometres. A stream of a thousand
#: cells begins about one from its spring.
MARGIN = 0.15


def settings() -> dict:
    return {
        "algorithm": C.HAND_ALGORITHM_VERSION,
        "source": f"FABDEM {fabdem.VERSION}",
        "stream_cells": C.HAND_ACCUMULATION_THRESHOLD,
        "bridge_cells": C.HAND_BRIDGE_CELLS,
        "max_m": C.HAND_MAX_M,
        "step_m": C.HAND_STEP_M,
        "min_pixel_cover": C.OVERVIEW_MIN_VALID_FRACTION,
        "bbox": C.BBOX,
        "margin": MARGIN,
        "outline": fields.outline_digest(),
    }


def plan() -> fields.Plan:
    """FABDEM is one edition and does not change, so the settings are all that
    decides what the layer looks like."""
    return fields.Plan(settings(), build)


class Drainage:
    """The ground, and where the water on it goes. The slow part, a minute or
    two for the country, does not depend on where a stream begins."""

    def __init__(self, heights):
        from terrain import kernels

        self.kernels = kernels
        self.heights = heights
        self.columns = heights.shape[1]
        self.sea = kernels.sea_of(heights)
        self.direction, self.order = kernels.route(heights, self.sea)
        self.through = kernels.gather(self.direction, self.order, self.columns)

    def above(self, stream_cells: int | None = None):
        """Metres above the stream or the sea, and nan where water leaves the
        window before it comes to either."""
        import numpy as np

        k = self.kernels
        if stream_cells is None:
            stream_cells = C.HAND_ACCUMULATION_THRESHOLD
        stream = k.bed(self.heights, self.direction, self.order, self.through, self.columns,
                       stream_cells, C.HAND_BRIDGE_CELLS)
        out = k.above(self.heights, self.direction, self.order, stream, self.columns)
        out[self.sea] = 0
        return np.maximum(out, 0, out=out)


def country(window: fabdem.Window):
    """True for a cell whose centre is in Sierra Leone."""
    from rasterio.features import rasterize

    return rasterize(fields.outline(), window.shape, transform=window.transform).astype(bool)


def build(work: Path) -> fields.Field:
    import numpy as np
    import publish

    [entry] = [x for x in publish.load()["layers"] if x["id"] == LAYER]
    low, high = entry["domain"]
    if low != 0:
        raise ValueError(f"the legend of {LAYER} starts at {low}, and nothing is below its stream")
    if high != C.HAND_MAX_M:
        raise ValueError(f"the legend of {LAYER} ends at {high} m, and config.HAND_MAX_M, which "
                         f"the methods page gives, is {C.HAND_MAX_M}")

    window = fabdem.Window.around(C.BBOX, MARGIN)
    drainage = Drainage(fabdem.heights(window, work / "fabdem"))
    above = drainage.above()
    inside = country(window)
    known = inside & np.isfinite(above)
    if known.sum() < 0.99 * inside.sum():
        raise ValueError(f"{1 - known.sum() / inside.sum():.0%} of the country has no height above "
                         f"drainage: its water leaves the window before it comes to a stream")
    print(f"  {(above[known] <= C.HAND_MAX_M).mean():.0%} of the country is within "
          f"{C.HAND_MAX_M} m of the stream or the sea that it drains to")

    shown = known & (above <= C.HAND_MAX_M)
    above = np.round(np.where(shown, above, 0) / C.HAND_STEP_M) * C.HAND_STEP_M
    path = fields.write(work / f"{LAYER}.tif", above, shown, window.transform, BAND)
    return fields.Field(
        path=path,
        band=BAND,
        period=PERIOD,
        updated=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        credit=fabdem.CREDIT,
    )


def sensitivity(work: Path) -> str:
    """The table of the methods page, as markdown."""
    import numpy as np

    window = fabdem.Window.around(C.BBOX, MARGIN)
    drainage = Drainage(fabdem.heights(window, work / "fabdem"))
    inside = country(window)
    chosen = drainage.above()[inside]
    # One cell, in square kilometres, in the middle of the country.
    cell = (111.32 / fabdem.PER_DEGREE) ** 2 * float(np.cos(np.radians(C.CENTER[1])))
    top = C.HAND_MAX_M
    lines = ["| A stream begins at | Which is | Within 2 m | Within 5 m | Within 10 m "
             f"| Within {top} m | Moves by more than 5 m |",
             "|---|---|---|---|---|---|---|"]
    for cells in sorted({*C.HAND_SENSITIVITY, C.HAND_ACCUMULATION_THRESHOLD}):
        this = cells == C.HAND_ACCUMULATION_THRESHOLD
        above = chosen if this else drainage.above(cells)[inside]
        both = np.isfinite(above) & np.isfinite(chosen) & (np.minimum(above, chosen) <= top)
        moved = np.abs(np.minimum(above, top) - np.minimum(chosen, top))[both] > 5
        mark = "**" if this else ""
        shares = " | ".join(f"{mark}{np.mean(above <= m):.0%}{mark}" for m in (2, 5, 10, top))
        lines.append(f"| {mark}{cells:,} cells{mark} | {cells * cell:.2g} km² | {shares} | "
                     + ("–" if this else f"{moved.mean():.0%}") + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sensitivity", action="store_true", required=True,
                   help="print what other sizes of stream would give")
    p.add_argument("--work", type=Path, default=C.WORK / LAYER)
    a = p.parse_args(argv)
    print(sensitivity(a.work))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
