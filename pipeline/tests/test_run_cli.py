"""flood/run.py's commands: what each decision makes the pipeline do, and
what it must never do. ROADMAP 3.2, 10.1.

test_flood_run.py holds decide() to every rule. These hold the executors to
the decision: a dry run starts, deletes and marks nothing; RETRY clears the
failed attempt, starts the next and still exits 1; FAIL touches nothing; a
forced export moves the done-marker aside before it starts; one tick never
starts two exports; finalize writes the marker only where it was expected
and deletes exactly what was collected. And what the workflow reads back:
the outputs that decide whether publish and finalize run, and the step
summary a person reads when it alerts.

Light tier: Earth Engine and the bucket are fakes.FakeGCSBucket and a
recorded listing, and nothing here builds artefacts (geo/test_end_to_end.py
does), so neither GDAL nor numpy is imported.
"""
import json
from datetime import UTC, datetime, timedelta

import config as C
import fakes
import publish
import pytest
from flood import run as R

NOW = datetime(2026, 11, 25, 4, 41, tzinfo=UTC)
A = R.Action
SHA_A, SHA_B, SOURCE = "aa" * 32, "bb" * 32, "cc" * 32


def hours_ago(h: float) -> datetime:
    return NOW - timedelta(hours=h)


@pytest.fixture(autouse=True)
def places(tmp_path, monkeypatch):
    """pipeline/out/, the scratch space and the handoff in a throwaway
    directory, the GitHub environment of a laptop, and a staging bucket
    name."""
    for name in ("OUT", "WORK", "HANDOFF"):
        monkeypatch.setattr(C, name, tmp_path / name.lower())
    for var in ("GITHUB_RUN_ID", "GITHUB_SHA", "GITHUB_SERVER_URL", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "slmap-staging")
    return tmp_path


class World:
    """Fake services for a command: a staging bucket, Earth Engine's listing,
    and recorders in place of starting an export, sleeping and fetching.

    A started export is listed PENDING at once, as Earth Engine lists it,
    unless `lists_starts` is False (a listing that lags behind)."""

    def __init__(self, listing=(), *, lists_starts=True, on_sleep=None):
        self.bucket = fakes.FakeGCSBucket()
        self.listing = list(listing)
        self.started: list[R.RunId] = []
        self.sleeps: list[float] = []
        self.fetched: list[str] = []
        #: What the CDN serves, by URL; anything else is not the published file.
        self.served: dict[str, bytes] = {}
        self.lists_starts = lists_starts
        self.on_sleep = on_sleep
        self.services = R.Services(
            bucket=self.bucket, ops=self.ops, start_export=self.start, now=lambda: NOW,
            fetch=self.fetch, sleep=self.sleep, git_sha=lambda: "1" * 40,
        )

    def ops(self, description):
        return R.ops_for(description, self.listing)

    def start(self, run):
        self.started.append(run)
        if self.lists_starts:
            self.listing += fakes.fake_ops(f"{run.description}", ("PENDING", NOW, None, None),
                                           project=f"started{len(self.started)}")
        return f"TASK{len(self.started)}"

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        if self.on_sleep:
            self.on_sleep(self, len(self.sleeps))

    def fetch(self, url, dest):
        self.fetched.append(url)
        dest.write_bytes(self.served.get(url, b"not the published file"))

    def serve_live(self, base, url, downloads, updated=None):
        """A live manifest at `base` whose flood layer names `url` and
        `downloads` (keys), published at `updated`."""
        m = json.loads(C.MANIFEST.read_text())
        layer = R.flood_layer(m)
        layer.update(url=url, updated=updated,
                     downloads=[{"url": k, "format": "COG", "bytes": 1, "sha256": SHA_B,
                                 "licence": C.DATA_LICENCE} for k in downloads])
        self.served[f"{base}/manifest.json"] = json.dumps(m).encode()

    def stage(self, run, count=3):
        """Split export files under the run's prefix, written an hour ago."""
        return [self.bucket.put(f"{run.object_stem}-{i:010d}-0000000000.tif", b"tile",
                                time_created=hours_ago(1)) for i in range(count)]

    def mark(self, run, packager):
        return self.bucket.put(run.marker, json.dumps({"packager": packager}))

    def advance(self, *args):
        return R.main(["advance", *args], services=self.services)

    def objects(self) -> dict[str, int]:
        return {b.name: b.generation for b in self.bucket.list_blobs()}


@pytest.fixture
def run() -> R.RunId:
    return R.expected_run(NOW.date())


@pytest.fixture
def packager(manifest) -> str:
    return R.packager_digest(manifest, R.flood_layer(manifest))


def output_lines(path) -> list[str]:
    return path.read_text().splitlines()


# --- dry runs -------------------------------------------------------------------------


def _dry_cases():
    return {
        "start": ([], 0, None, [], A.START, 0),
        "retry": ([("FAILED", hours_ago(6), hours_ago(5), "quota")], 3, None, [], A.RETRY, 1),
        "done-with-leftovers": ([("SUCCEEDED", hours_ago(30), hours_ago(29), None)], 2, "same",
                                [], A.DONE, 0),
        "forced": ([("SUCCEEDED", hours_ago(30), hours_ago(29), None)], 2, "same",
                   ["--force-export"], A.START, 0),
    }


