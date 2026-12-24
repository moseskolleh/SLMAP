#!/usr/bin/env python3
"""What radar shows of floods that are known to have happened. ROADMAP 3.7.

    python3 pipeline/flood/check_radar.py
    python3 pipeline/flood/check_radar.py --country --figures docs/radar-check

flood/wofs.py has a rule for finding water in the pictures of the radar satellite
Sentinel-1. It is written for Earth Engine, where it has never been run. This tries the
same rule on Digital Earth Africa's copy of the pictures, which needs no account, for
floods that have a date. It prints tables and decides nothing. docs/radar-check.md is
written from them.

  reported    the floods of Freetown since 2018: when the satellite came by next, and how
              much of the ground the rule called water then
  every pass  the same places, over all the passes there are
  brightness  whether the flooded places looked any different from the rest of the city
  other towns the same two for the floods of six more, which check_places.py has too
  open ground how much of a plain the rule called water at each pass in the rains, with the
              floods that were reported there among them
  the years   on how much of the plain it did so more than once in each year, in how many
              years, and at what share of all the passes. And how much of the plain a map of
              that would have to leave blank
  height      whether that water lies low enough to be water, and how much of the low land
              is under trees, which hide it
  the moon    how much water there was by the day of the moon, which is to say the tide
  Landsat     what Landsat's own pictures had of the flooded ground. And elsewhere, how
              often the rule finds water where Landsat has seen it often, seldom or never,
              and in which months
  the country only with --country: which chiefdoms had more water in a September than in
              any other, and whether those that the disaster agency named in September 2024
              are among them that year

What is not as in wofs.py
-------------------------
These pictures begin in January 2018, and a pixel is 22 m and not 10 m. The slope of the
ground has been allowed for already, in another way. They hold gamma nought: on flat
ground that is sigma nought, which wofs.py works with, divided by the cosine of the angle
at which the radar looks down. That is undone here, with one angle for a whole pass, so
that the threshold means the same. The noisy edges of the swath go by that angle too. With
--country it is the one of a square of a degree, and some ground that wofs.py would leave
out is counted.

The first run reads some 10 GB and takes about 20 minutes, and --country 30 GB and half an
hour more. 2 GB of that are kept in pipeline/work, and later runs take a quarter of an hour.
It needs 5 GB of memory. --figures needs matplotlib, which the pipeline itself does not:
pip install matplotlib.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import importlib.util
import itertools
import json
import math
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402
import towns  # noqa: E402
import web  # noqa: E402
from flood import check_places as K  # noqa: E402
from flood import water_seen as F  # noqa: E402

WORK = C.WORK / "radar-check"
BUCKET = "https://deafrica-sentinel-1.s3.af-south-1.amazonaws.com"
PRODUCT = "s1_rtc"
#: Pictures read at the same time. Most of it is waiting for the bucket.
READERS = 24
#: Minutes by which a track comes earlier or later than on another day, at most.
ON_TIME = 3
#: How often a file is tried, and the seconds between.
TRIES, WAIT = 3, 5

#: Degrees, a pixel of theirs. The files are squares of one degree.
STEP = 0.0002
#: What the file named MASK holds where the radar saw the ground. Another number is
#: ground in shadow, or behind a slope that is in front of it.
SAW = 1
#: No angle.
NOTHING = 255

#: A brightness is kept in one byte: 0 is "not seen", and then steps of a quarter of a
#: decibel from here up. The threshold falls between two steps, so nothing is lost.
LOWEST, FINE = -40.0, 0.25
#: The last step that is darker than the threshold of wofs.py.
DARK = round((C.S1_WATER_THRESHOLD_DB - LOWEST) / FINE)
#: The middle value within so many metres, as in wofs.py, against the speckle.
AROUND = 50

#: Metres from permanent water within which wet ground may be a moving shore, and metres
#: around a place, as in check_places.py.
SHORE, NEAR = K.SHORE, K.RADII[-1]
#: Days from one pass of a track to the next, with one satellite.
APART = 12
#: The rains, in which a plain is looked at, and the part of a box that a pass has to
#: cover for its square kilometres to be compared with those of another.
RAINS, COVER = range(7, 12), 0.9

#: The first mean new moon of 2000, and the days from one to the next on average (J. Meeus,
#: Astronomical Algorithms, 2nd edition, chapter 49).
NEW_MOON, MONTH = datetime(2000, 1, 6, 14, 20), 29.530588861
#: Days before a new or a full moon in which it is high tide on the lower Scarcies when
#: the satellite comes by, always at about eight minutes past seven in the evening.
TIDE = 4


# --- the grid ------------------------------------------------------------------------


@dataclass(frozen=True)
class Box:
    """A piece of the radar's grid, which is cut in degrees."""

    name: str
    west: float
    south: float
    east: float
    north: float

    @staticmethod
    def of(name: str, west: float, south: float, east: float, north: float) -> Box:
        """The box, widened to whole pixels."""
        return Box(name, *(round(f(round(v / STEP, 6)) * STEP, 4) for f, v in (
            (math.floor, west), (math.floor, south), (math.ceil, east), (math.ceil, north))))

    @staticmethod
    def around(name: str, place: K.Place, metres: float) -> Box:
        return Box.of(name, *K.around(place, metres))

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.west, self.south, self.east, self.north

    @property
    def shape(self) -> tuple[int, int]:
        return round((self.north - self.south) / STEP), round((self.east - self.west) / STEP)

    @property
    def transform(self):
        from rasterio.transform import from_origin

        return from_origin(self.west, self.north, STEP, STEP)

    @property
    def pixel(self) -> tuple[float, float]:
        """How wide and how tall a pixel is, metres."""
        middle = math.radians((self.south + self.north) / 2)
        return STEP * 111_320 * math.cos(middle), STEP * 111_132

    @property
    def km2(self) -> float:
        wide, tall = self.pixel
        return wide * tall / 1e6

    def squares(self) -> list[str]:
        """The files' squares of one degree, named for their lower left corner."""
        def corners(lo: float, hi: float) -> range:
            return range(math.floor(lo + STEP / 2), math.ceil(hi - STEP / 2))

        return [f"{'N' if y >= 0 else 'S'}{abs(y):02d}{'E' if x >= 0 else 'W'}{abs(x):03d}"
                for y in corners(self.south, self.north) for x in corners(self.west, self.east)]

    def away(self, place: K.Place):
        """Metres from the place, for each pixel."""
        import numpy as np

        rows, columns = self.shape
        lng = self.west + (np.arange(columns) + 0.5) * STEP
        lat = self.north - (np.arange(rows) + 0.5) * STEP
        east = (lng - place.lng) * 111_320 * math.cos(math.radians(place.lat))
        return np.hypot(east[None], ((lat - place.lat) * 111_132)[:, None])


# --- the passes -----------------------------------------------------------------------


@dataclass(frozen=True)
class Pass:
    """Once that the satellite came by."""

    #: To the minute, UTC, which is also the time in Sierra Leone.
    when: str
    #: Northwards, which is in the evening. Southwards is in the morning.
    rising: bool
    #: Which of its tracks, or 0 where the record does not say.
    track: int
    #: Its pictures, by their names up to the band, and the bucket's mark for each.
    pictures: tuple[tuple[str, str], ...]

    @property
    def day(self) -> date:
        return date.fromisoformat(self.when[:10])


def pictures(store: D.Store, square: str) -> dict[str, dict]:
    """Every picture of a square, by its name up to the band. The bucket is asked each
    time which there are; what is in their records is kept."""
    files = store.etags(f"{PRODUCT}/{square}/")
    marks = {key.removesuffix("_VV.tif"): mark for key, mark in files.items()
             if key.endswith("_VV.tif")}
    path = WORK / "records" / f"{square}.json"
    known = json.loads(path.read_text()) if path.exists() else {}

    def record(name: str) -> dict:
        if known.get(name, {}).get("mark") == marks[name]:
            return known[name]
        p = json.loads(web.get(f"{store.base}/{name}_metadata.json"))["properties"]
        return {"mark": marks[name], "when": p["datetime"][:16],
                "rising": p["sat:orbit_state"] == "ascending",
                "track": p.get("sat:relative_orbit") or 0}

    with ThreadPoolExecutor(READERS) as pool:
        out = dict(zip(marks, pool.map(record, marks), strict=True))
    if out != known:
        K.keep(path, lambda f: f.write(json.dumps(out).encode()))
    return out


def passes(store: D.Store, box: Box) -> list[Pass]:
    """Every pass that has a picture of the box, or of a part of it, oldest first."""
    every = [(name, p) for square in box.squares()
             for name, p in pictures(store, square).items()]
    known = {(minute(p), p["track"]) for _, p in every if p["track"]}
    found: dict[tuple, list] = {}
    for name, p in every:
        track = p["track"] or track_at(minute(p), known)
        found.setdefault((p["when"][:10], p["rising"], track), []).append(
            (p["when"], name, p["mark"]))
    return sorted((Pass(min(mine)[0], rising, track, tuple((n, m) for _, n, m in sorted(mine)))
                   for (_, rising, track), mine in found.items()),
                  key=lambda one: (one.day, one.rising, one.track))


def minute(p: dict) -> int:
    """The minute of the day that a picture was taken in."""
    return 60 * int(p["when"][11:13]) + int(p["when"][14:16])


def track_at(at: int, known: set[tuple[int, int]]) -> int:
    """The records of some passes of 2026 have no number for the track. A track comes by at
    the same time of the day, and the next one seven minutes earlier or later. 0 if none of
    the `known` ones does so within ON_TIME."""
    near = min(((abs(at - when), track) for when, track in known), default=(math.inf, 0))
    return near[1] if near[0] <= ON_TIME else 0


# --- one pass over a box ---------------------------------------------------------------


def steps(power, angle: float):
    """Gamma nought, in power, as steps of sigma nought. Where there is none, 0."""
    import numpy as np

    with np.errstate(divide="ignore", invalid="ignore"):
        db = 10 * np.log10(power * math.cos(math.radians(angle)))
    out = np.zeros(power.shape, np.uint8)
    seen = np.isfinite(db)
    out[seen] = 1 + np.clip(np.floor((db[seen] - LOWEST) / FINE), 0, 254)
    return out


def power_of(brightness):
    """Back again: the middle of the step, in power, and nan where it is 0."""
    import numpy as np

    db = LOWEST + (np.arange(256) - 0.5) * FINE
    table = (10 ** (db / 10)).astype(np.float32)
    table[0] = np.nan
    return table[brightness]


