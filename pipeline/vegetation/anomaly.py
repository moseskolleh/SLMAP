"""Vegetation health: is it greener or browner here than is usual for the month?

Digital Earth Africa answers that every month for the whole continent, at 30 m:
the mean NDVI of the month, less the mean of the same month in 1984-2020,
divided by how much that month varied from year to year. This does not work the
anomaly out again. It decides which month to show and which pixels to believe,
and puts those on the map. docs/methods/vegetation-anomaly.md is the page for it.

Which month
-----------
The newest one in which most of the country can be judged. That is not always
the newest one there is. A pixel has an anomaly only where its baseline has ten
clear views of that month, and from June to September cloud leaves nearly none:
in July and August not one pixel in a thousand. So from May the map goes on
showing April, and says April, until November is out.

How many pixels a month has can be known from two small files, the number of
views in the baseline and the number in the month. The anomaly itself is
fifteen times their size, and is downloaded for the chosen month alone.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import deafrica as D  # noqa: E402
import fields  # noqa: E402

LAYER = "vegetation-anomaly"
BAND = "z"

ANOMALY = D.Product("ndvi_anomaly")
BASELINE = D.Product("ndvi_climatology_ls")
WATER = D.Product("wofs_ls_summary_alltime")

MONTHLY = r"\d{4}-\d{2}--P1M"
FIRST, LAST = C.NDVI_BASELINE_YEARS
BASELINE_PERIOD = f"{FIRST}--P{LAST - FIRST + 1}Y"
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

#: A year of months without a usable one means something else is wrong.
LOOK_BACK = 12

CREDIT = ("Digital Earth Africa, NDVI Anomaly, CC BY 4.0. Contains modified Copernicus Sentinel "
          "data, and Landsat data courtesy of the U.S. Geological Survey")


def plan(store: D.Store | None = None) -> fields.Plan:
    store = store or D.Store()
    tiles = D.tiles_over()
    have = D.covered(store, ANOMALY, tiles, MONTHLY)
    months = D.in_all(have)
    if not months:
        raise D.DEAfricaError(f"no month of {ANOMALY.name} is there for all of the country")
    water = D.in_all(D.covered(store, WATER, have, r"\d{4}--P\d+Y"))
    if not water:
        raise D.DEAfricaError(f"no period of {WATER.name} is there for all of the country")

    recipe = {
        "algorithm": C.NDVI_ALGORITHM_VERSION,
        # Not the month that will be shown, which takes some work to know, but
        # what decides it: with these files there, that is the month.
        "newest_month": months[-1],
        "water_record": water[-1],
        "baseline": BASELINE_PERIOD,
        "min_baseline_views": C.NDVI_MIN_BASELINE_OBS,
        "min_clear_views": C.NDVI_MIN_CLEAR_VIEWS,
        "max_water_frequency": C.NDVI_MAX_WATER_FREQUENCY,
        "min_month_cover": C.NDVI_MIN_MONTH_COVER,
        "min_pixel_cover": C.OVERVIEW_MIN_VALID_FRACTION,
        "pixel_m": C.NDVI_PIXEL_M,
    }
    return fields.Plan(recipe, lambda work: build(store, sorted(have), months, water[-1], work))


def limits(layer: str = LAYER) -> tuple[float, float]:
    """The ends of the layer's legend, from the manifest."""
    import publish

    [entry] = [x for x in publish.load()["layers"] if x["id"] == layer]
    lo, hi = entry["domain"]
    return lo, hi


def build(store: D.Store, tiles: list[D.Tile], months: list[str], water_period: str,
          work: Path) -> fields.Field:
    import numpy as np

    frame = D.Frame.of(tiles)

    def read(product, period, band, fill, dtype):
        return D.mosaic(store, product, period, band, tiles, frame,
                        fill=fill, dtype=dtype, work=work / product.name)

    water = read(WATER, water_period, "frequency", np.nan, "float32")
    # A pixel that was never seen clearly compares as false, and stays ground.
    ground = D.land(frame) & ~(water >= C.NDVI_MAX_WATER_FREQUENCY)
    del water

    for month in reversed(months[-LOOK_BACK:]):
        name = MONTHS[int(month[5:7]) - 1]
        baseline = read(BASELINE, BASELINE_PERIOD, f"count_{name}", 0, "int16")
        views = read(ANOMALY, month, "clear_count", 0, "int16")
        usable = (ground & (baseline >= C.NDVI_MIN_BASELINE_OBS)
                  & (views >= C.NDVI_MIN_CLEAR_VIEWS))
        cover = usable.sum() / ground.sum()
        shown = cover >= C.NDVI_MIN_MONTH_COVER
        print(f"  {month[:7]}: {cover:.0%} of the country can be judged"
              + ("" if shown else ", too little to show"))
        if shown:
            break
    else:
        raise D.DEAfricaError(f"none of the last {LOOK_BACK} months covers enough of the country")

    z = read(ANOMALY, month, "ndvi_std_anomaly", np.nan, "float32")
    check_rule(np.isfinite(z), usable, ground & (baseline < C.NDVI_MIN_BASELINE_OBS))
    usable &= np.isfinite(z)

    # A handful of pixels, under a cloud that was missed or on a field that
    # hardly ever changes, are ten or twenty from zero. They are held at the
    # ends of the legend, which say "or more", before anything is averaged:
    # one of them would otherwise drag the eight around it along.
    lo, hi = limits()
    beyond = float(((z < lo) | (z > hi))[usable].mean())
    z = np.clip(np.where(usable, z, 0), lo, hi)
    print(f"  half of it is above {np.median(z[usable]):+.2f}, {(z[usable] < 0).mean():.0%} is "
          f"below zero, {beyond:.1%} is beyond the ends of the legend")

    values, valid, grid = D.to_degrees(z, usable, frame, C.NDVI_PIXEL_M)
    path = fields.write(work / f"{LAYER}.tif", np.clip(values, lo, hi), valid, grid, BAND)
    return fields.Field(
        path=path,
        band=BAND,
        period=month[:7],
        updated=max(store.processed(ANOMALY, t, month) for t in tiles),
        credit=CREDIT,
    )


def check_rule(has_value, usable, thin) -> None:
    """The month was chosen by a rule read off Digital Earth Africa's files: a
    pixel has an anomaly where the baseline has enough views, and nowhere else.
    If they change it, the choice above is wrong, and so is the methods page."""
    missing = float((usable & ~has_value).sum() / max(usable.sum(), 1))
    extra = float((thin & has_value).sum() / max(thin.sum(), 1))
    if missing > 0.01 or extra > 0.01:
        raise D.DEAfricaError(
            f"the anomaly no longer follows the rule of {C.NDVI_MIN_BASELINE_OBS} clear baseline "
            f"views: {missing:.1%} of the pixels that have them are blank, and {extra:.1%} of "
            f"those that do not have a value"
        )
