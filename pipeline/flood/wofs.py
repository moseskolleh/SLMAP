#!/usr/bin/env python3
"""Flood frequency for Sierra Leone.

Two paths, and the first one is the one to use:

  1. Digital Earth Africa WOfS — continental, Landsat-derived, already computed
     and validated by an institution you can cite. Months of work you don't do.
  2. Sentinel-1 SAR — for the July-August peak, when cloud blinds optical
     sensors over Freetown. This is where the local contribution lives.

Read docs/methods/flood-frequency.md before changing any threshold here.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402


def s1_water_frequency(start: str, end: str):
    """Sentinel-1 VV water-observation frequency over Sierra Leone.

    Returns an ee.Image with two bands:
        frequency  — fraction of clear observations showing water, 0..1
        n_obs      — count of observations contributing

    Pixels with fewer than MIN_CLEAR_OBSERVATIONS are masked out. A pixel seen
    twice is not evidence; rendering it as 0% flooded would be a lie of omission.
    """
    import ee

    aoi = ee.Geometry.Rectangle(list(C.BBOX))

    s1 = (
        ee.ImageCollection("COPERNICUS/S1_GRD")
        .filterBounds(aoi)
        .filterDate(start, end)
        .filter(ee.Filter.eq("instrumentMode", "IW"))
        .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
        .select("VV")
    )

    # Speckle is the whole game with SAR. A focal median at ~50m suppresses it
    # without smearing the water edge past usefulness at 10m native resolution.
    def denoise(img):
        return img.focal_median(50, "circle", "meters").copyProperties(
            img, ["system:time_start"]
        )

    s1 = s1.map(denoise)

    water = s1.map(lambda i: i.lt(C.S1_WATER_THRESHOLD_DB).rename("water"))

    n_obs = water.count().rename("n_obs")
    freq = water.mean().rename("frequency")

    # Terrain masking. Radar shadow and layover on the Freetown Peninsula's
    # steep slopes produce low backscatter that looks exactly like water.
    dem = ee.Image("USGS/SRTMGL1_003")
    slope = ee.Terrain.slope(dem)
    steep = slope.gt(5)

    out = freq.addBands(n_obs)
    out = out.updateMask(n_obs.gte(C.MIN_CLEAR_OBSERVATIONS)).updateMask(steep.Not())
    return out.clip(aoi)


def permanent_water_mask():
    """JRC Global Surface Water. Rivers and the estuary are not floods."""
    import ee

    jrc = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").select("occurrence")
    return jrc.lt(80).unmask(1)


def export_to_cog(image, name: str, scale: int = 30):
    """Kick off a GEE export to Cloud Storage, then repackage as COG.

    Earth Engine exports are asynchronous and can take a long time. The Actions
    workflow polls for completion; do not block a job on this.
    """
    import ee

    task = ee.batch.Export.image.toCloudStorage(
        image=image,
        description=name,
        bucket=C.R2_BUCKET,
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

    import ee

    ee.Initialize(project=C.GEE_PROJECT)

    print(f"Flood frequency, {C.FLOOD_START} -> present")
    print(f"  water threshold      {C.S1_WATER_THRESHOLD_DB} dB")
    print(f"  min clear obs        {C.MIN_CLEAR_OBSERVATIONS}")

    img = s1_water_frequency(C.FLOOD_START, "2026-01-01")
    img = img.updateMask(permanent_water_mask())

    task = export_to_cog(img, "flood-frequency-2015-2025")
    print(f"  export task started: {task.id}")
    print("\n  TODO before this ships: validate against known August inundation")
    print("  in Kroo Bay, Susan's Bay, Culvert and Lumley. See the methods doc.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
