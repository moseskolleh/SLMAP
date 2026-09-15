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
z-score. Record the baseline period and the minimum number of clear observations
required for a valid baseline pixel.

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
