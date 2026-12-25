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

# --- Water (see docs/methods/water-seen.md and flood-frequency.md) --------
# Where both of these begin to count.
FLOOD_START = "2015-01-01"
# The WOFS_ settings are for flood/water_seen.py, which counts Digital Earth
# Africa's water record, from Landsat. The S1_ ones further down are for the
# radar path, flood/wofs.py, which is not on the map, and for the check of it,
# flood/check_radar.py. S1_WATER_THRESHOLD_DB is also for the layer that is made
# from radar, further down still.
#
# Clear views since FLOOD_START below which a pixel has no value, NOT zero. One
# mistaken view, a cloud's shadow taken for water, is then worth 2% at most.
# It costs next to nothing: 11.9% of the country has no clear view at all,
# because Digital Earth Africa leaves out steep ground, 0.4% has one to 49, and
# the middle one of the rest has 168.
WOFS_MIN_CLEAR_VIEWS = 50
# A pixel that was water in this share of its clear views or more is a river, a
# lake or the estuary, and is drawn like one that always is: this is the top of the
# legend in data/manifest.json, and water_seen.py stops when the two are not the
# same. A fraction, like EXPOSURE_THRESHOLD; the layer's own numbers are percent.
# Between ground that is mostly dry and ground that is mostly water, shares of about
# 48% to 65% are the rarest, so the line is drawn there.
WOFS_PERMANENT_WATER = 0.50
# Pixels of the layer, metres: the size of the source's.
WOFS_PIXEL_M = 30
# The districts that have no value whatever the record says, by their pcode:
# Western Area Urban, which is Freetown. Its floods are not in the record.
# docs/flood-check.md, choice C.
WOFS_LEFT_OUT = ("SL0402",)
# So are the other towns and the larger villages left out. We looked for 16 floods of six
# of them, and the record has none: docs/flood-check.md. A pixel belongs to one when this
# share of the ground within this many metres of it is built on, by the World Settlement
# Footprint of 2019. See towns.py. With 0.20 the edges of the towns, where houses stand
# further apart, were still on the map as ground never seen wet.
WOFS_TOWN_BUILT = 0.10
WOFS_TOWN_REACH_M = 250
# Bump by hand when flood/water_seen.py comes to give other numbers for the same
# data and the same settings.
WOFS_ALGORITHM_VERSION = 2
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
# Both of the programs that read Digital Earth Africa's copy of these pictures,
# flood/check_radar.py and flood/rainy_seasons.py, take the middle value of the pixels
# within this many metres against the speckle, as flood/wofs.py does.
RADAR_AROUND_M = 50
# Frequency above which a pixel counts as "flood zone" for exposure. A fraction,
# as flood/wofs.py writes it. The band of flood/water_seen.py is percent.
EXPOSURE_THRESHOLD = 0.20
# Publish sensitivity at these alternates so readers can weigh the headline.
EXPOSURE_SENSITIVITY = (0.10, 0.30)

# --- Water in the rains (see docs/methods/water-in-rains.md) --------------
# flood/rainy_seasons.py counts the passes on which the radar saw water, a season at a
# time, and flood/water_in_rains.py makes the layer from those counts. These five decide
# what is counted, with S1_WATER_THRESHOLD_DB and RADAR_AROUND_M. To change one of them
# is to read the pictures of nine seasons again, 77 GB.
#
# The first and the last month of a season.
RAINS_MONTHS = (7, 11)
# Days between two passes that are counted, at least. It is how often one satellite comes by
# in the evening. Up to 2026 none had to be left out for this. When a second one comes by in
# the evening too, every other pass will be, or that year would find more water than the rest.
RAINS_APART_DAYS = 12
# In the days before a new or a full moon the tide is high at the hour of the evening
# passes, and the sea stands on the land beside the rivers. The passes on so many days
# are counted for themselves, so that they can be left out.
RAINS_TIDE_DAYS = 4
# Three tracks see the country, and a tenth of it is seen from two. A place goes by the one
# that looks at it from nearest to this angle, degrees from straight down, which is the
# middle of the strip that the satellite sees.
RAINS_BEST_ANGLE = 38.9
# Bump by hand when flood/rainy_seasons.py comes to count other numbers from the same
# pictures and the same settings.
RAINS_COUNT_VERSION = 1
#
# The rest decide what the layer makes of the counts. A change costs no reading.
#
# Seasons that the map adds up, the newest ones that are over. They are the nine that there
# were when it was made, 2018 to 2026.
RAINS_SEASONS = 9
# Passes with water that make a season one in which a place was under water. One alone can
# be a calm moment on wet sand, or a shower.
RAINS_WET_PASSES = 2
# Passes that have to have seen a place in each of the seasons, or it has no value. By the
# calendar that the satellite has kept since June 2026, the western track will have just as
# many that are not at high tide in 2027, in 2030 and in 2037. If one of them fails, that
# season is not counted, and the map stays with the nine that it has until there are nine in a
# row again. To ask for 7 then would read none of the other seasons again.
RAINS_MIN_PASSES = 8
# The share of the country that may have been seen on fewer in a season. When it is more,
# the season is not counted, and the map keeps the nine that it has.
RAINS_MAX_UNSEEN = 0.05
# Days after the end of a season until it is taken for complete. The bucket has the pictures
# some days late: those of 12 December 2026 took ten days.
RAINS_LATE_DAYS = 14
# Metres from permanent water, as WOFS_PERMANENT_WATER has it, within which a place has no
# value. The shore itself moves there.
RAINS_SHORE_M = 100
# Metres from built-up and bare ground within which it has none either. A runway, sand,
# gravel and the ground of a mine are as smooth as water, and as dark to the radar.
RAINS_HARD_M = 50
# Water does not stand on a slope, and to the radar smooth grass or rock on a hillside can be as
# dark. A place has no value where more than half of the ground within so many metres is turned
# by so many degrees or more from level, towards the satellite or away from it. The edge of a
# wood is a step in the map of heights that their angles are from, and is too narrow to count.
RAINS_SLOPE_DEG = 5
RAINS_SLOPE_M = 100
# Nor has it one on these airfields, where the grass is mown and as smooth as water: name,
# longitude, latitude, and metres around that. No other airfield has a colour on the map.
RAINS_AIRFIELDS = (
    ("Lungi", -13.1938, 8.6165, 2200),
    ("Bonthe", -12.5186, 7.5320, 700),
)
# Seen from afar, a point of the map is as wide as many pixels. It is drawn when at least
# this share of them has a value. It is less than OVERVIEW_MIN_VALID_FRACTION because the
# water is in patches, and with nothing but blank ground around it: with a half, four fifths
# of it would be gone from the map of the whole country.
RAINS_OVERVIEW_FRACTION = 0.25
# Bump by hand when flood/water_in_rains.py comes to give other numbers for the same
# counts and the same settings.
RAINS_ALGORITHM_VERSION = 1

