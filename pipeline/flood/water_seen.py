"""Where water has been seen: in what share of the clear views since 2015 was this spot water?

Digital Earth Africa has sorted every Landsat picture of the continent, pixel
by pixel, into water, dry ground and could not tell. For each year it counts
the clear views of a pixel and the views in which it was water. This adds the
years up and divides the one by the other. It does not decide what is water:
that is theirs, and is called WOfS, Water Observations from Space.
docs/methods/water-seen.md is the page for it.

What the number is not
----------------------
It is not how often a place floods. docs/flood-check.md is the check of that, and
the reason for this layer's name. The number is a share of the clear views, not of
the year. Clear views come in the dry months. In July and August there are hardly
any, so a place that is under water for just those two months can read zero. Nor is
Landsat likely to pass, under a clear sky, while a flood in a town lasts.
check_places.py, beside this file, measured what that means for four places in
Freetown that are known to flood: most of their ground reads zero, and around our
points for them none of it, away from the shore, more than 2%.

Nor does it say why there was water. A shore that the tide covers in up to half
of its clear views has a value, and so has a swamp where rice is grown. Of the
940 square kilometres that were wet in 5 to 50% of their views, 436 are within a
kilometre of the sea or of water joined to it.

What has no value
-----------------
Four kinds of ground are left empty, and none of them is ever given a zero. Inside
the country the map draws the lines there that stand for "not known":

  - Freetown, WOFS_LEFT_OUT. Floods are reported there that the record does not have,
    so its zeros are known to be false.
  - the other towns and the larger villages, as towns.py finds them. The floods of six
    of them that we looked for are not in the record either. A river that runs through
    one keeps its colour, because that it is water is known. A narrow one breaks off:
    its pixels are partly bank, and water in fewer of their views.
  - ground with fewer clear views than WOFS_MIN_CLEAR_VIEWS. Nearly all of it
    has none whatever: Digital Earth Africa leaves out slopes, where shadow
    looks like water. That is an eighth of the country.
  - what lies outside the country's outline, the sea included.

A pixel that was water in WOFS_PERMANENT_WATER of its clear views or more is a
river, a lake or the estuary. It has the colour of the top of the legend, whether it
was water half of the time or always. Left empty, it would have the lines, although
nothing is known better of it than that it is water.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402
import towns  # noqa: E402

LAYER = "water-seen"
#: From 0 to 100, not from 0 to 1. The name says so because wofs.py writes the
#: same thing as a fraction, in a band called "frequency", and a threshold made
#: for the one, like config.EXPOSURE_THRESHOLD, would be nonsense on the other.
BAND = "percent_of_clear_views"

ANNUAL = D.Product("wofs_ls_summary_annual")
YEARLY = r"\d{4}--P1Y"
#: What their two counts hold where there was no picture at all.
EMPTY = -999

CREDIT = ("Digital Earth Africa, Water Observations from Space, CC BY 4.0. Landsat data courtesy "
          f"of the U.S. Geological Survey. Towns from the {towns.CREDIT}")


def settings() -> dict:
    return {
        "algorithm": C.WOFS_ALGORITHM_VERSION,
        "first_year": int(C.FLOOD_START[:4]),
        "min_clear_views": C.WOFS_MIN_CLEAR_VIEWS,
        "permanent_water": C.WOFS_PERMANENT_WATER,
        "min_pixel_cover": C.OVERVIEW_MIN_VALID_FRACTION,
        "pixel_m": C.WOFS_PIXEL_M,
        "left_out": fields.districts_digest(C.WOFS_LEFT_OUT),
        "town_built": C.WOFS_TOWN_BUILT,
        "town_reach_m": C.WOFS_TOWN_REACH_M,
        "outline": fields.outline_digest(),
    }


def plan(store: D.Store | None = None,
         footprint: towns.Footprint | None = None) -> fields.Plan:
    store, footprint = store or D.Store(), footprint or towns.Footprint()
    # Less the tiles that are all sea. For one with land in it that has nothing
    # this is an error, and not a hole in the map.
    have = D.covered(store, ANNUAL, D.tiles_over(), YEARLY)
    made = when_made(store, min(have), unbroken(D.in_all(have)))
    # The years alone are not enough: one can be made again under the same name,
    # and in one tile only.
    files = D.fingerprint(store, ANNUAL, sorted(have), made, ("count_wet", "count_clear"))
    houses = footprint.fingerprint()
    return fields.Plan({**settings(), "years": made, "files": files, "towns": houses},
                       # A folder for each set of files. One that they make again has the
                       # same name, and the old one would be taken for it.
                       lambda work: build(store, sorted(have), made, work / files,
                                          lambda frame: footprint.over(frame, work / houses)))


def when_made(store: D.Store, tile: D.Tile, years: list[str]) -> dict[str, str]:
    """When Digital Earth Africa made each of these years. One tile answers for
    all of them: a year is made for the whole country on one day."""
    with ThreadPoolExecutor(D.READERS) as pool:
        return dict(zip(years, pool.map(lambda y: store.processed(ANNUAL, tile, y), years),
                        strict=True))


def unbroken(periods: list[str]) -> list[str]:
    """The years from FLOOD_START's to the newest that every tile has. The map
    says "since 2015", so a year that is missing in between is an error and
    not a shorter sum."""
    first = int(C.FLOOD_START[:4])
    years = [p for p in periods if int(p[:4]) >= first]
    expected = [f"{first + n}--P1Y" for n in range(len(years))]
    if not years or years != expected:
        raise D.DEAfricaError(
            f"{ANNUAL.name} does not have every year from {first} on for all of the country: "
            f"{', '.join(p[:4] for p in years) or 'none'}"
        )
    return years


def sums(store: D.Store, tile: D.Tile, years: list[str], work: Path):
    """(views in which it was water, clear views) of each pixel of one tile,
    over all of the years."""
    import numpy as np

    frame = D.Frame.of([tile])
    keys = [ANNUAL.key(tile, y, band) for y in years for band in ("count_wet", "count_clear")]
    with ThreadPoolExecutor(D.READERS) as pool:
        list(pool.map(lambda key: store.fetch(key, work), keys))

    def read(year, band):
        return D.mosaic(store, ANNUAL, year, band, [tile], frame, fill=EMPTY, dtype="int16",
                        work=work)

    # Their files are int16. A few hundred views over eleven years would still
    # fit, but a sum should not depend on that.
    wet, clear = np.zeros(frame.shape, np.int32), np.zeros(frame.shape, np.int32)
    for year in years:
        w, c = read(year, "count_wet"), read(year, "count_clear")
        seen = c != EMPTY
        if ((w != EMPTY) != seen).any() or ((w < 0) | (c < w))[seen].any():
            raise D.DEAfricaError(f"tile {tile.name}, {year[:4]}: these are not counts of views, "
                                  f"with {EMPTY} where there are none")
        wet += np.where(seen, w, 0)
        clear += np.where(seen, c, 0)
    return wet, clear


def judge(wet, clear):
    """(percent, enough, permanent): in what share of the clear views it was
    water, whether there were enough of them to say so, and whether it is a
    river, a lake or the estuary."""
    import numpy as np

    enough = clear >= C.WOFS_MIN_CLEAR_VIEWS
    percent = np.divide(100.0 * wet, clear, out=np.zeros(clear.shape), where=enough)
    return percent.astype(np.float32), enough, enough & (percent >= top())


def top() -> float:
    """The top of the legend, in percent. From there on it is permanent water."""
    # 100 * 0.55 is 55.00000000000001, and a pixel at 55% would be under it.
    return round(100 * C.WOFS_PERMANENT_WATER, 6)


def build(store: D.Store, tiles: list[D.Tile], made: dict[str, str], work: Path,
          towns_in) -> fields.Field:
    """`made`: the years to add up, and when each of them was made. `towns_in`: gives
    the ground of a frame that belongs to a town."""
    import numpy as np
    import publish
    from rasterio import windows

    [entry] = [x for x in publish.load()["layers"] if x["id"] == LAYER]
    if entry["domain"] != [0, top()]:
        raise ValueError(f"the legend of {LAYER} goes from {entry['domain']}, and the layer from "
                         f"0 to {top():g}, which is config.WOFS_PERMANENT_WATER")
    years = list(made)
    frame = D.Frame.of(tiles)
    ground = D.land(frame)
    # Touched, and not only when its middle is inside: no number on the map has any of
    # the city in it.
    city = ground & D.inside(fields.districts(C.WOFS_LEFT_OUT), frame, all_touched=True)
    town = ground & ~city & towns_in(frame)
    values = np.zeros(frame.shape, np.float32)
    shown = np.zeros(frame.shape, bool)
    thin = rivers = houses = 0
    for tile in tiles:
        here = frame.place(tile)
        if not ground[here].any():
            continue
        percent, enough, permanent = judge(*sums(store, tile, years, work / ANNUAL.name))
        # What is a river is known, in a town too.
        built = town[here] & ~permanent
        rest = ground[here] & ~city[here] & ~built
        values[here] = np.minimum(percent, top())
        shown[here] = rest & enough
        thin += int((rest & ~enough).sum())
        rivers += int((rest & permanent).sum())
        houses += int(built.sum())
    if not shown.any():
        raise D.DEAfricaError(f"no pixel has {C.WOFS_MIN_CLEAR_VIEWS} clear views")

    land, blank = int(ground.sum()), int(city.sum())
    print(f"  {years[0][:4]} to {years[-1][:4]}: {shown.sum() / land:.1%} of the country has a "
          f"value, {thin / land:.1%} was not seen often enough, {blank / land:.1%} is left out "
          f"as Freetown and {houses / land:.1%} as other towns. {rivers / land:.1%} is permanent "
          f"water")

    # The tiles are half as large again as the country, and the next step makes
    # several copies of what it is given.
    rows, columns = (np.flatnonzero(ground.any(axis=a)) for a in (1, 0))
    part = slice(rows[0], rows[-1] + 1), slice(columns[0], columns[-1] + 1)
    corner = windows.transform(windows.Window(columns[0], rows[0], 1, 1), frame.transform)
    del ground, city, town
    values, shown = values[part].copy(), shown[part].copy()
    out, valid, grid = D.to_degrees(values, shown, SimpleNamespace(transform=corner),
                                    C.WOFS_PIXEL_M)
    del values, shown
    # Said of the pixels of the map. Each is the mean of the source's pixels under
    # it, so fewer of them are exactly zero than of those.
    drawn = out[valid]
    print(f"  never seen wet: {(drawn == 0).mean():.1%} of what has a value; wet in 5% of the "
          f"views or more: {(drawn >= 5).mean():.1%}")
    path = fields.write(work / f"{LAYER}.tif", fields.held(out, 0, top()), valid, grid, BAND)
    return fields.Field(
        path=path,
        band=BAND,
        period=f"{years[0][:4]}-{years[-1][:4]}",
        # Of all the years, not of the last: an older one can be made again.
        updated=max(made.values()),
        credit=CREDIT,
    )
