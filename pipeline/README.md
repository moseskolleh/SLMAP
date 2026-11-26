# Pipeline

Runs on GitHub Actions. Never on Vercel.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r pipeline/requirements.txt
```

| Script | Does | State |
|---|---|---|
| `boundaries/fetch_admin.py` | OCHA COD-AB ADM1/2/3 from HDX | **works, stdlib only** |
| `flood/wofs.py` | Sentinel-1 water frequency, and its export | drafted, needs validation; never run against Earth Engine |
| `flood/run.py` | the flood run: decides what today needs, and does it | built and tested offline; never run for real |
| `staging.py`, `flood/qc.py` | staged export → checked mosaic → download COG | built and tested offline |
| `rastertiles.py` | download COG → legend-exact raster PMTiles | built and tested offline |
| `gcp.py` | Google credentials for Earth Engine and the bucket | built and tested offline |
| `ops/alert.py`, `ops/watchdog.py` | issues on failure; keepalive and freshness | built and tested offline |
| `vegetation/ndvi_anomaly.py` | NDVI z-score vs seasonal baseline | drafted, build after cron proven |
| `exposure/zonal.py` | People in the flood zone | deliberately unimplemented |
| `publish.py` | uploads pipeline/out/ to R2, writes + publishes the manifest | **works** |

`exposure/zonal.py` raises `NotImplementedError` on purpose. It produces the
number most likely to be quoted in a headline, and it sits on top of a flood
layer that has not been validated yet. Wiring it now would put a quotable figure
behind an unchecked one.

## Earth Engine

Free for research and non-commercial use, which this is.

```bash
earthengine authenticate
export GEE_PROJECT=your-project-id
export GCS_STAGING_BUCKET=your-staging-bucket  # a GCS bucket in the same project
```

Earth Engine has no R2 target, so exports land in that Google Cloud Storage
bucket, and `flood/run.py` pulls them down, checks them and packages them for
`publish.py` (below). See `docs/hosting.md`, "The staging hop", for the bucket.

From a laptop, with `requirements-flood.txt` installed and credentials that
can reach both Earth Engine and the bucket:

```bash
python3 pipeline/flood/run.py status             # what today's tick would decide, and why; changes nothing
python3 pipeline/flood/wofs.py                   # start the export due today (= run.py start);
                                                 # refused while one runs, once published, or
                                                 # while its files wait to be collected
python3 pipeline/flood/run.py advance --dry-run  # decide; for PROCESS or REPACKAGE, build into
                                                 # pipeline/out/, starting, deleting and marking nothing
