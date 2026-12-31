#!/usr/bin/env python3
"""What the water record shows at four places in Freetown that flood. ROADMAP 3.7.

    python3 pipeline/flood/check_places.py
    python3 pipeline/flood/check_places.py --figures docs/flood-check
    python3 pipeline/flood/check_places.py --flood 2024-08-24

flood/water_seen.py makes a map of how often Landsat has seen water since 2015.
Before that map is shown to anybody, this asks what it says about Kroo Bay,
Susan's Bay, Culvert and Lumley, which are known to flood, and about a few
places elsewhere for comparison. It prints tables and decides nothing.
docs/flood-check.md is written from them.

  places     the layer around each place: how much was seen, how much was wet
  drawn      how that changes on the map, whose pixels are means of these
  years      the same, year by year
  since 1984 the same, over everything Landsat has
  months     how many clear views each month of the year has had
  scenes     the single pictures: how they are read, a check of that reading
             against Digital Earth Africa's own yearly counts, how many of them
             saw the places in the rains, where the wettest ground is and when
             it is wet, what they saw after each flood that was reported, and
             whether the ground was really to be seen when the record says so
  towns      what the pictures had of six other towns after floods that were reported
             there, and what was seen of the ground that the layer leaves blank as a town
  country    where in the country the layer does show water coming and going

The sums and the rules are the layer's own, but the tables count the source's
pixels, as they are before water_seen.py lays them on the map's grid. There a
pixel is the mean of up to four of them, so the map shows less ground at exactly
zero than the tables do. The table "drawn" says by how much.

The first run downloads about 1.5 GB into pipeline/work and then reads some
three thousand pictures, a corner of each, which takes about half an hour.
After that it is about seven minutes. It needs 3 GB of memory. --figures needs
matplotlib, which the pipeline itself does not: pip install matplotlib.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import textwrap
import urllib.parse
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import cache, lru_cache
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402
import towns  # noqa: E402
import web  # noqa: E402
from flood import water_seen as F  # noqa: E402

WORK = C.WORK / "flood-check"

ALL_TIME = D.Product("wofs_ls_summary_alltime")
MONTHLY = D.Product("ndvi_climatology_ls")
MONTHLY_PERIOD = "1984--P37Y"
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

#: Metres around a place, and around the ones in the country, where the water
#: is beside the town and not in it.
RADII = (250, 500)
WIDE = 3000
#: Metres from permanent water within which wet ground may be a moving shore.
SHORE = 100

#: Wet in this share of the clear views or more, percent. Away from all water,
#: 999 pixels in 1,000 stay well below it: see show_country().
WET = 5
#: And up to here it is no more than what mistakes amount to there.
MISTAKES = 2

# --- the places ----------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    id: str
    name: str
    lng: float
    lat: float
    #: Why it was chosen; for one in SECOND, who has the place there.
    why: str = ""
    #: For one in SECOND: the id of the place that it belongs to.
    of: str = ""


#: The four that docs/methods/flood-frequency.md names, by their id in
#: data/places-freetown.json.
FREETOWN = ("kroo-bay", "susans-bay", "culvert", "lumley")

#: Where our map had Culvert when all this was measured: entered by hand, 3 km from
#: where it is. Since 25 December 2026 it has the position of the paper below. The
#: checks keep measuring at both, or their figures could not be had again.
CULVERT_THEN = (-13.190, 8.463)

#: Our map can have a place where others do not. Its Culvert was entered by
#: hand, and its Lumley is a point somewhere in the census section of that name.
#: The answer should not hang on that, so these are measured as well.
SECOND = (
    Place("culvert-paper", "Culvert (paper)", -13.2061, 8.4859,
          "a paper of 2025", "culvert"),  # doi.org/10.4102/jamba.v17i1.1904
    Place("lumley-osm", "Lumley (OpenStreetMap)", -13.27140, 8.45599,
          "OpenStreetMap", "lumley"),
    # The one spot near Lumley that the reports of 26 August 2017 name. Its
    # position is OpenStreetMap's, way 28392679.
    Place("lumley-bridge", "Wallace Johnson Bridge", -13.27281, 8.45243, of="lumley"),
    # The neighbourhood next to Lumley, for the flood of 3 August 2026. This is
    # our own point for it, in the middle of its census section.
    Place("juba", "Juba", -13.2661, 8.4451, of="lumley"),
)

#: The floods that docs/flood-check.md lists, with a source for each, by the
#: spot that the report is about. They are the ones we found, and not all there
#: were.
REPORTED = {
    "kroo-bay": ("2015-09-16", "2017-08-26", "2019-08-02", "2022-08-14", "2022-08-28",
                 "2025-07-31"),
    "susans-bay": ("2022-08-28", "2026-05-23"),
    "culvert": ("2015-09-16", "2017-08-14", "2022-08-14", "2022-08-28"),
    "lumley": ("2015-09-16", "2017-08-14"),
    "lumley-bridge": ("2017-08-26",),
    "juba": ("2026-08-03",),
}


@dataclass(frozen=True)
class Town:
    """Another town with floods that have a day."""

    #: Its id in data/places-osm.json.
    osm: str
    #: Metres around its middle to look.
    reach: int
    #: The tracks of Landsat's pictures that it is on. A second name for the same passes
    #: is left out.
    landsat: tuple[str, ...]
    floods: tuple[str, ...]
    #: Those whose report does not say on which day it flooded. This is the day of the report.
    posted: tuple[str, ...] = ()


#: The towns outside Freetown for which we found a flood with a day, since 2018.
#: docs/flood-check.md has a source for each.
TOWNS = (
    # Makeni
    Town("n11541295208", 4000, ("201/054",), ("2022-06-28", "2024-08-13", "2026-08-14",
                                           "2026-09-01")),
    # Waterloo
    Town("n2132436578", 3000, ("202/054",), ("2022-08-17", "2023-07-29", "2024-07-17",
                                          "2026-06-23"), posted=("2022-08-17",)),
    # Regent
    Town("n384359233", 1000, ("202/054",), ("2022-08-28", "2023-07-14", "2024-07-01",
                                         "2025-07-31")),
    # Bo
    Town("n314001434", 4000, ("201/055",), ("2023-10-06",)),
    # Kailahun
    Town("n1871061345", 3000, ("200/054",), ("2023-09-27", "2024-08-14")),
    # Koidu
    Town("n314007819", 3000, ("201/054", "200/054"), ("2024-10-01",)),
)
#: Bo, Kenema and Makeni, whose middles are looked at on their own.
MIDDLES = ("n314001434", "n314005602", "n11541295208")
#: Days after a flood in which a picture might still show it.
SOON = 4

#: Places where water is known to stand, by their id in data/places-osm.json.
ELSEWHERE = {
    "n2005877089": "rice swamps on the Great Scarcies, wetted by the tide",
    "n2271599307": "rice swamps at the mouth of the Scarcies, wetted by the tide",
    "n2036065518": "the plain of the lower Sewa, under water after the rains",
    "n2036065483": "the plain of the lower Waanje, under water after the rains",
    "n3060620744": "inland grassland by the Mabole, in the belt of the bolilands",
    "n2022621294": "on the shore of a lake, for permanent water",
}


def rows_of(file: str) -> list[dict]:
    doc = json.loads((C.DATA / file).read_text())
    return [dict(zip(doc["columns"], row, strict=False)) for row in doc["places"]]


@cache
def from_osm() -> dict[str, Place]:
    """Every place of OpenStreetMap's that the project has, by its id there."""
    return {p["osm"]: Place(p["osm"], p["name"], p["lng"], p["lat"])
            for p in rows_of("places-osm.json")}


def places() -> tuple[list[Place], list[Place]]:
    """The four in Freetown, and the ones to compare them with."""
    town = {p["id"]: p for p in rows_of("places-freetown.json")}
    town["culvert"].update(zip(("lng", "lat"), CULVERT_THEN, strict=True))
    return ([Place(i, town[i]["name"], town[i]["lng"], town[i]["lat"]) for i in FREETOWN],
            [replace(from_osm()[i], why=why) for i, why in ELSEWHERE.items()])


def offset(here: Place, there: Place) -> tuple[float, float]:
    """How far east and how far north of `here` the other is, metres."""
    return ((there.lng - here.lng) * 111_320 * math.cos(math.radians(here.lat)),
            (there.lat - here.lat) * 111_132)


def way(here: Place, there: Place) -> str:
    """`3 km to the north-west`"""
    east, north = offset(here, there)
    metres = math.hypot(east, north)
    far = f"{metres / 1000:.0f} km" if metres >= 1000 else f"{round(metres, -2):.0f} m"
    names = ("north", "north-east", "east", "south-east", "south", "south-west", "west",
             "north-west")
    return f"{far} to the {names[round(math.degrees(math.atan2(east, north)) / 45) % 8]}"


# --- what is near what -----------------------------------------------------------


def within(mask, metres: float, wide: float, tall: float, piece: int = 1600):
    """True for each pixel no further than `metres` from one that is True in
    `mask`, from centre to centre. Pixels are `wide` by `tall` metres. Nothing
    is near a mask that is empty.

    A disc is a pile of rows, each as wide as the circle is at its height. So
    for every row that the circle reaches, the mask is widened by that much to
    both sides, and moved up and down by that many rows. Whether anything is
    True in a stretch of a row can be told from the running count at its two
    ends. This is done a piece at a time, each with the margin that it needs
    from its neighbours, because the whole country is 200 million pixels."""
    import numpy as np

    sides = D.circle(metres, wide, tall)
    side, reach = sides[0], len(sides) - 1
    near = np.zeros(mask.shape, bool)

    def fill(corner):
        top, left = (max(0, at - margin) for at, margin in zip(corner, (reach, side), strict=True))
        part = mask[top:corner[0] + piece + reach, left:corner[1] + piece + side]
        if not part.any():
            return
        rows, columns = part.shape
        count = np.zeros((rows, columns + 2 * side + 1), np.int32)
        np.cumsum(part, axis=1, out=count[:, side + 1:side + 1 + columns])
        count[:, side + 1 + columns:] = count[:, [side + columns]]
        out = np.zeros(part.shape, bool)
        for down, s in enumerate(sides[:rows]):
            wider = (count[:, side + s + 1:side + s + 1 + columns]
                     != count[:, side - s:side - s + columns])
            out[down:] |= wider[:rows - down]
            out[:rows - down] |= wider[down:]
        here = near[corner[0]:corner[0] + piece, corner[1]:corner[1] + piece]
        here[:] = out[corner[0] - top:, corner[1] - left:][:here.shape[0], :here.shape[1]]

    corners = [(r, c) for r in range(0, mask.shape[0], piece)
               for c in range(0, mask.shape[1], piece)]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fill, corners))
    return near


