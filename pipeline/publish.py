#!/usr/bin/env python3
"""Write manifest.json and push artifacts to object storage.

This is the only thing that talks to both sides of the contract. Run it last.

    python3 pipeline/publish.py --dry-run
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402


def load() -> dict:
    return json.loads(C.MANIFEST.read_text())


def stamp(m: dict) -> dict:
    m["generated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    m["schemaVersion"] = C.SCHEMA_VERSION
    m["cdn"] = C.CDN_BASE
    return m


def upload(local: Path, key: str, dry: bool) -> str:
    """Push to Cloudflare R2 (S3-compatible). Egress is zero-rated; that is the
    entire reason the data lives here and not behind Vercel."""
    url = f"{C.CDN_BASE.rstrip('/')}/{key}"
    if dry:
        size = local.stat().st_size / 1e6 if local.exists() else 0
        print(f"  [dry] {key}  ({size:.1f} MB) -> {url}")
        return url

    import boto3

    s3 = boto3.client("s3", endpoint_url=C.R2_ENDPOINT)
    ctype = {
        ".pmtiles": "application/vnd.pmtiles",
        ".tif": "image/tiff; application=geotiff; profile=cloud-optimized",
        ".json": "application/json",
    }.get(local.suffix, "application/octet-stream")
    s3.upload_file(
        str(local),
        C.R2_BUCKET,
        key,
        ExtraArgs={"ContentType": ctype, "CacheControl": "public, max-age=86400"},
    )
    print(f"  ok  {key} -> {url}")
    return url


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    m = stamp(load())
    ready = [l for l in m["layers"] if l["status"] == "ready"]
    pending = [l for l in m["layers"] if l["status"] != "ready"]

    print(f"manifest schemaVersion={m['schemaVersion']}  cdn={m['cdn']}")
    print(f"  {len(ready)} ready, {len(pending)} pending")
    for l in pending:
        print(f"    pending: {l['id']:26s} {l['title']['en']}")

    if not a.dry_run:
        C.MANIFEST.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n")
        print(f"\nwrote {C.MANIFEST}")
    else:
        print("\n[dry run — nothing written, nothing uploaded]")

    if C.CDN_BASE == "https://data.example.org":
        print("\nCDN_BASE is still the placeholder. Set it to your R2 custom domain.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
