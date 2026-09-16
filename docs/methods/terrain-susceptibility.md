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

### Parameters

| Parameter | Value | In code |
|---|---|---|
| Flow-accumulation cutoff | **1,000 cells** | `HAND_ACCUMULATION_THRESHOLD` in `pipeline/config.py` |
| Source DEM | FABDEM (Copernicus GLO-30, bare earth) | ROADMAP 4.1 |

The flow-accumulation cutoff is the number of upslope cells that must drain
through a cell before it is called a drainage channel. It is the parameter HAND
is most sensitive to: raise it and the channel network thins, every pixel's
nearest drainage moves further away, and the whole surface reads as higher
ground. 1,000 is a starting value, not a derived one.

**This layer does not ship on one number.** ROADMAP 4.2 requires a sensitivity
analysis — the same terrain processed at a range of cutoffs, published
alongside the headline — so a reader can see how much of the map is an artefact
of the choice. Until that is written, this page is not complete and the layer
stays `pending`.

The DEM resolution and the conditioning steps (pit filling, stream burning if
any) go here too, with their actual values, when the implementation exists.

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
