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

# --- Flood export, packaging and operations -------------------------------
# ROADMAP 3.2, 3.6, 10.1. The path from an Earth Engine export to the
# artefacts publish.py uploads, and the schedule that drives it.
#
# These three change what a published pixel says, so the methods page owes
# each of them, in words test_thresholds.py looks for.
#
# Pixel size the Sentinel-1 export is written at, metres. Sentinel-1 GRD is
# 10 m native and the methods table says "10m (S1)"; the export has always
# been 30 m.
EXPORT_SCALE_M = 30
# JRC Global Surface Water occurrence, percent. A pixel water this often or
# more is permanent water (a river, the estuary) and is masked out: it is not
# a flood. Was a bare literal in flood/wofs.py, where nothing checked it.
PERMANENT_WATER_MAX_OCCURRENCE = 80
# Below the native zoom, a tile pixel covers many exported pixels. It is drawn,
# as the area-weighted mean of the valid ones, only if they cover at least
# this fraction of its footprint; otherwise it is transparent. Any valid pixel
# would paint a 2.4 km pixel over mostly unobserved ground at z6; all valid
# would erode every coast and river bank.
OVERVIEW_MIN_VALID_FRACTION = 0.5
#
# The rest decide when and how a run happens, never what a pixel says.
#
# Bump by hand when the Earth Engine graph in flood/wofs.py changes in a way
# that changes pixels. It is hashed into the run identity, so the next run
# re-exports. Source code is not hashed: a docstring fix must never cost an
# eleven-year re-export.
FLOOD_ALGORITHM_VERSION = 1
# Bump by hand when the tiler's output changes for the same input. It is
# hashed into the packager digest, so published tiles are re-rendered from the
# published download without a new export.
RASTER_PACKAGER_VERSION = 1
# Earth Engine splits an export into files at most this many pixels a side.
# Stated rather than left to Earth Engine, so splitting and merging is the
# routine path, not a surprise at some size. Layout only: it is deliberately
# not part of the run identity.
EXPORT_FILE_DIM = 4096
# Days into a month before the previous month counts as complete. Earth Engine
# ingests Sentinel-1 scenes some days after acquisition; a run on the 1st would
# label a month complete before its last passes had arrived.
S1_INGEST_LAG_DAYS = 5
# An export still pending or running after this long is reported as stuck. It
# is never cancelled automatically. A guess until the first real run is timed.
EXPORT_MAX_HOURS = 72
# Export attempts per run before the pipeline stops retrying and asks for a
# person. Every attempt costs noncommercial Earth Engine quota, and every
# failed one still alerts.
EXPORT_MAX_ATTEMPTS = 3
# A country export with a smaller valid fraction than this is refused. An
# all-masked export passes every other check and would replace a good layer
# with an empty one.
EXPORT_MIN_VALID_FRACTION = 0.25
# Age at which the staging bucket's lifecycle rule deletes exports under
# flood/ and canary/. Must match the bucket's rule (docs/hosting.md): an
# export that vanished after this long was reaped, not lost.
STAGING_LIFECYCLE_DAYS = 14
# The watchdog alerts when the live flood layer was last updated longer ago
# than this. ROADMAP 10.1.
STALE_AFTER_DAYS = 45
# Lowest zoom raster tiles are rendered at: MapView's minZoom, below which the
# map never asks. test_config_contract.py holds the two together.
TILE_MIN_ZOOM = 6
# No single artefact is uploaded above this size. R2's free tier is 10 GB and
# holds the live version plus R2_KEEP_PREVIOUS more; a file this large means
# something upstream went wrong.
MAX_ARTEFACT_BYTES = 1_500_000_000
# Previous versions of each layer's artefacts kept on R2 after a publish, as
# rollback targets. Everything older is pruned.
R2_KEEP_PREVIOUS = 2
# The licence of the data this project produces, written into every download
# and its manifest entry. Must be the one LICENSE-DATA states.
DATA_LICENCE = "CC BY 4.0"
# Linked from inside every download, so a file found on its own leads back to
# its methods page. Must be CITATION.cff's repository-code.
REPO_URL = "https://github.com/moseskolleh/slmap"
# Scratch space for downloading, merging and tiling: a few GB for a country
# export. Never under OUT, because publish.py uploads everything in OUT. The
# scheduled workflow sets SLMAP_WORK to $RUNNER_TEMP/slmap.
WORK = Path(os.getenv("SLMAP_WORK") or ROOT / "pipeline" / "work")
# What the job that builds artefacts hands the jobs that publish them and
# clean up after them, besides the artefacts themselves.
HANDOFF = ROOT / "pipeline" / "handoff"