@pytest.mark.parametrize("case", list(_dry_cases()))
def test_a_dry_run_starts_deletes_and_marks_nothing(run, packager, tmp_path, capsys, case):
    """--dry-run is how a person checks the pipeline against the real bucket
    before trusting it. It must change nothing there, whatever it decides."""
    specs, staged, marker, flags, action, code = _dry_cases()[case]
    world = World(fakes.fake_ops(run.description, *specs))
    world.stage(run, staged)
    if marker:
        world.mark(run, packager)
    before = world.objects()

    out = tmp_path / "github_output"
    assert world.advance("--dry-run", "--github-output", str(out), *flags) == code
    assert world.started == []
    assert world.bucket.deleted == []
    assert world.objects() == before
    assert f"action={action}" in output_lines(out) and "built=false" in output_lines(out)
    assert "dry run" in capsys.readouterr().out


# --- the workflow outputs and the step summary ---------------------------------------


def test_the_workflow_outputs_are_one_line_each(run, tmp_path):
    """The workflow's publish and finalize jobs run on `built` and `canary`
    alone; a missing or misspelt line would skip them silently."""
    out = tmp_path / "github_output"
    out.write_text("earlier=step\n")
    assert World().advance("--github-output", str(out)) == 0
    assert output_lines(out) == ["earlier=step", "action=start", "built=false", "canary=false",
                                 f"description={run.description}"]


def test_a_canary_says_so_in_its_outputs(tmp_path):
    out = tmp_path / "github_output"
    world = World()
    assert world.advance("--canary", "--nonce", "4242", "--github-output", str(out)) == 0
    [started] = world.started
    assert started.canary and started.description.endswith("_4242")
    assert "canary=true" in output_lines(out)
    assert f"description={started.description}" in output_lines(out)


def test_the_summary_says_what_was_decided_why_and_that_the_layer_is_held(run, tmp_path):
    summary = tmp_path / "summary.md"
    World().advance("--summary", str(summary))
    text = summary.read_text()
    assert text.startswith("### Flood frequency: START\n")
    assert f"| Run | `{run.description}` |" in text
    assert "| Decision | **START**: no export, staged files or marker for this run yet |" in text
    assert "| Export started | `TASK1` |" in text
    assert "| Gate | HELD at pending: " in text and "TO BE WRITTEN" in text


def test_the_summary_reports_what_the_export_cost(run, tmp_path):
    """EECU-hours per run are how the noncommercial quota is watched; this is
    the only place they are recorded."""
    summary = tmp_path / "summary.md"
    World(fakes.fake_ops(run.description, ("RUNNING", hours_ago(2), None, None, 5400))).advance(
        "--summary", str(summary))
    assert ", 1.50 EECU-hours |" in summary.read_text()


def test_a_reason_with_a_pipe_does_not_break_the_table(run, tmp_path):
    summary = tmp_path / "summary.md"
    World(fakes.fake_ops(run.description, ("FAILED", hours_ago(2), hours_ago(1), "a | b"))
          ).advance("--summary", str(summary))
    assert "a \\| b" in summary.read_text()


# --- what each decision does ---------------------------------------------------------


def test_start_writes_nothing_to_the_bucket_before_the_export(run):
    """Nothing is stored before an export starts, so no half-written record
    can block the next month."""
    world = World()
    assert world.advance() == 0
    assert world.started == [run]
    assert world.objects() == {}


def test_no_export_starts_when_a_staged_object_is_rewritten_while_clearing(run, capsys):
    """No export of the run is listed, yet something rewrote an object under
    its prefix between the listing and the delete. Starting an export beside
    whatever is writing there would merge two exports' files."""
    world = World(fakes.fake_ops(run.description, ("FAILED", hours_ago(6), hours_ago(5), "quota")))
    world.stage(run, 3)
    real = world.bucket.list_blobs

    def listing_then_rewrite(prefix=None):
        blobs = list(real(prefix=prefix))
        if prefix == run.prefix and blobs:
            world.bucket.put(blobs[0].name, b"a newer write", time_created=NOW)
        return iter(blobs)

    world.bucket.list_blobs = listing_then_rewrite
    assert world.advance() == 1
    assert world.started == []
    assert "No export was started" in capsys.readouterr().err


def test_read_marker_fails_if_the_marker_is_rewritten_between_get_and_download(run):
    """The marker is read at the generation just fetched: one rewritten in
    between fails the read rather than mixing two versions."""
    bucket = fakes.FakeGCSBucket()
    bucket.put(run.marker, json.dumps({"packager": "old"}))
    real = bucket.get_blob

    def get_then_rewrite(name):
        blob = real(name)
        bucket.put(run.marker, json.dumps({"packager": "new"}))
        return blob

    bucket.get_blob = get_then_rewrite
    with pytest.raises(fakes.PreconditionFailed):
        R.read_marker(bucket, run)


