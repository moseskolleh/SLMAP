#!/usr/bin/env python3
"""The flood-frequency run: which export the layer is due, and what to do
about it today. ROADMAP 3.2, 3.5, 10.1.

    python3 pipeline/flood/run.py status     # what today's tick would do; changes nothing
    python3 pipeline/flood/run.py advance    # do it: the scheduled workflow's `tick` job
    python3 pipeline/flood/run.py check-publishable --handoff pipeline/handoff/handoff.json
                                             # before a publish: has a later run published?
    python3 pipeline/flood/run.py finalize --handoff pipeline/handoff/handoff.json
                                             # after a publish: the done-marker, then clean up
    python3 pipeline/flood/run.py start      # start the due export, unless something says not to

`python3 pipeline/flood/wofs.py` is the same as `run.py start`.

WHAT A RUN IS. A run is named for what it computes, never for when it was
started:

    flood-frequency_<period>_<params hash>

The period is every complete month from FLOOD_START up to the expected end,
which trails the calendar by S1_INGEST_LAG_DAYS: Earth Engine ingests
Sentinel-1 scenes days after they are acquired, and a run on the 1st would
label a month complete before its last passes had arrived. The params hash
covers every setting that changes a pixel (export_params). So a threshold
merged while an export is running gives the next tick a different name, and
the stale export is never collected under thresholds it was not computed
with.

Source code is not hashed: a docstring fix must never cost an eleven-year
re-export. Whoever changes the Earth Engine graph in wofs.py in a way that
changes pixels bumps config.FLOOD_ALGORITHM_VERSION, which is hashed.

The name is also the export's Earth Engine description, its object prefix in
the staging bucket, and its done-marker, so everything about a run can be
found from its name alone. Nothing is written before an export starts, so no
half-written record can block the next month.

WHAT TO DO. decide() looks at the run's Earth Engine operations, what is
staged under its prefix, and its done-marker, and returns one action. It is
a pure function, so every rule is tested without Earth Engine. The executors
below it do what the action says, and nothing else:

  START, RETRY  clear the run's prefix (nothing can be writing to it: no
                export of the run is active), then start the export. A forced
                start first moves the done-marker aside, to
                state/flood-frequency/superseded/.
  PROCESS       collect the staged export, prove it whole and its numbers
                sound, write the download COG, render the tiles from it and
                read them back, and only then move both into pipeline/out/
                and write pipeline/handoff/handoff.json for the jobs after.
  REPACKAGE     the same from the published download, fetched from the CDN:
                a legend, citation or gate change re-renders without Earth
                Engine, while the live manifest still names the run's files.
  DONE          delete anything an earlier finalize left under the prefix.
  WAIT, FAIL    say why, and exit 0 or 1.

THE MONTH. Days 1-5 DONE (last month is published); day 6 START; WAIT for
hours or days; the first tick after the export succeeds PROCESSes, the
workflow publishes, and finalize writes the done-marker and deletes the
staged files; then DONE until next month. A crash anywhere is a no-op or a
redo on the next tick: the marker is written only after a publish succeeded,
and its absence only ever means 'not done yet'.

Every executor can be dry-run: nothing is started, deleted or marked, though
PROCESS and REPACKAGE still build locally, so publish.py's credential-free
checks can run on what would ship.

The Earth Engine key and the R2 keys never meet. `advance` and `finalize` run
in jobs that hold only the Google key; publish.py, between them, holds only
R2's, and `check-publishable` runs just before it there, reading only the
public live manifest. handoff.json is what the first job tells the others.

This module is stdlib-only at import, so the light test tier imports it: Earth
Engine, the Google client libraries, GDAL and numpy are imported by connect()
and by the executors that need them, never at the top.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
import gcp  # noqa: E402
import palettes  # noqa: E402
import publish  # noqa: E402
import rastertiles  # noqa: E402
import staging  # noqa: E402
from flood import wofs  # noqa: E402

LAYER_ID = "flood-frequency"

#: Earth Engine computes an export in tiles of this many pixels a side (its
#: default shardSize), and fileDimensions must be a multiple of it.
EE_SHARD_SIZE = 256

#: The canary's file size. Its Freetown export is about 820 x 860 pixels at
#: 30 m, so this splits it into 16 files and every canary exercises the merge.
CANARY_FILE_DIM = 256

#: Tiles show frequency as a percentage, and the manifest's unit and domain
#: say so; the exported values, and the download, stay a 0-1 fraction.
DISPLAY_SCALE = 100.0

#: What Earth Engine exports for this layer, in this order: wofs.py's
#: s1_water_frequency bands, float32, EXPORT_NODATA wherever masked. The
#: frequency stays a 0-1 fraction in the export and in the download.
EXPORT = staging.ExportSpec(bands=(
    staging.Band("frequency", "fraction of valid observations, 0-1"),
    staging.Band("n_obs", "count"),
))

#: Where PROCESS and REPACKAGE put the layer in pipeline/out/: publish.py's
#: roles by place, its tiles at the top and its download under downloads/.
TILES_REL = f"{LAYER_ID}{publish.LAYER_SUFFIX}"
DOWNLOAD_REL = f"{publish.DOWNLOAD_DIR}/{LAYER_ID}.tif"

#: The data credit Copernicus's licence asks for, in the tiles' attribution.
CREDIT = "Contains modified Copernicus Sentinel data"

#: --wait-minutes asks Earth Engine about the export this often.
POLL_SECONDS = 60

#: handoff.json's layout. A finalize that reads another refuses it.
HANDOFF_SCHEMA = 1

#: Earth Engine task descriptions: letters, digits, - and _, at most 100.
_DESCRIPTION = re.compile(r"[A-Za-z0-9_-]{1,100}")
_NONCE = re.compile(r"[A-Za-z0-9-]+")

#: Operation states, as ee.data.listOperations reports them.
ACTIVE = frozenset({"PENDING", "RUNNING", "CANCELLING"})
UNSUCCESSFUL = frozenset({"FAILED", "CANCELLED"})
SUCCEEDED = "SUCCEEDED"


# --- identity ------------------------------------------------------------------


def expected_end(today: date | None = None, lag_days: int | None = None) -> str:
    """The exclusive end date of the run due today: the first of the month,
    `lag_days` (S1_INGEST_LAG_DAYS) ago. ROADMAP 3.5.

    On the 1st to the 5th the run due is still last month's, so no export
    calls a month complete before Earth Engine has ingested its last passes.
    """
    today = today or datetime.now(UTC).date()
    lag = C.S1_INGEST_LAG_DAYS if lag_days is None else lag_days
    return wofs.default_end(today - timedelta(days=lag))


def export_params(bbox) -> dict:
    """Every setting that changes an exported pixel, by config name.

    EXPORT_FILE_DIM is left out on purpose: it decides how Earth Engine
    splits the export into files, never what is in them.
    """
    return {
        "FLOOD_START": C.FLOOD_START,
        "MIN_VALID_OBSERVATIONS": C.MIN_VALID_OBSERVATIONS,
        "S1_WATER_THRESHOLD_DB": C.S1_WATER_THRESHOLD_DB,
        "S1_EDGE_MIN_ANGLE": C.S1_EDGE_MIN_ANGLE,
        "S1_EDGE_MAX_ANGLE": C.S1_EDGE_MAX_ANGLE,
        "EXPORT_NODATA": C.EXPORT_NODATA,
        "PERMANENT_WATER_MAX_OCCURRENCE": C.PERMANENT_WATER_MAX_OCCURRENCE,
        "EXPORT_SCALE_M": C.EXPORT_SCALE_M,
        "FLOOD_ALGORITHM_VERSION": C.FLOOD_ALGORITHM_VERSION,
        "bbox": list(bbox),
        "crs": wofs.EXPORT_CRS,
    }


def params_hash(params: dict) -> str:
    """Ten hex digits of the sha256 of `params` as canonical JSON. Key order
    does not matter; any change to a value does."""
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:10]


@dataclass(frozen=True)
class RunId:
    """One export of the flood layer, and every name derived from it."""

    period: str
    end: str
    params: dict = field(hash=False)
    params_hash: str
    bbox: tuple[float, float, float, float]
    canary: bool = False
    #: Only a canary has one, so that two canaries never share state.
    nonce: str = ""
    file_dim: int = C.EXPORT_FILE_DIM

    def __post_init__(self):
        if self.canary and not _NONCE.fullmatch(self.nonce):
            raise ValueError(
                f"a canary needs a nonce of letters, digits and -, got {self.nonce!r}: "
                f"two canaries with one name would share a staging prefix"
            )
        if not self.canary and self.nonce:
            raise ValueError(
                "only a canary takes a nonce: a real run's name must be the one "
                "every later tick derives from the config"
            )
        if not _DESCRIPTION.fullmatch(self.description):
            raise ValueError(
                f"{self.description!r} is not a valid Earth Engine description: "
                f"at most 100 letters, digits, - and _"
            )
        if self.file_dim <= 0 or self.file_dim % EE_SHARD_SIZE:
            raise ValueError(
                f"file_dim {self.file_dim} must be a positive multiple of {EE_SHARD_SIZE}, "
                f"Earth Engine's shard size"
            )

    @property
    def description(self) -> str:
        if self.canary:
            return f"{LAYER_ID}-canary_{self.period}_{self.params_hash}_{self.nonce}"
        return f"{LAYER_ID}_{self.period}_{self.params_hash}"

    @property
    def prefix(self) -> str:
        """Where Earth Engine writes this run's files in the staging bucket.
        The bucket's lifecycle rule deletes under flood/ and canary/ only."""
        top = "canary/flood" if self.canary else "flood"
        return f"{top}/{self.description}/"

    @property
    def object_stem(self) -> str:
        """Earth Engine's fileNamePrefix. It writes `<stem>.tif`, or
        `<stem>-<row>-<col>.tif` per file when the export is split."""
        return self.prefix + self.description

    @property
    def marker(self) -> str:
        """The done-marker, written only after a successful publish. Outside
        the lifecycle rule's prefixes, so it is kept."""
        return marker_name(self.description)

    def record(self) -> dict:
        """The run, for handoff.json and the done-marker."""
        return {
            "description": self.description,
            "period": self.period,
            "end": self.end,
            "params": self.params,
            "params_hash": self.params_hash,
            "canary": self.canary,
            "prefix": self.prefix,
            "marker": self.marker,
        }


