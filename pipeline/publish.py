#!/usr/bin/env python3
"""Upload pipeline artefacts to object storage and write manifest.json.

This is the only thing that talks to both sides of the contract. Run it last.

    python3 pipeline/publish.py --dry-run     # say what would happen
    python3 pipeline/publish.py               # do it

What it does, in order:

  1. Walk pipeline/out/ and match each artefact to the manifest entry it
     belongs to, by name and place (see "Where files go" below).
  2. Check every artefact before anything is uploaded: each PMTiles archive
     parses, raster tiles were rendered under exactly the legend the manifest
     describes, a download belongs to tiles published with it and holds the
     same numbers. These checks need no credentials and run in a dry run too.
  3. Name each artefact by its content (content_key), write those keys into
     the manifest entries, stamp `updated`, and promote a layer to
     `status: "ready"` — but only if it has also cleared the
     definition-of-done gate.
  4. Validate the whole manifest against data/manifest.schema.json and refuse
     to go on if it fails.
  5. Upload each artefact to its key, once, and prove R2 holds those bytes.
  6. Upload the manifest itself, which is what apps/web fetches at runtime,
     read it back, and write the same bytes to data/manifest.json.
  7. Prune each published layer's older versions on R2 down to the live one
     plus config.R2_KEEP_PREVIOUS, the one the replaced manifest named always
     among them.

Where files go in pipeline/out/ (ROADMAP 3.2, 3.6, 7.4):

  <id>.pmtiles                 the layer's tiles; its url
  downloads/<id>.tif           the layer's download, a COG; its `downloads`
  sle-admin.*, sierra-leone-basemap.*, stats.*
                               the three artefacts that are not layers

A file named for a layer anywhere else — a top-level <id>.tif, a
sub/<id>.pmtiles — is an error, not an orphan: it was meant for that layer
and would otherwise silently not ship. Anything else is an orphan, reported
and not uploaded.

Exit codes: 0 done; 1 an upload failed, or the live manifest could not be
read before the switch (the message says whether the new manifest went
live); 3 the manifest would not validate; 4 an artefact was refused, or an
orphan with --fail-on-orphans; 5 preflight refused a real run; 6 the new
manifest is live and only the prune after it failed. 3, 4 and 5 happen
before anything is uploaded.

Before ROADMAP 0.4, upload() existed, was correct, and was never called: main()
stamped the manifest, printed a summary and exited. No code path in the
repository put a byte into object storage, so the architecture's central claim —
pipeline writes to R2, app reads the manifest — had never executed end to end.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
import palettes  # noqa: E402
import pmtiles_meta  # noqa: E402
import r2  # noqa: E402

PLACEHOLDER_CDN = "https://data.example.org"

#: The exit code of a publish that went live and then failed to prune. It is
#: a failure, so it alerts, but not one that left readers anywhere but on the
#: new version: flood.yml's finalize still writes the done-marker after it,
#: and the next publish retries the prune.
EXIT_LIVE_PRUNE_FAILED = 6

CONTENT_TYPES = {
    ".pmtiles": "application/vnd.pmtiles",
    ".tif": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".tiff": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".json": "application/json",
    ".geojson": "application/geo+json",
}

# Artefacts that are not layers, by stem, at the top of pipeline/out/.
SPECIAL = {
    "sle-admin": ("admin", "the administrative boundary tiles"),
    "sierra-leone-basemap": ("basemap", "the Sierra Leone basemap"),
    "stats": ("stats", "the per-admin-unit statistics"),
}

# A layer's tiles: `flood-frequency.pmtiles` at the top of pipeline/out/ is the
# url of the layer with id `flood-frequency`.
LAYER_SUFFIX = ".pmtiles"

# A layer's downloads live in their own directory, so a role is never read
# from a suffix alone. When a COG-served layer lands (ROADMAP 6.4), its url
# may be a top-level .tif, and that cannot collide with a download here.
DOWNLOAD_DIR = "downloads"
DOWNLOAD_FORMATS = {".tif": "COG"}

# Both are used with fullmatch, never match: `$` also matches before a
# trailing newline, so a period of "2015-01_2026-10\n" would pass the check in
# the dry run and then break the Content-Disposition header part-way through
# the real upload.
_SHA256 = re.compile(r"[0-9a-f]{64}")
# A period goes into a download's file name, inside a quoted header value.
_PERIOD = re.compile(r"[0-9A-Za-z][0-9A-Za-z_.-]*")


class ArtefactError(Exception):
    """pipeline/out/ holds something that must not be published as it is.
    Always raised before anything is uploaded; main() exits 4."""

    def __init__(self, problems: list[str] | str):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Artefact:
    path: Path
    rel: str  # relative to pipeline/out/, posix
    target: str
    sha256: str
    size: int

    @property
    def key(self) -> str:
        return content_key(self.rel, self.sha256)


def load() -> dict:
    return json.loads(C.MANIFEST.read_text())


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def stamp(m: dict) -> dict:
    m["generated"] = now()
    m["schemaVersion"] = C.SCHEMA_VERSION
    m["cdn"] = C.CDN_BASE
    return m


def url_of(key: str) -> str:
    return f"{C.CDN_BASE.rstrip('/')}/{key}"


def sha256_of(path: Path) -> str:
    """Streamed a MiB at a time: a country COG does not fit comfortably in a
    runner's memory twice."""
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def content_key(rel: str | PurePosixPath, sha256: str) -> str:
    """The R2 key for an artefact: its path under pipeline/out/ with the first
    16 hex digits of its sha256 before the suffix, e.g.
    `downloads/flood-frequency.0123456789abcdef.tif`. ROADMAP 0.4, 2.2.

    PMTiles and COGs are read with HTTP Range requests. Rewriting a fixed key
    behind a day of caching lets a reader pair an old directory with new
    bytes and draw a map that is neither version. A key named for its bytes
    never changes, the manifest switches every reader to the new keys in one
    write, and the previous version stays on R2 to roll back to. Every
    artefact is keyed this way; manifest.json is the one fixed key.
    """
    if not _SHA256.fullmatch(sha256):
        raise ValueError(f"{sha256!r} is not a lower-case hex sha256")
    rel = PurePosixPath(rel)
    name = f"{rel.stem}.{sha256[:16]}{rel.suffix}"
    return name if rel.parent == PurePosixPath(".") else f"{rel.parent}/{name}"


