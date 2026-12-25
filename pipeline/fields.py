"""What a layer's own code hands to the code that draws it.

A layer is made in two halves. The first knows the subject: which months to
use, what counts as water, how high a stream bed is. It ends in a field, one
number for each pixel of a grid, in a GeoTIFF. The second knows nothing of the
subject: rastertiles.py paints that file in the colours of the legend and
site_layers.py puts it on the site. This is what they agree on.

A layer's module has two functions for the outside. `plan()` says what the
layer would be made from now, which is quick to find out, and how to make it,
which is not. site_layers.py compares the first with what the site already has
and calls the second only when they differ. `settings()` is the part of the
first that this repository decides. It asks nobody, so it is known when the
source cannot be reached, and then says whether the site's copy may stay.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

#: The value of a pixel that has none. Far outside anything a layer measures;
#: config.EXPORT_NODATA, which is -1, is a value that NDVI can have.
NODATA = -9999.0

#: The country, as its five provinces: what every layer is cut to.
OUTLINE = C.DATA / "sle-adm1.geojson"
#: The sixteen districts, for a layer that leaves one out.
DISTRICTS = C.DATA / "sle-adm2.geojson"


@dataclass(frozen=True)
class Field:
    """A layer's numbers, and what a reader should be told about them."""

    path: Path
    band: str
    #: `2026-11` for a month, `2021` for a year, `2010-2014` for some.
    period: str
    #: When the numbers were made, ISO 8601.
    updated: str
    #: Who to thank for the data underneath.
    credit: str
    #: Seen from afar, a point of the map is as wide as many pixels. It is drawn when at
    #: least this share of them has a value.
    cover: float = C.OVERVIEW_MIN_VALID_FRACTION


@dataclass(frozen=True)
class Plan:
    #: Everything that decides what the layer looks like, as plain JSON. Two
    #: plans that are the same make the same layer.
    recipe: dict
    build: Callable[[Path], Field]
    #: The newest month that the source has, `2026-11`, where a new one is due
    #: every month. None for a source that is finished.
    newest: str | None = None


def outline() -> list[dict]:
    """The shapes in OUTLINE, in degrees."""
    return [f["geometry"] for f in json.loads(OUTLINE.read_text())["features"]]


def outline_digest() -> str:
    """Names what is in OUTLINE. It belongs in the settings of every layer:
    without it, a layer would stay cut to the old border when a new one comes."""
    return hashlib.sha256(OUTLINE.read_bytes()).hexdigest()[:16]


def districts(pcodes) -> list[dict]:
    """The shapes of these districts, in degrees. One that is not in DISTRICTS is an
    error: left out is what the methods page says of it, and nothing would show that
    it was not."""
    shapes = {f["properties"]["pcode"]: f["geometry"]
              for f in json.loads(DISTRICTS.read_text())["features"]}
    if lost := sorted(set(pcodes) - set(shapes)):
        raise ValueError(f"{DISTRICTS.name} has no district {', '.join(lost)}")
    return [shapes[p] for p in pcodes]


def districts_digest(pcodes) -> str:
    """Names the shapes of these districts, for the settings of a layer that leaves
    them out."""
    named = dict(zip(pcodes, districts(pcodes), strict=True))
    return hashlib.sha256(json.dumps(named, sort_keys=True).encode()).hexdigest()[:16]


def ended(month: str) -> dt.date:
    """The first day on which a month, `2026-11`, is over."""
    year, number = int(month[:4]), int(month[5:7])
    return dt.date(year + number // 12, number % 12 + 1, 1)


def held(values, lo: float, hi: float):
    """`values`, none beyond the ends of the legend, as they go into the file.
    The file has 32 bits for a number, and 0.15 in 32 bits is a little more than
    0.15: rastertiles.py would refuse it, as it should."""
    import numpy as np

    low, high = np.float32(lo), np.float32(hi)
    if float(low) < lo:  # as a float32 it would be compared in 32 bits, and equal
        low = np.nextafter(low, np.float32(np.inf))
    if float(high) > hi:
        high = np.nextafter(high, np.float32(-np.inf))
    return np.clip(np.asarray(values, dtype=np.float32), low, high)


def write(path: Path, values, valid, transform, band: str) -> Path:
    """One band in EPSG:4326, NODATA where `valid` is false."""
    import numpy as np
    import rasterio

    height, width = values.shape
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", width=width, height=height, count=1,
                       dtype="float32", nodata=NODATA, crs=f"EPSG:{C.EPSG}",
                       transform=transform, tiled=True, blockxsize=512, blockysize=512,
                       compress="deflate", predictor=3, num_threads="all_cpus") as dst:
        dst.set_band_description(1, band)
        dst.write(np.where(valid, values, NODATA).astype(np.float32), 1)
    return path
