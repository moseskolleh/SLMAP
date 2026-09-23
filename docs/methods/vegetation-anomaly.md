# Vegetation anomaly

**Status:** pending

## The question

*Is vegetation here greener or browner than normal for this time of year?*

The seasonal baseline is what makes this meaningful. Raw NDVI in Sierra Leone
mostly measures the calendar — everything is green in September. Comparing
against the same month across prior years is what turns it into a signal.

## Source

**Sentinel-2 L2A** surface reflectance, 10m, 5-day revisit.

## Processing

Per-pixel NDVI from cloud-masked Sentinel-2 (Cloud Score+ `cs_cdf` ≥ 0.6),
composited to dekads. Overlapping Sentinel-2 granules are merged first, so one
acquisition day is one observation however many tiles it appears in. Each
pixel's median NDVI for the dekad is compared against the mean and standard
deviation of every clear acquisition day in the same dekad across the baseline
years, and reported as a z-score.

### Parameters

| Parameter | Value | In code |
|---|---|---|
| Dekads per year | **36** | `DEKADS_PER_YEAR` in `pipeline/config.py` |
| Baseline period | **2019**–**2024** | `NDVI_BASELINE_YEARS` |
| Minimum baseline observations per pixel | **3** | `NDVI_MIN_BASELINE_OBS` |
| Clear-pixel Cloud Score+ `cs_cdf` | ≥ **0.6** | `NDVI_CLOUD_SCORE_MIN` |
| Floor on the baseline standard deviation | **0.01** | `NDVI_SD_FLOOR` |

### The dekad calendar

Month-based, as CHIRPS and the FEWS NET products define it: each month has
three dekads, days 1–10, 11–20, and 21 to the end of the month. The third dekad
therefore runs 8 to 11 days — 21–28 February in a common year, 21–29 in a leap
year, 21–31 in a 31-day month. Every day of every year falls in exactly one
dekad, and a leap day shifts nothing after it. Dekad 1 is 1–10 January; dekad
36 is 21–31 December. `dekad_bounds` in `pipeline/vegetation/ndvi_anomaly.py`
is the definition, and `pipeline/tests/test_dekads.py` checks that it tiles the
year with no gaps or overlaps.

An earlier draft counted dekads as 10-day blocks of the day of year. That
covered days 1–360, silently dropped the last five or six days of every year,
and shifted every dekad after February by a day in leap years. ROADMAP 6.1.

### The baseline count is published with the anomaly

Every output carries two bands: `ndvi_z`, the z-score, and `n_baseline`, the
number of clear baseline acquisition days behind it. Pixels with fewer than 3
are no-data.

Days, not images. Sentinel-2 is distributed as overlapping 110 km granules, and
the UTM 28/29 zone boundary at 12°W runs through Sierra Leone, where the overlap
is wider still. Counted per image, one clear acquisition in an overlap would
count two to four times — enough to pass the minimum on its own, with a spread
of near-identical values that drives the standard deviation to the floor. The
granules of each day are mosaicked before anything is counted.

The count is published, not just used as a mask, because three observations is
a thin basis for a standard deviation. The divisor is floored at 0.01 to avoid
dividing by zero, which is correct as far as it goes — but where a thin baseline
makes the true variability look tiny, the floor still permits enormous z-scores
that look like a dramatic anomaly and are really just a small sample.

Where the baseline count is low, the z-score is soft, and the interface must be
able to say so. ROADMAP 6.2.

## Known failure modes

- **Cloud.** Freetown in August may yield no usable optical observations at all.
  Return no-data rather than a stale composite.
- **Short baseline.** Sentinel-2 starts in 2015, so the baseline is thin and a
  z-score is noisier than the number suggests.
- **Not a crop model.** A brown pixel may be harvest, fallow, a fire, or a new
  building. It is not automatically drought, and must not be captioned as such.
- **Mixed pixels** at 10m over smallholder plots — typical field sizes in Sierra
  Leone are at or below the resolution limit.

## Citation

Pending first release.
