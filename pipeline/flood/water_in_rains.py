#!/usr/bin/env python3
"""Under water in the rains: in how many of the last nine rainy seasons did the radar see
water here?

From July to November clouds hide the country from most satellites. Those of Sentinel-1 have a
radar, which sees through them. rainy_seasons.py has counted on how many evenings of a season
there was water at a place, one evening in twelve days. This makes a layer of the map from its
counts. A season with water is one with RAINS_WET_PASSES such evenings or more, and the number
on the map is how many of the last RAINS_SEASONS seasons were. docs/methods/water-in-rains.md is
the page for it.

What the number is not
----------------------
It is not how often a place floods, and so the word is not in the layer's name. A swamp that
stands under water every year is not a flood. And the radar misses most of the floods that people
report, which are in towns, or over within a day: docs/radar-check.md is the check of that.

What has no value
-----------------
There is no zero. A place where the radar saw no water is blank, as is one where it cannot see
any. The two are hard to tell apart: the bolis in the north are under water every year, with the
grass standing out of it, and on that grass the radar has water on a twentieth of the ground. A
colour for "no season" would say of all the rest that it stays dry.

So a place has a value when it was under water in one season or more. Even then it has none

  - outside the country, in Freetown, and in the other towns and larger villages, which
    are left out as in water_seen.py;
  - on ground that is built-up or bare, and within RAINS_HARD_M of it. A runway, sand, gravel
    and the ground of a mine are as smooth as water, and as dark to the radar. The runway of
    Lungi would have a colour along most of its length;
  - on RAINS_AIRFIELDS, where the mown grass is as smooth;
  - on ground that slopes, where no water stands. Smooth grass and rock on a hillside look like
    it: before this was left out, most of what had a colour in Kono was that;
  - in the sea, the rivers and the lakes, and within RAINS_SHORE_M of them, where the shore
    itself moves;
  - where fewer than RAINS_MIN_PASSES passes saw it in one of the seasons.

Run by itself, this prints the numbers that the methods page is written from. It needs the
counts under apps/web/public/seasons/, where rainy_seasons.py puts them, and a few minutes:

    python3 pipeline/flood/water_in_rains.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402
import landcover  # noqa: E402
import towns  # noqa: E402
from flood import radar  # noqa: E402
from flood import rainy_seasons as S  # noqa: E402
from flood import water_seen as W  # noqa: E402

LAYER = "water-in-rains"
BAND = "seasons_with_water"

#: Ground that is as smooth as water.
HARD = (landcover.BUILT_UP, landcover.BARE)


def credit(years: list[int]) -> str:
    return (f"{S.credit(f'{years[0]}-{years[-1]}')}. Rivers, lakes and the sea from Water "
            f"Observations from Space, Digital Earth Africa, CC BY 4.0, by Landsat data courtesy "
            f"of the U.S. Geological Survey. Towns from the {towns.CREDIT}. Built-up and bare "
            f"ground: {landcover.CREDIT}")


def settings() -> dict:
    return {
        "algorithm": C.RAINS_ALGORITHM_VERSION,
        "counts": S.settings(),
        "seasons": C.RAINS_SEASONS,
        "wet_passes": C.RAINS_WET_PASSES,
        "min_passes": C.RAINS_MIN_PASSES,
        "shore_m": C.RAINS_SHORE_M,
        "hard_m": C.RAINS_HARD_M,
        "slope_deg": C.RAINS_SLOPE_DEG,
        "slope_m": C.RAINS_SLOPE_M,
        "airfields": [list(one) for one in C.RAINS_AIRFIELDS],
        "min_pixel_cover": C.RAINS_OVERVIEW_FRACTION,
        # What is a river, and what is a town.
        "water_seen": W.settings(),
        "outline": fields.outline_digest(),
    }


def plan(store: D.Store | None = None, footprint: towns.Footprint | None = None,
         cover: landcover.WorldCover | None = None, pictures: D.Store | None = None) -> fields.Plan:
    counts, around = counts_of_today(), Around(store, footprint, cover, pictures)
    return fields.Plan(
        {**settings(), "seasons_counted": {str(y): one["recipe"] for y, one in counts.items()},
         "rivers_and_towns": around.rivers, "cover": around.kinds,
         "angles": S.digest(around.angles)},
        lambda work: build(counts, around, work))


def counts_of_today() -> dict[int, dict]:
    """What rainy_seasons.py's list says of the newest seasons, as many as the map adds up."""
    folder, way = S.PUBLIC / S.FOLDER, S.way()
    # One that could not be counted again keeps its old count. That will do as long as it was
    # counted as the methods page says.
    counts = {year: one for year, one in S.index_in(folder).items() if one["way"] == way}
    years = S.newest(counts)
    if not years:
        raise D.DEAfricaError(
            f"{folder} does not have the counts of {C.RAINS_SEASONS} rainy seasons in a row, made "
            f"with the settings of today. It has {', '.join(map(str, sorted(counts))) or 'none'}. "
            f"rainy_seasons.py makes them")
    return {year: counts[year] for year in years}


