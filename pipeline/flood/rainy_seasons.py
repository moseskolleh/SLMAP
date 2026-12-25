#!/usr/bin/env python3
"""On how many evenings of a rainy season did the radar see water here? Season by season.

    python3 pipeline/flood/rainy_seasons.py --site https://moseskolleh.github.io/SLMAP

flood/water_in_rains.py makes a layer of the map from what this counts. The pictures are
those of radar.py, and so is the rule that finds water in them. Nine seasons of them are 77
GB, which is too much to read whenever the site is built, and a season that is over does not
change. So the counts are kept on the site itself, under /seasons/, a file for each season.
.github/workflows/pages.yml runs this before it makes the layers:

  1. It takes along the counts that the site has. This comes first, and asks nobody but the
     site: a deployment replaces everything, and what is not taken along is gone. So when the
     site has them and does not give them, for a quarter of an hour, this fails, and there is
     no deployment.
  2. It asks the bucket which pictures there are of the newest RAINS_SEASONS seasons that are
     over, and of the older ones that it took along. That is a matter of seconds, and most
     runs end here.
  3. It counts a season that the site does not have, or that was counted from other pictures
     or with other settings. The list of the seasons is written after each one, so a run that
     is cut off has lost no more than the one it was at, and the next goes on from there.

The workflow runs it twice, because the first of these may not fail and the others may. With
--keep it does no more than the first. Without --site it goes on from the counts that are in
the folder.

A season that cannot be counted keeps the count it had, and the run says so in a warning. It
also keeps it when the bucket has fewer pictures of it than there were. An older season than
those nine stays until the nine are complete, and the map is of the nine in a row before them
as long as that takes.

What is counted
---------------
The passes in the evening, from July to November. There are some in the morning too, but only
since 2026, and a year with more of them would find more water.

A place goes by one track, the one that looks at it from nearest to RAINS_BEST_ANGLE. A tenth
of the country is seen from two, and would have twice the passes of the rest. For the same
reason the passes that count lie RAINS_APART_DAYS apart or more.

For each pixel there are four numbers: on how many of these passes the radar saw it, on how
many of them that was water, and the same two without the passes near a new or a full moon.
Those are high tides when they are in the evening, and the sea stands on the land then. It
shows on one of the three tracks only, `Track.tidal`, and `water_and_seen` leaves them out
there.

It is a count, and not a map of anything. Towns, runways and the mines are in it, and so is
all of the ground where the radar cannot see water. water_in_rains.py is about that.

It takes 48 connections and 7 GB of memory. Where this was written a season was done in some
three minutes. GitHub's machine is expected to need twice as long. --angles prints what TRACKS
says of the three tracks, from a season of their pictures.
"""
from __future__ import annotations

import argparse
import datetime as dt
import functools
import hashlib
import json
import math
import os
import random
import re
import sys
import threading
import time
import traceback
import urllib.error
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402
import web  # noqa: E402
from flood import radar  # noqa: E402
from flood.radar import SAW, STEP, Box, Pass  # noqa: E402

#: Where the counts go under public/, and so under the address of the site. Beside the
#: layers and not among them, because site_layers.py empties that folder.
PUBLIC = C.ROOT / "apps" / "web" / "public"
FOLDER = "seasons"
INDEX = "index.json"

#: Written into every file and beside them, for somebody who finds one.
WHAT = ("On how many evenings from July to November the radar saw a place, and on how many of "
        "them the rule found water. This is a count for a program to go on from, and not a map. "
        "0 does not mean dry: the radar misses water under trees, in tall grass, in standing "
        "rice and between houses. Nor is all of the rest water: runways and bare ground are as "
        "smooth.")
#: The four numbers of a pixel, in this order.
BANDS = ("water", "seen", "water, without the high tides", "seen, without the high tides")

#: Pictures read at the same time, which is mostly waiting, and passes that are worked on.
READERS, AT_ONCE = 48, 4
#: Seconds before each time that the site is asked again for its counts, a quarter of an hour
#: together. Nobody else has them.
PATIENCE = (2, 8, 20, 60, 120, 300, 390)
#: Pixels of a side of the squares that are read out of a file. Theirs are as large, or in
#: 2026 a quarter of that.
PART = 1024
#: Pixels of a side of the squares that go by one track, and by one angle: 220 m. Over so
#: much ground the angle changes by a hundredth of a degree.
CELL = 10
#: And of the larger ones, 5.5 km, by which the country is cut out here. It is wider than its
#: border, so that as a rule nothing has to be read again when that is corrected. At 10 degrees
#: north the border runs along the edge of these squares, and a point that goes beyond it by a
#: hair has all nine seasons read again. The layer is cut to the border itself.
LOT = 250


