"""A small Digital Earth Africa of our own, for the tests: whatever they put in
it, on the real grid, with the real names, and no network."""
import datetime as dt

import fields
import numpy as np
import rasterio
from deafrica import CRS, ORIGIN, PIXEL_M, TILE_M, TILE_PX, Product, Tile
from rasterio.transform import from_origin


class FakeStore:
    def __init__(self, root):
        self.root = root
        #: (product name, tile) -> the periods it has
        self.held: dict[tuple[str, Tile], set[str]] = {}
        self.fetched: list[str] = []
        #: (product name, period) -> when it was made, where that is not when
        #: Digital Earth Africa usually makes it.
        self.made: dict[tuple[str, str], str] = {}

    def put(self, product: Product, tile: Tile, period: str, band: str, values, *,
            dtype="float32", transform=None):
        """`values`: a number for the whole tile, or an array of it."""
        path = self.root / product.key(tile, period, band)
        path.parent.mkdir(parents=True, exist_ok=True)
        array = np.broadcast_to(np.asarray(values, dtype=dtype), (TILE_PX, TILE_PX))
        corner = transform or from_origin(ORIGIN[0] + tile.x * TILE_M,
                                          ORIGIN[1] + (tile.y + 1) * TILE_M, PIXEL_M, PIXEL_M)
        with rasterio.open(path, "w", driver="GTiff", width=TILE_PX, height=TILE_PX, count=1,
                           dtype=dtype, crs=CRS, transform=corner, tiled=True,
                           compress="deflate") as dst:
            dst.write(array, 1)
        self.held.setdefault((product.name, tile), set()).add(period)

    def periods(self, product, tile):
        return sorted(self.held.get((product.name, tile), ()))

    def prints(self, product, tile):
        """In the bucket it is a digest of the file. Here it is when it was made."""
        return {product.key(tile, period, band): self.processed(product, tile, period)
                for period in self.periods(product, tile)
                for band in ("ndvi_mean", "clear_count", "count_wet", "count_clear")}

    def fetch(self, key, to):
        self.fetched.append(key)
        return self.root / key

    def processed(self, product, tile, period):
        if (product.name, period) in self.made:
            return self.made[product.name, period]
        if period.endswith("--P1M"):  # on the 5th of the next month
            return f"{fields.ended(period) + dt.timedelta(days=4)}T00:00:00Z"
        return f"{period[:7]}-28T00:00:00Z"


class FakeFootprint:
    """The map of built-up ground, without a map. `mark`, if there is one, says which
    pixels of a frame belong to a town."""

    def __init__(self, mark=None, name="no towns"):
        self.mark, self.name = mark, name

    def fingerprint(self):
        return self.name

    def over(self, frame, work):
        return np.zeros(frame.shape, bool) if self.mark is None else self.mark(frame)