class Around:
    """The maps that say which ground has no value, on the grid of the counts."""

    def __init__(self, store: D.Store | None = None, footprint: towns.Footprint | None = None,
                 cover: landcover.WorldCover | None = None, pictures: D.Store | None = None):
        self.store, self.footprint = store or D.Store(), footprint or towns.Footprint()
        self.cover = cover or landcover.WorldCover()
        self.pictures = pictures or D.Store(radar.BUCKET)
        self.box, self.frame = S.country(), D.Frame.of(D.tiles_over())
        #: What they are made from today. Each set of files has a folder of its own, or an old
        #: one under the same name would be taken for a new one.
        self.rivers = W.plan(self.store, self.footprint).recipe
        self.kinds = self.cover.fingerprint()
        self.angles = S.angle_files(self.pictures, self.box)

    def country(self):
        return radar.inside(self.box, fields.outline())

    def a_town(self, work: Path):
        """True in Freetown, and in the other towns and larger villages."""
        found = self.footprint.over(self.frame, work / self.rivers["towns"])
        return ((radar.lay(self.box, self.frame, found, 0) > 0)
                | radar.inside(self.box, fields.districts(C.WOFS_LEFT_OUT), all_touched=True))

    def landsat(self, work: Path):
        """In what share of the clear views it was water, percent, as water_seen.py has it.
        -1 where there are too few of them."""
        import numpy as np

        percent = np.full(self.frame.shape, -1, np.float32)
        years, files = list(self.rivers["years"]), work / self.rivers["files"] / W.ANNUAL.name
        for tile in D.covered(self.store, W.ANNUAL, D.tiles_over(), W.YEARLY):
            if D.land(D.Frame.of([tile])).any():
                share, enough, _ = W.judge(*W.sums(self.store, tile, years, files))
                percent[self.frame.place(tile)] = np.where(enough, share, -1)
        return radar.lay(self.box, self.frame, percent, -1)

    def permanent(self, work: Path):
        """True in the sea, the rivers and the lakes."""
        return self.landsat(work) >= W.top()

    def hard(self, work: Path):
        """True where the ground is built-up or bare."""
        return self.cover.has(HARD, self.box, work / self.kinds)

    def airfield(self):
        """True on the airfields that are left out."""
        return radar.inside(self.box, [circle(*where) for _, *where in C.RAINS_AIRFIELDS])

    def sloping(self, work: Path):
        """True where more than half of the ground around is turned from level."""
        turned = S.slopes(self.pictures, self.angles, self.box, work / S.digest(self.angles))
        return D.adds_up(turned, C.RAINS_SLOPE_M, *self.box.pixel, 1, piece=radar.PIECE)

    def within(self, metres: float, of):
        """True no further than so many metres from a pixel that is True in `of`."""
        return D.adds_up(of, metres, *self.box.pixel, 1, piece=radar.PIECE)


def circle(lng: float, lat: float, metres: float) -> dict:
    """So far around a place, as a shape in degrees."""
    tall, wide = metres / 111_132, metres / (111_320 * math.cos(math.radians(lat)))
    turns = [2 * math.pi * n / 64 for n in range(65)]
    return {"type": "Polygon", "coordinates": [
        [[lng + wide * math.cos(turn), lat + tall * math.sin(turn)] for turn in turns]]}


#: Rows of a file of counts that are read at a time: a few of its own blocks.
STRIPE = 2048


def stripes(one: dict, *, tides: bool = False):
    """(rows, passes with water, passes that saw the place) of the count of a season, from the
    north to the south. `tides`: with those at high tide."""
    height = S.country().shape[0]
    for top in range(0, height, STRIPE):
        rows = slice(top, min(top + STRIPE, height))
        yield rows, *S.water_and_seen(S.PUBLIC / S.FOLDER / one["file"], rows, tides=tides)