def test_retry_clears_the_failed_attempt_then_starts_the_next_and_still_exits_1(
        run, tmp_path, capsys):
    """Partial files of the failed export must never be merged with the next
    one's, and a failure Earth Engine reported must reach the alert even
    though the pipeline heals itself."""
    world = World(fakes.fake_ops(run.description,
                                 ("FAILED", hours_ago(6), hours_ago(5), "User memory limit")))
    staged = world.stage(run, 3)
    summary = tmp_path / "summary.md"
    assert world.advance("--summary", str(summary)) == 1
    assert world.started == [run]
    assert sorted(world.bucket.deleted) == sorted((b.name, b.generation) for b in staged)
    assert "User memory limit" in summary.read_text()
    assert "RETRY" in capsys.readouterr().out


def test_fail_exits_1_and_touches_nothing(run, tmp_path, capsys):
    world = World(fakes.fake_ops(run.description,
                                 ("RUNNING", hours_ago(C.EXPORT_MAX_HOURS + 1), None, None)))
    world.stage(run, 2)
    before = world.objects()
    out, summary = tmp_path / "github_output", tmp_path / "summary.md"
    assert world.advance("--github-output", str(out), "--summary", str(summary)) == 1
    assert (world.started, world.bucket.deleted, world.objects()) == ([], [], before)
    assert "action=fail" in output_lines(out)
    assert "stuck" in summary.read_text()
    assert "FAIL: the export is stuck" in capsys.readouterr().err


def test_an_export_finishing_between_two_reads_is_seen_running_not_lost(run):
    """Earth Engine's listing and the bucket cannot be read at one instant.
    Read the bucket first, and an export finishing in between looks like one
    that succeeded and wrote nothing: a false 'wrong bucket' failure. Read
    the listing first, and it is still running: WAIT, and the next tick
    collects it."""
    world = World(fakes.fake_ops(run.description, ("RUNNING", hours_ago(2), None, None)))
    finished = []

    def finish_once():
        if not finished:
            finished.append(True)
            world.listing = fakes.fake_ops(run.description,
                                           ("SUCCEEDED", hours_ago(2), NOW, None))
            world.stage(run, 2)

    real_ops, real_list = world.services.ops, world.bucket.list_blobs

    def ops(description):
        found = real_ops(description)
        finish_once()
        return found

    def list_blobs(prefix=None):
        found = list(real_list(prefix=prefix))
        finish_once()
        return iter(found)

    world.services.ops, world.bucket.list_blobs = ops, list_blobs
    assert world.advance() == 0
    assert world.started == [] and finished


def test_wait_does_nothing(run):
    world = World(fakes.fake_ops(run.description, ("RUNNING", hours_ago(2), None, None)))
    assert world.advance() == 0
    assert (world.started, world.bucket.deleted) == ([], [])


def test_a_forced_export_moves_the_marker_aside_then_clears_and_starts(run, packager, capsys):
    """While the marker is there every tick calls the run DONE, and the
    forced export would never be collected. It is moved, not deleted: it is
    the record of what was published."""
    world = World(fakes.fake_ops(run.description,
                                 ("SUCCEEDED", hours_ago(400), hours_ago(399), None)))
    marker = world.mark(run, packager)
    old = world.bucket.get_blob(run.marker).download_as_bytes()
    world.stage(run, 2)
    assert world.advance("--force-export") == 0
    assert world.started == [run]
    assert world.bucket.get_blob(run.marker) is None
    [aside] = [n for n in world.objects() if n.startswith(R.SUPERSEDED)]
    assert aside == f"{R.SUPERSEDED}{run.description}.20261125T044100Z.json"
    assert world.bucket.get_blob(aside).download_as_bytes() == old
    assert (run.marker, marker.generation) in world.bucket.deleted
    assert not [n for n in world.objects() if n.startswith(run.prefix)]
    assert "marker superseded" in capsys.readouterr().out


def test_a_forced_export_is_refused_while_one_runs(run, packager):
    world = World(fakes.fake_ops(run.description, ("RUNNING", hours_ago(2), None, None)))
    world.mark(run, packager)
    before = world.objects()
    assert world.advance("--force-export") == 1
    assert (world.started, world.objects()) == ([], before)


def test_done_sweeps_what_finalize_left_behind(run, packager, tmp_path):
    """A finalize that wrote the marker and then failed to delete leaves the
    staged export behind; the marker proves it was published."""
    world = World(fakes.fake_ops(run.description, ("SUCCEEDED", hours_ago(9), hours_ago(8), None)))
    marker = world.mark(run, packager)
    staged = world.stage(run, 2)
    summary = tmp_path / "summary.md"
    assert world.advance("--summary", str(summary)) == 0
    assert sorted(world.bucket.deleted) == sorted((b.name, b.generation) for b in staged)
    assert world.objects() == {run.marker: marker.generation}
    assert world.started == []
    assert "| Swept | 2 leftover object(s) |" in summary.read_text()


def test_done_with_nothing_left_deletes_nothing(run, packager):
    world = World()
    world.mark(run, packager)
    assert world.advance() == 0
    assert (world.started, world.bucket.deleted) == ([], [])