```

A real `advance`, `publish.py` and `finalize` are the scheduled workflow's to
run, in that order, in jobs that hold different keys.

For Actions, use a service account key in `GEE_SERVICE_ACCOUNT_KEY` — never
commit it. `gcp.py` builds credentials from it in memory and never writes it
to disk. `.gitignore` covers `*-service-account.json`, `*-key.json`,
`gee-key.json` and `.env`, and the repository has GitHub secret scanning with
push protection enabled so this is enforced rather than merely documented.

## The flood pipeline, unattended

ROADMAP 3.2, 10.1, 10.3. `.github/workflows/flood.yml` runs every day; the
layer needs work about once a month. **It has never run.** Every job skips
until the repository variable `GEE_PROJECT` is set, which waits for the cloud
setup and the first-run order in `docs/runbook.md`. The layer it publishes is
**held at `pending`**: its methods page still says TO BE WRITTEN, and it stays
held until the validation, the methods page and the citation exist (ROADMAP
3.7–3.9).

**A run is named for what it computes**:
`flood-frequency_<period>_<params hash>`, where the period runs from
`FLOOD_START` to the last month Earth Engine has had `S1_INGEST_LAG_DAYS` (5)
to ingest, and the hash covers every setting that changes a pixel. The name is the Earth Engine task description,
the staging prefix and the done-marker. A threshold merged while an export
runs therefore names a different run, and an export computed under the old
one is never collected. Source code is not hashed; a change to the Earth
Engine graph bumps `FLOOD_ALGORITHM_VERSION` by hand.

**Each day's tick decides one thing** (`run.py`'s `decide`, a pure function
tested rule by rule), from the run's Earth Engine operations, what is staged
under its prefix, and its done-marker. Nothing else is remembered between
ticks, so a dropped schedule, a crash or a re-run is a no-op or a redo:

| Decision | When | Then |
|---|---|---|
| DONE | the done-marker says it was published, packaged as the manifest now asks | sweep anything left under the prefix |
| WAIT | an export is pending or running | nothing; FAIL once it is older than `EXPORT_MAX_HOURS` |
| START | nothing yet for this run | clear the prefix, start the export |
| PROCESS | staged files, and the export succeeded or Earth Engine has forgotten it | build and check the artefacts |
| REPACKAGE | published, but the palette, domain, citation or gate has changed since | re-render the published download, without Earth Engine; refused if the live manifest no longer names the run (rolled back) |
| RETRY | the export failed or was cancelled | start another, and exit 1 anyway, so it alerts |
| FAIL | attempts exhausted, an export stuck, files missing, a state never seen | a person; `docs/runbook.md` |

So a month goes: days 1–5 DONE (last month is published), day 6 START, WAIT
for hours or days, then the first tick after the export succeeds PROCESSes,
the workflow publishes, and finalize writes the done-marker; then DONE until
next month.

**PROCESS** downloads exactly the object generations it listed, proves the
split export tiles one grid with no gap or overlap (`staging.py`), checks
every pixel's numbers (`flood/qc.py`), writes the download COG and the tiles
from it (`rastertiles.py`), reads every tile back, and only then moves both
into `pipeline/out/`. Three directories, by role:

| Directory | Holds | Who reads it |
|---|---|---|
| `pipeline/work/` (`SLMAP_WORK`) | downloads, the mosaic, half-built files | nobody after the tick; never under `out/`, because `publish.py` uploads all of `out/` |
| `pipeline/out/` | `flood-frequency.pmtiles` and `downloads/flood-frequency.tif` | `publish.py`, by name and place (below) |
| `pipeline/handoff/` | `handoff.json`: the run, the staged generations, QC, the artefacts' digests; and `SHA256SUMS` | the `publish` and `finalize` jobs |

**Jobs, and which key each holds.** The Earth Engine key and the R2 keys never
share a job:

| Job | Holds | Does |
|---|---|---|
| `tick` | the Google key | `run.py advance`, then `publish.py --dry-run --fail-on-orphans` with no credentials, then keeps `out/` and `handoff/` as workflow artifacts for 7 days |
| `publish` | the R2 keys | checks the artifacts against `SHA256SUMS`; `run.py check-publishable`, keyless, refuses a run that is no longer due or that a later publish has overtaken (a re-run of an old run); runs `publish.py`; keeps the manifest it published for 90 days |
| `finalize` | the Google key | only once the publish put the manifest live (exit 0, or 6 when only the prune after it failed): the done-marker, then the generation-matched deletes; no marker for a run no longer due |
| `keepalive` | `actions: write` | re-enables flood.yml and watchdog.yml |
| `alert` | `issues: write` | one issue per pipeline, closed only by a real recovery |

`.github/workflows/watchdog.yml` runs weekly, from a separate workflow so a
disabled flood.yml cannot silence its own alarm: both workflows' state, the
last successful scheduled run, the live layer's age against
`STALE_AFTER_DAYS` (45), and an empty keepalive commit after 50 quiet days.

**Dispatch inputs:** `canary` exports the Freetown box in 256-pixel files
(about 16, so the merge is exercised every time), waits for it, builds and
checks, and never publishes or marks anything; `force_export` starts a new
export of the run whatever it has done before, moving its done-marker aside;
`dry_run` builds and checks but starts, deletes, publishes and marks nothing.

### Secrets and variables

| Name | Kind | Set on | Read by |
|---|---|---|---|
| `GEE_SERVICE_ACCOUNT_KEY` | secret | environment `data-pipeline` | `tick`, `finalize` |
| `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | secret | environment `data-pipeline` | `publish` |
| `GCS_STAGING_BUCKET` | variable | environment `data-pipeline` | `tick`, `finalize` |
| `R2_BUCKET`, `R2_ENDPOINT` | variable | environment `data-pipeline` | `publish` |
| `GEE_PROJECT` | variable | repository | every job's `if:`; `tick`, `finalize` |
| `FLOOD_PAUSED` | variable | repository | `tick`'s `if:`; the watchdog |
| `ALERT_MENTION` | variable | repository | the `alert` jobs |
| `CDN_BASE` | variable | repository | `tick` (REPACKAGE), `publish`, the watchdog |
| `KEEPALIVE_COMMIT` | variable | repository | the watchdog's `commit-fallback` (`false` turns it off) |
| `HC_FLOOD_PING_URL`, `HC_WATCHDOG_PING_URL` | secret, optional | repository | the `alert` jobs (healthchecks.io) |

