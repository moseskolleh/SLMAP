# Population exposure

**Status:** pending

## The question

*How many people live where water has been seen more than one year in five?*

## Source

- **WorldPop** constrained gridded population, 100m.
- Flood frequency, from this project (see `flood-frequency.md`).
- **OCHA COD-AB** (see `admin-boundaries.md`) — 5 provinces and 16 districts,
  current. Its chiefdom level is pre-2017 and blocked, so exposure is
  published per district (`adminLevel: adm2`), never per chiefdom, until a
  source with all 190 chiefdoms exists.

## Processing

Resample flood frequency to the population grid, threshold at >20% of
observations, and sum population within each admin unit. Publish as a flat JSON
keyed by admin code.

## Known failure modes

- **Compounding error.** This layer inherits every weakness of the flood layer
  and adds WorldPop's own. Under-detection of urban flooding propagates directly
  into an under-count of exposed people, in the settlements where the count
  matters most.
- **Population currency.** WorldPop is modelled, not counted, and Freetown's
  informal settlements grow faster than any model's inputs.
- **The threshold is a choice.** 20% is defensible, not derived. Publish the
  sensitivity — how the headline number moves at 10% and 30% — or a reader
  cannot tell how much weight the number carries.
- **A number that will be quoted.** This is the layer most likely to end up in a
  headline. Round it honestly, publish the interval, and never present a single
  figure without its uncertainty.

## Citation

Pending first release.