def largest_body(mask):
    """The largest patch of True pixels that touch, corners included."""
    import numpy as np

    rows, columns = mask.shape
    # Each row as runs of True. With one place more than there are pixels in a
    # row, a run that ends at the edge does not go on in the next row.
    stride = columns + 1
    step = np.zeros((rows, stride), bool)
    step[:, 0], step[:, -1] = mask[:, 0], mask[:, -1]
    step[:, 1:-1] = mask[:, 1:] != mask[:, :-1]
    at = np.flatnonzero(step)
    del step
    start, end = at[::2], at[1::2]
    if not start.size:
        return np.zeros(mask.shape, bool)
    # The runs in the row below that each one touches lie side by side.
    first = np.searchsorted(end, start + stride)
    n = np.maximum(np.searchsorted(start, end + stride, side="right") - first, 0)
    above = np.repeat(np.arange(start.size), n)
    below = np.arange(n.sum()) + np.repeat(first - np.cumsum(n) + n, n)
    # Every run takes the lowest number among those it is joined to, until
    # nothing changes.
    body = np.arange(start.size)
    while (body[above] != body[below]).any():
        a, b = body[above], body[below]
        np.minimum.at(body, np.maximum(a, b), np.minimum(a, b))
        while (body[body] != body).any():
            body = body[body]
    size = np.bincount(body, weights=end - start)
    kept = body == size.argmax()
    step = np.zeros(rows * stride, np.int8)
    step[start[kept]] = 1
    step[end[kept]] = -1
    return np.cumsum(step, dtype=np.int8, out=step).reshape(rows, stride)[:, :-1].astype(bool)


# --- what is kept on disk ----------------------------------------------------------


def keep(path: Path, write) -> None:
    """Write a file under another name first: a run that breaks off then leaves
    nothing that the next one would take for whole."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    try:
        with part.open("wb") as f:
            write(f)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


@cache
def folder(store, product: D.Product, period: str) -> Path:
    """Where the files of a product are kept. Digital Earth Africa can make a
    period again under the same name, so the folder is named for when it was
    made, and an old copy is not taken for the new one."""
    made = store.processed(product, D.tiles_over(C.FREETOWN_BBOX)[0], period)
    return WORK / product.name / f"{period}-made-{re.sub(r'[^0-9]', '', made)}"


@lru_cache(maxsize=2)
def tile_sums(store, tile: D.Tile, years: tuple[str, ...]):
    """(views in which it was water, clear views), as the layer adds them."""
    files = [(F.ANNUAL.key(tile, y, band), folder(store, F.ANNUAL, y))
             for y in years for band in ("count_wet", "count_clear")]
    with ThreadPoolExecutor(D.READERS) as pool:
        list(pool.map(lambda f: store.fetch(*f), files))
    wet, clear = F.sums(store, tile, [years[0]], folder(store, F.ANNUAL, years[0]))
    for year in years[1:]:
        w, c = F.sums(store, tile, [year], folder(store, F.ANNUAL, year))
        wet += w
        clear += c
    return wet, clear


class Around:
    """The pixels of the grid around a place, out to `reach` metres."""

    def __init__(self, place: Place, reach: float):
        import numpy as np
        from rasterio.warp import transform

        self.place, self.reach = place, reach
        self.wide, self.tall = D.ground_size(place.lat)
        d = 1.5 * reach / 111_000
        self.tiles = D.tiles_over((place.lng - d, place.lat - d, place.lng + d, place.lat + d))
        self.frame = D.Frame.of(self.tiles)
        [x], [y] = transform("EPSG:4326", D.CRS, [place.lng], [place.lat])
        column, row = ~self.frame.transform * (x, y)
        h, w = math.ceil(reach / self.tall) + 1, math.ceil(reach / self.wide) + 1
        self.rows = slice(int(row) - h, int(row) + h + 1)
        self.columns = slice(int(column) - w, int(column) + w + 1)
        r, c = np.mgrid[self.rows, self.columns]
        #: East and south of the place, metres on the ground.
        self.east = (c + 0.5 - column) * self.wide
        self.south = (r + 0.5 - row) * self.tall
        self.away = np.hypot(self.east, self.south)
        self.land = D.land(self.frame)[self.rows, self.columns]

    @property
    def transform(self):
        from rasterio import Affine

        return self.frame.transform * Affine.translation(self.columns.start, self.rows.start)

    def cut(self, array):
        return array[self.rows, self.columns]

    def read(self, store, product, period, band, fill=F.EMPTY):
        return self.cut(D.mosaic(store, product, period, band, self.tiles, self.frame, fill=fill,
                                 dtype="int16", work=folder(store, product, period)))

    def counts(self, store, years):
        """(views in which it was water, clear views), as the layer adds them."""
        import numpy as np

        wet, clear = (np.zeros(self.frame.shape, np.int32) for _ in range(2))
        for tile in self.tiles:
            wet[self.frame.place(tile)], clear[self.frame.place(tile)] = tile_sums(
                store, tile, tuple(years))
        return self.cut(wet), self.cut(clear)

    def ashore(self, permanent):
        """Further from permanent water than its edge is likely to move."""
        return ~within(permanent, SHORE, self.wide, self.tall)


def table(title: str, head: list[str], rows: list[list]) -> None:
    print(f"\n### {title}\n")
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for row in rows:
        print("| " + " | ".join(str(x) for x in row) + " |")


# --- the layer at the places -----------------------------------------------------


def describe(near: Around, radius: float, wet, clear) -> list:
    """One line on the land within `radius`: how often it was seen, how much of
    it was wet, and the same for what is away from permanent water and for the
    strip beside it."""
    import numpy as np

    percent, enough, permanent = F.judge(wet, clear)
    here = near.land & (near.away <= radius)
    seen = here & enough
    drawn = seen & ~permanent
    inland = drawn & near.ashore(permanent)
    views, p, q, beside = clear[seen], percent[drawn], percent[inland], percent[drawn & ~inland]
    return [
        int(here.sum()), int((here & ~enough).sum()),
        f"{views.min()} / {int(np.median(views))} / {views.max()}" if views.size else "none",
        int((seen & permanent).sum()),
        int((p >= WET).sum()), int((p > 100 * C.EXPOSURE_THRESHOLD).sum()),
        int(inland.sum()), int((q == 0).sum()), int((q > MISTAKES).sum()), int((q >= WET).sum()),
        int(wet[inland].max(initial=0)), f"{q.max(initial=0):.2f}%",
        beside.size, int((beside == 0).sum()), f"{beside.max(initial=0):.2f}%",
    ]


HEAD = ["land pixels", "too few views", "clear views, min / median / max", "permanent water",
        f"wet in {WET}% or more", f"in over {C.EXPOSURE_THRESHOLD:.0%}",
        f"over {SHORE} m from permanent water", "never wet", f"wet in over {MISTAKES}%",
        f"in {WET}% or more", "most wet views of one", "highest share",
        f"within {SHORE} m of it", "never wet there", "highest share there"]


def span(years) -> str:
    years = list(years)
    return f"{years[0][:4]} to {years[-1][:4]}"


def show_places(store, years, town, elsewhere) -> None:
    rows = []
    for place in town:
        near = Around(place, RADII[-1] + 600)
        counts = near.counts(store, years)
        rows += [[place.name, f"{r} m", *describe(near, r, *counts)] for r in RADII]
    table(f"The four places, {span(years)}, and other positions near two of them. The last nine "
          f"columns are for land over {SHORE} m from permanent water, and for the strip beside it",
          ["place", "within", *HEAD], rows)
    for other in SECOND:
        [place] = [p for p in town if p.id == other.of]
        print(f"\n{other.name} is about {way(place, other)} of the map's {place.name}.", end="")
    print()

    rows = []
    for place in elsewhere:
        near = Around(place, WIDE + 600)
        counts = near.counts(store, years)
        rows += [[place.name, f"{r} m", *describe(near, r, *counts)] for r in (RADII[-1], WIDE)]
    table(f"Elsewhere, {span(years)}", ["place", "within", *HEAD], rows)
    for place in elsewhere:
        print(f"\n{place.name} ({place.lat}, {place.lng}): {place.why}.", end="")
    print()


def as_drawn(near: Around, values, shown):
    """(value, whether it has one, metres from the place) for the pixels of the
    map around a place: the same grid and the same means as in the layer."""
    import numpy as np
    from staging import METRES_PER_DEGREE

    step = C.WOFS_PIXEL_M / METRES_PER_DEGREE
    west, _, _, north = C.BBOX
    column, row = int((near.place.lng - west) / step), int((north - near.place.lat) / step)
    n = int(near.reach / C.WOFS_PIXEL_M) - 2
    box = (west + (column - n) * step, north - (row + n) * step,
           west + (column + n) * step, north - (row - n) * step)
    out, valid, grid = D.to_degrees(values, shown, SimpleNamespace(transform=near.transform),
                                    C.WOFS_PIXEL_M, bbox=box)
    r, c = np.mgrid[:out.shape[0], :out.shape[1]]
    lng, lat = grid * (c + 0.5, r + 0.5)
    return out, valid, np.hypot(*offset_of(near.place, lng, lat))


def offset_of(place: Place, lng, lat):
    return offset(place, SimpleNamespace(lng=lng, lat=lat))


def show_drawn(store, years, town) -> None:
    rows = []
    for place in town:
        near = Around(place, RADII[-1] + 600)
        percent, enough, permanent = F.judge(*near.counts(store, years))
        shown = near.land & enough & ~permanent
        source = percent[shown & (near.away <= RADII[-1])]
        out, valid, away = as_drawn(near, percent, shown)
        drawn = out[valid & (away <= RADII[-1])]
        rows.append([place.name, source.size, f"{(source == 0).mean():.0%}", drawn.size,
                     f"{(drawn == 0).mean():.0%}"])
    table(f"Never seen wet, land within {RADII[-1]} m that was seen often enough: in the source's "
          f"pixels, and on the map's grid, where each is a mean of them. The map itself leaves "
          f"Freetown blank",
          ["place", "source's pixels", "exactly zero", "on the map's grid", "exactly zero"], rows)


def show_years(store, years, town) -> None:
    """Within 500 m, away from permanent water: how often seen, how much wet."""
    import numpy as np

    rows = {y: [y[:4]] for y in years}
    for place in town:
        near = Around(place, RADII[-1] + 600)
        _, enough, permanent = F.judge(*near.counts(store, years))
        inland = (near.land & (near.away <= RADII[-1]) & enough & ~permanent
                  & near.ashore(permanent))
        for year in years:
            wet, clear = (near.read(store, F.ANNUAL, year, b)[inland]
                          for b in ("count_wet", "count_clear"))
            rows[year] += [int(np.median(clear)), int((wet > 0).sum()), int(wet.max())]
    head = ["year"]
    for place in town:
        head += [f"{place.name}: median clear views", "pixels ever wet", "most wet views of one"]
    table(f"Year by year, land within {RADII[-1]} m and over {SHORE} m from permanent water", head,
          list(rows.values()))

    # The pixels that are now land and now sea, on both sides of the outline.
    rows = {y: [y[:4]] for y in years}
    for place in town[:2]:
        near = Around(place, RADII[-1] + 600)
        percent, enough, permanent = F.judge(*near.counts(store, years))
        edge = near_shore(near, percent, enough & ~permanent)
        for year in years:
            rows[year] += [int(edge.sum()),
                           f"{shore_share(store, near, percent, enough & ~permanent, [year]):.0%}"]
    table(f"The shoreline within {RADII[-1]} m: every pixel wet in {WET}% of its views or more and "
          f"not permanent water, land or not",
          ["year", *(h for p in town[:2] for h in (f"{p.name}: pixels", "wet share of views"))],
          list(rows.values()))


def show_since_1984(store, town) -> None:
    period = D.in_all(D.covered(store, ALL_TIME, D.tiles_over(), r"\d{4}--P\d+Y"))[-1]
    rows = []
    for place in town:
        near = Around(place, RADII[-1] + 600)
        counts = (near.read(store, ALL_TIME, period, b, 0) for b in ("count_wet", "count_clear"))
        rows += [[place.name, f"{RADII[-1]} m", *describe(near, RADII[-1], *counts)]]
    last = int(period[:4]) + int(period.split("P")[1][:-1]) - 1
    table(f"Since {period[:4]}, to the end of {last}", ["place", "within", *HEAD], rows)


def month_views(store, town) -> dict[str, list[int]]:
    """Clear views in 1984 to 2020 by month: the median of the land within 500 m."""
    import numpy as np

    out = {}
    for place in town:
        near = Around(place, RADII[-1])
        here = near.land & (near.away <= RADII[-1])
        out[place.name] = [int(np.median(near.read(store, MONTHLY, MONTHLY_PERIOD, f"count_{m}",
                                                   0)[here])) for m in MONTHS]
    return out


def show_months(store, town) -> None:
    views = month_views(store, town)
    table("Clear Landsat views in each month, all of 1984 to 2020 together: median of the land "
          "within 500 m", ["place", *(m.capitalize() for m in MONTHS), "July to September", "year"],
          [[name, *v, sum(v[6:9]), sum(v)] for name, v in views.items()])


# --- the single pictures ------------------------------------------------------------

#: One file for each picture, by the path and row of the satellite's track. A
#: byte for each pixel, in which every bit says one thing. The names of the
#: bits are the product's; show_decoding() checks what follows from them.
FLAGS = {1: "no data", 2: "a band is missing", 4: "sun too low", 8: "hillside in shade",
         16: "steep", 32: "cloud shadow", 64: "cloud", 128: "water"}
#: A clear view has none of the first seven set. What is left is one of two.
DRY, WATER = 0, 128
CLOUDS = 32 | 64
#: Metres from a cloud or its shadow within which a mistake is likelier.
BESIDE = 150

SCENES = "wofs_ls/1-0-0"
#: The one track that covers Freetown, the Scarcies too; and the one for the south.
WEST, SOUTH = "202/054", "201/055"

#: For the tables: a name, and the months that it stands for.
RAINS, PEAK, REST = range(6, 11), range(7, 10), (11, 12, 1, 2, 3, 4, 5)
AFTER = (11, 12, 1)


def in_layer(years):
    """Whether a picture is one of those that the layer was counted from. The
    pictures go on after the layer's last year, and tier 2 is in none."""
    return lambda day, tier: tier == "T1" and f"{day[:4]}--P1Y" in years


