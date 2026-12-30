# Where water has been seen

**Status:** in use, with Freetown, the other towns and the larger villages left blank. It is not
a flood map.

## The question

*In how many of the clear satellite pictures since 2015 was this ground under water?*

That is not how often it floods. The satellite passes every eight days or so, and in the
rains it mostly sees cloud. A flood that comes and goes in a night leaves nothing in the
record. So the colours say where water has stood, and **"never seen wet" does not mean that
the ground stays dry.**

The layer was first meant to be the flood map. We checked it against floods in Freetown and
in six other towns, and it does not show them. That check is written up in
[docs/flood-check.md](../flood-check.md). It is why the layer has this name, and why the
towns are blank.

There is a second map of water, made from radar: [Under water in the rains](water-in-rains.md).
Its page says what each of the two is good for.

## Source

| Property | Value |
|---|---|
| Water | [Digital Earth Africa, Water Observations from Space, Annual Summary](https://docs.digitalearthafrica.org/en/latest/data_specs/Landsat_WOfS_specs.html): for each year, in how many pictures a pixel could be seen clearly, and in how many of those it was water |
| Satellites | Landsat 8 and 9, and 7 until January 2024 |
| Resolution | 30 m, one count a year |
| Years | 2015 to the last one that Digital Earth Africa has finished. The legend says which |
| Towns | [World Settlement Footprint 2019](https://geoservice.dlr.de/web/datasets/wsf_2019), by the German space agency DLR: whether a spot of 10 m was built on in 2019, from pictures of Sentinel-1 and Sentinel-2. We read the copy that [Digital Earth Africa](https://docs.digitalearthafrica.org/en/latest/data_specs/World_Settlement_Footprint_specs.html) keeps |
| Licence | CC BY 4.0, both |

Whether a pixel is water in a picture is decided by Digital Earth Africa, from its colour
and its infrared. We add up and divide, and change none of it.

## Processing

`pipeline/flood/water_seen.py` does this for each pixel:

1. **Adds up** the clear views since 2015, and the views in which it was water.
2. **Divides** the second by the first. 20% means that it was water in one clear picture out
   of five. It does not mean one day out of five, because most of the clear pictures are
   from the dry season.
3. **Leaves out** three kinds of ground: Western Area Urban, which is Freetown; the other
   towns and the larger villages; and pixels with fewer than 50 clear views. These are
   blank, and never zero. A river that runs through a town keeps its colour where it was
   water in half of its clear views or more. A narrow one, as at Bumbuna, breaks off.
4. **Holds** everything over 50% at 50%. A pixel that was water in 50% of its clear views or
   more is a river, a lake or the estuary, and they are all the same dark blue.
5. **Lays them on the grid of the map**, where a pixel is one of 30 m as well, and the mean
   of up to four of the source's.

### Parameters

| Parameter | Value | In `pipeline/config.py` |
|---|---|---|
| Pictures count | **since 2015** | `FLOOD_START` |
| A pixel has no value with | **fewer than 50 clear views** | `WOFS_MIN_CLEAR_VIEWS` |
| It is a river, a lake or the estuary when it was water in | **50% of its clear views** or more | `WOFS_PERMANENT_WATER` |
| Left blank whatever the record says | **Western Area Urban** | `WOFS_LEFT_OUT` |
| Elsewhere a pixel is in a town, and blank unless it is a river, when the footprint of 2019 has as built on | **10% of the ground** around it | `WOFS_TOWN_BUILT` |
| and around it means | **within 250 m of it** | `WOFS_TOWN_REACH_M` |
| Size of a pixel on the map | **30 m** | `WOFS_PIXEL_M` |
| A pixel, at any zoom, has a colour when what is under it has values for | **50% of its footprint** | `OVERVIEW_MIN_VALID_FRACTION` |

### What the numbers come to

From 2015 to 2025:

| Ground | Share of the country |
|---|---|
| Has a colour | 86.7% |
| Has none, because it was not seen often enough | 12.2% |
| Has none, because it is in another town or a larger village | 0.9% |
| Has none, because it is Freetown | 0.1% |

Of the pixels of the map that have a colour, 86.9% were never water in a clear picture, and
2.3% were in 5% of them or more. In the source's own pixels it is 91.6% and 2.2%: a pixel of
the map is the mean of up to four of those, so fewer are exactly zero. The rivers, the lakes
and the part of the estuary that is inside the outline of the country are counted in all of
these. They are 0.6% of the country. Nearly all of the ground that was not seen often enough
was never seen at all. Digital Earth Africa leaves out slopes of more than 12 degrees, where
shadow looks like water. The middle one of the pixels that have a value stands on 168 clear
views, over eleven years.

### Why Freetown is blank

Floods are reported again and again at Kroo Bay, Susan's Bay, Culvert and Lumley. Within 500
m of our points for those places, and away from the shore, no pixel was water in more than
2% of its clear views, and most in none. The few wet views that we looked at were the shadow
of a cloud, or haze. So a zero there is not a finding, and the map does not show it.

### Why the other towns are blank

The pictures do not have their floods either. We looked for 16 that were reported from 2022 to
2026, in Makeni, Waterloo, Regent, Bo, Kailahun and Koidu. For 15 of them no picture shows the
flooded ground on that day or the four days after: there was no picture, or there was cloud
over the place. For the last one, in Makeni, the picture of that day is clear over the middle
of the town and has next to no water, 2 pixels of 821. The dates and the sources are in
[docs/flood-check.md](../flood-check.md). Water between houses can also be narrower than a
pixel.

Before the towns were taken out, the map told most of their people that their ground stays
dry. Of what is now blank, 93% had never been wet in a clear view. Within 1.5 km of the middle
of Bo it was 96%, in Kenema 93%, and in Makeni 81%. (`pipeline/flood/check_places.py` prints
these, in the source's own pixels.)

A town is more than its roofs. The swamp between two quarters is not built on, and is the
first to flood. So a pixel counts as town when the footprint has a tenth of the ground within
250 m of it as built on. It takes in yards and lanes: by Google's Open Buildings, the roofs
cover less than a third of that. A patch smaller than the circle, which is 20 hectares, does not
count, and a gap smaller than it is filled. That makes 726 patches, of 669 km² in all.

OpenStreetMap has 68 cities and towns outside Freetown. All of them have some of this ground
within a kilometre of their point on the map. For 65 the point itself is in it, and at
Kailahun, Yengema and Bo Waterside it is up to 450 m away. Of the 1,534 villages, 333 have
their point in it. In half of the patches there is no point of a city, town or village: 279 have
only a hamlet's, and 85 have none.

How much hangs on the numbers can be seen from others. Each row changes one of them.
`python3 pipeline/towns.py` prints this table, and the counts above:

| Built on | Within | Smallest patch, hectares | Ground, km² | Of all that is built on, in it | Patches | Cities and towns with some of it within 1 km, of 68 | Villages with their point in it, of 1,534 |
|---|---|---|---|---|---|---|---|
| **10%** | **250 m** | **20** | 669 | 63% | 726 | 68 | 333 |
| 5% | 250 m | 20 | 1,205 | 75% | 2,028 | 68 | 634 |
| 20% | 250 m | 20 | 389 | 50% | 253 | 65 | 145 |
| 30% | 250 m | 20 | 274 | 42% | 151 | 59 | 74 |
| 10% | 150 m | 20 | 576 | 61% | 567 | 68 | 286 |
| 10% | 400 m | 20 | 677 | 59% | 516 | 68 | 257 |
| 10% | 250 m | 7 | 812 | 71% | 1,859 | 68 | 548 |
| 10% | 250 m | 50 | 521 | 53% | 196 | 64 | 125 |

We drew the edge for 10%, 15% and 20% on satellite pictures of twelve towns. At 15% and 20%
streets at the edges were left outside, and at 10% most of them were in. A lower share takes in
more houses still, but at 5% the blank ground is nearly twice as large, and nine tenths of what
is added are not built on. How far round a pixel we look matters less. The smallest patch
matters as much for the villages as the share does: with 7 hectares 548 of them would be
blank, and with 50 only 125. A second map of built-up ground, ESA WorldCover of 2021, gives
nearly the same towns by the same rule: 677 km², of which 613 are in ours too.

**What it costs.** Blank ground hides what was seen there too. Of what was taken out, 4.8 km²
had been water in 5% of its clear views or more. Half of that is in the one strip of houses
that runs from Jui and Hastings past Waterloo to Newton, most of it along the creeks.

**Most villages still have a colour.** They are too small for this. 1,201 of the 1,534 are not
in it, nor are 19 in 20 of the hamlets, nor is 37% of the ground that was built on in 2019
outside Freetown. "Never seen wet" means no more there than it did in the towns.

## Validation

**It has not been checked on the ground in Sierra Leone.** What we did:

- **Against floods in Freetown.** It fails, as told above. The whole check, with its dates
  and sources, is in [docs/flood-check.md](../flood-check.md). We found 16 dated reports, of
  nine floods counted once for each place. For none of them can the record say whether there
  was water.
- **Against floods in six other towns.** It is the same there, for 16 reported floods. The one
  time that the middle of a town was in clear view, the record has 2 wet pixels of 821.
- **Against a place where water is known to come and go.** At Gbondapi, on the plain of the
  lower Waanje, the pixels that come and go were wet in 45 to 64% of the clear views from
  August to November, and in 1 or 2% from January to June. That is how such a plain should
  look.
- **By counting the single pictures ourselves,** within 3.5 km of the middle of those four
  places in Freetown. That gives the same number of clear views as Digital Earth Africa's
  yearly summaries for 88 to 97% of the pixels, but in 2022 for only 48%. We do not know
  why. We did the same for a whole tile of 96 km by 96 km in 2017, and there it was 96%.

Digital Earth Africa has [checked its own
record](https://docs.digitalearthafrica.org/en/latest/data_specs/Landsat_WOfS_specs.html)
against pictures from Sentinel-2, on places that were hard to judge. In West Africa it found
77.5% of the water there was, and 97.3% of what it called water was water. So it misses
water more often than it makes it up.

## Known failure modes

- **Floods in towns, and floods that last hours, are mostly missing.** There is cloud over
  them, and they are gone before it clears. Water between houses can also be narrower than a
  pixel. For towns there is a list of [the floods that reports name](reported-floods.md).
- **It hardly sees the rains.** In July and August there is next to no clear picture. The
  share is one of clear views, and most of those are from the dry season. A field that is
  under water for all of August, and dry when the sky clears, can read zero. [The other
  map](water-in-rains.md) counts those months, by radar, and has gaps of its own.
- **It does not say why there was water.** The tide, a rice swamp and a river over its banks
  look the same. Nearly half of the 940 km² that was water in 5 to 50% of its views, 46%, is
  within a kilometre of the sea or of water joined to it.
- **It misses swamps that are overgrown.** Around Mabole, in the belt of the inland swamps,
  no pixel within 3 km was wet in more than 1.8% of its views.
- **A percent or two is nothing.** It can be one or two pictures in which a cloud's shadow
  was taken for water.
- **The towns are those of 2019.** Houses built since then can stand on ground that still has
  a colour, and round Waterloo and inland of Tokeh whole quarters do.
- **It is not a depth, and not a forecast.** It says nothing about how deep the water was,
  or where it will be next year.
- **It mixes eleven years.** New land made in a bay, or a new dam, reads as ground that is
  wet part of the time.
- **The shore is not where the outline has it.** A strip of dark blue along a beach is the
  sea, where the outline of the country runs a little too far out.

## Citation

Salone Watch, *Where water has been seen in Sierra Leone*, from Digital Earth Africa, Water
Observations from Space, and DLR, World Settlement Footprint 2019 (both CC BY 4.0), with the
years shown on the map. There is no DOI yet: one comes with the first release. Please credit
the sources as well:

- Digital Earth Africa, Water Observations from Space, Annual Summary.
  https://www.digitalearthafrica.org
- DLR, World Settlement Footprint 2019. The paper on it: Marconcini, M., Metz-Marconcini, A.,
  Esch, T. and Gorelick, N. (2021). Understanding Current Trends in Global Urbanisation: The
  World Settlement Footprint Suite. *GI_Forum* 2021(1), 33–38.
  https://doi.org/10.1553/giscience2021_01_s33
- Landsat data courtesy of the U.S. Geological Survey.
