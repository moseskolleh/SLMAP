# Salone Watch

> **Working name.** `salone-watch` appears in `package.json`, the repo folder and the
> wordmark in `apps/web/src/lib/i18n.ts`. Three files, one rename. Don't let the
> name block the build.

An open environmental evidence layer for Sierra Leone — flooding, vegetation and
land change, published for the public and the press, versioned and citable for
research.

**Not a hydraulic model.** This publishes *observed* flooding — where satellites
have actually seen water — plus terrain susceptibility and rainfall anomaly.
It does not model a design flood, and it must never be described as if it does.
See [`docs/methods/`](docs/methods/).

## Why this exists

The problem in Sierra Leone is not data scarcity. Sentinel-2, CHIRPS, WorldPop and
Digital Earth Africa all cover Salone today, free. The problem is the last mile:
using that data takes QGIS, 20GB downloads and a GIS degree, while the people who
need it have a phone and patchy 3G. And when a project ends, its map dies with it.

## Architecture in one line

The pipeline runs on GitHub Actions, writes tiles to object storage, and publishes
`manifest.json`. The web app reads `manifest.json` and nothing else.

```
GitHub Actions (free, unlimited on public repos)
   └─ Earth Engine / DE Africa  ──▶  COG + PMTiles  ──▶  Cloudflare R2 ($0 egress)
                                          │
                                     manifest.json
                                          │
                                     Next.js on Vercel  ──▶  browser
```

That decoupling is the whole design. Heavy compute never touches Vercel, and
bytes never leave through a metered egress. See [`docs/architecture.md`](docs/architecture.md).

## Layout

| Path | What |
|---|---|
| `apps/web/` | Next.js 15 + MapLibre + PMTiles. Deploys to Vercel. |
| `pipeline/` | Python. Earth Engine + GDAL. Runs on Actions, never on Vercel. |
| `data/manifest.json` | The contract between the two. |
| `docs/methods/` | Per-layer provenance. The credibility layer — treat as first-class. |
| `.github/workflows/` | Monthly and dekadal cron jobs. |

## Getting it running

**You need Node 20+.** It isn't installed on this machine yet:

```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
```

Then, in a new shell:

```bash
nvm install 20 && nvm use 20
```

Install and start the web app:

```bash
cd apps/web && npm install && npm run dev
```

It runs against the Protomaps public demo basemap until you publish your own,
so you get a live map of Sierra Leone on first boot with no cloud account.

Set up the pipeline (optional for a first look):

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r pipeline/requirements.txt
```

Fetch real administrative boundaries — 5 provinces, 16 districts, 190 chiefdoms:

```bash
python3 pipeline/boundaries/fetch_admin.py
```

## Cost

Roughly ten dollars a year, all in. Public repo → unlimited Actions minutes.
Earth Engine is free for research use. R2 charges nothing for egress. The only
line item is the domain. See [`docs/hosting.md`](docs/hosting.md) for the full
breakdown and the credit programmes worth applying to.

## A warning about the Krio

The Krio strings in `apps/web/src/lib/i18n.ts` and `data/manifest.json` are
**machine-drafted and unreviewed**. They are placeholders. Get a native speaker
to correct them before this goes in front of anyone — shipping broken Krio to a
Sierra Leonean audience would undercut the entire premise of the project.

## Licence

Code MIT. Data CC BY 4.0. Upstream sources keep their own terms, and the
OSM-derived layers are ODbL — see [`LICENSE-DATA`](LICENSE-DATA).
