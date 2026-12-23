# Flood frequency

**Status:** pending

## The question

*How often has water actually been seen sitting on this spot?*

Not "will it flood" — how often satellites have observed water here since 2015.
That distinction is the whole integrity of this layer.

## Source

Primary: **Digital Earth Africa — Water Observations from Space (WOfS)**.
Continental, Landsat-derived, per-pixel water observation frequency, already
computed and validated by an institution you can cite. Starting here rather than
processing Sentinel-1 from scratch saves months and buys credibility.

Supplement for the rainy season: **Sentinel-1 GRD** SAR, which sees through the
July–August cloud deck that blinds optical sensors over Freetown. This matters
more here than in most places — Freetown receives roughly 3,000mm/year and the
peak flood months are precisely the months Sentinel-2 cannot see the ground.

| Property | Value |
|---|---|
| Resolution | 30m (WOfS) / 10m (S1) |
| Period | 2015 – present |
| Licence | CC BY 4.0 / Copernicus open |

## Processing

TO BE WRITTEN if the layer goes on the map. `pipeline/flood/frequency.py` makes one from
Digital Earth Africa's yearly counts, and nothing publishes it. As it stands:

- a pixel with fewer than 50 clear views (`WOFS_MIN_CLEAR_VIEWS`) has no value;
- one that was water in 50% of its clear views or more (`WOFS_PERMANENT_WATER`) is a river,
  a lake or the estuary, and has none either;
- a drawn pixel is 30 m (`WOFS_PIXEL_M`) and the mean of up to four of the source's, and
  its number is a percentage, while `wofs.py` writes a fraction.

The page must record: the water/non-water threshold, the
terrain-shadow and permanent-water masks, the cloud-and-shadow screening, and the
minimum clear-observation count below which a pixel is returned as no-data
rather than as a low frequency. That last one matters — a pixel observed twice
is not evidence of anything, and rendering it as "0% flooded" is a lie of omission.

## Validation

TO BE WRITTEN, from [the check of December 2026](../flood-check.md). It found that the
record of Digital Earth Africa does not show the floods of these four places.

The honest bar: compare against known August inundation in Kroo
Bay, Susan's Bay, Culvert and Lumley, plus whatever NDMA holds on the 2017 and
subsequent events. Report agreement and disagreement.

**This is also the publishable contribution.** Validating global flood products
against local ground truth in a high-rainfall West African coastal city is a real
and unfilled gap. Freetown is badly under-studied for a city of its rainfall and
its exposure.

## Known failure modes

- **Dense urban.** SAR backscatter in built-up areas is unreliable; flooded streets
  between buildings are routinely missed. Under-detection in exactly the
  informal settlements that matter most is the central weakness of this layer.
- **Under canopy.** Water beneath forest is invisible to both sensors.
- **Radar shadow and layover** on the Freetown Peninsula's steep slopes. Active
  layover and shadow are masked per pass, from each pass's viewing geometry, and
  backscatter is corrected for slope before the water threshold. *Passive*
  layover and shadow are not detected: ground just in front of a steep slope
  facing the sensor shares its slant range with the slope and takes its bright
  return, hiding water there, and gentle ground behind a ridge that blocks the
  beam is shadowed. Slopes that face away from the sensor are observed at
  grazing angles, where the correction amplifies noise.
- **Flash floods.** A satellite passes every few days. Water that arrives and
  drains between passes is never seen. Absence of observation is not absence of
  flooding, and the interface must say so where a user can see it.
- **Wet rice.** Inland valley swamps and the bolilands are *supposed* to hold
  water seasonally. Flooded farmland is not a hazard signal, and this layer
  cannot tell the difference on its own.

## Citation

Pending first release.
