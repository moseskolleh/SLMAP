"""Read Digital Earth Africa's ready-made rasters for Sierra Leone.

Digital Earth Africa puts its products in a public bucket, as GeoTIFFs on one
grid: EPSG:6933, 30 m pixels, tiles of 96 km. Sierra Leone is twenty of them.
This lists what is there, downloads it, and joins the tiles into one array.
No account and no key. The vegetation layer and the one of where water has been
seen both read it.

  tiles_over    which tiles a bounding box needs
  Store         the bucket: which periods a tile has, and its files
  mosaic        one band of one period, over a set of tiles, as one array
  land          where the country is, on that same grid
  ground_size   how wide and how tall one of its pixels is on the ground
  adds_up       where enough of something lies within so many metres
  to_degrees    an average of it onto the latitude-longitude grid that
                rastertiles.py draws from

Standard library only at import, like publish.py: numpy and rasterio are
imported by the functions that need them.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import fields  # noqa: E402
import web  # noqa: E402

BUCKET = "https://deafrica-services.s3.af-south-1.amazonaws.com"

#: The grid that all of the products are on.
CRS = "EPSG:6933"
PIXEL_M = 30
TILE_PX = 3200
TILE_M = PIXEL_M * TILE_PX
#: The lower left corner of tile x000/y000.
ORIGIN = (-17_376_000, -7_392_000)

READERS = 8

_S3 = "{http://s3.amazonaws.com/doc/2006-03-01/}"


class DEAfricaError(RuntimeError):
    """The store does not hold what was asked for, or not in the shape it
    has always had."""


@dataclass(frozen=True, order=True)
class Tile:
    x: int
    y: int

    @property
    def path(self) -> str:
        return f"x{self.x:03d}/y{self.y:03d}"

    @property
    def name(self) -> str:
        return f"x{self.x:03d}y{self.y:03d}"


@dataclass(frozen=True)
class Product:
    name: str
    version: str = "1-0-0"

    def key(self, tile: Tile, period: str, band: str) -> str:
        return (f"{self.name}/{self.version}/{tile.path}/{period}/"
                f"{self.name}_{tile.name}_{period}_{band}.tif")


def tiles_over(bbox=C.BBOX) -> list[Tile]:
    """Every tile that touches a bounding box in degrees."""
    from rasterio.warp import transform_bounds

    west, south, east, north = transform_bounds("EPSG:4326", CRS, *bbox)
    x0, y0 = ORIGIN

    def span(lo: float, hi: float, origin: int) -> range:
        return range(int((lo - origin) // TILE_M), int((hi - origin) // TILE_M) + 1)

    return [Tile(x, y) for x in span(west, east, x0) for y in span(south, north, y0)]


class Store:
    """The public bucket, over plain HTTPS."""

    def __init__(self, base: str = BUCKET):
        self.base = base.rstrip("/")

    def periods(self, product: Product, tile: Tile) -> list[str]:
        """The periods a tile has, oldest first: `2026-11--P1M`. None for a
        tile that is all sea."""
        prefix = f"{product.name}/{product.version}/{tile.path}/"
        return sorted(e.text[len(prefix):].rstrip("/")
                      for page in self._list(prefix, delimiter="/")
                      for e in page.iter(f"{_S3}Prefix")
                      if e.text and e.text != prefix and e.text.startswith(prefix))

    def prints(self, product: Product, tile: Tile) -> dict[str, str]:
        """Every file that a tile has, and the bucket's own digest of it. That
        is one request for some hundred files, and none of them is read."""
        return self.etags(f"{product.name}/{product.version}/{tile.path}/")

    def etags(self, prefix: str) -> dict[str, str]:
        """The files whose names begin so, each with the bucket's own digest."""
        return {f.findtext(f"{_S3}Key"): f.findtext(f"{_S3}ETag")
                for page in self._list(prefix) for f in page.iter(f"{_S3}Contents")}

    def _list(self, prefix: str, **more):
        token = None
        while True:
            query = {"list-type": "2", "prefix": prefix, **more}
            if token:
                query["continuation-token"] = token
            page = ET.fromstring(web.get(f"{self.base}/?{urllib.parse.urlencode(query)}"))
            yield page
            token = page.findtext(f"{_S3}NextContinuationToken")
            if not token:
                return

    def fetch(self, key: str, to: Path) -> Path:
        """Download one file into the directory `to`, once."""
        return web.download(f"{self.base}/{key}", to / key.rsplit("/", 1)[1])

    def processed(self, product: Product, tile: Tile, period: str) -> str:
        """When Digital Earth Africa made this file, from the record beside it."""
        key = (f"{product.name}/{product.version}/{tile.path}/{period}/"
               f"{product.name}_{tile.name}_{period}.stac-item.json")
        item = json.loads(web.get(f"{self.base}/{key}"))
        return item["properties"]["odc:processing_datetime"]