def marker_name(description: str) -> str:
    return f"state/{LAYER_ID}/{description}.json"


#: Where a forced export moves the done-marker it replaces, so the record of
#: what was published is kept, not lost.
SUPERSEDED = f"state/{LAYER_ID}/superseded/"


def expected_run(today: date | None = None, *, canary: bool = False, nonce: str = "") -> RunId:
    """The run due `today`, from config alone. A canary covers Freetown in
    small files: minutes of Earth Engine time, and always a split export."""
    end = expected_end(today)
    bbox = C.FREETOWN_BBOX if canary else C.BBOX
    params = export_params(bbox)
    return RunId(
        period=wofs.period_label(C.FLOOD_START, end),
        end=end,
        params=params,
        params_hash=params_hash(params),
        bbox=tuple(bbox),
        canary=canary,
        nonce=nonce,
        file_dim=CANARY_FILE_DIM if canary else C.EXPORT_FILE_DIM,
    )


# --- Earth Engine operations ----------------------------------------------------


@dataclass(frozen=True)
class Op:
    """One Earth Engine operation (an export task), as listOperations
    reports it."""

    name: str
    state: str
    description: str
    create_time: datetime
    end_time: datetime | None = None
    error: str | None = None
    eecu_seconds: float | None = None


def parse_time(text: str) -> datetime:
    """An RFC 3339 timestamp from Earth Engine, as an aware UTC datetime.
    Fractions beyond microseconds are dropped."""
    t = datetime.fromisoformat(text)
    if t.tzinfo is None:
        raise ValueError(f"timestamp {text!r} has no time zone")
    return t.astimezone(UTC)


def parse_op(raw: dict) -> Op:
    """An Op from one listOperations / getOperation entry. A missing name,
    state or createTime is an error: decisions rest on all three, and a
    change in Earth Engine's response must fail loudly, never read as 'no
    export'."""
    meta = raw.get("metadata") or {}
    try:
        name, state, created = raw["name"], meta["state"], meta["createTime"]
    except KeyError as e:
        raise ValueError(f"Earth Engine operation without {e.args[0]}: {raw!r}") from None
    end = meta.get("endTime")
    eecu = meta.get("batchEecuUsageSeconds")
    return Op(
        name=name,
        state=state,
        description=meta.get("description", ""),
        create_time=parse_time(created),
        end_time=parse_time(end) if end else None,
        error=(raw.get("error") or {}).get("message"),
        eecu_seconds=float(eecu) if eecu is not None else None,
    )


def ops_for(description: str, listing: list[dict]) -> list[Op]:
    """The operations in a listOperations result that belong to this run,
    newest first. Retries share a description, so there may be several."""
    ops = [parse_op(raw) for raw in listing
           if (raw.get("metadata") or {}).get("description") == description]
    return sorted(ops, key=lambda o: o.create_time, reverse=True)


def op_record(op: Op | None) -> dict | None:
    """An operation, for handoff.json and the done-marker. eecu_seconds is
    what the export cost against the noncommercial quota."""
    if op is None:
        return None
    return {
        "name": op.name,
        "state": op.state,
        "create_time": op.create_time.isoformat(),
        "end_time": op.end_time.isoformat() if op.end_time else None,
        "eecu_seconds": op.eecu_seconds,
    }


# --- the decision -------------------------------------------------------------


class Action(StrEnum):
    DONE = "done"  # published, and the published tiles are current
    WAIT = "wait"  # an export is running
    START = "start"  # start an export
    RETRY = "retry"  # the last export failed: start another, and still alert
    PROCESS = "process"  # collect the staged export and build the artefacts
    REPACKAGE = "repackage"  # re-render the published download; no export
    FAIL = "fail"  # needs a person


#: Exit codes. RETRY exits 1 although it heals itself, so a failure Earth
#: Engine reported is never silent. PROCESS and REPACKAGE exit 0 here and fail
#: later if any step of the build does.
_EXIT = {Action.RETRY: 1, Action.FAIL: 1}


@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str
    #: The operation the decision rests on, if any.
    op: Op | None = None

    @property
    def exit_code(self) -> int:
        return _EXIT.get(self.action, 0)


def _stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M UTC")


def _retry_or_fail(newest: Op, ops: list[Op]) -> Decision:
    failed = sum(o.state in UNSUCCESSFUL for o in ops)
    said = newest.error or "no message"
    if failed < C.EXPORT_MAX_ATTEMPTS:
        return Decision(
            Action.RETRY,
            f"the export {newest.state} ({said}); starting attempt {failed + 1} "
            f"of {C.EXPORT_MAX_ATTEMPTS}",
            newest,
        )
    return Decision(
        Action.FAIL,
        f"attempts exhausted: {failed} exports of this run failed or were cancelled, "
        f"the last with: {said}. Fix the cause, then dispatch force_export",
        newest,
    )


def decide(
    run: RunId,
    *,
    ops: list[Op],
    staged_count: int,
    marker: dict | None,
    packager: str,
    now: datetime,
    force: bool = False,
) -> Decision:
    """What to do about `run` today. ROADMAP 3.2, 10.1.

    `ops` are this run's Earth Engine operations, newest first; `staged_count`
    is how many objects are under its prefix; `marker` is its done-marker or
    None; `packager` is packager_digest() for the manifest as it is now. The
    first rule that matches wins:

      1. force: refused while an export runs; otherwise START.
      2. An export is pending, running or cancelling: WAIT, or FAIL once it is
         older than EXPORT_MAX_HOURS. Never cancelled automatically.
      3. A marker: DONE if it was packaged as the manifest now asks, else
         REPACKAGE.
      4. Staged files, and the last export succeeded or has no record left:
         PROCESS. Earth Engine forgets old operations, and the staged files
         prove themselves complete by their geometry.
      5. The last export failed or was cancelled: RETRY, or FAIL after
         EXPORT_MAX_ATTEMPTS.
      6. The last export succeeded and nothing is staged: START if it ended
         longer ago than the bucket's lifecycle rule keeps files (it was
         never collected, and has been deleted); else FAIL, because Earth
         Engine wrote it somewhere this run does not look.
      7. An operation state this code does not know: FAIL.
      8. Nothing at all: START.

    Any active operation counts for rule 2, not only the newest: a second
    export of one run must never start beside the first.
    """
    newest = ops[0] if ops else None
    active = [o for o in ops if o.state in ACTIVE]

    if force:
        if active:
            op = active[0]
            return Decision(
                Action.FAIL,
                f"an export for this run is {op.state} ({op.name}); cancel it in the "
                f"Earth Engine task manager first",
                op,
            )
        return Decision(Action.START, "forced: starting a new export of this run", newest)

    if active:
        op = active[0]
        hours = (now - op.create_time).total_seconds() / 3600
        if hours <= C.EXPORT_MAX_HOURS:
            return Decision(Action.WAIT, f"the export is {op.state}, {hours:.1f} h old", op)
        return Decision(
            Action.FAIL,
            f"the export is stuck: {op.state} since {_stamp(op.create_time)}, longer than "
            f"EXPORT_MAX_HOURS ({C.EXPORT_MAX_HOURS} h). It is never cancelled "
            f"automatically; look at {op.name} in the Earth Engine task manager",
            op,
        )

    if marker is not None:
        if marker.get("packager") == packager:
            return Decision(Action.DONE, f"published; marker {run.marker}", newest)
        return Decision(
            Action.REPACKAGE,
            f"published as packager {marker.get('packager')}, and the manifest's legend, "
            f"citation or gate now make it {packager}",
            newest,
        )

    if staged_count > 0 and (newest is None or newest.state == SUCCEEDED):
        why = "the export succeeded" if newest else "no export record is left"
        return Decision(
            Action.PROCESS, f"{staged_count} staged object(s) under {run.prefix}, and {why}",
            newest,
        )

    if newest is None:
        return Decision(Action.START, "no export, staged files or marker for this run yet")

    if newest.state in UNSUCCESSFUL:
        return _retry_or_fail(newest, ops)

    if newest.state == SUCCEEDED:
        ended = newest.end_time or newest.create_time
        if now - ended > timedelta(days=C.STAGING_LIFECYCLE_DAYS):
            return Decision(
                Action.START,
                f"the export that succeeded at {_stamp(ended)} was never collected, and "
                f"the bucket's {C.STAGING_LIFECYCLE_DAYS}-day lifecycle rule has deleted it",
                newest,
            )
        return Decision(
            Action.FAIL,
            f"the export succeeded but nothing is under gs://{C.GCS_STAGING_BUCKET}/"
            f"{run.prefix}: wrong bucket, IAM or naming",
            newest,
        )

    return Decision(Action.FAIL, f"unknown Earth Engine state {newest.state!r}", newest)


