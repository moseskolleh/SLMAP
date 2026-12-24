"""Vegetation health: is it greener or browner here than in recent years?

Digital Earth Africa measures how green every 30 m of the continent was in each
month since 2017 (the mean NDVI of the month) and how many clear views that is
from. This sets the newest month against the same month in the years before it:
the month, less the middle value of those years. The result is a difference in
NDVI. docs/methods/vegetation-anomaly.md is the page for it.

Why not their own anomaly
-------------------------
They publish one ready made, against 1984 to 2020, and this layer was first
made from it. But they advise against that baseline where a pixel has fewer
than about 30 clear views in it, and in Sierra Leone nine in ten pixels have
fewer in November. Where cloud is that common, the early years are hardly there.
The years since 2017 are few, but they are measured often, and by nearly the
same satellites.

Which month
-----------
The newest one in which most of the country can be judged. That is not always
the newest one there is: from June to September cloud hides nearly all of it. So
from about May the map goes on showing the last clear month, and says which.

A month also has to be whole. Digital Earth Africa made November 2024 on the 8th
of that month, from about its first week, and never again. In the dry season a
week can be enough for most of the country, and the map would then name a month
and show seven days of it. So a month that was made before it was over is passed
by, until it is made again. It is not one of the earlier years either.

How many pixels a month has can be known from small files, the numbers of clear
views. The NDVI itself is forty times their size, some 600 MB for a month of the
country, and is read for the chosen month and its earlier years alone. That is
done a tile at a time, and each tile's files are deleted once they are used: all
of them together are six gigabytes.
"""
from __future__ import annotations

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402

LAYER = "vegetation-anomaly"
BAND = "change"

#: Their name for the product. What is read from it is `ndvi_mean`, the month's
#: own NDVI, and not their anomaly.
GREENNESS = D.Product("ndvi_anomaly")
WATER = D.Product("wofs_ls_summary_alltime")

MONTHLY = r"\d{4}-\d{2}--P1M"

#: A year of months without a usable one means something else is wrong.
LOOK_BACK = 12


def credit(month: str) -> str:
    """Copernicus asks for the years of its data: the month's own, and those
    that it is set against."""
    return ("Digital Earth Africa, NDVI Anomaly (monthly mean NDVI), CC BY 4.0. Contains modified "
            f"Copernicus Sentinel data {C.NDVI_FIRST_YEAR}-{month[:4]}, and Landsat data courtesy "
            "of the U.S. Geological Survey")


def settings() -> dict:
    return {
        "algorithm": C.NDVI_ALGORITHM_VERSION,
        "first_year": C.NDVI_FIRST_YEAR,
        "look_back": LOOK_BACK,
        "min_earlier_years": C.NDVI_MIN_EARLIER_YEARS,
        "min_clear_views": C.NDVI_MIN_CLEAR_VIEWS,
        "max_water_frequency": C.NDVI_MAX_WATER_FREQUENCY,
        "min_month_cover": C.NDVI_MIN_MONTH_COVER,
        "min_pixel_cover": C.OVERVIEW_MIN_VALID_FRACTION,
        "pixel_m": C.NDVI_PIXEL_M,
        "outline": fields.outline_digest(),
    }


def plan(store: D.Store | None = None) -> fields.Plan:
    store = store or D.Store()
    tiles = D.tiles_over()
    have = D.covered(store, GREENNESS, tiles, MONTHLY)
    months = [m for m in D.in_all(have) if int(m[:4]) >= C.NDVI_FIRST_YEAR]
    if not months:
        raise D.DEAfricaError(f"no month of {GREENNESS.name} is there for all of the country")
    water = D.in_all(D.covered(store, WATER, have, r"\d{4}--P\d+Y"))
    if not water:
        raise D.DEAfricaError(f"no period of {WATER.name} is there for all of the country")
    made = whole(store, min(have), months)
    recent = [m for m in months[-LOOK_BACK:] if m in made]
    if not recent:
        raise D.DEAfricaError(f"none of the last {LOOK_BACK} months was made after it was over")

    recipe = {
        **settings(),
        # Not the month that will be shown, which takes some work to know, but
        # what decides it and its colours: all the months there are, because
        # they can come out late and out of turn, and the digest of the files,
        # because one can be made again under the same name.
        "months": list(made),
        "files": D.fingerprint(store, GREENNESS, sorted(have), made, ("ndvi_mean", "clear_count")),
        "water_record": water[-1],
    }
    return fields.Plan(recipe,
                       lambda work: build(store, sorted(have), recent, list(made), water[-1], work),
                       newest=recent[-1][:7])


def whole(store: D.Store, tile: D.Tile, months: list[str]) -> dict[str, str]:
    """When each of these months was made, less those that were made before
    they were over. One tile answers for all: they are made together, most of
    them within the hour and all of them within a day."""
    with ThreadPoolExecutor(D.READERS) as pool:
        made = dict(zip(months, pool.map(lambda m: store.processed(GREENNESS, tile, m), months),
                        strict=True))
    for month, when in list(made.items()):
        if when[:10] < fields.ended(month).isoformat():
            print(f"  {month[:7]} is passed by: it was made on {when[:10]}, before it was over")
            del made[month]
    return made