def _role(rel: PurePosixPath, layer_ids: set[str]) -> str | None:
    """What a file under pipeline/out/ is for: a target, or None for an
    orphan. Raises ArtefactError for a file named for a target but not where
    that target's files go."""
    stem, suffix, depth = rel.stem, rel.suffix, len(rel.parts)
    if depth == 1 and stem in SPECIAL:
        return SPECIAL[stem][0]
    if depth == 1 and stem in layer_ids and suffix == LAYER_SUFFIX:
        return f"layer:{stem}"
    if depth == 2 and rel.parts[0] == DOWNLOAD_DIR and stem in layer_ids:
        if suffix in DOWNLOAD_FORMATS:
            return f"download:{stem}"
        raise ArtefactError(
            f"{rel} is a download for layer {stem!r} in a format publish.py does not "
            f"know; downloads are {', '.join(sorted(DOWNLOAD_FORMATS))}"
        )
    if stem in layer_ids:
        raise ArtefactError(
            f"{rel} is named for layer {stem!r} but is not where that layer's files go: "
            f"its tiles are {stem}{LAYER_SUFFIX} at the top of pipeline/out/, its download "
            f"is {DOWNLOAD_DIR}/{stem}.tif. Left there it would silently not ship."
        )
    if stem in SPECIAL:
        raise ArtefactError(
            f"{rel} is named for {SPECIAL[stem][1]}, which go at the top of pipeline/out/. "
            f"Left there it would silently not ship."
        )
    return None


