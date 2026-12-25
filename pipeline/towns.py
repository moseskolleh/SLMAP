"""Where the towns are: ground with a fair share of built-up land around it.

The map of built-up ground is the World Settlement Footprint of 2019, by the German
space agency DLR. It says yes or no for every 10 m, from the pictures of Sentinel-1
and Sentinel-2 of that year. Digital Earth Africa keeps a copy, in a bucket that
needs no account, and this reads that one.

A town is more than its roofs. A single house in the fields is built-up ground too,
and the swamp between two quarters is not, although it is the first to flood. So a
pixel belongs to a town when WOFS_TOWN_BUILT of the ground within WOFS_TOWN_REACH_M
of it is built on. A patch of town smaller than that circle does not count, and a gap
in one that is smaller than it does. Most of what this finds is villages, the larger
ones: nothing in it knows what a place calls itself.

flood/water_seen.py leaves these places blank, as it does Freetown. Run by itself, this
prints what the two numbers find, what others would, and what is still outside. With
--worldcover it reads 400 MB more, a second map of built-up ground, and compares the two.
docs/methods/water-seen.md has the numbers from here:

    python3 pipeline/towns.py --worldcover
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402

BUCKET = "https://deafrica-input-datasets.s3.af-south-1.amazonaws.com"
CREDIT = "World Settlement Footprint 2019 by DLR, CC BY 4.0"

#: Their files are squares of this many degrees, named for the lower left corner,
#: and a little larger than that all round.
SQUARE = 2
#: What a pixel of 10 m holds: built-up or not.
BUILT = 255

#: Other numbers for WOFS_TOWN_BUILT and WOFS_TOWN_REACH_M, to see what hangs on them: one
#: changed at a time. The third is the circle, in metres, that a patch may not be smaller
#: than. On the map it is the same circle.
OTHERS = ((0.05, 250, 250), (0.20, 250, 250), (0.30, 250, 250), (0.10, 150, 250),
          (0.10, 400, 250), (0.10, 250, 150), (0.10, 250, 400))
#: Metres from the point that OpenStreetMap has for a town within which it is found.
#: Some of those points are beside the town.
CLOSE = 1000

#: Another map, to compare with: ESA WorldCover of 2021, in squares of three degrees that
#: are named for the lower left corner. It has a number for each kind of ground.
WORLDCOVER = "https://esa-worldcover.s3.eu-central-1.amazonaws.com"
THREE, BUILT_UP = 3, 50


def files(bbox=C.BBOX) -> list[str]:
    """The files that a bounding box needs, as they are named in the bucket."""
    west, south, east, north = bbox

    def corners(lo: float, hi: float) -> range:
        return range(math.floor(lo / SQUARE) * SQUARE, math.ceil(hi / SQUARE) * SQUARE, SQUARE)

    names = [f"{x}_{y}" for x in corners(west, east) for y in corners(south, north)]
    return [f"wsf_2019/{n}/WSF2019_v1_{n}.tif" for n in names]


class Footprint:
    """The map of 2019, in the bucket."""

    def __init__(self, store: D.Store | None = None):
        self.store = store or D.Store(BUCKET)

    def fingerprint(self) -> str:
        """Names what is in the files, without reading them. One that is not there
        is an error: its towns would be back on the map as ground that stays dry."""
        whole = hashlib.sha256()
        for key in files():
            held = self.store.etags(key)
            if key not in held:
                raise D.DEAfricaError(f"{self.store.base} does not have {key}")
            whole.update(f"{key} {held[key]}\n".encode())
        return whole.hexdigest()[:16]

    def built(self, frame: D.Frame, work: Path):
        """How much of each pixel of `frame` is built on, from 0 to BUILT."""
        import numpy as np
        import rasterio
        from rasterio.vrt import WarpedVRT
        from rasterio.warp import Resampling
        from rasterio.windows import Window

        with ThreadPoolExecutor(D.READERS) as pool:
            paths = list(pool.map(lambda key: self.store.fetch(key, work), files()))
        rows, columns = frame.shape
        out = np.zeros(frame.shape, np.uint8)
        for path in paths:
            with rasterio.open(path) as src:
                if src.crs is None or src.crs.to_epsg() != 4326 or src.dtypes != ("uint8",):
                    raise D.DEAfricaError(f"{path.name} is not a map of 10 m in degrees: "
                                          f"{src.crs}, {src.dtypes}")
                with WarpedVRT(src, crs=D.CRS, transform=frame.transform, width=columns,
                               height=rows, resampling=Resampling.average) as there:
                    for row in range(0, rows, D.TILE_PX):
                        for column in range(0, columns, D.TILE_PX):
                            here = (slice(row, row + D.TILE_PX), slice(column, column + D.TILE_PX))
                            part = there.read(1, window=Window(column, row, D.TILE_PX, D.TILE_PX))
                            # They overlap by a kilometre, and say the same there.
                            np.maximum(out[here], part, out=out[here])
        if not out.any():
            raise D.DEAfricaError("not one pixel of the country is built on")
        return out

    def over(self, frame: D.Frame, work: Path):
        """True in the towns and larger villages of `frame`."""
        return town(self.built(frame, work), C.WOFS_TOWN_BUILT, C.WOFS_TOWN_REACH_M)


def town(built, share: float, metres: float, smallest: float | None = None):
    """True where `share` of the ground within `metres` is built on, in patches no smaller
    than a circle of `smallest` metres, or else of `metres`."""
    wide, tall = D.ground_size(C.CENTER[1])
    return whole(built_around(built, metres, wide, tall, share * BUILT), smallest or metres)


def built_around(built, metres: float, wide: float, tall: float, least: float):
    """True where the mean of `built` over the pixels no further than `metres` away is
    `least` or more. Beyond the edge nothing is built, and that counts as ground."""
    sides = D.circle(metres, wide, tall)
    pixels = 2 * sum(2 * s + 1 for s in sides) - (2 * sides[0] + 1)
    return D.adds_up(built, metres, wide, tall, least * pixels)


def whole(mask, metres: float):
    """`mask` without its patches that are smaller than a circle of `metres`, and with
    its gaps that are smaller than one filled."""
    import numpy as np
    from rasterio.features import sieve

    # The grid keeps areas, so this is the same number of pixels everywhere.
    circle = round(math.pi * metres**2 / D.PIXEL_M**2)
    return sieve(mask.astype(np.uint8), circle, connectivity=4).astype(bool)


def pieces(mask) -> list[dict]:
    """The outline of every patch, in pixels."""
    from rasterio.features import shapes

    return [outline for outline, _ in shapes(mask.astype("uint8"), mask=mask, connectivity=4)]


def named(frame: D.Frame, *kinds: str) -> list[tuple[str, int, int]]:
    """(name, row, column) of the places that OpenStreetMap calls one of `kinds`, outside
    Freetown."""
    from rasterio.warp import transform

    doc = json.loads((C.DATA / "places-osm.json").read_text())
    places = [dict(zip(doc["columns"], row, strict=False)) for row in doc["places"]]
    places = [p for p in places if p["kind"] in kinds and p["district"] not in C.WOFS_LEFT_OUT]
    xs, ys = transform("EPSG:4326", D.CRS, [p["lng"] for p in places], [p["lat"] for p in places])
    spots = [~frame.transform * at for at in zip(xs, ys, strict=True)]
    return [(p["name"], int(row), int(column))
            for p, (column, row) in zip(places, spots, strict=True)]


def nearest(found, row: int, column: int) -> float:
    """Metres from a pixel to the nearest one that is `found`, or infinity beyond CLOSE."""
    import numpy as np

    wide, tall = D.ground_size(C.CENTER[1])
    down, across = int(CLOSE / tall), int(CLOSE / wide)
    top, left = max(row - down, 0), max(column - across, 0)
    rows, columns = np.nonzero(found[top:row + down + 1, left:column + across + 1])
    metres = np.hypot((rows + top - row) * tall, (columns + left - column) * wide)
    return float(metres.min(initial=math.inf))


def km2(mask) -> float:
    return float(mask.sum()) * D.PIXEL_M**2 / 1e6


def show_others(built, ground, frame: D.Frame) -> None:
    """The numbers of config.py, and what else they might have been."""
    big, villages = named(frame, "city", "town"), named(frame, "village")
    houses = built[ground].sum()
    print(f"| Built on | Within | Smallest patch, hectares | Ground, km² | Of all that is built "
          f"on, in it | Patches | Cities and towns with some of it within {CLOSE / 1000:g} km of "
          f"their point, of {len(big)} | Villages with their point in it, of {len(villages):,} |")
    print("|---|---|---|---|---|---|---|---|")
    ours = C.WOFS_TOWN_BUILT, C.WOFS_TOWN_REACH_M, C.WOFS_TOWN_REACH_M
    for share, metres, smallest in (ours, *OTHERS):
        found = town(built, share, metres, smallest) & ground
        near = sum(nearest(found, row, column) <= CLOSE for _, row, column in big)
        print(f"| {share:.0%} | {metres} m | {math.pi * smallest**2 / 1e4:.0f} | "
              f"{km2(found):,.0f} | {built[found].sum() / houses:.0%} | {len(pieces(found)):,} | "
              f"{near} | {sum(found[r, c] for _, r, c in villages)} |")


def show_found(built, found, ground, frame: D.Frame) -> None:
    """Which places the numbers of config.py find, and how much they do not."""
    from rasterio.features import rasterize

    outlines = pieces(found)
    number = rasterize(zip(outlines, range(1, len(outlines) + 1), strict=True), found.shape,
                       dtype="int32")
    left, said = set(range(1, len(outlines) + 1)), []
    for kinds, what in ((("city", "town"), "a city or town"), (("village",), "a village"),
                        (("hamlet",), "a hamlet")):
        places = named(frame, *kinds)
        inside = [n for _, r, c in places if (n := int(number[r, c]))]
        said.append(f"{len(left & set(inside))} have the point of {what}")
        left -= set(inside)
        print(f"\nOf {len(places):,} places that are {what} in OpenStreetMap, {len(inside):,} "
              f"have their point in it, {len(inside) / len(places):.0%}.", end="")
        if len(places) - len(inside) < 10:
            print(" The others are beside it: " + ", ".join(
                f"{name} by {nearest(found, r, c):.0f} m" for name, r, c in places
                if not number[r, c]) + ".", end="")
    print(f"\n\nOf its {len(outlines)} patches " + ", of the others ".join(said)
          + f", and {len(left)} have none.")
    houses = km2(built[ground] / BUILT)
    print(f"\nBuilt on in 2019 outside Freetown: {houses:,.0f} km². Not in it: "
          f"{1 - km2(built[found] / BUILT) / houses:.0%} of that.")


def worldcover(frame: D.Frame, work: Path):
    """How much of each pixel is built-up on the other map, from 0 to BUILT."""
    import numpy as np
    import rasterio
    from rasterio.transform import Affine
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import Resampling

    west, south, east, north = C.BBOX
    out, size = np.zeros(frame.shape, np.uint8), D.TILE_PX
    for x in range(math.floor(west / THREE) * THREE, math.ceil(east), THREE):
        for y in range(math.floor(south / THREE) * THREE, math.ceil(north), THREE):
            path = D.Store(WORLDCOVER).fetch(
                f"v200/2021/map/ESA_WorldCover_10m_2021_v200_N{y:02d}W{-x:03d}_Map.tif", work)
            with rasterio.open(path) as src:
                for row in range(0, frame.shape[0], size):
                    for column in range(0, frame.shape[1], size):
                        # The kind of ground at every 10 m, and then the share of nine.
                        fine = (frame.transform * Affine.translation(column, row)
                                * Affine.scale(1 / 3))
                        with WarpedVRT(src, crs=D.CRS, transform=fine, width=3 * size,
                                       height=3 * size, resampling=Resampling.nearest) as there:
                            nine = (there.read(1) == BUILT_UP).reshape(size, 3, size, 3)
                        part = np.round(nine.mean((1, 3)) * BUILT).astype(np.uint8)
                        here = (slice(row, row + size), slice(column, column + size))
                        np.maximum(out[here], part, out=out[here])
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="What the numbers for a town find.")
    parser.add_argument("--worldcover", action="store_true",
                        help="compare with ESA WorldCover as well, 400 MB")
    second = parser.parse_args(argv).worldcover

    footprint, work = Footprint(), C.WORK / "towns"
    frame = D.Frame.of(D.tiles_over())
    built = footprint.built(frame, work / footprint.fingerprint())
    land = D.land(frame)
    ground = land & ~D.inside(fields.districts(C.WOFS_LEFT_OUT), frame, all_touched=True)
    show_others(built, ground, frame)
    found = town(built, C.WOFS_TOWN_BUILT, C.WOFS_TOWN_REACH_M) & ground
    print(f"\nWith {C.WOFS_TOWN_BUILT:.0%} and {C.WOFS_TOWN_REACH_M} m, as on the map:", end="")
    show_found(built, found, ground, frame)
    if second:
        other = town(worldcover(frame, work / "worldcover"), C.WOFS_TOWN_BUILT,
                     C.WOFS_TOWN_REACH_M) & ground
        print(f"\nThe same by ESA WorldCover 2021: {km2(other):,.0f} km², and "
              f"{km2(other & found):,.0f} of them are in both.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
