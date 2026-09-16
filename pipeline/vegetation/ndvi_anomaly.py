#!/usr/bin/env python3
"""Vegetation anomaly — this dekad against the same dekad in prior years.

Raw NDVI in Sierra Leone mostly measures the calendar. Everything is green in
September. The seasonal baseline is what turns it into a signal.

See docs/methods/vegetation-anomaly.md.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402


def _mask_s2_clouds(img):
    """Cloud Score+ — markedly better than QA60 over humid West Africa."""
    return img.updateMask(img.select("cs_cdf").gte(0.6))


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


def anomaly(dekad: int, year: int):
    """z-score of this dekad's NDVI against the baseline for the same dekad.

    Returns None-masked where the baseline has fewer than NDVI_MIN_BASELINE_OBS
    clear observations. Sentinel-2 starts in 2015, so the baseline is thin and
    the z-score is noisier than the number looks.
    """
    import ee

    y0, y1 = C.NDVI_BASELINE_YEARS
    doy_start = (dekad - 1) * 10 + 1
    doy_end = doy_start + 9

    baseline = (
        ndvi_collection(f"{y0}-01-01", f"{y1}-12-31")
        .filter(ee.Filter.calendarRange(doy_start, doy_end, "day_of_year"))
    )
    mean = baseline.mean()
    sd = baseline.reduce(ee.Reducer.stdDev())
    n = baseline.count()

    current = (
        ndvi_collection(f"{year}-01-01", f"{year}-12-31")
        .filter(ee.Filter.calendarRange(doy_start, doy_end, "day_of_year"))
        .median()
    )

    z = current.subtract(mean).divide(sd.max(0.01)).rename("ndvi_z")
    return z.updateMask(n.gte(C.NDVI_MIN_BASELINE_OBS))


def main() -> int:
    print("NDVI anomaly — not yet wired to the dekadal cron.")
    print(f"  baseline {C.NDVI_BASELINE_YEARS[0]}-{C.NDVI_BASELINE_YEARS[1]}")
    print(f"  min baseline obs {C.NDVI_MIN_BASELINE_OBS}")
    print("\n  Build this AFTER the monthly cron is proven. It needs the")
    print("  dekadal schedule working reliably before it means anything.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
