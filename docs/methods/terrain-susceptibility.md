# Terrain susceptibility (HAND)

**Status:** pending

## The question

*Is this spot low relative to the nearest place water drains to?*

## Source

**FABDEM** — Copernicus GLO-30 with buildings and trees removed. The bare-earth
correction matters enormously in Freetown, where an uncorrected DEM reads dense
roofscape as terrain and puts settlements on phantom high ground.

## Processing

Height Above Nearest Drainage. Derive a flow-accumulation network, threshold it
to a drainage channel network, then compute each pixel's elevation above the
channel it drains into. Low HAND means it fills first.

Every threshold — the flow-accumulation cutoff especially — must be recorded here
with its actual value, because HAND output is sensitive to it.

## Why this and not a flood model

A hydraulic model needs channel bathymetry, roughness, structures and a design
hydrograph. None of that exists at national scale for Sierra Leone, and inventing
it would produce a confident-looking map with no basis. HAND is a **terrain
susceptibility proxy**, defensible precisely because it claims less.

Label it in the interface as "low ground", never as "flood risk".

## Known failure modes

- Ignores drainage infrastructure, culverts and blockage — which is often the
  actual cause of urban flooding in Freetown.
- Ignores rainfall entirely. Low ground in a dry district is not at risk.
- Coastal and tidal flooding are a different mechanism; HAND says nothing useful there.

## Citation

Pending first release.