def limits(layer: str = LAYER) -> tuple[float, float]:
    """The ends of the layer's legend, from the manifest."""
    import publish

    [entry] = [x for x in publish.load()["layers"] if x["id"] == layer]
    lo, hi = entry["domain"]
    return lo, hi


def years_before(month: str, months: list[str]) -> list[str]:
    """The same month in the years before it, oldest first."""
    return sorted(m for m in months if m[4:] == month[4:] and m < month)


def build(store: D.Store, tiles: list[D.Tile], recent: list[str], months: list[str],
          water_period: str, work: Path) -> fields.Field:
    """`recent`: the months that can be shown. `months`: those and all the ones
    before them, that they are set against."""
    import numpy as np

    frame = D.Frame.of(tiles)
    small = work / GREENNESS.name

    def seen(period):
        views = D.mosaic(store, GREENNESS, period, "clear_count", tiles, frame,
                         fill=0, dtype="int8", work=small)
        return views >= C.NDVI_MIN_CLEAR_VIEWS

    water = D.mosaic(store, WATER, water_period, "frequency", tiles, frame,
                     fill=np.nan, dtype="float32", work=work / WATER.name)
    # A pixel that was never seen clearly compares as false, and stays ground.
    ground = D.land(frame) & ~(water >= C.NDVI_MAX_WATER_FREQUENCY)
    del water

    for month in reversed(recent):
        earlier = years_before(month, months)
        years = np.zeros(frame.shape, dtype="uint8")
        for period in earlier:
            years += seen(period)
        usable = ground & seen(month) & (years >= C.NDVI_MIN_EARLIER_YEARS)
        cover = usable.sum() / ground.sum()
        shown = cover >= C.NDVI_MIN_MONTH_COVER
        print(f"  {month[:7]}: {cover:.0%} of the country can be judged"
              + ("" if shown else ", too little to show"))
        if shown:
            break
    else:
        raise D.DEAfricaError(f"none of the last {LOOK_BACK} months covers enough of the country")
    del years

    change = np.zeros(frame.shape, dtype="float32")
    for tile in tiles:
        place = frame.place(tile)
        if usable[place].any():
            change[place] = against(store, tile, month, earlier, work)
    lost = float((usable & ~np.isfinite(change)).sum() / usable.sum())
    if lost > 0.01:
        raise D.DEAfricaError(f"{lost:.1%} of the pixels with enough clear views have no NDVI: "
                              "the files no longer mean what the methods page says")
    usable &= np.isfinite(change)

    # A few pixels, under a cloud that was missed or on a field that burnt, are
    # far beyond the legend. They are held at its ends, which say "or more",
    # before anything is averaged: one of them would otherwise drag the eight
    # around it along.
    lo, hi = limits()
    beyond = float(((change < lo) | (change > hi))[usable].mean())
    change = np.clip(np.where(usable, change, 0), lo, hi)
    print(f"  against {len(earlier)} earlier years: half of it is above "
          f"{np.median(change[usable]):+.3f}, {(change[usable] < 0).mean():.0%} is below zero, "
          f"{beyond:.1%} is beyond the ends of the legend")

    values, valid, grid = D.to_degrees(change, usable, frame, C.NDVI_PIXEL_M)
    path = fields.write(work / f"{LAYER}.tif", fields.held(values, lo, hi), valid, grid, BAND)
    return fields.Field(
        path=path,
        band=BAND,
        period=month[:7],
        updated=max(store.processed(GREENNESS, t, month) for t in tiles),
        credit=credit(month),
    )


def against(store: D.Store, tile: D.Tile, month: str, earlier: list[str], work: Path):
    """One tile of the month's NDVI, less the middle value of the earlier years
    in which the pixel had enough clear views. NaN where there are none."""
    import numpy as np

    frame = D.Frame.of([tile])
    folder = work / f"{GREENNESS.name}-{tile.name}"
    keys = [GREENNESS.key(tile, period, "ndvi_mean") for period in (month, *earlier)]
    with ThreadPoolExecutor(D.READERS) as pool:
        list(pool.map(lambda key: store.fetch(key, folder), keys))

    def read(period, band, fill, dtype, where):
        return D.mosaic(store, GREENNESS, period, band, [tile], frame,
                        fill=fill, dtype=dtype, work=where)

    stack = np.stack([read(p, "ndvi_mean", np.nan, "float32", folder) for p in earlier])
    for layer, period in zip(stack, earlier, strict=True):
        views = read(period, "clear_count", 0, "int8", work / GREENNESS.name)
        layer[views < C.NDVI_MIN_CLEAR_VIEWS] = np.nan
    out = read(month, "ndvi_mean", np.nan, "float32", folder) - middle(stack)
    shutil.rmtree(folder, ignore_errors=True)
    return out


def middle(stack):
    """The median down the first axis, of the values that are there. What
    np.nanmedian gives, in a tenth of the time. `stack` is sorted in place."""
    import numpy as np

    stack[~np.isfinite(stack)] = np.nan
    stack.sort(axis=0)  # NaN comes last
    n = np.isfinite(stack).sum(axis=0)
    low, high = np.maximum(n - 1, 0) // 2, np.minimum(n // 2, len(stack) - 1)
    pair = [np.take_along_axis(stack, k[None], axis=0)[0] for k in (low, high)]
    return (pair[0] + pair[1]) / 2
