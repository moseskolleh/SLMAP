# SLMAP — Sierra Leone Mapping Tools

Open environmental evidence for Sierra Leone: where water has actually been
observed, which ground lies low, and how vegetation is doing — published for the
public and the press, versioned and citable for research.

**The map: <https://moseskolleh.github.io/SLMAP/>**

> **Status: pre-alpha.** The architecture is real and the documentation is
> ahead of the code, which is the right way round. Phase 0 of the roadmap is
> done — the build works, CI runs on every commit, and there are tests — and
> **four of the six data layers are on the map**: where water has been seen, in
> how many rainy seasons radar saw the ground under water, low ground, and
> vegetation health, month by month. None has been checked on the
> ground in Sierra Leone, and their methods pages say so. The flood layer is not
> built: [the first record we tried](docs/flood-check.md) does not show Freetown's
> floods, and [neither does radar](docs/radar-check.md). For the towns there are
> [the floods that news and aid reports name](docs/methods/reported-floods.md),
> as points that can be switched on over any layer, each with a link to the
> report. Under all of it is a map of the country down to its houses, the
> sixteen districts, a search over 8,000 towns and villages, a page for each
> district, and the files behind them to download. Provinces and districts
> are current, so per-district statistics are unblocked; chiefdoms are still
> pre-2017 and stay blocked. Read [`ROADMAP.md`](ROADMAP.md) before starting
> work — it lists every known defect and the order to fix them in.

**Not a hydraulic model.** This publishes *observed* water — where satellites
have actually seen it — plus terrain susceptibility and vegetation anomaly.
It does not model a design flood, and must never be described as if it does.

---

## Repository layout

| Path | What it is |
|---|---|
| [`apps/web/`](apps/web/) | Next.js 15 + MapLibre + PMTiles. Deploys to Vercel, or as a static site to GitHub Pages. |
| [`pipeline/`](pipeline/) | Python. Earth Engine + GDAL. Runs on GitHub Actions, never on Vercel. |
| [`data/manifest.json`](data/manifest.json) | The contract between the two. |
| [`data/manifest.schema.json`](data/manifest.schema.json) | The schema that contract is checked against, in CI. |
| [`docs/methods/`](docs/methods/) | Per-layer provenance. The credibility layer — treat as first-class. |
| [`docs/krio-review.md`](docs/krio-review.md) | Every Krio phrase on the site beside its English, for a Krio speaker to correct. |
| [`docs/architecture.md`](docs/architecture.md) | Why the pipeline and the app never touch each other. |
| [`docs/hosting.md`](docs/hosting.md) | The ~$10/year cost model and its traps. |
| [`ROADMAP.md`](ROADMAP.md) | Everything that needs doing, in order. |

### On the two names

`slmap` is the machine-readable name: the repository, the npm package, the R2
bucket, the citation. **Salone Watch** is the wordmark — what a reader sees in
the interface and in a byline. The split is deliberate and the rule is simple:
if a computer parses it, it is `slmap`; if a person reads it, it is Salone
Watch. ROADMAP task **0.6**.

## Why this exists

The problem in Sierra Leone is not data scarcity. Sentinel-2, CHIRPS, WorldPop
and Digital Earth Africa all cover Salone today, for free. The problem is the
last mile: using that data takes QGIS, 20GB downloads and a GIS degree, while
the people who need it have a phone and patchy 3G. And when a project ends, its
map dies with it.

So the design goal is not features. It is a map that still works, and still
updates itself, five years after the funding stops.

## Architecture in one line

The pipeline runs on GitHub Actions, writes tiles to object storage, and
publishes `manifest.json`. The web app reads `manifest.json` and nothing else.

```
GitHub Actions (free, unlimited on public repos)
   └─ Earth Engine / DE Africa  ──▶  COG + PMTiles  ──▶  Cloudflare R2 ($0 egress)
                                          │
                                     manifest.json
                                          │
                                     Next.js on Vercel  ──▶  browser
```

That decoupling is the whole design. Heavy compute never touches Vercel, and
bytes never leave through a metered egress. Adding a layer means adding a
manifest entry — no component changes. See
[`docs/architecture.md`](docs/architecture.md).

## Getting it running

Requires **Node 20+** and **Python 3.11+**.

```bash
git clone https://github.com/moseskolleh/slmap.git
cd slmap
```

### Web app

```bash
cd apps/web
cp .env.example .env.local   # every variable in it is optional
npm install
npm run basemap              # once: the background map, about 100 MB
npm run dev                  # http://localhost:3000 — works today
```