def discover(m: dict) -> tuple[list[tuple[Path, str, str]], list[Path]]:
    """Match files in pipeline/out/ to the manifest entries they belong to.

    Returns (matched, orphans), matched as (path, path relative to
    pipeline/out/, target). An orphan is a file nobody claims — it is
    reported rather than uploaded, because an artefact with no manifest entry
    is invisible to the app and almost always means a naming mistake.

    Raises ArtefactError, listing every problem, for a file named for a
    target in the wrong place and for two files claiming one target. Before
    ROADMAP 3.2 both were silent: files were matched by stem alone, so a
    flood-frequency.tif beside flood-frequency.pmtiles became the layer's url
    (sorted last, it won) and MapView would have asked pmtiles:// for a
    GeoTIFF; and keys were file names, so out/x/flood-frequency.pmtiles would
    have overwritten the real one.
    """
    if not C.OUT.is_dir():
        return [], []

    layer_ids = {l["id"] for l in m["layers"]}
    matched: list[tuple[Path, str, str]] = []
    orphans: list[Path] = []
    claimed: dict[str, str] = {}
    problems: list[str] = []

    for f in sorted(C.OUT.rglob("*")):
        rel = PurePosixPath(f.relative_to(C.OUT).as_posix())
        # Dot-files and anything under a dot-directory: .DS_Store, .git.
        if any(part.startswith(".") for part in rel.parts) or not f.is_file():
            continue
        try:
            target = _role(rel, layer_ids)
        except ArtefactError as e:
            problems += e.problems
            continue
        if target is None:
            orphans.append(f)
        elif target in claimed:
            problems.append(
                f"{claimed[target]} and {rel} are both for {target}; which one to publish "
                f"cannot be known"
            )
        else:
            claimed[target] = str(rel)
            matched.append((f, str(rel), target))

    if problems:
        raise ArtefactError(problems)
    return matched, orphans


def cog_tags(path: Path) -> dict[str, str]:
    """A download's GeoTIFF tags, after checking it is the cloud-optimized
    GeoTIFF the manifest's `format` and the upload's Content-Type will say it
    is. ROADMAP 7.4.

    A striped GeoTIFF without overviews opens and carries tags just as well,
    but a reader fetching it by HTTP Range request has to pull most of the
    file to draw any of it, so rio-cogeo's strict validation must pass too.
    rasterio and rio-cogeo are imported here, and only when pipeline/out/
    holds a download: the light CI job and a dry run with only tiles have no
    GDAL and need none."""
    try:
        import rasterio
        from rio_cogeo.cogeo import cog_validate
    except ImportError as e:
        raise ArtefactError(
            f"{path.name} cannot be checked without rasterio and rio-cogeo ({e}). Install "
            f"pipeline/requirements-flood.txt."
        ) from e
    try:
        with rasterio.open(path) as src:
            if src.driver != "GTiff":
                raise ArtefactError(f"{path.name} is a {src.driver} file, not a GeoTIFF")
            tags = src.tags()
    except rasterio.errors.RasterioIOError as e:
        raise ArtefactError(f"{path.name} is not a readable GeoTIFF: {e}") from e
    valid, errors, warnings = cog_validate(path, strict=True, quiet=True)
    if not valid:
        raise ArtefactError(
            f"{path.name} is not a cloud-optimized GeoTIFF: {'; '.join(errors + warnings)}"
        )
    return tags


def _check_raster_tiles(rel: str, layer: dict, header, meta: dict) -> tuple[dict | None, list]:
    problems = []
    if header.tile_type != pmtiles_meta.TILE_PNG:
        problems.append(
            f"{rel}: its tiles are {header.tile_type_name}, not PNG. A raster layer is "
            f"drawn from PNG tiles."
        )
    block = meta.get("slmap")
    if not isinstance(block, dict):
        problems.append(
            f"{rel} has no `slmap` block in its metadata, so nothing says which legend its "
            f"tiles were rendered under. Raster tiles come from the pipeline's tiler, "
            f"which writes one."
        )
        return None, problems
    if block.get("layer_id") != layer["id"]:
        problems.append(
            f"{rel}: tiles were rendered for layer {block.get('layer_id')!r}, "
            f"not {layer['id']!r}"
        )
    try:
        promised = palettes.render_contract(layer.get("palette"), layer.get("domain"))
    except palettes.PaletteError as e:
        problems.append(
            f"{rel}: the manifest gives {layer['id']} no legend its tiles can be checked "
            f"against: {e}"
        )
    else:
        if block.get("render") != promised:
            problems.append(
                f"{rel}: tiles were rendered with {json.dumps(block.get('render'))}; "
                f"the manifest legend says {json.dumps(promised)}"
            )
    if block.get("unit") != layer["unit"]:
        problems.append(
            f"{rel}: tiles were rendered with unit {block.get('unit')!r}; the manifest "
            f"legend says {layer['unit']!r}"
        )
    return block, problems


