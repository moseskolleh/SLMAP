#!/usr/bin/env python3
"""Flood frequency for Sierra Leone.

Two paths, and the first one is the one to use:

  1. Digital Earth Africa WOfS — continental, Landsat-derived, already computed
     and validated by an institution you can cite. Months of work you don't do.
  2. Sentinel-1 SAR — for the July-August peak, when cloud blinds optical
     sensors over Freetown. This is where the local contribution lives.

Only the second is implemented so far (ROADMAP 3.1).

Read docs/methods/flood-frequency.md before changing any threshold here.
"""
import math
import sys
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

# --- pure helpers: no Earth Engine, so they are testable offline -------------


def default_end(today: date | None = None) -> str:
    """Exclusive end date for a run: the first day of the current month.

    Earth Engine's filterDate is half-open, so this includes every complete
    month up to the run and nothing from the month still in progress — a
    partial month would weigh its few passes as if they were a whole season.
    ROADMAP 3.5: the end date used to be a hard-coded "2026-01-01", which
    silently stopped including data the day it passed.
    """
    today = today or datetime.now(UTC).date()
    return today.replace(day=1).isoformat()


def period_label(start: str, end: str) -> str:
    """Name a run by the months it covers, inclusive: "2015-01_2026-08".

    `end` is exclusive, so the last month covered is the one before it.
    """
    e = date.fromisoformat(end)
    last_year, last_month = (e.year, e.month - 1) if e.month > 1 else (e.year - 1, 12)
    return f"{start[:7]}_{last_year:04d}-{last_month:02d}"


def sees_ground(slope: float, aspect: float, toward_sensor: float, incidence: float) -> bool:
    """Scalar reference for the layover/shadow test in `geometry_valid`.

    All angles in degrees. `aspect` is the direction the terrain faces and
    `toward_sensor` the horizontal direction from the ground to the satellite,
    both clockwise from north; `incidence` is the ellipsoid incidence angle.

    The terrain's slope is projected onto the range direction. A slope facing
    the sensor more steeply than the incidence angle is in layover — its top
    returns before its foot. A slope facing away more steeply than the grazing
    angle (90° − incidence) is in radar shadow — the beam never reaches it.
    Either way the backscatter says nothing about water. Vollrath, Mullissa &
    Reiche (2020), Remote Sensing 12(11):1867, doi:10.3390/rs12111867.

    Kept in step with the Earth Engine version by hand; the tests pin the
    geometry this function encodes.
    """
    rad = math.radians
    range_slope = math.degrees(
        math.atan(math.tan(rad(slope)) * math.cos(rad(toward_sensor - aspect)))
    )
    return -(90 - incidence) < range_slope < incidence


# --- Earth Engine -------------------------------------------------------------


def geometry_valid(img, dem):
    """1 where this Sentinel-1 pass sees the ground, 0 in layover or shadow.

    Replaces a flat "mask everything steeper than 5°" rule (ROADMAP 3.4), which
    discarded the hillside settlements of the Freetown Peninsula — Dworzark,
    and the slopes above Kroo Bay and Susan's Bay — that this layer exists to
    observe. Layover and shadow depend on which way a slope faces relative to
    each pass, so a slope hidden from an ascending pass is often seen cleanly
    by a descending one; a per-pass mask keeps those observations.

    Same geometry as `sees_ground`, per pixel.
    """
    import ee

    deg = math.pi / 180
    theta_i = img.select("angle")  # ellipsoid incidence angle, degrees

    # The incidence angle grows with distance from the sensor, so the
    # downslope direction of that surface — its aspect — points back at it.
    toward_sensor = (
        ee.Terrain.aspect(theta_i)
        .reduceRegion(ee.Reducer.mean(), img.geometry(), 1000)
        .get("aspect")
    )

    terrain = ee.Terrain.products(dem)
    alpha_s = terrain.select("slope").multiply(deg)
    phi_s = terrain.select("aspect").multiply(deg)
    phi_r = ee.Image.constant(toward_sensor).multiply(deg).subtract(phi_s)

    range_slope = alpha_s.tan().multiply(phi_r.cos()).atan()
    theta = theta_i.multiply(deg)
    no_layover = range_slope.lt(theta)
    no_shadow = range_slope.gt(ee.Image.constant(math.pi / 2).subtract(theta).multiply(-1))
    return no_layover.And(no_shadow).rename("valid")