@dataclass
class Scenes:
    """A box out of every picture of one track, oldest first."""

    days: list[str]
    #: T1 or T2. Landsat calls a picture tier 2 when it could not be laid on
    #: the map exactly, mostly because cloud hid the points that this needs.
    #: Digital Earth Africa's yearly counts leave tier 2 out.
    tiers: list[str]
    satellites: list[str]
    flags: object
    transform: object
    crs: str

    @property
    def land(self):
        from rasterio.features import rasterize
        from rasterio.warp import transform_geom

        shapes = [transform_geom("EPSG:4326", self.crs, shape) for shape in fields.outline()]
        return rasterize(shapes, self.flags.shape[1:], transform=self.transform).astype(bool)

    def away(self, place: Place):
        """Metres from the place, for each pixel."""
        import numpy as np
        from rasterio.warp import transform

        [x], [y] = transform("EPSG:4326", self.crs, [place.lng], [place.lat])
        column, row = ~self.transform * (x, y)
        r, c = np.mgrid[:self.flags.shape[1], :self.flags.shape[2]]
        return np.hypot(c + 0.5 - column, r + 0.5 - row) * D.PIXEL_M

    def which(self, wanted):
        """True for the pictures whose day and tier are `wanted`."""
        import numpy as np

        return np.array([wanted(day, tier)
                         for day, tier in zip(self.days, self.tiers, strict=True)], bool)

    def pick(self, wanted) -> Scenes:
        keep = self.which(wanted).nonzero()[0]
        return Scenes([self.days[i] for i in keep], [self.tiers[i] for i in keep],
                      [self.satellites[i] for i in keep], self.flags[keep], self.transform,
                      self.crs)


@cache
def scene_list(track: str) -> dict[str, str]:
    """Every picture of a track, oldest first, and the bucket's own mark for
    what is in the file, which changes when the file does."""
    found, token = {}, None
    while True:
        query = {"list-type": "2", "prefix": f"{SCENES}/{track}/"}
        if token:
            query["continuation-token"] = token
        root = ET.fromstring(web.get(f"{D.BUCKET}/?{urllib.parse.urlencode(query)}"))
        for item in root.iter(f"{D._S3}Contents"):
            key = item.findtext(f"{D._S3}Key")
            if key.endswith("_water.tif"):
                found[key] = re.sub(r"\W", "", item.findtext(f"{D._S3}ETag"))
        token = root.findtext(f"{D._S3}NextContinuationToken")
        if not token:
            return dict(sorted(found.items(), key=lambda item: item[0][-20:-10]))


def scenes(track: str, box: tuple[float, float, float, float],
           wanted=lambda day: True) -> Scenes:
    """The box, in degrees, out of every picture of the track, or of those whose
    day is `wanted`. The bucket is asked each time which pictures there are.
    What was read is kept, a file for each picture and box, so that only new
    ones are read the next time."""
    import numpy as np
    from rasterio.transform import Affine

    pictures = {key: mark for key, mark in scene_list(track).items() if wanted(key[-20:-10])}
    where = (WORK / "scenes"
             / f"{track.replace('/', '-')}_{'_'.join(f'{side:.5f}' for side in box)}")
    kept = {key: where / f"{key[-20:-10]}-{mark}.npz" for key, mark in pictures.items()}
    missing = [key for key, path in kept.items() if not path.exists()]
    if missing:
        crs, corner, shape = scene_window(missing[0], box)

        def fetch(key):
            tier, satellite = scene_record(key)
            flags = scene_box(key, crs, corner, shape)
            keep(kept[key], lambda f: np.savez_compressed(
                f, tier=tier, satellite=satellite, flags=flags, corner=corner, crs=crs))

        with ThreadPoolExecutor(D.READERS) as pool:
            list(pool.map(fetch, missing))

    def read(path):
        with np.load(path) as z:
            return (str(z["tier"]), str(z["satellite"]), z["flags"],
                    (*z["corner"].tolist(), str(z["crs"])))

    with ThreadPoolExecutor(4) as pool:
        tiers, satellites, flags, corners = zip(*pool.map(read, kept.values()), strict=True)
    if len(set(corners)) != 1:
        raise D.DEAfricaError(f"the pictures of {track} are not on one grid: {set(corners)}")
    [(left, top, crs)] = set(corners)
    return Scenes([key[-20:-10] for key in pictures], list(tiers), list(satellites),
                  np.stack(flags), Affine(D.PIXEL_M, 0, left, 0, -D.PIXEL_M, top), crs)


def scene_record(key: str) -> tuple[str, str]:
    record = json.loads(web.get(f"{D.BUCKET}/{key.replace('_water.tif', '.stac-item.json')}"))
    p = record["properties"]
    return p["landsat:collection_category"], p["platform"]


def open_scene(key: str, bucket: str = D.BUCKET):
    import rasterio

    return rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="4",
                        GDAL_HTTP_RETRY_DELAY="2"), f"/vsicurl/{bucket}/{key}"


def scene_window(key: str, box):
    """(crs, corner, shape) of the box on the pixels of the track's pictures."""
    import rasterio
    from rasterio.warp import transform_bounds

    env, url = open_scene(key)
    with env, rasterio.open(url) as src:
        crs, (left, top) = src.crs.to_string(), (src.transform.c, src.transform.f)
    west, south, east, north = transform_bounds("EPSG:4326", crs, *box)
    column = math.floor((west - left) / D.PIXEL_M)
    row = math.floor((top - north) / D.PIXEL_M)
    shape = (math.ceil((top - south) / D.PIXEL_M) - row,
             math.ceil((east - left) / D.PIXEL_M) - column)
    return crs, (left + column * D.PIXEL_M, top - row * D.PIXEL_M), shape


def scene_box(key: str, crs: str, corner, shape, bucket: str = D.BUCKET, nothing: int = 1):
    """The box out of one picture, `nothing` where the picture does not reach.
    The pictures of a track are all on the same pixels, only cut differently."""
    import rasterio
    from rasterio.windows import Window

    env, url = open_scene(key, bucket)
    with env, rasterio.open(url) as src:
        column = (corner[0] - src.transform.c) / D.PIXEL_M
        row = (src.transform.f - corner[1]) / D.PIXEL_M
        if src.crs.to_string() != crs or column % 1 or row % 1:
            raise D.DEAfricaError(f"{key} is not on the pixels of the others: {src.crs}, "
                                  f"{tuple(src.transform)[:6]}")
        return src.read(1, window=Window(column, row, shape[1], shape[0]), boundless=True,
                        fill_value=nothing)


def freetown_scenes(town) -> Scenes:
    """A box with all of `town` in it, and two kilometres around it."""
    margin = 0.02
    return scenes(WEST, (min(p.lng for p in town) - margin, min(p.lat for p in town) - margin,
                         max(p.lng for p in town) + margin, max(p.lat for p in town) + margin))


