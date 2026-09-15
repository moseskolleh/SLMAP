# Pipeline

Runs on GitHub Actions. Never on Vercel.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r pipeline/requirements.txt
```

| Script | Does | State |
|---|---|---|
| `boundaries/fetch_admin.py` | geoBoundaries ADM1/2/3 | **works, stdlib only** |
| `flood/wofs.py` | Sentinel-1 water frequency | drafted, needs validation |
| `vegetation/ndvi_anomaly.py` | NDVI z-score vs seasonal baseline | drafted, build after cron proven |
| `exposure/zonal.py` | People in the flood zone | deliberately unimplemented |
| `publish.py` | manifest + upload to R2 | works in `--dry-run` |

`exposure/zonal.py` raises `NotImplementedError` on purpose. It produces the
number most likely to be quoted in a headline, and it sits on top of a flood
layer that has not been validated yet. Wiring it now would put a quotable figure
behind an unchecked one.

## Earth Engine

Free for research and non-commercial use, which this is.

```bash
earthengine authenticate
export GEE_PROJECT=your-project-id
```

For Actions, use a service account key in `GEE_SERVICE_ACCOUNT_KEY` — never
commit it. `.gitignore` already covers `*-service-account.json` and `gee-key.json`.

## Every threshold lives in config.py

If a number appears in `docs/methods/`, it appears in `config.py` with the same
value. Divergence between the two is how a dataset quietly becomes a lie.