def s1_water_frequency(start: str, end: str):
    """Sentinel-1 VV water-observation frequency over Sierra Leone.

    Returns an ee.Image with two bands:
        frequency  — fraction of valid observations showing water, 0..1
        n_obs      — count of valid observations

    An observation is valid when the pass has VV data over the pixel and sees
    the ground there (see `geometry_valid`). Invalid observations are masked
    *before* thresholding, so they count towards neither band. ROADMAP 3.3:
    previously every pass with data was counted, so a pixel in shadow on most
    passes could clear the minimum-observation bar on observations that were
    never evidence of anything.

    Pixels with fewer than MIN_VALID_OBSERVATIONS are masked out. A pixel seen
    twice is not evidence; rendering it as 0% flooded would be a lie of omission.
    """
    import ee

    aoi = ee.Geometry.Rectangle(list(C.BBOX))
    dem = ee.Image("USGS/SRTMGL1_003")

    s1 = (
        ee.ImageCollection("COPERNICUS/S1_GRD")
        .filterBounds(aoi)
        .filterDate(start, end)
        .filter(ee.Filter.eq("instrumentMode", "IW"))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
        .select(["VV", "angle"])
    )

    def observe(img):
        # Speckle is the whole game with SAR. A focal median at ~50m suppresses
        # it without smearing the water edge past usefulness at 10m native.
        vv = img.select("VV").focal_median(50, "circle", "meters")
        valid = geometry_valid(img, dem).And(img.select("VV").mask())
        water = vv.lt(C.S1_WATER_THRESHOLD_DB).updateMask(valid).rename("water")
        return water.copyProperties(img, ["system:time_start"])

    water = s1.map(observe)

    # count() and mean() both skip masked pixels, so both see valid
    # observations only.
    n_obs = water.count().rename("n_obs")
    freq = water.mean().rename("frequency")

    out = freq.addBands(n_obs).updateMask(n_obs.gte(C.MIN_VALID_OBSERVATIONS))
    return out.clip(aoi)


def permanent_water_mask():
    """JRC Global Surface Water. Rivers and the estuary are not floods."""
    import ee

    jrc = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").select("occurrence")
    return jrc.lt(80).unmask(1)


def export_to_staging(image, name: str, scale: int = 30):
    """Start an Earth Engine export of `image` to the GCS staging bucket.

    ROADMAP 3.2: Earth Engine cannot write to R2. `toCloudStorage` means Google
    Cloud Storage, and R2 speaks S3, not GCS — this used to be handed
    R2_BUCKET, which would have failed on the first real run. The path is:

        Earth Engine -> GCS_STAGING_BUCKET -> workflow downloads
                     -> rio-cogeo repackages -> publish.py uploads to R2

    Only the first hop exists so far. Exports are asynchronous and can take a
    long time; the workflow polls for completion rather than blocking on it.
    """
    if not C.GCS_STAGING_BUCKET:
        raise RuntimeError(
            "GCS_STAGING_BUCKET is unset. Earth Engine exports to Google Cloud "
            "Storage, never to R2; see pipeline/.env.example."
        )

    import ee

    task = ee.batch.Export.image.toCloudStorage(
        image=image,
        description=name,
        bucket=C.GCS_STAGING_BUCKET,
        fileNamePrefix=f"flood/{name}",
        region=ee.Geometry.Rectangle(list(C.BBOX)),
        scale=scale,
        crs="EPSG:4326",
        maxPixels=1e10,
        fileFormat="GeoTIFF",
        formatOptions={"cloudOptimized": True},
    )
    task.start()
    return task


def main() -> int:
    if not C.GEE_PROJECT:
        print(
            "GEE_PROJECT is unset.\n\n"
            "  1. Register at https://code.earthengine.google.com/register\n"
            "     Choose NON-COMMERCIAL / research use — this project qualifies, and it is free.\n"
            "  2. export GEE_PROJECT=your-project-id\n"
            "  3. earthengine authenticate\n",
            file=sys.stderr,
        )
        return 1
    if not C.GCS_STAGING_BUCKET:
        print(
            "GCS_STAGING_BUCKET is unset.\n\n"
            "  Earth Engine can only export to Google Cloud Storage or Drive, not R2.\n"
            "  Create a bucket in the same Google Cloud project and\n"
            "  export GCS_STAGING_BUCKET=its-name\n",
            file=sys.stderr,
        )
        return 1

    import ee

    ee.Initialize(project=C.GEE_PROJECT)

    end = default_end()
    label = period_label(C.FLOOD_START, end)
    print(f"Flood frequency, {C.FLOOD_START} -> {end} (exclusive)")
    print(f"  water threshold      {C.S1_WATER_THRESHOLD_DB} dB")
    print(f"  min valid obs        {C.MIN_VALID_OBSERVATIONS}")

    img = s1_water_frequency(C.FLOOD_START, end)
    img = img.updateMask(permanent_water_mask())

    task = export_to_staging(img, f"flood-frequency_{label}")
    print(f"  export task started: {task.id} -> gs://{C.GCS_STAGING_BUCKET}/flood/")
    print("\n  TODO before this ships: validate against known August inundation")
    print("  in Kroo Bay, Susan's Bay, Culvert and Lumley. See the methods doc.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
