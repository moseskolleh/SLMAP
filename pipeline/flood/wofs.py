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

#: The export's coordinate system. Hashed into the run identity in run.py.
EXPORT_CRS = f"EPSG:{C.EPSG}"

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


def range_slope(slope: float, aspect: float, toward_sensor: float) -> float:
    """The terrain's slope projected onto the radar's range direction, degrees.

    All angles in degrees, clockwise from north: `aspect` is the direction the
    terrain faces, `toward_sensor` the horizontal direction from the ground to
    the satellite. Positive when the slope faces the sensor. Vollrath,
    Mullissa & Reiche (2020), eq. 2; Remote Sensing 12(11):1867,
    doi:10.3390/rs12111867.

    This and the two functions below are scalar references for the per-pixel
    Earth Engine versions in `range_geometry`, `geometry_valid` and
    `flatten_vv`. They are kept in step by hand; the tests pin the geometry
    they encode.
    """
    rad = math.radians
    return math.degrees(math.atan(math.tan(rad(slope)) * math.cos(rad(toward_sensor - aspect))))


def sees_ground(slope: float, aspect: float, toward_sensor: float, incidence: float) -> bool:
    """False where this pass is in layover or active shadow.

    A slope facing the sensor more steeply than the incidence angle is in
    layover — its top returns before its foot. A slope facing away more
    steeply than the grazing angle (90° − incidence) is in radar shadow — the
    beam never reaches it. Either way the backscatter says nothing about water.
    """
    r = range_slope(slope, aspect, toward_sensor)
    return -(90 - incidence) < r < incidence


def volume_factor(range_slope_deg: float, incidence: float) -> float:
    """The volume-model slope correction factor, Vollrath et al. (2020) eq. 7.

    tan(90° − θ + α_r) / tan(90° − θ). Exactly 1 on flat ground, above 1 on
    slopes facing the sensor, below 1 on slopes facing away. Dividing σ⁰ by it
    removes the brightening and darkening that slope alone causes, and leaves
    flat ground untouched — so the water threshold keeps the meaning it was
    calibrated with there.
    """
    rad = math.radians
    return math.tan(rad(90 - incidence + range_slope_deg)) / math.tan(rad(90 - incidence))


# --- Earth Engine -------------------------------------------------------------


def with_look_direction(img):
    """Attach the direction from the ground to the sensor as a property.

    The incidence angle grows with distance from the sensor, so the downslope
    direction of that surface — its aspect — points back at it. The mean is
    taken at 1 km over the scene. A short end-of-datatake slice can leave no
    unmasked 1 km pixel, and the mean is then null. combine() ignores a null
    value and supplies -1 in its place — or when reduceRegion omitted the key
    altogether — and `s1_water_frequency` drops the scene with its gte(0)
    filter, rather than letting one sliver fail an eleven-year computation or
    guessing a direction for it.
    """
    import ee

    stats = ee.Dictionary(
        ee.Terrain.aspect(img.select("angle")).reduceRegion(
            ee.Reducer.mean(), img.geometry(), 1000
        )
    )
    # combine() drops a null mean and fills the missing value with -1.
    return img.set("toward_sensor", stats.combine({"aspect": -1}, False).get("aspect"))


def range_geometry(img, dem):
    """(range slope, incidence angle) for this pass, both in radians, per pixel.

    Same geometry as `range_slope`. Expects `with_look_direction` to have run.
    """
    import ee

    deg = math.pi / 180
    terrain = ee.Terrain.products(dem)
    alpha_s = terrain.select("slope").multiply(deg)
    phi_s = terrain.select("aspect").multiply(deg)
    phi_r = ee.Image.constant(img.get("toward_sensor")).multiply(deg).subtract(phi_s)
    alpha_r = alpha_s.tan().multiply(phi_r.cos()).atan()
    theta = img.select("angle").multiply(deg)
    return alpha_r, theta


def geometry_valid(alpha_r, theta):
    """1 where this pass sees the ground, 0 in layover or active shadow.

    Same test as `sees_ground`, per pixel. Replaces a flat "mask everything
    steeper than 5°" rule (ROADMAP 3.4), which discarded the hillside
    settlements of the Freetown Peninsula — Dworzark, and the slopes above
    Kroo Bay and Susan's Bay — that this layer exists to observe. Layover and
    shadow depend on which way a slope faces relative to each pass, so a slope
    hidden from one orbit direction is often outside both on the other.

    Covers active layover and shadow only. Passive layover — ground that
    shares its slant range with a layover slope, typically just in front of
    its foot — and passive shadow — gentle ground behind a ridge that blocks
    the beam — are not detected; Vollrath et al. handle both with an optional
    buffer, not applied here. Both are listed with the layer's known failure
    modes.
    """
    import ee

    no_layover = alpha_r.lt(theta)
    no_shadow = alpha_r.gt(ee.Image.constant(math.pi / 2).subtract(theta).multiply(-1))
    return no_layover.And(no_shadow).rename("valid")


