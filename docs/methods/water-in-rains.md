# Under water in the rains

**Status:** counts the last nine rainy seasons. It is not a flood map, and most of the country is
blank on it.

## The question

*In how many of the last nine rainy seasons did radar see this ground under water?*

From July to November clouds hide the ground from most satellites. Those of Sentinel-1 have a
radar, which sees through them. A season counts when the ground was water on two evenings of it or
more, at least twelve days apart.

**The darker the blue, the more seasons.** The palest is one of the nine, and the darkest is all
nine. The map does not say which seasons they were, how deep the water was, or how long it stood.

**No colour does not mean that a place stays dry.** The radar misses water under trees, between
houses, and where grass or rice stands in it, and most of what is gone within twelve days. So the
map has no zero. Where no water was seen it says "Not known".

**All nine seasons** is mostly a pond or a swamp that is under water in every rains. **One season**
can be a flood that comes once in years. But about half of what has it is the edge of ground that
is wet more often, where the water reached a little further in one season.

**The map shows the newest nine seasons in a row that could be counted**, and the legend says which
they are. When a new one comes in, the oldest drops out, and a place that was under water only then
loses its colour. When the radar missed too much of a season, the map stays as it was.

The radar was to make the flood map. We checked it against floods in Freetown and in six other
towns, and it does not show them. It does show those of open river plains, where the water stays
for weeks and no rice stands in it. That check is written up in
[docs/radar-check.md](../radar-check.md). It is why the layer has this name, and why the towns are
blank.

### Which of the two water maps

| The map | [Where water has been seen](water-seen.md) | Under water in the rains |
|---|---|---|
| Made from | ordinary pictures since 2015 | radar, in the last nine rainy seasons |
| Cloud | hides the ground, so it has hardly seen the rains | does not matter |
| The number | in how many of the clear pictures there was water | in how many rainy seasons there was |
| Good for | rivers, lakes, creeks, and swamps that are not overgrown | open river plains, and in how many years they go under water |
| Misses | what comes and goes while it is cloudy | water under trees, in grass and in rice, and what is gone within twelve days |
| No colour | in towns, and where there were too few clear views | in towns, on bare ground and slopes, along rivers, lakes and the sea, and wherever no water was seen |

They count different things, so one can have a colour where the other has none, and either can be
wrong. Neither shows the floods of towns, or most of the water in the bolilands.

## Source

