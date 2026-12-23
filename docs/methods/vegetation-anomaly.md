# Vegetation anomaly

**Status:** in use. A new month is added when enough of the country could be seen.

## The question

*Is it greener or browner here than in the same month of recent years?*

Everything in Sierra Leone is green in September, so how green a place is mostly
tells you the time of year. Setting each month against the same month in other
years is what makes it say something.

## Source

| Property | Value |
|---|---|
| Greenness | [Digital Earth Africa, Monthly NDVI Anomaly](https://docs.digitalearthafrica.org/en/latest/data_specs/NDVI_Anomaly_specs.html): the mean NDVI of each month since 2017, from the satellites Sentinel-2 and Landsat 8 and 9, and the number of clear views it is from |
| Water | their Water Observations from Space, all years |
| Resolution | 30 m, one value a month |
| Licence | CC BY 4.0 |

## Processing

NDVI is a number for how green the ground is, from the red and infrared light it
sends back. Bare ground is near 0.1 and thick forest near 0.9.

`pipeline/vegetation/anomaly.py` does this for each pixel:

1. **Takes the earlier years:** the same month in every year since 2017 in which the
   pixel had enough clear views. For November 2026 those are the Novembers of 2017
   to 2025, less 2024. Digital Earth Africa worked that one out before it was over,
   and such a month is not used until they make it again in full.
2. **Finds what is usual:** the middle one of those years. One bad year, or one cloud
   that was missed, does not move it, as it would an average.
3. **Subtracts it** from the month shown. So 0 is a month like the middle one, and
   +0.10 is greener by a tenth.
4. **Leaves out** pixels with too few clear views or too few earlier years, and
   pixels that are mostly water.
5. **Chooses the month:** the newest one in which at least 75% of the country has a
   value.
6. **Holds** values beyond −0.15 and +0.15 at −0.15 and +0.15, the ends of the
   legend, which is 2% of them, and **averages** three pixels by three into one of 90 m, on the grid of
   the map.

### Parameters

| Parameter | Value | In `pipeline/config.py` |
|---|---|---|
| The month is set against the same month | **since 2017** | `NDVI_FIRST_YEAR` |
| A pixel needs | **5 earlier years** | `NDVI_MIN_EARLIER_YEARS` |
| In each of them, and in the month shown, it needs | **2 clear views** | `NDVI_MIN_CLEAR_VIEWS` |
| A pixel is water when it was under water in | **50% of its clear views** or more | `NDVI_MAX_WATER_FREQUENCY` |
| A month is shown when it has a value for | **75% of the country** | `NDVI_MIN_MONTH_COVER` |
| Size of a pixel on the map | **90 m** | `NDVI_PIXEL_M` |
| A pixel, at any zoom, has a colour when what is under it has values for | **50% of its footprint** | `OVERVIEW_MIN_VALID_FRACTION` |

### Why not against 1984 to 2020

Digital Earth Africa also publishes the comparison ready made, against the years
1984 to 2020, and this layer was first built from it. They
[advise against](https://docs.digitalearthafrica.org/en/latest/data_specs/NDVI_Climatology_specs.html)
that where a pixel has fewer than about 30 clear views in those years, and say that
it is poor in Africa near the equator. In Sierra Leone this is how much of the
country has 30 or more:

| Jan | Feb | Mar | Apr | May | Jun to Sep | Oct | Nov | Dec |
|---|---|---|---|---|---|---|---|---|
| 70% | 17% | 22% | 6% | 0% | 0% | 0% | 11% | 67% |

There were three ways to go on, and we measured them against each other:

- **Keep it all, with a warning.** In November nine tenths of the map would be what
  the warning is about.
- **Keep only the pixels with 30 views.** Only December and January would have enough
  of them to show, and always the same 30% of the country would be blank, mostly in
  the south and on the coast.
- **Use the years since 2017.** They are few, but they were seen often. Behind what is
  usual for a pixel in November stand 27 clear views, against 20 in the long record,
  and in January 58 against 32 (the middle pixel of each). This is what the map does.

The two mostly agree where the long record is good. Of the pixels with 30 views, 81%
are on the same side of zero in November 2026 and 82% in January 2026. Where the
long record says clearly brown, this map is brown too in 95% and 85% of them. The
views behind a pixel and these shares are from 32 squares of 24 km, a fifth of the
country, and the rest on this page is from all of it.

What is given up is time. Nine years cannot say what was usual before 2017.

### Why it stops in the rains

Cloud covers the country from June to September. This is how much of it could be
judged in 2026, by the rules above:

| Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov |
|---|---|---|---|---|---|---|---|---|---|---|
| 100% | 100% | 100% | 98% | 68% | 18% | 0% | 0% | 17% | 42% | 89% |

So from about May the map goes on showing April, and says so, until November or
December is out. That can be half a year. It is why a month needs three quarters of
the country: May had two thirds in 2026, and a map with a third of it blank would
have stood until December. The map does not fill the gap with a guess.

A new month usually comes out on about the 5th of the next one, and the site takes
it up on the 8th. Some come later: January 2026 is dated 17 February. So the site
looks again on the 22nd.

### Why not at 30 m

The tiles for the whole country are 36 MB at 90 m and 361 MB at 30 m. That is a
cost to every reader on mobile data, and most of what it buys is speckle.

## Validation

**It has not been checked on the ground.** Nobody has compared it with harvests, or
with what farmers in Sierra Leone say of a season. Until somebody does, it is a
reason to go and look, and not a finding.

**Small differences say nothing.** What is usual comes from nine years at most, and
those years differ. Drawing them again at random moves it by about 0.03 in November
and 0.02 in January. So a difference of less than about 0.05 may be nothing, and
that is three fifths of the country in November 2026. The middle of the legend is pale
for that reason.

**One clear view is not enough.** These are the pixels of November 2026, over the
whole country, by the number of clear views each had in the month. Rivers are left
out:

| Clear views in the month | Share of the country | Below −0.15 | Above +0.15 |
|---|---|---|---|
| 1 (left out) | 3% | 1.7% | 2.5% |
| 2 | 11% | 1.5% | 2.4% |
| 3 | 17% | 1.1% | 1.6% |
| 4 to 7 | 56% | 0.8 to 1.0% | 0.8 to 1.4% |

**Nor are three or four earlier years.** Of the same pixels, those with fewer years to
go by are far more often much greener than usual. A likely reason is cloud that was
missed. It makes an earlier year look brown, and of few years each one counts for more:

| Earlier years | Share of the country | Below −0.15 | Above +0.15 |
|---|---|---|---|
| 3 (left out) | 2% | 1.4% | 8.7% |
| 4 (left out) | 5% | 1.1% | 6.2% |
| 5 | 9% | 1.0% | 5.0% |
| 6 | 13% | 0.9% | 2.6% |
| 7 | 26% | 1.0% | 1.2% |
| 8 | 41% | 1.0% | 0.4% |

### Recent years lean green

This is the thing to know before quoting the map. If nothing had changed since 2017,
about half of the country would be below zero:

| | Middle value | Below zero |
|---|---|---|
| November 2022 | +0.03 | 26% |
| November 2023 | +0.02 | 32% |
| November 2025 | +0.02 | 33% |
| November 2026 | +0.03 | 22% |
| January 2022 | +0.03 | 29% |
| January 2023 | +0.06 | 14% |
| January 2024 | +0.04 | 25% |
| January 2025 | 0.00 | 51% |
| January 2026 | +0.03 | 27% |

These are all the pixels with enough clear views, also in the Novembers of 2022 and
2023, which did not have enough of the country to be shown. November 2024 is not in the
table: Digital Earth Africa made it on the 8th of that month, from about its first week,
and has not made it again.

Some of that may be real: more rain, more trees, or fields left to grow over. Some
of it may come from how it is measured. In September 2022 Digital Earth Africa
[stopped waiting](https://docs.digitalearthafrica.org/en/latest/data_specs/NDVI_Anomaly_specs.html)
for the last pictures of Landsat 8, so that a month is out five days after it ends,
and Landsat 9 joined in the same year. In dry months the years since are greener by
0.03 than the years before. In their yearly pictures from one kind of satellite alone,
the rise is a third of that or less. We cannot tell the two apart.

So compare places with each other, on the same map. A brown patch in a green
country means something. "The country is greener than normal" does not, from this.

## Known failure modes

- **"Usual" is short.** It is the middle of five to nine years, and they may not have
  been usual ones. A drought before 2017 is not in it.
- **It is not a crop map.** Brown can be a harvest, a burnt field, a new road, a mine
  or a house. It is not drought until somebody has looked.
- **Missed cloud and smoke look brown.** Thin cloud, haze and the smoke of the dry
  season take green away. Two clear views are little protection, and a small patch
  with straight or ragged edges is more likely this than the plants.
- **A month is an average.** A dry spell of ten days does not show, and neither
  does the week in which a field was cut.
- **Fields are smaller than the pixels.** Many farms in Sierra Leone are less than a
  hectare, and a pixel of 90 m is 0.8 of one. It shows a landscape and not a farm.
- **Towns.** Where there is next to nothing green, there is next to nothing to
  compare. Do not read Freetown street by street.
- **Slow change fades.** A forest cut down in 2025 is brown now. One cut down in 2020
  is not: by now that is what is usual there. This map does not show how much forest
  is gone.

## Citation

Salone Watch, *Vegetation anomaly of Sierra Leone*, from Digital Earth Africa,
Monthly NDVI Anomaly (CC BY 4.0), with the month shown on the map. There is no DOI
yet: one comes with the first release. Please credit the source as well:

- Digital Earth Africa, Monthly Normalised Difference Vegetation Index (NDVI)
  Anomaly. https://www.digitalearthafrica.org
- Contains modified Copernicus Sentinel data, with the years from 2017 to the one
  shown, and Landsat data courtesy of the U.S. Geological Survey.