def flatten_vv(img, alpha_r, theta):
    """VV σ⁰ in dB with slope brightening and darkening removed.

    Same correction as `volume_factor`, per pixel, applied in linear power.
    Removing the 5° cut without this would have let every slope facing away
    from the sensor — darker by several dB for geometry alone — read as water
    at a fixed threshold. Flat ground is unchanged.
    """
    import ee

    half_pi = ee.Image.constant(math.pi / 2)
    factor = half_pi.subtract(theta).add(alpha_r).tan().divide(half_pi.subtract(theta).tan())
    power = ee.Image.constant(10).pow(img.select("VV").divide(10))
    return power.divide(factor).log10().multiply(10)


def s1_water_frequency(start: str, end: str, bbox=C.BBOX):
    """Sentinel-1 VV water-observation frequency over Sierra Leone.

    Returns an ee.Image with two bands:
        frequency  — fraction of valid observations showing water, 0..1
        n_obs      — count of valid observations

    An observation is valid when the pass has VV data over the pixel, the
    pixel is off the swath's noisy near and far edges, and the pass sees the
    ground there (see `geometry_valid`). Invalid observations are masked
    *before* thresholding, so they count towards neither band. ROADMAP 3.3:
    previously every pass with data was counted, so a pixel in shadow on most
    passes could clear the minimum-observation bar on observations that were
    never evidence of anything.

    Pixels with fewer than MIN_VALID_OBSERVATIONS are masked out. A pixel seen
    twice is not evidence; rendering it as 0% flooded would be a lie of omission.

    `bbox` (west, south, east, north) is the whole country unless a smaller
    run, the Freetown canary, asks for less.
    """
    import ee

    aoi = ee.Geometry.Rectangle(list(bbox))
    dem = ee.Image("USGS/SRTMGL1_003")

    s1 = (
        ee.ImageCollection("COPERNICUS/S1_GRD")
        .filterBounds(aoi)
        .filterDate(start, end)
        .filter(ee.Filter.eq("instrumentMode", "IW"))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
        .select(["VV", "angle"])
        .map(with_look_direction)
        .filter(ee.Filter.notNull(["toward_sensor"]))
        .filter(ee.Filter.gte("toward_sensor", 0))
    )

    def observe(img):
        alpha_r, theta = range_geometry(img, dem)
        # Border noise at near and far range sits near the noise floor, far
        # below the water threshold, and recurs at the same swath position on
        # every repeat of an orbit. Masked by incidence angle, as in the
        # Sentinel-1 ARD framework of Mullissa et al. (2021).
        angle = img.select("angle")
        off_edge = angle.gt(C.S1_EDGE_MIN_ANGLE).And(angle.lt(C.S1_EDGE_MAX_ANGLE))
        valid = geometry_valid(alpha_r, theta).And(img.select("VV").mask()).And(off_edge)
        # Speckle is the whole game with SAR. A focal median at ~50m suppresses
        # it without smearing the water edge past usefulness at 10m native.
        # Mask first: the slope-correction factor is negative in layover and
        # shadow, so the flattened value there is NaN, and an unmasked NaN
        # would enter the median of every valid neighbour within 50m. Mask
        # again after, because a focal filter can fill a masked centre from
        # its neighbours.
        flat = flatten_vv(img, alpha_r, theta).updateMask(valid)
        vv = flat.focal_median(50, "circle", "meters")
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
    """JRC Global Surface Water. Rivers and the estuary are not floods.

    1 where a pixel was water less often than PERMANENT_WATER_MAX_OCCURRENCE
    percent of the time, and where JRC has no occurrence at all (never seen as
    water); 0 on permanent water.
    """
    import ee

    jrc = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").select("occurrence")
    return jrc.lt(C.PERMANENT_WATER_MAX_OCCURRENCE).unmask(1)


def build_image(end: str, bbox=C.BBOX):
    """The image a run exports: water frequency from FLOOD_START up to `end`
    (exclusive) over `bbox`, with permanent water masked out."""
    return s1_water_frequency(C.FLOOD_START, end, bbox).updateMask(permanent_water_mask())