| Property | Value |
|---|---|
| Water | [Digital Earth Africa, Sentinel-1 backscatter](https://docs.digitalearthafrica.org/en/latest/data_specs/Sentinel-1_specs.html): how strongly the ground throws the radar's beam back, corrected for the lie of the land, and the angle at which the beam meets it |
| Satellites | Sentinel-1, of the European Union's Copernicus programme. One of them comes by every twelve days |
| Resolution | 22 m (0.0002 degrees) |
| Seasons | July to November, the last nine that are over. The legend says which |
| Rivers, lakes and the sea | [Digital Earth Africa, Water Observations from Space](https://docs.digitalearthafrica.org/en/latest/data_specs/Landsat_WOfS_specs.html), as in [Where water has been seen](water-seen.md) |
| Towns | World Settlement Footprint 2019, by the German space agency DLR, as in the same layer |
| Built-up and bare ground | [ESA WorldCover 2021](https://esa-worldcover.org), which has the kind of ground for every 10 m |
| Licence | Sentinel data is [free and open](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice). The other three are CC BY 4.0 |

## Processing

`pipeline/flood/rainy_seasons.py` counts, one season at a time:

1. **Takes the passes** of the evening, from July to November. There are some in the morning too,
   but only since 2026, and a season with more passes would find more water. For the same reason no
   two that count may be closer than 12 days. So far none were.
2. **Gives each place one track.** Three tracks of the satellite see the country. For each place
   only one of them counts: the one that sees it at an angle nearest to 38.9 degrees from straight
   down. That is the middle of the strip that a track sees.
3. **Finds the water.** Still water is a mirror. It throws the beam away from the satellite, and
   looks dark. The rule calls a pixel water when the middle value within 50 m of it is below
   −16 dB (σ⁰, VV).
4. **Leaves out the high tides** in the west. In the 4 days before a new or a full moon the tide is
   high when the satellite comes by, and the sea stands on the land along the lower Scarcies. On
   the track that sees them those passes do not count.

The counts are on this site, in a file for each season:
[index.json](https://moseskolleh.github.io/SLMAP/seasons/index.json) names them. The next count goes
on from them, and anybody may work with them. They are not a map. They have numbers for the towns,
the runways and all the other ground that is blank here too, and a 0 does not mean that the ground
was dry.

`pipeline/flood/water_in_rains.py` makes the layer from the nine counts. The colour stands for the
number of seasons in which a place was water on 2 passes or more. One pass alone can be a heavy
shower, which looks like water too. Ground without such a season has no colour.

**Some ground is left blank whatever the count says:**

- **Freetown, the other towns and the larger villages.** They are the same as in [Where water has
  been seen](water-seen.md).
- **Built-up and bare ground**, and 50 m around it. A runway, sand, gravel and the ground of a mine
  are as smooth as water.
- **All of the airfields of Lungi and Bonthe**, since the mown grass there is as smooth.
- **Ground that slopes.** Water does not stand on it, but smooth grass and rock on a hillside can
  look the same. A place is left out when more than half of the ground within 100 m is turned
  5 degrees or more from level.
- **The rivers, the lakes and the sea**, and 100 m along them, where the shore itself moves. That
  is ground that was water in 50% of Landsat's clear views or more. A river bed that is dry for
  much of the year is not, so in a wide one there can be patches with a colour.
- **Ground that was seen on fewer than 8 passes** in one of the seasons.

**Most small patches are not there until you zoom in.** Seen from afar a point of the map is as
wide as many pixels. It has the mean of those with a colour, and only when they fill a quarter of
it. By the map's own tiles, half of the ground with a colour is missing on the view of the whole
country, and two thirds on that of a phone.

### Parameters

| Parameter | Value | In `pipeline/config.py` |
|---|---|---|
| A season | **July to November** | `RAINS_MONTHS` |
| Passes that count are apart by | **12 days** or more | `RAINS_APART_DAYS` |
| A place goes by the track that looks at it from nearest to | **38.9 degrees** from straight down | `RAINS_BEST_ANGLE` |
| Water is darker than | **−16 dB** | `S1_WATER_THRESHOLD_DB` |
| by the middle value | **within 50 m** | `RADAR_AROUND_M` |
| High tides are the passes in | **the 4 days before** a new or a full moon | `RAINS_TIDE_DAYS` |
| Seasons on the map | **the last nine** | `RAINS_SEASONS` |
| A season counts with water on | **2 passes or more** | `RAINS_WET_PASSES` |
| A pixel has no value when in one of the seasons it was seen on | **fewer than 8 passes** | `RAINS_MIN_PASSES` |
| Blank along rivers, lakes and the sea | **100 m along them** | `RAINS_SHORE_M` |
| Blank around built-up and bare ground | **50 m around it** | `RAINS_HARD_M` |
| Blank airfields | **Lungi**, 2,200 m around its middle, and **Bonthe**, 700 m | `RAINS_AIRFIELDS` |
| Ground slopes when it is turned from level by | **5 degrees or more**, towards the satellite or away from it | `RAINS_SLOPE_DEG` |
| Blank where this is more than half of the ground | **within 100 m** | `RAINS_SLOPE_M` |
| From afar, a point has a colour when what is under it has values for | **25% of its footprint** | `RAINS_OVERVIEW_FRACTION` |

### What the numbers come to

From 2018 to 2026:

| Rainy seasons under water, of nine | km² | Share of what has a colour |
|---|---|---|
| 1 | 153 | 45% |
| 2 | 57 | 17% |
| 3 | 32 | 9% |
| 4 | 23 | 7% |
| 5 | 19 | 6% |
| 6 | 12 | 4% |
| 7 | 10 | 3% |
| 8 | 11 | 3% |
| 9 | 24 | 7% |

Together that is 342 km², or 0.5% of the country. Two thirds of it are in five districts by the
sea: Bonthe has 86 km², Pujehun 60, Port Loko 39, Kambia 31 and Moyamba 19. Most of the rest is in
Bombali with 36 km², Karene with 35 and Tonkolili with 27. To see it, zoom in on [the lower
Scarcies](https://moseskolleh.github.io/SLMAP/?layer=water-in-rains&lng=-12.98&lat=8.86&z=11) or on
[the lower Sewa and
Waanje](https://moseskolleh.github.io/SLMAP/?layer=water-in-rains&lng=-11.79&lat=7.23&z=11).

**Nearly half of it has one season only.** Of those 153 km², 71 lie within 50 m of ground with
more, and are the edge of it. 42 lie further off, and had water on one evening of some other season
as well. The last 40 never had any in another season.

### The nine seasons one by one

2024 was the wettest of them. Two fifths of the ground with one season has it from that year:

| Season | Under water, km² | Of that, in no other season, km² |
|---|---|---|
| 2018 | 62 | 3 |
| 2019 | 143 | 24 |
| 2020 | 81 | 7 |
| 2021 | 61 | 4 |
| 2022 | 133 | 19 |
| 2023 | 83 | 2 |
| 2024 | 202 | 65 |
| 2025 | 130 | 11 |
| 2026 | 108 | 17 |

### With other settings

How much hangs on the numbers can be seen from others. Each row changes one of them:

| What is changed | With a colour, km² | Of that, in 5 seasons or more | In all nine |
|---|---|---|---|
| **As on the map** | 342 | 77 | 24 |
| 0 m from rivers, lakes and the sea | 425 | 132 | 65 |
| 200 m from rivers, lakes and the sea | 316 | 70 | 21 |
| 0 m from built-up and bare ground | 346 | 79 | 25 |
| 100 m from built-up and bare ground | 337 | 76 | 24 |
| With the ground that slopes | 346 | 78 | 25 |
| Water on 1 pass makes a season | 742 | 143 | 36 |
| Water on 3 passes makes a season | 222 | 50 | 19 |
| With the high tides | 362 | 84 | 26 |

Two of them matter most. If one evening with water made a season, and not two, more than twice as
much ground would have a colour, and a heavy shower would count like a flood. And without the 100 m
along rivers, lakes and the sea there would be 83 km² more, half of it under water in every season:
that is the shore itself.

How dark the water has to be matters as much. That is not in the table, because for another
limit the pictures of nine seasons would have to be read again. We tried it on the two river plains
named above, whose pictures we had from the check. With −15 dB in the place of −16, 37% more ground
would have a colour there, and with −17 dB 26% less.

`python3 pipeline/flood/water_in_rains.py` prints the three tables. The last two numbers were
worked out beside it.

### Why no colour says "no season"

It would be wrong where it matters. The bolilands, the wide grassland of the north, are [flooded in
the rainy season](https://www.cbd.int/doc/world/sl/sl-nr-05-en.pdf). The grass stands out of the
water there, and the radar sees the grass. We looked at the lowest of that grassland between 8 and
9 degrees north, some 1,000 km² that lie less than half a metre above a stream. The radar found
water on one twentieth of it. A colour for "no season" would say of all the rest that it stays dry.

We tried one, for ground where nothing that we know of hides the water. It would have been on 18%
of the country, and two fifths of that lies less than 2 m above a stream.

### What else is as smooth as water

A mirror need not be wet. By the rule most of the runway of Lungi is under water in one to eight of
the nine seasons, and part of the airstrip at Bonthe in one to five. So built-up and bare ground is
blank. Beside both runways the mown grass is as smooth as they are, and no map has it, so these two
airfields are left out by name. No other airfield has a colour.

On hillsides it was short grass and bare rock. Before we left out the slopes, more than half of the
colour in Kono was on them. The rule takes away 2.8 of the 3.4 km² with a colour that lay 20 m or
more above the nearest stream. Of the 320 or so that lay less than 1 m above one, it takes 0.9.

(What this section and the one before it say was worked out beside the program too. The heights
above a stream are not those of [Low ground](terrain-susceptibility.md). They are the Alaska
Satellite Facility's [GLO-30 HAND](https://glo-30-hand.s3.amazonaws.com/readme.html), from a model
of the ground that still has the trees and the roofs on it.)

## Validation

**It has not been checked on the ground in Sierra Leone.** What we did:

- **Against floods in towns. It fails**, and so towns are blank. We looked for floods on 14 days in
  Freetown, and for 16 floods in six other towns. The radar had next to no water at any of those
  places when it next came by. The dates and the sources are in
  [docs/radar-check.md](../radar-check.md).
- **Against floods on open river plains. It shows most of the water that the radar saw, and about
  half of what is not there in other years.** We took five floods, one on the lower Scarcies and
  four on the lower Sewa and Waanje. On 10 September 2024 the radar had 41 km² of land under water
  on the Scarcies, and 77% of it has a colour. On 20 of those 41 km² there is hardly ever water at
  that time of a year without a flood, and of these 56% has a colour. On the Sewa and Waanje, in a
  flood that the disaster agency reported, it was 77% of 60 km² on 4 September 2022, and 49% of the
  26 km² that are hardly ever water. In the other three floods it was 63%, 52% and 96% of such
  ground.
- **Against the disaster agency's list of floods of September 2024. It fails.** The list names 25
  chiefdoms, and by the water in the radar's pictures of that month they cannot be told from the
  others.
- **Against the sea.** Over all the passes the rule has 97% of the sea around Freetown as water. In
  a storm it has half of it or less, because a rough sea is no mirror.
- **Against Landsat.** 73% of the ground with a colour had water in at least one of Landsat's clear
  views. In the country as a whole 7% had. The two see different things, but mostly on the same
  ground.
- **Against villages.** OpenStreetMap has 8,732 places with a name. Three of them, all hamlets,
  have their point on ground with a colour. So the map hardly ever says that somebody's house is
  under water. Nor does it say anything about the ground that people live on.

Not checked: how much of a flood the radar misses, since nobody has walked the edge of one for us
to compare with. Nor have we held the map against reports of floods outside four stretches of
river, and more than half of the ground with a colour lies outside them.

## Known failure modes

- **Floods in towns are not on it**, and water beside houses hardly ever is. A wall and the ground
  before it throw the beam straight back. For towns there is a list of [the floods that reports
  name](reported-floods.md).
- **Most of what is gone within twelve days is missing.** The satellite comes by every twelve days,
  and a season counts with water on two evenings. So water that stands for less than 12 days is
  mostly missed, and some that stands for less than 24 days too.
- **Most water in tall grass, in standing rice and under trees is missing.** The bolilands, the
  rice swamps round Mambolo, the mangroves and valleys with trees are nearly all blank. Many of
  them are under water in every rains.
- **It does not say why there was water.** A flood, a swamp, a mine's pond, a rice field before the
  rice is up, and the tide look the same.
- **The tide is in it by the coast.** The high tides are left out in the west only. In the south,
  along the creeks of Bonthe and Pujehun, some of the water can be the tide's.
- **Smooth ground can look like water.** The map of built-up and bare ground is of 2021, and what
  was built or laid bare since then is not left out. Nor is mown grass anywhere but on the two
  airfields.
- **A few hillsides still have a colour.** The radar's angles show slopes that face the satellite
  or turn away from it, and hardly those that lie sideways.
- **Two heavy showers can make a season.** The radar sees drops as they fall, and it can take them
  for water.
- **Not every season was seen as often.** In the west 9 to 11 evenings of a season count, without
  the high tides, and in the rest of the country 11 to 13. More evenings find a little more water.
- **Nine seasons are few.** "One of nine" does not mean once in nine years. A flood that comes once
  in thirty years can be among them, and one that comes every ten years can be missing.
- **The towns are those of 2019.** Houses built since then can stand on ground that has a colour.
- **It is not a depth, and not a forecast.** It says nothing about how deep the water was, or where
  it will be next year.

## Citation

Salone Watch, *Under water in the rains, Sierra Leone*, from Copernicus Sentinel-1 data processed
by Digital Earth Africa, and from Digital Earth Africa, Water Observations from Space, DLR, World
Settlement Footprint 2019, and ESA WorldCover 2021 (these three CC BY 4.0), with the years shown on
the map. There is no DOI yet: one comes with the first release. Please credit the sources as well:

- Contains modified Copernicus Sentinel data, with the years shown on the map, processed by Digital
  Earth Africa. https://www.digitalearthafrica.org
- Digital Earth Africa, Water Observations from Space, Annual Summary.
- DLR, World Settlement Footprint 2019. The paper on it: Marconcini, M., Metz-Marconcini, A., Esch,
  T. and Gorelick, N. (2021). Understanding Current Trends in Global Urbanisation: The World
  Settlement Footprint Suite. *GI_Forum* 2021(1), 33–38.
  https://doi.org/10.1553/giscience2021_01_s33
- ESA WorldCover project 2021. Contains modified Copernicus Sentinel data (2021) processed by ESA
  WorldCover consortium. https://esa-worldcover.org The data set: Zanaga, D. and others (2022). ESA
  WorldCover 10 m 2021 v200. https://doi.org/10.5281/zenodo.7254221
- Landsat data courtesy of the U.S. Geological Survey.
