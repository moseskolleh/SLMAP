# Runbook

ROADMAP 10.7. What to do when the pipeline asks for a person, and how to hand
the project over. It is a stub: it covers the flood-frequency pipeline, the
only scheduled one, and should grow every time a real run teaches something.

**Nothing here has happened yet.** `.github/workflows/flood.yml` and
`.github/workflows/watchdog.yml` exist, but every job in them is skipped until
the repository variable `GEE_PROJECT` is set, and it is not. No export has
run and no layer's data is on R2; before the first publish the only file there
is the placeholder manifest that "First run" step 3 puts live. Every procedure
below was written from the code and its offline tests, not from experience:
correct it the first time it turns out to be wrong.

**The flood layer is held, and stays held after its first publish.**
`publish.py` uploads it and keeps it at `status: "pending"` because its
methods page still says TO BE WRITTEN (ROADMAP 3.8) and it has no citation
(3.9), and behind both is the validation nobody has done yet (3.7). The app
does not draw a pending layer. Nothing in this runbook changes that: the gate
is `publish.blocking_reasons`, and it opens only when the methods page is
written and the layer has a citation.

## Where things are

| What | Where |
|---|---|
| The daily run | `flood.yml`: `tick` decides and builds, `publish` uploads, `finalize` marks the run done and cleans up; `keepalive` and `alert` beside them |
| The weekly check | `watchdog.yml`: `watch`, `commit-fallback`, `alert` |
| What a tick decides, and why | the run's step summary; `pipeline/flood/run.py`'s docstring; `python3 pipeline/flood/run.py status` from a laptop |
| Exports waiting to be collected | `gs://$GCS_STAGING_BUCKET/flood/<run>/` (canaries under `canary/flood/<run>/`) |
| What has been published | done-markers, `gs://$GCS_STAGING_BUCKET/state/flood-frequency/<run>.json`, each naming the R2 keys it published; markers a forced export replaced are under `state/flood-frequency/superseded/` |
| What readers see | `$CDN_BASE/manifest.json` and the content-keyed files it names |
| What each run published | the `manifest-published` artifact of its flood.yml run, kept 90 days |
| What each run built | the `flood-artefacts` and `flood-handoff` artifacts, kept 7 days |
| Secrets and variables | `pipeline/README.md`, "Secrets and variables" |
| The cloud side | `docs/hosting.md`, "The staging hop" |

A run is named for what it computes, never for when it ran:
`flood-frequency_<first month>_<last month>_<params hash>`, for example
`flood-frequency_2015-01_2026-11_065e39dd78`. The hash covers every setting
that changes a pixel, so a threshold change gives a new run name, and an
export computed with the old settings is never collected. The name is the
Earth Engine task description, the staging prefix and the done-marker, so
anything about a run can be found from its name.

Every issue the pipeline opens links to the section below named after it.

## Pipeline failing: flood-frequency

A flood.yml run failed. The issue stays open, with a comment per failed run,
until a run publishes or finds the layer already published (DONE). A WAIT, a
START or a dry run proves nothing about what failed, so they close nothing.

Open the run linked from the issue. The issue's table says which job failed;
the `tick` job's step summary says what was decided and why, and the job log
ends with a `FAILED (...)` list when a step raised.

**What `tick` decided:**

| Decision | Means | Do |
|---|---|---|
| **RETRY** — the export FAILED or CANCELLED; starting attempt *n* of 3 | Earth Engine gave up on the export, and a new one has started. Red on purpose: a failure that heals itself is still reported. | Usually nothing. Read Earth Engine's message: a quota or permission error will fail again. |
| **FAIL** — attempts exhausted | `EXPORT_MAX_ATTEMPTS` (3) exports of this run failed or were cancelled. Each cost Earth Engine quota. | Fix what Earth Engine's message names (quota, IAM, a change to `wofs.py`), then dispatch with `force_export`. |
| **FAIL** — the export is stuck | An export has been pending or running for longer than `EXPORT_MAX_HOURS` (72). It is never cancelled automatically. | Look at it (`earthengine task list`, or the Tasks tab of the Code Editor). If it is still making progress, let it finish, and raise `EXPORT_MAX_HOURS` from the evidence. If it is hung, `earthengine task cancel <id>`: the next tick counts the cancel as a failed attempt and retries. |
| **FAIL** — the export succeeded but nothing is under `gs://…` | Earth Engine says it wrote the files; they are not where this run looks. | Check the `GCS_STAGING_BUCKET` variable, the service account's role on the bucket, and what is actually in the bucket. Fixed within `STAGING_LIFECYCLE_DAYS` (14), the next tick collects the export; after that the tick takes it to have been deleted by the lifecycle rule and exports again. |
| **FAIL** — unknown Earth Engine state | Earth Engine reported a state `run.py` does not know. | Look at the operation; teach `run.py` the state. |
| **FAIL** — waited *n* min (`--wait-minutes`) and still … | Only a canary waits. | See the canary section. |

