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

Per-pixel NDVI, composited to dekads (10-day periods). Compare against the mean
and standard deviation of the same dekad across the baseline years, and report a
z-score.

### Parameters

| Parameter | Value | In code |
|---|---|---|
| Dekads per year | **36** | `DEKADS_PER_YEAR` in `pipeline/config.py` |
| Baseline period | **2019**–**2024** | `NDVI_BASELINE_YEARS` |
| Minimum baseline observations per pixel | **3** | `NDVI_MIN_BASELINE_OBS` |

### Two open problems with these numbers

Both are recorded here rather than in a ticket, because they change how the
output should be read and a reader has no other way to know.

**The dekad calendar drops days.** The current implementation computes a
dekad's first day as `(dekad - 1) * 10 + 1` over 36 dekads, which covers days
1–360. Days 361–365 fall outside every dekad, and a leap year shifts the whole
calendar by one. Standard practice — and what CHIRPS and the FEWS NET products
use — is month-based dekads: 1–10, 11–20, 21–end of month. That is the
definition this layer should adopt, and the remainder must be handled
explicitly rather than dropped. ROADMAP 6.1.

**Three observations is a thin basis for a standard deviation.** The z-score
divides by a baseline standard deviation computed from as few as three values.
The code floors that divisor at 0.01 to avoid dividing by zero, which is
correct as far as it goes — but where the true baseline variability is genuinely
tiny, the floor still permits enormous z-scores that look like a dramatic
anomaly and are really just a thin baseline. The per-pixel baseline count must
be published alongside the anomaly so a reader can see where the number is soft.
ROADMAP 6.2.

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