def test_process_refuses_to_mix_two_runs_in_pipeline_out(run, tmp_path, capsys):
    """Flood artefacts already in pipeline/out/ — an earlier step, an earlier
    local run — would be published as if they were this run's."""
    world = World(fakes.fake_ops(run.description, ("SUCCEEDED", hours_ago(6), hours_ago(2), None)))
    world.stage(run, 2)
    (C.OUT / "downloads").mkdir(parents=True)
    (C.OUT / "downloads" / "flood-frequency.tif").write_bytes(b"an earlier run's")
    out = tmp_path / "github_output"
    assert world.advance("--github-output", str(out)) == 1
    assert world.bucket.downloaded == [] and world.bucket.deleted == []
    assert output_lines(out)[:2] == ["action=process", "built=false"]
    assert "already holds ['downloads/flood-frequency.tif']" in capsys.readouterr().err


# --- REPACKAGE refuses what it cannot do safely ----------------------------------------


def _published_marker(run, **over):
    return {
        "packager": "ffffffffffff",
        "source_sha256": SOURCE,
        "artefacts": {R.TILES_REL: {"sha256": SHA_A, "bytes": 10},
                      R.DOWNLOAD_REL: {"sha256": SHA_B, "bytes": 20}},
        "keys": {R.TILES_REL: publish.content_key(R.TILES_REL, SHA_A),
                 R.DOWNLOAD_REL: publish.content_key(R.DOWNLOAD_REL, SHA_B)},
        **over,
    }


def test_repackage_needs_the_cdn(run, monkeypatch, capsys):
    monkeypatch.setattr(C, "CDN_BASE", publish.PLACEHOLDER_CDN)
    world = World()
    world.bucket.put(run.marker, json.dumps(_published_marker(run)))
    assert world.advance() == 1
    assert world.fetched == []
    err = capsys.readouterr().err
    assert "CDN_BASE" in err and "dispatch force_export" in err


def test_repackage_needs_a_marker_that_names_its_download(run, monkeypatch, capsys):
    monkeypatch.setattr(C, "CDN_BASE", "https://data.salone.test")
    world = World()
    world.bucket.put(run.marker, json.dumps(_published_marker(run, keys={})))
    assert world.advance() == 1
    assert world.fetched == []
    assert "does not say which download was published" in capsys.readouterr().err


def test_repackage_refuses_a_download_that_is_not_the_published_one(run, monkeypatch, capsys):
    """The tiles are re-rendered from what is fetched; a file that is not the
    one the marker recorded would publish other numbers under the old name."""
    monkeypatch.setattr(C, "CDN_BASE", "https://data.salone.test/")
    world = World()
    marker = _published_marker(run)
    world.bucket.put(run.marker, json.dumps(marker))
    world.serve_live("https://data.salone.test", marker["keys"][R.TILES_REL],
                     [marker["keys"][R.DOWNLOAD_REL]])
    assert world.advance() == 1
    key = publish.content_key(R.DOWNLOAD_REL, SHA_B)
    assert world.fetched == ["https://data.salone.test/manifest.json",
                             f"https://data.salone.test/{key}"]
    assert "is not the file that was published" in capsys.readouterr().err
    assert not (C.OUT / R.TILES_REL).exists()


@pytest.mark.parametrize("live", ["rolled back", "tiles only", "download only", "never"])
def test_repackage_never_republishes_a_run_that_is_no_longer_live(run, monkeypatch, capsys,
                                                                   tmp_path, live):
    """A bad publish rolled back by hand keeps its done-marker. Without this
    check the next legend, citation or methods edit would re-tag the
    rolled-back download, put it live again, and go green. Nothing is
    fetched beyond the live manifest, and nothing is built."""
    monkeypatch.setattr(C, "CDN_BASE", "https://data.salone.test")
    world = World()
    marker = _published_marker(run)
    world.bucket.put(run.marker, json.dumps(marker))
    ours_tiles, ours_dl = marker["keys"][R.TILES_REL], marker["keys"][R.DOWNLOAD_REL]
    previous_tiles = publish.content_key(R.TILES_REL, "dd" * 32)
    previous_dl = publish.content_key(R.DOWNLOAD_REL, "ee" * 32)
    url, downloads = {
        "rolled back": (previous_tiles, [previous_dl]),
        "tiles only": (ours_tiles, [previous_dl]),
        "download only": (previous_tiles, [ours_dl]),
        "never": (None, []),
    }[live]
    world.serve_live("https://data.salone.test", url, downloads)
    out = tmp_path / "github_output"
    assert world.advance("--github-output", str(out)) == 1
    assert world.fetched == ["https://data.salone.test/manifest.json"]
    assert output_lines(out)[:2] == ["action=repackage", "built=false"]
    err = capsys.readouterr().err
    assert "it was rolled back or replaced" in err and "dispatch force_export" in err
    assert not C.OUT.exists() and not (C.HANDOFF / "handoff.json").exists()


def test_repackage_without_the_live_manifest_builds_nothing(run, monkeypatch, capsys):
    """Unreadable is not the same as naming this run: whether it is still
    live cannot be known, so nothing is re-rendered."""
    monkeypatch.setattr(C, "CDN_BASE", "https://data.salone.test")
    world = World()
    world.bucket.put(run.marker, json.dumps(_published_marker(run)))
    assert world.advance() == 1
    assert world.fetched == ["https://data.salone.test/manifest.json"]
    assert "could not read the live manifest" in capsys.readouterr().err
    assert not C.OUT.exists()