@dataclass(frozen=True)
class Track:
    """A path of the satellite over the ground, and how it looks at the country."""

    number: int
    #: The minute of the day at which it comes by. Some records of 2026 have no number.
    at: int
    #: The angle on level ground, degrees from straight down: a + bx + cy + dxx + exy + fyy,
    #: for a place x degrees east of 12 W and y degrees north of 8.5 N.
    angle: tuple[float, float, float, float, float, float]
    #: A day on which it came by, and none of the others did. The pictures of that day have the
    #: angle of every slope, which is the same whenever it comes.
    day: str
    #: Whether the passes at high tide are left out where a place goes by this one.
    tidal: bool = False


#: The tracks of the evening that see any of the country, west to east. The lower Scarcies,
#: where the tide shows, are on the first. All the numbers are from the pictures: --angles.
TRACKS = (
    Track(60, 19 * 60 + 7, (48.57, 5.633, 1.378, -0.369, -0.025, 0.006), "2024-10-16",
          tidal=True),
    Track(162, 18 * 60 + 59, (36.13, 7.261, 1.590, -0.563, -0.336, -0.135), "2024-10-11"),
    Track(89, 18 * 60 + 51, (22.57, 6.898, 0.656, -0.067, 0.328, -0.155), "2024-10-06"),
)
#: What the file named ANGLE holds where it has none.
NO_ANGLE = 255


def credit(when: object) -> str:
    return f"Contains modified Copernicus Sentinel data {when}, processed by Digital Earth Africa"


def country() -> Box:
    """All that is counted, as a piece of the radar's grid."""
    return Box.of("Sierra Leone", *C.BBOX)


# --- which ground goes by which track -------------------------------------------------


def shape_in(box: Box, side: int) -> tuple[int, int]:
    """How many squares of so many pixels a side there are, down and across."""
    return tuple(math.ceil(n / side) for n in box.shape)