def _check_download(path: Path, rel: str, layer: dict, targets: set[str],
                    tiles: dict | None) -> list[str]:
    lid = layer["id"]
    if f"layer:{lid}" not in targets:
        return [
            f"{rel} has no {lid}{LAYER_SUFFIX} beside it. A download is published only "
            f"with the map it belongs to, never one the map does not show."
        ]
    if DOWNLOAD_FORMATS[path.suffix] == "COG" and layer["kind"] != "raster":
        return [f"{rel} is a COG, and {lid} is a {layer['kind']} layer"]
    if tiles is None:
        return []  # the tiles' own problem is reported, and there is nothing to compare

    problems = []
    period = tiles.get("period")
    if not isinstance(period, str) or not _PERIOD.fullmatch(period):
        problems.append(
            f"{lid}{LAYER_SUFFIX}: its period {period!r} cannot name the download's file"
        )
    source = tiles.get("source_sha256")
    if not isinstance(source, str) or not _SHA256.fullmatch(source):
        problems.append(
            f"{lid}{LAYER_SUFFIX} does not say which numbers it was rendered from "
            f"(source_sha256 {source!r}), so {rel} cannot be shown to hold the same ones"
        )
        source = None
    try:
        tags = cog_tags(path)
    except ArtefactError as e:
        return problems + e.problems

    if tags.get("SLMAP_LAYER_ID") != lid:
        problems.append(f"{rel} says it is layer {tags.get('SLMAP_LAYER_ID')!r}, not {lid!r}")
    if tags.get("SLMAP_LICENCE") != C.DATA_LICENCE:
        problems.append(
            f"{rel} is licensed {tags.get('SLMAP_LICENCE')!r} in its own tags, not "
            f"{C.DATA_LICENCE!r} (config.DATA_LICENCE), the licence the manifest will state"
        )
    if source is not None and tags.get("SLMAP_SOURCE_SHA256") != source:
        problems.append(
            f"{rel} holds numbers with digest {tags.get('SLMAP_SOURCE_SHA256')!r}, but "
            f"{lid}{LAYER_SUFFIX} was rendered from {source!r}: the download and the map "
            f"would not show the same data"
        )
    return problems


def check_artefacts(m: dict, matched: list[tuple[Path, str, str]]) -> dict[str, dict]:
    """Refuse, before anything is uploaded, an artefact that would put
    something on the map the manifest does not describe. ROADMAP 3.6, 7.4.

    Every .pmtiles must parse as PMTiles v3. A raster layer's tiles must be
    PNG, and the `slmap` block the tiler wrote into them must name this
    layer, the unit the manifest states, and exactly the render contract
    palettes.render_contract makes from the manifest's palette and domain —
    the values Legend.tsx draws. That is the machine guarantee that the
    legend describes these tiles: edit the manifest domain, or the palette,
    and the tiles must be rendered again before they can be published.

    A download needs its layer's tiles in the same run, and a COG needs a
    raster layer. Its own tags must name the layer, carry config.DATA_LICENCE,
    and carry the same source digest as the tiles, so the file a reader
    downloads holds the numbers the map draws; and it must pass rio-cogeo's
    strict COG validation (cog_tags). No artefact may be larger than
    config.MAX_ARTEFACT_BYTES.

    A layer id listed twice is refused outright. The tiles would be checked
    against one entry and their url written into both, while the app's
    Legend draws the first entry's palette and domain: the guarantee above
    would hold for an entry nobody sees. Which entry is meant cannot be
    known, so fail closed, as level_blocked does for a duplicated level.

    Needs no credentials, so it runs in dry runs too. Returns the `slmap`
    block of each raster layer's tiles, by layer id. Raises ArtefactError
    listing every problem found.
    """
    ids = [l["id"] for l in m["layers"]]
    problems: list[str] = [
        f"the manifest lists layer {i!r} more than once; which entry its tiles belong to "
        f"cannot be known"
        for i in sorted({i for i in ids if ids.count(i) > 1})
    ]
    layers = {l["id"]: l for l in m["layers"]}
    targets = {t for _p, _r, t in matched}
    tiles: dict[str, dict] = {}

    for path, rel, target in matched:
        size = path.stat().st_size
        if size > C.MAX_ARTEFACT_BYTES:
            problems.append(
                f"{rel} is {size:,} bytes, over config.MAX_ARTEFACT_BYTES "
                f"({C.MAX_ARTEFACT_BYTES:,}): something upstream went wrong"
            )
        if path.suffix != LAYER_SUFFIX:
            continue
        try:
            header = pmtiles_meta.read_header(path)
            meta = pmtiles_meta.read_metadata(path, header)
        except pmtiles_meta.PMTilesError as e:
            problems.append(f"{rel} is not a PMTiles archive that can be published: {e}")
            continue
        role, _, lid = target.partition(":")
        if role == "layer" and layers[lid]["kind"] == "raster":
            block, found = _check_raster_tiles(rel, layers[lid], header, meta)
            problems += found
            if block is not None:
                tiles[lid] = block

    for path, rel, target in matched:
        role, _, lid = target.partition(":")
        if role == "download":
            problems += _check_download(path, rel, layers[lid], targets, tiles.get(lid))

    if problems:
        raise ArtefactError(problems)
    return tiles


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