# --- --wait-minutes: one dispatch starts, waits, and collects ------------------------------


def _finish(run, at_sleep):
    """An on_sleep hook: the export succeeds and its files appear at sleep
    number `at_sleep`."""
    def hook(world, n):
        if n == at_sleep:
            world.listing = fakes.fake_ops(run.description,
                                           ("SUCCEEDED", hours_ago(0.5), NOW, None, 120))
            world.stage(run, 4)
    return hook


@pytest.fixture
def processed(monkeypatch):
    """PROCESS recorded instead of run: building needs GDAL (the geo tier)."""
    calls = []
    monkeypatch.setattr(R, "execute_process", lambda tick, d: calls.append((tick.run, d)))
    return calls


def test_a_canary_waits_for_its_export_then_collects_it(processed, tmp_path):
    canary = R.expected_run(NOW.date(), canary=True, nonce="77")
    world = World(on_sleep=_finish(canary, 3))
    out = tmp_path / "github_output"
    assert world.advance("--canary", "--nonce", "77", "--wait-minutes", "30",
                         "--github-output", str(out)) == 0
    assert world.started == [canary]
    assert world.sleeps == [R.POLL_SECONDS] * 3
    [(collected, decision)] = processed
    assert collected == canary and decision.action == A.PROCESS
    assert "action=process" in output_lines(out)


def test_an_export_still_running_when_the_wait_is_up_is_a_failure(tmp_path):
    """Whoever passed --wait-minutes asked for a result in that time. A green
    run with nothing built would hide that the canary never finished."""
    world = World()
    out = tmp_path / "github_output"
    assert world.advance("--canary", "--nonce", "77", "--wait-minutes", "5",
                         "--github-output", str(out)) == 1
    assert world.sleeps == [R.POLL_SECONDS] * 5
    assert len(world.started) == 1
    assert "action=fail" in output_lines(out)


def test_one_tick_never_starts_two_exports(capsys):
    """If Earth Engine's listing lags behind the export just started, the
    run looks untouched after the wait, and deciding again says START. A
    second eleven-year export of the same run must not follow."""
    world = World(lists_starts=False)
    assert world.advance("--wait-minutes", "3") == 1
    assert len(world.started) == 1
    assert "one tick never starts two exports" in capsys.readouterr().out


def test_a_dry_run_does_not_wait():
    world = World()
    assert world.advance("--dry-run", "--wait-minutes", "30") == 0
    assert (world.started, world.sleeps) == ([], [])


def test_a_dry_run_does_not_wait_on_a_running_export(run):
    """The case the guard is for: an export already running. A canary and
    dry_run dispatch would otherwise poll for 150 minutes and then FAIL."""
    world = World(fakes.fake_ops(run.description, ("RUNNING", hours_ago(1), None, None)))
    assert world.advance("--dry-run", "--wait-minutes", "30") == 0
    assert (world.started, world.sleeps) == ([], [])


# --- the canary's name, and arguments refused before anything is touched -------------


def test_a_canary_is_named_for_its_workflow_run(monkeypatch):
    """A re-run of a failed canary then finds its own export again, and two
    canaries never share a prefix."""
    monkeypatch.setenv("GITHUB_RUN_ID", "1234567890")
    world = World()
    world.advance("--canary")
    [started] = world.started
    assert started.description.endswith("_1234567890")
    assert started.prefix.startswith("canary/flood/")


def test_a_canary_outside_actions_is_named_for_the_time():
    world = World()
    world.advance("--canary")
    assert world.started[0].description.endswith("_20261125T044100Z")


class Untouchable:
    def __getattr__(self, name):
        raise AssertionError(f"services.{name} was used before the arguments were parsed")


@pytest.mark.parametrize("argv", [
    ["advance", "--nonce", "5"],
    ["advance", "--canary", "--nonce", "a/b"],
    ["advance", "--wait-minutes", "-1"],
    ["status", "--nonce", "5"],
    ["start", "--dry-run"],
    ["finalize", "--dry-run"],
])
def test_arguments_that_cannot_be_right_stop_before_anything_is_touched(argv):
    with pytest.raises(SystemExit) as exit_:
        R.main(argv, services=Untouchable())
    assert exit_.value.code == 2


# --- status ----------------------------------------------------------------------------


@pytest.mark.parametrize(("specs", "staged", "code", "word"), [
    ([], 0, 0, "START"),
    ([("FAILED", hours_ago(6), hours_ago(5), "x")], 1, 1, "RETRY"),
    ([("SUCCEEDED", hours_ago(6), hours_ago(5), None)], 2, 0, "PROCESS"),
])
def test_status_changes_nothing_and_exits_as_the_decision_would(run, capsys, specs, staged, code,
                                                                word):
    world = World(fakes.fake_ops(run.description, *specs))
    world.stage(run, staged)
    before = world.objects()
    assert R.main(["status"], services=world.services) == code
    assert (world.started, world.bucket.deleted, world.objects()) == ([], [], before)
    out = capsys.readouterr().out
    assert word in out and "HELD at pending" in out