# --- what the published tiles were packaged as ----------------------------------


def flood_layer(manifest: dict) -> dict:
    found = [l for l in manifest["layers"] if l["id"] == LAYER_ID]
    if len(found) != 1:
        raise ValueError(f"the manifest has {len(found)} layers with id {LAYER_ID!r}, not 1")
    return found[0]


def methods_url(layer: dict) -> str:
    """The methods page, linked from inside every download so a file found on
    its own leads back to how it was made."""
    return f"{C.REPO_URL}/blob/main/docs/methods/{layer['methods']}.md"


def packager_digest(manifest: dict, layer: dict, doc: dict | None = None) -> str:
    """Twelve hex digits naming everything, besides the exported numbers,
    that goes into the published tiles and the download's tags. ROADMAP 3.6.

    The done-marker records it. When it changes — a colour stop, the domain,
    the unit, the citation, the methods page, the promotion gate — the
    published files no longer say what the manifest says, and the next tick
    re-renders them from the published download, with no Earth Engine run.
    Titles and blurbs are not in it: they are in neither file. `doc` is the
    palettes file, data/palettes.json when None.
    """
    packaged = {
        "packager_version": C.RASTER_PACKAGER_VERSION,
        "render": palettes.render_contract(layer.get("palette"), layer.get("domain"), doc),
        "unit": layer.get("unit"),
        "scale": DISPLAY_SCALE,
        "min_zoom": C.TILE_MIN_ZOOM,
        "overview_min_valid_fraction": C.OVERVIEW_MIN_VALID_FRACTION,
        "citation": layer.get("citation"),
        "licence": C.DATA_LICENCE,
        "methods": methods_url(layer),
        "gate": publish.blocking_reasons(manifest, layer),
    }
    canonical = json.dumps(packaged, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:12]


# --- what the download says about itself ---------------------------------------------


def download_tags(
    manifest: dict,
    run: RunId,
    *,
    source_sha256: str,
    ee_operation: str | None,
    git_sha: str,
) -> dict[str, str]:
    """The tags written into the download COG. ROADMAP 3.8, 7.4.

    A GeoTIFF is copied, emailed and re-hosted without the page it came
    from, so the file itself says what its numbers are, under what licence,
    how to cite it — or that it cannot be cited yet — how it was made, and
    whether the layer has cleared the definition-of-done gate. The rest
    (SLMAP_PARAMS onwards) ties it to its run: the settings that made its
    pixels, the packaging it was tagged under, the digest of its numbers
    (which publish.py matches against the tiles), the Earth Engine export and
    the code.

    `ee_operation` is None when Earth Engine has forgotten the export: its
    files were collected all the same. The TIFFTAG_ values are ASCII, as TIFF
    requires.
    """
    layer = flood_layer(manifest)
    reasons = publish.blocking_reasons(manifest, layer)
    freq, n_obs = EXPORT.bands
    last_year = (date.fromisoformat(run.end) - timedelta(days=1)).year
    nodata = f"{C.EXPORT_NODATA:g}"
    return {
        "TIFFTAG_IMAGEDESCRIPTION": (
            f"Flood frequency, Sierra Leone, {run.period}, from Sentinel-1 radar. "
            f"Band 1 {freq.name}: {freq.units}; the share of valid observations in which "
            f"the pixel was water. The map shows it x{DISPLAY_SCALE:g} as a percentage; "
            f"this file does not. Band 2 {n_obs.name}: {n_obs.units} of valid observations. "
            f"{nodata} in both bands is no data, never zero: fewer than "
            f"{C.MIN_VALID_OBSERVATIONS} valid observations, permanent water (JRC "
            f"occurrence of {C.PERMANENT_WATER_MAX_OCCURRENCE}% or more), or outside "
            f"coverage."
        ),
        "TIFFTAG_COPYRIGHT": (
            f"{C.DATA_LICENCE}, Salone Watch. Contains modified Copernicus Sentinel data "
            f"{C.FLOOD_START[:4]}-{last_year}"
        ),
        "SLMAP_LAYER_ID": LAYER_ID,
        "SLMAP_PERIOD": run.period,
        "SLMAP_RUN": run.description,
        "SLMAP_LICENCE": C.DATA_LICENCE,
        "SLMAP_CITATION": (
            layer.get("citation")
            or f"none - not yet citable: unvalidated, held at {layer['status']}"
        ),
        "SLMAP_METHODS": methods_url(layer),
        "SLMAP_GATE": f"held: {'; '.join(reasons)}" if reasons else "cleared",
        "SLMAP_PARAMS": json.dumps(run.params, sort_keys=True, separators=(",", ":")),
        "SLMAP_PARAMS_HASH": run.params_hash,
        "SLMAP_PACKAGER": packager_digest(manifest, layer),
        "SLMAP_SOURCE_SHA256": source_sha256,
        "SLMAP_EE_OPERATION": ee_operation or "unknown: Earth Engine no longer lists it",
        "SLMAP_GIT_SHA": git_sha,
    }


# --- the outside world -------------------------------------------------------------


def ee_ops(description: str) -> list[Op]:
    """This run's operations from ee.data.listOperations(), newest first.

    Not ee.data.getTaskStatus: it is deprecated in earthengine-api 1.7.53, and
    it is keyed by task id, which nothing stores. The description is the key.
    """
    import ee

    return ops_for(description, ee.data.listOperations())


def count_staged(bucket, run: RunId) -> int:
    """How many objects are under the run's prefix. Counted, not checked:
    whether to start needs only to know that something is there."""
    return sum(1 for _ in bucket.list_blobs(prefix=run.prefix))


def read_marker(bucket, run: RunId) -> tuple[dict, int] | None:
    """The run's done-marker and its generation, or None if it has none.

    Read at the generation just listed, so a marker rewritten in between
    fails the read rather than mixing two versions.
    """
    blob = bucket.get_blob(run.marker)
    if blob is None:
        return None
    marker = json.loads(blob.download_as_bytes(if_generation_match=blob.generation))
    if not isinstance(marker, dict):
        raise ValueError(f"gs://{bucket.name}/{run.marker} is not a JSON object")
    return marker, blob.generation


class RunError(RuntimeError):
    """A step of a run cannot go on as things are. Raised before anything
    irreversible happens; the message says what to do instead."""


class MarkerConflict(RunError):
    """The done-marker is not at the generation a write expected: something
    else wrote or removed it after it was read."""


def _precondition_failed(e: BaseException) -> bool:
    # google.api_core's PreconditionFailed is HTTP 412, and so is the stand-in
    # pipeline/tests/fakes.py raises where google-api-core is not installed.
    return getattr(e, "code", None) == 412


def write_marker(bucket, name: str, marker: dict, generation: int) -> int:
    """Write the done-marker `name` only if it is still at `generation`, and
    return its new generation. ROADMAP 3.2.

    0 means only if there is none: the first publish of a run. A repackage
    passes the generation it read, so a marker that another run rewrote in
    the meantime is never overwritten blind. Either way a lost race raises
    MarkerConflict, loudly, rather than one run's record replacing another's.
    """
    blob = bucket.blob(name)
    body = json.dumps(marker, indent=2, sort_keys=True) + "\n"
    try:
        blob.upload_from_string(body, content_type="application/json",
                                if_generation_match=generation)
    except Exception as e:
        if _precondition_failed(e):
            expected = "absent" if generation == 0 else f"at generation {generation}"
            raise MarkerConflict(
                f"gs://{bucket.name}/{name} was expected {expected}, and is not: another run "
                f"wrote or removed it. Nothing was overwritten; look at the bucket before "
                f"running this again"
            ) from e
        raise
    return int(blob.generation)


def supersede_marker(bucket, run: RunId, now: datetime) -> str | None:
    """Move `run`'s done-marker to SUPERSEDED/<description>.<UTC time>.json,
    and return where it went; None if the run has none.

    For a forced export. While the marker is there every tick calls the run
    DONE, so the forced export would never be collected. It is moved, not
    deleted: it is the record of what was published, and its keys are what a
    hand rollback needs. Copied at the generation read and deleted at that
    generation, so a marker rewritten in between is neither lost nor moved
    half-way.
    """
    blob = bucket.get_blob(run.marker)
    if blob is None:
        return None
    data = blob.download_as_bytes(if_generation_match=blob.generation)
    dest = f"{SUPERSEDED}{run.description}.{now.astimezone(UTC):%Y%m%dT%H%M%SZ}.json"
    try:
        bucket.blob(dest).upload_from_string(data, content_type="application/json",
                                             if_generation_match=0)
        bucket.blob(run.marker).delete(if_generation_match=blob.generation)
    except Exception as e:
        if _precondition_failed(e):
            raise MarkerConflict(
                f"could not move gs://{bucket.name}/{run.marker} (generation {blob.generation}) "
                f"to {dest}: one of them changed while it was being moved. No export was "
                f"started"
            ) from e
        raise
    return dest