The keys live in the `data-pipeline` environment, with deployment branches
restricted to `main` and no required reviewers: only a job on `main` that
names the environment can read them, and the pipeline runs unattended, so a
reviewer would leave every tick waiting for a click. What a job's `if:` reads
must be repository-level, because `if:` is evaluated before the environment
applies. `CDN_BASE` is repository-level too: it is public, and the watchdog,
which holds no keys and enters no environment, reads it.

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
Exit 1 is a failed upload, or a live manifest that could not be read before
the switch, and the message says whether the new manifest went live. Exit 6
is a prune that failed after the new manifest went live: a failure, so the
workflow alerts, but the run is published, so its `finalize` still writes the
done-marker, and the next publish tries the prune again.

## Tests

Two tiers. The light one needs only `requirements-dev.txt`:

```bash
pip install -r pipeline/requirements-dev.txt
ruff check .
actionlint                    # the workflows; shellcheck runs over run: blocks only if it is on PATH, as on CI's runner
pytest                        # 675 passed, 8 xfailed
```

It covers every decision the pipeline makes: run naming and `decide`, the
workflows read as YAML, alerting and the watchdog, publish discovery, keys,
the manifest and prune, PMTiles headers and the palette contract. The 8
expected failures are deliberate: the 2017 chiefdom count (ROADMAP 1.1), and
the seven flood thresholds the methods page does not state yet, because its
Processing section says TO BE WRITTEN (3.8). Each becomes a hard check the
day its cause goes away.

The geo tier, `pipeline/tests/geo/`, needs GDAL, numpy and the Google client
libraries, and runs against the hashed lock the scheduled workflow installs,
as CI's pipeline-geo job does:

```bash
pip install --require-hashes -r pipeline/requirements-flood.txt
pip install pytest
SLMAP_REQUIRE_GEO=1 pytest pipeline/tests/geo    # 218 passed
```

Without those libraries the geo tier is not collected, so a laptop without
GDAL still runs the light tier and passes; with them, a plain `pytest` runs
both (893 passed, 8 xfailed). `SLMAP_REQUIRE_GEO=1` turns a missing library or
any skipped test into a failure, so the one job meant to run the tier cannot
go green by collecting nothing.

No test reaches the network: `tests/conftest.py` refuses every connection and
hides any `AWS_*` variables. Earth Engine, Cloud Storage, R2 and GitHub are
stand-ins in `tests/fakes.py`, so what those services decide for themselves —
Earth Engine's file naming, GitHub's 60-day timer, R2's handling of a Range
request — is not tested here. `docs/runbook.md`, "What no offline test can
prove", lists it, with the check or first-run step that covers each.