**What failed while `tick` was building** (PROCESS or REPACKAGE). A failed
build deletes nothing: once the cause is fixed, the next tick builds again from
the same staged export, or the same published download, without a new
export:

- **`ExportInvalid`** — the export is complete but is not what the run asked
  for, or its numbers break a rule they must hold. The log lists every
  problem. Structure: EPSG:4326, north-up, square pixels; pixel size within 1%
  of 30 m (a 10/30 m mix-up); covering the bounding box to within a pixel; two
  float32 bands with no-data -1; band names, if present, `frequency` and
  `n_obs`. Values (`pipeline/flood/qc.py`, `CHECKS`): no NaN or infinity; -1 in
  both bands or neither; frequency in 0–1; `n_obs` a whole number, at least
  `MIN_VALID_OBSERVATIONS` and no more than two a day since `FLOOD_START`;
  frequency × `n_obs` a whole number; and, for the country export, at least
  `EXPORT_MIN_VALID_FRACTION` (25%) of pixels valid. A failure is a reason to
  look, not a check to loosen: frequency × `n_obs` failing on real data means
  frequency is not wet/n, which the methods page will claim it is. Relaxing it
  is a reviewed methods decision, written on the methods page, never a quiet
  change of tolerance.
- **`StagingError`** — something other than Earth Engine's files under the
  run's prefix (an `.aux.xml`, a manual upload), an empty or older object,
  files that do not tile one grid exactly, or a runner without the disk for
  the job. The message names the object or the numbers. Remove the stray
  object; an Earth Engine naming change needs `staging.list_staged` taught the
  new names.
