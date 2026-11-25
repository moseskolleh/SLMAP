# Pipeline

Runs on GitHub Actions. Never on Vercel.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r pipeline/requirements.txt
```

| Script | Does | State |
|---|---|---|
| `boundaries/fetch_admin.py` | OCHA COD-AB ADM1/2/3 from HDX | **works, stdlib only** |
| `flood/wofs.py` | Sentinel-1 water frequency | drafted, needs validation |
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
bucket. The step that pulls them down, repackages them and hands them to
`publish.py` for R2 is not built yet (ROADMAP 3.2). See `docs/hosting.md`, "The
staging hop".

For Actions, use a service account key in `GEE_SERVICE_ACCOUNT_KEY` — never
commit it. `.gitignore` covers `*-service-account.json`, `*-key.json`,
`gee-key.json` and `.env`, and the repository has GitHub secret scanning with
push protection enabled so this is enforced rather than merely documented.

## Every threshold lives in config.py

If a number appears in `docs/methods/`, it appears in `config.py` with the same
value. Divergence between the two is how a dataset quietly becomes a lie.

## Publishing

`publish.py` is the only thing that touches both sides of the contract.

```bash
python3 pipeline/publish.py --dry-run   # say what would happen
python3 pipeline/publish.py             # do it
```

It walks `pipeline/out/`, matches each file to the manifest entry it belongs to
**by filename** — `flood-frequency.pmtiles` belongs to the layer with id
`flood-frequency`; `sle-admin.pmtiles`, `sierra-leone-basemap.pmtiles` and
`stats.json` are the three non-layer artefacts — uploads each one, and writes
the URL the upload returned into the manifest. A file nobody claims is reported
as an orphan and not uploaded, because an artefact with no manifest entry is
invisible to the app and is almost always a naming mistake.

A successful upload is necessary but not sufficient for `status: "ready"`. The
three machine-checkable items from the roadmap's definition of done are
enforced here: a citation, a methods page with no `TO BE WRITTEN` left in it,
and — for anything producing a per-unit number — administrative boundaries of
the right vintage. A layer that fails any of them is uploaded and **held at
`pending`**, with the reason printed. That is the normal, correct outcome for a
layer that has not earned publication yet.

Finally it validates the whole manifest against `data/manifest.schema.json` and
refuses to write anything if it fails, then uploads `manifest.json` itself —
which is what `apps/web` fetches at runtime through `/api/manifest`. Without
that last step the app keeps serving whatever was committed at build time and
the decoupling is theatre.