def show_decoding(store, made: dict[str, str], seen: Scenes) -> None:
    """Count the single pictures and compare with the yearly counts.

    First the whole of the tile with Freetown in it, for 2017, by three rules.
    Then the box around the four places, for every year, by the first of them."""
    import numpy as np
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import Resampling, reproject

    [tile] = {t for p in places()[0] for t in Around(p, RADII[-1]).tiles}
    frame = D.Frame.of([tile])
    land = D.land(frame)
    year = 2017
    keys = [k for k in scene_list(WEST) if k[-20:-16] == str(year)]
    # Is it steepness that leaves ground without a single clear view?
    layer = seen.pick(in_layer(made)).flags
    never = ~((layer == WATER) | (layer == DRY)).any(0)
    steep = (layer[:, never] & 16) > 0
    print(f"\nIn the box around the four places {never.mean():.0%} of the pixels have no clear "
          f"view in {span(made)}. In {steep.mean():.0%} of the pictures such a pixel is marked as "
          f"steep.")
    del layer

    rules = {
        "tier 1; clear is no flag but water": lambda v, tier: (tier == "T1", v),
        "the same, tier 2 as well": lambda v, tier: (True, v),
        "tier 1, steep ground as well": lambda v, tier: (tier == "T1", v & ~np.uint8(16)),
    }
    sums = {name: [np.zeros(frame.shape, np.int32) for _ in range(2)] for name in rules}
    for key in keys:
        tier, _ = scene_record(key)
        env, url = open_scene(key)
        with env, rasterio.open(url) as src, WarpedVRT(
                src, crs=D.CRS, transform=frame.transform, width=D.TILE_PX, height=D.TILE_PX,
                resampling=Resampling.nearest, src_nodata=None, nodata=1) as moved:
            flags = moved.read(1)
        for name, rule in rules.items():
            counts, v = rule(flags, tier)
            if counts:
                sums[name][0] += v == WATER
                sums[name][1] += (v == WATER) | (v == DRY)
    period = f"{year}--P1Y"
    theirs = [D.mosaic(store, F.ANNUAL, period, b, [tile], frame, fill=0, dtype="int16",
                       work=folder(store, F.ANNUAL, period)).astype(np.int32)
              for b in ("count_wet", "count_clear")]

    def compare(ours, theirs, where):
        out = []
        for o, t in zip(ours[::-1], theirs[::-1], strict=True):  # clear first
            d = (o - t)[where]
            out += [f"{(d == 0).mean():.1%}", f"{(np.abs(d) <= 1).mean():.1%}", f"{d.mean():+.3f}"]
        return out

    head = ["clear: same count", "within one", "mean difference", "wet: same count", "within one",
            "mean difference"]
    table(f"Our count of the single pictures against the yearly summary: tile {tile.name}, {year}, "
          f"{land.sum():,} pixels of land, {len(keys)} pictures", ["rule", *head],
          [[name, *compare(ours, theirs, land)] for name, ours in sums.items()])

    # A block of the tile around the four places, inside the box we have.
    near = Around(Place("", "", *middle(places()[0])), 3500)
    rows = []
    for period, when in made.items():
        ours = [np.zeros(near.away.shape, np.int32) for _ in range(2)]
        for flags in seen.pick(in_layer([period])).flags:
            moved = np.ones(near.away.shape, np.uint8)
            reproject(flags, moved, src_transform=seen.transform, src_crs=seen.crs,
                      dst_transform=near.transform, dst_crs=D.CRS, resampling=Resampling.nearest,
                      init_dest_nodata=False)
            ours[0] += moved == WATER
            ours[1] += (moved == WATER) | (moved == DRY)
        theirs = [near.read(store, F.ANNUAL, period, b, 0).astype(np.int32)
                  for b in ("count_wet", "count_clear")]
        rows.append([period[:4], *compare(ours, theirs, near.away <= 3500), when[:10]])
    table("The first rule, all years, 3.5 km around the middle of the four places",
          ["year", *head, "summary made on"], rows)


def middle(places) -> tuple[float, float]:
    return (sum(p.lng for p in places) / len(places), sum(p.lat for p in places) / len(places))


def clear_and_wet(seen: Scenes, place: Place, radius: float, years):
    """For each picture: how many of the pixels of land within `radius` were
    clear, and how many were water. Only ground that the layer of `years` has a
    value for, away from permanent water. Also how many such pixels there are,
    and which."""
    first = seen.pick(in_layer(years)).flags
    _, enough, permanent = F.judge((first == WATER).sum(0),
                                   ((first == WATER) | (first == DRY)).sum(0))
    ashore = ~within(permanent, SHORE, D.PIXEL_M, D.PIXEL_M)
    circle = seen.away(place) <= radius
    if circle[[0, -1]].any() or circle[:, [0, -1]].any():
        raise ValueError(f"{place.name}: {radius} m around it is more than was read")
    here = seen.land & circle & enough & ~permanent & ashore
    flags = seen.flags[:, here]
    water = flags == WATER
    return (water | (flags == DRY)).sum(1), water.sum(1), int(here.sum()), here


