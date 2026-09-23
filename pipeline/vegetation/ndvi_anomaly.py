#!/usr/bin/env python3
"""Vegetation anomaly — this dekad against the same dekad in prior years.

Raw NDVI in Sierra Leone mostly measures the calendar. Everything is green in
September. The seasonal baseline is what turns it into a signal.

See docs/methods/vegetation-anomaly.md.
"""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402


def _mask_s2_clouds(img):
    """Cloud Score+ — markedly better than QA60 over humid West Africa."""
    return img.updateMask(img.select("cs_cdf").gte(C.NDVI_CLOUD_SCORE_MIN))


def ndvi_collection(start: str, end: str):
    import ee

    aoi = ee.Geometry.Rectangle(list(C.BBOX))
    cs = ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED")

    col = (
        ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
        .filterBounds(aoi)
        .filterDate(start, end)
        .linkCollection(cs, ["cs_cdf"])
        .map(_mask_s2_clouds)
    )
    return col.map(
        lambda i: i.normalizedDifference(["B8", "B4"])
        .rename("ndvi")
        .copyProperties(i, ["system:time_start"])
    )


def dekad_bounds(year: int, dekad: int) -> tuple[date, date]:
    """First day and exclusive end of `dekad` (1-36) in `year`.

    Month-based dekads, as CHIRPS and FEWS NET define them: days 1-10, 11-20,
    and 21 to the end of the month. The third dekad of a month therefore runs
    8 to 11 days, and every day of every year — 31 December and 29 February
    included — falls in exactly one dekad. ROADMAP 6.1: the previous
    definition, `(dekad - 1) * 10 + 1` as a day of year, covered days 1-360,
    dropped the last five or six days of every year, and let leap years shift
    every dekad after February by a day.

    The end is exclusive because Earth Engine's filterDate is half-open.
    """
    if not 1 <= dekad <= C.DEKADS_PER_YEAR:
        raise ValueError(f"dekad must be 1-{C.DEKADS_PER_YEAR}, got {dekad}")
    month, third = divmod(dekad - 1, 3)
    start = date(year, month + 1, 1 + 10 * third)
    if third < 2:
        return start, start + timedelta(days=10)
    return start, (start.replace(day=28) + timedelta(days=4)).replace(day=1)


def dekad_of(day: date) -> int:
    """The dekad (1-36) that `day` falls in. Inverse of `dekad_bounds`."""
    return (day.month - 1) * 3 + min((day.day - 1) // 10, 2) + 1


def _in_dekad(dekad: int, years):
    """An ee.Filter matching images inside `dekad` in any of `years`."""
    import ee

    return ee.Filter.Or(
        *[ee.Filter.date(*(d.isoformat() for d in dekad_bounds(y, dekad))) for y in years]
    )


def _one_per_day(col):
    """Mosaic overlapping granules so that each acquisition day is one image.

    COPERNICUS/S2_SR_HARMONIZED holds one image per MGRS granule, and granules
    overlap by about 10 km — more across the UTM 28/29 boundary at 12°W, which
    runs through Sierra Leone. Without this, one clear acquisition in an
    overlap counts two to four times: it inflates n_baseline, can clear
    NDVI_MIN_BASELINE_OBS on its own, and hands the standard deviation
    near-identical values that drive it towards the floor. Cloud masking
    happens first, so the mosaic takes each pixel from a granule where it is
    clear.
    """
    import ee

    days = (
        col.aggregate_array("system:time_start")
        .map(lambda t: ee.Date(t).format("YYYY-MM-dd"))
        .distinct()
    )

    def mosaic_day(d):
        d = ee.Date(d)
        return (
            col.filterDate(d, d.advance(1, "day"))
            .mosaic()
            .set("system:time_start", d.millis())
        )

    return ee.ImageCollection(days.map(mosaic_day))


def anomaly(dekad: int, year: int):
    """z-score of this dekad's NDVI against the baseline for the same dekad.

    Returns an ee.Image with two bands:
        ndvi_z      — (this dekad's median − baseline mean) / baseline sd
        n_baseline  — clear baseline acquisition days behind that z-score

    Masked where the baseline has fewer than NDVI_MIN_BASELINE_OBS clear
    days. The count is published rather than only used as a mask (ROADMAP
    6.2): the standard deviation is floored at NDVI_SD_FLOOR to avoid dividing
    by zero, and where a thin baseline makes the true sd tiny the floor still
    permits enormous z-scores. A reader needs to see where the number is soft.
    """
    import ee

    y0, y1 = C.NDVI_BASELINE_YEARS

    baseline = _one_per_day(
        ndvi_collection(f"{y0}-01-01", f"{y1 + 1}-01-01").filter(
            _in_dekad(dekad, range(y0, y1 + 1))
        )
    )
    mean = baseline.mean()
    sd = baseline.reduce(ee.Reducer.stdDev())
    n = baseline.count().rename("n_baseline")

    start, end = dekad_bounds(year, dekad)
    current = _one_per_day(ndvi_collection(start.isoformat(), end.isoformat())).median()

    z = current.subtract(mean).divide(sd.max(C.NDVI_SD_FLOOR)).rename("ndvi_z")
    # One data type across bands, or a GeoTIFF export of this is rejected.
    return z.addBands(n).toFloat().updateMask(n.gte(C.NDVI_MIN_BASELINE_OBS))



def main() -> int:
    print("NDVI anomaly — not yet wired to the dekadal cron.")
    print(f"  baseline {C.NDVI_BASELINE_YEARS[0]}-{C.NDVI_BASELINE_YEARS[1]}")
    print(f"  min baseline obs {C.NDVI_MIN_BASELINE_OBS}")
    print("\n  Build this AFTER the monthly cron is proven. It needs the")
    print("  dekadal schedule working reliably before it means anything.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