def covered(store: Store, product: Product, tiles: Iterable[Tile],
            pattern: str) -> dict[Tile, set[str]]:
    """The periods of each tile whose names match `pattern`, for the tiles
    that have any. A tile that is all sea has none, and is left out. One with
    land in it has to have some: without it there would be a hole in the map."""
    tiles = list(tiles)
    wanted = re.compile(pattern)
    with ThreadPoolExecutor(READERS) as pool:
        lists = pool.map(lambda t: store.periods(product, t), tiles)
    out = {t: {p for p in ps if wanted.fullmatch(p)}
           for t, ps in zip(tiles, lists, strict=True)}
    lost = [t.name for t, ps in out.items() if not ps and land(Frame.of([t])).any()]
    if lost:
        raise DEAfricaError(f"{product.name} has nothing for {', '.join(lost)}, which "
                            "is not all sea")
    return {t: ps for t, ps in out.items() if ps}


def in_all(by_tile: dict[Tile, set[str]]) -> list[str]:
    """The periods that every one of these tiles has, oldest first. One that
    is only partly there is still being written, or was never finished."""
    return sorted(set.intersection(*by_tile.values())) if by_tile else []


def fingerprint(store: Store, product: Product, tiles: Iterable[Tile], periods: Iterable[str],
                bands: Iterable[str]) -> str:
    """One digest of all these files. It changes when any of them is made again,
    also in a single tile and under the same name."""
    tiles, periods, bands = list(tiles), list(periods), list(bands)
    with ThreadPoolExecutor(READERS) as pool:
        prints = list(pool.map(lambda t: store.prints(product, t), tiles))
    whole = hashlib.sha256()
    for tile, held in zip(tiles, prints, strict=True):
        for key in (product.key(tile, period, band) for period in periods for band in bands):
            whole.update(f"{key} {held.get(key)}\n".encode())
    return whole.hexdigest()[:16]


def digest_of(store: Store, keys: Iterable[str]) -> str:
    """Names what is in these files, without reading them. One that is not there is an
    error, and not a hole in the map."""
    whole = hashlib.sha256()
    for key in keys:
        held = store.etags(key)
        if key not in held:
            raise DEAfricaError(f"{store.base} does not have {key}")
        whole.update(f"{key} {held[key]}\n".encode())
    return whole.hexdigest()[:16]


