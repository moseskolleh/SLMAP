# Vegetation anomaly

**Status:** in use. A new month is added when enough of the country could be seen.

## The question

*Is it greener or browner here than is usual for this month?*

Everything in Sierra Leone is green in September, so how green a place is mostly
tells you the time of year. Setting each month against the same month in other
years is what makes it say something.

## Source

| Property | Value |
|---|---|
| Greenness | [Digital Earth Africa, Monthly NDVI Anomaly](https://docs.digitalearthafrica.org/en/latest/data_specs/NDVI_Anomaly_specs.html), from the satellites Sentinel-2 and Landsat 8 and 9 |
| What is usual | their NDVI Climatology, from Landsat 5, 7 and 8, 1984 to 2020 |
| Water | their Water Observations from Space, all years |
| Resolution | 30 m, one value a month |
| Licence | CC BY 4.0 |

Digital Earth Africa works the anomaly out for the whole continent, and this map
does not do it again. What is done here is to choose the month and the pixels that
can be believed, and to draw them.

An earlier plan was to make it from Sentinel-2 alone, every ten days, against 2019
to 2024. Six years are too few to say what is usual. This has 37, and gives up the
ten days for them.

## Processing

NDVI is a number for how green the ground is, from the red and infrared light it
sends back. For each pixel, Digital Earth Africa takes the mean of the month,
subtracts the mean of that month in 1984 to 2020, and divides by how much that
month went up and down from year to year (the standard deviation). So 0 is a usual
month, and −1 is about as brown as one year in six.

`pipeline/vegetation/anomaly.py` then does this:

1. **Leaves out** pixels with too few clear views, in the baseline or in the
   month, and pixels that are mostly water.
2. **Chooses the month:** the newest one in which at least 60% of the country has a
   value.
3. **Holds** values beyond −2 and +2 at −2 and +2, the ends of the legend. A few
   pixels are at ten or twenty, under a cloud that was missed, and would colour
   the ones around them.
4. **Averages** three pixels by three into one of 90 m, on the grid of the map.

### Parameters

| Parameter | Value | In `pipeline/config.py` |
|---|---|---|
| Years that make "usual" | **1984 to 2020** | `NDVI_BASELINE_YEARS`, set by Digital Earth Africa |
| A pixel needs in those years, for the month | **10 clear views** | `NDVI_MIN_BASELINE_OBS`, set by Digital Earth Africa |
| A pixel needs in the month shown | **2 clear views** | `NDVI_MIN_CLEAR_VIEWS` |
| A pixel is water when it was under water in | **50% of its clear views** or more | `NDVI_MAX_WATER_FREQUENCY` |
| A month is shown when it has a value for | **60% of the country** | `NDVI_MIN_MONTH_COVER` |
| Size of a pixel on the map | **90 m** | `NDVI_PIXEL_M` |
| A pixel, at any zoom, has a colour when what is under it has values for | **50% of its footprint** | `OVERVIEW_MIN_VALID_FRACTION` |

### Why it stops in the rains

Cloud covers the country from June to September. This is how much of it had an
anomaly in 2026:

| Jan | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov |
|---|---|---|---|---|---|---|---|---|
| 99.7% | 96% | 51% | 2% | 0% | 0% | 13% | 57% | 96% |

So from about May the map goes on showing April, and says so, until October or
November is out. It does not fill the gap with a guess. A new month comes out on
about the 5th of the next one, and the site takes it up on the 8th.

### Why not at 30 m

The tiles for the whole country are 36 MB at 90 m and 361 MB at 30 m. That is a
cost to every reader on mobile data, and most of what it buys is speckle.

## Validation

**The rules were checked against the files.** A pixel has an anomaly where its
baseline has 10 clear views, and nowhere else. The build tests this for the country
each time, and stops if it no longer holds.

**One clear view is not enough.** These are the pixels of November 2026, over the
whole country, by the number of clear views each had in the month:

| Clear views in the month | Share of the country | Below −2 | Above +2 |
|---|---|---|---|
| 1 (left out) | 3% | 2.8% | 1.6% |
| 2 | 11% | 2.0% | 0.6% |
| 3 | 18% | 1.5% | 0.3% |
| 4 to 7 | 58% | 1.3 to 1.5% | 0.3 to 0.4% |

**It has not been checked on the ground.** Nobody has compared it with harvests, or
with what farmers in Sierra Leone say of a season. Until somebody does, it is a
reason to go and look, and not a finding.

### Recent years lean green

This is the thing to know before quoting the map. These are the Novembers of the
middle of the country, 8.3 to 9.8° N and 10.9 to 12.9° W, which is a little under
half of it:

| November | Middle value | Below zero |
|---|---|---|
| 2017 | −0.74 | 77% |
| 2018 | 0.12 | 43% |
| 2019 | 0.17 | 41% |
| 2020 | −0.20 | 60% |
| 2021 | 0.08 | 47% |
| 2022 | 0.37 | 28% |
| 2023 | 0.34 | 30% |
| 2025 | 0.31 | 30% |
| 2026 | 0.52 | 18% |

November 2024 is not in the table, because only 27% of that area could be judged.

If 1984 to 2020 were still what is usual, about half of the land would be below
zero. In 2017 to 2021 it was 41 to 77%. Since 2022 it has been 18 to 30%. Some of
that may be real: more rain, more trees or fields left to grow over. Some may
come from the instruments, since "usual" was measured by older satellites than the
ones that measure now. We cannot tell the two apart.

So compare places with each other, on the same map. A brown patch in a green
country means something. "The country is greener than normal" does not, from this.

## Known failure modes

- **It is not a crop map.** Brown can be a harvest, a burnt field, a new road, a mine
  or a house. It is not drought until somebody has looked.
- **Missed cloud and smoke look brown.** Thin cloud, haze and the smoke of the dry
  season take green away. Two clear views are little protection, and a small patch
  with straight or ragged edges is more likely this than the plants.
- **A month is an average.** A dry spell of ten days does not show, and neither
  does the week in which a field was cut.
- **Fields are smaller than the pixels.** Many farms in Sierra Leone are less than a
  hectare, and a pixel of 90 m is 0.8 of one. It shows a landscape and not a farm.
- **Towns.** Where there is next to nothing green, a small change is a large number.
  Do not read Freetown street by street.
- **Places that were cleared since.** A forest cut down in 2015 is brown every month
  after that, and the baseline does not learn of it.

## Citation

Salone Watch, *Vegetation anomaly of Sierra Leone*, from Digital Earth Africa,
Monthly NDVI Anomaly (CC BY 4.0), with the month shown on the map. There is no DOI
yet: one comes with the first release. Please credit the source as well:

- Digital Earth Africa, Monthly Normalised Difference Vegetation Index (NDVI)
  Anomaly and NDVI Climatology. https://www.digitalearthafrica.org
- Contains modified Copernicus Sentinel data, and Landsat data courtesy of the U.S.
  Geological Survey.
