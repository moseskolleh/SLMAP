"""Synthetic Earth Engine exports for the geo tier. ROADMAP 3.2, 3.6.

What Earth Engine writes for the flood layer is assumed, not observed (the
canary is the first observation): 2-band float32 GeoTIFFs in EPSG:4326,
`frequency` then `n_obs`, masked pixels written as -1 in both, one file or
many under fileDimensions, each a COG when cloudOptimized=True. make_export
writes exactly that, from a field built so that the checks downstream have
something to catch:

  - n_obs is a whole number of observations in [MIN_VALID_OBSERVATIONS, 400]
    and frequency is float32(wet / n_obs) for a whole number wet, so
    frequency x n_obs is integral on every valid pixel, as it is for a real
    mean of 0/1 water flags;
  - the north quarter is masked, and the south is not, so a y-flip shows;
  - a diagonal stripe of 'permanent water' is masked, so an x-flip or a
    transpose shows too;
  - frequency runs from exactly 0 in the west to exactly 1 in the east, so a
    rendering of it crosses every stop of the water palette.

A split export is windows of ONE source array, so the windows tile the grid
exactly and the merge can be checked against the unsplit file bit for bit.

Every generator takes a seed and prints it, and pytest shows the print when
a test fails.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import config as C
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.shutil import copy as rio_copy
from rasterio.transform import Affine

#: Earth Engine's metres-to-degrees at scale=30 in EPSG:4326, assumed to be
#: the equatorial degree. Staging checks a real export against it to 1%.
PIXEL_DEG = C.EXPORT_SCALE_M / 111319.49079327357
DESCRIPTIONS = ("frequency", "n_obs")
MAX_OBS = 400


@dataclass(frozen=True)
class Grid:
    """An export's pixel grid: origin at the bbox's north-west corner,
    square pixels, enough of them to cover the bbox."""

    west: float
    north: float
    pixel_deg: float
    width: int
    height: int

    @property
    def transform(self) -> Affine:
        return Affine(self.pixel_deg, 0.0, self.west, 0.0, -self.pixel_deg, self.north)


def grid_for(bbox: tuple[float, float, float, float], pixel_deg: float = PIXEL_DEG) -> Grid:
    west, south, east, north = bbox
    # The 1e-9 keeps a bbox that is a whole number of pixels from gaining one.
    width = math.ceil((east - west) / pixel_deg - 1e-9)
    height = math.ceil((north - south) / pixel_deg - 1e-9)
    return Grid(west, north, pixel_deg, width, height)


@dataclass(frozen=True)
class Field:
    frequency: np.ndarray  # float32, -1 where masked
    n_obs: np.ndarray  # float32 whole counts, -1 where masked
    wet: np.ndarray  # int64 whole counts, -1 where masked
    valid: np.ndarray  # bool


def make_field(height: int, width: int, *, seed: int = 0) -> Field:
    print(f"fixtures.make_field(height={height}, width={width}, seed={seed})")
    return _field(height, width, seed)


def _field(height: int, width: int, seed: int) -> Field:
    rng = np.random.default_rng(seed)
    n = rng.integers(C.MIN_VALID_OBSERVATIONS, MAX_OBS + 1, size=(height, width))
    # West to east, 0 to 1, with noise; the clip makes both ends exact.
    p = np.linspace(0.0, 1.0, width)[None, :] + rng.normal(0.0, 0.05, (height, width))
    wet = np.clip(np.rint(np.clip(p, 0.0, 1.0) * n), 0, n).astype(np.int64)

    rows, cols = np.indices((height, width))
    north_quarter = rows < height // 4
    centre = height * 0.6 + 0.3 * (cols - width / 2)
    stripe = np.abs(rows - centre) < max(2, height // 40)
    valid = ~(north_quarter | stripe)

    frequency = np.where(valid, (wet / n).astype(np.float32), np.float32(C.EXPORT_NODATA))
    n_obs = np.where(valid, n.astype(np.float32), np.float32(C.EXPORT_NODATA))
    return Field(
        frequency=frequency.astype(np.float32),
        n_obs=n_obs.astype(np.float32),
        wet=np.where(valid, wet, -1),
        valid=valid,
    )


@dataclass
class ExportFile:
    """One file of an export, as it is about to be written. `mutate` receives
    each of these and returns it changed, or None to leave the file out."""

    name: str
    index: tuple[int, int]  # (row, column) of this file in the split; (0, 0) if unsplit
    row_off: int  # this file's window in the whole grid
    col_off: int
    bands: list[np.ndarray]  # [frequency, n_obs]
    transform: Affine
    crs: str = "EPSG:4326"
    nodata: float | None = C.EXPORT_NODATA
    dtype: str = "float32"
    descriptions: tuple[str, ...] | None = DESCRIPTIONS


def split_offsets(size: int, parts: int) -> list[int]:
    """Window offsets as fileDimensions makes them: equal windows, the last
    one short."""
    step = math.ceil(size / parts)
    offsets = list(range(0, size, step))
    if len(offsets) != parts:
        raise ValueError(f"{size} pixels cannot be split into {parts} files of equal size")
    return offsets


def make_export(
    tmp: Path,
    *,
    stem: str,
    bbox: tuple[float, float, float, float] = C.FREETOWN_BBOX,
    pixel_deg: float = PIXEL_DEG,
    split: tuple[int, int] | None = None,
    seed: int = 0,
    as_ee_cog: bool = True,
    descriptions: bool = True,
    mutate: Callable[[ExportFile], ExportFile | None] | None = None,
) -> list[Path]:
    """Write an Earth Engine-like export into `tmp` and return its files,
    sorted by name.

    `stem` is the export's fileNamePrefix basename. Unsplit, the file is
    `<stem>.tif`; split into (rows, cols) files, each is
    `<stem>-RRRRRRRRRR-CCCCCCCCCC.tif`, named by its pixel offsets.
    `mutate` injects a defect: it sees every file before it is written.
    """
    print(f"fixtures.make_export(stem={stem!r}, bbox={bbox}, split={split}, seed={seed}, "
          f"as_ee_cog={as_ee_cog}, descriptions={descriptions})")
    grid = grid_for(bbox, pixel_deg)
    field = _field(grid.height, grid.width, seed)
    rows, cols = split or (1, 1)
    row_offs = split_offsets(grid.height, rows)
    col_offs = split_offsets(grid.width, cols)

    tmp = Path(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, r0 in enumerate(row_offs):
        r1 = row_offs[i + 1] if i + 1 < rows else grid.height
        for j, c0 in enumerate(col_offs):
            c1 = col_offs[j + 1] if j + 1 < cols else grid.width
            name = f"{stem}.tif" if split is None else f"{stem}-{r0:010d}-{c0:010d}.tif"
            f = ExportFile(
                name=name,
                index=(i, j),
                row_off=r0,
                col_off=c0,
                bands=[field.frequency[r0:r1, c0:c1].copy(), field.n_obs[r0:r1, c0:c1].copy()],
                transform=grid.transform @ Affine.translation(c0, r0),
                descriptions=DESCRIPTIONS if descriptions else None,
            )
            if mutate is not None:
                f = mutate(f)
                if f is None:
                    continue
            paths.append(write_geotiff(tmp / f.name, f, cog=as_ee_cog))
    return sorted(paths)


def write_geotiff(path: Path, f: ExportFile, *, cog: bool) -> Path:
    data = np.stack(f.bands).astype(f.dtype)
    profile = {
        "driver": "GTiff",
        "width": data.shape[2],
        "height": data.shape[1],
        "count": data.shape[0],
        "dtype": f.dtype,
        "crs": f.crs,
        "transform": f.transform,
        "nodata": f.nodata,
        "compress": "deflate",
    }

    def fill(dst):
        dst.write(data)
        for b, desc in enumerate(f.descriptions or (), start=1):
            dst.set_band_description(b, desc)

    if not cog:
        with rasterio.open(path, "w", **profile) as dst:
            fill(dst)
        return path
    # GDAL's COG driver lays the file out as Earth Engine's cloudOptimized
    # export does: tiled, with internal overviews. That layout is what makes
    # opening it for update unsafe, and every test that merges a fixture
    # exercises that. Earth Engine pyramids by MEAN unless told otherwise.
    with MemoryFile() as mem:
        with mem.open(**profile) as tmp:
            fill(tmp)
        with mem.open() as src:
            rio_copy(src, path, driver="COG", COMPRESS="DEFLATE", BLOCKSIZE=256,
                     RESAMPLING="AVERAGE")
    return path


def read_bands(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(frequency, n_obs) of one file, as float32 arrays."""
    with rasterio.open(path) as src:
        return src.read(1), src.read(2)