def lots(box: Box):
    """True for the squares of LOT pixels that have any of the country in them."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    return rasterize(fields.outline(), shape_in(box, LOT), all_touched=True, transform=from_origin(
        box.west, box.north, LOT * STEP, LOT * STEP)).astype(bool)


def angles(box: Box):
    """The angle of each of TRACKS on level ground, for each cell of the box."""
    import numpy as np

    rows, columns = shape_in(box, CELL)
    x = (box.west + 12 + (np.arange(columns) + 0.5) * CELL * STEP)[None]
    y = (box.north - 8.5 - (np.arange(rows) + 0.5) * CELL * STEP)[:, None]
    return np.stack([a + b * x + c * y + d * x * x + e * x * y + f * y * y
                     for a, b, c, d, e, f in (track.angle for track in TRACKS)])


def whose(box: Box):
    """Which of TRACKS each cell of the box goes by, as its place in there."""
    import numpy as np

    return np.abs(angles(box) - C.RAINS_BEST_ANGLE).argmin(axis=0)


@dataclass(frozen=True)
class Ground:
    """What goes by one track, and the rectangle of the box that all of that is in."""

    track: Track
    rows: slice
    columns: slice
    #: By cells of that rectangle: which go by it, which are read for it, and how bright the
    #: ground is at the threshold there, as their files have it.
    mine: object
    read: object
    limit: object

    @property
    def shape(self) -> tuple[int, int]:
        return self.rows.stop - self.rows.start, self.columns.stop - self.columns.start

    def read_in(self, box: Box):
        """`read`, for all the cells of the box."""
        import numpy as np

        out = np.zeros(shape_in(box, CELL), bool)
        rows, columns = self.rows.start // CELL, self.columns.start // CELL
        out[rows:rows + self.read.shape[0], columns:columns + self.read.shape[1]] = self.read
        return out


def grounds(box: Box) -> list[Ground]:
    """The country in the box, by tracks."""
    import numpy as np

    rows, columns = shape_in(box, CELL)
    there = spread(lots(box), slice(0, rows), slice(0, columns), LOT // CELL)
    track, angle, out = whose(box), angles(box), []
    for i, one in enumerate(TRACKS):
        mine = there & (track == i)
        if not mine.any():
            continue
        # The rule looks at what lies around a pixel, so the cells beside them are read too.
        near = np.pad(mine, 1)
        near = np.logical_or.reduce([np.roll(near, by, (0, 1)) for by in (
            (r, c) for r in (-1, 0, 1) for c in (-1, 0, 1))])[1:-1, 1:-1]
        r, c = (np.flatnonzero(near.any(axis=a)) for a in (1, 0))
        part = slice(r[0], r[-1] + 1), slice(c[0], c[-1] + 1)
        # Their pictures hold gamma nought. On level ground that is sigma nought, which the
        # threshold is for, divided by the cosine of the angle.
        limit = 10 ** (C.S1_WATER_THRESHOLD_DB / 10) / np.cos(np.radians(angle[i][part]))
        out.append(Ground(one, *(slice(s.start * CELL, min(s.stop * CELL, n))
                                 for s, n in zip(part, box.shape, strict=True)),
                          mine[part], near[part], limit.astype(np.float32)))
    return out


def spread(cells, rows: slice, columns: slice, side: int = CELL):
    """A number for each cell as one for each pixel, for so many rows and columns of them."""
    import numpy as np

    return cells[np.arange(rows.start, rows.stop) // side][
        :, np.arange(columns.start, columns.stop) // side]


# --- which pictures there are ---------------------------------------------------------


def under(box: Box, square: str, side: int):
    """The part of the box that one of their files is of, in squares of so many pixels."""
    return tuple(slice(max(at, 0) // side, max(math.ceil((at + round(1 / STEP)) / side), 0))
                 for at in box.corner(square))


def squares(box: Box) -> list[str]:
    """The squares of their files that have any of the country in them."""
    there = lots(box)
    return [square for square in box.squares() if there[under(box, square, LOT)].any()]


def pictures(store: D.Store, year: int, box: Box) -> dict[str, str]:
    """The pictures of a season by their names, up to the band, and the bucket's marks for
    the two files of each that are read."""
    def of(square: str) -> dict[str, str]:
        held = store.etags(f"{radar.PRODUCT}/{square}/{year}/")
        names = (key.removesuffix("_VV.tif") for key in held if key.endswith("_VV.tif"))
        return {name: f"{held[f'{name}_VV.tif']} {held[f'{name}_MASK.tif']}" for name in names
                if f"{name}_MASK.tif" in held and in_season(int(name.split("/")[3]))}

    with ThreadPoolExecutor(READERS) as pool:
        return {name: mark for some in pool.map(of, squares(box)) for name, mark in some.items()}


def in_season(month: int) -> bool:
    return C.RAINS_MONTHS[0] <= month <= C.RAINS_MONTHS[1]


def square_of(name: str) -> str:
    return name.split("/")[1]


def passes(store: D.Store, found: dict[str, str]) -> list[Pass]:
    """The passes that these pictures are of, by the record beside each."""
    with ThreadPoolExecutor(READERS) as pool:
        records = pool.map(lambda name: radar.record(store, name, found[name]), found)
        return radar.passes(zip(found, records, strict=True),
                            [(track.at, track.number) for track in TRACKS])


def picked(every: list[Pass], track: Track) -> list[Pass]:
    """The passes of a track that are counted, oldest first."""
    out: list[Pass] = []
    for one in every:
        if one.rising and one.track == track.number and (
                not out or (one.day - out[-1].day).days >= C.RAINS_APART_DAYS):
            out.append(one)
    return out


def low_tide(one: Pass) -> bool:
    """Not in the days before a new or a full moon."""
    return radar.moon(one.when) > C.RAINS_TIDE_DAYS


# --- the count ------------------------------------------------------------------------


def look(store: D.Store, one: Pass, box: Box, ground: Ground, readers: ThreadPoolExecutor):
    """What a pass saw of this ground: 1 where a pixel is darker than the threshold, -1 where
    it is not, and 0 where it was not seen."""
    import numpy as np

    out = np.zeros(ground.shape, np.int8)
    by_square: dict[str, list[str]] = {}
    for name, _ in one.pictures:
        by_square.setdefault(square_of(name), []).append(name)

    # Two pictures of a square overlap, and the first that saw a pixel has it. So those go one
    # after the other. Two squares have nothing in common.
    def read(names: list[str]) -> None:
        for name in names:
            radar.patiently(functools.partial(add, store, name, box, ground, out))

    list(readers.map(read, [names for square, names in by_square.items()
                            if ground.read_in(box)[under(box, square, CELL)].any()]))
    return out


def add(store: D.Store, name: str, box: Box, ground: Ground, out) -> None:
    """Put one picture into `out`, where there is nothing yet."""
    import numpy as np
    import rasterio
    from rasterio.windows import Window

    with rasterio.open(radar.address(store, f"{name}_MASK.tif")) as src:
        corner = corner_of(src, name, box)
        saw = src.read(1) == SAW
    if not saw.any():
        return
    # The row of the ground at which the picture begins, and the rows of the picture that are
    # in the ground. And the same across.
    down, across = corner[0] - ground.rows.start, corner[1] - ground.columns.start
    top, bottom = max(0, -down), min(saw.shape[0], out.shape[0] - down)
    left, right = max(0, -across), min(saw.shape[1], out.shape[1] - across)
    if top >= bottom or left >= right:
        return
    with rasterio.open(radar.address(store, f"{name}_VV.tif")) as src:
        if corner_of(src, name, box) != corner or src.shape != saw.shape:
            raise D.DEAfricaError(f"the two files of {name} are not of the same ground")
        for row in range(top // PART * PART, bottom, PART):
            first, last = max(row, top), min(row + PART, bottom)
            here = slice(first + down, last + down), slice(left + across, right + across)
            wanted = (saw[first:last, left:right] & (out[here] == 0)
                      & spread(ground.read, *here))
            columns = np.flatnonzero(wanted.any(axis=0))
            if not columns.size:
                continue
            start = (left + int(columns[0])) // PART * PART
            stop = min((left + int(columns[-1])) // PART * PART + PART, saw.shape[1])
            power = src.read(1, window=Window(start, row, stop - start,
                                              min(PART, saw.shape[0] - row)))
            a, b = max(start, left), min(stop, right)
            power = power[first - row:last - row, a - start:b - start]
            here = here[0], slice(a + across, b + across)
            new = wanted[:, a - left:b - left] & (power > 0)
            out[here][new] = np.where(power < spread(ground.limit, *here), 1, -1)[new]


def corner_of(src, name: str, box: Box) -> tuple[int, int]:
    """The row and the column of the box at which a picture begins."""
    at = ((box.north - src.transform.f) / STEP, (src.transform.c - box.west) / STEP)
    if (abs(src.transform.a - STEP) > 1e-9 or abs(src.transform.e + STEP) > 1e-9
            or max(abs(n - round(n)) for n in at) > 0.01):
        raise D.DEAfricaError(f"{name} is not on the grid of the others: "
                              f"{tuple(src.transform)[:6]}")
    return round(at[0]), round(at[1])


def count(store: D.Store, every: list[Pass], box: Box) -> list[tuple[Ground, object]]:
    """The four numbers, for the ground of each track by itself."""
    with ThreadPoolExecutor(READERS) as readers:
        return [(ground, of_track(store, every, box, ground, readers))
                for ground in grounds(box)]


def of_track(store: D.Store, every: list[Pass], box: Box, ground: Ground,
             readers: ThreadPoolExecutor):
    import numpy as np

    out = np.zeros((len(BANDS), *ground.shape), np.uint8)
    alone = threading.Lock()

    def add_up(one: Pass) -> None:
        what = look(store, one, box, ground, readers)
        # One at a time: it has threads of its own, and takes the most memory.
        with alone:
            water, seen = radar.is_water(what, box), what != 0
            out[0] += water
            out[1] += seen
            if low_tide(one):
                out[2] += water
                out[3] += seen

    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(add_up, picked(every, ground.track)))
    return out


def rows_of(counted: list[tuple[Ground, object]], box: Box, rows: slice):
    """The four numbers for some rows of the box, each place by its own track."""
    import numpy as np

    out = np.zeros((len(BANDS), rows.stop - rows.start, box.shape[1]), np.uint8)
    for ground, total in counted:
        first, last = max(rows.start, ground.rows.start), min(rows.stop, ground.rows.stop)
        if first < last:
            here = slice(first - ground.rows.start, last - ground.rows.start)
            mine = spread(ground.mine, here, slice(0, ground.shape[1]))
            out[:, first - rows.start:last - rows.start, ground.columns] += total[:, here] * mine
    return out


def too_seldom(short) -> str:
    return (f"{short:.0%} of the country was seen on fewer than {C.RAINS_MIN_PASSES} passes that "
            f"count, and {C.RAINS_MAX_UNSEEN:.0%} may be")


def check_passes(every: list[Pass], box: Box) -> None:
    """Before anything is read: whether there are enough of them."""
    ground = {one.track.number: int(one.mine.sum()) for one in grounds(box)}
    many = {one: sum(low_tide(p) or not one.tidal for p in picked(every, one)) for one in TRACKS}
    short = sum(ground.get(one.number, 0) for one, n in many.items() if n < C.RAINS_MIN_PASSES)
    if short > C.RAINS_MAX_UNSEEN * sum(ground.values()):
        said = ", ".join(f"track {one.number} has {n}" for one, n in many.items())
        raise D.DEAfricaError(f"{too_seldom(short / sum(ground.values()))}: {said}")


def check_count(counted: list[tuple[Ground, object]], box: Box) -> None:
    """After it: whether they saw the country. The middle pixel of a cell stands for it."""
    import numpy as np
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    inside = rasterize(fields.outline(), shape_in(box, CELL), transform=from_origin(
        box.west, box.north, CELL * STEP, CELL * STEP)).astype(bool)
    middle = slice(CELL // 2, None, CELL)
    short = whole = 0
    for ground, total in counted:
        seen = total[3 if ground.track.tidal else 1][middle, middle]
        rows, columns = seen.shape
        top, left = ground.rows.start // CELL, ground.columns.start // CELL
        mine = ground.mine[:rows, :columns] & inside[top:top + rows, left:left + columns]
        whole += np.count_nonzero(mine)
        short += np.count_nonzero(mine & (seen < C.RAINS_MIN_PASSES))
    if short > C.RAINS_MAX_UNSEEN * whole:
        raise D.DEAfricaError(too_seldom(short / whole))


# --- the files ------------------------------------------------------------------------


def settings() -> dict:
    """Everything that decides what is counted from the same pictures, but for the ground."""
    return {
        "version": C.RAINS_COUNT_VERSION,
        "months": list(C.RAINS_MONTHS),
        "apart_days": C.RAINS_APART_DAYS,
        "tide_days": C.RAINS_TIDE_DAYS,
        "best_angle": C.RAINS_BEST_ANGLE,
        "threshold_db": C.S1_WATER_THRESHOLD_DB,
        "around_m": C.RADAR_AROUND_M,
        "tracks": [[one.number, one.at, list(one.angle), one.tidal] for one in TRACKS],
        "bbox": list(C.BBOX),
    }


def digest(of) -> str:
    return hashlib.sha256(json.dumps(of, sort_keys=True).encode()).hexdigest()[:16]


def way() -> str:
    """Names how the pictures are counted, and over which ground."""
    return digest([settings(), lots(country()).astype(int).tolist()])


def recipe(found: dict[str, str]) -> str:
    """Names all that the count of a season comes from."""
    return digest([way(), found])


def write(path: Path, counted, box: Box, year: int) -> None:
    import rasterio
    from rasterio.windows import Window

    path.parent.mkdir(parents=True, exist_ok=True)
    height, width = box.shape
    part = path.with_name(path.name + ".part")
    with rasterio.open(part, "w", driver="GTiff", width=width, height=height, count=len(BANDS),
                       dtype="uint8", crs=f"EPSG:{C.EPSG}", transform=box.transform, tiled=True,
                       blockxsize=512, blockysize=512, interleave="band", compress="deflate",
                       zlevel=9, num_threads="all_cpus") as dst:
        for i, name in enumerate(BANDS, 1):
            dst.set_band_description(i, name)
        dst.update_tags(what=WHAT, season=str(year), credit=credit(year),
                        licence=C.DATA_LICENCE, repository=C.REPO_URL)
        for row in range(0, height, 512):
            rows = slice(row, min(row + 512, height))
            dst.write(rows_of(counted, box, rows),
                      window=Window(0, row, width, rows.stop - rows.start))
    part.replace(path)


def water_and_seen(path: Path, rows: slice, *, tides: bool = False):
    """(on how many passes it was water, on how many it was seen) of some rows of the country,
    as they count for the map: without the high tides where a place goes by a tidal track.
    With `tides`, they are in everywhere."""
    import numpy as np
    import rasterio
    from rasterio.windows import Window

    whole = country()
    with rasterio.open(path) as src:
        if (src.shape != whole.shape or src.descriptions != BANDS
                or not src.transform.almost_equals(whole.transform)):
            raise D.DEAfricaError(f"{path.name} is not a count of the country: {src.shape}, "
                                  f"{src.descriptions}")
        water, seen, low_water, low_seen = src.read(
            window=Window(0, rows.start, src.width, rows.stop - rows.start))
    if tides:
        return water, seen
    tidal = np.array([track.tidal for track in TRACKS])[whose(whole)]
    tidal = spread(tidal, rows, slice(0, whole.shape[1]))
    return np.where(tidal, low_water, water), np.where(tidal, low_seen, seen)


# --- the seasons ----------------------------------------------------------------------


def over(year: int) -> dt.date:
    """The day from which a season is taken for complete."""
    return (fields.ended(f"{year}-{C.RAINS_MONTHS[1]:02d}")
            + dt.timedelta(days=C.RAINS_LATE_DAYS))


def wanted(today: dt.date) -> list[int]:
    """The newest seasons that are over, as many as the map adds up."""
    last = today.year if today >= over(today.year) else today.year - 1
    return list(range(last - C.RAINS_SEASONS + 1, last + 1))


def newest(years) -> list[int]:
    """The newest of these that make as many in a row as the map adds up, or none."""
    years = set(years)
    for last in sorted(years, reverse=True):
        row = list(range(last - C.RAINS_SEASONS + 1, last + 1))
        if years.issuperset(row):
            return row
    return []


def index_in(folder: Path) -> dict[int, dict]:
    """The seasons that are in a folder."""
    path = folder / INDEX
    if not path.exists():
        return {}
    return {int(year): entry for year, entry in json.loads(path.read_text())["seasons"].items()}


def put(folder: Path, seasons: dict[int, dict]) -> None:
    years = sorted(seasons)
    text = json.dumps({"what": WHAT, "credit": credit(", ".join(map(str, years))),
                       "seasons": {str(y): seasons[y] for y in years}}, indent=2)
    part = folder / f"{INDEX}.part"
    part.write_text(text + "\n")
    part.replace(folder / INDEX)


def tell(message: str, how: str = "warning") -> None:
    """In the log, and on the page of the run. `how`: as a notice, a warning or an error."""
    text = " ".join(message.split())
    if os.getenv("GITHUB_ACTIONS"):
        print(f"::{how} title=The rainy seasons::{text}")
    else:
        print(f"! {text}", file=sys.stderr)


def whole(folder: Path) -> dict[int, dict]:
    """The seasons in a folder whose files are there, and are those of the list."""
    return {year: entry for year, entry in index_in(folder).items()
            if (folder / entry["file"]).exists()
            and web.digest(folder / entry["file"]) == entry["sha256"]}


def from_site(get, site: str, name: str):
    """What `get` makes of the address of one of the site's files. GitHub's cache can have a list
    that is ten minutes old, and a 404 that is an hour old, both from before the last deployment.
    It goes by the spelling of the address, so each run asks in one of its own, with some of the
    letters as %6C and the like. To the site that is the same address. Should it ever say no to
    that one, the usual one is asked as well."""
    path = f"{FOLDER}/{name}"
    spelt = "".join(f"%{ord(c):02X}" if c.isalpha() and random.random() < 0.5 else c for c in path)
    try:
        return get(f"{site}/{spelt}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    return get(f"{site}/{path}")


def check_line(year: int, entry: dict) -> None:
    """Whether a line of the site's list says all that is asked of it later on."""
    if not re.fullmatch(rf"{year}-[0-9a-f]{{16}}\.tif", entry["file"]):
        raise ValueError(f"{entry['file']!r} is not the name of a count of {year}")
    if lacks := {"recipe", "way", "sha256", "pictures"} - entry.keys():
        raise ValueError(f"the list does not say its {' and '.join(sorted(lacks))}")
    dt.datetime.fromisoformat(entry["counted"])