@dataclass(frozen=True)
class Frame:
    """The rectangle of the grid that a set of tiles fills."""

    x0: int
    y1: int
    columns: int
    rows: int

    @classmethod
    def of(cls, tiles: Iterable[Tile]) -> Frame:
        tiles = list(tiles)
        xs, ys = [t.x for t in tiles], [t.y for t in tiles]
        return cls(min(xs), max(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)

    @property
    def shape(self) -> tuple[int, int]:
        return self.rows * TILE_PX, self.columns * TILE_PX

    @property
    def transform(self):
        from rasterio.transform import from_origin

        return from_origin(ORIGIN[0] + self.x0 * TILE_M,
                           ORIGIN[1] + (self.y1 + 1) * TILE_M, PIXEL_M, PIXEL_M)

    def place(self, tile: Tile) -> tuple[slice, slice]:
        row, column = (self.y1 - tile.y) * TILE_PX, (tile.x - self.x0) * TILE_PX
        return slice(row, row + TILE_PX), slice(column, column + TILE_PX)


def mosaic(store: Store, product: Product, period: str, band: str, tiles: Iterable[Tile],
           frame: Frame, *, fill, dtype: str, work: Path):
    """One band of one period as an array over `frame`, `fill` where there is
    no tile. Each file has to be exactly the piece of the grid that its name
    says: one that is not would put a district's numbers on its neighbour."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    tiles = list(tiles)
    with ThreadPoolExecutor(READERS) as pool:
        paths = list(pool.map(lambda t: store.fetch(product.key(t, period, band), work), tiles))
    out = np.full(frame.shape, fill, dtype=dtype)
    for tile, path in zip(tiles, paths, strict=True):
        with rasterio.open(path) as src:
            corner = from_origin(ORIGIN[0] + tile.x * TILE_M,
                                 ORIGIN[1] + (tile.y + 1) * TILE_M, PIXEL_M, PIXEL_M)
            if (src.crs is None or src.crs.to_epsg() != 6933 or src.shape != (TILE_PX, TILE_PX)
                    or not src.transform.almost_equals(corner)):
                raise DEAfricaError(
                    f"{path.name} is not tile {tile.name} of the grid: {src.crs}, {src.shape}, "
                    f"{tuple(src.transform)[:6]}"
                )
            out[frame.place(tile)] = src.read(1)
    return out


def ground_size(lat: float) -> tuple[float, float]:
    """How wide and how tall a pixel of the grid is on the ground, metres. The
    grid keeps areas, not shapes: its 30 m are true at 30 degrees north, and at
    Freetown a pixel is 34 m by 26 m."""
    stretch = math.cos(math.radians(lat)) / math.cos(math.radians(30))
    return PIXEL_M * stretch, PIXEL_M / stretch


def circle(metres: float, wide: float, tall: float) -> list[int]:
    """The pixels no further than `metres` from one, from centre to centre, as a pile of
    rows: how many there are to each side of the middle in its own row, in the next one
    down, and so on. Pixels are `wide` by `tall` metres. It is the same upwards."""
    import numpy as np

    across = np.arange(int(metres / wide) + 2) * wide
    sides = [int((np.hypot(across, down * tall) <= metres).sum()) - 1
             for down in range(int(metres / tall) + 2)]
    return [s for s in sides if s >= 0]


def adds_up(values, metres: float, wide: float, tall: float, least: float, piece: int = 1600):
    """True where `values`, whole numbers, come to `least` or more when they are added up
    over the pixels no further than `metres` away, from centre to centre. Pixels are
    `wide` by `tall` metres. Beyond the edge there is nothing to add.

    A circle is a pile of rows, and the sum over a stretch of a row is the difference of
    the running sum at its two ends. It goes piece by piece, because the whole country is
    200 million pixels."""
    import numpy as np

    sides = circle(metres, wide, tall)
    side, reach = sides[0], len(sides) - 1
    rows, columns = values.shape
    out = np.zeros(values.shape, bool)

    def fill(top):
        first = max(0, top - reach)
        part = values[first:top + piece + reach]
        n = part.shape[0]
        running = np.zeros((n, columns + 2 * side + 1), np.int32)
        np.cumsum(part, axis=1, dtype=np.int32, out=running[:, side + 1:side + 1 + columns])
        running[:, side + 1 + columns:] = running[:, [side + columns]]
        total = np.zeros(part.shape, np.int32)
        for down, s in enumerate(sides[:n]):
            stretch = (running[:, side + s + 1:side + s + 1 + columns]
                       - running[:, side - s:side - s + columns])
            total[down:] += stretch[:n - down]
            if down:
                total[:n - down] += stretch[down:]
        here = out[top:top + piece]
        here[:] = total[top - first:][:here.shape[0]] >= least

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fill, range(0, rows, piece)))
    return out


def land(frame: Frame):
    """True where the country is: a pixel whose centre is inside a province."""
    return inside(fields.outline(), frame)


def inside(shapes: list[dict], frame: Frame, *, all_touched: bool = False):
    """True where these shapes are, which are in degrees: a pixel whose centre is
    inside one of them, or with `all_touched` any that one of them touches."""
    from rasterio.features import rasterize
    from rasterio.warp import transform_geom

    there = [transform_geom("EPSG:4326", CRS, shape) for shape in shapes]
    return rasterize(there, frame.shape, transform=frame.transform,
                     all_touched=all_touched).astype(bool)


def to_degrees(values, valid, frame: Frame, pixel_m: float, *, bbox=C.BBOX,
               coverage_min: float = C.OVERVIEW_MIN_VALID_FRACTION):
    """(values, valid, transform) on a latitude-longitude grid of about
    `pixel_m`, from the north-west corner of `bbox`.

    Each pixel is the mean of the valid 30 m pixels under it, and is valid
    itself where they cover at least `coverage_min` of it."""
    import numpy as np
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject
    from staging import METRES_PER_DEGREE

    west, south, east, north = bbox
    step = pixel_m / METRES_PER_DEGREE
    shape = math.ceil((north - south) / step), math.ceil((east - west) / step)
    grid = from_origin(west, north, step, step)

    def average(array):
        out = np.zeros(shape, dtype=np.float32)
        reproject(array.astype(np.float32), out, src_transform=frame.transform, src_crs=CRS,
                  dst_transform=grid, dst_crs="EPSG:4326", resampling=Resampling.average)
        return out

    share = average(valid)
    total = average(np.where(valid, values, 0))
    ok = share >= coverage_min
    return np.divide(total, share, out=np.zeros_like(total), where=ok), ok, grid