def preflight() -> list[str]:
    """Why a real run must not start. Each of these used to be a warning
    printed after the upload, or a validation quietly skipped."""
    problems = []
    base = C.CDN_BASE.strip().rstrip("/")
    if base == PLACEHOLDER_CDN:
        problems.append(
            f"CDN_BASE is still the placeholder {PLACEHOLDER_CDN}. Set it to the R2 "
            f"bucket's custom domain (ROADMAP 2.2): a manifest naming the placeholder "
            f"points every reader at nothing."
        )
    elif urlsplit(base).scheme != "https" or not urlsplit(base).netloc:
        # A variable that is set but empty — `${{ vars.CDN_BASE }}` with no
        # such repository variable — reads as "", not as the placeholder. The
        # schema's `format: uri` does not catch it either: jsonschema checks
        # that format only when rfc3987 or rfc3986-validator is installed.
        problems.append(
            f"CDN_BASE={C.CDN_BASE!r} is not an absolute https:// URL. Set it to the R2 "
            f"bucket's custom domain (ROADMAP 2.2): a manifest with this cdn points every "
            f"reader at nothing."
        )
    if not C.R2_ENDPOINT:
        problems.append(
            "R2_ENDPOINT is unset, so boto3 would send the upload to AWS instead of R2. "
            "See pipeline/.env.example."
        )
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        problems.append(
            "jsonschema is not installed, so the manifest could not be validated before "
            "it went live (pip install jsonschema)."
        )
    return problems


def referenced_keys(m) -> set[str]:
    """Every R2 key the manifest points a reader at.

    Takes any shape, because it also reads the manifest already on R2,
    which this run did not write or validate: what it cannot find a url in
    names no key."""
    if not isinstance(m, dict):
        return set()
    entries = [m.get(k) for k in ("basemap", "admin", "stats")]
    layers = m.get("layers")
    for layer in layers if isinstance(layers, list) else []:
        if isinstance(layer, dict):
            entries.append(layer)
            downloads = layer.get("downloads")
            entries += downloads if isinstance(downloads, list) else []
    keys = {e.get("url") for e in entries if isinstance(e, dict)}
    return {k for k in keys if isinstance(k, str) and k}


def live_keys(c, bucket: str) -> set[str]:
    """The keys the manifest on R2 names now, before this run replaces it:
    the version every reader is on. Empty on a first publish.

    A manifest.json that is not JSON names nothing a reader could be
    following, so it is treated as naming nothing, and this run's manifest
    can replace it. A failure to read it at all (credentials, the network)
    raises: main() then stops before the manifest moves."""
    try:
        body = c.get_object(Bucket=bucket, Key="manifest.json")["Body"].read()
    except Exception as e:
        if r2.not_found(e):
            return set()
        raise
    try:
        return referenced_keys(json.loads(body))
    except ValueError:
        print("  ! the manifest.json now on R2 is not JSON; no keys protected on its behalf")
        return set()


