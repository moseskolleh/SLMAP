# Pipeline

Runs on GitHub Actions. Never on Vercel.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r pipeline/requirements.txt
```

| Script | Does | State |
|---|---|---|
| `boundaries/fetch_admin.py` | OCHA COD-AB ADM1/2/3 from HDX | **works, stdlib only** |
| `flood/water_seen.py` | how often each spot was water in a clear picture, from Digital Earth Africa | **works**, needs numpy and rasterio. It is not the flood layer: see [`docs/flood-check.md`](../docs/flood-check.md) |
| `flood/check_places.py` | what that record shows at four places in Freetown that are known to flood, and after floods in six other towns | **works**, needs matplotlib too |
| `flood/check_radar.py` | what radar shows at those places and on four river plains, by the rule of `wofs.py` on Digital Earth Africa's pictures: see [`docs/radar-check.md`](../docs/radar-check.md) | **works**, needs matplotlib too |
| `flood/rainy_seasons.py` | on how many evenings of each rainy season the radar saw water. It keeps its counts on the site | **works**, needs numpy and rasterio, 7 GB of memory, and reads 8 to 9 GB for a season |
| `flood/water_in_rains.py` | in how many of the last nine rainy seasons the ground was under water, from those counts. It is not the flood layer either | **works**, needs numpy and rasterio, and 8 GB of memory |
| `towns.py` | where the towns and larger villages are, from DLR's World Settlement Footprint. Both maps of water are left blank there | **works**, needs numpy and rasterio |
| `landcover.py` | which ground is built-up or bare, from ESA WorldCover. To the radar it can look like water | **works**, needs numpy and rasterio |
| `flood/wofs.py` | Sentinel-1 water frequency | drafted, never run. Its rule has been checked, and is in `flood/radar.py` for Digital Earth Africa's pictures |
| `vegetation/anomaly.py` | is it greener or browner than in the same month of recent years, from Digital Earth Africa | **works**, needs numpy and rasterio |
| `terrain/hand.py` | low ground: height above the nearest stream, from FABDEM | **works**, needs numba as well, and 5 GB of memory |
| `site_layers.py` | makes the four layers and puts them on the site, in the Pages workflow | **works** |
| `rastertiles.py` | a layer's numbers to tiles in the colours of its legend | **works** |
| `exposure/zonal.py` | People in the flood zone | deliberately unimplemented |
| `places/build_gazetteer.py` | the places the search box knows, from OpenStreetMap and COD-AB | **works, stdlib only** |
| `basemap/cut_basemap.py` | the background map, cut out of Protomaps' daily map of the world | **works, stdlib only** |
| `publish.py` | uploads pipeline/out/ to R2, writes + publishes the manifest | **works** |

`exposure/zonal.py` raises `NotImplementedError` on purpose. It produces the
number most likely to be quoted in a headline, and neither of the flood records
that it could count from shows the floods of towns. Wiring it now would put a
quotable figure behind one that failed its check.

## Earth Engine

Free for research and non-commercial use, which this is.

```bash
earthengine authenticate
export GEE_PROJECT=your-project-id
export GCS_STAGING_BUCKET=your-staging-bucket  # a GCS bucket in the same project
```

Earth Engine has no R2 target, so exports land in that Google Cloud Storage
bucket. The step that pulls them down, repackages them and hands them to
`publish.py` for R2 is not built yet (ROADMAP 3.2). See `docs/hosting.md`, "The
staging hop".

For Actions, use a service account key in `GEE_SERVICE_ACCOUNT_KEY` — never
commit it. `.gitignore` covers `*-service-account.json`, `*-key.json`,
`gee-key.json` and `.env`, and the repository has GitHub secret scanning with
push protection enabled so this is enforced rather than merely documented.

## The layers that need no account

```bash
pip install --require-hashes -r pipeline/requirements-flood.txt   # Python 3.11, Linux
python pipeline/flood/rainy_seasons.py --site https://moseskolleh.github.io/SLMAP
python pipeline/site_layers.py --site https://moseskolleh.github.io/SLMAP
```

This is what the Pages workflow runs. The first of the two is for Under water in the rains
only. It takes along the counts that the site has, and counts what is missing, into
`apps/web/public/seasons/`. A second run goes on from what is there. Without it that layer is
copied from the site, and is not made again. The workflow does the two things in two steps: with
`--keep` it only takes along, and without `--site` it only counts.

The second asks what each layer would be made from
today, takes the site's own copy when that has not changed, and otherwise makes
the layer: `--only vegetation-anomaly` for one of them, `--rebuild` to make it in
any case, `--keep` to make nothing and take what the site has. The tiles go to
`apps/web/public/layers/`, and it marks the layers as ready in
`data/manifest.json`, with the time of the run. **Do not commit that**: in the
repository a layer is `pending`, because the repository does not hold it.

To add a layer, write a module with a `plan()` and a `settings()` (see
`fields.py`), and give it a line in `LAYERS`. `deafrica.py` reads anything that
Digital Earth Africa publishes, for the country, without an account.

## Every threshold lives in config.py

If a number appears in `docs/methods/`, it appears in `config.py` with the same
value. Divergence between the two is how a dataset quietly becomes a lie.

## Publishing

`publish.py` is the only thing that touches both sides of the contract.

```bash
python3 pipeline/publish.py --dry-run   # say what would happen
python3 pipeline/publish.py             # do it
```

It walks `pipeline/out/` and matches each file to the manifest entry it belongs
to **by name and place**:

| In `pipeline/out/` | Is | Goes into the manifest as |
|---|---|---|
| `<id>.pmtiles` | a layer's tiles | the layer's `url` |
| `downloads/<id>.tif` | a layer's download, a COG (ROADMAP 7.4) | the layer's `downloads` |
| `sle-admin.*`, `sierra-leone-basemap.*`, `stats.*` | the three artefacts that are not layers | `admin`, `basemap`, `stats` |

A file named for a layer anywhere else — a top-level `flood-frequency.tif`,
`sub/flood-frequency.pmtiles` — is refused: it was meant for that layer and
would otherwise silently not ship. So are two files for one entry. A file
nobody claims is reported as an orphan and not uploaded, because an artefact
with no manifest entry is invisible to the app and is almost always a naming
mistake; `--fail-on-orphans` makes it an error.

Before anything is uploaded — and in a dry run, which needs no credentials —
every artefact is checked. Every `.pmtiles` must be a PMTiles v3 archive. A
raster layer's tiles must be PNG, and the `slmap` block the tiler writes into
their metadata must carry exactly the palette, domain and unit the manifest
gives the layer, which are what the legend draws: edit the domain or a colour
stop and the tiles must be rendered again before they can ship. The app
draws the legend of the first entry with a layer's id, whichever entry the
tiles were checked against, so a manifest listing one id twice is refused. A
download must be published with its layer's tiles, and its own tags must name
the layer, carry the data licence and the same source digest as the tiles, so
the file a reader downloads holds the numbers the map draws. It must also pass
rio-cogeo's strict COG validation, since the manifest calls it a COG and
readers fetch it by Range request. Reading the tags needs rasterio and
rio-cogeo, which are imported only when a download is present.

Each artefact is uploaded to a key named for its content —
`flood-frequency.<first 16 hex of its sha256>.pmtiles` — and never
overwritten. PMTiles and COGs are read with HTTP Range requests, so bytes
changing under a key a reader is part-way through would draw a map that is
neither version; under content keys, the manifest switches every reader to the
new files in one write, and the previous version stays on R2 to roll back to.
A key that already holds the same bytes is skipped, so a re-run uploads
nothing new; one holding different bytes stops the run. Every upload is read
back (size and sha256) before `manifest.json` moves. Afterwards each published
layer's older versions are pruned to the live one plus `R2_KEEP_PREVIOUS`
(`--no-prune` keeps them all). The version the replaced manifest named is
always the first of those kept, whatever its age: readers go on using it long
after the switch, and after a rollback, or a run whose artefacts went up but
whose manifest did not, newer keys on R2 are not the ones readers are on.

A successful upload is necessary but not sufficient for `status: "ready"`. The
three machine-checkable items from the roadmap's definition of done are
enforced here: a citation, a methods page with no `TO BE WRITTEN` left in it,
and — for anything producing a per-unit number — administrative boundaries of
the right vintage. A layer that fails any of them is uploaded and **held at
`pending`**, with the reason printed. That is the normal, correct outcome for a
layer that has not earned publication yet.

The whole manifest is validated against `data/manifest.schema.json` before
anything is uploaded, and nothing goes up if it fails. `manifest.json` itself
goes last — it is what `apps/web` fetches at runtime through `/api/manifest` —
and is read back; `data/manifest.json` is then written with the same bytes.
R2 serves it with `max-age=300`, but that bounds only clients that fetch it
directly: `/api/manifest` caches it for an hour (`revalidate = 3600`,
`s-maxage=3600`) with `stale-while-revalidate=86400`, and an open tab keeps the
manifest it loaded. Without that upload the app keeps serving
whatever was committed at build time and the decoupling is theatre.

A real run refuses to start (exit 5) while `CDN_BASE` is the placeholder or
anything but an absolute `https://` URL (a variable set but empty included),
`R2_ENDPOINT` is unset, or `jsonschema` is missing. Exit 4 is a refused
artefact, 3 a manifest that would not validate — all three before any upload.
Exit 1 is a failed upload or prune, or a live manifest that could not be read
before the switch, and the message says whether the new manifest went live.
