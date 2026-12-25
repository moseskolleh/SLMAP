"""The radar pictures of Sierra Leone, and the rule that finds water in them.

The satellite is Sentinel-1. Digital Earth Africa keeps a copy of its pictures in a public
bucket that needs no account, from January 2018 on: files of one square degree, in pixels of
0.0002 degrees, which is 22 m. Each time that the satellite comes by it leaves a strip of
them, a few seconds apart.

  Box        a piece of the grid that the pictures are on
  Pass       once that the satellite came by, and its pictures
  passes     sorts the records of the pictures into those
  is_water   the rule of wofs.py
  moon       the days until the next new or full moon, from which the tide follows
  lay        another map on the grid of the pictures

Two programs go by it. check_radar.py looks for the floods that we know of. rainy_seasons.py
counts in how many rainy seasons the ground was under water, which is a layer of the map. What
the first found out holds for the second only as long as they have one rule, and this is where
it is.

Standard library only at import, like deafrica.py.
"""
from __future__ import annotations

import json
import math
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import web  # noqa: E402

BUCKET = "https://deafrica-sentinel-1.s3.af-south-1.amazonaws.com"
PRODUCT = "s1_rtc"

#: Degrees, a pixel of theirs. The files are squares of one degree.
STEP = 0.0002
#: What the file named MASK holds where the radar saw the ground. Another number is
#: ground in shadow, or behind a slope that is in front of it.
SAW = 1

#: Minutes by which a track comes earlier or later than on another day, at most.
ON_TIME = 3
#: How often a file is tried, and the seconds between.
TRIES, WAIT = 3, 5
#: GDAL waits for ever for a connection that has gone dead without a word. It is to give one up
#: that is not made in half a minute, or brings less than a thousand bytes a second for as long.
GIVE_UP = {"GDAL_HTTP_CONNECTTIMEOUT": "30", "GDAL_HTTP_LOW_SPEED_TIME": "30",
           "GDAL_HTTP_LOW_SPEED_LIMIT": "1000"}

#: The first mean new moon of 2000, and the days from one to the next on average (J. Meeus,
#: Astronomical Algorithms, 2nd edition, chapter 49).
NEW_MOON, MONTH = datetime(2000, 1, 6, 14, 20), 29.530588861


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

    def away(self, place):
        """Metres from the place, for each pixel."""
        import numpy as np

        rows, columns = self.shape
        lng = self.west + (np.arange(columns) + 0.5) * STEP
        lat = self.north - (np.arange(rows) + 0.5) * STEP
        east = (lng - place.lng) * 111_320 * math.cos(math.radians(place.lat))
        return np.hypot(east[None], ((lat - place.lat) * 111_132)[:, None])

    def squares(self) -> list[str]:
        """The files' squares of one degree, named for their lower left corner."""
        def corners(lo: float, hi: float) -> range:
            return range(math.floor(lo + STEP / 2), math.ceil(hi - STEP / 2))

        return [f"{'N' if y >= 0 else 'S'}{abs(y):02d}{'E' if x >= 0 else 'W'}{abs(x):03d}"
                for y in corners(self.south, self.north) for x in corners(self.west, self.east)]

    def corner(self, square: str) -> tuple[int, int]:
        """The row and the column of this box at which a square begins. Below zero, it
        begins outside."""
        south, west = (int(part[1:]) * (1 if part[0] in "NE" else -1)
                       for part in (square[:3], square[3:]))
        return round((self.north - south - 1) / STEP), round((west - self.west) / STEP)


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


def record(store: D.Store, name: str, mark: str) -> dict:
    """What there is to know of a picture, from the record beside it."""
    p = json.loads(web.get(f"{store.base}/{name}_metadata.json"))["properties"]
    return {"mark": mark, "when": p["datetime"][:16],
            "rising": p["sat:orbit_state"] == "ascending",
            "track": p.get("sat:relative_orbit") or 0}


def passes(every: Iterable[tuple[str, dict]], known: Iterable[tuple[int, int]] = ()) -> list[Pass]:
    """The passes that these pictures are of, oldest first, from their names and records.
    `known`: when some tracks come by, as (minute of the day, track), for a picture whose
    record has no number for its track. Those of the other records are known too."""
    every = list(every)
    known = {*known, *((minute(p), p["track"]) for _, p in every if p["track"])}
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


def track_at(at: int, known: Iterable[tuple[int, int]]) -> int:
    """The records of some passes of 2026 have no number for the track. A track comes by at
    the same time of the day, and the next one seven minutes earlier or later. 0 if none of
    the `known` ones does so within ON_TIME."""
    near = min(((abs(at - when), track) for when, track in known), default=(math.inf, 0))
    return near[1] if near[0] <= ON_TIME else 0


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


# --- the files ------------------------------------------------------------------------


def address(store: D.Store, key: str) -> str:
    return f"/vsicurl/{store.base}/{key}"


def patiently(do):
    """What `do` gives. A connection that breaks off, or is given up, looks like a file that is
    broken, so it is tried again. Nothing is kept of a file that was closed, or the second try
    would find the same."""
    import rasterio

    for left in reversed(range(TRIES)):
        try:
            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="5",
                              GDAL_HTTP_RETRY_DELAY="2", CPL_VSIL_CURL_NON_CACHED="/vsicurl/",
                              **GIVE_UP):
                return do()
        except rasterio.errors.RasterioIOError:
            if not left:
                raise
            time.sleep(WAIT)


# --- the rule -------------------------------------------------------------------------


def is_water(look, box: Box):
    """The rule of wofs.py: the middle value within RADAR_AROUND_M is darker than the
    threshold. That is so when more than half of what was seen there is. `look` holds 1 where
    the pixel itself is darker, -1 where it is not, and 0 where it was not seen."""
    return (look != 0) & D.adds_up(look, C.RADAR_AROUND_M, *box.pixel, 1, piece=PIECE)


#: Rows that are worked on at a time. Fewer than for a map of 30 m take less memory.
PIECE = 512


# --- other maps, on the same grid -----------------------------------------------------


def inside(box: Box, shapes, *, all_touched: bool = False):
    """True where the middle of a pixel is within the shapes, or with `all_touched` where any
    of it is."""
    from rasterio.features import rasterize

    return rasterize(shapes, box.shape, transform=box.transform,
                     all_touched=all_touched).astype(bool)


def lay(box: Box, frame: D.Frame, array, nothing):
    """An array of Digital Earth Africa's grid of 30 m, on the radar's pixels."""
    import numpy as np
    from rasterio.warp import Resampling, reproject

    out = np.full(box.shape, nothing, np.float32)
    reproject(array.astype(np.float32), out, src_transform=frame.transform, src_crs=D.CRS,
              dst_transform=box.transform, dst_crs="EPSG:4326", resampling=Resampling.nearest,
              init_dest_nodata=False)
    return out


def from_the_web(box: Box, url: str, nothing: float):
    """The same, of a map in degrees that is somewhere else."""
    return onto(box, f"/vsicurl/{url}", nothing)


def onto(box: Box, path: str | Path, nothing: float):
    """A map in degrees on the radar's pixels, `nothing` where it does not reach."""
    import numpy as np
    import rasterio
    from rasterio.warp import Resampling, reproject

    out = np.full(box.shape, nothing, np.float32)
    with rasterio.open(path) as src:
        reproject(rasterio.band(src, 1), out, dst_transform=box.transform, dst_crs="EPSG:4326",
                  dst_nodata=nothing, resampling=Resampling.nearest)
    return out
