"""FABDEM: the height of the bare ground, from the University of Bristol.

Copernicus GLO-30 with the trees and the buildings taken off, 30 m, by Hawker
and others (2022). Bristol keeps it as archives of ten by ten degrees, 1.5 GB
for the two that Sierra Leone is in. Only the eighteen tiles of one degree that
are needed are taken out of them, by range request.

Not for commercial use: CC BY-NC-SA 4.0. What is made from it has to carry the
same licence, and the statement in CREDIT.
"""
from __future__ import annotations

import io
import re
import shutil
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import web  # noqa: E402

HOME = "https://data.bris.ac.uk/data/dataset/s5hqmjcdj8yo2ibzi9b4ew3sn"
FILES = "https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn"
VERSION = "V1-2"
CREDIT = ("FABDEM V1-2, Hawker et al. 2022, University of Bristol, CC BY-NC-SA 4.0. Produced using "
          "Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH "
          "2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved")

#: Pixels to a degree. The first of a tile has its centre on the whole degree.
PER_DEGREE = 3600
NODATA = -9999.0

READERS = 6
#: Each request takes a second or two to be answered, whatever its size.
BLOCK = 8 << 20


class FabdemError(RuntimeError):
    """The archives do not hold what they have always held."""


@dataclass(frozen=True)
class Window:
    """Whole pixels: columns east of 180° W, rows south of 90° N, at PER_DEGREE."""

    column: int
    row: int
    width: int
    height: int

    @classmethod
    def around(cls, bbox, margin: float) -> Window:
        west, south, east, north = bbox
        column = round((west - margin + 180) * PER_DEGREE)
        row = round((90 - north - margin) * PER_DEGREE)
        return cls(column, row,
                   round((east + margin + 180) * PER_DEGREE) - column,
                   round((90 - south + margin) * PER_DEGREE) - row)

    @property
    def shape(self) -> tuple[int, int]:
        return self.height, self.width

    @property
    def transform(self):
        from rasterio.transform import from_origin

        step = 1 / PER_DEGREE
        # Half a pixel, because a whole degree is the middle of one.
        return from_origin(self.column * step - 180 - step / 2,
                           90 - self.row * step + step / 2, step, step)

    def tiles(self) -> list[tuple[int, int]]:
        """(south, west) of every tile that has a pixel of this. The first row
        of a tile has its centre on its northern edge."""
        n = PER_DEGREE
        across = range(self.column // n, (self.column + self.width - 1) // n + 1)
        down = range(self.row // n, (self.row + self.height - 1) // n + 1)
        return [(89 - j, i - 180) for j in down for i in across]


def _ns(lat: int, width: int = 2) -> str:
    return f"{'N' if lat >= 0 else 'S'}{abs(lat):0{width}d}"


def _ew(lon: int) -> str:
    return f"{'E' if lon >= 0 else 'W'}{abs(lon):03d}"


def member(south: int, west: int) -> str:
    return f"{_ns(south)}{_ew(west)}_FABDEM_{VERSION}.tif"


def archive(south: int, west: int) -> str:
    """The archive that a tile is in, named for its corners."""
    s, w = south // 10 * 10, west // 10 * 10
    return f"{_ns(s)}{_ew(w)}-{_ns(s + 10)}{_ew(w + 10)}_FABDEM_{VERSION}.zip"


def fetch(tiles: list[tuple[int, int]], to: Path) -> dict[tuple[int, int], Path | None]:
    """The tiles, as files in `to`. None for one that the archive does not
    have: that square of a degree is all sea."""
    to.mkdir(parents=True, exist_ok=True)

    def one(tile: tuple[int, int]) -> Path | None:
        path = to / member(*tile)
        if path.exists():
            return path
        source = io.BufferedReader(web.Remote(f"{FILES}/{archive(*tile)}"), BLOCK)
        with zipfile.ZipFile(source) as z:
            if not any(re.fullmatch(rf".*FABDEM_{VERSION}\.tif", n) for n in z.namelist()):
                raise FabdemError(f"{archive(*tile)} holds no tiles")
            if member(*tile) not in z.namelist():
                return None
            part = path.with_name(path.name + ".part")
            # zipfile checks the CRC that the archive gives for the member.
            with z.open(member(*tile)) as src, part.open("wb") as out:
                shutil.copyfileobj(src, out, BLOCK)
        part.replace(path)
        return path

    with ThreadPoolExecutor(READERS) as pool:
        return dict(zip(tiles, pool.map(one, tiles), strict=True))


def heights(window: Window, work: Path):
    """The ground in metres above the sea, as one array. The sea is 0."""
    import numpy as np
    import rasterio

    out = np.zeros(window.shape, dtype=np.float32)
    for (south, west), path in fetch(window.tiles(), work).items():
        if path is None:
            continue
        with rasterio.open(path) as src:
            column, row = (west + 180) * PER_DEGREE, (89 - south) * PER_DEGREE
            corner = Window(column, row, PER_DEGREE, PER_DEGREE).transform
            if (src.shape != (PER_DEGREE, PER_DEGREE) or src.crs.to_epsg() != C.EPSG
                    or not src.transform.almost_equals(corner, 1e-6)):
                raise FabdemError(f"{path.name} is not where its name says: "
                                  f"{src.shape}, {tuple(src.transform)[:6]}")
            tile = src.read(1)
        tile[~(tile > NODATA)] = 0
        # Where the two overlap, in the window's pixels and in the tile's.
        r0, r1 = max(row, window.row), min(row + PER_DEGREE, window.row + window.height)
        c0, c1 = max(column, window.column), min(column + PER_DEGREE,
                                                 window.column + window.width)
        if r0 < r1 and c0 < c1:
            out[r0 - window.row:r1 - window.row, c0 - window.column:c1 - window.column] = (
                tile[r0 - row:r1 - row, c0 - column:c1 - column])
    return out
