"""Shared configuration. Every magic number in the pipeline lives here.

If a threshold appears in a methods doc, it must appear here too, with the
same value. Divergence between the two is how a dataset quietly becomes a lie.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "pipeline" / "out"
DATA = ROOT / "data"
MANIFEST = DATA / "manifest.json"

# --- Sierra Leone ---------------------------------------------------------
# west, south, east, north
BBOX = (-13.40, 6.85, -10.25, 10.05)
CENTER = (-11.80, 8.45)
ISO3 = "SLE"
EPSG = 4326
# Freetown / Western Area, for the deep-dive tier
FREETOWN_BBOX = (-13.32, 8.32, -13.10, 8.55)

# --- Flood frequency (see docs/methods/flood-frequency.md) ----------------
FLOOD_START = "2015-01-01"
# Below this many valid observations a pixel is no-data, NOT zero. A valid
# observation is one Sentinel-1 pass that has data over the pixel, is off the
# swath's noisy edges (S1_EDGE_*), AND sees the ground from its viewing
# geometry — not in radar layover or active shadow for that pass. Named for
# validity rather than for cloud: SAR has no cloud to be clear of. ROADMAP 3.3.
MIN_VALID_OBSERVATIONS = 20
# Sentinel-1 VV backscatter threshold for open water, dB. Applied after the
# volume-model slope correction, which leaves flat ground unchanged, so it
# means on flat ground what it always meant.
S1_WATER_THRESHOLD_DB = -16.0
# Sentinel-1 GRD swath edges, as ellipsoid incidence angles, degrees. Border
# noise at near and far range sits far below the water threshold and recurs at
# the same swath position on every repeat, so it would read as persistent
# water. Only pixels strictly between the two are observations. Values from the
# Sentinel-1 ARD framework, Mullissa et al. (2021), Remote Sensing 13(10):1954.
S1_EDGE_MIN_ANGLE = 30.63993
S1_EDGE_MAX_ANGLE = 45.23993
# Frequency above which a pixel counts as "flood zone" for exposure.
EXPOSURE_THRESHOLD = 0.20
# Publish sensitivity at these alternates so readers can weigh the headline.
EXPOSURE_SENSITIVITY = (0.10, 0.30)

# --- Terrain (see docs/methods/terrain-susceptibility.md) -----------------
# Flow-accumulation cells required to call a cell a drainage channel.
# HAND output is highly sensitive to this. Do not change it silently.
HAND_ACCUMULATION_THRESHOLD = 1000

# --- Vegetation (see docs/methods/vegetation-anomaly.md) ------------------
NDVI_BASELINE_YEARS = (2019, 2024)
NDVI_MIN_BASELINE_OBS = 3
# Cloud Score+ cs_cdf at or above this is a clear Sentinel-2 pixel.
NDVI_CLOUD_SCORE_MIN = 0.6
# Floor on the baseline standard deviation used as the z-score divisor, so a
# zero spread does not divide by zero. It does not stop a thin baseline from
# producing a large z-score — that is what n_baseline is published for.
NDVI_SD_FLOOR = 0.01
DEKADS_PER_YEAR = 36

# --- Output ---------------------------------------------------------------
SCHEMA_VERSION = 1
R2_BUCKET = os.getenv("R2_BUCKET", "slmap-data")
R2_ENDPOINT = os.getenv("R2_ENDPOINT", "")
CDN_BASE = os.getenv("CDN_BASE", "https://data.example.org")
GEE_PROJECT = os.getenv("GEE_PROJECT", "")
# Earth Engine has no R2 target: its image exports out of Earth Engine go to
# Google Cloud Storage or Drive. Exports land here, are pulled down by the
# workflow, repackaged, and only then uploaded to R2 by publish.py.
# Deliberately a separate setting from R2_BUCKET: the two are different
# services and one name cannot mean both. ROADMAP 3.2.
GCS_STAGING_BUCKET = os.getenv("GCS_STAGING_BUCKET", "")
# Written into exported rasters where a pixel is masked, and tagged as the
# GeoTIFF no-data value. Outside every band's range: frequency is 0..1 and an
# unmasked n_obs is at least MIN_VALID_OBSERVATIONS.
EXPORT_NODATA = -1.0
