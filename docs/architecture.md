# Architecture

## The constraint

Vercel cannot run GDAL, rasterio, or a hydraulic model. Bundle limits are ~250MB,
functions time out in seconds, there is no persistent disk. Every design decision
below follows from that, plus one more: a map app is bandwidth-heavy and
compute-light, so **Vercel serves the app and must never serve the data**.

## The contract

`data/manifest.json` is the only interface between the pipeline and the app.

- The pipeline writes it after a successful run.
- The app fetches it at build time (ISR) and revalidates hourly.
- Adding a layer means adding a manifest entry. **No app code changes.**
- `schemaVersion` bumps on breaking changes; the app refuses a version it
  doesn't recognise rather than rendering something wrong.

A layer whose `status` is `pending` renders in the panel greyed out with its
methods link live. That way the site is honest about what isn't built yet
instead of hiding it.

## Where compute happens

| Work | Where | Why |
|---|---|---|
| Sentinel/Landsat aggregation | Google Earth Engine | Petabyte archive, server-side, free for research |
| Reprojection, COG packaging | GitHub Actions | Free unlimited minutes on public repos, 6h/job |
| Vector tiling | GitHub Actions (tippecanoe) | Same |
| Zonal statistics | Actions, precomputed to JSON | Turns a query into a file read |
| Arbitrary user-drawn area | Earth Engine via a Vercel function | The one live-compute path; ~5-15s, kept behind a loading state |
| Tile serving | Cloudflare R2 + PMTiles | Range requests, no tile server, $0 egress |

## Why PMTiles

A single file on object storage, read with HTTP range requests. No tile server to
run, patch, or pay for. It also caches cleanly in a service worker, which is what
makes the offline story plausible for a user in Kenema on 3G.

Rasters that never change (terrain, historical flood frequency) get pre-rendered
to raster PMTiles. Rasters that update (vegetation anomaly) stay as COGs and are
read directly by the client.

## URL state

Every view is addressable:

```
/?place=kroo-bay&layer=flood-frequency&t=2025-08&z=14
```

This is not a nicety. It is the distribution mechanism — a journalist shares a
link to the exact place they are writing about, and `/api/og` renders a map card
for the unfurl. Shares are also the impact evidence a funder will ask for, so
instrument them from day one.

## What to build in what order

1. Basemap + admin boundaries + search. Proves the shell.
2. Flood frequency from DE Africa WOfS. The headline layer, and mostly precomputed upstream.
3. Before/after slider. The single most journalist-usable feature here.
4. Population exposure. Turns a pretty map into a number someone can quote.
5. Vegetation anomaly. Needs the dekadal cron, so it comes after the cron is proven.

Resist adding layers six through fourteen. Four layers that are trustworthy and
documented beat fourteen that nobody can source.