def add_up(counts: dict[int, dict], wet: int | None = None, *, tides: bool = False):
    """(in how many of these seasons a place was under water, whether each of them saw it often
    enough). `wet`: on how many passes there has to be water, if not on RAINS_WET_PASSES."""
    import numpy as np

    shape = S.country().shape
    many, enough = np.zeros(shape, np.uint8), np.ones(shape, bool)
    for one in counts.values():
        for rows, water, seen in stripes(one, tides=tides):
            many[rows] += water >= (wet or C.RAINS_WET_PASSES)
            enough[rows] &= seen >= C.RAINS_MIN_PASSES
    return many, enough


def build(counts: dict[int, dict], around: Around, work: Path) -> fields.Field:
    import numpy as np
    import publish

    [entry] = [x for x in publish.load()["layers"] if x["id"] == LAYER]
    if entry["domain"] != [1, C.RAINS_SEASONS]:
        raise ValueError(f"the legend of {LAYER} goes from {entry['domain']}, and the layer from "
                         f"1 to {C.RAINS_SEASONS}, which is config.RAINS_SEASONS")
    years, box = sorted(counts), around.box
    many, enough = add_up(counts)
    shown = around.country()
    land = np.count_nonzero(shown)
    shown &= many > 0
    print(f"  {years[0]} to {years[-1]}: water in one season or more on {km2(shown, box):,.0f} "
          f"km². Of that is left blank")
    for what, where in (
            ("what was seen too seldom", lambda: ~enough),
            ("Freetown, the other towns and the larger villages", lambda: around.a_town(work)),
            (f"the sea, rivers and lakes, and {C.RAINS_SHORE_M} m along them",
             lambda: around.within(C.RAINS_SHORE_M, around.permanent(work))),
            (f"built-up and bare ground, and {C.RAINS_HARD_M} m around it",
             lambda: around.within(C.RAINS_HARD_M, around.hard(work))),
            (f"the airfields of {' and '.join(name for name, *_ in C.RAINS_AIRFIELDS)}",
             around.airfield),
            (f"ground that slopes by {C.RAINS_SLOPE_DEG} degrees or more",
             lambda: around.sloping(work))):
        gone = shown & where()
        shown &= ~gone
        print(f"    {km2(gone, box):7,.1f} km²: {what}")
    if not shown.any():
        raise D.DEAfricaError("no place was under water in any of the seasons")
    print(f"  {km2(shown, box):,.0f} km² have a value, {np.count_nonzero(shown) / land:.2%} of the "
          f"country. By the number of seasons: "
          + ", ".join(f"{n}: {km2(shown & (many == n), box):,.1f} km²"
                      for n in range(1, C.RAINS_SEASONS + 1)))
    path = fields.write(work / f"{LAYER}.tif", many.astype(np.float32), shown, box.transform, BAND)
    return fields.Field(
        path=path,
        band=BAND,
        period=f"{years[0]}-{years[-1]}",
        updated=max(one["counted"] for one in counts.values()),
        credit=credit(years),
        cover=C.RAINS_OVERVIEW_FRACTION,
    )


def km2(mask, box: radar.Box) -> float:
    import numpy as np

    return np.count_nonzero(mask) * box.km2


# --- the numbers of the methods page --------------------------------------------------