def clear_prefix(bucket, run: RunId) -> staging.Deleted:
    """Delete everything under the run's prefix, each object at the generation
    listed: the partial files of a failed export, or an export the lifecycle
    rule has not reaped yet, must never be merged with the next one's."""
    found = [(b.name, b.generation) for b in bucket.list_blobs(prefix=run.prefix)]
    return staging.delete_staged(bucket, found)


def http_fetch(url: str, dest: Path) -> None:
    """GET `url` into `dest`, a MiB at a time: a country COG is about a
    gigabyte. A file at `dest` is always whole."""
    import urllib.request

    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "slmap-pipeline"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, part.open("wb") as f:
            shutil.copyfileobj(response, f, 1 << 20)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def live_flood_layer(fetch: Callable[[str, Path], None], base: str, dest: Path) -> dict:
    """The flood layer of the manifest readers get now, `${base}/manifest.json`,
    fetched into `dest`. Whatever goes wrong — the fetch, the JSON, a manifest
    without exactly one flood layer — raises; each caller says what that
    means for it."""
    fetch(f"{base}/manifest.json", dest)
    return flood_layer(json.loads(Path(dest).read_text()))


def _cdn_base(why: str) -> str:
    """CDN_BASE without its trailing slash, or a RunError saying `why` it
    was needed: the placeholder and anything not https:// name nothing a
    reader could fetch."""
    base = C.CDN_BASE.strip().rstrip("/")
    if base == publish.PLACEHOLDER_CDN or not base.startswith("https://"):
        raise RunError(
            f"{why} from CDN_BASE, which is {C.CDN_BASE!r}. Set CDN_BASE to the R2 "
            f"bucket's custom domain"
        )
    return base


