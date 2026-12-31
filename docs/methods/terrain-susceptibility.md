# Low ground (height above drainage)

**Status:** in use. It is made again when the settings on this page or the
country's outline change.

## The question

*How high is this spot above the stream, the river or the sea that its water drains to?*

Water collects where the ground is low beside a stream. This map shows that
ground. It does not know how much it rains, and it does not say where it will
flood.

## Source

| Property | Value |
|---|---|
| Ground heights | [FABDEM V1-2](https://data.bris.ac.uk/data/dataset/s5hqmjcdj8yo2ibzi9b4ew3sn), University of Bristol: the Copernicus GLO-30 model with buildings and trees taken off |
| Resolution | 30 m |
| Measured | by radar satellites, from 2010 to 2014 |
| Licence | CC BY-NC-SA 4.0: **not for commercial use**, and what is made from it carries the same licence. So this layer is left out of the map in other people's pages |

Taking the buildings off matters most in Freetown. A model with the roofs still
on reads a crowded settlement as a hill, and puts the people in it on high ground
that is not there.

The two maps this project makes for itself from other sources may be used by a
business. This one may not.

## Processing

For every cell of 30 m, the water is followed downhill to the first stream or to
the sea. The height of the cell above that point is what the map shows. The name
for this is HAND, height above the nearest drainage (Nobre and others, 2011).
`pipeline/terrain/hand.py` does it in this order:

1. **The ground** is read for the country and some 16 km around it, so that a
   stream near the border has the water that comes to it from Guinea or Liberia.
2. **Where water goes.** Each cell drains to its steepest lower neighbour. Where
   there is none, behind a bridge or in a hollow, the way out is the one over the
   lowest point (Metz and others, 2011). Nothing is filled to make a slope.
3. **Streams.** A cell that 1,000 cells drain through, about one square
   kilometre, is a stream.
4. **The height of a stream.** A stream does not climb. Where the model says it
   does for no more than 15 cells, about 450 m, that is taken for a bridge, a road
   or trees that were left in, and cut through. A longer rise is taken for ground,
   and the water stands behind it.
5. **The difference**, rounded to 0.5 m in the tiles. Ground that is lower than its stream
   counts as level with it.

Ground more than 25 m above its stream has no colour. That is not a gap in the
data. It is a quarter of the country.

That is exact when you are zoomed in. Zoomed out, a colour is the average of the
ground within 25 m of its stream, and higher ground in the same pixel is left out
of it. So hills look lower than they are, and narrow valleys can vanish, until you
zoom in.

### Parameters

| Parameter | Value | In `pipeline/config.py` |
|---|---|---|
| Cells that make a stream | **1,000** | `HAND_ACCUMULATION_THRESHOLD` |
| Longest thing across a stream that is cut through | **15 cells** | `HAND_BRIDGE_CELLS` |
| Ground has a colour up to | **25 m above its stream** | `HAND_MAX_M` |
| Step of the heights | rounded to **0.5 m** | `HAND_STEP_M` |
| Zoomed out, a pixel has a colour when ground within 25 m of its stream covers | **50% of its footprint** | `OVERVIEW_MIN_VALID_FRACTION` |

### What another choice would show

Where a stream begins is a choice, and the map depends on it more than on
anything else. Say that streams begin higher up, and more of the country is close
to one. This is the same ground with streams of five sizes, as shares of the
country:

| A stream begins at | Which is | Within 2 m | Within 5 m | Within 10 m | Within 25 m | Moves by more than 5 m |
|---|---|---|---|---|---|---|
| 100 cells | 0.095 km² | 31% | 44% | 61% | 84% | 20% |
| 300 cells | 0.28 km² | 27% | 40% | 56% | 80% | 10% |
| **1,000 cells** | 0.95 km² | **23%** | **35%** | **50%** | **76%** | – |
| 3,000 cells | 2.8 km² | 19% | 30% | 44% | 72% | 11% |
| 10,000 cells | 9.5 km² | 14% | 24% | 38% | 66% | 27% |

The last column is how much of the coloured ground would move by more than 5 m.
So "a third of Sierra Leone is within 5 m of its stream" is a sentence about the
size of stream as much as about Sierra Leone, and should not be quoted without it.

Ground that is low when only large streams count is low with every smaller size
too. The other way round it is not: of the ground within 5 m of its stream here,
nearly a third (31%) is higher than that when a stream begins at 10,000 cells.

How long a bridge may be hardly matters. With nothing cut through, with 5 cells or
with 30 instead of 15, between 0.1 and 0.6% of the coloured ground moves by more
than 5 m, and the share of the country within 5 m of its stream stays between 34
and 36%.

## Validation

**Most mapped streams are where ours are.** Ours were compared on 23 December 2026
with the rivers and streams that people have drawn in OpenStreetMap, in three
areas. The last column is what chance would give: the same lines, moved by 700 m.

| Area | Mapped streams within 60 m of one of ours | After moving them |
|---|---|---|
| Freetown and its hills | 53% | 10% |
| Around Bo | 68% | 13% |
| Around Makeni | 68% | 14% |

Many of the mapped lines are smaller than one square kilometre of water and are
not streams here by the choice above. With streams of 100 cells the shares are 73
to 76%, against 24 to 26% after moving them.

The other way round, 56% of our streams around Freetown, 30% around Makeni and 17%
around Bo have a mapped one within 90 m, about four times what chance gives. Many
streams there may not be on OpenStreetMap, so this cannot tell a stream that is not
mapped from one that is not there.

**The heights have not been checked on the ground in Sierra Leone.** Elsewhere the
makers of FABDEM found it wrong by 1.12 m on average in built-up areas and by 2.88
m in forest (Hawker and others, 2022). A later test against 65 aerial surveys of
flood-prone land in several countries ranked it first of five free models (Meadows
and others, 2024). Differences of a metre or two on this map mean nothing.

**It finds Kroo Bay.** Of the ground within 100 m of the settlement's position,
62% is less than 2 m above the creek or the sea.

## Known failure modes

- **It is not a flood map.** Low ground in a dry place does not flood, and a steep
  street with a blocked drain does. Drains, culverts, rubbish and rain are not in
  it, and in Freetown they are often the cause.
- **It is ground from more than ten years ago.** Along the shore of Freetown
  people have since made land with rubbish and stones. That land is water here, or
  lower than it is now. The pin of [Culvert](places.md) in the search box, at the head
  of Cline Bay, stands where this map still has the bay. New pits, dams and roads are
  missing too.
- **Small streams and steep banks.** A cell is 30 m wide. A gully of 5 m, or a
  cliff with houses at its foot, is one number for the whole of it. Susan's Bay is
  such a place: the cells there mix the shore with the slope behind it.
- **The pin is not the place.** The positions of
  [Susan's Bay and Lumley](places.md) in the search box lie on higher ground than the
  parts of them that flood. Look at the ground around the pin.
- **The coast is measured from the sea at its middle height.** Tides, waves and
  storms come on top.
- **Trees that were left in.** Where forest was only partly taken off the model, a
  valley floor can look higher than it is, or a stream take the wrong way round.
- **Wide flats.** In the bolilands and behind the coast the whole ground is within
  the error of the model. There the map shows "low" and nothing finer.

On the map it is called "Low ground" and never "flood risk".

## Citation

Salone Watch, *Low ground of Sierra Leone*, height above the nearest drainage,
from FABDEM V1-2 (CC BY-NC-SA 4.0). There is no DOI yet: one comes with the first
release. Please credit the source as well:

- Hawker, L., Uhe, P., Paulo, L., Sosa, J., Savage, J., Sampson, C. and Neal, J.
  (2022). A 30 m global map of elevation with forests and buildings removed.
  *Environmental Research Letters*, 17(2), 024016.
- FABDEM is produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus
  Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union
  and ESA; all rights reserved. The organisations in charge of the Copernicus
  programme by law or by delegation do not incur any liability for any use of the
  Copernicus WorldDEM-30.

The method:

- Nobre, A. D. and others (2011). Height Above the Nearest Drainage, a
  hydrologically relevant new terrain model. *Journal of Hydrology*, 404, 13-29.
- Metz, M., Mitasova, H. and Harmon, R. S. (2011). Efficient extraction of drainage
  networks from massive, radar-based elevation models with least cost path search.
  *Hydrology and Earth System Sciences*, 15, 667-678.
- Meadows, M., Jones, S. and Reinke, K. (2024). Vertical accuracy assessment of
  freely available global DEMs in flood-prone environments. *International Journal
  of Digital Earth*.