# --- finalize ----------------------------------------------------------------------------


def handoff(run: R.RunId, staged, *, action="process", dry_run=False, marker_generation=None,
            **over) -> dict:
    return {
        "schema": R.HANDOFF_SCHEMA,
        "action": action,
        "dry_run": dry_run,
        "run": run.record(),
        "marker_generation": marker_generation,
        "staged": [{"name": b.name, "generation": b.generation} for b in staged],
        "ee_operation": None,
        "source_sha256": SOURCE,
        "packager": "0123456789ab",
        "qc": {"valid_fraction": 0.7},
        "artefacts": {R.TILES_REL: {"sha256": SHA_A, "bytes": 10},
                      R.DOWNLOAD_REL: {"sha256": SHA_B, "bytes": 20}},
        "git_sha": "1" * 40,
        "run_url": None,
        "built_at": hours_ago(1).isoformat(timespec="seconds"),
        **over,
    }


def finalize(world, record) -> int:
    path = C.HANDOFF / "handoff.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record))
    return R.main(["finalize", "--handoff", str(path)], services=world.services)


def test_finalize_marks_the_run_done_then_deletes_exactly_what_was_collected(run):
    world = World()
    staged = world.stage(run, 3)
    other = world.bucket.put(f"flood/{run.description}-other/x.tif", b"another run's")
    assert finalize(world, handoff(run, staged)) == 0

    marker = json.loads(world.bucket.get_blob(run.marker).download_as_bytes())
    assert marker["keys"] == {R.TILES_REL: publish.content_key(R.TILES_REL, SHA_A),
                              R.DOWNLOAD_REL: publish.content_key(R.DOWNLOAD_REL, SHA_B)}
    assert marker["packager"] == "0123456789ab" and marker["source_sha256"] == SOURCE
    assert marker["published_at"] == "2026-11-25T04:41:00+00:00"
    assert sorted(world.bucket.deleted) == sorted((b.name, b.generation) for b in staged)
    assert world.objects() == {run.marker: world.bucket.get_blob(run.marker).generation,
                               other.name: other.generation}


def test_finalize_twice_fails_loudly_and_overwrites_nothing(run, capsys):
    world = World()
    record = handoff(run, world.stage(run, 1))
    assert finalize(world, record) == 0
    first = world.bucket.get_blob(run.marker).generation
    assert finalize(world, record) == 1
    assert world.bucket.get_blob(run.marker).generation == first
    assert "was expected absent" in capsys.readouterr().err


def test_finalize_of_a_repackage_replaces_only_the_marker_it_read(run, packager):
    world = World()
    read = world.mark(run, packager)
    record = handoff(run, [], action="repackage", marker_generation=read.generation)
    world.mark(run, packager)  # rewritten after the tick read it
    assert finalize(world, record) == 1
    record["marker_generation"] = world.bucket.get_blob(run.marker).generation
    assert finalize(world, record) == 0
    assert json.loads(world.bucket.get_blob(run.marker).download_as_bytes())["action"] == (
        "repackage")


def test_finalize_refuses_a_dry_runs_handoff(run, capsys):
    """Nothing was published from a dry run, so no marker may say it was,
    and the staged export it was built from must stay."""
    world = World()
    staged = world.stage(run, 2)
    assert finalize(world, handoff(run, staged, dry_run=True)) == 1
    assert world.bucket.deleted == [] and world.bucket.get_blob(run.marker) is None
    assert "dry run" in capsys.readouterr().err


def test_finalize_marks_nothing_for_a_run_that_is_no_longer_due(run, capsys):
    """'Re-run failed jobs' on a run from before the month turned: no tick
    will look at its marker again, and a marker would record a superseded
    month as the one published. Nothing is written or deleted."""
    world = World()
    staged = world.stage(run, 2)
    later = NOW + timedelta(days=31)
    world.services.now = lambda: later
    assert R.expected_run(later.date()).description != run.description
    assert finalize(world, handoff(run, staged)) == 1
    assert world.bucket.get_blob(run.marker) is None and world.bucket.deleted == []
    assert "is no longer the run due" in capsys.readouterr().err


def test_finalize_of_a_canary_deletes_its_export_and_marks_nothing():
    canary = R.expected_run(NOW.date(), canary=True, nonce="77")
    world = World()
    staged = world.stage(canary, 4)
    assert finalize(world, handoff(canary, staged)) == 0
    assert sorted(world.bucket.deleted) == sorted((b.name, b.generation) for b in staged)
    assert world.objects() == {}