def export_to_staging(
    image,
    name: str,
    scale: int = C.EXPORT_SCALE_M,
    *,
    prefix: str | None = None,
    region_bbox=C.BBOX,
    file_dim: int = C.EXPORT_FILE_DIM,
):
    """Start an Earth Engine export of `image` to the GCS staging bucket.

    ROADMAP 3.2: Earth Engine has no R2 target. `toCloudStorage` means Google
    Cloud Storage, and R2 speaks S3, not GCS — this used to be handed
    R2_BUCKET, which would have failed on the first real run. The path is:

        Earth Engine -> GCS_STAGING_BUCKET -> workflow downloads
                     -> rio-cogeo repackages -> publish.py uploads to R2

    `name` is the task's description and, unless `prefix` says otherwise, the
    object names: flood/<name>/<name>.tif. Exports are asynchronous and can
    take days; flood/run.py finds them again by description rather than
    blocking on them.
    """
    if not C.GCS_STAGING_BUCKET:
        raise RuntimeError(
            "GCS_STAGING_BUCKET is unset. Earth Engine exports to Google Cloud "
            "Storage, never to R2; see pipeline/.env.example."
        )

    import ee

    task = ee.batch.Export.image.toCloudStorage(
        # Every band of an exported GeoTIFF must share one data type, and a
        # mean is floating point while a count is an integer. Float32 holds
        # any realistic observation count exactly.
        #
        # Masked pixels must be written as no-data, not left to Earth
        # Engine's default of 0: a pixel masked for too few observations
        # would otherwise land in the file as frequency 0.0 — "never flooded"
        # — which is exactly the lie of omission the mask exists to prevent.
        image=image.toFloat().unmask(C.EXPORT_NODATA),
        description=name,
        bucket=C.GCS_STAGING_BUCKET,
        fileNamePrefix=prefix or f"flood/{name}/{name}",
        region=ee.Geometry.Rectangle(list(region_bbox)),
        scale=scale,
        crs=EXPORT_CRS,
        maxPixels=1e10,
        # Stated, not left to Earth Engine's size limit: a country export
        # always arrives as several files, so collecting it always merges,
        # and a split is never a surprise that only a large month triggers.
        fileDimensions=file_dim,
        # After unmask nothing is masked, so no file is empty and every one
        # exists. Said explicitly: a skipped file would read as a gap.
        skipEmptyTiles=False,
        fileFormat="GeoTIFF",
        formatOptions={"cloudOptimized": True, "noData": C.EXPORT_NODATA},
    )
    task.start()
    return task


def start_export(run, creds) -> str:
    """Start the export of `run`, a flood.run.RunId, as `creds`, and return
    Earth Engine's task id. ROADMAP 3.2.

    Every name comes from the run, so the next tick finds the export again by
    its description alone. Earth Engine is then asked for the new operation,
    and it must carry that description: one recorded under any other name
    would never be found, and every tick would start another eleven-year
    export.
    """
    import ee
    import gcp

    gcp.init_ee(creds)
    task = export_to_staging(
        build_image(run.end, run.bbox),
        run.description,
        prefix=run.object_stem,
        region_bbox=run.bbox,
        file_dim=run.file_dim,
    )
    # getOperation, not getTaskStatus: deprecated in earthengine-api 1.7.53.
    recorded = (ee.data.getOperation(task.name).get("metadata") or {}).get("description")
    if recorded != run.description:
        raise RuntimeError(
            f"Earth Engine recorded export {task.name} under the description "
            f"{recorded!r}, not {run.description!r}. The pipeline finds exports by "
            f"description, so it would never collect this one; cancel it in the "
            f"Earth Engine task manager."
        )
    return task.id


def main(argv: list[str] | None = None) -> int:
    """Start the export of the run due today, unless something says not to.
    ROADMAP 3.2.

    The same as `flood/run.py start`: refused while an export of that run is
    running, once it is published, or while its files wait to be collected,
    so running this twice never starts two eleven-year exports.

    `argv` is parsed only as given, and None means no arguments, never
    sys.argv: the tests call main() inside pytest, whose own flags would
    otherwise be read as this script's.
    """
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
            "  Earth Engine has no R2 target; its exports stage in Google Cloud Storage.\n"
            "  Create a bucket in the same Google Cloud project and\n"
            "  export GCS_STAGING_BUCKET=its-name\n",
            file=sys.stderr,
        )
        return 1

    # Here, not at the top: run.py imports this module. Its parser refuses a
    # flag this script does not have — a hoped-for --dry-run — before Earth
    # Engine is imported, rather than ignoring it while an eleven-year export
    # starts.
    from flood import run

    return run.main(["start", *([] if argv is None else argv)])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