def prune(c, bucket: str, m: dict, layer_ids, keep: int | None = None,
          protect: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Delete older versions of these layers' artefacts from R2, keeping every
    key the manifest names plus the newest `keep` others of each kind
    (config.R2_KEEP_PREVIOUS by default). Returns the keys deleted.

    Content keys mean every publish adds files and none is ever overwritten;
    at about a gigabyte a flood version, R2's free 10 GB would fill within a
    year. The kept versions are the rollback targets.

    `protect` is what the manifest this publish replaced named (live_keys,
    read just before the new one went up). Readers still hold that manifest
    for a long time after it is replaced: R2 serves manifest.json with
    max-age=300, but the app's /api/manifest caches it for an hour with a
    day of stale-while-revalidate, and an open tab keeps the copy it loaded.
    So a protected key takes the first of the `keep` places, ahead of any
    newer key. Newest-first alone is not enough: after a rollback, the
    version that was live is an old upload reused unchanged, and a run that
    uploaded its artefacts but never moved the manifest leaves keys newer
    than the live ones. Both would push the version readers are on out of
    the window. Because keep is at least 1, that version is never deleted,
    and R2 still holds at most the live version plus `keep`.

    Run only after the new manifest is live and read back, so `m` is what
    readers now see. Only keys of the exact form publish.py writes for these
    layers — `<id>.<16 hex>.pmtiles`, `downloads/<id>.<16 hex>.tif` — are
    ever touched.
    """
    keep = C.R2_KEEP_PREVIOUS if keep is None else keep
    if keep < 1:
        raise ValueError(
            f"keep={keep}: a reader still holding the previous manifest would lose its files"
        )
    live = referenced_keys(m)
    doomed: list[str] = []
    for lid in sorted(layer_ids):
        kinds = [("", LAYER_SUFFIX)] + [(f"{DOWNLOAD_DIR}/", s) for s in DOWNLOAD_FORMATS]
        for prefix, suffix in kinds:
            pattern = re.compile(
                rf"^{re.escape(prefix + lid)}\.[0-9a-f]{{16}}{re.escape(suffix)}$"
            )
            versions = [o for o in r2.list_keys(c, bucket, f"{prefix}{lid}.")
                        if pattern.match(o["Key"])]
            others = sorted((o for o in versions if o["Key"] not in live),
                            key=lambda o: (o["Key"] in protect, o["LastModified"], o["Key"]),
                            reverse=True)
            for o in versions:
                if o["Key"] in live:
                    print(f"  live  {o['Key']}")
            for o in others[:keep]:
                print(f"  keep  {o['Key']}"
                      + ("  (the version readers were on until now)"
                         if o["Key"] in protect else ""))
            for o in others[keep:]:
                print(f"  prune {o['Key']}")
                doomed.append(o["Key"])
    if doomed:
        r2.delete_keys(c, bucket, doomed)
    return doomed


def _failed(headline: str, e: BaseException, code: int = 1) -> int:
    """Report a failure once uploading has begun; exit `code`. An r2.R2Error
    says all there is to say. Anything else, a client error or a bug, gets
    its traceback too."""
    print(f"\n{headline}:\n  {type(e).__name__}: {e}", file=sys.stderr)
    if not isinstance(e, r2.R2Error):
        traceback.print_exception(e, file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would happen; write and upload nothing",
    )
    ap.add_argument(
        "--fail-on-orphans",
        action="store_true",
        help="exit 4 if pipeline/out/ holds a file no manifest entry claims",
    )
    ap.add_argument(
        "--no-prune",
        action="store_true",
        help="keep every older version on R2",
    )
    a = ap.parse_args(argv)
    dry = a.dry_run

    if not dry:
        problems = preflight()
        if problems:
            print("\nNOT PUBLISHING — nothing has been uploaded:", file=sys.stderr)
            for p in problems:
                print(f"  - {p}", file=sys.stderr)
            return 5

    m = load()
    print(f"manifest schemaVersion={m['schemaVersion']}  cdn={C.CDN_BASE}")

    # --- check every artefact before anything moves -------------------------
    problems: list[str] = []
    try:
        matched, orphans = discover(m)
        tiles = check_artefacts(m, matched)
    except ArtefactError as e:
        problems += e.problems
        matched, orphans, tiles = [], [], {}
    if a.fail_on_orphans:
        problems += [
            f"{f.relative_to(C.OUT)} is claimed by no manifest entry (--fail-on-orphans)"
            for f in orphans
        ]
    if problems:
        print("\nARTEFACTS REFUSED — nothing has been uploaded:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 4

    arts = [Artefact(p, rel, t, sha256_of(p), p.stat().st_size) for p, rel, t in matched]
    by_target = {art.target: art for art in arts}

    if not arts:
        print(f"\nnothing to upload — {C.OUT} is empty or absent")
    else:
        print(f"\nuploading {len(arts)} artefact(s) from {C.OUT}:")
        for art in arts:
            tag = "[dry]" if dry else "     "
            print(f"  {tag} {art.key:52s} {art.size / 1e6:8.1f} MB -> {url_of(art.key)}")

    for f in orphans:
        print(f"  ! orphan  {f.relative_to(C.OUT)} — no manifest entry claims it, not uploaded")

    # --- write the keys back ---------------------------------------------------
    # The manifest takes each artefact's content key. Hand-editing a url field
    # is how a manifest ends up pointing at a file that was never published.
    for name in ("basemap", "admin", "stats"):
        if name in by_target:
            m[name]["url"] = by_target[name].key

    promoted, held = [], []
    for layer in m["layers"]:
        art = by_target.get(f"layer:{layer['id']}")
        if not art:
            continue
        layer["url"] = art.key
        dl = by_target.get(f"download:{layer['id']}")
        if dl:
            layer["downloads"] = [{
                "url": dl.key,
                "format": DOWNLOAD_FORMATS[dl.path.suffix],
                "bytes": dl.size,
                "sha256": dl.sha256,
                "licence": C.DATA_LICENCE,
            }]
        else:
            # A download always belongs to the tiles beside it in the same run.
            layer.pop("downloads", None)
        layer["updated"] = now()
        reasons = blocking_reasons(m, layer)
        if reasons:
            held.append((layer["id"], reasons))
        else:
            layer["status"] = "ready"
            promoted.append(layer["id"])

    m = stamp(m)

    # --- validate before anything is uploaded or written ----------------------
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

    # --- upload, then publish the manifest itself ----------------------------
    if dry:
        print("\n[dry run — nothing written, nothing uploaded]")
    else:
        c = r2.client()
        body = (json.dumps(m, indent=2, ensure_ascii=False) + "\n").encode()
        if arts:
            print(f"\nuploading to {C.R2_BUCKET}:")
        try:
            for art in arts:
                lid = art.target.partition(":")[2]
                disposition = None
                if art.target.startswith("download:"):
                    disposition = (f'attachment; filename="salone-watch_{lid}_'
                                   f'{tiles[lid]["period"]}{art.path.suffix}"')
                fresh = r2.put_immutable(
                    c, C.R2_BUCKET, art.key, art.path, art.sha256,
                    CONTENT_TYPES.get(art.path.suffix, "application/octet-stream"),
                    disposition,
                )
                print(f"  {'ok  ' if fresh else 'same'}  {art.key}"
                      + ("" if fresh else "  (already on R2 with this sha256)"))
        except Exception as e:
            return _failed("PUBLISH FAILED — manifest.json did not move, so every reader "
                           "keeps the previous version, whole", e)

        # What readers are on until the manifest moves, and for long after: the
        # prune below must not take it from them. Read now, while it is still
        # the live one.
        try:
            was_live = live_keys(c, C.R2_BUCKET)
        except Exception as e:
            return _failed("PUBLISH FAILED — could not read the live manifest; "
                           "manifest.json did not move, so every reader keeps the "
                           "previous version, whole", e)

        # apps/web fetches ${CDN}/manifest.json at runtime. Without this the app
        # keeps serving whatever was committed at build time and the decoupling
        # is theatre. It goes last: until it moves, every reader is on the
        # previous version.
        try:
            r2.put_manifest(c, C.R2_BUCKET, body)
        except Exception as e:
            return _failed(f"MANIFEST UPLOAD FAILED — what readers now get from "
                           f"{url_of('manifest.json')} is uncertain; check it", e)
        print(f"  ok    manifest.json -> {url_of('manifest.json')}")
        # The copy of what is now live, for the record (the scheduled workflow
        # keeps it as an artifact).
        C.MANIFEST.write_bytes(body)
        print(f"\nwrote {C.MANIFEST}")

        layer_ids = [art.target.partition(":")[2] for art in arts
                     if art.target.startswith("layer:")]
        if layer_ids and not a.no_prune:
            print(f"\npruning to the live version plus {C.R2_KEEP_PREVIOUS} previous:")
            try:
                prune(c, C.R2_BUCKET, m, layer_ids, protect=was_live)
            except Exception as e:
                return _failed("PRUNE FAILED — the new manifest is live and consistent; "
                               "only older versions were not cleaned up", e,
                               EXIT_LIVE_PRUNE_FAILED)

    if C.CDN_BASE == PLACEHOLDER_CDN:
        print(
            "\nCDN_BASE is still the placeholder. Set it to your R2 custom domain\n"
            "(ROADMAP 2.2) — until then nothing published here is reachable."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
