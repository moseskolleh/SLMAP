"""What a layer's own code hands to the code that draws it.

A layer is made in two halves. The first knows the subject: which months to
use, what counts as water, how high a stream bed is. It ends in a field, one
number for each pixel of a grid, in a GeoTIFF. The second knows nothing of the
subject: rastertiles.py paints that file in the colours of the legend and
site_layers.py puts it on the site. This is what they agree on.

A layer's module has one function for the outside, `plan()`. It says what the
layer would be made from now, which is quick to find out, and how to make it,
which is not. site_layers.py compares the first with what the site already has
and calls the second only when they differ.
"""
from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

#: The value of a pixel that has none. Far outside anything a layer measures;
#: config.EXPORT_NODATA, which is -1, is an ordinary vegetation anomaly.
NODATA = -9999.0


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


@dataclass(frozen=True)
class Plan:
    #: Everything that decides what the layer looks like, as plain JSON. Two
    #: plans that are the same make the same layer.
    recipe: dict
    build: Callable[[Path], Field]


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