- **`DomainError`, `SpecError`, `TilesInvalid`** — the manifest's legend and
  the data disagree (a value outside the layer's `domain`, never clamped), the
  layer has no palette or domain, or the tiles failed their read-back. Fix the
  manifest or the tiler; nothing was packaged.
- **`RunError`** — the message says what to do. The REPACKAGE ones (the
  published download cannot be fetched from `CDN_BASE`, or is not the file
  the done-marker recorded, or the live manifest no longer names this run's
  files because it was rolled back or replaced) end in "dispatch
  force_export", which exports the run again instead.

**Re-running a failed `publish`.** 'Re-run failed jobs' re-runs that run's
commit on the artefacts it built (kept 7 days). Do it only while no later
flood.yml run has published: the live manifest's flood-frequency `updated`
is older than the failed run, and no later run decided DONE or closed this
issue. Otherwise do nothing: the next tick rebuilds what is due from the
staged export, and a re-run would put the older run's artefacts and its
commit's manifest back live. The publish job's "Refuse to put an older run
back live" step (`run.py check-publishable`) refuses such a re-run by
itself: it fails when the run is no longer the run due, when the live
manifest was published after the run was built, or when the live manifest
cannot be read. When it fails, nothing was uploaded; do nothing.

**What `publish.py` refused, in the `tick` job's credential-free check or in
the `publish` job.** Nothing was uploaded unless the message says otherwise:

- **exit 4, ARTEFACTS REFUSED** — an artefact disagrees with the manifest
  ("tiles were rendered with …; the manifest legend says …"), a file is in the
  wrong place, or a file no entry claims. Tiles `tick` built from the same
  commit should never disagree with its manifest, so this is a bug in the
  tiler or in `publish.py`'s checks, not something to re-run past.
- **exit 5, NOT PUBLISHING** — `CDN_BASE` is the placeholder or not an
  `https://` URL, `R2_ENDPOINT` is unset, or `jsonschema` is missing. Set the
  variable (`pipeline/README.md`), then re-run the failed jobs if no later run
  has published (above); otherwise wait for the next tick.
- **exit 3** — the manifest would not validate against
  `data/manifest.schema.json`.
- **exit 1** — an upload, its read-back, or the read of the live manifest
  failed. The message says whether the new manifest went live. If it did not,
  readers are still on the previous version, intact. Re-run the failed jobs
  if no later run has published (above): what was already uploaded is
  skipped.
- **exit 6, PRUNE FAILED** — the new manifest is live and consistent, and
  `finalize` still ran and wrote the done-marker; only older versions were
  not deleted from R2. Usually the R2 token has no delete permission: give it
  Object Read & Write on the bucket. The prune is tried again at the next
  publish. Nothing needs re-running.

**`finalize` failed.** The publish happened; the done-marker or the deletes
did not. `MarkerConflict` means something else wrote or removed the marker
while this run held it: look at the bucket before anything else. "is no
longer the run due" means the month turned (or the run's settings changed)
between this run's publish and its finalize: no marker is written for a run
no tick will look at again, and the lifecycle rule removes its staged files.
Otherwise, re-run the failed job, the same day and only if no later run has
published (the handoff artifact is kept 7 days), or do nothing: a tick with
no marker finds the staged files and builds and publishes again, with the
same numbers, then finalizes. A marker written before the deletes failed is
swept by the next DONE.

**`keepalive` failed.** It could not read or enable a workflow, GitHub had
disabled one (it is enabled again now), or one is disabled by hand. A
workflow disabled by hand fails this job on every daily run: every run is
red, the healthchecks ping stops, and this issue cannot close until the
workflow is enabled again. See the watchdog section.

**The `alert` job itself failed.** It could not reach GitHub's API, so it
exits 1 to leave the run red and let GitHub's own email go out. It is the one
failure the issue cannot report.

## Canary failing: flood-frequency

A canary (dispatch with `canary` ticked) exports the Freetown box at 30 m in
256-pixel files, about 16 of them, waits up to 150 minutes for the export,
then merges, checks, packages and runs `publish.py --dry-run` on the result.
It never publishes and never writes a done-marker; `finalize` deletes what it
staged. It has its own issue, so a broken canary never hides behind a healthy
monthly run, nor closes its issue by succeeding.

Read it as above. Two failures are its own:

- **waited 150 min and still RUNNING**: Earth Engine was slow, not wrong.
  Use **Re-run failed jobs** on the same flood.yml run: a re-run keeps
  `GITHUB_RUN_ID`, the canary's nonce, so the tick finds the export still
  running, waits again and collects it, and `finalize` deletes its files. A
  new dispatch is a new canary with a new export; dispatch one only after
  cancelling the old export (`earthengine task cancel <id>`, or the Tasks tab
  of the Code Editor). Otherwise the old export runs on, and its files under
  `canary/` stay until the 14-day lifecycle rule removes them.
- **a merge or structure failure** on the canary's split export is what the
  canary exists to catch: Earth Engine named or placed split files in a way
  `staging.py` does not expect. Do not run the country export until it passes.

## Watchdog: pipeline health

The weekly watchdog found something, or one of its jobs failed. The findings
are in the issue and the run's summary:

- **a workflow had been disabled by GitHub after 60 days without activity**:
  the watchdog has enabled it again. The keepalive layers did not prevent it,
  so read "After a quiet stretch" below.
- **a workflow is disabled by hand**: never re-enabled automatically, because
  that was a decision. Enable it (`gh workflow enable <name>`). Until it is
  enabled it is reported on every run: daily, in the flood issue, for
  watchdog.yml (and the flood issue cannot close meanwhile); weekly, here,
  for flood.yml. A closed issue is opened again. To stop the pipeline for a
  while, pause it instead (below). To stop everything, delete the repository
  variable `GEE_PROJECT`.
- **flood.yml has no successful scheduled run in 3 days**: it is failing (see
  its own issue) or not running at all.
- **flood-frequency was last published *n* days ago**, more than
  `STALE_AFTER_DAYS` (45): readers are looking at stale data, whatever the
  cause — failing runs, a disabled schedule, a forgotten pause.
- **could not read the live manifest**: `CDN_BASE`, the custom domain or R2 is
  broken, and the app is falling back to the copy it was built with.
- **`commit-fallback` failed**: branch protection refused the keepalive
  commit. Allow the workflow to commit, or set the repository variable
  `KEEPALIVE_COMMIT=false` and rely on the other layers.

The watchdog also comments, weekly, on any `pipeline-failure` issue open for
more than 7 days.

## Re-run a failed month

Usually nothing. Each daily tick decides from what Earth Engine, the bucket
and the done-marker say, so a failed run is redone by the next one, and
retries of a failed export are automatic and alerted.

- A `publish` that failed for a passing reason: **Re-run failed jobs** on
  that run, within 7 days, only if no later flood.yml run has published
  since. Check that the live manifest's flood-frequency `updated` is older
  than the failed run. Otherwise do nothing: the next tick rebuilds from the
  staged export, and a re-run would put that run's older artefacts and older
  manifest back live. The publish job refuses such a re-run itself (its
  "Refuse to put an older run back live" step); if that step fails, do
  nothing. The same holds for a `finalize`: re-run it the same day, or leave
  it to the next tick.
- An export that must be redone after a fix (attempts exhausted, a bad export
  that was published): dispatch flood.yml with `force_export`. It moves the
  run's done-marker aside and starts a new export. Refused while an export of
  the run is running.
- Re-running a past month means nothing: the layer is cumulative, every month
  from January 2015 to the last complete one, so the next run supersedes it.

A change to the palette, domain, citation or gate re-renders the published
download into new tiles on the next tick (REPACKAGE), with no Earth Engine
run, but only while the published run is the run due: days 1-5 of a month,
and from the new month's publication on. From day 6 until the new month is
published, the tick decides only the new month. That can be days: WAIT lasts
up to `EXPORT_MAX_HOURS`, longer if the export fails. During that time the
live tiles keep the old stops, while the app's legend, built from
`data/palettes.json`, shows the new stops as soon as Vercel redeploys. Merge a
stop edit on days 1-5 or after the month has published. Otherwise the new
month's tiles pick it up when they publish. A change to `wofs.py` that
changes pixels must bump
`config.FLOOD_ALGORITHM_VERSION`, which renames the run and exports it again.

## Pause

Set the repository variable `FLOOD_PAUSED` to `true`
(`gh variable set FLOOD_PAUSED --body true`). The daily schedule then skips
`tick`, so only its keepalive does anything; dispatches still work. The
watchdog says the pipeline is paused, and its 45-day freshness alert still
fires, so a pause nobody lifted becomes loud. Delete the variable, or set it
to anything else, to resume.

Do not pause by disabling the workflow: that also stops the keepalive, and the
watchdog reports it every week.

## Roll back a bad publish

Manual, until manifest history exists (out of scope so far). Every published
file has a key named for its content and is never overwritten, and `publish.py`
keeps each layer's live version plus the 2 before it on R2
(`R2_KEEP_PREVIOUS`), so the previous version is still there to point at.
Rolling back is replacing `manifest.json` on R2 with one that names it.

1. Find the manifest to go back to: the `manifest-published` artifact of the
   last good run (`gh run download <run id> -n manifest-published`). The
   previous run's done-marker also lists the keys it published, under `keys`.
2. Check the keys it names still exist on R2.
3. Replace the live manifest with it, validated first and read back after,
   with the R2 keys of the data-pipeline environment in the shell
   (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `R2_ENDPOINT`, `R2_BUCKET`)
   and the flood lock installed:

   ```bash
   cd pipeline
   python3 - /path/to/manifest.json <<'PY'
   import json, sys
   import config as C, publish, r2
   body = open(sys.argv[1], "rb").read()
   errors = publish.validate(json.loads(body))
   if errors:
       sys.exit("\n".join(errors))
   r2.put_manifest(r2.client(), C.R2_BUCKET, body)
   print("manifest.json replaced and read back")
   PY
   ```

Clients that fetch `manifest.json` directly follow within 5 minutes. The app
reads it through `/api/manifest`, which caches it for an hour and may serve
the old copy for up to a day while it revalidates; an open tab keeps the copy
it loaded.

The done-marker of the bad run still says DONE, and stays. REPACKAGE refuses
while the live manifest does not name the run's files, so the next tick will
not publish it again. Until a good run is published, a manifest or methods
edit that changes how the layer is packaged (a stop, the domain, the unit,
the citation, the methods page, the gate) makes the daily tick fail with
"it was rolled back or replaced", rather than republish the bad data. The
next month's publish replaces the rolled-back manifest. To replace the bad
data sooner, fix the cause and dispatch `force_export`, which is also the way
to publish this period again.

## Rotate the Earth Engine key

The pipeline's Google identity is one service account with a JSON key, held
only in the data-pipeline environment's `GEE_SERVICE_ACCOUNT_KEY` secret.
Rotate it when a maintainer leaves, and at once if it may have leaked.

```bash
SA=<the pipeline's service account email>
gcloud iam service-accounts keys create key.json --iam-account="$SA"
gh secret set GEE_SERVICE_ACCOUNT_KEY --env data-pipeline < key.json
rm key.json
gh workflow run flood.yml -f canary=true   # proves the new key end to end
gcloud iam service-accounts keys list --iam-account="$SA"
gcloud iam service-accounts keys delete <old key id> --iam-account="$SA"
```

Delete the old key only once the canary is green. A leaked key is deleted
first and the canary run after.

## Rotate the R2 token

In Cloudflare, create an R2 API token with Object Read & Write on the one
bucket, set `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` in the data-pipeline
environment, and check that it can read the bucket from a laptop with the new
keys and `R2_ENDPOINT`, `R2_BUCKET` in the shell:

```bash
cd pipeline && python3 -c "import config as C, r2; print(r2.head(r2.client(), C.R2_BUCKET, 'manifest.json'))"
```

Then revoke the old token. Writing is proven by the next publish; if it
fails, the issue opens and the previous manifest stays live.

## After a quiet stretch

GitHub disables a scheduled workflow after 60 days without repository
activity, and does not document which calls reset that clock. The pipeline
re-enables both workflows daily and weekly and commits after 50 quiet days,
but whether those count is unproven. After the first stretch of 60 days with
no human commits:

- `gh workflow list --all`: both workflows `active`;
- the watchdog ran every Monday, and its issue is closed or explains itself;
- the healthchecks.io checks, if set, have been pinged.

If GitHub disabled them anyway, enable both by hand and write down what
happened here. After an automated re-enable GitHub may send its own
failure emails to the token's actor rather than the maintainer: commit any
edit to the `cron:` line of each workflow from the maintainer's account to
make them the recipient again.

## The runner image and the lock

`ubuntu-24.04` is pinned in flood.yml, watchdog.yml and ci.yml's pipeline-geo
job, so an image change is a dated, deliberate one. When GitHub announces its
retirement, change all of them in one pull request and let pipeline-geo test
the lock on the new image; after merging, dispatch a canary.

`pipeline/requirements-flood.txt` is a hashed lock, installed with
`--require-hashes` by the workflows and by pipeline-geo. To update a package,
change its `==` pin in `requirements-flood.in` and recompile with the command
in that file's header, on Linux under Python 3.11. Then the same: a pull
request, pipeline-geo, and a canary after merging.

## Hand over

What the next maintainer needs, beyond this repository:

- admin on the GitHub repository; the `ALERT_MENTION` repository variable set
  to their login; watching the repository, so issue notifications reach them;
- Owner on the Google Cloud project, its Earth Engine noncommercial
  registration, the staging bucket and the pipeline's service account. Rotate
  the key at handover rather than passing the old one on;
- the Cloudflare account: the R2 bucket, its custom domain, the API token
  (rotate it too), spend limits;
- the Vercel project, with `NEXT_PUBLIC_CDN_BASE`;
- the healthchecks.io checks, if any: transfer them or create new ones and
  update `HC_FLOOD_PING_URL` and `HC_WATCHDOG_PING_URL`;
- the domain at the registrar;
- this runbook, `docs/hosting.md` and `pipeline/README.md`.

## First run

The order matters. Only the placeholder manifest goes up in step 3; no
layer's data is uploaded before step 8, and even then the layer stays held
at pending.

1. **The app first.** Deploy the app from a commit that includes the manifest
   schema's `downloads` field, which landed with publish.py's content keys
   (ROADMAP 7.4). An app built before it rejects a manifest carrying
   `downloads` and falls back to its bundled copy with a banner. Never roll Vercel back past that change
   while such a manifest is live.
2. **Merge the pipeline.** flood.yml and watchdog.yml are inert: no
   `GEE_PROJECT`.
3. **The cloud side** (`docs/hosting.md`, "The staging hop"): the GCS bucket
   with its lifecycle rule, soft delete off; the service account and its
   roles; its key into the data-pipeline environment secret; the R2 bucket, a
   token scoped to it (Object Read & Write), its custom domain, which becomes
   `CDN_BASE`, and CORS that lets the app's origin make Range requests
   (ROADMAP 2.2); the environment and repository variables
   (`pipeline/README.md`).

   Then put the committed manifest live, before anything reads it: from a
   checkout whose `pipeline/out/` is empty, with the flood lock installed and
   the R2 keys, `R2_ENDPOINT`, `R2_BUCKET` and `CDN_BASE` in the environment,
   run `python3 pipeline/publish.py` (not `--dry-run`). It uploads nothing but
   `manifest.json`, with every layer pending and `flood-frequency.updated`
   null. From then on the watchdog's freshness check notes "never been
   published" instead of reporting "could not read the live manifest", and
   the app reads the live manifest without a banner. The command rewrites
   `data/manifest.json` locally; discard that change, do not commit it.

   Only then set `NEXT_PUBLIC_CDN_BASE` on Vercel to the same domain and
   redeploy, or the app never reads the live manifest.
4. **Set `FLOOD_PAUSED=true`, then `GEE_PROJECT`.** The schedule now skips
   `tick`; nothing exports until you dispatch.
5. **Dispatch a canary** (`gh workflow run flood.yml -f canary=true`). It
   should go green, with a step summary showing the 16-file export merged,
   every check passed, EECU-hours logged, and the QC line: valid fraction, the
   maximum frequency × `n_obs` residual, and the share of pixels at 0.8 or
   above (open sea left valid outside JRC's coverage shows up there). Download
   the `flood-artefacts` artifact and look at the tiles and the COG.
6. **Dispatch a normal run.** It STARTs the country export. Watch it in Earth
   Engine, or with `python3 pipeline/flood/run.py status`: the schedule is
   paused, so no tick looks at it for you.
7. **After the export SUCCEEDED, dispatch with `dry_run`.** PROCESS, then
   `publish.py --dry-run`; no finalize, no marker, nothing deleted.
8. **Dispatch a normal run.** It processes, publishes — "HELD at pending:
   flood-frequency" — and finalizes.
9. **Delete `FLOOD_PAUSED`.** The daily schedule takes over.
10. **Write down what it cost.** Runtime, peak memory, disk, artefact sizes,
    EECU-hours and the first GCS bill, in `docs/hosting.md`'s table. Then tune
    `EXPORT_MAX_HOURS`, `EXPORT_MIN_VALID_FRACTION` and `MAX_ARTEFACT_BYTES` in
    `pipeline/config.py` from the evidence.

**Acceptance**, by hand, since no test can do it:

- the canary dispatch in step 5 is green, as described there;
- a deliberately broken dispatch — for one run, a wrong `GCS_STAGING_BUCKET` —
  opens "Pipeline failing: flood-frequency" with the @mention and an email,
  and the next good run closes it;
- after step 8, the live manifest carries the content-keyed `url` and
  `downloads` with status `pending`, and the app does not draw the layer;
- the next Monday's watchdog reports both workflows active and the freshness
  check passed or skipped;
- before the layer is promoted (3.9): the canary's tiles looked at in the app
  itself — at the map's 0.75 raster opacity over the basemap, overzoomed past
  z13, with their transparent tiles — beside the legend.

## What no offline test can prove

The pipeline's tests run with the network refused and every service replaced
by a stand-in (`pipeline/tests/fakes.py`). So what each service decides for
itself is untested. Each item is covered by a check that fails loudly at run
time, by the canary, or by the first-run steps above.

- **Earth Engine:** that `fileDimensions` with `scale` splits as expected, and
  how it names split files (the canary; `staging.list_staged` refuses any
  other name); whether band descriptions survive (checked by content when
  they do not); its pixel size at 30 m in EPSG:4326 (checked to 1%); whether
  the collection mean is unweighted, so frequency × `n_obs` is a whole number
  (`qc.py`, which reports the largest residual); export duration and queueing
  (`EXPORT_MAX_HOURS`); EECU use against the noncommercial quota (logged per
  run); how long `listOperations` keeps operations, and their real field
  shapes (tested only against a recorded shape); Sentinel-1 ingestion latency
  against the 5-day `S1_INGEST_LAG_DAYS`.
- **Cloud Storage:** IAM; CRC32C and generation preconditions against a real
  bucket; the lifecycle rule; soft-delete billing; the bill.
- **R2 and the CDN:** the token's scope; R2 accepting the pinned boto3
  checksum settings; `head_object` metadata; Range requests and CORS for the
  PMTiles from the app's origin; edge caching of the immutable keys; the
  manifest's 5-minute max-age in practice.
- **GitHub:** cron delivery and dropped runs; whether re-enabling a workflow
  resets the 60-day timer; whether an API commit counts as activity;
  concurrency queueing; the environment's branch restriction; delivery of
  issue notifications and emails.
- **The browser and MapLibre:** PNG tiles at 0.75 opacity over the basemap;
  linear overzoom above z13; how pmtiles 4.x handles a transparent tile that
  is present; the legend's CSS gradient dithering by about one level per
  channel. Hence the look at canary tiles before 3.9.
- **The runner:** memory, disk and time on the full country export (step 10).
- **Validation against ground truth** (ROADMAP 3.7): human work, untouched.
