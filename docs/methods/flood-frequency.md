# Flood frequency

**Status:** pending

## The question

*How often has a flood actually been seen on this spot?*

Not "will it flood" — how often satellites have observed one here since 2015.
That distinction is the whole integrity of this layer.

**There is no answer yet.** The water record that was to be it, Digital Earth Africa's
Water Observations from Space, was [checked in December 2026](../flood-check.md) and does
not show the floods of Kroo Bay, Susan's Bay, Culvert and Lumley. What it does show is on
the map under another name, [Where water has been seen](water-seen.md). This page is for
what comes after it. Radar was [checked too](../radar-check.md), on 24 December 2026, and does
not show the floods of towns either. What it shows of open ground is on the map under
another name as well, [Under water in the rains](water-in-rains.md). We know of no
satellite record yet that shows how often a town floods. [The floods that news and aid
reports name](reported-floods.md) are on the map as points. They say that a place has flooded,
and not how often.

## Source

This is what the layer was to be made from, before the check.

**Sentinel-1 GRD** SAR, which sees through the July–August cloud deck that blinds
optical sensors over Freetown. This matters more here than in most places —
Freetown receives roughly 3,000mm/year and the peak flood months are precisely the
months in which Landsat and Sentinel-2 cannot see the ground.

| Property | Value |
|---|---|
| Resolution | 10m (S1) |
| Period | 2015 – present |
| Licence | Copernicus open |

## Processing

TO BE WRITTEN. `pipeline/flood/wofs.py` has the steps, and has never been run against
Earth Engine. The page must record: the water/non-water threshold, the
terrain-shadow and permanent-water masks, the edges of the swath that are cut off,
and the minimum number of valid observations below which a pixel is returned as
no-data rather than as a low frequency. That last one matters — a pixel observed twice
is not evidence of anything, and rendering it as "0% flooded" is a lie of omission.

## Validation

**Checked in December 2026, before anything was published.** The rule of
`pipeline/flood/wofs.py` was run on Digital Earth Africa's copy of the pictures, from 2018 to
2026. [docs/radar-check.md](../radar-check.md) has every flood with its source, and the numbers.

- **Towns: it does not show their floods.** At the first pass after each of 14 floods in
  Freetown the rule had no water at any of the places that the reports name and that we could
  put on a map, and after 16 floods in six other towns none in the middle of any. Two of the
  passes over Freetown were on the evening of the same day.
- **Wide open river plains: it does, but not where rice stands in the water.** On the lower
  Scarcies land under water in September 2024 came to 41 km², where 7 km² is usual, nearly all of
  it along the Little Scarcies. On the lower Sewa and Waanje the four years with a flood that we
  looked for are among the five wettest of nine.
- **Narrower valleys: it depends on the trees.** At Taiama it shows some of the flood of
  September 2024. At Daru, where trees cover most of the low land, next to nothing.
- **The whole country: only as a month.** September 2024 stands out as the wettest. But the
  radar does not tell the chiefdoms that the disaster agency named then from the others.
- **A share of all passes makes little of a rare flood.** That is what this layer was planned
  to show. Half of the ground that was under water on the Scarcies on 10 September 2024 would
  read 7% or less. On the lower Sewa and Waanje it is 8 to 38% or less, because part of that
  plain is under water in every rainy season. Counted by years, as on [Under water in the
  rains](water-in-rains.md), 77% of that ground on the Scarcies has a colour.

Not checked: the floods of 2015 and 2017, which are from before those pictures, and how much
of a flood the radar misses.

**This is also the publishable contribution.** Validating global flood products
against local ground truth in a high-rainfall West African coastal city is a real
and unfilled gap. Freetown is badly under-studied for a city of its rainfall and
its exposure.

## Known failure modes

- **Dense urban.** SAR backscatter in built-up areas is unreliable; flooded streets
  between buildings are routinely missed. Under-detection in exactly the
  informal settlements that matter most is the central weakness of this layer. The
  [check](../radar-check.md) bears it out.
- **Under canopy.** Water beneath forest is invisible to the radar.
- **Radar shadow and layover** on the Freetown Peninsula's steep slopes. Active
  layover and shadow are masked per pass, from each pass's viewing geometry, and
  backscatter is corrected for slope before the water threshold. *Passive*
  layover and shadow are not detected: ground just in front of a steep slope
  facing the sensor shares its slant range with the slope and takes its bright
  return, hiding water there, and gentle ground behind a ridge that blocks the
  beam is shadowed. Slopes that face away from the sensor are observed at
  grazing angles, where the correction amplifies noise.
- **Flash floods.** The satellite passes every 12 days as a rule. Water that arrives and
  drains between passes is never seen. Absence of observation is not absence of
  flooding, and the interface must say so where a user can see it.
- **Wet rice.** Inland valley swamps and the bolilands are *supposed* to hold
  water seasonally. Flooded farmland is not a hazard signal, and this layer
  cannot tell the difference on its own. Where the rice stands above the water it
  hides it: round Mambolo the rule finds next to nothing on ground that was water in 5 to
  20% of Landsat's clear views.
- **Smooth dry ground.** From February to April the rule takes some of it for water, as
  round Torma Bum.

## Citation

Pending first release.
