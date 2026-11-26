# Hosting

Target: **~$10/year**, which is the domain. Everything else has a free tier that
this project should fit inside — the Earth Engine → GCS staging hop is the one
not yet measured; see [The staging hop](#the-staging-hop).

| Layer | Service | Free tier | Notes |
|---|---|---|---|
| Code | GitHub | Unlimited public repos | **Public repo → unlimited Actions minutes.** Use an org, not a personal account. |
| Pipeline compute | GitHub Actions | Unlimited (public) | 2 vCPU / 7GB / 14GB disk, 6h per job |
| EO compute | Google Earth Engine | Free, non-commercial + research | Register the project for non-commercial use |
| Export staging | Google Cloud Storage | Small free tier, region-limited | Earth Engine cannot export to R2, so rasters stage here first. **Unverified against the ~$10/year claim** — see below |
| EO compute (alt) | DE Africa Sandbox, MS Planetary Computer | Free | Hosted JupyterLab, archives pre-mounted |
| Published datasets | Source Cooperative (Radiant Earth) | Free for open data | Geo-native, citable. Built for exactly this. |
| Operational tiles | Cloudflare R2 | 10GB storage | **$0 egress, permanently.** Then ~$1.50/100GB/mo. |
| Web app | Vercel Hobby | 100GB bandwidth | Non-commercial licence — see warning below |
| CDN / WAF / analytics | Cloudflare | Free | Web Analytics is cookieless → no consent banner |
| Database | none in v1 | — | Static JSON is the database at 190 chiefdoms |
| Database (later) | Supabase or Neon | 500MB, PostGIS | Add when users submit things |
| DOI + archive | Zenodo | Free, 50GB/record | Wire to GitHub Releases, auto-mints a DOI per release |
| Errors | Sentry | 5k events/mo | |
| Domain | Cloudflare Registrar | ~$10/yr | Sold at cost, free WHOIS privacy |

## The egress rule

The same 500GB month costs **$0 on R2** and about **$45 on S3**. Never put tiles
on S3. Never stream a raster through a Vercel function. Put a Cloudflare custom
domain in front of the R2 bucket so egress stays zero-rated.

## The staging hop

Earth Engine has no R2 target: its image exports out of Earth Engine go to
Google Cloud Storage or Drive, and direct pixel download is size-limited. So
every raster goes Earth Engine → a GCS staging bucket (`GCS_STAGING_BUCKET`) → downloaded by the
Actions job → repackaged → uploaded to R2 by `publish.py`. It is the one hop in
this design that is not zero-rated by construction: GCS bills storage and
internet egress, and its free tier applies only in certain US regions.

The intended use should fit, but that is an estimate, not a measurement. The
flood-frequency export covers the whole bounding box at 30m — about 139 million
pixels in two float32 bands, roughly 1.1 GB before GeoTIFF compression — and it
only needs to stay in the bucket until it has been published. The pipeline
that does this is built (`.github/workflows/flood.yml`, ROADMAP 3.2) but has
never run: it stays inert until the repository variable `GEE_PROJECT` is set,
after the setup below and in the order `docs/runbook.md` gives under "First
run".

What keeps the bucket small:

- **Deleted after publish.** Earth Engine writes a run's export under
  `flood/<run>/`. The `tick` job downloads exactly the object generations it
  listed, and builds and checks the artefacts from them; the `finalize` job
  deletes those generations, each delete conditional on the generation, and
  only after `publish` put the manifest live. An object a newer export has
  rewritten under the same name is kept. A failed check deletes nothing, so a
  fix to the code never costs a re-export.
- **A lifecycle rule as the backstop:** delete at 14 days of age
  (`STAGING_LIFECYCLE_DAYS` in `pipeline/config.py`), under `flood/` and
  `canary/` only. `state/` holds the done-markers, the record of what was
  published, and must never be reaped. The rule and the constant must agree:
  the pipeline takes a succeeded export that has vanished after 14 days to be
  the rule's doing, and exports again.
- **Soft delete off.** New buckets keep deleted objects for 7 days by default,
  and bill for them, so each month's export would be paid for again after
  `finalize` deleted it.
- **An Always Free region:** us-central1, us-east1 or us-west1, Standard
  storage. The free tier applies nowhere else; confirm its current terms when
  you create the bucket.
- **Uniform bucket-level access and public access prevention.** Nothing in the
  bucket is for readers; they fetch from R2.

One service account does both Google jobs: it starts the exports, Earth Engine
writes them to the bucket as that account, and the same account lists,
downloads and deletes them. It needs:

- on the project: `roles/earthengine.writer`, to start exports, and
  `roles/serviceusage.serviceUsageConsumer`, to use the project's APIs;
- on the staging bucket only: `roles/storage.objectAdmin`. No storage role on
  the project, so a leaked key reaches one bucket of temporary files.

The project must be registered for noncommercial Earth Engine use, with the
Earth Engine API enabled. The account's JSON key goes into the data-pipeline
environment secret `GEE_SERVICE_ACCOUNT_KEY` (`pipeline/README.md`), and
nowhere else; `pipeline/gcp.py` builds credentials from it in memory. Workload
Identity Federation would remove the long-lived key, and `gcp.py` already
falls through to Application Default Credentials for it, but it is not set up.

The setup, as commands. None of it has been run; check each flag against the
command's `--help` as you go:

```bash
gcloud storage buckets create "gs://$GCS_STAGING_BUCKET" --project="$GEE_PROJECT" \
  --location=us-central1 --default-storage-class=STANDARD \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://$GCS_STAGING_BUCKET" --clear-soft-delete
gcloud storage buckets update "gs://$GCS_STAGING_BUCKET" --lifecycle-file=lifecycle.json

gcloud iam service-accounts create slmap-pipeline --project="$GEE_PROJECT"
SA="slmap-pipeline@$GEE_PROJECT.iam.gserviceaccount.com"
for role in roles/earthengine.writer roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding "$GEE_PROJECT" \
    --member="serviceAccount:$SA" --role="$role"
done
gcloud storage buckets add-iam-policy-binding "gs://$GCS_STAGING_BUCKET" \
  --member="serviceAccount:$SA" --role=roles/storage.objectAdmin
```

with `lifecycle.json`:

```json
{"lifecycle": {"rule": [{"action": {"type": "Delete"},
                         "condition": {"age": 14, "matchesPrefix": ["flood/", "canary/"]}}]}}
```

Whenever `publish.py` uploads a layer it keeps that layer's live version and
the 2 before it on R2 (`R2_KEEP_PREVIOUS`), so there is always a version to
roll back to, and prunes anything older. For flood-frequency that should be a few
GB at most inside the 10 GB free tier — an estimate until the first artefact
sizes are in the table below.

### What a run costs

Every `tick` job's step summary carries the numbers: an **Earth Engine** row
with the export's EECU-hours (Earth Engine's own `batchEecuUsageSeconds`), a
**Staged** row with the bytes downloaded from the bucket, which is the egress,
and an **Artefact** row per file built. After the first real month, fill this
in from them and from the bills, then tune `EXPORT_MAX_HOURS`,
`EXPORT_MIN_VALID_FRACTION` and `MAX_ARTEFACT_BYTES` in `pipeline/config.py`
from the evidence:

