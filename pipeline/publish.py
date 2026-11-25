#!/usr/bin/env python3
"""Upload pipeline artefacts to object storage and write manifest.json.

This is the only thing that talks to both sides of the contract. Run it last.

    python3 pipeline/publish.py --dry-run     # say what would happen
    python3 pipeline/publish.py               # do it

What it does, in order:

  1. Walk pipeline/out/ and match each artefact to the manifest entry it
     belongs to, by filename.
  2. Upload each one to R2 and take the returned URL as authoritative.
  3. Write that URL into the manifest entry, stamp `updated`, and promote the
     layer to `status: "ready"` — but only if it has also cleared the
     definition-of-done gate.
  4. Validate the whole manifest against data/manifest.schema.json and refuse
     to write it if it fails.
  5. Upload the manifest itself, which is what apps/web fetches at runtime.

Before ROADMAP 0.4, upload() existed, was correct, and was never called: main()
stamped the manifest, printed a summary and exited. No code path in the
repository put a byte into object storage, so the architecture's central claim —
pipeline writes to R2, app reads the manifest — had never executed end to end.
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402

PLACEHOLDER_CDN = "https://data.example.org"

CONTENT_TYPES = {
    ".pmtiles": "application/vnd.pmtiles",
    ".tif": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".tiff": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".json": "application/json",
    ".geojson": "application/geo+json",
}

# Artefacts that are not layers. Everything else in pipeline/out/ is matched to
# a layer by stem, so `flood-frequency.pmtiles` belongs to the layer with id
# `flood-frequency`.
SPECIAL = {
    "sle-admin": ("admin", "the administrative boundary tiles"),
    "sierra-leone-basemap": ("basemap", "the Sierra Leone basemap"),
    "stats": ("stats", "the per-admin-unit statistics"),
}


def load() -> dict:
    return json.loads(C.MANIFEST.read_text())


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def stamp(m: dict) -> dict:
    m["generated"] = now()
    m["schemaVersion"] = C.SCHEMA_VERSION
    m["cdn"] = C.CDN_BASE
    return m


def upload(local: Path, key: str, dry: bool) -> str:
    """Push to Cloudflare R2 (S3-compatible). Egress is zero-rated; that is the
    entire reason the data lives here and not behind Vercel."""
    url = f"{C.CDN_BASE.rstrip('/')}/{key}"
    size = local.stat().st_size / 1e6 if local.exists() else 0
    if dry:
        print(f"  [dry] {key:40s} {size:8.1f} MB -> {url}")
        return url

    import boto3

    s3 = boto3.client("s3", endpoint_url=C.R2_ENDPOINT)
    ctype = CONTENT_TYPES.get(local.suffix, "application/octet-stream")
    s3.upload_file(
        str(local),
        C.R2_BUCKET,
        key,
        ExtraArgs={"ContentType": ctype, "CacheControl": "public, max-age=86400"},
    )
    print(f"  ok    {key:40s} {size:8.1f} MB -> {url}")
    return url


def discover(m: dict) -> tuple[list[tuple[Path, str, str]], list[Path]]:
    """Match files in pipeline/out/ to the manifest entries they belong to.

    Returns (matched, orphans). An orphan is a file nobody claims — it is
    reported rather than uploaded, because an artefact with no manifest entry
    is invisible to the app and almost always means a naming mistake.
    """
    if not C.OUT.is_dir():
        return [], []

    layer_ids = {l["id"] for l in m["layers"]}
    matched: list[tuple[Path, str, str]] = []
    orphans: list[Path] = []

    for f in sorted(C.OUT.rglob("*")):
        if not f.is_file() or f.name.startswith("."):
            continue
        stem = f.stem
        if stem in SPECIAL:
            matched.append((f, f.name, SPECIAL[stem][0]))
        elif stem in layer_ids:
            matched.append((f, f.name, f"layer:{stem}"))
        else:
            orphans.append(f)

    return matched, orphans


def blocking_reasons(m: dict, layer: dict) -> list[str]:
    """Why this layer may not be promoted to "ready" yet.

    The roadmap's definition of done is seven items long and most of them are
    human judgement. Three of them are machine-checkable, and those three are
    exactly the ones that would otherwise be forgotten: a citation, a methods
    page, and boundaries of the right vintage under any per-unit number.
    """
    reasons = []
    if not layer.get("citation"):
        reasons.append("no citation — nothing published here is citable without one")
    doc = C.ROOT / "docs" / "methods" / f"{layer['methods']}.md"
    if not doc.exists():
        reasons.append(f"no methods page at docs/methods/{layer['methods']}.md")
    elif "TO BE WRITTEN" in doc.read_text():
        reasons.append(f"docs/methods/{layer['methods']}.md still says TO BE WRITTEN")
    if layer["kind"] == "vector":
        level = layer.get("adminLevel")
        if level is None and blocked_levels(m):
            reasons.append(
                f"admin levels {blocked_levels(m)} are blocked and this per-unit layer "
                f"does not declare its adminLevel — say which level its numbers are on"
            )
        elif level is not None and level_blocked(m, level):
            reasons.append(
                f"its numbers are on {level}, and {level} boundaries are blocked — "
                f"per-unit numbers there are unsafe"
            )
    return reasons


def admin_unsafe(m: dict) -> bool:
    """The boundary set as a whole cannot be trusted: the manifest says so, or
    some level is the wrong vintage and nothing declares it. The second case is
    a data error, not a known gap, so it blocks every level. The same rule as
    `adminBlocked` in apps/web/src/lib/manifest.ts."""
    a = m["admin"]
    return a.get("status") == "blocked" or any(
        l["count"] != l["expected"] and l.get("status") != "blocked" for l in a["levels"]
    )


def level_blocked(m: dict, level: str) -> bool:
    """A level is blocked when the whole set is unsafe, when it says so itself,
    or when its file is the wrong vintage whatever it says. An unknown level is
    blocked: there is nothing to join to. So is a level id that appears more
    than once — which entry is meant cannot be known, so fail closed. The same
    rule as `levelBlocked` in apps/web/src/lib/manifest.ts."""
    lvls = [l for l in m["admin"]["levels"] if l["id"] == level]
    return (
        len(lvls) != 1
        or admin_unsafe(m)
        or any(l.get("status") == "blocked" or l["count"] != l["expected"] for l in lvls)
    )


def blocked_levels(m: dict) -> list[str]:
    ids = dict.fromkeys(l["id"] for l in m["admin"]["levels"])
    return [i for i in ids if level_blocked(m, i)]


def admin_blocked(m: dict) -> bool:
    """True when any level is blocked."""
    return bool(blocked_levels(m))


def validate(m: dict) -> list[str]:
    """Check the manifest against data/manifest.schema.json.

    Failing here means the pipeline fails, loudly, where the error is legible —
    rather than the web build dying on an import. ROADMAP 0.10.
    """
    schema_path = C.DATA / "manifest.schema.json"
    if not schema_path.exists():
        return [f"{schema_path} is missing — cannot validate"]
    try:
        from jsonschema import Draft202012Validator, FormatChecker
    except ImportError:
        print("  ! jsonschema not installed — skipping validation (pip install jsonschema)")
        return []
    schema = json.loads(schema_path.read_text())
    v = Draft202012Validator(schema, format_checker=FormatChecker())
    return [
        f"{'/'.join(str(p) for p in e.path) or '(root)'}: {e.message}"
        for e in sorted(v.iter_errors(m), key=lambda e: list(e.path))
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would happen; write and upload nothing",
    )
    a = ap.parse_args()
    dry = a.dry_run

    m = load()
    print(f"manifest schemaVersion={m['schemaVersion']}  cdn={C.CDN_BASE}")

    # --- upload ------------------------------------------------------------
    matched, orphans = discover(m)
    uploaded: dict[str, str] = {}

    if not matched:
        print(f"\nnothing to upload — {C.OUT} is empty or absent")
    else:
        print(f"\nuploading {len(matched)} artefact(s) from {C.OUT}:")
        for local, key, target in matched:
            uploaded[target] = upload(local, key, dry)

    for f in orphans:
        print(f"  ! orphan  {f.relative_to(C.OUT)} — no manifest entry claims it, not uploaded")

    # --- write the URLs back ------------------------------------------------
    # The manifest takes the URL the upload returned. Hand-editing a url field
    # is how a manifest ends up pointing at a file that was never published.
    if "basemap" in uploaded:
        m["basemap"]["url"] = Path(uploaded["basemap"]).name
    if "admin" in uploaded:
        m["admin"]["url"] = Path(uploaded["admin"]).name
    if "stats" in uploaded:
        m["stats"]["url"] = Path(uploaded["stats"]).name

    promoted, held = [], []
    for layer in m["layers"]:
        url = uploaded.get(f"layer:{layer['id']}")
        if not url:
            continue
        layer["url"] = Path(url).name
        layer["updated"] = now()
        reasons = blocking_reasons(m, layer)
        if reasons:
            held.append((layer["id"], reasons))
        else:
            layer["status"] = "ready"
            promoted.append(layer["id"])

    m = stamp(m)

    # --- validate before anything is written -------------------------------
    errors = validate(m)
    if errors:
        print("\nMANIFEST IS INVALID — refusing to write it:", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        print("\nSee data/manifest.schema.json.", file=sys.stderr)
        return 3

    # --- report -------------------------------------------------------------
    ready = [l for l in m["layers"] if l["status"] == "ready"]
    pending = [l for l in m["layers"] if l["status"] != "ready"]
    print(f"\n  {len(ready)} ready, {len(pending)} pending")
    for l in pending:
        print(f"    pending: {l['id']:26s} {l['title']['en']}")
    for lid in promoted:
        print(f"    PROMOTED to ready: {lid}")
    for lid, reasons in held:
        # An artefact uploaded but not promoted is the normal, correct outcome
        # for a layer that has not earned publication yet. Say why, every time.
        print(f"    uploaded but HELD at pending: {lid}")
        for r in reasons:
            print(f"        - {r}")

    if admin_blocked(m):
        print(
            f"\n  ADMIN BOUNDARIES BLOCKED at {blocked_levels(m)} — no per-unit statistic\n"
            "  may be published on those levels. See docs/methods/admin-boundaries.md."
        )

    # --- write, then publish the manifest itself ---------------------------
    if dry:
        print("\n[dry run — nothing written, nothing uploaded]")
    else:
        C.MANIFEST.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n")
        print(f"\nwrote {C.MANIFEST}")
        # apps/web fetches ${CDN}/manifest.json at runtime. Without this the
        # app keeps serving whatever was committed at build time and the
        # decoupling is theatre.
        upload(C.MANIFEST, "manifest.json", dry=False)

    if C.CDN_BASE == PLACEHOLDER_CDN:
        print(
            "\nCDN_BASE is still the placeholder. Set it to your R2 custom domain\n"
            "(ROADMAP 2.2) — until then nothing published here is reachable."
        )
    if not dry and not C.R2_ENDPOINT and matched:
        print("R2_ENDPOINT is unset; boto3 fell back to AWS. Check pipeline/.env.example.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