def show_rains(town, seen: Scenes, years) -> None:
    """In how many pictures of the rainy months the places could be seen."""
    import numpy as np

    counts = {p.name: clear_and_wet(seen, p, RADII[-1], years) for p in town}
    half = {n: c >= total / 2 for n, (c, _, total, _) in counts.items()}
    days, first_tier = np.array(seen.days), np.array(seen.tiers) == "T1"
    month = np.array([int(d[5:7]) for d in days])
    layer = seen.which(in_layer(years))
    since = seen.which(lambda day, tier: f"{day[:4]}--P1Y" in years)

    def both(which):
        return f"{int(which.sum())} ({int((which & first_tier).sum())})"

    rows = []
    for name, months in (("July to September", PEAK), ("June to October", RAINS),
                         ("November to May", REST)):
        of = since & np.isin(month, months)
        in_season = sum((date(2015 + m // 12, m % 12 + 1, 1) - date(2015, m, 1)).days
                        for m in months) * len(list(years))
        rows.append([name, both(of), f"{1 - (of & first_tier).sum() / of.sum():.0%}",
                     f"{in_season / of.sum():.1f}", *(both(h & of) for h in half.values())])
    head = f"at least half of the land within {RADII[-1]} m was clear"
    table(f"Pictures taken in {span(years)}, and those in which {head}. In brackets the tier 1 "
          f"ones, which alone are in the layer",
          ["", "pictures", "not in the layer", "days for each picture", *half], rows)

    rows = []
    for y in range(int(C.FLOOD_START[:4]), int(days[-1][:4]) + 1):
        of = np.array([d[:4] == str(y) for d in days]) & np.isin(month, RAINS)
        rows.append([y if f"{y}--P1Y" in years else f"{y}, not in the layer", both(of),
                     *(f"{both(h & of)}, {both(h & of & np.isin(month, PEAK))}"
                       for h in half.values())])
    table(f"The same by year: June to October, and of those July to September in which {head}",
          ["year", "pictures, June to October", *half], rows)
    table(f"The same by month, everything from {days[0]} to {days[-1]}",
          ["month", "pictures", *half],
          [[MONTHS[m - 1].capitalize(), both(month == m),
            *(both(h & (month == m)) for h in half.values())] for m in range(1, 13)])

    # What was wet, when, and was there a cloud beside it?
    rows = []
    for place in town:
        clear, wet, total, here = counts[place.name]

        def views(which, wet=wet):
            return int(wet[which].sum())

        def listed(which, clear=clear, wet=wet):
            return ", ".join(f"{days[i]} ({wet[i]} of {clear[i]})" for i in which) or "none"

        near_wet, near_dry = beside_cloud(seen, here, np.flatnonzero(layer & (clear > 0)))
        late, peak = np.isin(month, AFTER), np.isin(month, PEAK)
        rows.append([place.name, total, int(clear[layer].sum()), views(layer),
                     f"{views(layer & late) / max(views(layer), 1):.0%}",
                     views(layer & np.isin(month, RAINS)), views(layer & peak),
                     views(since & peak), f"{near_wet:.0%}", f"{near_dry:.0%}",
                     listed(most(wet * layer, 4)),
                     listed(most(wet * (layer & np.isin(month, RAINS)), 2)),
                     listed(np.flatnonzero(since & peak & (wet > 0)))])
    table(f"Every wet view in the layer, land within {RADII[-1]} m and over {SHORE} m from "
          f"permanent water, {span(years)}",
          ["place", "pixels", "clear views of them", "of which wet", "in November to January",
           "wet in June to October", "of those July to September",
           "July to September with tier 2", f"wet views within {BESIDE} m of cloud or its shadow",
           "dry views, the same", "days with the most, wet of clear pixels",
           "the same, June to October",
           "days in July to September, tier 2 as well"], rows)


def most(counts, n: int) -> list[int]:
    """Where the `n` largest are, the largest first, and none that is zero."""
    return [int(i) for i in counts.argsort(kind="stable")[::-1][:n] if counts[i]]


def beside_cloud(seen: Scenes, here, which) -> tuple[float, float]:
    """Of the wet views, and of the dry ones, the share near a pixel that was
    marked as cloud or as the shadow of one."""
    n = Counter()
    for i in which:
        flags = seen.flags[i]
        beside = within((flags & CLOUDS) > 0, BESIDE, D.PIXEL_M, D.PIXEL_M)
        for value in (WATER, DRY):
            at = here & (flags == value)
            n[value] += int(at.sum())
            n[value, "beside"] += int((at & beside).sum())
    return n[WATER, "beside"] / max(n[WATER], 1), n[DRY, "beside"] / max(n[DRY], 1)


def show_wettest(town, seen: Scenes, years) -> None:
    """The ground that is wet more often than by mistake, right up to permanent
    water: how much of it there is, and in which months it was wet. A creek or a
    pond is wet all year round, and a flood is not."""
    import numpy as np

    layer = seen.pick(in_layer(years))
    water = layer.flags == WATER
    clear = water | (layer.flags == DRY)
    percent, enough, permanent = F.judge(water.sum(0), clear.sum(0))
    month = np.array([int(d[5:7]) for d in layer.days])
    rows = []
    for place in town:
        ground = layer.land & (layer.away(place) <= RADII[-1]) & enough & ~permanent
        some, often = ground & (percent > MISTAKES), ground & (percent >= WET)
        n = int(often.sum())
        of = [(int(water[month == m][:, often].sum()), int(clear[month == m][:, often].sum()))
              for m in range(1, 13)]
        # Less than one clear view of a pixel is no ground for a share.
        shares = [w / c for w, c in of if n and c >= n]
        rows.append([place.name, int(ground.sum()), int(some.sum()), int(water[:, some].sum()), n,
                     int(water[:, often].sum()), int(water[:, often].any(1).sum()),
                     sum(w > 0 for w, _ in of),
                     f"{min(shares):.0%} to {max(shares):.0%}" if shares else "-"])
    table(f"The wettest ground within {RADII[-1]} m, beside the water as well, {span(years)}",
          ["place", "pixels with a value", f"wet in over {MISTAKES}%", "wet views of those",
           f"wet in {WET}% or more", "wet views of those", "days on which one was wet",
           "months of the year in which one was", "wet share of the clear views, by month"], rows)


#: What the pictures of the days after a flood can come to.
NO_PICTURE, HIDDEN, SEEN, NOT_YET = ("no picture", "no clear pixel", "something clear",
                                     "after the newest picture")


def days_after(flood: str, day: str) -> int:
    return (date.fromisoformat(day) - date.fromisoformat(flood)).days


def soon(seen: Scenes, flood: str) -> list[tuple[int, int]]:
    """(which picture, how many days after) for those that might still show it."""
    after = [days_after(flood, day) for day in seen.days]
    return [(i, n) for i, n in enumerate(after) if 0 <= n <= SOON]


def after_flood(seen: Scenes, counts, flood: str) -> tuple[str, str]:
    """What the pictures from a flood to SOON days after it saw of a place:
    which of the above, and the pictures with something clear in them."""
    clear, wet, total, _ = counts
    pictures = soon(seen, flood)
    if not pictures:
        # Only a picture that is newer than those days says that there is none.
        last = date.fromisoformat(flood) + timedelta(days=SOON)
        return (NO_PICTURE if seen.days[-1] >= last.isoformat() else NOT_YET), ""
    saw = [f"{seen.days[i]}, {n:+d} days: {clear[i]} of {total} clear, {wet[i]} wet"
           for i, n in pictures if clear[i]]
    return (SEEN, "; ".join(saw)) if saw else (
        HIDDEN, ", ".join(f"{seen.days[i]}, {n:+d} days" for i, n in pictures))


def show_reported(town, seen: Scenes, years) -> None:
    """Did the satellite see the ground soon after the floods that were reported?"""
    counts = {p.id: clear_and_wet(seen, p, RADII[-1], years) for p in town}
    rows, elsewhere, n = [], [], Counter()
    for place in town:
        for flood in REPORTED.get(place.id, ()):
            kind, what = after_flood(seen, counts[place.id], flood)
            n[kind] += 1
            rows.append([place.name, flood, kind, what])
            for other in town:
                if other != place and (other.of or other.id) == (place.of or place.id):
                    elsewhere.append([other.name, flood,
                                      *after_flood(seen, counts[other.id], flood)])
    title = (f"The reported floods, and the pictures of that day and the {SOON} days after, tier 2 "
             f"as well: land within {RADII[-1]} m, over {SHORE} m from permanent water")
    head = ["place", "flood", "what there was", "pictures"]
    table(title, head, rows)
    print(f"\n{len(rows)} reports: " + ", ".join(f"{k} {v}" for k, v in n.most_common()) + ".")
    table("The same floods at the other positions of those places", head, elsewhere)


def around(place: Place, metres: float) -> tuple[float, float, float, float]:
    """A box in degrees with everything within so many metres in it."""
    up = metres / 111_132
    aside = metres / 111_320 / math.cos(math.radians(place.lat))
    return place.lng - aside, place.lat - up, place.lng + aside, place.lat + up


def seen_of_a_town(town: Town, near: Around, grounds) -> list[tuple[str, list]]:
    """(day, for each of `grounds` its clear and its wet pixels) of the pictures from the
    days of the floods and after, and of the newest."""
    import numpy as np
    from rasterio.warp import Resampling, reproject

    out = []
    for track in town.landsat:
        newest = max(key[-20:-10] for key in scene_list(track))

        def wanted(day, newest=newest):
            return day == newest or any(0 <= days_after(f, day) <= SOON for f in town.floods)

        seen = scenes(track, around(near.place, 1.5 * town.reach), wanted)
        for day, flags in zip(seen.days, seen.flags, strict=True):
            moved = np.ones(near.away.shape, np.uint8)
            reproject(flags, moved, src_transform=seen.transform, src_crs=seen.crs,
                      dst_transform=near.transform, dst_crs=D.CRS, resampling=Resampling.nearest,
                      init_dest_nodata=False)
            wet = moved == WATER
            clear = wet | (moved == DRY)
            out.append((day, [(int(clear[g].sum()), int(wet[g].sum())) for g in grounds]))
    return out


def show_other_towns(store, years) -> None:
    """The same question for the floods of other towns. Only the pictures of those days are
    read, and the newest one, which says whether there will be more."""
    rows, n = [], Counter()
    for town in TOWNS:
        near = Around(from_osm()[town.osm], town.reach)
        _, enough, permanent = F.judge(*near.counts(store, years))
        here = (near.land & (near.away <= town.reach) & enough & ~permanent
                & near.ashore(permanent))
        middle = here & (near.away <= RADII[-1])
        saw = sorted(seen_of_a_town(town, near, (here, middle)))
        days = SimpleNamespace(days=[day for day, *_ in saw])
        whole, inner = (([counts[i][0] for _, counts in saw], [counts[i][1] for _, counts in saw],
                         int(ground.sum()), ground) for i, ground in enumerate((here, middle)))
        for flood in town.floods:
            kind, what = after_flood(days, whole, flood)
            n[kind] += 1
            rows.append([near.place.name, f"{town.reach / 1000:.0f} km", flood, kind, what,
                         after_flood(days, inner, flood)[1] if kind == SEEN else ""])
    table(f"Reported floods of other towns, and the pictures of that day and the {SOON} days "
          f"after, tier 2 as well: land around the middle, over {SHORE} m from permanent water",
          ["town", "within", "flood", "what there was", "pictures",
           f"the same within {RADII[-1]} m of the middle"], rows)
    print(f"\n{len(rows)} floods in {len(TOWNS)} towns: "
          + ", ".join(f"{k} {v}" for k, v in n.most_common()) + ".")


#: The colour pictures that the record was made from, in another bucket of
#: Digital Earth Africa's.
COLOUR = "https://deafrica-landsat.s3.af-south-1.amazonaws.com"
#: By satellite: how its files begin, their folder, and its red, green and blue.
BANDS = {"landsat-7": ("LE07", "etm", (3, 2, 1)), "landsat-8": ("LC08", "oli-tirs", (4, 3, 2)),
         "landsat-9": ("LC09", "oli-tirs", (4, 3, 2))}
RED, GREEN, BLUE = range(3)
#: On clear days in the dry season the ground of these places reflects 5 to 10%
#: of the blue light, and a cloud 30 to 90%. show_brightness() prints both.
HAZE = 0.15


def colour(seen: Scenes, i: int, which: int, of: str = WEST):
    """How much of the red, green or blue light the ground reflected in picture
    `i` of the track `of`, from 0 to 1, and NaN where there is no picture."""
    import numpy as np

    begin, sensor, bands = BANDS[seen.satellites[i]]
    day, track = seen.days[i], of.replace("/", "")
    corner, shape = (seen.transform.c, seen.transform.f), seen.flags.shape[1:]
    kept = WORK / "colour" / (f"{track}-{day}-{bands[which]}-{corner[0]:.0f}-{corner[1]:.0f}-"
                              f"{shape[0]}x{shape[1]}.npy")
    if not kept.exists():
        prefix = (f"collection02/level-2/standard/{sensor}/{day[:4]}/{of}/"
                  f"{begin}_L2SP_{track}_{day.replace('-', '')}_")
        query = urllib.parse.urlencode({"list-type": "2", "delimiter": "/", "prefix": prefix})
        found = [p.text for p in ET.fromstring(web.get(f"{COLOUR}/?{query}")).findall(
            f"{D._S3}CommonPrefixes/{D._S3}Prefix")]
        if len(found) != 1:
            raise D.DEAfricaError(f"{len(found)} colour pictures of {day}, and not one: {prefix}")
        name = found[0].rstrip("/").rsplit("/", 1)[1]
        values = scene_box(f"{found[0]}{name}_SR_B{bands[which]}.TIF", seen.crs, corner, shape,
                           bucket=COLOUR, nothing=0)
        keep(kept, lambda f: np.save(f, values))
    values = np.load(kept)
    # The scale is the U.S. Geological Survey's, the same for all of these.
    return np.where(values == 0, np.nan, values * 0.0000275 - 0.2)


def brightness(seen: Scenes, i: int, here, of: str = WEST) -> float:
    """The median share of blue light reflected by the pixels of `here` that the
    record calls clear in picture `i` of the track `of`."""
    import numpy as np

    clear = here & ((seen.flags[i] == WATER) | (seen.flags[i] == DRY))
    return float(np.nanmedian(colour(seen, i, BLUE, of)[clear]))


def show_brightness(town, seen: Scenes, years) -> None:
    """Could the ground be seen where the record says so? A cloud that it missed
    is bright, and is then counted as dry ground."""
    import numpy as np

    counts = {p.id: clear_and_wet(seen, p, RADII[-1], years) for p in town}
    month = np.array([int(d[5:7]) for d in seen.days])
    since = seen.which(lambda day, tier: f"{day[:4]}--P1Y" in years)
    layer = seen.which(in_layer(years))
    half = {i: clear >= total / 2 for i, (clear, _, total, _) in counts.items()}
    after = {i for floods in REPORTED.values() for flood in floods for i, _ in soon(seen, flood)}
    rains = [i for i in np.flatnonzero(since & np.isin(month, PEAK))
             if any(h[i] for h in half.values())]
    after = {i for i in after if any(c[0][i] for c in counts.values())}
    # A dozen clear days from January to March, spread over the years.
    fine = np.flatnonzero(layer & np.isin(month, (1, 2, 3)) & np.all(list(half.values()), axis=0))
    fine = fine[:: max(1, len(fine) // 12)][:12]

    jobs = [(i, p) for i in {*fine, *rains, *after} for p in town
            if half[p.id][i] or (i in after and counts[p.id][0][i])]
    with ThreadPoolExecutor(D.READERS) as pool:  # each is read once and then kept
        list(pool.map(lambda i: colour(seen, i, BLUE), {i for i, _ in jobs}))
    bright = {(i, p.id): brightness(seen, i, counts[p.id][3]) for i, p in jobs}

    def span_of(which, place):
        found = [bright[i, place.id] for i in which]
        return f"{min(found):.2f} to {max(found):.2f}" if found else "-"

    rows = []
    for place in town:
        of = [i for i in rains if half[place.id][i]]
        seen_well = [i for i in of if bright[i, place.id] <= HAZE]
        rows.append([place.name, span_of(fine, place), len(of), len(seen_well),
                     sum(layer[i] for i in of), sum(layer[i] for i in seen_well)])
    table(f"How bright the ground was that the record calls clear: the median share of blue light "
          f"reflected. Pictures of July to September with at least half of the land within "
          f"{RADII[-1]} m clear, {span(years)}, and those of them where it is no more than "
          f"{HAZE}, which is ground and not cloud",
          ["place", f"on {len(fine)} clear days, January to March", "pictures", "of ground",
           "in the layer", "of ground"], rows)
    table("The same, picture by picture, and those after a reported flood", ["picture", "tier",
          *(p.name for p in town)],
          [[seen.days[i], seen.tiers[i], *(f"{bright[i, p.id]:.2f}" if (i, p.id) in bright else "-"
                                           for p in town)] for i in sorted({*rains, *after})])


def show_flood(town, seen: Scenes, flood: str, years) -> None:
    """Every picture from ten days before a day to ten days after."""
    day = date.fromisoformat(flood)
    counts = {p.name: clear_and_wet(seen, p, RADII[-1], years) for p in town}
    rows = []
    for i, d in enumerate(seen.days):
        after = (date.fromisoformat(d) - day).days
        if abs(after) <= 10:
            rows.append([d, f"{after:+d} days", seen.satellites[i], seen.tiers[i],
                         *(f"{c[i]} clear, {w[i]} wet" for c, w, _, _ in counts.values())])
    table(f"Around {flood}: pixels of land within {RADII[-1]} m, over {SHORE} m from permanent "
          f"water. The pictures go up to {seen.days[-1]}",
          ["picture", "from that day", "satellite", "tier",
           *(f"{n}, of {c[2]}" for n, c in counts.items())],
          rows or [["none", *[""] * (3 + len(counts))]])


def show_seasons(elsewhere, years) -> None:
    """Where the layer does show water coming and going: in which months?"""
    import numpy as np

    rows = []
    for place, track in zip(elsewhere, (WEST, WEST, SOUTH, SOUTH), strict=False):
        d = 1.1 * WIDE / 111_000
        seen = scenes(track, (place.lng - d, place.lat - d, place.lng + d, place.lat + d),
                      lambda day: day >= C.FLOOD_START).pick(in_layer(years))
        wet = (seen.flags == WATER)
        clear = wet | (seen.flags == DRY)
        percent, enough, permanent = F.judge(wet.sum(0), clear.sum(0))
        here = (seen.land & (seen.away(place) <= WIDE) & enough & ~permanent & (percent >= WET))
        month = np.array([int(x[5:7]) for x in seen.days])
        n = int(here.sum())
        line = [place.name, n]
        for m in range(1, 13):
            c, w = (a[month == m][:, here].sum() for a in (clear, wet))
            # Less than one clear view of a pixel is no ground for a share.
            share = f"{100 * w / c:.0f}%" if n and c >= n else "-"
            line.append(f"{share} of {c / n:.2f}" if n else "-")
        rows.append(line)
    table(f"Share of the clear views that were wet, by month, and the clear views of a pixel in "
          f"that month in all of {span(years)}. Pixels within {WIDE // 1000} km that the layer has "
          f"at {WET}% or more", ["place", "pixels", *(m.capitalize() for m in MONTHS)], rows)


# --- the whole country ----------------------------------------------------------------

#: What a pixel is, in the order of the overview's legend.
OUTSIDE, UNSEEN, NEVER, SELDOM, SOMETIMES, OFTEN, ALWAYS = range(7)


def kinds_of(percent, enough, permanent):
    """One of the above for each pixel. What is not land is left for the caller."""
    import numpy as np

    kinds = np.digitize(percent, (1e-6, MISTAKES + 1e-6, WET)).astype(np.uint8) + NEVER
    kinds[permanent], kinds[~enough] = ALWAYS, UNSEEN
    return kinds


def classes(store, made: dict[str, str]):
    """(frame, kinds) for all of the tiles. Kept under a name that has in it all
    that decides it: the years and when each was made, the layer's settings and
    the steps between the kinds."""
    import numpy as np

    tiles = D.tiles_over()
    frame = D.Frame.of(tiles)
    decides = {**F.settings(), "years": made, "steps": [MISTAKES, WET],
               "tiles": [t.name for t in tiles]}
    name = hashlib.sha256(json.dumps(decides, sort_keys=True).encode()).hexdigest()[:16]
    kept = WORK / f"kinds-{name}.npy"
    if not kept.exists():
        kinds = np.zeros(frame.shape, np.uint8)
        for tile in tiles:
            kinds[frame.place(tile)] = kinds_of(*F.judge(*tile_sums(store, tile, tuple(made))))
        keep(kept, lambda f: np.save(f, kinds))
    return frame, np.load(kept)


def by_district(frame, land, mask) -> list[tuple[str, int, int]]:
    """(district, its pixels in `mask`, all of its pixels), the most first."""
    import numpy as np
    from rasterio.features import rasterize
    from rasterio.warp import transform_geom

    doc = json.loads((C.DATA / "sle-adm2.geojson").read_text())["features"]
    district = rasterize([(transform_geom("EPSG:4326", D.CRS, f["geometry"]), i)
                          for i, f in enumerate(doc, 1)], frame.shape, transform=frame.transform,
                         dtype="uint8")
    n, total = (np.bincount(district[m], minlength=len(doc) + 1) for m in (mask, land))
    return sorted(((f["properties"]["name"], int(n[i]), int(total[i]))
                   for i, f in enumerate(doc, 1)), key=lambda row: -row[1])


def show_left_blank(store, made) -> None:
    """What was seen of the other towns, whose ground the map leaves blank."""
    import numpy as np
    from rasterio.warp import transform

    frame, kinds = classes(store, made)
    footprint = towns.Footprint()
    town = (footprint.over(frame, C.WORK / "towns" / footprint.fingerprint()) & D.land(frame)
            & ~D.inside(fields.districts(C.WOFS_LEFT_OUT), frame, all_touched=True)
            & (kinds > UNSEEN) & (kinds < ALWAYS))
    wide, tall = D.ground_size(C.CENTER[1])
    rows = [("all of it", kinds[town])]
    for osm in MIDDLES:
        place = from_osm()[osm]
        [x], [y] = transform("EPSG:4326", D.CRS, [place.lng], [place.lat])
        column, row = (int(v) for v in ~frame.transform * (x, y))
        down, across = int(WIDE / 2 / tall), int(WIDE / 2 / wide)
        here = (slice(row - down, row + down + 1), slice(column - across, column + across + 1))
        rows.append((f"within {WIDE / 2000:g} km of the middle of {place.name}, north, south, east "
                     f"and west", kinds[here][town[here]]))
    km2 = D.PIXEL_M**2 / 1e6
    table("The ground that the map leaves blank as another town: how often it was seen wet",
          ["", "seen often enough, km²", "never wet", f"wet in {WET}% or more, km²"],
          [[name, f"{len(k) * km2:,.1f}", f"{np.mean(k == NEVER):.0%}",
            f"{(k == OFTEN).sum() * km2:.1f}"] for name, k in rows])


def show_country(store, made) -> None:
    import numpy as np

    frame, kinds = classes(store, made)
    land = D.land(frame)
    km2 = D.PIXEL_M**2 / 1e6
    n = np.bincount(kinds[land], minlength=7)
    half = f"{100 * C.WOFS_PERMANENT_WATER:g}%"
    names = {UNSEEN: "no value: too few clear views", NEVER: "never seen wet",
             SELDOM: f"wet in up to {MISTAKES}% of the views",
             SOMETIMES: f"wet in {MISTAKES}% to {WET}%", OFTEN: f"wet in {WET}% to {half}",
             ALWAYS: f"permanent water, {half} or more"}
    table(f"The country, {span(made)}", ["", "km²", "share of the land"],
          [[text, f"{n[k] * km2:,.0f}", f"{n[k] / land.sum():.2%}"] for k, text in names.items()])
    print(f"\nOf the ground that was seen often enough and is not permanent water, "
          f"{n[NEVER] / n[NEVER:ALWAYS].sum():.1%} was never seen wet, in the source's pixels. "
          f"What water_seen.py prints is of the map's pixels, with the rivers and without "
          f"Freetown and the other towns.")

    often = land & (kinds == OFTEN)
    # The sea is the largest body of water there is. Everything joined to it is
    # taken for tidal; the reach of the tide itself was not measured.
    sea = largest_body(kinds == ALWAYS)
    size = D.ground_size(C.CENTER[1])
    rows = []
    for name, water, metres in (("the sea or water joined to it", sea, 100),
                                ("the sea or water joined to it", sea, 1000),
                                ("any permanent water", kinds == ALWAYS, 100)):
        near = (often & within(water, metres, *size)).sum()
        rows.append([f"within {metres:,} m of {name}", f"{near * km2:,.0f}",
                     f"{near / max(often.sum(), 1):.0%}"])
    table(f"Where the {often.sum() * km2:,.0f} km² are that were wet in {WET}% to {half}",
          ["", "km²", "share"], rows)

    table(f"The same by district: wet in {WET}% to {half}", ["district", "km²", "share of it"],
          [[name, f"{wet * km2:,.1f}", f"{wet / max(total, 1):.2%}"]
           for name, wet, total in by_district(frame, land, often)])

    dry = land & (kinds >= NEVER) & ~within(kinds >= OFTEN, 1000, *size)
    k = np.bincount(kinds[dry], minlength=7)
    if dry.any():
        print(f"\nMore than 1 km from anything wet in {WET}% of its views or more, "
              f"{dry.sum() * km2:,.0f} km²: {1 - k[NEVER] / dry.sum():.1%} of the pixels were wet "
              f"at least once, {k[SOMETIMES] / dry.sum():.3%} in more than {MISTAKES}% of the "
              f"views.")


# --- figures ----------------------------------------------------------------------------

#: One blue from light to dark for how often it was wet, so that the order can
#: be seen without telling colours apart. The first step is meant to be faint:
#: it is what mistakes amount to. Greys for what is not a flood.
WET_BLUES = {SELDOM: "#cbdef5", SOMETIMES: "#519ced", OFTEN: "#0f4a96"}
DRY_GROUND, WATER_GREY, INK, QUIET = "#f3f1ea", "#a3a9b1", "#191919", "#666666"
STEEP = "#d5d0c2"
WARNING = "#a8400a"
CREDIT = ("Water: Digital Earth Africa, Water Observations from Space, CC BY 4.0, from Landsat "
          "(U.S. Geological Survey).\nOutline: OCHA COD-AB, Government of Sierra Leone. ")


def draw(store, made, town, elsewhere, seen: Scenes, folder: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    matplotlib.rcParams.update({"font.family": "DejaVu Sans", "text.color": INK,
                                "axes.edgecolor": "#d0d0d0", "hatch.linewidth": 0.6,
                                "hatch.color": "#8d8d8d"})
    folder.mkdir(parents=True, exist_ok=True)
    years = list(made)
    for place in town:
        save(draw_place(store, years, place, seen), folder / f"{place.id}.png")
    save(draw_mistakes(town, seen), folder / "mistakes.png", colours=None)
    save(draw_months(store, town), folder / "clear-views-by-month.png")
    save(draw_country(store, made, [*town[:1], *elsewhere]), folder / "country.png")


def save(figure, path: Path, colours: int | None = 256) -> None:
    from io import BytesIO

    from PIL import Image

    drawn = BytesIO()
    figure.savefig(drawn, dpi=150, facecolor="white")
    for text in figure.texts:
        if text.get_window_extent().x1 > 0.985 * figure.bbox.x1:
            raise ValueError(f"{path.name}: this runs out of the picture: {text.get_text()}")
    image = Image.open(drawn).convert("RGB")
    if colours:  # as few as this need one byte for a pixel and not three
        image = image.quantize(colours, method=Image.Quantize.MAXCOVERAGE)
    image.save(path, optimize=True)
    print(f"{path}: {path.stat().st_size / 1000:.0f} kB")


def sheet(width: float, height: float, title: str, below: str, credit: str, warning: str = ""):
    """A figure with its title and its source, and room between for the rest. A
    warning stands right under the title: a picture is passed on without the
    page that it comes from."""
    import matplotlib.pyplot as plt

    figure = plt.figure(figsize=(width, height))
    figure.text(0.04, 1 - 0.3 / height, title, fontsize=13, weight="bold", va="top")
    top = 0.68
    if warning:
        figure.text(0.04, 1 - top / height, joined(warning), fontsize=10, weight="bold",
                    color=WARNING, va="top")
        top += 0.28
    figure.text(0.04, 1 - top / height, textwrap.fill(joined(below), int(13.8 * width)),
                fontsize=9, color=QUIET, va="top", linespacing=1.45)
    figure.text(0.04, 0.14 / height, credit, fontsize=6.5, color=QUIET, va="bottom",
                linespacing=1.4)
    return figure


def joined(text: str) -> str:
    """The text with no line break possible between a number and its metres."""
    return re.sub(r"(?<=\d) (?=m\b|km)", "\N{NO-BREAK SPACE}", text)


def bare(axes) -> None:
    axes.set_xticks([])
    axes.set_yticks([])


def scale_bar(axes, x: float, y: float, length: float, text: str) -> None:
    axes.plot([x, x + length], [y, y], color=INK, lw=2.5, solid_capstyle="butt", zorder=8)
    axes.annotate(text, (x + length / 2, y), (0, 4), textcoords="offset points", ha="center",
                  va="bottom", fontsize=8, zorder=8)


def key(figure, box, entries, columns: int = 2) -> None:
    """The legend: a swatch and a line of words for each class on the map."""
    from matplotlib.patches import Patch

    figure.legend(handles=[Patch(facecolor=colour, hatch=hatch, edgecolor="#8d8d8d", lw=0.4,
                                 label=text) for colour, hatch, text in entries],
                  loc="upper left", bbox_to_anchor=box, ncols=columns, frameon=False, fontsize=8,
                  handlelength=1.6, handleheight=1.2, columnspacing=1.5, labelspacing=0.55)


#: From this share on, the wet views are said to come mostly after the rains.
MOSTLY = 2 / 3
#: No more clear views than this in one month of all 37 years is hardly ever one.
HARDLY_EVER = 5


def words(name: str, years, *, squares: int, ever: int, most: int, highest: float, views: int,
          late: float, hidden: tuple[int, int], shore: tuple[float, float] | None,
          floods: tuple[int, int], shown: bool):
    """(title, the lines under it, the lines under the legend) for a map of one
    place. They say what was measured. A sentence that draws something from the
    numbers is there only when they bear it out.

    ever, most, highest: of the `squares` away from the shore, how many were
        ever wet, how often one was at most, and in what percent of its views
    late: the share of those wet views from November to January
    hidden: clear views in all Julys and in all Augusts of 1984 to 2020
    shore: how wet the pixels at the shore were in the first two years, and in
        the last two
    floods: on how many dates one was reported here, and on how many more at a
        spot close by
    shown: whether any picture of those days and the next few has water there"""
    years = [y[:4] for y in years]
    quiet = highest <= MISTAKES
    title = (f"{name}: hardly ever seen wet since {years[0]}" if quiet
             else f"{name}: where Landsat has seen water since {years[0]}")
    below = (f"How often each piece of ground was water, {years[0]} to {years[-1]}, in about "
             f"{round(views, -1)} clear pictures. Within {RADII[-1]} m, and over {SHORE} m from "
             f"the sea or a river, {ever} of {squares} squares were ever wet")
    below += f", none more than {most} times." if most > 1 else ", none more than once."
    if not ever:
        below = below.replace(f"{ever} of {squares} squares were ever wet, none more than once",
                              f"none of the {squares} squares was ever wet")
    elif late >= MOSTLY:
        below += (f" Of those sightings {late:.0%} are from November to January, after the rains. "
                  f"The shadow of a cloud, or haze, is likelier than a flood.")
    foot = []
    here, by = floods
    if quiet and here and not shown:
        dates = f"{here} date{'' if here == 1 else 's'}"
        more = f", and close by on {by} more" if by else ""
        foot.append(f"It does flood: that was reported here on {dates} since {years[0]}{more}. No "
                    f"picture shows it.")
        if max(hidden) <= HARDLY_EVER:
            s = "" if hidden[0] == 1 else "s"
            foot[-1] += (f" In all 37 years from 1984 to 2020, a square here had {hidden[0]} "
                         f"clear view{s} in July and {hidden[1]} in August.")
    if shore:
        before, now = shore
        foot.append(f"The darkest squares by the shore within {RADII[-1]} m were water in "
                    f"{before:.0%} of the clear pictures of {years[0]} and {years[1]}, and in "
                    f"{now:.0%} of those of {years[-2]} and {years[-1]}."
                    + (" That fits a shore that is moving out into the bay."
                       if now < before / 2 else ""))
    return title, below, foot


def reported(place: Place, seen: Scenes, years) -> tuple[tuple[int, int], bool]:
    """((dates of floods here, more dates at the spots close by), whether any
    picture of those days shows water at the spot)."""
    dates, shown = {}, False
    for spot in (place, *(other for other in SECOND if other.of == place.id)):
        dates[spot.id] = set(REPORTED.get(spot.id, ()))
        if dates[spot.id]:
            clear, wet, *_ = clear_and_wet(seen, spot, RADII[-1], years)
            shown |= any(wet[i] for flood in dates[spot.id] for i, _ in soon(seen, flood))
    here = dates.pop(place.id)
    return (len(here), len(set().union(*dates.values()) - here)), shown


def doubt(place: Place) -> str:
    """What a map of a place has to say on its face when others have the place
    somewhere else."""
    return " ".join(f"{place.name} may be {way(place, other)} of here: {other.why} has it there."
                    for other in SECOND if other.of == place.id and other.why)


def draw_place(store, years, place: Place, seen: Scenes):
    import numpy as np
    from matplotlib.collections import PolyCollection
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Rectangle

    half, tall = 900, 9.2
    near = Around(place, 1500)
    wet, clear = near.counts(store, years)
    percent, enough, permanent = F.judge(wet, clear)
    kinds = kinds_of(percent, enough, permanent)

    here = near.land & (near.away <= RADII[-1]) & enough & ~permanent
    inland = here & near.ashore(permanent)
    [views] = month_views(store, [place]).values()
    before, now = (shore_share(store, near, percent, enough & ~permanent, of)
                   for of in (years[:2], years[-2:]))
    floods, shown = reported(place, seen, years)
    title, below, foot = words(
        place.name, years, floods=floods, shown=shown, squares=int(inland.sum()),
        ever=int((wet[inland] > 0).sum()),
        most=int(wet[inland].max(initial=0)), highest=float(percent[inland].max(initial=0)),
        views=int(np.median(clear[here])), late=after_the_rains(place, seen, years),
        hidden=(views[6], views[7]), shore=None if before is None else (before, now))
    note = (f"Each square is one Landsat pixel, {near.wide:.0f} m by {near.tall:.0f} m of ground.")
    figure = sheet(7, tall, title, below, CREDIT + note, doubt(place))
    axes = figure.add_axes([0.04, 1.92 / tall, 0.92, 0.92 * 7 / tall * 0.84])
    axes.set_facecolor("white")
    x = np.append(near.east[0] - near.wide / 2, near.east[0, -1] + near.wide / 2)
    y = -np.append(near.south[:, 0] - near.tall / 2, near.south[-1, 0] + near.tall / 2)
    colours = ListedColormap(["white", "white", DRY_GROUND, *WET_BLUES.values(), WATER_GREY])
    axes.pcolormesh(x, y, kinds, cmap=colours, vmin=-0.5, vmax=6.5, lw=0, rasterized=True)
    axes.add_collection(PolyCollection(
        [[(x[c], y[r]), (x[c + 1], y[r]), (x[c + 1], y[r + 1]), (x[c], y[r + 1])]
         for r, c in zip(*np.nonzero(kinds == UNSEEN), strict=True)],
        facecolor="none", edgecolor="#8d8d8d", hatch="////", lw=0))
    for ring in outline_around(place):
        axes.plot(*ring, color=INK, lw=1.1, zorder=5)
    turn = np.linspace(0, 2 * np.pi, 200)
    axes.plot(500 * np.cos(turn), 500 * np.sin(turn), color=INK, lw=0.9, ls=(0, (6, 4)), zorder=6)
    axes.annotate("500 m", (500 * math.cos(-0.8), 500 * math.sin(-0.8)), (4, -6),
                  textcoords="offset points", fontsize=8, va="top", zorder=7)
    axes.plot(0, 0, "o", ms=9, mfc="#f47230", mec="white", mew=2, zorder=9)
    axes.annotate(place.name, (0, 0), (9, -16), textcoords="offset points", fontsize=10,
                  weight="bold", zorder=9,
                  bbox={"facecolor": "white", "alpha": 0.8, "lw": 0, "pad": 1.5})
    for other in SECOND:
        east, north = offset(place, other)
        if other.of == place.id and max(abs(east), abs(north)) < half - 50:
            axes.plot(east, north, "o", ms=8, mfc="white", mec=WARNING, mew=2, zorder=9)
            axes.annotate(other.name, (east, north), (9, -3), textcoords="offset points",
                          fontsize=8.5, zorder=9,
                          bbox={"facecolor": "white", "alpha": 0.8, "lw": 0, "pad": 1.5})
    axes.set_xlim(-half * 1.19, half * 1.19)
    axes.set_ylim(-half, half)
    axes.set_aspect("equal")
    bare(axes)
    scale_bar(axes, half * 1.19 - 580, -half + 60, 500, "500 metres")
    axes.add_patch(Rectangle((-half * 1.19 + 30, half - 200), 80, 170, fc="white", alpha=0.85,
                             lw=0, zorder=7))
    axes.annotate("N", (-half * 1.19 + 70, half - 50), (0, -28), textcoords="offset points",
                  ha="center", fontsize=9, zorder=8,
                  arrowprops={"arrowstyle": "-|>", "color": INK, "lw": 1.2})
    key(figure, (0.03, 1.86 / tall), [
        (DRY_GROUND, None, "never water in a clear picture"),
        (WET_BLUES[SELDOM], None, f"up to {MISTAKES}% of them: mistakes do this too"),
        (WET_BLUES[SOMETIMES], None, f"{MISTAKES} to {WET}%"),
        (WET_BLUES[OFTEN], None, f"{WET} to {100 * C.WOFS_PERMANENT_WATER:g}%"),
        (WATER_GREY, None, "more than that: sea or river, not in the layer"),
        ("white", "////", "steep, or hardly ever clear: no value"),
    ])
    foot = "\n".join(textwrap.fill(joined(x), 104) for x in foot)
    figure.text(0.04, 1.08 / tall, foot, fontsize=8, va="top", linespacing=1.45)
    return figure


#: Two mistakes to look at: the place and the day, what day that was, what the
#: colour picture shows, and what the record made of it.
MISTAKEN = (
    ("culvert", "2022-08-18", "four days after a flood", "cloud", "dry ground"),
    ("susans-bay", "2019-11-30", "after the rains", "a cloud's shadow", "water"),
)


def draw_mistakes(town, seen: Scenes):
    """The colour picture beside what the record made of it."""
    import numpy as np
    from matplotlib.colors import ListedColormap

    height = 9.7
    figure = sheet(7, height, "Two mistakes in the record",
                   f"Left: the picture that Landsat took. Right: how the record sorted it. The "
                   f"circle is {RADII[-1]} m around the place, and each square 30 m of ground.",
                   CREDIT + "Pictures: Digital Earth Africa, Landsat Collection 2.")
    cloudy = "#b4bfca"
    colours = ["white", DRY_GROUND, WET_BLUES[OFTEN], cloudy, STEEP]
    for row, (where, day, what, shows, record) in enumerate(MISTAKEN):
        [place] = [p for p in town if p.id == where]
        i = seen.days.index(day)
        away = seen.away(place)
        r, c = np.unravel_index(away.argmin(), away.shape)
        part = slice(r - 26, r + 27), slice(c - 26, c + 27)
        flags = seen.flags[i][part]
        kinds = np.select([flags == DRY, flags == WATER, (flags & CLOUDS) > 0, (flags & 16) > 0],
                          [1, 2, 3, 4], 0)
        light = np.dstack([colour(seen, i, band)[part] for band in (RED, GREEN, BLUE)])
        low, high = np.nanpercentile(light, (1, 99))
        # A band has gaps where the ground is all but black.
        light = np.nan_to_num(np.clip((light - low) / (high - low), 0, 1), nan=0) ** 0.8
        bottom = (4.9 - 3.85 * row) / height
        when = date.fromisoformat(day)
        figure.text(0.04, bottom + 3.23 / height,
                    f"{place.name}, {when.day} {when:%B %Y}, {what}", fontsize=10.5,
                    weight="bold", va="bottom")
        for column, label in enumerate((f"The picture: {shows}", f"The record: {record}")):
            axes = figure.add_axes([0.04 + 0.47 * column, bottom, 0.45, 0.45 * 7 / height])
            if column:
                axes.imshow(kinds, cmap=ListedColormap(colours), vmin=-0.5, vmax=4.5,
                            interpolation="nearest")
            else:
                axes.imshow(light, interpolation="nearest")
            axes.contour(away[part], [RADII[-1]], colors=[WARNING], linewidths=1.2)
            axes.contour(seen.land[part].astype(float), [0.5], colors=[INK], linewidths=0.8)
            axes.annotate(label, (0, 1), (6, -7), xycoords="axes fraction",
                          textcoords="offset points", va="top", fontsize=9, weight="bold",
                          bbox={"facecolor": "white", "alpha": 0.88, "lw": 0, "pad": 3})
            bare(axes)
    key(figure, (0.03, 0.99 / height), [
        (DRY_GROUND, None, "dry ground"), (WET_BLUES[OFTEN], None, "water"),
        (cloudy, None, "cloud or its shadow: not counted"),
        (STEEP, None, "steep: not counted"),
    ])
    return figure


def after_the_rains(place: Place, seen: Scenes, years) -> float:
    """The share of the wet views in the layer that are from November to January."""
    layer = seen.pick(in_layer(years))
    _, wet, _, _ = clear_and_wet(layer, place, RADII[-1], years)
    return sum(int(n) for d, n in zip(layer.days, wet, strict=True)
               if int(d[5:7]) in AFTER) / max(int(wet.sum()), 1)


def shore_share(store, near: Around, percent, drawn, of) -> float | None:
    """In what share of the clear views of some years the pixels at the shore
    were water. None where there are hardly any such pixels."""
    edge = near_shore(near, percent, drawn)
    if edge.sum() < 5:
        return None
    wet, clear = (sum(int(near.read(store, F.ANNUAL, y, b)[edge].sum()) for y in of)
                  for b in ("count_wet", "count_clear"))
    return wet / clear


def near_shore(near: Around, percent, drawn):
    """Where water comes and goes within 500 m, on either side of the outline."""
    return (near.away <= RADII[-1]) & drawn & (percent >= WET)


def outline_around(place: Place, reach: float = 3000):
    """The country's outline near a place, as metres east and north of it."""
    import numpy as np

    for shape in fields.outline():
        parts = shape["coordinates"] if shape["type"] == "MultiPolygon" else [shape["coordinates"]]
        for part in parts:
            for ring in part:
                lng, lat = np.array(ring, float)[:, :2].T
                x, y = offset_of(place, lng, lat)
                if (np.hypot(x, y) < reach).any():
                    yield x, y


def draw_months(store, town):
    views = month_views(store, town)
    july = [v[6] for v in views.values()]
    august = [v[7] for v in views.values()]
    height = 7.0
    seldom = max(july + august) <= HARDLY_EVER
    figure = sheet(9, height, "In July and August Landsat hardly ever sees Freetown" if seldom
                   else "How often Landsat sees Freetown, by month",
                   f"Clear views in each month, all 37 years from 1984 to 2020 added together. "
                   f"July has {min(july)} to {max(july)}, August {min(august)} to {max(august)}. "
                   f"In blue: July to September, the wettest months.",
                   "Median of the land within 500 m. Clear views: Digital Earth Africa, NDVI "
                   "Climatology, CC BY 4.0, from Landsat (U.S. Geological Survey).")
    top = max(max(v) for v in views.values()) + 4
    for i, (name, v) in enumerate(views.items()):
        axes = figure.add_axes([0.07 + 0.475 * (i % 2), 0.49 - 0.38 * (i // 2), 0.43, 0.27])
        rains = [6 <= m <= 8 for m in range(12)]
        axes.bar(range(12), v, width=0.66, color=["#0f4a96" if r else "#b9bdc3" for r in rains],
                 zorder=3)
        for m in (6, 7, 8):
            axes.annotate(str(v[m]), (m, v[m]), (0, 3), textcoords="offset points", ha="center",
                          fontsize=9, weight="bold")
        axes.set_title(name, loc="left", fontsize=10.5, weight="bold")
        axes.set_xticks(range(12), [m[0].upper() for m in MONTHS], fontsize=8.5, color=QUIET)
        axes.set_yticks(range(0, top, 10), [str(t) for t in range(0, top, 10)], fontsize=8.5,
                        color=QUIET)
        axes.set_ylim(0, top)
        axes.grid(axis="y", color="#e4e4e4", lw=0.8, zorder=0)
        axes.tick_params(length=0)
        for side in ("top", "right", "left"):
            axes.spines[side].set_visible(False)
    return figure


def draw_country(store, made, marked):
    """For each square of about a kilometre, how much of it was wet in 5% to 50%
    of the clear views."""
    import numpy as np
    from matplotlib.colors import ListedColormap
    from rasterio.warp import transform

    frame, kinds = classes(store, made)
    land = D.land(frame)
    districts = by_district(frame, land, land & (kinds == OFTEN))
    often = sum(n for _, n, _ in districts)
    most = districts[:5]
    where = f"{', '.join(name for name, _, _ in most[:-1])} and {most[-1][0]}"
    n = 32
    rows, columns = (size // n for size in frame.shape)

    def share(mask):
        return mask.reshape(rows, n, columns, n).mean((1, 3))

    ground = share(land)
    part = share(land & (kinds == OFTEN)) / np.maximum(ground, 1e-9)
    still = share(land & (kinds == ALWAYS)) / np.maximum(ground, 1e-9)
    unseen = share(land & (kinds == UNSEEN)) / np.maximum(ground, 1e-9)
    shown = np.digitize(part, (0.01, 0.10, 0.40)) + 2
    shown[(part < 0.01) & (unseen > 0.5)] = 1
    shown[still > 0.5] = 6
    shown[ground < 0.5] = 0

    wide, tall = (k * n / 1000 for k in D.ground_size(C.CENTER[1]))
    extent = [0, columns * wide, rows * tall, 0]
    r, c = np.nonzero(ground >= 0.5)
    left, right = c.min() * wide - 12, (c.max() + 1) * wide + 12
    top, bottom = r.min() * tall - 8, (r.max() + 1) * tall + 8
    height = 9.7
    figure = sheet(7.6, height, "Where the record does show water that comes and goes",
                   f"Ground that was water in {WET}% to {100 * C.WOFS_PERMANENT_WATER:g}% of the "
                   f"clear Landsat pictures, {span(made)}: about "
                   f"{often * D.PIXEL_M**2 / 1e6:,.0f} km². Of that, "
                   f"{sum(n for _, n, _ in most) / often:.0%} is in {where}. It can be a river "
                   f"plain after the rains, but also a shore that the tide covers or a rice swamp. "
                   f"Floods in towns are mostly missing.",
                   CREDIT + "Each square is about a kilometre.")
    w = 0.94
    axes = figure.add_axes([0.03, 1.5 / height, w, 7.0 / height])
    colours = ["white", STEEP, DRY_GROUND, *WET_BLUES.values(), WATER_GREY]
    axes.imshow(shown, extent=extent, cmap=ListedColormap(colours), vmin=-0.5, vmax=6.5,
                interpolation="nearest")
    axes.contour((ground >= 0.5).astype(float), levels=[0.5], colors=[INK], linewidths=0.8,
                 extent=[0, columns * wide, 0, rows * tall])
    for place in marked:
        [x], [y] = transform("EPSG:4326", D.CRS, [place.lng], [place.lat])
        column, row = ~frame.transform * (x, y)
        x, y = column / n * wide, row / n * tall
        name = "Freetown" if place.id in FREETOWN else place.name
        axes.plot(x, y, "o", ms=6, mfc="#f47230", mec="white", mew=1.4, zorder=9)
        # The names by the coast stand in the sea, not on the ground they are about.
        across, up = {"Freetown": (-7, 0), "Mambolo": (-45, 0), "Gbomukor": (-40, -18)}.get(
            name, (7, 0))
        axes.annotate(name, (x, y), (across, up), textcoords="offset points",
                      ha="right" if across < 0 else "left", va="center", fontsize=9,
                      weight="bold", zorder=8,
                      bbox={"facecolor": "white", "alpha": 0.75, "lw": 0, "pad": 1},
                      arrowprops={"arrowstyle": "-", "color": INK, "lw": 0.8} if across < -7
                      else None)
    axes.set_xlim(left - 25, right)
    axes.set_ylim(bottom, top)
    axes.set_aspect("equal")
    axes.set_frame_on(False)
    bare(axes)
    scale_bar(axes, right - 75, bottom - 8, 50, "50 km")
    key(figure, (0.03, 1.42 / height), [
        (DRY_GROUND, None, "under 1% of the square, or none"),
        (WET_BLUES[SELDOM], None, "1 to 10% of the square"),
        (WET_BLUES[SOMETIMES], None, "10 to 40%"),
        (WET_BLUES[OFTEN], None, "40% or more"),
        (WATER_GREY, None, "mostly permanent water"),
        (STEEP, None, "mostly too steep, or hardly ever clear"),
    ])
    return figure


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--flood", action="append", default=[], type=lambda s: str(
        date.fromisoformat(s)), help="another day to look around, YYYY-MM-DD")
    p.add_argument("--figures", type=Path, metavar="FOLDER", help="draw the maps and charts too")
    a = p.parse_args(argv)

    store = D.Store()
    made = F.plan(store).recipe["years"]
    years = list(made)
    town, elsewhere = places()
    everywhere = [*town, *SECOND]
    show_places(store, years, everywhere, elsewhere)
    show_drawn(store, years, everywhere)
    show_years(store, years, town)
    show_since_1984(store, town)
    show_months(store, town)
    seen = freetown_scenes(everywhere)
    show_decoding(store, made, seen)
    show_rains(everywhere, seen, years)
    show_wettest(everywhere, seen, years)
    show_reported(everywhere, seen, years)
    show_other_towns(store, years)
    show_brightness(everywhere, seen, years)
    for flood in a.flood:
        show_flood(everywhere, seen, flood, years)
    show_seasons(elsewhere, years)
    show_left_blank(store, made)
    show_country(store, made)
    if a.figures:
        draw(store, made, town, elsewhere, seen, a.figures)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