def main() -> int:
    import numpy as np
    from flood.check_places import rows_of, table

    counts, around, work = counts_of_today(), Around(), C.WORK / LAYER
    box, country = around.box, around.country()
    ground = country & ~around.a_town(work) & ~around.airfield()
    share, hard, slopes = around.landsat(work), around.hard(work), around.sloping(work)
    rivers = share >= W.top()
    all_, five = f"in all {C.RAINS_SEASONS}", f"in {C.RAINS_SEASONS // 2 + 1} or more"

    def shown(many, enough, shore: float = C.RAINS_SHORE_M, beside: float = C.RAINS_HARD_M,
              level=~slopes):
        return (ground & level & (many > 0) & enough & ~around.within(shore, rivers)
                & ~around.within(beside, hard))

    many, enough = add_up(counts)
    here = shown(many, enough)
    total, land = km2(here, box), km2(country, box)
    by_number = [km2(here & (many == n), box) for n in range(1, C.RAINS_SEASONS + 1)]
    table(f"Under water in the rains, {min(counts)} to {max(counts)}",
          ["Seasons", "km²", "Of what has a value"],
          [[n, f"{size:,.0f}", f"{size / total:.0%}"] for n, size in enumerate(by_number, 1)])
    print(f"\nTogether {total:,.0f} km², {total / land:.2%} of the country.")

    ones = here & (many == 1)
    wet, once = {}, np.zeros(box.shape, bool)
    for year, one in sorted(counts.items()):
        wet[year] = np.zeros(box.shape, bool)
        for rows, water, _ in stripes(one):
            wet[year][rows] = here[rows] & (water >= C.RAINS_WET_PASSES)
            once[rows] |= (water > 0) & (water < C.RAINS_WET_PASSES)
        wet[year] = [km2(wet[year], box), km2(wet[year] & ones, box)]
    table("In which seasons", ["", "km² under water", "of that, in no other season"],
          [[year, f"{size:,.0f}", f"{alone:,.0f}"] for year, (size, alone) in wet.items()])
    beside = ones & around.within(C.RADAR_AROUND_M, here & (many > 1))
    table("What the ground with one season is", ["", "km²", "of it"],
          [[what, f"{km2(where, box):,.0f}", f"{km2(where, box) / by_number[0]:.0%}"]
           for what, where in (
               (f"within {C.RADAR_AROUND_M} m of ground with more", beside),
               ("further off, with water on one pass of another season", ones & ~beside & once),
               ("further off, and never", ones & ~beside & ~once))])

    def row(what: str, many, there):
        return [what, f"{km2(there, box):,.0f}",
                f"{km2(there & (many > C.RAINS_SEASONS // 2), box):,.0f}",
                f"{km2(there & (many == C.RAINS_SEASONS), box):,.0f}"]

    others = [row("as on the map", many, here)]
    for metres in (0, 2 * C.RAINS_SHORE_M):
        others.append(row(f"{metres} m from rivers, lakes and the sea", many,
                          shown(many, enough, shore=metres)))
    for metres in (0, 2 * C.RAINS_HARD_M):
        others.append(row(f"{metres} m from built-up and bare ground", many,
                          shown(many, enough, beside=metres)))
    others.append(row("with the ground that slopes", many, shown(many, enough, level=True)))
    for wet in (1, 3):
        other, seen = add_up(counts, wet)
        others.append(row(f"water on {wet} pass{'es' * (wet > 1)} makes a season", other,
                          shown(other, seen)))
    other, seen = add_up(counts, tides=True)
    others.append(row("with the high tides", other, shown(other, seen)))
    table("Other numbers, one changed at a time", ["", "km²", five, all_], others)

    table("What the map of Landsat says of the same ground",
          ["", "km²", "of it", "of the whole country"],
          [[what, f"{km2(here & where, box):,.0f}", f"{km2(here & where, box) / total:.0%}",
            f"{km2(country & where, box) / land:.0%}"]
           for what, where in (
               ("too few clear views", share < 0), ("never seen wet", share == 0),
               ("seen wet", share > 0),
               ("wet in up to 5% of the clear views", (share > 0) & (share <= 5)),
               (f"wet in 5 to {W.top():g}%", (share > 5) & ~rivers))])

    names = {f["properties"]["pcode"]: f["properties"]["name"]
             for f in json.loads(fields.DISTRICTS.read_text())["features"]}
    rows = []
    for code, name in names.items():
        inside = radar.inside(box, fields.districts([code]))
        rows.append((km2(here & inside, box), name, km2(inside, box)))
    table("By district", ["", "km²", "of the district"],
          [[name, f"{wet:,.1f}", f"{wet / whole:.2%}"] for wet, name, whole in sorted(rows)[::-1]])

    places = rows_of("places-osm.json")
    on = [p for p in places if at(here, box, p["lng"], p["lat"])]
    print(f"\nOf {len(places):,} places that OpenStreetMap has a name for, {len(on)} have their "
          f"point on ground with a value: "
          + (", ".join(sorted(f"{p['name']} ({p['kind']})" for p in on)) or "-"))
    return 0


def at(mask, box: radar.Box, lng: float, lat: float) -> bool:
    """What a mask of the box has at a place. False outside it."""
    row, column = (math.floor(n / radar.STEP) for n in (box.north - lat, lng - box.west))
    return 0 <= row < box.shape[0] and 0 <= column < box.shape[1] and bool(mask[row, column])


if __name__ == "__main__":
    raise SystemExit(main())