def take_along(site: str, folder: Path) -> None:
    """Puts the counts that the site has into the folder. One that is there already stays if it
    was made later. When the site has counts and does not give them, that is an OSError. A count
    that is not there, or is not what the list says, is lost, and has to be made again."""
    folder.mkdir(parents=True, exist_ok=True)
    mine, live = whole(folder), {}
    try:
        listed = from_site(lambda url: web.get(url, PATIENCE), site, INDEX)
        live = {int(year): entry for year, entry in json.loads(listed)["seasons"].items()}
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        tell("The site has no counts of the rainy seasons. To count all of them takes about an "
             "hour.", "notice")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        tell(f"The site's list of its counts is broken, so all of them have to be made again. "
             f"{type(e).__name__}: {e}")

    def one(year: int) -> tuple[int, dict] | None:
        try:
            entry = live[year]
            check_line(year, entry)
            if year in mine and mine[year]["counted"] >= entry["counted"]:
                return year, mine[year]
            from_site(lambda url: web.download(url, folder / entry["file"], entry["sha256"],
                                               PATIENCE), site, entry["file"])
            return year, entry
        except (web.WrongFile, urllib.error.HTTPError, KeyError, TypeError, ValueError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code != 404:
                raise
            tell(f"The site's count of {year} is lost, and has to be made again. "
                 f"{type(e).__name__}: {e}")
            return None

    with ThreadPoolExecutor(READERS) as pool:
        taken = dict(got for got in pool.map(one, live) if got)
    put(folder, {**mine, **taken})
    print(f"taken along from the site: {', '.join(map(str, sorted(taken))) or 'nothing'}")


def season(store: D.Store, year: int, found: dict[str, str], had: dict | None, folder: Path,
           box: Box) -> dict:
    """The line about a season in the list, once its file is in the folder: `had`, if nothing
    has changed, or that of a new count of these pictures."""
    named = recipe(found)
    if had and had["recipe"] == named:
        return had
    started = time.monotonic()
    every = passes(store, found)
    used = {one: picked(every, one) for one in TRACKS}
    # Of those that are counted only. More pictures of the morning do not make up for one of
    # the evening.
    by = Counter(square_of(name) for some in used.values() for one in some
                 for name, _ in one.pictures)
    fewer = [s for s, n in had["pictures"].items() if by[s] < n] if had else []
    if fewer and had["way"] == way():
        tell(f"The bucket has fewer pictures of the rains of {year} than when they were counted, "
             f"in {', '.join(fewer)}. That count stays.")
        return had
    check_passes(every, box)
    counted = count(store, every, box)
    check_count(counted, box)
    path = folder / f"{year}-{named}.tif"
    write(path, counted, box, year)
    print(f"{year}: " + ", ".join(
        f"{len(some)} passes of track {one.number}, {sum(map(low_tide, some))} of them not at "
        f"high tide" for one, some in used.items())
        + f"; {path.stat().st_size / 1e6:.1f} MB, {time.monotonic() - started:.0f} s", flush=True)
    return {
        "recipe": named,
        "way": way(),
        "file": path.name,
        "sha256": web.digest(path),
        "bytes": path.stat().st_size,
        "passes": {str(one.number): len(some) for one, some in used.items()},
        "pictures": dict(sorted(by.items())),
        "counted": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }


def run(store: D.Store, folder: Path, today: dt.date) -> None:
    """Counts what is missing in the folder of what the map needs, as far as it can be had."""
    folder.mkdir(parents=True, exist_ok=True)
    seasons, box = whole(folder), country()
    try:
        # All of them first. A bucket that does not answer costs a few minutes then, and not
        # as many for each season. The older ones are here for the day a setting changes: the
        # map stays with them for years when a newer one cannot be counted.
        found = {year: pictures(store, year, box)
                 for year in sorted({*wanted(today), *seasons}, reverse=True)}
    except Exception as e:
        traceback.print_exc()
        tell(f"The bucket could not be asked for its pictures, so "
             f"{'the counts stay as they are' if seasons else 'nothing is counted'}. "
             f"{type(e).__name__}: {e}")
        found = {}
    for year, some in found.items():
        try:
            seasons[year] = season(store, year, some, seasons.get(year), folder, box)
        except Exception as e:
            # The others can still be counted, and the site can go out as it is.
            traceback.print_exc()
            tell(f"The rains of {year} could not be counted"
                 f"{', so the count from before stays' if year in seasons else ''}. "
                 f"{type(e).__name__}: {e}")
        put(folder, seasons)
    row = newest(seasons)
    if row:
        seasons = {year: entry for year, entry in seasons.items() if year >= row[0]}
    put(folder, seasons)
    named = {entry["file"] for entry in seasons.values()} | {INDEX}
    for path in folder.iterdir():
        if path.name not in named:
            path.unlink()
    print(f"the site goes out with the counts of {', '.join(map(str, sorted(seasons))) or 'none'}"
          + ("" if row else f", and the map needs {C.RAINS_SEASONS} in a row"))


# --- which ground slopes --------------------------------------------------------------


def angle_files(store: D.Store, box: Box) -> list[dict[str, str]]:
    """For each of TRACKS, the files with the angles that it looked at the ground from on
    `Track.day`, and the bucket's mark for each."""
    def of(track: Track, square: str) -> dict[str, str]:
        held = store.etags(f"{radar.PRODUCT}/{square}/{track.day.replace('-', '/')}/")
        return {key: mark for key, mark in held.items() if key.endswith("_ANGLE.tif")}

    with ThreadPoolExecutor(READERS) as pool:
        return [{key: mark for some in pool.map(functools.partial(of, track), squares(box))
                 for key, mark in some.items()} for track in TRACKS]


def slopes(store: D.Store, files: list[dict[str, str]], box: Box, work: Path):
    """1 where the ground is turned by RAINS_SLOPE_DEG or more from level, for the track that it
    goes by, -1 where it is not, and 0 where the files do not say."""
    import numpy as np
    import rasterio

    out, by, level = np.zeros(box.shape, np.int8), whose(box), angles(box)
    with ThreadPoolExecutor(D.READERS) as pool:
        paths = list(pool.map(lambda key: store.fetch(key, work), sum(map(sorted, files), [])))
    tracks = [i for i, some in enumerate(files) for _ in some]
    for i, path in zip(tracks, paths, strict=True):
        with rasterio.open(path) as src:
            row, column = corner_of(src, path.name, box)
            angle = src.read(1)
        # The part of the picture that is in the box, and where that is.
        top, left = max(row, 0), max(column, 0)
        angle = angle[top - row:, left - column:]
        here = out[top:top + angle.shape[0], left:left + angle.shape[1]]
        angle = angle[:here.shape[0], :here.shape[1]]
        rows, columns = slice(top, top + here.shape[0]), slice(left, left + here.shape[1])
        new = (here == 0) & (angle != NO_ANGLE) & (spread(by, rows, columns) == i)
        turned = np.abs(angle - spread(level[i], rows, columns)) >= C.RAINS_SLOPE_DEG
        here[new] = np.where(turned, 1, -1)[new]
    # The middle pixel of a cell stands for it.
    middle = slice(CELL // 2, None, CELL)
    rows, columns = out[middle, middle].shape
    there = spread(lots(box), slice(0, rows), slice(0, columns), LOT // CELL)
    short = np.mean(out[middle, middle][there] == 0)
    if short > C.RAINS_MAX_UNSEEN:
        raise D.DEAfricaError(f"for {short:.0%} of the country the pictures of "
                              f"{', '.join(one.day for one in TRACKS)} have no angle, and "
                              f"{C.RAINS_MAX_UNSEEN:.0%} may have none")
    return out


# --- what TRACKS says -----------------------------------------------------------------


def fit(x, y, angle):
    """The six numbers of the smooth surface through these angles, x and y as in Track. The
    files have the angle of each slope, so what lies far from the surface is left out."""
    import numpy as np

    terms = np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], axis=-1)
    near = np.ones(angle.shape, bool)
    for _ in range(12):
        found, *_ = np.linalg.lstsq(terms[near], angle[near], rcond=None)
        off = np.abs(angle - terms @ found)
        near = off < 3 * max(1.48 * float(np.median(off[near])), 0.05)
    return found


def show_angles(store: D.Store, year: int, box: Box) -> None:
    """TRACKS once more, from one pass of each in September."""
    import numpy as np
    import rasterio

    found = pictures(store, year, box)
    every = [one for one in passes(store, found) if one.rising and one.day.month == 9]
    side, thin = 25, 10
    for number in sorted({one.track for one in every}):
        mine = [one for one in every if one.track == number]

        def corner(name: str):
            """A mean for every 0.05 degrees, where all of that was seen."""
            def read():
                with rasterio.open(radar.address(store, f"{name}_ANGLE.tif")) as src:
                    shape = tuple(n // thin for n in src.shape)
                    return src.read(1, out_shape=shape), src.transform

            angle, transform = radar.patiently(read)
            rows, columns = (n // side for n in angle.shape)
            part = angle[:rows * side, :columns * side].reshape(rows, side, columns, side)
            whole = (part != NO_ANGLE).all(axis=(1, 3))
            r, c = np.nonzero(whole)
            step = STEP * thin * side
            return np.stack([transform.c + (c + 0.5) * step + 12,
                             transform.f - (r + 0.5) * step - 8.5,
                             np.clip(part, 20, 60).mean(axis=(1, 3))[whole]])

        with ThreadPoolExecutor(D.READERS) as pool:
            x, y, angle = np.concatenate(
                list(pool.map(corner, [name for name, _ in mine[0].pictures])), axis=1)
        if angle.size < 100:
            print(f"track {number}: sees none of these squares, or a corner")
            continue
        at = sorted(radar.minute({"when": one.when}) for one in mine)
        print(f"track {number}: at {at[0] // 60}:{at[0] % 60:02d} to {at[-1] // 60}:"
              f"{at[-1] % 60:02d}, " + ", ".join(f"{n:.3f}" for n in fit(x, y, angle)))


def main(argv: list[str] | None = None, today: dt.date | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--site", help="the address of the site, without a slash, to take along the "
                                  "counts that it has")
    p.add_argument("--keep", action="store_true",
                   help="count nothing, only take along what the site has")
    p.add_argument("--public", type=Path, default=PUBLIC)
    p.add_argument("--angles", type=int, metavar="YEAR",
                   help="only print the angles of the tracks, from the pictures of a year")
    a = p.parse_args(argv)
    # GDAL keeps what it has read of a file, up to a twentieth of the memory. Nothing here is
    # read twice.
    os.environ.setdefault("GDAL_CACHEMAX", "128")
    store = D.Store(radar.BUCKET)
    if a.angles:
        show_angles(store, a.angles, country())
        return 0
    if a.keep or a.site is not None:
        if not (a.site or "").startswith(("https://", "http://")):
            p.error(f"--site has to be a full address, not {a.site!r}")
        try:
            take_along(a.site.rstrip("/"), a.public / FOLDER)
        except OSError as e:
            tell(f"The site does not give its counts of the rainy seasons. Nobody else has them, "
                 f"and to publish without them would delete them. So this stops here, and the site "
                 f"stays as it is. Run it again when the site answers. {type(e).__name__}: {e}",
                 "error")
            return 1
    if not a.keep:
        run(store, a.public / FOLDER, today or dt.datetime.now(dt.UTC).date())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