def address(store: D.Store, key: str) -> str:
    return f"/vsicurl/{store.base}/{key}"


def patiently(do):
    """What `do` gives. A connection that breaks off looks like a file that is broken, so
    it is tried again. Nothing is kept of a file that was closed, or the second try would
    find the same."""
    import rasterio

    for left in reversed(range(TRIES)):
        try:
            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="5",
                              GDAL_HTTP_RETRY_DELAY="2", CPL_VSIL_CURL_NON_CACHED="/vsicurl/"):
                return do()
        except rasterio.errors.RasterioIOError:
            if not left:
                raise
            time.sleep(WAIT)


def cut(store: D.Store, box: Box, name: str, band: str, nothing: float, thin: int = 1,
        path: Path | None = None):
    """The box out of one file, `nothing` where the file does not reach, and with `thin`
    only every so many pixels. `path` is where the file is, if it has been fetched."""
    import rasterio
    from rasterio.windows import Window

    with rasterio.open(path or address(store, f"{name}_{band}.tif")) as src:
        column = (box.west - src.transform.c) / STEP
        row = (src.transform.f - box.north) / STEP
        if (abs(src.transform.a - STEP) > 1e-9 or abs(src.transform.e + STEP) > 1e-9
                or max(abs(column - round(column)), abs(row - round(row))) > 0.01):
            raise D.DEAfricaError(f"{name} is not on the grid of the others: "
                                  f"{tuple(src.transform)[:6]}")
        rows, columns = box.shape
        return src.read(1, window=Window(round(column), round(row), columns, rows),
                        boundless=True, fill_value=nothing,
                        out_shape=(max(1, rows // thin), max(1, columns // thin)))


def read(store: D.Store, box: Box, one: Pass, whole: bool = False):
    """(brightness in steps, the angle at which the radar looked down). The pictures of a
    pass overlap a little, and the first that saw a pixel has it. For a large box it is
    quicker to fetch the `whole` file than to read it piece by piece."""
    import numpy as np

    power, angles = np.full(box.shape, np.nan, np.float32), []
    for name, _ in one.pictures:
        saw = cut(store, box, name, "MASK", 0) == SAW
        if not saw.any():
            continue
        with tempfile.TemporaryDirectory() as folder:
            path = (web.download(f"{store.base}/{name}_VV.tif", Path(folder) / "VV.tif")
                    if whole else None)
            vv = cut(store, box, name, "VV", float("nan"), path=path)
        new = saw & np.isnan(power) & (vv > 0)
        power[new] = vv[new]
        angle = cut(store, box, name, "ANGLE", NOTHING, thin=8)
        angles.append(angle[angle != NOTHING])
    if not angles or not sum(a.size for a in angles):
        return np.zeros(box.shape, np.uint8), float("nan")
    angle = float(np.median(np.concatenate(angles)))
    return steps(power, angle), angle


def looks(store: D.Store, box: Box, wanted: list[Pass]):
    """(pass, brightness, angle) for each, oldest first. What was read is kept, a file
    for each pass, so that only new ones are read the next time."""
    import numpy as np

    where = WORK / f"{box.name}_{'_'.join(f'{side:.4f}' for side in box.bounds)}"
    kept = {}
    for one in wanted:
        mark = hashlib.sha256(json.dumps(one.pictures).encode()).hexdigest()[:12]
        kept[one] = where / f"{one.when[:10]}-{'evening' if one.rising else 'morning'}-{mark}.npz"

    def fetch(one: Pass):
        brightness, angle = patiently(lambda: read(store, box, one))
        K.keep(kept[one], lambda f: np.savez_compressed(f, brightness=brightness, angle=angle))

    with ThreadPoolExecutor(READERS) as pool:
        list(pool.map(fetch, [one for one in wanted if not kept[one].exists()]))
    for one in wanted:
        with np.load(kept[one]) as z:
            brightness, angle = z["brightness"], float(z["angle"])
        # The edges of the swath are noise, and as dark as water.
        if C.S1_EDGE_MIN_ANGLE < angle < C.S1_EDGE_MAX_ANGLE:
            yield one, brightness, angle


def is_water(brightness, box: Box):
    """The rule of wofs.py: the middle value within AROUND metres is darker than the
    threshold. That is so when more than half of what was seen there is."""
    import numpy as np

    seen = brightness > 0
    dark = seen & (brightness <= DARK)
    return seen & D.adds_up(2 * dark.astype(np.int8) - seen, AROUND, *box.pixel, 1)


# --- the ground ------------------------------------------------------------------------


def lay(box: Box, frame: D.Frame, array, nothing):
    """An array of Digital Earth Africa's grid of 30 m, on the radar's pixels."""
    import numpy as np
    from rasterio.warp import Resampling, reproject

    out = np.full(box.shape, nothing, np.float32)
    reproject(array.astype(np.float32), out, src_transform=frame.transform, src_crs=D.CRS,
              dst_transform=box.transform, dst_crs="EPSG:4326", resampling=Resampling.nearest,
              init_dest_nodata=False)
    return out


def landsat(store: D.Store, years: list[str], box: Box):
    """(share of the clear views that were water, percent, and -1 where there are too few;
    True where that is a river, a lake or the sea), as the layer on the map has it."""
    import numpy as np

    tiles = D.tiles_over(box.bounds)
    frame = D.Frame.of(tiles)
    percent = np.full(frame.shape, -1, np.float32)
    for tile in tiles:
        if D.land(D.Frame.of([tile])).any():
            p, enough, _ = F.judge(*K.tile_sums(store, tile, tuple(years)))
            percent[frame.place(tile)] = np.where(enough, p, -1)
    percent = lay(box, frame, percent, -1)
    return percent, percent >= F.top()


def inside(box: Box, shapes):
    """True within the shapes."""
    from rasterio.features import rasterize

    return rasterize(shapes, box.shape, transform=box.transform).astype(bool)


def ground(box: Box, permanent, shapes=None):
    """True for the land away from the sea and from permanent water: of the country, or
    of the shapes."""
    country = inside(box, fields.outline())
    ashore = country & ~K.within(permanent | ~country, SHORE, *box.pixel)
    return ashore if shapes is None else ashore & inside(box, shapes)


def moon(when: str) -> float:
    """Days until the next new or full moon, good to an hour. Meeus' largest terms: the moon
    and the earth do not go round at an even pace."""
    now = (datetime.fromisoformat(when) - NEW_MOON) / timedelta(days=1)
    halves = math.floor(2 * now / MONTH) - 1
    while True:
        k = halves / 2
        sun, moon, node = (math.radians(a + b * k) for a, b in (
            (2.5534, 29.1053567), (201.5643, 385.81693528), (160.7108, 390.67050284)))
        then = (MONTH * k - 0.4067 * math.sin(moon) + 0.1727 * math.sin(sun)
                + 0.0161 * math.sin(2 * moon) + 0.0104 * math.sin(2 * node)
                + 0.0074 * math.sin(moon - sun) - 0.0051 * math.sin(moon + sun))
        if then > now:
            return then - now
        halves += 1


# --- towns ------------------------------------------------------------------------------

#: Further places in Freetown that the reports name. The positions are OpenStreetMap's.
NAMED = tuple(K.Place(*place) for place in (
    ("quay", "Cline Town, the quay", -13.2129, 8.4921),
    ("bottom-oku", "Bottom Oku, Wellington", -13.1607, 8.4513),
    ("kaningo", "Kaningo", -13.2642, 8.4485),
    ("brima-lane", "Brima Lane", -13.1795, 8.4654),
    ("congo-town", "Congo Town", -13.2550, 8.4809),
    ("dundas-street", "Dundas Street", -13.2396, 8.4784),
    ("tengbeh-town", "Tengbeh Town", -13.2544, 8.4724),
    ("kanikay", "Kanikay", -13.2056, 8.4877),
    ("pademba-road", "Pademba Road", -13.2364, 8.4770),
    ("connaught", "Connaught Hospital", -13.2378, 8.4887),
    ("portee", "Portee", -13.1741, 8.4648),
    ("old-road", "Texaco, Old Road", -13.1831, 8.4688),
    ("mellon-street", "Upper Mellon Street", -13.1747, 8.4511),
    ("new-england", "New England Ville", -13.2376, 8.4658),
    ("portor", "Portor, Juba", -13.2757, 8.4437),
    ("bonga-town", "Bonga Town", -13.2515, 8.4825),
    ("cain-water", "Cain Water", -13.2742, 8.4628),
    ("easton-street", "Easton Street", -13.2190, 8.4876),
))

#: The floods of Freetown since the radar pictures begin, by day, and the places that the
#: reports name: ids in data/places-freetown.json, of check_places.SECOND, or of the above.
#: They are the ones we found. docs/radar-check.md has a source for each.
FLOODS: dict[str, tuple[str, ...]] = {
    "2019-08-02": ("kroo-bay", "susans-bay", "culvert", "culvert-paper", "quay", "bottom-oku",
                   "kaningo"),
    "2022-07-09": ("brima-lane",),
    "2022-08-14": ("kroo-bay", "culvert", "culvert-paper"),
    "2022-08-15": ("congo-town",),
    "2022-08-28": ("kroo-bay", "susans-bay", "culvert", "culvert-paper", "kaningo",
                   "dundas-street", "tengbeh-town", "kanikay"),
    "2023-05-10": ("pademba-road",),
    "2023-08-14": ("connaught",),
    "2024-04-22": ("portee",),
    "2024-07-21": ("pademba-road",),
    "2024-10-24": ("old-road", "mellon-street"),
    "2025-07-23": ("new-england",),
    "2025-07-31": ("kroo-bay",),
    "2026-05-23": ("susans-bay",),
    "2026-08-03": ("juba", "portor", "bonga-town", "cain-water"),
}
#: A street that was under water for so long that the satellite came by in that time, by its
#: first day and its last. The report is of the last day, and says "the past two weeks".
STOOD = ("easton-street", "2026-05-29", "2026-06-12")


#: Hours after the beginning of the day of a flood within which a pass is one of the same
#: day or of the day after.
SAME = 48


@functools.cache
def city_places() -> tuple[K.Place, ...]:
    town, _ = K.places()
    return (*town, *K.SECOND, *NAMED)


def city_box() -> Box:
    from rasterio.features import bounds

    each = [bounds(shape) for shape in fields.districts(C.WOFS_LEFT_OUT)]
    return Box.of("freetown", min(b[0] for b in each), min(b[1] for b in each),
                  max(b[2] for b in each), max(b[3] for b in each))


@dataclass
class Survey:
    """What the rule made of a town, pass by pass."""

    box: Box
    #: By place, and by the names below: the pixels.
    zones: dict[str, object]
    passes: list[Pass]
    #: By zone, for each pass: how many pixels had which brightness, by its step, and how
    #: many the rule called water.
    steps: dict[str, object]
    wet: dict[str, object]
    #: For each pixel, on how many passes it was seen, and called water.
    often: object
    water: object

    def seen(self, zone: str):
        """How many of its pixels each pass saw."""
        return self.steps[zone][:, 1:].sum(axis=1)

    def bright(self, zone: str):
        """How bright the zone was as a whole, decibels."""
        import numpy as np

        power = power_of(np.arange(1, 256))
        with np.errstate(divide="ignore", invalid="ignore"):
            return 10 * np.log10(self.steps[zone][:, 1:] @ power / self.seen(zone))

    def darker(self, zone: str, db: float):
        """What part of its pixels was darker, each taken by itself."""
        import numpy as np

        last = round((db - LOWEST) / FINE)
        return self.steps[zone][:, 1:last + 1].sum(axis=1) / np.maximum(self.seen(zone), 1)


#: All the land of a town, what of it lies within NEAR of its middle, and what of it is mostly
#: built on. In Freetown the ground of that kind that is in none of the places, to compare them
#: with, the water around it, to see whether the rule finds water at all, and the land beside
#: that, which is not counted.
ALL, MIDDLE, HOUSES, REST, SEA, STRIP = (
    "the town", "the middle", "the houses", "the rest", "the sea", "the shore")
#: Metres from a place within which the open sea shows whether the rule found water there.
SEAWARD = 2000


def survey(store: D.Store, box: Box, zones: dict[str, object]) -> Survey:
    import numpy as np

    found, steps, wet = [], {z: [] for z in zones}, {z: [] for z in zones}
    often, called = (np.zeros(box.shape, np.uint16) for _ in range(2))
    for one, brightness, _ in looks(store, box, passes(store, box)):
        if (brightness[zones[ALL]] > 0).mean() < COVER:
            continue
        water = is_water(brightness, box)
        found.append(one)
        often += brightness > 0
        called += water
        for name, zone in zones.items():
            steps[name].append(np.bincount(brightness[zone], minlength=256))
            wet[name].append(int(water[zone].sum()))
    return Survey(box, zones, found, {z: np.array(v) for z, v in steps.items()},
                  {z: np.array(v) for z, v in wet.items()}, often, called)


@functools.cache
def footprint() -> tuple[towns.Footprint, Path]:
    """The map of built-up ground, and where its files are kept."""
    built = towns.Footprint()
    return built, C.WORK / "towns" / built.fingerprint()


def built_on(box: Box, least: float = towns.BUILT / 2):
    """True where more than `least` of the ground is built on: most of it, or with 0 any."""
    houses, work = footprint()
    frame = D.Frame.of(D.tiles_over(box.bounds))
    return lay(box, frame, houses.built(frame, work), 0) > least


def in_a_town(box: Box):
    """True where the map leaves the ground blank as a town or a larger village."""
    houses, work = footprint()
    frame = D.Frame.of(D.tiles_over(box.bounds))
    return lay(box, frame, houses.over(frame, work), 0) > 0


def freetown(store: D.Store, years: list[str]) -> Survey:
    import numpy as np

    box = city_box()
    _, permanent = landsat(D.Store(), years, box)
    city = fields.districts(C.WOFS_LEFT_OUT)
    land = ground(box, permanent, city)
    zones = {p.id: land & (box.away(p) <= NEAR) for p in city_places()}
    zones[REST] = land & built_on(box) & ~np.any(list(zones.values()), axis=0)
    zones[SEA] = permanent & ~K.within(~permanent, SHORE, *box.pixel)
    zones[STRIP] = inside(box, fields.outline()) & inside(box, city) & ~permanent & ~land
    return survey(store, box, {ALL: land, **zones})


def another(store: D.Store, years: list[str], town: K.Town) -> Survey:
    """Its land is what the map leaves blank as a town."""
    place = K.from_osm()[town.osm]
    box = Box.around(town.osm, place, town.reach)
    _, permanent = landsat(D.Store(), years, box)
    land = ground(box, permanent) & in_a_town(box)
    return survey(store, box, {ALL: land, MIDDLE: land & (box.away(place) <= NEAR),
                               HOUSES: land & built_on(box)})


def days_since(flood: str, one: Pass) -> float:
    """From the beginning of the flood's day to the pass."""
    return (datetime.fromisoformat(one.when) - datetime.fromisoformat(flood)) / timedelta(days=1)


def next_pass(city: Survey, flood: str) -> tuple[int, float]:
    """(which pass came first after the flood's day began, days after that)."""
    for i, one in enumerate(city.passes):
        if (after := days_since(flood, one)) >= 0:
            return i, after
    raise ValueError(f"no pass after {flood}")


def name_of(zone: str) -> str:
    return next((p.name for p in city_places() if p.id == zone),
                "all of Freetown" if zone == ALL else zone)


def evenings(city: Survey) -> list[int]:
    """The passes of the track that nearly all are of. Another one looks from another
    side, and everything has another brightness."""
    return [i for i, one in enumerate(city.passes) if one.rising]


def show_reported(store: D.Store, city: Survey) -> None:
    rows, known = [], {p.id: p for p in city_places()}
    for flood, places in FLOODS.items():
        i, after = next_pass(city, flood)
        [(_, brightness, _)] = looks(store, city.box, [city.passes[i]])
        water = is_water(brightness, city.box)
        for zone in (*places, ALL, SEA):
            seen, wet, beside, sea = city.seen(zone), city.wet[zone], "", ""
            if zone in known:
                away = city.box.away(known[zone])
                beside = (water & city.zones[STRIP] & (away <= NEAR)).sum()
                near = city.zones[SEA] & (away <= SEAWARD) & (brightness > 0)
                sea = f"{water[near].mean():.0%}" if near.any() else ""
            rows.append([flood, name_of(zone), city.passes[i].when.replace("T", " "),
                         f"{after:.1f}", seen[i], wet[i], f"{wet.sum() / seen.sum():.2%}",
                         beside, sea])
    K.table(f"The floods of Freetown since 2018, and the first pass after each. Land within "
            f"{NEAR} m of the place and over {SHORE} m from permanent water",
            ["flood", "place", "pass (UTC)", "days after the day began", "pixels seen",
             "called water", "share called water over all passes",
             f"called water there on the {SHORE} m along the shore, which are not counted",
             f"share of the sea within {SEAWARD // 1000} km that was called water"], rows)
    place, first, last = STOOD
    seen, wet = city.seen(place), city.wet[place]
    K.table(f"The passes while {name_of(place)} was under water, from {first} to {last} or so. "
            f"On any pass at all the rule called {wet.max()} of its pixels water at most",
            ["pass (UTC)", "pixels seen", "called water"],
            [[one.when.replace("T", " "), seen[i], wet[i]]
             for i, one in enumerate(city.passes) if first <= one.when[:10] <= last])


def how_far(store: D.Store, here: Survey, place: K.Place, one: Pass) -> str:
    """The middle one of the distances of a pass's water from the middle of the town."""
    import numpy as np

    [(_, brightness, _)] = looks(store, here.box, [one])
    water = is_water(brightness, here.box) & here.zones[ALL]
    return f"{np.median(here.box.away(place)[water]) / 1000:.1f}" if water.any() else ""


def show_towns(store: D.Store, years: list[str]) -> None:
    floods, every = [], []
    for town in K.TOWNS:
        here, place = another(store, years, town), K.from_osm()[town.osm]
        for flood in town.floods:
            i, _ = next_pass(here, flood)
            # A flood that was reported on this day may have been there the evening before.
            for j in (i - 1, i) if flood in town.posted else (i,):
                one = here.passes[j]
                floods.append([place.name, flood, one.when.replace("T", " "),
                               f"{days_since(flood, one):.1f}", here.seen(ALL)[j],
                               here.wet[ALL][j], how_far(store, here, place, one),
                               here.wet[HOUSES][j], here.seen(MIDDLE)[j], here.wet[MIDDLE][j]])
        n, day = max((int(n), one.day) for n, one in zip(here.wet[ALL], here.passes, strict=True)
                     if one.day.month in RAINS)
        row = [place.name, f"{town.reach // 1000} km", f"{n} on {day}" if n else 0,
               len(here.passes)]
        for zone in (ALL, MIDDLE):
            water = here.water[here.zones[zone]]
            row += [water.size, int((water == 0).sum()),
                    f"{here.wet[zone].sum() / here.seen(zone).sum():.2%}"]
        every.append(row)
    what = "the ground that the map leaves blank as a town"
    K.table(f"The floods of other towns, and the first pass after each: {what}. Where a report "
            f"does not say on which day it flooded, the last pass before it too",
            ["town", "flood", "pass (UTC)", "days after the day began", "pixels seen",
             "called water", "half of them within so many km of the middle",
             "of them where most of the ground is built on",
             f"seen within {NEAR} m of the middle",
             "called water there"], floods)
    K.table(f"All the passes over them: {what}",
            ["town", "within", "called water at most, on a pass from July to November", "passes",
             "pixels", "never water", "share called water",
             f"pixels within {NEAR} m of the middle", "never water there",
             "share called water there"], every)


def show_every_pass(city: Survey) -> None:
    import numpy as np

    first, last = city.passes[0], city.passes[-1]
    many = evenings(city)
    print(f"\n{len(city.passes)} passes over Freetown from {first.day} to {last.day}, "
          f"{len(many)} of them in the evening. A pixel is {city.box.pixel[0]:.0f} m by "
          f"{city.box.pixel[1]:.0f} m.")
    gaps = np.diff([city.passes[i].day.toordinal() for i in many])
    print(f"Days from one evening pass to the next: {int(np.median(gaps))} as a rule, "
          f"{gaps.max()} at most.")
    share = 100 * city.water / np.maximum(city.often, 1)
    rows = []
    for name, zone in city.zones.items():
        s = share[zone & (city.often >= C.MIN_VALID_OBSERVATIONS)]
        db = city.bright(name)[many]
        rows.append([name_of(name), s.size, int((s == 0).sum()), int((s > K.MISTAKES).sum()),
                     int((s >= K.WET).sum()), int((s > 100 * C.EXPOSURE_THRESHOLD).sum()),
                     f"{s.max(initial=0):.1f}%", f"{np.nanmedian(db):.1f}",
                     f"{np.nanpercentile(db, 5):.1f} to {np.nanpercentile(db, 95):.1f}"])
    K.table(f"Every pass: how often the rule called a pixel water. It does below "
            f"{C.S1_WATER_THRESHOLD_DB:.0f} dB",
            ["place", "pixels", "never", f"in over {K.MISTAKES}%", f"in {K.WET}% or more",
             f"in over {C.EXPOSURE_THRESHOLD:.0%}", "highest share", "brightness, dB",
             "on nine evenings in ten"], rows)


def same_evening(city: Survey) -> list[tuple[str, int, str]]:
    """(flood, which pass, place) for the floods that a pass followed within SAME hours."""
    many = evenings(city)
    found = ((flood, *next_pass(city, flood)) for flood in FLOODS)
    return [(flood, i, place) for flood, i, after in found
            if i in many and 24 * after < SAME for place in FLOODS[flood]]


def show_brightness(city: Survey) -> None:
    """Rain wets the whole city, and a flood only some of it."""
    import numpy as np

    many = evenings(city)
    usual = {name: np.nanmedian(city.bright(name)[many]) for name in city.zones}
    rows = []
    for flood, i, place in same_evening(city):
        here, rest = city.bright(place) - usual[place], city.bright(REST) - usual[REST]
        apart = (here - rest)[many]
        mine = here[i] - rest[i]
        rows.append([flood, name_of(place), f"{here[i]:+.1f}", f"{rest[i]:+.1f}", f"{mine:+.1f}",
                     f"{np.nanstd(apart):.1f}",
                     f"{int((np.abs(apart) > abs(mine)).sum())} of {len(many)}"])
    K.table("The evenings of the floods: brighter or darker than usual there, decibels",
            ["flood", "place", "the place", f"built-up ground in {REST} of the city",
             "the difference", "its spread over all evenings", "evenings with a larger one"], rows)


#: Other thresholds, decibels, to see whether one of them would have found the floods.
OTHERS = (-16, -14, -12, -10, -8)


def show_other_thresholds(city: Survey) -> None:
    import numpy as np

    many, rows = evenings(city), []
    for flood, i, place in same_evening(city):
        rows.append([flood, name_of(place), *(
            f"{city.darker(place, db)[i]:.1%} ({np.median(city.darker(place, db)[many]):.1%})"
            for db in OTHERS)])
    K.table("The same evenings: the part of the place that was darker than another threshold, "
            "each pixel by itself. In brackets, on the middle one of all evenings",
            ["flood", "place", *(f"{db} dB" for db in OTHERS)], rows)


# --- open ground --------------------------------------------------------------------------


@dataclass(frozen=True)
class Plain:
    """Open ground, and the floods that were reported on it: the days between which each
    was there, by the reports and not by the pictures. docs/radar-check.md has them."""

    box: Box
    name: str
    floods: tuple[tuple[str, str], ...]
    #: Which of Landsat's pictures are of it, as in check_places.py, to look at them too.
    landsat: str = ""
    #: The tide covers some of it.
    tidal: bool = False
    #: Its districts by their codes, to count each by itself, where a report names only one.
    districts: tuple[str, ...] = ()


PLAINS = (
    Plain(Box.of("scarcies", -13.32, 8.66, -12.80, 9.16), "the lower Scarcies",
          (("2024-08-31", "2024-09-23"),), K.WEST, tidal=True),
    Plain(Box.of("sewa", -12.10, 7.05, -11.45, 7.50), "the lower Sewa and Waanje",
          (("2019-08-01", "2019-08-31"), ("2022-09-03", "2022-09-05"),
           ("2024-08-31", "2024-09-23"), ("2025-08-25", "2025-09-05")), K.SOUTH,
          districts=("SL0302", "SL0304")),
    Plain(Box.of("taia", -12.16, 8.10, -11.92, 8.30), "the Taia at Taiama",
          (("2024-08-16", "2024-09-23"),)),
    Plain(Box.of("daru", -10.95, 7.90, -10.75, 8.09), "the Moa at Daru",
          (("2019-08-01", "2019-08-31"), ("2024-09-13", "2024-09-22"))),
)


@dataclass
class Rains:
    """What the rule called water on a plain in the rains, pass by pass."""

    plain: Plain
    land: object
    percent: object
    passes: list[Pass]
    #: For each pass, True where land was called water, eight pixels to a byte.
    wet: list

    def water(self, i: int):
        import numpy as np

        rows, columns = self.land.shape
        return np.unpackbits(self.wet[i], count=rows * columns).reshape(rows, columns).astype(bool)

    def km2(self, i: int) -> float:
        import numpy as np

        return float(np.bitwise_count(self.wet[i]).sum()) * self.plain.box.km2

    def times(self, some: list[int]):
        """On how many of these passes each pixel was water."""
        import numpy as np

        out = np.zeros(self.land.shape, np.uint16)
        for i in some:
            out += self.water(i)
        return out

    def high_tide(self, i: int) -> bool:
        return self.plain.tidal and moon(self.passes[i].when) <= TIDE

    def during(self, flood: tuple[str, str]) -> list[int]:
        """The passes of a flood, or the first one after it if there was none."""
        first, last = flood
        since = [i for i, one in enumerate(self.passes) if one.when[:10] >= first]
        if not since:
            raise ValueError(f"no pass after {first}")
        return [i for i in since if self.passes[i].when[:10] <= last] or since[:1]

    def usual(self, flood: tuple[str, str]) -> list[int]:
        """The passes of the same months in the years without a flood in the list, but for
        the high tides."""
        months = {self.passes[i].day.month for i in self.during(flood)}
        years = {first[:4] for first, _ in self.plain.floods}
        return [i for i, one in enumerate(self.passes)
                if one.day.month in months and one.when[:4] not in years
                and not self.high_tide(i)]

    def flooded(self, flood: tuple[str, str]):
        """Ground that was water at two or more of the passes of the flood, or at the only
        one, and hardly ever at the usual ones."""
        then, usual = self.during(flood), self.usual(flood)
        return ((self.times(then) >= min(2, len(then)))
                & (self.times(usual) < 0.05 * len(usual)))

    def every_twelfth_day(self) -> list[int]:
        """The passes, no two of them closer than that. In 2026 there are twice as many as
        before, and ground has twice the chances to be seen wet."""
        out: list[int] = []
        for i, one in enumerate(self.passes):
            if not out or (one.day - self.passes[out[-1]].day).days >= APART:
                out.append(i)
        return out

    def years(self) -> dict[str, object]:
        """For each year, the ground that was water at two passes of the rains or more, high
        tides left out."""
        out: dict[str, list[int]] = {one.when[:4]: [] for one in self.passes}
        for i in self.every_twelfth_day():
            if not self.high_tide(i):
                out[self.passes[i].when[:4]].append(i)
        return {year: self.times(some) >= 2 for year, some in out.items()}


def in_the_rains(store: D.Store, years: list[str], plain: Plain) -> Rains:
    import numpy as np

    percent, permanent = landsat(D.Store(), years, plain.box)
    land = ground(plain.box, permanent)
    out = Rains(plain, land, percent, [], [])
    wanted = [one for one in passes(store, plain.box) if one.day.month in RAINS]
    for one, brightness, _ in looks(store, plain.box, wanted):
        if (brightness[land] > 0).mean() >= COVER:
            out.passes.append(one)
            out.wet.append(np.packbits(is_water(brightness, plain.box) & land))
    return out


def then_and_usual(rains: Rains, flood: tuple[str, str], km2: list[float]) -> list:
    """What each pass of a flood had, and what the usual ones had."""
    import numpy as np

    rest = np.array([km2[i] for i in rains.usual(flood)])
    return [", ".join(f"{km2[i]:.1f} on {rains.passes[i].day}" for i in rains.during(flood)),
            rest.size, f"{np.median(rest):.1f}", f"{np.percentile(rest, 90):.1f}",
            f"{rest.max():.1f}"]


#: The heads of its columns.
THEN_AND_USUAL = ["km² at each pass then", "usual passes", "km² in the middle",
                  "nine in ten below", "at most"]


def show_plain(rains: Rains) -> None:
    plain, km2 = rains.plain, [rains.km2(i) for i in range(len(rains.passes))]
    print(f"\n{plain.name}: {rains.land.sum() * plain.box.km2:,.0f} km² of land over {SHORE} m "
          f"from permanent water, and {len(rains.passes)} passes from July to November.")
    by_year: dict[str, list[str]] = {}
    for i, one in enumerate(rains.passes):
        mark = "*" if rains.high_tide(i) else ""
        by_year.setdefault(one.when[:4], []).append(
            f"{one.day.day}/{one.day.month}: {km2[i]:.0f}{mark}")
    star = f". A star: {TIDE} days or less before a new or a full moon" if plain.tidal else ""
    K.table(f"Square kilometres of land that the rule called water on {plain.name}, by the day of "
            f"the pass{star}", ["year", "passes"],
            [[year, ", ".join(v)] for year, v in by_year.items()])
    rows = []
    for flood in plain.floods:
        percent = rains.percent[rains.flooded(flood)]
        rows.append([" to ".join(flood), *then_and_usual(rains, flood, km2),
                     f"{percent.size * plain.box.km2:.1f}",
                     *(f"{part.mean():.0%}" if part.size else "-"
                       for part in (percent == 0, percent >= K.WET))])
    less = ", high tides left out" if plain.tidal else ""
    K.table(f"The floods reported there, and the same months in the years without one{less}. "
            f"Flooded: water at two passes of the flood or more, or at the only one, and at "
            f"fewer than 5% of the usual ones",
            ["flood", *THEN_AND_USUAL, "km² flooded", "Landsat has it as never wet",
             f"and as wet in {K.WET}% of its clear views or more"], rows)
    if plain.districts:
        show_districts(rains)
    print(f"\nThe passes with the most{less}: "
          + ", ".join(f"{rains.passes[i].day} {km2[i]:.1f}" for i in sorted(
              (i for i in range(len(km2)) if not rains.high_tide(i)), key=lambda i: -km2[i])[:8]))


def district_names() -> dict[str, str]:
    """The names of the districts by their codes."""
    return {f["properties"]["pcode"]: f["properties"]["name"] for f in
            json.loads((C.DATA / "sle-adm2.geojson").read_text())["features"]}


def show_districts(rains: Rains) -> None:
    """The same floods in each district by itself. A report that names one says nothing of
    the other."""
    box, rows = rains.plain.box, []
    for code in rains.plain.districts:
        mine = inside(box, fields.districts([code]))
        km2 = [float((rains.water(i) & mine).sum()) * box.km2 for i in range(len(rains.passes))]
        rows += [[" to ".join(flood), district_names()[code], *then_and_usual(rains, flood, km2)]
                 for flood in rains.plain.floods]
    K.table("The same by district", ["flood", "district", *THEN_AND_USUAL], rows)


def blank(rains: Rains, ever) -> dict[str, object]:
    """The ground that a map of the years would leave blank, by the reason. `ever` is where
    the radar had water in some year. Where it had none, there may have been some all the
    same: under trees and beside houses, which hide it, and where Landsat has seen it. The
    houses come last, so that their share is what would have been told of villages."""
    out, rest, box = {}, rains.land, rains.plain.box
    for why, there in (("a town or a larger village", in_a_town(box)),
                       ("under trees", ~ever & under_trees(box)),
                       ("water that only Landsat has seen", ~ever & (rains.percent >= K.WET)),
                       (f"a house within {AROUND} m",
                        ~ever & K.within(built_on(box, 0), AROUND, *box.pixel))):
        out[why], rest = rest & there, rest & ~there
    return out


def villages(box: Box):
    """True on the pixels that have the point of a village, by OpenStreetMap."""
    import numpy as np

    out = np.zeros(box.shape, bool)
    for place in K.rows_of("places-osm.json"):
        lng, lat = place["lng"], place["lat"]
        if (place["kind"] == "village" and box.west < lng < box.east
                and box.south < lat < box.north):
            out[int((box.north - lat) / STEP), int((lng - box.west) / STEP)] = True
    return out


def show_years(rains: Rains) -> None:
    """How often is ground flooded: in how many years, and at what share of the passes?"""
    import numpy as np

    plain, years = rains.plain, rains.years()
    size, reported = plain.box.km2, {first[:4] for first, _ in plain.floods}
    K.table(f"Ground that was water at two passes of the rains or more on {plain.name}"
            f"{', high tides left out' if plain.tidal else ''}",
            ["year", "km²", "a flood that we looked for"],
            [[year, f"{wet.sum() * size:.1f}", "yes" if year in reported else ""]
             for year, wet in years.items()])
    many = np.sum([wet.astype(np.uint8) for wet in years.values()], axis=0)
    K.table("In how many of the years", ["years", "km²"],
            [[n, f"{(many == n).sum() * size:.1f}"] for n in range(1, len(years) + 1)])
    without = blank(rains, many > 0)
    known, points = rains.land & ~np.any(list(without.values()), axis=0), villages(plain.box)
    K.table("What a map of that would say of this land, and of the villages on it by their points",
            ["", "km²", "share of the land", f"villages, of {(points & rains.land).sum()}"],
            [[what, f"{there.sum() * size:.1f}", f"{there.sum() / rains.land.sum():.1%}",
              (points & there).sum()]
             for what, there in (("in one year or more", known & (many > 0)),
                                 ("in none", known & (many == 0)),
                                 *((f"blank: {why}", there) for why, there in without.items()))])
    beside = points & inside(plain.box, fields.outline()) & ~rains.land
    print(f"\nVillages with their point within {SHORE} m of permanent water or of the border, "
          f"which is blank too: {beside.sum()}.")
    ours, theirs = rains.land & (many > 0), rains.land & (rains.percent >= K.WET)
    if ours.any() and theirs.any():
        print(f"\nLandsat has water in {K.WET}% of its clear views or more on "
              f"{theirs.sum() * size:.0f} km² of this land. On {(many[theirs] == 0).mean():.0%} "
              f"of that the radar has none in any year. What the radar has in some year Landsat "
              f"has as never wet on {(rains.percent[ours] == 0).mean():.0%} of it.")
    share, rows = rains.times(list(range(len(rains.passes)))) / len(rains.passes), []
    for flood in plain.floods:
        i = max(rains.during(flood), key=rains.km2)
        for what, there in ((f"water on {rains.passes[i].day}", rains.water(i)),
                            ("flooded, as above", rains.flooded(flood))):
            if there.any():
                rows.append([" to ".join(flood), what, f"{there.sum() * size:.1f}",
                             f"{np.median(share[there]):.1%}",
                             f"{(share[there] > C.EXPOSURE_THRESHOLD).mean():.1%}",
                             f"{(many[there] > 0).mean():.0%}"])
    K.table("How often the ground of a flood was water, of all the passes from July to November. "
            "And how much of it was water at two of them or more in some year",
            ["flood", "ground", "km²", "half of it at no more than",
             f"of it at more than {C.EXPOSURE_THRESHOLD:.0%}", "of it in some year"], rows)


def show_tide(rains: Rains) -> None:
    """The satellite comes by at the same time of the day, so the tide is the same at each
    pass that is so many days from a new or a full moon."""
    import numpy as np

    plain, rows = rains.plain, []
    reported = {first[:4] for first, _ in plain.floods}
    km2 = np.array([rains.km2(i) for i in range(len(rains.passes))])
    months = np.array([one.day.month for one in rains.passes])
    usual = np.array([np.median(km2[months == month]) for month in months])
    days = np.array([moon(one.when) for one in rains.passes])
    other = np.array([one.when[:4] not in reported for one in rains.passes])
    for low, high in itertools.pairwise((0, TIDE / 2, TIDE, 7, 10, 15)):
        some = other & (days > low) & (days <= high)
        if some.any():
            rows.append([f"{low:g} to {high:g}", some.sum(), f"{np.median(km2[some]):.1f}",
                         f"{km2[some].max():.1f}", f"{np.median(km2[some] / usual[some]):.1f}"])
    K.table(f"Square kilometres of land that the rule called water on {plain.name}, by the moon, "
            f"without {', '.join(sorted(reported))}",
            ["days to a new or full moon", "passes", "in the middle", "at most",
             "in the middle, times what is usual in that month"], rows)


def show_landsat_then(rains: Rains) -> None:
    """What Landsat's single pictures had of the ground that the radar found flooded, for
    the flood with most of it."""
    import numpy as np
    from rasterio import Affine
    from rasterio.warp import Resampling, reproject

    box, plain = rains.plain.box, rains.plain
    first, last = max(plain.floods, key=lambda flood: rains.flooded(flood).sum())
    flood = rains.flooded((first, last))
    r, c = np.nonzero(flood)
    piece = (box.west + c.min() * STEP, box.north - (r.max() + 1) * STEP,
             box.west + (c.max() + 1) * STEP, box.north - r.min() * STEP)
    begin = str(date.fromisoformat(first) - timedelta(days=8))
    end = str(date.fromisoformat(last) + timedelta(days=16))
    keys = [key for key in K.scene_list(plain.landsat) if begin <= key[-20:-10] <= end]
    crs, (left, top), shape = K.scene_window(keys[0], piece)
    grid = Affine(D.PIXEL_M, 0, left, 0, -D.PIXEL_M, top)
    there = np.zeros(shape, np.uint8)
    reproject(flood.astype(np.uint8), there, src_transform=box.transform, src_crs="EPSG:4326",
              dst_transform=grid, dst_crs=crs, resampling=Resampling.nearest)
    tiers, satellites = zip(*(K.scene_record(key) for key in keys), strict=True)
    seen = K.Scenes([key[-20:-10] for key in keys], list(tiers), list(satellites),
                    np.stack([K.scene_box(key, crs, (left, top), shape) for key in keys]),
                    grid, crs)
    rows, there = [], there == 1
    for i, day in enumerate(seen.days):
        wet, dry = (int((seen.flags[i][there] == what).sum()) for what in (K.WATER, K.DRY))
        blue = f"{K.brightness(seen, i, there, plain.landsat):.2f}" if wet + dry else ""
        rows.append([day, "yes" if tiers[i] == "T1" else "no", there.sum(), wet + dry, wet, blue])
    K.table(f"Landsat's pictures of the ground on {plain.name} that the radar found flooded from "
            f"{first} to {last}. Blue light over {K.HAZE} is cloud or haze",
            ["day", "in the layer", "pixels", "clear", "of these water",
             "blue light that the clear ones reflect"], rows)


#: Metres above the nearest river or stream, from the Copernicus elevation model: Alaska
#: Satellite Facility, GLO-30 HAND, CC0. In squares of one degree.
HEIGHTS = "https://glo-30-hand.s3.amazonaws.com/v1/2021"
#: Metres above it within which flood water may well stand.
LOW = 2
#: What covers the ground: ESA WorldCover 2021, CC BY 4.0, in squares of THREE degrees. And
#: its numbers for trees and for mangroves.
COVER_OF = f"{towns.WORLDCOVER}/v200/2021/map/ESA_WorldCover_10m_2021_v200"
TREES = (10, 95)
#: For the share of the whole country that they cover, one pixel in so many is enough, each
#: way. And so many rows are read at a time, which is a row of the file's own tiles.
THIN, TILES = 16, 1024


def from_the_web(box: Box, url: str, nothing: float):
    """A map in degrees on the radar's pixels, `nothing` where it does not reach."""
    import numpy as np
    import rasterio
    from rasterio.warp import Resampling, reproject

    out = np.full(box.shape, nothing, np.float32)
    with rasterio.open(f"/vsicurl/{url}") as src:
        reproject(rasterio.band(src, 1), out, dst_transform=box.transform, dst_crs="EPSG:4326",
                  dst_nodata=nothing, resampling=Resampling.nearest)
    return out


def height(box: Box):
    """Metres above the nearest river or stream, nan where that is not known."""
    import numpy as np

    out = np.full(box.shape, np.nan, np.float32)
    for square in box.squares():
        url = f"{HEIGHTS}/Copernicus_DSM_COG_10_{square[:3]}_00_{square[3:]}_00_HAND.tif"
        found = patiently(functools.partial(from_the_web, box, url, np.nan))
        out = np.where(np.isnan(out), found, out)
    return out


def covers(bounds: tuple[float, float, float, float]) -> list[str]:
    """The files of that map that reach into these bounds."""
    west, south, east, north = bounds
    rows, columns = (range(math.floor(lo / towns.THREE) * towns.THREE, math.ceil(hi), towns.THREE)
                     for lo, hi in ((south, north), (west, east)))
    return [f"{COVER_OF}_N{y:02d}W{-x:03d}_Map.tif" for y in rows for x in columns]


@functools.cache
def under_trees(box: Box):
    """True where trees or mangroves cover the ground."""
    import numpy as np

    out = np.zeros(box.shape, bool)
    for url in covers(box.bounds):
        out |= np.isin(patiently(functools.partial(from_the_web, box, url, 0)), TREES)
    return out


def thinly(url: str):
    """One pixel in THIN each way of what a file has of the country, and where they are.

    They are single pixels at full detail. The small copy that the file carries is quicker to
    read, but there each pixel is the commonest kind of ground of many. It has trees on 70%
    of the country, and single pixels have them on 65.5%."""
    import numpy as np
    import rasterio
    from rasterio import Affine
    from rasterio.windows import Window

    with rasterio.open(f"/vsicurl/{url}") as src:
        (first, left), (last, right) = (src.index(C.BBOX[0], C.BBOX[3]),
                                        src.index(C.BBOX[2], C.BBOX[1]))
        first, left = max(first, 0) // TILES * TILES, max(left, 0) // TILES * TILES
        last, right = min(last, src.height), min(right, src.width)
        rows = [src.read(1, window=Window(left, row, right - left, min(TILES, last - row)))[
            THIN // 2::THIN, THIN // 2::THIN] for row in range(first, last, TILES)]
        return np.vstack(rows), src.transform * Affine.translation(left, first) * Affine.scale(THIN)


def wooded() -> float:
    """What part of the country they cover."""
    import numpy as np
    from rasterio.features import rasterize

    under = land = 0.0
    for url in covers(C.BBOX):
        cover, grid = patiently(functools.partial(thinly, url))
        # The pixels are as high everywhere, and narrower in the north.
        wide = np.cos(np.radians(grid.f + grid.e * (np.arange(len(cover)) + 0.5)))
        country = rasterize(fields.outline(), cover.shape, transform=grid).astype(bool)
        land += wide @ country.sum(axis=1)
        under += wide @ (country & np.isin(cover, TREES)).sum(axis=1)
    return under / land


def show_height(rains: Rains) -> None:
    """Does the water that the rule finds lie where water can stand? And how much of such
    ground is under trees, where the radar cannot see it?"""
    import numpy as np

    above = height(rains.plain.box)
    known = rains.land & np.isfinite(above)
    most = sorted(range(len(rains.passes)), key=rains.km2, reverse=True)[:8]
    low = [(above[rains.water(i) & known] < LOW).mean() for i in most]
    trees = under_trees(rains.plain.box)[known & (above < LOW)].mean()
    print(f"\nLess than {LOW} m above the nearest river or stream: "
          f"{(above[known] < LOW).mean():.0%} of this land, and {min(low):.0%} to {max(low):.0%} "
          f"of the water on the eight days with most of it. Trees cover {trees:.0%} of that "
          f"low land.")


# --- the whole country, in one month ----------------------------------------------------------

#: The chiefdoms that the National Disaster Management Agency named on 23 September 2024,
#: in its list of that month's floods: by their codes in data/sle-adm3.geojson, which has
#: the chiefdoms of before 2017. For a name that is not among those, the one that the place
#: was in then: Jaiama Bongor for Jaiama, Galliness Perri for Peri, Lokomasama for
#: Kamasondo, Folosaba Dembel for Dembelia Musaia, Kalansogoia for Dansogoia and Kalantuba,
#: and Bumpeh for the town of Rotifunk. It names the Western Area too, which is not in this.
LISTED = ("SL020102", "SL020503", "SL020602", "SL030104", "SL030107", "SL030108", "SL030114",
          "SL030201", "SL030202", "SL030211", "SL030291", "SL030302", "SL030304", "SL030305",
          "SL030307", "SL030309", "SL030310", "SL030401", "SL030402", "SL030404", "SL030410",
          "SL050104", "SL050106", "SL050107", "SL050304")
THEN = "2024-09"
#: The track that is over the lower Scarcies. Its high tides are left out, as they are there.
WEST = 60
#: A chiefdom stands out in a year when its wettest pass in that month had more water than
#: any had in the same month of another year, and so many km² more than the middle one.
MORE = 0.5
#: The part of a chiefdom that a pass has to have seen to count for it.
HALF = 0.5
#: Pictures of a whole square that are worked on at the same time.
SQUARES = 6


def chiefdoms() -> dict[str, dict]:
    """The chiefdoms by their codes, without those of the Western Area, which is Freetown and
    what is around it."""
    found = json.loads((C.DATA / "sle-adm3.geojson").read_text())["features"]
    return {f["properties"]["pcode"]: f for f in found
            if not f["properties"]["pcode"].startswith("SL04")}


def by_chiefdom(store: D.Store, years: list[str], month: int):
    """(the km² of land of each chiefdom, and for each evening pass in that month of any
    year, by its day and track, how many km² of each it saw and called water)."""
    import numpy as np
    from rasterio.features import bounds, rasterize

    shapes = {code: f["geometry"] for code, f in chiefdoms().items()}
    codes, edges = list(shapes), np.array([bounds(shape) for shape in shapes.values()])
    country = Box.of("country", *edges[:, :2].min(axis=0), *edges[:, 2:].max(axis=0))
    land, found = dict.fromkeys(codes, 0.0), {}

    def counts(whose, some):
        return np.bincount(whose[some], minlength=len(codes) + 1)[1:].tolist()

    for square in country.squares():
        south, west = (int(part[1:]) * (1 if part[0] in "NE" else -1)
                       for part in (square[:3], square[3:]))
        box = Box.of(square, west, south, west + 1, south + 1)
        whose = rasterize(((shape, n + 1) for n, shape in enumerate(shapes.values())), box.shape,
                          transform=box.transform, dtype=np.uint8)
        if not whose.any():
            continue
        _, permanent = landsat(D.Store(), years, box)
        whose *= ground(box, permanent)
        for code, n in zip(codes, counts(whose, whose > 0), strict=True):
            land[code] += n * box.km2

        def look(one: Pass, box=box, whose=whose):
            mark = hashlib.sha256(json.dumps(one.pictures).encode()).hexdigest()[:12]
            kept = WORK / "chiefdoms" / f"{box.name}-{one.when[:10]}-{mark}.json"
            if not kept.exists():
                brightness, angle = patiently(lambda: read(store, box, one, whole=True))
                here = {"angle": 0 if math.isnan(angle) else angle,
                        "seen": counts(whose, brightness > 0),
                        "water": counts(whose, is_water(brightness, box))}
                K.keep(kept, lambda f: f.write(json.dumps(here).encode()))
            return json.loads(kept.read_text())

        wanted = [one for one in passes(store, box) if one.rising and one.day.month == month]
        with ThreadPoolExecutor(SQUARES) as pool:
            for one, here in zip(wanted, pool.map(look, wanted), strict=True):
                if not C.S1_EDGE_MIN_ANGLE < here["angle"] < C.S1_EDGE_MAX_ANGLE:
                    continue
                mine = found.setdefault((one.day, one.track), {})
                for code, seen, water in zip(codes, here["seen"], here["water"], strict=True):
                    if seen:
                        before = mine.get(code, (0, 0))
                        mine[code] = before[0] + seen * box.km2, before[1] + water * box.km2
    return land, found


def wettest(found: dict[tuple, dict], code: str, land: float, place: int = 1) -> dict[str, float]:
    """For each year, the most km² of water that a pass found in the chiefdom, or the second
    most, and so on by `place`. A year that has not so many passes goes by its last one: with
    more of them it could have been less, and not more. A pass that saw only a part of the
    chiefdom is taken to have seen as much in the rest. In 2026 there are twice as many
    passes, and of a track only those APART are taken."""
    out: dict[str, list[float]] = {}
    last: dict[int, date] = {}
    for (day, track), counts in sorted(found.items()):
        seen, water = counts.get(code, (0, 0))
        tide = track == WEST and moon(f"{day}T19:08") <= TIDE
        early = track in last and (day - last[track]).days < APART
        if seen < HALF * land or tide or early:
            continue
        last[track] = day
        out.setdefault(str(day.year), []).append(water * land / seen)
    return {year: sorted(km2, reverse=True)[:place][-1] for year, km2 in out.items()}


def stands_out(most: dict[str, float], year: str) -> bool:
    others = sorted(km2 for y, km2 in most.items() if y != year)
    return (year in most and bool(others) and most[year] > others[-1]
            and most[year] - statistics.median(others) >= MORE)


def show_country(store: D.Store, years: list[str]) -> None:
    """Did the ground that was named stand out? The other years are there to compare with: in
    each of them some chiefdom has its wettest September. By the second wettest pass as well,
    because a heavy shower can make one. It prints no number for any one chiefdom, because
    the borders are not today's (ROADMAP 1.1)."""
    land, found = by_chiefdom(store, years, int(THEN[5:]))
    most, second = ({code: wettest(found, code, land[code], place) for code in land}
                    for place in (1, 2))
    groups = {True: [c for c in land if c in LISTED], False: [c for c in land if c not in LISTED]}
    month, rows = datetime.fromisoformat(f"{THEN}-01").strftime("%B"), []
    for year in sorted({year for each in most.values() for year in each}):
        rows.append([year, len({day for day, _ in found if str(day.year) == year}),
                     *(f"{sum(stands_out(by[c], year) for c in some)} of {len(some)}"
                       for by in (most, second) for some in groups.values()),
                     f"{sum(most[c].get(year, 0) for c in land):.0f}"])
    K.table(f"Chiefdoms that stand out in {month}: more water at the wettest pass than in the "
            f"same month of any other year, and {MORE} km² more than in the middle one. The "
            f"disaster agency named {len(groups[True])} of them in {THEN}",
            ["year", "evenings with a pass", "of those named", "of the others",
             "by the second wettest pass, or the only one, of those named", "and of the others",
             "km² in all, each at its wettest pass"], rows)
    print(f"\nTrees or mangroves cover {wooded():.0%} of the country.")
    district = district_names()
    for named, out, what in ((True, True, "Named, and stand out"),
                             (True, False, "Named, and do not"),
                             (False, True, "Stand out, and were not named")):
        some: dict[str, list[str]] = {}
        for code, f in chiefdoms().items():
            if (code in LISTED) is named and stands_out(most[code], THEN[:4]) is out:
                some.setdefault(district[f["properties"]["parent"]], []).append(
                    f["properties"]["name"])
        print(f"\n{what} in {THEN}: " + "; ".join(
            f"{where}: {', '.join(sorted(those))}" for where, those in sorted(some.items())))


# --- against Landsat -------------------------------------------------------------------------

#: By the share of its clear views in which Landsat saw water, percent.
CLASSES = (("never", 0, 0), ("up to 2%", 0, 2), ("2 to 5%", 2, 5), ("5 to 20%", 5, 20),
           ("20 to 50%", 20, 50), ("50% or more", 50, 101))


def which(percent, low: float, high: float):
    """In (low, high), its lower end only where that is not 0, or exactly 0."""
    if high == 0:
        return percent == 0
    return (percent > 0 if low == 0 else percent >= low) & (percent < high)


def show_against_landsat(store: D.Store, years: list[str]) -> None:
    import numpy as np

    rows, months, africa = [], [], D.Store()
    for place in K.places()[1]:
        box = Box.around(place.id, place, K.WIDE + 600)
        percent, permanent = landsat(africa, years, box)
        near = box.away(place) <= K.WIDE
        land = near & ground(box, permanent)
        zones = {name: which(percent, low, high) & (near if low == 50 else land)
                 for name, low, high in CLASSES}
        zones = {name: zone for name, zone in zones.items() if zone.sum() >= 100}
        seen, wet = ({name: np.zeros(12) for name in zones} for _ in range(2))
        n = 0
        for one, brightness, _ in looks(store, box, passes(store, box)):
            if not (brightness > 0).mean() > COVER / 2:
                continue
            water, n = is_water(brightness, box), n + 1
            for name, zone in zones.items():
                seen[name][one.day.month - 1] += (brightness[zone] > 0).sum()
                wet[name][one.day.month - 1] += water[zone].sum()
        for name, zone in zones.items():
            rows.append([place.name, n, name, int(zone.sum()),
                         f"{wet[name].sum() / seen[name].sum():.1%}"])
            months.append([place.name, name, *(f"{x:.0%}" for x in wet[name] / seen[name])])
    K.table(f"Elsewhere, within {K.WIDE // 1000} km: in what share of its passes the radar found "
            f"water, where Landsat had it in so many of its clear views",
            ["place", "passes", "Landsat", "pixels", "radar"], rows)
    K.table("The same by month", ["place", "Landsat", *K.MONTHS], months)


# --- figures -----------------------------------------------------------------------------

BLUE, GREY, PALE = K.WET_BLUES[K.OFTEN], "#b9bdc3", "#d5dae0"
#: On the map of the years: ground that was in none of them, darker than elsewhere, because
#: what is not known is white.
SAND = "#e8dfc6"
#: For the ground that was under water in at least so many of the years.
YEARS = ((1, "#6aabf1"), (2, "#2370cd"), (5, "#0e3d7e"))
CREDIT = ("Radar: contains modified Copernicus Sentinel data, processed by Digital Earth Africa. "
          "Permanent water: Digital Earth\nAfrica, Water Observations from Space, CC BY 4.0. "
          "Outline: OCHA COD-AB, Government of Sierra Leone.")
#: For the map that leaves out towns and ground under trees too.
LEFT_OUT = ("Trees: © ESA WorldCover project 2021, contains modified Copernicus Sentinel data "
            f"(2021) processed by ESA WorldCover consortium,\nCC BY 4.0. Towns: {towns.CREDIT}.")
#: Where the names go on the map of Freetown, in points, and which end of them.
CITY = {"kroo-bay": (-9, 14, "right"), "susans-bay": (-6, 17, "left"),
        "culvert-paper": (10, 3, "left"), "kanikay": (10, -14, "left")}
#: Places to stand on the maps of the plains, with where the name goes.
SCARCIES = {"n1660921775": (8, 6), "n2271599307": (6, 8), "n2005877089": (8, 2)}
SEWA = {"n2036065518": (8, 4), "n2036065483": (8, 4), "n2022621294": (8, 4)}
#: The names of the rivers, at the lower left corner of each: degrees east and north.
RIVERS = (("Great Scarcies", -12.955, 8.965), ("Little Scarcies", -13.005, 8.826),
          ("Sewa", -12.075, 7.402), ("Waanje", -11.862, 7.238))


def draw(city: Survey, store: D.Store, scarcies: Rains, sewa: Rains, folder: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    matplotlib.rcParams.update({"font.family": "DejaVu Sans", "text.color": K.INK,
                                "axes.edgecolor": "#d0d0d0"})
    folder.mkdir(parents=True, exist_ok=True)
    K.save(draw_city(city, store), folder / "freetown.png")
    K.save(draw_plain(scarcies), folder / "scarcies.png")
    K.save(draw_passes(scarcies), folder / "passes.png")
    K.save(draw_wettest([scarcies, sewa]), folder / "wettest.png")
    K.save(draw_years(scarcies, sewa), folder / "years.png")


def painted(shape, ground, colours):
    """A picture of `ground` with each (pixels, colour) laid over it."""
    import numpy as np
    from matplotlib.colors import to_rgb

    out = np.empty((*shape, 3), np.float32)
    out[:] = to_rgb(ground)
    for pixels, colour in colours:
        out[pixels] = to_rgb(colour)
    return out


#: Inches above the maps and charts, for the title, two lines and a heading, and below
#: them, for the legend and the source.
ABOVE, BELOW = 1.42, 0.92
#: And so many more for a warning.
WARNED = 0.28


def side_by_side(figure, n: int, height: float, below: float = BELOW):
    """The n-th of two maps on a sheet, `height` inches tall."""
    wide, tall = figure.get_size_inches()
    return figure.add_axes([0.02 + 0.49 * n, below / tall, 0.47, height / tall])


def draw_city(city: Survey, store: D.Store):
    """What the rule made of Freetown on the evenings of its floods."""
    import numpy as np
    from matplotlib.patches import Ellipse

    named: dict[tuple[str, int], list[str]] = {}
    for flood, i, place in same_evening(city):
        if city.passes[i].when[:10] == flood:
            named.setdefault((flood, i), []).append(place)
    box, (wide, tall) = city.box, city.box.pixel
    rows, columns = box.shape
    inches = 0.47 * 11 * rows * tall / (columns * wide)
    height = ABOVE + inches + BELOW
    figure = K.sheet(11, height,
                     "Freetown was flooded on these two days. The radar does not show it",
                     "Where the radar has water in its pictures of 19:08 on those days. The "
                     "circles, 500 m around, are places that the reports name.", CREDIT)
    sea = city.zones[SEA] | ~inside(box, fields.outline())
    for n, ((flood, i), places) in enumerate(named.items()):
        [(_, brightness, _)] = looks(store, box, [city.passes[i]])
        water = is_water(brightness, box)
        axes = side_by_side(figure, n, inches)
        axes.imshow(painted(box.shape, K.DRY_GROUND, ((sea, PALE), (water, BLUE))),
                    extent=[0, columns * wide / 1000, rows * tall / 1000, 0],
                    interpolation="antialiased")
        day = date.fromisoformat(flood)
        axes.set_title(f"{day.day} {day:%B %Y}: water on {int(water[city.zones[ALL]].sum())} of "
                       f"{city.zones[ALL].sum():,} pixels of land, and on "
                       f"{water[city.zones[SEA]].mean():.0%} of the sea",
                       loc="left", fontsize=8.5, weight="bold")
        for place in {(p.of or p.id): p for p in city_places() if p.id in places}.values():
            away = box.away(place)
            r, c = np.unravel_index(away.argmin(), away.shape)
            x, y = (c + 0.5) * wide / 1000, (r + 0.5) * tall / 1000
            axes.add_patch(Ellipse((x, y), 2 * NEAR / 1000, 2 * NEAR / 1000, fill=False,
                                   ec="#d2491a", lw=1.6))
            right, up, side = CITY.get(place.id, (9, -14, "left"))
            axes.annotate(place.name.partition(" (")[0], (x, y), (right, up), ha=side,
                          textcoords="offset points", fontsize=8, weight="bold",
                          bbox={"facecolor": "white", "alpha": 0.8, "lw": 0, "pad": 1})
        K.bare(axes)
        K.scale_bar(axes, columns * wide / 1000 - 6, rows * tall / 1000 - 0.8, 5, "5 km")
    K.key(figure, (0.015, (BELOW - 0.08) / height), [
        (BLUE, None, "water, by the radar"), (PALE, None, "sea where the radar has none"),
        (K.DRY_GROUND, None, "land where the radar has none")], columns=3)
    return figure


@dataclass(frozen=True)
class Window:
    """The part of a plain that is on a map, in whole pixels."""

    box: Box
    west: float
    south: float
    east: float
    north: float

    @property
    def part(self) -> tuple[slice, slice]:
        return (slice(round((self.box.north - self.north) / STEP),
                      round((self.box.north - self.south) / STEP)),
                slice(round((self.west - self.box.west) / STEP),
                      round((self.east - self.box.west) / STEP)))

    @property
    def km(self) -> tuple[float, float]:
        """How far it is across, and down."""
        rows, columns = self.part
        wide, tall = self.box.pixel
        return ((columns.stop - columns.start) * wide / 1000,
                (rows.stop - rows.start) * tall / 1000)

    def draw(self, axes, rains: Rains, colours, names: dict[str, tuple[int, int]],
             ground: str = K.DRY_GROUND, beside: str = PALE) -> None:
        """The plain with (pixels, colour) laid over it, and the places by their names. The
        land beside permanent water, which was not counted, has a colour of its own."""
        rows, columns = self.part
        (across, down), (wide, tall) = self.km, self.box.pixel
        axes.imshow(painted((rows.stop - rows.start, columns.stop - columns.start),
                            ground, [(pixels[rows, columns], colour) for pixels, colour in (
                                (~rains.land, beside),
                                (~inside(self.box, fields.outline()), "white"),
                                (rains.percent >= 100 * C.WOFS_PERMANENT_WATER, K.WATER_GREY),
                                *colours)]),
                    extent=[0, across, down, 0], interpolation="antialiased")
        for osm, (right, up) in names.items():
            place = K.from_osm()[osm]
            x = (place.lng - self.west) / STEP * wide / 1000
            y = (self.north - place.lat) / STEP * tall / 1000
            axes.plot(x, y, "o", ms=5, mfc="#f47230", mec="white", mew=1.2, zorder=9)
            axes.annotate(place.name, (x, y), (right, up), textcoords="offset points",
                          fontsize=8.5, weight="bold", zorder=9,
                          bbox={"facecolor": "white", "alpha": 0.75, "lw": 0, "pad": 1})
        for name, lng, lat in RIVERS:
            if self.west < lng < self.east and self.south < lat < self.north:
                axes.text((lng - self.west) / STEP * wide / 1000,
                          (self.north - lat) / STEP * tall / 1000, name, fontsize=8.5,
                          style="italic", color="#4b5563", zorder=8,
                          bbox={"facecolor": "white", "alpha": 0.75, "lw": 0, "pad": 1})
        K.bare(axes)
        K.scale_bar(axes, across - 11.5, down - 1.5, 10, "10 km")


def draw_plain(rains: Rains):
    """The plain in flood, and on a usual evening of the same months."""
    [flood] = rains.plain.floods
    usual = sorted(rains.usual(flood), key=rains.km2)
    pair = max(rains.during(flood), key=rains.km2), usual[len(usual) // 2]
    window = Window(rains.plain.box, -13.16, 8.72, -12.80, 9.045)
    inches = 0.47 * 10 * window.km[1] / window.km[0]
    height = ABOVE + inches + BELOW
    figure = K.sheet(10, height, "Radar saw the river flood of September 2024",
                     "Where the radar has water on the land of the lower Scarcies. Left, the "
                     "picture with the most of it during the flood. Right, one from the middle of "
                     f"{len(usual)} pictures of the same months of other years.", CREDIT)
    for n, i in enumerate(pair):
        axes, day = side_by_side(figure, n, inches), rains.passes[i].day
        window.draw(axes, rains, [(rains.water(i), BLUE)], SCARCIES)
        axes.set_title(f"{day.day} {day:%B %Y}: {rains.km2(i):.0f} km²", loc="left",
                       fontsize=10.5, weight="bold")
    K.key(figure, (0.015, (BELOW - 0.08) / height), [
        (BLUE, None, "water, by the radar"), (K.DRY_GROUND, None, "land where the radar has none"),
        (K.WATER_GREY, None, "permanent water"),
        (PALE, None, f"within {SHORE} m of that: not counted")], columns=4)
    return figure


def draw_years(scarcies: Rains, sewa: Rains):
    """In how many rainy seasons the ground was under water, on two plains."""
    import numpy as np

    # The two are as wide and as tall as each other, so that they have one scale.
    both = ((scarcies, Window(scarcies.plain.box, -13.28, 8.69, -12.80, 9.06), SCARCIES),
            (sewa, Window(sewa.plain.box, -12.09, 7.10, -11.612, 7.47), SEWA))
    inches = 0.47 * 11 * both[0][1].km[1] / both[0][1].km[0]
    height, below = ABOVE + WARNED + inches + BELOW + 0.2, BELOW + 0.2
    of = len(scarcies.years())
    figure = K.sheet(11, height,
                     f"In how many of {of} rainy seasons the radar saw the ground under water",
                     f"Land on which the radar had water in two pictures or more from July to "
                     f"November of a year, {min(scarcies.years())} to {max(scarcies.years())}. "
                     f"White is not known: towns, ground beside houses and under trees, the "
                     f"{SHORE} m beside permanent water, and where only Landsat has seen water.",
                     f"{CREDIT}\n{LEFT_OUT}",
                     "\"Not seen twice\" does not mean dry. The radar misses water in standing "
                     "rice, and most that is gone within twelve days.")
    for n, (rains, window, names) in enumerate(both):
        many = np.sum([wet.astype(np.uint8) for wet in rains.years().values()], axis=0)
        unknown = np.any(list(blank(rains, many > 0).values()), axis=0)
        axes = side_by_side(figure, n, inches, below)
        window.draw(axes, rains, [*((many >= least, colour) for least, colour in YEARS),
                                  (unknown, "white")], names, ground=SAND, beside="white")
        axes.set_title(rains.plain.name[0].upper() + rains.plain.name[1:], loc="left",
                       fontsize=10.5, weight="bold")
    ends = [least - 1 for least, _ in YEARS[1:]] + [of]
    K.key(figure, (0.015, (below - 0.08) / height), [
        *((colour, None, f"in {least}" + (f" to {last}" if last > least else "") + f" of {of}")
          for (least, colour), last in zip(YEARS, ends, strict=True)),
        (SAND, None, "not seen twice in a season"), ("white", None, "not known"),
        (K.WATER_GREY, None, "permanent water")], columns=6)
    return figure


def plot(figure, corner: tuple[float, float], size: tuple[float, float], name: str, top: float):
    """The axes of a chart, in parts of the sheet, that begin at nought and end at `top`."""
    axes = figure.add_axes([*corner, *size])
    axes.set_title(name, loc="left", fontsize=9.5, weight="bold")
    axes.set_ylim(0, top)
    axes.grid(axis="y", color="#e4e4e4", lw=0.8, zorder=0)
    axes.tick_params(length=0, labelsize=8.5, labelcolor=K.QUIET)
    axes.set_axisbelow(True)
    for side in ("top", "right", "left"):
        axes.spines[side].set_visible(False)
    return axes


def draw_passes(rains: Rains):
    """Every pass of the rains, the year of the flood among the others."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    [flood] = rains.plain.floods
    first, last = map(date.fromisoformat, flood)
    height = 5.3
    figure = K.sheet(11, height, f"In {first.year} the water came high and stayed",
                     "Square kilometres of land on the lower Scarcies on which the radar has "
                     "water, in each picture from July to November, 2018 to 2026.", CREDIT)
    top = 5 * math.ceil(max(rains.km2(i) for i in range(len(rains.passes))) / 5 + 0.6)
    axes = plot(figure, (0.045, 1.1 / height), (0.94, 3.0 / height), "km² in each picture", top)

    def at(day: date) -> int:
        return (day - date(day.year, 7, 1)).days

    band = "#ece8dc"
    axes.axvspan(at(first), at(last), color=band, lw=0, zorder=1)
    for year in sorted({one.day.year for one in rains.passes}, key=lambda y: y == first.year):
        mine = [i for i, one in enumerate(rains.passes) if one.day.year == year]
        ink, size, order = (BLUE, 6.5, 5) if year == first.year else (GREY, 5, 3)
        if year == first.year:
            axes.plot([at(rains.passes[i].day) for i in mine], [rains.km2(i) for i in mine],
                      color=ink, lw=1.6, zorder=order)
        for tide in (True, False):
            some = [i for i in mine if rains.high_tide(i) == tide]
            axes.plot([at(rains.passes[i].day) for i in some], [rains.km2(i) for i in some], "o",
                      ms=size, mfc="white" if tide else ink, mec=ink if tide else "white",
                      mew=1.2 if tide else 0.6, zorder=order + 1)
    highest = max(rains.during(flood), key=rains.km2)
    for i, one in enumerate(rains.passes):
        if first - timedelta(days=APART) <= one.day <= last + timedelta(days=APART):
            x, y, side = (8, 4, "left") if i == highest else (-7, -13, "right")
            axes.annotate(f"{one.day.day} {one.day:%b}: {rains.km2(i):.0f}",
                          (at(one.day), rains.km2(i)), (x, y), textcoords="offset points",
                          ha=side, fontsize=8.5, weight="bold", zorder=9)
    axes.set_xticks([at(date(2023, m, 1)) for m in range(7, 13)],
                    ["1 Jul", "1 Aug", "1 Sep", "1 Oct", "1 Nov", "1 Dec"])
    axes.set_xlim(-3, 156)
    figure.legend(handles=[
        Line2D([], [], color=BLUE, marker="o", ms=6.5, lw=1.6, mec="white", label=first.year),
        Line2D([], [], color=GREY, marker="o", ms=5, lw=0, mec="white", label="other years"),
        Line2D([], [], color=GREY, marker="o", ms=5, lw=0, mfc="white", mew=1.2,
               label=f"hollow: high tide, in the {TIDE} days before a new or full moon"),
        Patch(color=band, label=f"floods reported in {first.year}")],
        loc="upper left", bbox_to_anchor=(0.035, 0.78 / height), ncols=4, frameon=False,
        fontsize=8.5, columnspacing=1.8, handletextpad=0.5)
    return figure


def draw_wettest(plains: list[Rains]):
    """How much ground was water in each year, and which of them had a flood that we looked
    for."""
    from matplotlib.patches import Patch

    size = [{year: wet.sum() * rains.plain.box.km2 for year, wet in rains.years().items()}
            for rains in plains]
    top = 10 * math.ceil(max(max(each.values()) for each in size) / 10 + 0.5)
    height = ABOVE + 2.3 + 1.1
    figure = K.sheet(11, height, "The years of the floods we looked for are among the wettest",
                     "Square kilometres of land on which the radar has water in two pictures or "
                     "more from July to November. On the Scarcies without the high tides.", CREDIT)
    for n, (rains, km2) in enumerate(zip(plains, size, strict=True)):
        name = rains.plain.name[0].upper() + rains.plain.name[1:]
        axes = plot(figure, (0.045 + 0.5 * n, 1.1 / height), (0.44, 2.3 / height),
                    f"{name}, km²", top)
        reported = {first[:4] for first, _ in rains.plain.floods}
        axes.bar(range(len(km2)), list(km2.values()), width=0.66, zorder=3,
                 color=[BLUE if year in reported else GREY for year in km2])
        for i, (year, value) in enumerate(km2.items()):
            axes.annotate(f"{value:.0f}", (i, value), (0, 3), textcoords="offset points",
                          ha="center", fontsize=8.5,
                          weight="bold" if year in reported else "normal")
        axes.set_xticks(range(len(km2)), list(km2))
    figure.legend(handles=[Patch(color=BLUE, label="with a flood that we looked for"),
                           Patch(color=GREY, label="without one, which is not to say that "
                                                   "there was none")],
                  loc="upper left", bbox_to_anchor=(0.035, 0.78 / height), ncols=2,
                  frameon=False, fontsize=8.5, columnspacing=1.8, handletextpad=0.5)
    return figure


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--figures", type=Path, metavar="FOLDER", help="draw the maps and charts too")
    p.add_argument("--country", action="store_true", help="and one month for the whole country")
    a = p.parse_args(argv)
    if a.figures and not importlib.util.find_spec("matplotlib"):
        # They are drawn at the end, and a quarter of an hour is long to wait for that.
        p.error("--figures needs matplotlib, which is not installed")

    store = D.Store(BUCKET)
    years = list(F.plan().recipe["years"])
    city = freetown(store, years)
    show_reported(store, city)
    show_every_pass(city)
    show_brightness(city)
    show_other_thresholds(city)
    show_towns(store, years)
    coast = []
    for plain in PLAINS:
        rains = in_the_rains(store, years, plain)
        show_plain(rains)
        show_years(rains)
        show_height(rains)
        show_tide(rains)
        if rains.plain.landsat:
            show_landsat_then(rains)
            coast.append(rains)
    show_against_landsat(store, years)
    if a.country:
        show_country(store, years)
    if a.figures:
        draw(city, store, *coast, a.figures)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