def current_git_sha() -> str:
    """The commit this code is, written into every artefact: GITHUB_SHA in
    Actions, else git's answer, else 'unknown'."""
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        done = subprocess.run(["git", "-C", str(C.ROOT), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    sha = done.stdout.strip()
    return sha if done.returncode == 0 and sha else "unknown"


def run_url() -> str | None:
    """The workflow run's page, in Actions; None elsewhere."""
    parts = [os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY",
                                         "GITHUB_RUN_ID")]
    if not all(parts):
        return None
    server, repo, run_id = parts
    return f"{server}/{repo}/actions/runs/{run_id}"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _no_earth_engine(*_args):
    raise RunError("finalize talks to the staging bucket only, never to Earth Engine")


@dataclass
class Services:
    """What a command needs from outside this process. connect() builds the
    real one; the tests build one from pipeline/tests/fakes.py."""

    bucket: Any
    ops: Callable[[str], list[Op]]
    start_export: Callable[[RunId], str]
    now: Callable[[], datetime] = _utcnow
    #: GET a URL into a file: how REPACKAGE fetches the published download.
    fetch: Callable[[str, Path], None] = http_fetch
    #: How --wait-minutes waits between questions to Earth Engine.
    sleep: Callable[[float], None] = time.sleep
    git_sha: Callable[[], str] = current_git_sha


def connect(*, earth_engine: bool = True) -> Services:
    """Credentials, Earth Engine and the staging bucket, live. finalize needs
    the bucket only, and does not initialise Earth Engine."""
    if earth_engine:
        # Earth Engine's client first: a machine without it is told so before
        # it is sent looking for credentials it could not use.
        import ee  # noqa: F401

    creds = gcp.credentials()
    if not earth_engine:
        return Services(bucket=gcp.staging_bucket(creds), ops=_no_earth_engine,
                        start_export=_no_earth_engine)
    gcp.init_ee(creds)
    return Services(
        bucket=gcp.staging_bucket(creds),
        ops=ee_ops,
        start_export=lambda run: wofs.start_export(run, creds),
    )


# --- one tick: observe, decide, act ---------------------------------------------------


@dataclass(frozen=True)
class Observed:
    """What decide() is given about a run: its operations, newest first; how
    many objects are under its prefix; its done-marker and that marker's
    generation."""

    ops: list[Op]
    staged_count: int
    marker: dict | None = None
    marker_generation: int | None = None


def observe(services: Services, run: RunId) -> Observed:
    # Operations first. An export that finishes between two reads is then
    # seen running (WAIT) rather than finished with nothing staged (FAIL).
    ops = services.ops(run.description)
    staged = count_staged(services.bucket, run)
    found = read_marker(services.bucket, run)
    return Observed(ops, staged, *(found or (None, None)))


@dataclass
class Tick:
    """One command's run, what it decided and what it did: the step summary,
    the workflow outputs and handoff.json are all written from this."""

    services: Services
    run: RunId
    manifest: dict
    packager: str
    #: publish.blocking_reasons for the layer: why it is held, if it is.
    gate: list[str]
    force: bool = False
    dry_run: bool = False
    observed: Observed | None = None
    decisions: list[Decision] = field(default_factory=list)
    #: Earth Engine task ids this tick started. Never more than one.
    started: list[str] = field(default_factory=list)
    staged_files: int | None = None
    staged_bytes: int | None = None
    qc: dict | None = None
    #: What was moved into pipeline/out/: {rel: {sha256, bytes}}.
    artefacts: dict[str, dict] = field(default_factory=dict)
    swept: int | None = None
    built: bool = False
    error: list[str] = field(default_factory=list)

    @property
    def decision(self) -> Decision | None:
        return self.decisions[-1] if self.decisions else None

    @property
    def layer(self) -> dict:
        return flood_layer(self.manifest)


def new_tick(services: Services, *, canary: bool = False, nonce: str = "",
             force: bool = False, dry_run: bool = False) -> Tick:
    """The run due today and the manifest as it is now. The packager digest
    is taken once, here, so the tiles rendered and the marker written later
    in the same tick can never disagree about it."""
    run = expected_run(services.now().date(), canary=canary, nonce=nonce)
    manifest = publish.load()
    layer = flood_layer(manifest)
    return Tick(services, run, manifest, packager_digest(manifest, layer),
                publish.blocking_reasons(manifest, layer), force=force, dry_run=dry_run)


def decide_now(tick: Tick, *, force: bool) -> Decision:
    tick.observed = o = observe(tick.services, tick.run)
    return decide(tick.run, ops=o.ops, staged_count=o.staged_count, marker=o.marker,
                  packager=tick.packager, now=tick.services.now(), force=force)


def _note(tick: Tick, decision: Decision) -> Decision:
    tick.decisions.append(decision)
    print(f"  decision             {decision.action.upper()}: {decision.reason}")
    if decision.action == Action.FAIL:
        print(f"FAIL: {decision.reason}", file=sys.stderr)
    return decision


def execute(tick: Tick, decision: Decision) -> None:
    """Do what `decision` says. WAIT and FAIL have nothing to do: the
    decision's reason and exit code are the whole of them."""
    run_it = {
        Action.START: execute_start,
        Action.RETRY: execute_start,
        Action.PROCESS: execute_process,
        Action.REPACKAGE: execute_repackage,
        Action.DONE: execute_done,
    }.get(decision.action)
    if run_it is not None:
        run_it(tick, decision)


# --- the executors ---------------------------------------------------------------------


def execute_start(tick: Tick, decision: Decision) -> None:
    """START and RETRY: clear the run's prefix, then start its export.
    ROADMAP 3.2.

    decide() says START or RETRY only when no export of the run is active, so
    nothing can be writing under the prefix while it is cleared. Each object
    is deleted at the generation listed; one rewritten in between means
    something is writing there after all, and no export is started. A forced
    start first moves the done-marker aside (supersede_marker). RETRY exits 1
    after starting the next attempt, so a failure Earth Engine reported is
    never silent. A dry run says what it would do and does none of it.
    """
    run, bucket = tick.run, tick.services.bucket
    if tick.dry_run:
        aside = ("move the done-marker aside, "
                 if tick.force and tick.observed and tick.observed.marker is not None else "")
        print(f"  dry run              would {aside}clear {count_staged(bucket, run)} object(s) "
              f"under {run.prefix} and start an export; did neither")
        return
    if tick.force:
        moved = supersede_marker(bucket, run, tick.services.now())
        if moved:
            print(f"  marker superseded    gs://{bucket.name}/{run.marker} -> {moved}")
    cleared = clear_prefix(bucket, run)
    if cleared.deleted:
        print(f"  cleared              {len(cleared.deleted)} object(s) under {run.prefix}")
    if cleared.kept:
        raise RunError(
            f"{len(cleared.kept)} object(s) under gs://{bucket.name}/{run.prefix} were rewritten "
            f"while the prefix was being cleared: something is writing there although no "
            f"export of this run is listed. No export was started"
        )
    task_id = tick.services.start_export(run)
    tick.started.append(task_id)
    print(f"  export started       {task_id} -> gs://{C.GCS_STAGING_BUCKET}/{run.prefix}")


def execute_done(tick: Tick, decision: Decision) -> None:
    """DONE: delete whatever is still under the prefix. A finalize that wrote
    the marker and then failed to delete leaves the staged export behind;
    the marker proves it was published, so it is safe to remove now."""
    left = tick.observed.staged_count if tick.observed else 0
    if not left:
        return
    if tick.dry_run:
        print(f"  dry run              would sweep {left} leftover object(s) under "
              f"{tick.run.prefix}; did not")
        return
    swept = clear_prefix(tick.services.bucket, tick.run)
    tick.swept = len(swept.deleted)
    print(f"  swept                {tick.swept} leftover object(s) under {tick.run.prefix}")


def execute_process(tick: Tick, decision: Decision) -> None:
    """PROCESS: the staged export to the two files publish.py uploads.
    ROADMAP 3.2, 3.6, 7.4.

    In this order, and each step only if every one before it passed:

      1. list the staged objects (staging.list_staged: Earth Engine's files
         and nothing else, none older than the export), download exactly
         those generations, prove they tile one grid, merge them, and check
         every pixel (flood/qc.py);
      2. write the download COG in config.WORK, tagged with what it is;
      3. render the tiles from that COG, in config.WORK, and read every one
         of them back (rastertiles.verify_tiles);
      4. only then move both into config.OUT, the download first: alone it
         is refused by publish.py, so a move cut short can never publish
         tiles without their download;
      5. write handoff.json for publish and finalize.

    Nothing is deleted from the bucket here. A check that fails leaves the
    staged export where it is, so a fix to this code never costs a
    re-export; finalize deletes it once the artefacts are published.
    """
    run, bucket = tick.run, tick.services.bucket
    _refuse_flood_in_out()
    objs = staging.list_staged(bucket, run, decision.op)
    if not objs:
        raise RunError(
            f"nothing is staged under gs://{bucket.name}/{run.prefix} any more, though it was "
            f"a moment ago. Nothing was built; the next tick decides again"
        )
    tick.staged_files, tick.staged_bytes = len(objs), sum(o.size for o in objs)
    print(f"  collecting           {len(objs)} staged file(s), {tick.staged_bytes:,} bytes")

    work = _fresh_work(run)
    paths = staging.download(bucket, objs, work / "staged")
    merged = staging.merge(staging.inspect_tiles(paths, EXPORT), work / "merged.tif", EXPORT)
    from flood import qc  # numpy: imported only when there is an export to check

    try:
        report = qc.verify(merged, run)
    except staging.ExportInvalid as e:
        if e.report is not None:
            tick.qc = e.report.as_dict()
        raise
    tick.qc = report.as_dict()
    source = staging.data_digest(merged)
    op = decision.op
    built = _package(tick, merged, work, source_sha256=source,
                     ee_operation=op.name if op else None)
    _deliver(tick, built, work, action=Action.PROCESS, source_sha256=source,
             staged=[{"name": o.name, "generation": o.generation} for o in objs],
             ee_operation=op_record(op), qc=tick.qc, marker_generation=None)


def execute_repackage(tick: Tick, decision: Decision) -> None:
    """REPACKAGE: re-render the published layer from its published download,
    with no Earth Engine run. ROADMAP 3.6.

    The marker's packager digest no longer matches the manifest: a colour
    stop, the domain, the unit, the citation, the methods page or the gate
    has changed since the layer was published, so the tiles' colours or the
    download's tags no longer say what the manifest says. The download COG
    is fetched from CDN_BASE, and must be byte for byte the file the marker
    recorded and hold exactly the numbers it recorded; it is then re-tagged
    (its numbers unchanged, which write_download_cog proves), the tiles are
    rendered from it and read back, and both are handed on as PROCESS hands
    them on. finalize then rewrites the marker at the generation read here.

    Needs the CDN: with the placeholder, or a download that cannot be
    fetched or is not what the marker says, it fails and says to dispatch
    force_export, which re-exports the run instead.

    And only while the live manifest still names this run's files. A run
    rolled back by hand (docs/runbook.md) keeps its done-marker, so without
    this the next legend, citation or methods edit would re-tag the
    rolled-back data and put it live again, and the tick would go green.
    """
    run = tick.run
    marker, generation = tick.observed.marker, tick.observed.marker_generation
    _refuse_flood_in_out()
    key, want_sha, source = _published_download(marker, run)
    try:
        base = _cdn_base("repackaging fetches the live manifest and the published download")
    except RunError as e:
        raise RunError(f"{e}, or dispatch force_export to export the run again") from None

    work = _fresh_work(run)
    try:
        live = live_flood_layer(tick.services.fetch, base, work / "manifest.json")
    except Exception as e:
        raise RunError(
            f"could not read the live manifest {base}/manifest.json ({type(e).__name__}: {e}); "
            f"repackaging needs it, to know the run it would re-render is still the one "
            f"readers are on"
        ) from e
    keys = marker.get("keys") if isinstance(marker.get("keys"), dict) else {}
    tiles_key = keys.get(TILES_REL)
    live_downloads = [d.get("url") for d in live.get("downloads") or [] if isinstance(d, dict)]
    if live.get("url") != tiles_key or live_downloads != [key]:
        raise RunError(
            f"the live manifest names {live.get('url')!r} and {live_downloads}, not this run's "
            f"{tiles_key!r} and [{key!r}]: it was rolled back or replaced. Nothing was built; "
            f"dispatch force_export to publish this run again"
        )

    fetched = work / "published.tif"
    url = f"{base}/{key}"
    print(f"  fetching             {url}")
    try:
        tick.services.fetch(url, fetched)
    except Exception as e:
        raise RunError(
            f"could not fetch the published download {url} ({type(e).__name__}: {e}). "
            f"Repackaging needs it; if it is gone from R2, dispatch force_export"
        ) from e
    got = publish.sha256_of(fetched)
    if got != want_sha:
        raise RunError(
            f"{url} has sha256 {got}, but the done-marker recorded {want_sha}: it is not the "
            f"file that was published. Nothing was built; dispatch force_export"
        )
    digest = staging.data_digest(fetched)
    if digest != source:
        raise RunError(
            f"{url} holds numbers with digest {digest}, but the done-marker recorded {source}. "
            f"Nothing was built; dispatch force_export"
        )
    ee_operation = marker.get("ee_operation") if isinstance(marker.get("ee_operation"),
                                                            dict) else None
    built = _package(tick, fetched, work, source_sha256=digest,
                     ee_operation=(ee_operation or {}).get("name"))
    _deliver(tick, built, work, action=Action.REPACKAGE, source_sha256=digest, staged=[],
             ee_operation=ee_operation, qc=marker.get("qc"), marker_generation=generation)


def _published_download(marker: dict, run: RunId) -> tuple[str, str, str]:
    """(key, sha256, source digest) of the download a done-marker says was
    published."""
    keys = marker.get("keys") if isinstance(marker.get("keys"), dict) else {}
    arts = marker.get("artefacts") if isinstance(marker.get("artefacts"), dict) else {}
    entry = arts.get(DOWNLOAD_REL) if isinstance(arts.get(DOWNLOAD_REL), dict) else {}
    key, sha, source = keys.get(DOWNLOAD_REL), entry.get("sha256"), marker.get("source_sha256")
    if not (isinstance(key, str) and key and all(
            isinstance(v, str) and publish._SHA256.fullmatch(v) for v in (sha, source))):
        raise RunError(
            f"the done-marker {run.marker} does not say which download was published (its "
            f"keys, artefacts and source_sha256), so there is nothing to repackage from. "
            f"Dispatch force_export"
        )
    return key, sha, source


def _package(tick: Tick, source: Path, work: Path, *, source_sha256: str,
             ee_operation: str | None) -> dict[str, Path]:
    """The download COG and the tiles, from `source`, in `work`, checked.
    Returned download first, the order they are moved into config.OUT."""
    import rasterio

    run, layer, git_sha = tick.run, tick.layer, tick.services.git_sha()
    tags = download_tags(tick.manifest, run, source_sha256=source_sha256,
                         ee_operation=ee_operation, git_sha=git_sha)
    if tags["SLMAP_PACKAGER"] != tick.packager:
        raise RunError(
            f"the packager digest moved from {tick.packager} to {tags['SLMAP_PACKAGER']} "
            f"during this tick: data/palettes.json or the manifest changed under it"
        )
    cog = staging.write_download_cog(source, work / DOWNLOAD_REL, tags)
    with rasterio.open(cog) as src:
        pixel = src.transform.a
    spec = rastertiles.spec_for(tick.manifest, LAYER_ID, pixel, scale=DISPLAY_SCALE)
    meta = rastertiles.TileMeta(
        period=run.period, params_hash=run.params_hash, source_sha256=source_sha256,
        packager=tick.packager, gate=tags["SLMAP_GATE"], ee_operation=ee_operation,
        git_sha=git_sha, attribution=rastertiles.attribution(CREDIT, layer.get("citation")),
    )
    tiles = work / TILES_REL
    report = rastertiles.render(cog, tiles, spec, meta)
    verified = rastertiles.verify_tiles(tiles, spec, report, cog)
    print(f"  tiles                {verified.tiles} tiles, z{spec.minzoom}-{spec.maxzoom}, "
          f"{verified.samples} pixels re-derived independently")
    return {DOWNLOAD_REL: cog, TILES_REL: tiles}


def _deliver(tick: Tick, built: dict[str, Path], work: Path, *, action: Action,
             source_sha256: str, staged: list[dict], ee_operation: dict | None,
             qc: dict | None, marker_generation: int | None) -> None:
    """Move the checked artefacts into config.OUT and write handoff.json."""
    tick.artefacts = _move_into_out(built)
    path = write_handoff({
        "schema": HANDOFF_SCHEMA,
        "action": str(action),
        "dry_run": tick.dry_run,
        "run": tick.run.record(),
        "marker_generation": marker_generation,
        "staged": staged,
        "ee_operation": ee_operation,
        "source_sha256": source_sha256,
        "packager": tick.packager,
        "qc": qc,
        "artefacts": tick.artefacts,
        "git_sha": tick.services.git_sha(),
        "run_url": run_url(),
        "built_at": tick.services.now().astimezone(UTC).isoformat(timespec="seconds"),
    })
    tick.built = True
    shutil.rmtree(work, ignore_errors=True)
    for rel, a in tick.artefacts.items():
        print(f"  built                {rel}  {a['bytes']:,} bytes  sha256 {a['sha256'][:16]}")
    print(f"  handoff              {path}")


def _flood_files_in_out() -> list[str]:
    if not C.OUT.is_dir():
        return []
    return sorted(p.relative_to(C.OUT).as_posix() for p in C.OUT.rglob("*")
                  if p.is_file() and p.name.partition(".")[0] == LAYER_ID)


def _refuse_flood_in_out() -> None:
    clash = _flood_files_in_out()
    if clash:
        raise RunError(
            f"{C.OUT} already holds {clash}: flood artefacts from an earlier step or run. "
            f"Building this run's beside them would publish two runs as one; remove them "
            f"first"
        )


def _fresh_work(run: RunId) -> Path:
    """This run's scratch directory under config.WORK, emptied: files left by
    an earlier attempt must never be mistaken for this one's."""
    work = C.WORK / run.description
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    return work


def _move(src: Path, dst: Path) -> None:
    try:
        os.replace(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        # config.WORK on another filesystem ($RUNNER_TEMP): copy beside the
        # destination, then rename, so a half-copied file never has its name.
        # The leading dot keeps publish.py from seeing it.
        part = dst.with_name(f".{dst.name}.part")
        try:
            shutil.copyfile(src, part)
            os.replace(part, dst)
        finally:
            part.unlink(missing_ok=True)
        Path(src).unlink()


def _move_into_out(built: dict[str, Path]) -> dict[str, dict]:
    _refuse_flood_in_out()
    for rel, src in built.items():
        dst = C.OUT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        _move(src, dst)
    return {rel: {"sha256": publish.sha256_of(C.OUT / rel), "bytes": (C.OUT / rel).stat().st_size}
            for rel in built}


# --- the handoff, and finalize -------------------------------------------------------


def write_handoff(record: dict) -> Path:
    """config.HANDOFF/handoff.json: what the job that built the artefacts
    tells the job that publishes them and the one that finalizes. Schema
    HANDOFF_SCHEMA:

      action             process or repackage
      dry_run            true if nothing may be published from it
      run                description, period, end, params, params_hash,
                         canary, prefix, marker
      marker_generation  the marker a repackage replaces; null otherwise
      staged             [{name, generation}]: exactly what was collected,
                         and all that finalize deletes
      ee_operation       {name, state, create_time, end_time, eecu_seconds}
      source_sha256      staging.data_digest of the download's numbers
      packager           packager_digest when it was built
      qc                 flood/qc.py's QCReport
      artefacts          {path under pipeline/out/: {sha256, bytes}}
      git_sha, run_url   the code, and the workflow run
      built_at           when the artefacts were built, UTC: check-publishable
                         refuses them once a later publish is live
    """
    path = C.HANDOFF / "handoff.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    os.replace(part, path)
    return path


def load_handoff(path: Path) -> dict:
    """handoff.json, refused unless it is exactly what write_handoff writes.

    It crosses from one job to another as a workflow artifact, and finalize
    deletes the objects it names and writes the marker it names. So every
    name must be this layer's: the staged objects under the run's own prefix,
    the marker at the run's own marker, and nothing else.
    """
    try:
        h = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise RunError(f"cannot read the handoff {path}: {e}") from e
    if not isinstance(h, dict) or h.get("schema") != HANDOFF_SCHEMA:
        raise RunError(f"{path} is not a schema {HANDOFF_SCHEMA} handoff")

    problems = []
    action = h.get("action")
    if action not in (Action.PROCESS, Action.REPACKAGE):
        problems.append(f"action {action!r} built nothing to finalize")
    if not isinstance(h.get("dry_run"), bool):
        problems.append("dry_run is not true or false")
    run = h.get("run") if isinstance(h.get("run"), dict) else {}
    description = run.get("description")
    if not isinstance(description, str) or not _DESCRIPTION.fullmatch(description):
        problems.append(f"run description {description!r} is not one this pipeline names")
    elif not isinstance(run.get("canary"), bool):
        problems.append("run.canary is not true or false")
    else:
        prefix = f"{'canary/flood' if run['canary'] else 'flood'}/{description}/"
        if run.get("prefix") != prefix:
            problems.append(f"run prefix {run.get('prefix')!r} is not {prefix!r}")
        if run.get("marker") != marker_name(description):
            problems.append(f"run marker {run.get('marker')!r} is not "
                            f"{marker_name(description)!r}")
        staged = h.get("staged")
        if not isinstance(staged, list):
            problems.append("staged is not a list")
        else:
            for s in staged:
                name = s.get("name") if isinstance(s, dict) else None
                gen = s.get("generation") if isinstance(s, dict) else None
                if not (isinstance(name, str) and name.startswith(prefix)
                        and isinstance(gen, int) and not isinstance(gen, bool)):
                    problems.append(f"staged object {s!r} is not a generation under {prefix}")
    arts = h.get("artefacts")
    if not (isinstance(arts, dict) and set(arts) == {TILES_REL, DOWNLOAD_REL} and all(
            isinstance(a, dict) and isinstance(a.get("sha256"), str)
            and publish._SHA256.fullmatch(a["sha256"]) for a in arts.values())):
        problems.append(f"artefacts must be {TILES_REL} and {DOWNLOAD_REL}, each with a sha256")
    if action == Action.REPACKAGE and not (isinstance(h.get("marker_generation"), int)
                                           and h["marker_generation"] > 0):
        problems.append("a repackage handoff has no marker_generation to replace")
    if not isinstance(h.get("packager"), str) or not h["packager"]:
        problems.append("packager is missing")
    try:
        parse_time(h.get("built_at"))
    except (TypeError, ValueError):
        problems.append(f"built_at {h.get('built_at')!r} is not a UTC timestamp")
    if problems:
        raise RunError(f"{path} cannot be finalized: " + "; ".join(problems))
    return h


def finalize(services: Services, handoff: Path) -> int:
    """After publish.py has published the artefacts in `handoff`: write the
    done-marker, then delete the staged export they were built from.
    ROADMAP 3.2.

    The marker is the handoff plus the content keys publish.py gave the
    artefacts (publish.content_key of the same sha256) and when. It is
    written only if absent, or, for a repackage, only if still at the
    generation the tick read, so a lost race fails loudly. It comes first: if
    the deletes then fail, the next tick is DONE and sweeps them.

    A canary publishes nothing and writes no marker; its staged export is
    deleted. A dry run's handoff is refused: nothing was published, so no
    marker may say it was. So is a run that is no longer the run due, as
    after 'Re-run failed jobs' on a run from before the month turned: no
    tick will look at its marker again, and writing one would record a
    superseded month as the published one.
    """
    h = load_handoff(handoff)
    run, bucket = h["run"], services.bucket
    print(f"Finalizing {run['description']} ({h['action']})")
    if run["canary"]:
        print("  canary               nothing was published, so no done-marker")
    elif h["dry_run"]:
        raise RunError(
            f"{handoff} is from a dry run: nothing was published, so no done-marker may say "
            f"it was. Nothing was written or deleted"
        )
    elif run["description"] != (due := expected_run(services.now().date())).description:
        raise RunError(
            f"{run['description']} is no longer the run due (today that is "
            f"{due.description}), so no done-marker is written for it. Nothing was written or "
            f"deleted; the bucket's lifecycle rule removes its staged export. If this run's "
            f"publish went live after a later one's, see docs/runbook.md, 'Re-run a failed "
            f"month'"
        )
    else:
        marker = {
            **h,
            "keys": {rel: publish.content_key(rel, a["sha256"])
                     for rel, a in sorted(h["artefacts"].items())},
            "published_at": services.now().astimezone(UTC).isoformat(timespec="seconds"),
        }
        generation = h["marker_generation"] if h["action"] == Action.REPACKAGE else 0
        written = write_marker(bucket, run["marker"], marker, generation)
        print(f"  marker               gs://{bucket.name}/{run['marker']} "
              f"(generation {written})")
    deleted = staging.delete_staged(bucket, [(s["name"], s["generation"]) for s in h["staged"]])
    print(f"  staged objects       {len(deleted.deleted)} deleted, {len(deleted.gone)} already "
          f"gone, {len(deleted.kept)} kept (rewritten since they were collected)")
    return 0


def check_publishable(handoff: Path, *, fetch: Callable[[str, Path], None] = http_fetch,
                      now: Callable[[], datetime] = _utcnow) -> int:
    """Before publish.py runs for real: refuse artefacts a later run has
    overtaken. ROADMAP 3.2.

    'Re-run failed jobs' on an older flood.yml run re-runs its publish job
    on that run's commit and artefacts. By then the next daily tick has
    usually built and published again, often a later month. publish.py
    would put the older artefacts, and the older commit's manifest, back
    live, and nothing after would notice: the later run's done-marker keeps
    every tick DONE, and `updated` is fresh, so the watchdog sees nothing
    stale. So this exits 1 when

      - the handoff's run is no longer the run due today: a month has turned,
        or a setting that names the run has changed; or
      - the live manifest's flood layer was published after this handoff was
        built, and not with this handoff's tiles. The same tiles change
        nothing if published again: this run's own publish went live and is
        being retried, or a later tick of the same commit built the same
        bytes.

    Keyless: it reads the public live manifest from CDN_BASE, so the publish
    job runs it before the R2 keys are used. No live manifest at all (HTTP
    404) means nothing has been published, so nothing later can have been.
    On exit 1, do nothing: the next tick builds and publishes the run due.
    """
    h = load_handoff(handoff)
    run = h["run"]
    print(f"Checking {run['description']} ({h['action']}) is still the one to publish")
    if run["canary"]:
        raise RunError(f"{handoff} is a canary's, and a canary is never published")
    due = expected_run(now().date())
    if run["description"] != due.description:
        raise RunError(
            f"{run['description']} is no longer the run due: today that is {due.description}. "
            f"Publishing it would put older data live. Do nothing: the next tick builds and "
            f"publishes the run due"
        )
    base = _cdn_base("this check reads the live manifest")
    built_at = parse_time(h["built_at"])
    with tempfile.TemporaryDirectory() as tmp:
        try:
            live = live_flood_layer(fetch, base, Path(tmp) / "manifest.json")
        except Exception as e:
            if getattr(e, "code", None) == 404:
                print(f"  live manifest        none at {base}/manifest.json: nothing has been "
                      f"published, so nothing later can have been")
                return 0
            raise RunError(
                f"could not read the live manifest {base}/manifest.json ({type(e).__name__}: "
                f"{e}): without it there is no knowing whether a later run is live. Nothing "
                f"was published"
            ) from e
    ours = publish.content_key(TILES_REL, h["artefacts"][TILES_REL]["sha256"])
    if live.get("url") == ours:
        print(f"  live manifest        already names this run's tiles {ours}: publishing "
              f"them again changes no data")
        return 0
    updated = live.get("updated")
    if updated:
        try:
            published = parse_time(updated)
        except (TypeError, ValueError) as e:
            raise RunError(f"the live manifest's {LAYER_ID} has updated={updated!r}, not a "
                           f"timestamp. Nothing was published") from e
        if published > built_at:
            raise RunError(
                f"a later run has published since this one was built: the live {LAYER_ID} is "
                f"{live.get('url')!r}, published {updated}, and this run was built at "
                f"{h['built_at']}. Publishing it would put older data live. Do nothing: the "
                f"next tick redoes what is due"
            )
    print(f"  live manifest        {LAYER_ID} last published {updated or 'never'}, before this "
          f"run was built ({h['built_at']}): nothing later is live")
    return 0


# --- what a tick reports ---------------------------------------------------------------


def outputs(tick: Tick) -> dict[str, str]:
    """The tick job's outputs, which decide whether publish and finalize run."""
    d = tick.decision
    return {
        "action": str(d.action) if d else str(Action.FAIL),
        "built": "true" if tick.built else "false",
        "canary": "true" if tick.run.canary else "false",
        "description": tick.run.description,
    }


def _cell(value) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _number(v, fmt: str) -> str:
    return "n/a" if v is None else format(v, fmt)


def _qc_line(qc: dict) -> str:
    return (
        f"valid {_number(qc.get('valid_fraction'), '.1%')} of "
        f"{_number(qc.get('pixels'), ',')} px; frequency mean "
        f"{_number(qc.get('frequency_mean'), '.3f')} (min {_number(qc.get('frequency_min'), 'g')}, "
        f"max {_number(qc.get('frequency_max'), 'g')}); share_high "
        f"{_number(qc.get('share_high'), '.1%')}; n_obs p5/p50/p95 "
        f"{qc.get('n_obs_p5')}/{qc.get('n_obs_p50')}/{qc.get('n_obs_p95')}; max f x n residual "
        f"{_number(qc.get('max_residual'), '.2e')}"
    )


def summary_markdown(tick: Tick) -> str:
    """The step summary: what was decided and why, what it cost, what was
    built, and whether the layer is held. The EECU and bytes rows are how the
    staging hop's cost gets measured (docs/hosting.md)."""
    run, d = tick.run, tick.decision
    rows = [
        ("Run", f"`{run.description}`"),
        ("Period", f"{run.period} (to {run.end}, exclusive)"),
        ("Params hash", f"`{run.params_hash}`"),
    ]
    rows += [("Decision", f"**{x.action.upper()}**: {x.reason}") for x in tick.decisions]
    op = next((x.op for x in reversed(tick.decisions) if x.op is not None), None)
    if op is not None:
        cost = (f"{op.eecu_seconds / 3600:.2f} EECU-hours" if op.eecu_seconds is not None
                else "EECU not reported")
        rows.append(("Earth Engine", f"`{op.name}` {op.state}, {cost}"))
    rows += [("Export started", f"`{t}`") for t in tick.started]
    if tick.staged_files is not None:
        rows.append(("Staged", f"{tick.staged_files} file(s), {tick.staged_bytes:,} bytes "
                               f"downloaded"))
    if tick.swept is not None:
        rows.append(("Swept", f"{tick.swept} leftover object(s)"))
    if tick.qc:
        rows.append(("QC", _qc_line(tick.qc)))
    rows += [("Artefact", f"`{rel}` {a['bytes']:,} bytes, sha256 `{a['sha256'][:16]}`")
             for rel, a in tick.artefacts.items()]
    layer = tick.layer
    rows.append(("Gate", f"HELD at {layer['status']}: " + "; ".join(tick.gate) if tick.gate
                 else "cleared: publish.py may promote the layer to ready"))
    if tick.error:
        rows.append(("Error", "; ".join(tick.error)))
    title = f"### Flood frequency: {(d.action if d else Action.FAIL).upper()}"
    title += " (canary)" if run.canary else ""
    title += " (dry run)" if tick.dry_run else ""
    return "\n".join([title, "", "| | |", "|---|---|",
                      *(f"| {k} | {_cell(v)} |" for k, v in rows), "", ""])


def _report(tick: Tick, github_output: Path | None, summary: Path | None) -> None:
    if github_output is not None:
        with Path(github_output).open("a") as f:
            for k, v in outputs(tick).items():
                f.write(f"{k}={_cell(v)}\n")
    if summary is not None:
        with Path(summary).open("a") as f:
            f.write(summary_markdown(tick))


#: Failures a person can act on from the message alone: no traceback.
KNOWN_ERRORS = (RunError, gcp.CredentialsError, staging.StagingError, rastertiles.TilesInvalid,
                rastertiles.SpecError, rastertiles.DomainError, palettes.PaletteError)


def _problems(e: BaseException) -> list[str]:
    return list(getattr(e, "problems", None) or [str(e)])


def _print_failure(e: BaseException) -> None:
    print(f"\nFAILED ({type(e).__name__}):", file=sys.stderr)
    for p in _problems(e):
        print(f"  - {p}", file=sys.stderr)
    if isinstance(e, staging.StagingError):
        print("  The staged export is kept: once the cause is fixed, the next tick collects it "
              "again without a new export.", file=sys.stderr)


def _print_header(tick: Tick) -> None:
    run = tick.run
    print(f"Flood frequency, {C.FLOOD_START} -> {run.end} (exclusive)"
          + (" - canary" if run.canary else ""))
    print(f"  run                  {run.description}")
    print(f"  water threshold      {C.S1_WATER_THRESHOLD_DB} dB")
    print(f"  min valid obs        {C.MIN_VALID_OBSERVATIONS}")
    if tick.dry_run:
        print("  dry run              nothing will be started, deleted or marked")


# --- commands -----------------------------------------------------------------


def wait_for(tick: Tick, minutes: int) -> None:
    """Ask Earth Engine every POLL_SECONDS, for up to `minutes`, until no
    export of the run is pending, running or cancelling."""
    polls = math.ceil(minutes * 60 / POLL_SECONDS)
    for i in range(polls):
        active = [o for o in tick.services.ops(tick.run.description) if o.state in ACTIVE]
        if not active:
            return
        if i % 10 == 0:
            print(f"  waiting              {active[0].state}; asking every {POLL_SECONDS} s, "
                  f"for up to {minutes} min")
        tick.services.sleep(POLL_SECONDS)


def _after_waiting(tick: Tick, again: Decision, minutes: int) -> Decision:
    """The decision after --wait-minutes, held to what waiting was for."""
    if again.action == Action.WAIT:
        # Whoever passed --wait-minutes asked for a result in that time: an
        # export still running at the end of it is a failure to report, not a
        # quiet green run with nothing built.
        return Decision(Action.FAIL, f"waited {minutes} min (--wait-minutes) and still: "
                                     f"{again.reason}", again.op)
    if again.action in (Action.START, Action.RETRY) and tick.started:
        return Decision(
            Action.FAIL,
            f"after waiting the decision is {again.action.upper()} ({again.reason}), but this "
            f"tick already started {tick.started[0]}, and one tick never starts two exports",
            again.op,
        )
    return again


def advance(
    services: Services,
    *,
    canary: bool = False,
    nonce: str = "",
    force: bool = False,
    dry_run: bool = False,
    wait_minutes: int = 0,
    github_output: Path | None = None,
    summary: Path | None = None,
) -> int:
    """One tick of the reconciler: observe the run due today, decide, act.
    ROADMAP 3.2, 10.1.

    Level-triggered: nothing is remembered between ticks but what is in Earth
    Engine and the bucket, so a dropped schedule, a crash or a re-run is a
    no-op or a redo. With `wait_minutes` (the canary, and local use), an
    export this tick started or found running is waited for, then the run is
    decided again and that decision carried out too: one dispatch starts,
    collects and builds.

    Exit 0 for DONE, WAIT, START, PROCESS and REPACKAGE that completed; 1 for
    RETRY, FAIL, or any step that failed. The workflow outputs and the step
    summary are written whatever happened.
    """
    tick = new_tick(services, canary=canary, nonce=nonce, force=force, dry_run=dry_run)
    _print_header(tick)
    code = 1
    try:
        decision = _note(tick, decide_now(tick, force=force))
        execute(tick, decision)
        if wait_minutes and decision.action in (Action.START, Action.RETRY, Action.WAIT):
            if dry_run:
                print("  dry run              not waiting: nothing was started")
            else:
                wait_for(tick, wait_minutes)
                # Never forced again: the forced start has happened, and
                # forcing now would start a second export of the run.
                again = _after_waiting(tick, decide_now(tick, force=False), wait_minutes)
                execute(tick, _note(tick, again))
        code = max(x.exit_code for x in tick.decisions)
    except KNOWN_ERRORS as e:
        tick.error = _problems(e)
        _print_failure(e)
    except Exception as e:
        tick.error = [f"{type(e).__name__}: {e}"]
        raise
    finally:
        _report(tick, github_output, summary)
    return code


def status(services: Services, *, canary: bool = False, nonce: str = "",
           force: bool = False) -> int:
    """What `advance` would decide now, and why; nothing is started, deleted,
    built or written. For the runbook. Exits as the decision would."""
    tick = new_tick(services, canary=canary, nonce=nonce, force=force, dry_run=True)
    _print_header(tick)
    decision = _note(tick, decide_now(tick, force=force))
    layer = tick.layer
    print(f"  gate                 {'HELD at ' + layer['status'] if tick.gate else 'cleared'}")
    for r in tick.gate:
        print(f"                       - {r}")
    return decision.exit_code


def start(services: Services, *, force: bool = False) -> int:
    """Start the export of the run due today, if decide() says START.

    For a person at a terminal. Exit 0 only if an export was started; any
    other decision is printed and exits 1, having changed nothing. An export
    that is running, published or waiting to be collected is never started
    again from here; --force-export starts one anyway, unless one is
    running, moving the done-marker aside.
    """
    tick = new_tick(services, force=force)
    _print_header(tick)
    decision = _note(tick, decide_now(tick, force=force))
    if decision.action != Action.START:
        print("  not starting an export.")
        return 1
    execute_start(tick, decision)
    print("\n  TODO before this ships: validate against known August inundation")
    print("  in Kroo Bay, Susan's Bay, Culvert and Lumley. See the methods doc.")
    return 0


def default_nonce(services: Services) -> str:
    """A canary's nonce: the workflow run's id, so a re-run of a failed
    canary finds its own export again; elsewhere, the time to the second."""
    return os.environ.get("GITHUB_RUN_ID") or f"{services.now().astimezone(UTC):%Y%m%dT%H%M%SZ}"


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="run.py",
        description="The flood-frequency run: decide what today's run needs, and do it.",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    which = argparse.ArgumentParser(add_help=False)
    which.add_argument(
        "--canary", action="store_true",
        help="a canary run instead: Freetown, small split files, under canary/, never "
             "published and never marked done",
    )
    which.add_argument(
        "--nonce",
        help="the canary's unique part (default: $GITHUB_RUN_ID, else the UTC time)",
    )
    forced = argparse.ArgumentParser(add_help=False)
    forced.add_argument(
        "--force-export", action="store_true",
        help="start a new export of the run whatever it has done before, moving its "
             "done-marker aside; refused while an export of it is running",
    )

    adv = sub.add_parser(
        "advance", parents=[which, forced],
        help="observe the run due today, decide, and do it (the scheduled workflow)",
        description="One tick: DONE, WAIT, START, RETRY, PROCESS, REPACKAGE or FAIL, done.",
    )
    adv.add_argument(
        "--wait-minutes", type=int, default=0, metavar="N",
        help="after starting an export, or finding one running, wait up to N minutes for "
             "it, then decide and act again (the canary; local use)",
    )
    adv.add_argument(
        "--dry-run", action="store_true",
        help="start, delete and mark nothing; PROCESS and REPACKAGE still build locally",
    )
    adv.add_argument("--github-output", type=Path, metavar="PATH",
                     help="append action, built, canary and description here")
    adv.add_argument("--summary", type=Path, metavar="PATH",
                     help="append a markdown summary here")

    sub.add_parser(
        "status", parents=[which, forced],
        help="what advance would decide now, and why; changes nothing",
    )
    sub.add_parser(
        "start", parents=[forced],
        help="start the export of the run due today, unless something says not to",
        description=(
            "Start the Sentinel-1 flood-frequency export of the run due today to "
            "GCS_STAGING_BUCKET. Refused while an export of it runs, once it is "
            "published, or while its files wait to be collected. wofs.py runs this."
        ),
    )
    fin = sub.add_parser(
        "finalize",
        help="after a publish: write the done-marker, then delete the staged export",
    )
    chk = sub.add_parser(
        "check-publishable",
        help="before a publish: refuse a handoff a later run has overtaken (keyless)",
    )
    for p in (fin, chk):
        p.add_argument("--handoff", type=Path, metavar="PATH",
                       help="the handoff.json advance wrote (default: pipeline/handoff/)")
    return ap


def main(argv: list[str] | None = None, *, services: Services | None = None) -> int:
    """`argv` is parsed only as given, and None means no arguments, never
    sys.argv. Nothing outside this process is touched until it has parsed:
    an unknown flag stops the run before Earth Engine is imported."""
    ap = parser()
    args = ap.parse_args([] if argv is None else argv)
    if getattr(args, "nonce", None) is not None:
        if not args.canary:
            ap.error("--nonce names a canary run; it needs --canary")
        if not _NONCE.fullmatch(args.nonce):
            ap.error(f"--nonce {args.nonce!r}: letters, digits and - only")
    if getattr(args, "wait_minutes", 0) < 0:
        ap.error("--wait-minutes cannot be negative")

    try:
        if args.command == "check-publishable":
            # The publish job holds no Google key: this reads only the public
            # live manifest, and never connects.
            return check_publishable(args.handoff or C.HANDOFF / "handoff.json",
                                     fetch=services.fetch if services else http_fetch,
                                     now=services.now if services else _utcnow)
        if args.command == "finalize":
            return finalize(services or connect(earth_engine=False),
                            args.handoff or C.HANDOFF / "handoff.json")
        services = services or connect()
        if args.command == "start":
            return start(services, force=args.force_export)
        nonce = (args.nonce or default_nonce(services)) if args.canary else ""
        if args.command == "status":
            return status(services, canary=args.canary, nonce=nonce, force=args.force_export)
        if args.command == "advance":
            return advance(
                services, canary=args.canary, nonce=nonce, force=args.force_export,
                dry_run=args.dry_run, wait_minutes=args.wait_minutes,
                github_output=args.github_output, summary=args.summary,
            )
    except KNOWN_ERRORS as e:
        _print_failure(e)
        return 1
    raise AssertionError(f"unhandled command {args.command!r}")


if __name__ == "__main__":
    # Run as flood.run, the module qc.py and wofs.py import, so there is one
    # copy of its classes, not two.
    from flood import run as _canonical

    raise SystemExit(_canonical.main(sys.argv[1:]))
