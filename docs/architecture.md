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
- `generated` is the time of the run that wrote it. A browser can hold the
  manifest of an earlier visit, and the app keeps the newer of two.
- On GitHub Pages there is no server to revalidate anything: the manifest is
  fetched once, when the site is built, and new data needs a rebuild. See
  [`hosting.md`](hosting.md#github-pages).

A layer whose `status` is `pending` is in the panel as words, marked "Not built
yet", with its methods link live. That way the site is honest about what isn't
built yet instead of hiding it.

## Where compute happens

| Work | Where | Why |
|---|---|---|
| Sentinel/Landsat aggregation | Google Earth Engine | Petabyte archive, server-side, free for research |
| Reprojection, COG packaging | GitHub Actions | Free unlimited minutes on public repos, 6h/job |
| Vector tiling | GitHub Actions (tippecanoe) | Same |
| Data layers | GitHub Actions, when their source or their settings have changed | Six minutes or more for the vegetation, seven for the water record, eight for low ground and for the radar. What the radar's is made from is counted before that: about an hour the first time, and some minutes each December. Their sources are open files, read without an account |
| Background map | GitHub Actions, at every deployment | A hundred of the 140,000 MB of Protomaps' map of the world, read by range request. Drawing it ourselves would give the same tiles |
| Zonal statistics | Actions, precomputed to JSON | Turns a query into a file read |
| Arbitrary user-drawn area | Earth Engine via a Vercel function | The one live-compute path; ~5-15s, kept behind a loading state |
| Tile serving | Cloudflare R2 + PMTiles | Range requests, no tile server, $0 egress |

## Why PMTiles

A single file on object storage, read with HTTP range requests. No tile server to
run, patch, or pay for.

### What the offline story actually is

This section used to claim PMTiles "caches cleanly in a service worker, which is
what makes the offline story plausible for a user in Kenema on 3G." There was no
service worker, and the claim was wrong in a way worth spelling out, because it
is the sort of thing that gets repeated in a grant application.

A PMTiles read is an HTTP Range request, and the response is `206 Partial
Content`. **The Cache API refuses to store a 206** — `Cache.put` rejects it
outright. Tiles do not cache cleanly in a service worker; they need a byte-range
key and a reconstructed 200, which is possible but is not what "cleanly" means.

So there are two halves. `apps/web/public/sw.js` keeps what is fetched whole:

| What | Strategy |
|---|---|
| The map screen, with its scripts, styles, district outlines and places | fetched and kept on the first visit, whatever page that is; and that page too |
| Scripts and styles | from the device: their names change when they do |
| `/api/manifest` | the network, then the copy from last time: it says which month the layers show |
| Outlines, places | from the device at once, and refreshed behind |
| Pages | the network, then the copy from last time, then `/offline` |
| Downloads | not touched: whoever takes a file away wants today's |
| Any other site, any range request, anything but a GET | passed straight through |

For the pages to pass through the worker, links have to ask for pages. Next's own
links do not: they fetch what is new on one, a file that is no use by itself. When
that request was lost, Next 15 even sent the reader to the file, which is code. So
a link here is a plain one (`src/components/Link.tsx`), and the browser follows
it. Timed on a slow line and a slow phone that is also quicker, by a quarter, for 3
to 9 KB more a page.

The page itself keeps the background map, in `apps/web/src/lib/tiles.ts`. It has
the bytes in hand, on a first visit too, when there is no worker yet. Each part
is stored as an answer of its own, under its byte range, with the ETag of the
file it came from:

- A part that is kept is not asked for again. Only the start of the file is, on
  every visit and behind the kept one, to see whether the ETag is still the same.
  When it is not, all that was kept goes: a part is of no use with the index of
  another file.
- Five hundred parts stay, about ten megabytes, and make room in the order in
  which they were last used.
- The two tiles that show the whole country are read on the first visit,
  whatever was opened, unless the reader has asked to save data. Where a closer
  tile was never seen, the map draws from those.

So after one visit the map opens with no connection at all: districts, towns,
search, every page already read, and the background as far as it was looked at.
The satellite pictures are not kept, beyond what the browser does by itself:
their service asks not to be read in bulk, and offline the map is the better
one to have. None of this is done for a map in somebody else's page, or for data
layers yet. A layer's file keeps its name when its month changes, and the legend
has the month from the manifest. So tiles that were kept would have to be kept with
their month, or an old one could pass for a new one. Nor is it decided how much of
a reader's ten megabytes a layer may take from the map itself.

## How a data layer is made

In two halves, which know nothing of each other.

1. **The numbers.** Each layer has a module, such as `vegetation/anomaly.py` or
   `terrain/hand.py`, that knows the subject. Its `plan()` says what the layer
   would be made from today, its `settings()` what part of that is decided here
   and not by the source, and its `build()` makes one GeoTIFF: a number for each
   pixel, and a no-data value where there is none. `pipeline/fields.py` is what
   they agree on.
2. **The picture.** `rastertiles.py` paints that file in the colours of the
   legend, cuts it into PMTiles and works a sample of the pixels out again to see
   that they match. The palette and the ends of the legend go into the file, and
   `publish.py` refuses tiles that were painted for another legend.

Every raster layer is raster PMTiles, those that change every month too. An
earlier version of this page wanted those as COGs, read and coloured by the
reader's browser. That would be a second way to draw, with its own code to
download, to save drawing 34 MB again once a month, which takes a minute.

`site_layers.py` does this in the Pages workflow, until there is a bucket: see
[`hosting.md`](hosting.md#the-data-layers).

## URL state

Every view is addressable:

```
/?unit=SL0206
/?place=kroo-bay&bg=hybrid&lang=kri
/?adm=adm1&lng=-12.21&lat=8.37&z=9
```

This is not a nicety. It is the distribution mechanism — a journalist shares a
link to the exact place they are writing about. A link carries a position only
when the reader has moved the map; otherwise the place or the district is
framed for whatever screen opens it. `apps/web/src/lib/url-state.ts` has the
parameters. A time (`&t=2025-08`) is to come with the before/after slider.

Every page has a card for the unfurl, with the country drawn on it, made when
the site is built: `/og/home.png` and one for each district. Those are files, so
GitHub Pages can serve them. On a server, `/api/og?place=kroo-bay` draws one for
any place.

Shares are also the impact evidence a funder will ask for, so instrument them
from day one.

## What to build in what order

1. Basemap + admin boundaries + search. Proves the shell.
2. Flood frequency from DE Africa WOfS. The headline layer, and mostly precomputed upstream.
   It turned out not to show floods in towns, and is on the map as "Where water has been
   seen" ([`flood-check.md`](flood-check.md)). Radar does not show them either. What it shows of
   open ground is on the map as "Under water in the rains" ([`radar-check.md`](radar-check.md)).
3. Before/after slider. The single most journalist-usable feature here.
4. Population exposure. Turns a pretty map into a number someone can quote.
5. Vegetation anomaly. Built before its turn: Digital Earth Africa has the greenness of every month.

Resist adding layers seven through fourteen. Four layers that are trustworthy and
documented beat fourteen that nobody can source.
