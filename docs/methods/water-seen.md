# Where water has been seen

**Status:** in use, with Freetown left blank. It is not a flood map.

## The question

*In how many of the clear satellite pictures since 2015 was this ground under water?*

That is not how often it floods. The satellite passes every eight days or so, and in the
rains it mostly sees cloud. A flood that comes and goes in a night leaves nothing in the
record. So the colours say where water has stood, and **"never seen wet" does not mean that
the ground stays dry.**

The layer was first meant to be the flood map. We checked it against four places in Freetown
that are known to flood, and it does not show their floods. That check is written up in
[docs/flood-check.md](../flood-check.md). It is why the layer has this name, and why the
city is blank.

## Source

| Property | Value |
|---|---|
| Water | [Digital Earth Africa, Water Observations from Space, Annual Summary](https://docs.digitalearthafrica.org/en/latest/data_specs/Landsat_WOfS_specs.html): for each year, in how many pictures a pixel could be seen clearly, and in how many of those it was water |
| Satellites | Landsat 8 and 9, and 7 until January 2024 |
| Resolution | 30 m, one count a year |
| Years | 2015 to the last one that Digital Earth Africa has finished. The legend says which |
| Licence | CC BY 4.0 |

Whether a pixel is water in a picture is decided by Digital Earth Africa, from its colour
and its infrared. We add up and divide, and change none of it.

## Processing

`pipeline/flood/water_seen.py` does this for each pixel:

1. **Adds up** the clear views since 2015, and the views in which it was water.
2. **Divides** the second by the first. 20% means that it was water in one clear picture out
   of five. It does not mean one day out of five, because most of the clear pictures are
   from the dry season.
3. **Leaves out** Western Area Urban, which is Freetown, and pixels with fewer than 50 clear
   views. These are blank, and never zero.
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
| Size of a pixel on the map | **30 m** | `WOFS_PIXEL_M` |
| A pixel, at any zoom, has a colour when what is under it has values for | **50% of its footprint** | `OVERVIEW_MIN_VALID_FRACTION` |

### What the numbers come to

From 2015 to 2025:

| Ground | Share of the country |
|---|---|
| Has a colour | 87.6% |
| Has none, because it was not seen often enough | 12.3% |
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

**The same is likely in other towns, and there the zero is on the map.** In the 3 km by 3 km
around the middle of Bo, 92% of the ground that has a colour reads "never seen wet". In
Kenema it is 87% and in Makeni 69%, and next to none in any of the three was wet in more
than 2% of its views. Regent and Goderich, just outside the city, are on the map too. Nobody
has checked these places. To blank every town would be better, but needs a map of the
built-up ground that we have not chosen or checked.

## Validation

**It has not been checked on the ground in Sierra Leone.** What we did:

- **Against floods in Freetown.** It fails, as told above. The whole check, with its dates
  and sources, is in [docs/flood-check.md](../flood-check.md). We found 16 dated reports, of
  nine floods counted once for each place. For none of them can the record say whether there
  was water.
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

- **Floods in towns, and floods that last hours, are mostly missing.** Water between houses
  is narrower than a pixel, and gone before the sky clears.
- **It hardly sees the rains.** In July and August there is next to no clear picture. The
  share is one of clear views, and most of those are from the dry season. A field that is
  under water for all of August, and dry when the sky clears, can read zero.
- **It does not say why there was water.** The tide, a rice swamp and a river over its banks
  look the same. Nearly half of the 940 km² that was water in 5 to 50% of its views, 46%, is
  within a kilometre of the sea or of water joined to it.
- **It misses swamps that are overgrown.** Around Mabole, in the belt of the inland swamps,
  no pixel within 3 km was wet in more than 1.8% of its views.
- **A percent or two is nothing.** It can be one or two pictures in which a cloud's shadow
  was taken for water.
- **It is not a depth, and not a forecast.** It says nothing about how deep the water was,
  or where it will be next year.
- **It mixes eleven years.** New land made in a bay, or a new dam, reads as ground that is
  wet part of the time.
- **The shore is not where the outline has it.** A strip of dark blue along a beach is the
  sea, where the outline of the country runs a little too far out.

## Citation

Salone Watch, *Where water has been seen in Sierra Leone*, from Digital Earth Africa, Water
Observations from Space (CC BY 4.0), with the years shown on the map. There is no DOI yet:
one comes with the first release. Please credit the source as well:

- Digital Earth Africa, Water Observations from Space, Annual Summary.
  https://www.digitalearthafrica.org
- Landsat data courtesy of the U.S. Geological Survey.