@pytest.mark.parametrize("tamper", [
    lambda h: h["staged"].append({"name": "state/flood-frequency/other.json", "generation": 1}),
    lambda h: h["run"].update(marker="state/flood-frequency/other.json"),
    lambda h: h["run"].update(prefix="flood/"),
    lambda h: h.update(schema=2),
    lambda h: h.update(action="start"),
    lambda h: h["artefacts"].pop(R.DOWNLOAD_REL),
    lambda h: h.update(action="repackage", marker_generation=None),
    lambda h: h.pop("built_at"),
    lambda h: h.update(built_at="2026-11-25T04:41:00"),
])
def test_finalize_refuses_a_handoff_that_names_anything_but_its_own_run(run, tamper, capsys):
    """The handoff crosses between jobs as a workflow artifact, and finalize
    deletes what it names. It may name only this run's staged objects and
    this run's marker."""
    world = World()
    staged = world.stage(run, 2)
    record = handoff(run, staged)
    tamper(record)
    before = world.objects()
    assert finalize(world, record) == 1
    assert (world.bucket.deleted, world.objects()) == ([], before)
    assert "FAILED (RunError)" in capsys.readouterr().err


# --- check-publishable: never put an older run back live -----------------------------------

CDN = "https://data.salone.test"
OURS = publish.content_key(R.TILES_REL, SHA_A)
LATER = publish.content_key(R.TILES_REL, "dd" * 32)


def check(world, record) -> int:
    path = C.HANDOFF / "handoff.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record))
    return R.main(["check-publishable", "--handoff", str(path)], services=world.services)


@pytest.fixture
def cdn(monkeypatch):
    monkeypatch.setattr(C, "CDN_BASE", CDN)


@pytest.mark.parametrize("url, updated, why", [
    (None, None, "last published never"),
    (LATER, hours_ago(30).isoformat(), "nothing later is live"),
    # This run's own publish went live, then failed after (a read-back),
    # and is being retried: the same tiles, published after it was built.
    (OURS, NOW.isoformat(), "already names this run's tiles"),
])
def test_a_publish_goes_ahead_when_nothing_later_is_live(run, cdn, capsys, url, updated, why):
    world = World()
    world.serve_live(CDN, url, [], updated=updated)
    assert check(world, handoff(run, [])) == 0
    assert world.fetched == [f"{CDN}/manifest.json"]
    assert why in capsys.readouterr().out


def test_a_publish_is_refused_once_a_later_run_has_published(run, cdn, capsys):
    """'Re-run failed jobs' on yesterday's failed publish, after today's
    tick rebuilt and published from the same staged export: the older
    commit's manifest and artefacts would go back live, and the newer run's
    done-marker would keep every tick DONE over them."""
    world = World()
    world.serve_live(CDN, LATER, [], updated=hours_ago(0.5).isoformat())
    assert check(world, handoff(run, [])) == 1
    err = capsys.readouterr().err
    assert "a later run has published since this one was built" in err
    assert "Do nothing" in err


def test_a_publish_is_refused_once_its_run_is_no_longer_due(run, cdn, capsys):
    """Across a month boundary the older run has no marker, so its finalize
    would succeed too, and the older month would stay on the map until the
    next one publishes. Refused before the live manifest is even read."""
    world = World()
    later = NOW + timedelta(days=31)
    world.services.now = lambda: later
    world.serve_live(CDN, None, [])
    assert check(world, handoff(run, [])) == 1
    assert world.fetched == []
    assert "is no longer the run due" in capsys.readouterr().err


def test_a_canary_is_never_publishable(cdn, capsys):
    canary = R.expected_run(NOW.date(), canary=True, nonce="77")
    world = World()
    world.serve_live(CDN, None, [])
    assert check(world, handoff(canary, [])) == 1
    assert "a canary is never published" in capsys.readouterr().err


def test_no_live_manifest_at_all_means_nothing_later_is_live(run, cdn, capsys):
    """A first publish: R2 has no manifest.json yet, and the CDN says 404."""
    import urllib.error

    world = World()

    def not_found(url, dest):
        world.fetched.append(url)
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    world.services.fetch = not_found
    assert check(world, handoff(run, [])) == 0
    assert "nothing has been published" in capsys.readouterr().out


@pytest.mark.parametrize("failure", ["unreadable", "server error", "placeholder cdn"])
def test_a_live_manifest_that_cannot_be_read_stops_the_publish(run, cdn, monkeypatch, capsys,
                                                               failure):
    """Whether a later run is live cannot be known, so nothing is
    published: the safe side of not knowing."""
    import urllib.error

    world = World()
    if failure == "server error":
        def broken(url, dest):
            raise urllib.error.HTTPError(url, 503, "Service Unavailable", None, None)
        world.services.fetch = broken
    elif failure == "placeholder cdn":
        monkeypatch.setattr(C, "CDN_BASE", publish.PLACEHOLDER_CDN)
    assert check(world, handoff(run, [])) == 1
    err = capsys.readouterr().err
    assert "FAILED (RunError)" in err and ("live manifest" in err or "CDN_BASE" in err)


def test_check_publishable_holds_no_key_and_reads_only_the_live_manifest(run, cdn, monkeypatch):
    """It runs in the publish job, which holds the R2 keys and no Google
    key: it must never connect to Earth Engine or the bucket."""
    def no(*_a, **_k):
        raise AssertionError("check-publishable connected")

    fetched = []

    def fetch(url, dest):
        fetched.append(url)
        world.serve_live(CDN, None, [])
        dest.write_bytes(world.served[url])

    world = World()
    monkeypatch.setattr(R, "connect", no)
    monkeypatch.setattr(R, "http_fetch", fetch)
    monkeypatch.setattr(R, "_utcnow", lambda: NOW)
    path = C.HANDOFF / "handoff.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(handoff(run, [])))
    assert R.main(["check-publishable", "--handoff", str(path)]) == 0
    assert fetched == [f"{CDN}/manifest.json"]