| Item | Measured from | First real month |
|---|---|---|
| Earth Engine EECU-hours, country export | step summary, "Earth Engine" | not yet run |
| Export duration, start to SUCCEEDED | Earth Engine task | not yet run |
| GCS storage, GB-months | GCS billing report | not yet run |
| GCS operations, Class A and B | GCS billing report | not yet run |
| GCS egress to the runner, GB | step summary, "Staged"; billing report | not yet run |
| GCS bill, total | billing report | not yet run |
| `tick` wall time; peak memory and disk | job log; memory and disk by hand on the first run | not yet run |
| Download COG and PMTiles, bytes | step summary, "Artefact" | not yet run |
| R2 storage after publish, GB | Cloudflare dashboard | not yet run |

## Traps

- **Git LFS is 1GB free.** Never put geodata in Git. Object storage only.
- **Scheduled Actions auto-disable after 60 days of repo inactivity.** GitHub
  does not document what resets the timer, so the defence is layered
  (`pipeline/ops/watchdog.py`, ROADMAP 10.1): flood.yml and watchdog.yml
  re-enable each other daily and weekly, the watchdog alerts once the flood
  layer is 45 days stale whatever the cause, an empty commit goes in after 50
  quiet days, and an optional healthchecks.io check hears about GitHub running
  nothing at all. None of it has run yet; `docs/runbook.md` says what to check
  after the first quiet stretch.
- **Vercel Hobby is licensed non-commercial.** Once grant money is flowing you are
  in a grey area — move to Pro ($20/mo) or apply to their OSS programme. Don't
  discover this mid-grant.
- **Set a spend cap on day one.** Both Vercel and Cloudflare offer spend
  management. A viral flood story is exactly when a bill appears and exactly when
  you least want the site down.

## Credit programmes worth applying to

- **Cloudflare Project Galileo** — free enterprise protection for public-interest,
  humanitarian and journalism projects. This one plausibly qualifies.
- **Vercel OSS Program** — Pro credits for qualifying open source.
- **AWS Open Data Sponsorship** — AWS pays storage *and* egress for qualifying open
  datasets. High bar; apply once there's a track record.
- **GitHub Education** — any university affiliation unlocks Pro plus partner credits.
- **Digital Public Goods Alliance** registration — an achievable credential that
  strengthens grant applications.

Verify all tiers before committing. Pricing moves.
