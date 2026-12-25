"""What covers the ground: ESA WorldCover of 2021, which has a number for every 10 m.

The European Space Agency's map, made from the pictures of Sentinel-1 and Sentinel-2 of that
year. It is in a public bucket that needs no account, as files of three degrees each way that
are named for their lower left corner. Those of Sierra Leone are four, 400 MB together.

  files         which of them have some of a bounding box in them
  WorldCover    the map, on the radar's grid

flood/water_in_rains.py leaves bare and built-up ground blank by it. flood/check_radar.py
looks for trees in it, and towns.py compares its own map of built-up ground with this one.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402

BUCKET = "https://esa-worldcover.s3.eu-central-1.amazonaws.com"
#: As the files themselves have it.
CREDIT = ("ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) "
          "processed by ESA WorldCover consortium, CC BY 4.0")
#: Degrees, a side of a file.
SQUARE = 3
#: Their numbers for the kinds of ground that are asked for here.
TREES, BUILT_UP, BARE, MANGROVES = 10, 50, 60, 95


def files(bounds: tuple[float, float, float, float] = C.BBOX) -> list[str]:
    """The files that these bounds need, as they are named in the bucket."""
    west, south, east, north = bounds
    rows, columns = (range(math.floor(lo / SQUARE) * SQUARE, math.ceil(hi), SQUARE)
                     for lo, hi in ((south, north), (west, east)))
    return [f"v200/2021/map/ESA_WorldCover_10m_2021_v200_N{y:02d}W{-x:03d}_Map.tif"
            for y in rows for x in columns]


class WorldCover:
    """The map, in its bucket."""

    def __init__(self, store: D.Store | None = None):
        self.store = store or D.Store(BUCKET)

    def fingerprint(self) -> str:
        return D.digest_of(self.store, files())

    def has(self, kinds: tuple[int, ...], box, work: Path):
        """True for the pixels of a radar.Box whose middle is ground of one of these kinds."""
        import numpy as np
        from flood import radar

        out = np.zeros(box.shape, bool)
        for key in files(box.bounds):
            out |= np.isin(radar.onto(box, self.store.fetch(key, work), 0), kinds)
        return out