def test_every_tick_that_builds_says_when(run, tmp_path, monkeypatch):
    """check-publishable compares the live manifest with built_at: a handoff
    without it is refused by finalize and the check alike."""
    world = World(fakes.fake_ops(run.description, ("SUCCEEDED", hours_ago(6), hours_ago(2), None)))
    world.stage(run, 2)
    monkeypatch.setattr(R, "execute_process", lambda tick, d: R._deliver(
        tick, {}, tmp_path / "work", action=A.PROCESS, source_sha256=SOURCE, staged=[],
        ee_operation=None, qc=None, marker_generation=None))
    assert world.advance() == 0
    assert json.loads((C.HANDOFF / "handoff.json").read_text())["built_at"] == (
        "2026-11-25T04:41:00+00:00")


# --- the plumbing ------------------------------------------------------------------------


def test_the_fetch_streams_a_whole_file_or_leaves_nothing(tmp_path):
    """REPACKAGE's GET of the published download, against a file:// URL:
    urllib's own path, with no network. A failed fetch must not leave a
    partial file where the download is expected."""
    src = tmp_path / "published.tif"
    src.write_bytes(bytes(range(256)) * 9000)
    dest = tmp_path / "work" / "fetched.tif"
    dest.parent.mkdir()
    R.http_fetch(src.as_uri(), dest)
    assert dest.read_bytes() == src.read_bytes()
    assert sorted(p.name for p in dest.parent.iterdir()) == ["fetched.tif"]

    gone = tmp_path / "work" / "gone.tif"
    with pytest.raises(OSError):
        R.http_fetch((tmp_path / "missing.tif").as_uri(), gone)
    assert sorted(p.name for p in dest.parent.iterdir()) == ["fetched.tif"]


def test_a_fetch_cut_off_half_way_leaves_nothing(tmp_path, monkeypatch):
    src = tmp_path / "published.tif"
    src.write_bytes(b"x" * 100_000)

    def cut_off(response, f, length):
        f.write(response.read(1000))
        raise ConnectionResetError("the CDN hung up")

    monkeypatch.setattr(R.shutil, "copyfileobj", cut_off)
    with pytest.raises(ConnectionResetError):
        R.http_fetch(src.as_uri(), tmp_path / "fetched.tif")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["published.tif"]


def test_a_move_across_filesystems_never_leaves_half_a_file_under_its_name(
        tmp_path, monkeypatch):
    """config.WORK is $RUNNER_TEMP in Actions, which may not be the
    checkout's filesystem: a rename there fails with EXDEV, and the copy
    that replaces it must not be visible to publish.py until it is whole."""
    import errno
    import os

    src = tmp_path / "work" / "flood-frequency.pmtiles"
    src.parent.mkdir()
    src.write_bytes(b"tiles" * 1000)
    dst = tmp_path / "out" / "flood-frequency.pmtiles"
    dst.parent.mkdir()
    real_replace = os.replace

    def replace(a, b):
        if a == src:
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        assert b == dst and a.name.startswith("."), "copied under a hidden name first"
        return real_replace(a, b)

    monkeypatch.setattr(os, "replace", replace)
    R._move(src, dst)
    assert dst.read_bytes() == b"tiles" * 1000
    assert not src.exists()
    assert sorted(p.name for p in dst.parent.iterdir()) == ["flood-frequency.pmtiles"]


def test_artefacts_name_the_commit_and_the_workflow_run(monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", "f" * 40)
    assert R.current_git_sha() == "f" * 40
    assert R.run_url() is None
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "moseskolleh/slmap")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    assert R.run_url() == "https://github.com/moseskolleh/slmap/actions/runs/42"
    monkeypatch.delenv("GITHUB_SHA")
    assert R.current_git_sha() == "unknown" or len(R.current_git_sha()) == 40


def test_missing_credentials_are_a_message_not_a_traceback(monkeypatch, capsys):
    """finalize connects to the bucket only. Without a key it says where one
    should have been, in the alert's words, and exits 1."""
    import gcp

    def no_key():
        raise gcp.CredentialsError("GEE_SERVICE_ACCOUNT_KEY is set but empty")

    monkeypatch.setattr(gcp, "credentials", no_key)
    assert R.main(["finalize"]) == 1
    err = capsys.readouterr().err
    assert "FAILED (CredentialsError)" in err and "Traceback" not in err


def test_nothing_here_writes_the_manifest(run, packager):
    """Only publish.py writes data/manifest.json, and only on a real
    publish: no command of the reconciler may move the layer's status."""
    before = C.MANIFEST.read_bytes()
    world = World()
    world.advance()
    R.main(["status"], services=world.services)
    finalize(world, handoff(run, world.stage(run, 1)))
    world.advance()
    assert C.MANIFEST.read_bytes() == before