None of it needs a cloud account. `npm run basemap` cuts Sierra Leone out of the
map of the world that [Protomaps](https://protomaps.com) makes from
OpenStreetMap every day, and puts it in `public/`, where the app finds it. It
takes some ten seconds and needs Python 3.11, nothing else. Without it the map
draws the districts and the towns by itself.

```bash
npm run typecheck    # tsc --noEmit
npm run lint         # eslint, flat config
npm test             # vitest
npm run build        # prerenders every methods page
```

The same app builds as plain files for GitHub Pages, which
[`.github/workflows/pages.yml`](.github/workflows/pages.yml) publishes on every
push to `main`:

```bash
export NEXT_PUBLIC_BASE_PATH=/SLMAP
export NEXT_PUBLIC_BASEMAP_URL=/SLMAP/sierra-leone-basemap.pmtiles
npm run build:pages    # writes out/
npm run check:export   # every file there, every link leading somewhere, nothing too heavy
```

The browser tests run on that export, on a computer's screen and on a phone's:

```bash
npx playwright install --only-shell chromium   # once
npm run e2e
```

They reach nothing outside your machine, so they pass on a train. For a
background they bring a map of a kilobyte, which is why the build has to be told
that there will be one: that is the second line above.

After changing a Krio phrase, `npm run krio-sheet` writes the review sheet again.

What a static site does without is in
[`docs/hosting.md`](docs/hosting.md#github-pages).

### Pipeline

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r pipeline/requirements.txt
cp pipeline/.env.example pipeline/.env
```

Both `.env.example` files document every variable the code reads, what it is
for, and what happens when it is unset. Nothing in a real `.env` may ever be
committed.

Fetch administrative boundaries — stdlib only, so it runs before you install
anything:

```bash
python3 pipeline/boundaries/fetch_admin.py
```

It writes provinces and districts, lands chiefdoms BLOCKED with a warning
(COD-AB has 167 units at that level, not the legal 190 — see below), and exits
0. A non-zero exit is a real failure: 1 means the data could not be fetched or
read (download the bundle from HDX and re-run with `--from-file`), 2 means
validation rejected it and nothing was written.

Run the checks, and inspect the manifest without writing or uploading anything:

```bash
pip install -r pipeline/requirements-dev.txt
ruff check .
pytest
python3 pipeline/boundaries/check_vintage.py   # the boundary gate
python3 pipeline/publish.py --dry-run
```

All of the above runs in CI on every push and pull request — see
[`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## What actually works today

Verified by running it, not by reading it:

| Component | State |
|---|---|
| `npm run dev`, `typecheck`, `lint`, `test`, `build` | ✅ all pass |
| GitHub Pages | ✅ live at the address above; static export built and checked in CI, deployed from `main` — see [`docs/hosting.md`](docs/hosting.md#github-pages) |
| CI (`.github/workflows/ci.yml`) | ✅ web, pipeline and contract jobs on every push and PR |
| Tests | ✅ web: Vitest, and Playwright with axe on the exported site; pipeline: pytest. CI prints the counts |
| `.gitignore` | ✅ secrets, build output and geodata |
| Map shell: pan/zoom, layer panel, legend, language switch, links to a view | ✅ implemented |
| Admin boundaries on the map | ✅ level switcher, hover, click-through readout with p-code |
| A page for each district, with a card for shared links | ✅ where it is, its area, its neighbours, its towns |
| Downloads and sources, at `/data` | ✅ boundaries and place names, each file with its source and licence in it |
| The map in somebody else's page, at `/embed` | ✅ the code for it is under the map's panel |
| Keyboard, screen reader, contrast | ✅ no axe violations on any kind of page, light or dark — not yet tried with a real screen reader |
| Mobile layout, touch targets, reduced motion | ✅ — not yet tested on a real handset |
| Offline | ✅ after one visit: the map with districts, towns and search, every page already read, and what was looked at of the background map — [`docs/architecture.md`](docs/architecture.md#what-the-offline-story-actually-is) |
| `/api/manifest` | ✅ serves the published manifest, falls back to the committed copy |
| Place search | ✅ 8,775 places from OpenStreetMap and COD-AB, forgiving about spelling — [`docs/methods/places.md`](docs/methods/places.md) |
| `pipeline/boundaries/fetch_admin.py` | ✅ pulls OCHA COD-AB from HDX, recorded by SHA-256; refuses anything that fails validation, and any release that renumbers the units |
| `pipeline/publish.py` | ✅ uploads, and refuses to promote a layer that has not earned it |
| Background map | ✅ Sierra Leone to zoom 15, cut out of Protomaps' daily map of the world at every deployment and served with the site — [`docs/hosting.md`](docs/hosting.md#the-background-map) |
| Vegetation health | ✅ the greenness of the newest month that cloud left enough of, against the same month in earlier years since 2017, at 90 m, from Digital Earth Africa — [`docs/methods/vegetation-anomaly.md`](docs/methods/vegetation-anomaly.md) |
| Low ground | ✅ height above the nearest stream at 30 m, from FABDEM, **not for commercial use** — [`docs/methods/terrain-susceptibility.md`](docs/methods/terrain-susceptibility.md) |
| Where water has been seen | ✅ how often each spot was water in a clear picture since 2015, at 30 m, from Digital Earth Africa, with the towns left blank — [`docs/methods/water-seen.md`](docs/methods/water-seen.md) |
| Under water in the rains | ✅ in how many of the last nine rainy seasons, July to November, radar saw each spot under water, at 22 m, from Digital Earth Africa's copy of Sentinel-1, and blank wherever it saw none — [`docs/methods/water-in-rains.md`](docs/methods/water-in-rains.md) |
| `site_layers.py` | ✅ makes those four in the Pages workflow and puts them on the site, until there is a bucket — [`docs/hosting.md`](docs/hosting.md#the-data-layers) |
| Floods reported in towns | ✅ some 150 floods at some 80 places since 2005, as points on the map, [a page](https://moseskolleh.github.io/SLMAP/floods/) and a table. An AI model read them out of news and aid reports, and **no person has checked them** — [`docs/methods/reported-floods.md`](docs/methods/reported-floods.md) |
| `flood/wofs.py` | ⚠ drafted, never executed against Earth Engine; known correctness defects (3.3–3.5) fixed and the offline arithmetic tested. The radar layer is made without it |
| `exposure/zonal.py` | ⛔ `NotImplementedError` **on purpose** |
| Boundary **data** in `data/` | ✅ COD-AB provinces and districts · ⛔ chiefdoms pre-2017, blocked — ROADMAP **1.1** |
| Satellite and hybrid views | ✅ Sentinel-2 of 2025 at 10 m, from EOX, not for commercial use and so not in embeds — [`docs/hosting.md`](docs/hosting.md#the-satellite-pictures) |
| Flood and exposure layers | ⛔ `pending`: the Landsat record was checked against floods in Freetown and in six other towns and does not show them ([`docs/flood-check.md`](docs/flood-check.md)). Radar does not either ([`docs/radar-check.md`](docs/radar-check.md)). What it shows of open ground is on the map as Under water in the rains, which is not a flood map. Exposure stays blocked, because neither record shows the floods of towns (ROADMAP **3.7**) |
| Scheduled runs | ✅ the site is made again on the 8th and the 22nd of each month, with the newest vegetation that can be shown · ⚠ GitHub stops that after sixty days without a commit — ROADMAP **10.1** |

### Two blockers you must not work around

**Chiefdom boundaries are the wrong vintage.** OCHA COD-AB, now in `data/`,
has the 2017 provinces and districts — 5 and 16, Falaba, Karene and North West
included — so per-district statistics may be published. Its chiefdom level is
the 149 pre-2017 chiefdoms, not the 190 Sierra Leone has had since 2017. That
level is blocked: drawn for orientation, with a warning, and never joined to a
number. A boundary error is *quiet* — everything renders, every number
computes, and the map looks completely fine. See
[`docs/methods/admin-boundaries.md`](docs/methods/admin-boundaries.md).

**`exposure/zonal.py` raises `NotImplementedError` deliberately.** It produces
the number most likely to be quoted in a headline, and neither of the flood
records that it could count from shows the floods of towns. Wiring it up now
would put a quotable figure behind one that failed its check. Do not implement
it until a flood layer shows the known inundation in Kroo Bay, Susan's Bay,
Culvert and Lumley.

## A warning about the Krio

The Krio strings in `apps/web/src/lib/i18n.ts`, `data/manifest.json` and
`data/reported-floods.json` are **machine-drafted and unreviewed**. They are
placeholders. Get a native speaker to correct them before this goes in front of
anyone — shipping broken Krio to a Sierra Leonean audience would undercut the
entire premise of the project. They are all on one sheet for that:
[`docs/krio-review.md`](docs/krio-review.md).

## Cost

Roughly ten dollars a year, all in — and the ten dollars is the domain. The one
unmeasured item is the Earth Engine → Google Cloud Storage staging hop, which
should fit the GCS free tier but has not been billed yet (ROADMAP 3.2). Public
repo means unlimited Actions minutes, Earth Engine is free for research use, and
R2 charges nothing for egress. The same 500GB month costs $0 on R2 and about $45
on S3, which is why tiles never go near S3 and rasters never stream through a
Vercel function. See [`docs/hosting.md`](docs/hosting.md).

## Contributing

Two rules carry more weight than the rest:

1. **Every threshold lives in `pipeline/config.py`.** If a number appears in
   `docs/methods/`, it appears in `config.py` with the same value. Divergence
   between the two is how a dataset quietly becomes a lie.
2. **No layer ships without a methods page** stating its question, sources,
   every parameter, its validation, and its known failure modes. Section 5 —
   where it is wrong — is not optional and is not a liability. A layer with
   honest limits is more usable than one claiming to be perfect, because the
   reader knows which claims they can make.

## Licence

Code [MIT](LICENSE). Data CC BY 4.0, but for the low ground layer, which is
CC BY-NC-SA 4.0 because its source is. Upstream sources keep their own
terms, and OSM-derived layers are ODbL — see
[`LICENSE-DATA`](LICENSE-DATA).

Citation metadata is in [`CITATION.cff`](CITATION.cff).