# --- Terrain (see docs/methods/terrain-susceptibility.md) -----------------
# Flow-accumulation cells required to call a cell a drainage channel.
# HAND output is highly sensitive to this. Do not change it silently: the
# methods page has a table of what other values give, HAND_SENSITIVITY, and
# `terrain/hand.py --sensitivity` prints it.
HAND_ACCUMULATION_THRESHOLD = 1000
HAND_SENSITIVITY = (100, 300, 3000, 10_000)
# Something that crosses a stream and is no longer than this along it, in cells
# of 30 m, is a bridge, a road or trees that FABDEM left in, and is cut
# through. Anything longer is taken for ground.
HAND_BRIDGE_CELLS = 15
# Ground that is higher than this above its stream, metres, has no colour. It
# is also the top of the layer's legend in data/manifest.json, and hand.py
# stops when the two are not the same.
HAND_MAX_M = 25
# Heights are rounded to this, metres. FABDEM is off by more than that nearly
# everywhere, so nothing is lost, and the tiles are an eighth smaller.
HAND_STEP_M = 0.5
# Bump by hand when terrain/ comes to give other numbers for the same settings.
HAND_ALGORITHM_VERSION = 1

# --- Vegetation (see docs/methods/vegetation-anomaly.md) ------------------
# The month shown is set against the same month in the years from this one on.
# It is the first that Digital Earth Africa has.
NDVI_FIRST_YEAR = 2017
# Earlier years that a pixel needs with NDVI_MIN_CLEAR_VIEWS in that month. One
# bad year, or one missed cloud, moves the middle of five by much less than it
# would their average. It is a compromise: with six, 80% of the country could be
# judged in November 2026 and not 89%.
NDVI_MIN_EARLIER_YEARS = 5
# Clear views of a pixel within the month, in the year shown and in every year
# that it is set against. With one, a single thin cloud that was missed is the
# whole month.
NDVI_MIN_CLEAR_VIEWS = 2
# A pixel that Landsat has found under water in this share of its clear views
# or more is a river or the estuary, and has no greenness to compare.
NDVI_MAX_WATER_FREQUENCY = 0.50
# The share of the country that must have a value for a month to be shown. In
# the rains hardly any of it does, and the last month that did stays up. That
# can be for half a year, so it should not be one with a third of it blank.
NDVI_MIN_MONTH_COVER = 0.75
# Pixels of the layer, metres: three of the source's by three. At 30 m the
# tiles would be ten times as many bytes, and what they add is speckle.
NDVI_PIXEL_M = 90
# Bump by hand when vegetation/anomaly.py comes to give other numbers for the
# same data and the same settings. The site then makes the layer again.
NDVI_ALGORITHM_VERSION = 2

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
# For a layer whose source has a new month every month: site_layers.py says so
# in a warning when the newest one ended longer ago than this. A month that is
# only late is not meant: August 2026 came 42 days after it ended.
NEWEST_MONTH_MAX_AGE_DAYS = 60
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
