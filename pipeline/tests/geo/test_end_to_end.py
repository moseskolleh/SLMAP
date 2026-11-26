"""The unattended flood pipeline, offline, from an Earth Engine export to a
published, held layer and back to DONE. ROADMAP 3.2, 3.6, 7.4, 10.1.

Each test plays the scheduled workflow's jobs in order, as separate steps
that share only what the jobs share:

  tick      run.py advance: Earth Engine's listing and the staging bucket
            (fakes.fake_ops, fakes.FakeGCSBucket) in; pipeline/out/ and
            handoff.json out
  publish   publish.py, against fakes.FakeS3 in place of R2
  finalize  run.py finalize: the done-marker, then the staged export deleted

and between runs, a fresh job: pipeline/out/ and the handoff start empty,
as on a new runner. The exports are synthetic (fixtures.make_export) over a
small corner of Freetown, so every step runs for real — download, merge, QC,
the download COG, the tiles and their read-back — in seconds.

Whatever path a run takes, the flood layer ends where it started: pending,
uncited, HELD by publish.py's gate. Nothing here may change that, and the
last test pins it.
"""
import copy
import functools
import json
import shutil
import urllib.error
from datetime import UTC, datetime, timedelta

import config as C
import fakes
import palettes
import publish
import pytest
import r2
import rasterio
import rastertiles as RT
import staging
from fixtures import make_export
from flood import run as R

# rio-cogeo 7.0.4 multiplies Affines with `*` inside cog_translate, which
# affine 3 deprecates. Its code, not this repository's.
pytestmark = pytest.mark.filterwarnings("ignore:Use `@` matmul:PendingDeprecationWarning")

NOW = datetime(2026, 11, 25, 4, 41, tzinfo=UTC)
FLOOD = R.LAYER_ID
CDN = "https://data.salone.test"
#: A corner of Freetown about 150 pixels a side at 30 m: the country run's
#: bbox for these tests, so a run collects, checks and renders in seconds.
SMALL = (-13.30, 8.40, -13.26, 8.44)
#: The canary's, likewise.
SMALL_CANARY = (-13.25, 8.45, -13.21, 8.49)


def hours_ago(h: float) -> datetime:
    return NOW - timedelta(hours=h)


class World:
    """Earth Engine, the staging bucket and R2, as the workflow's jobs see
    them, plus the throwaway pipeline/out/ and handoff the jobs pass on."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.bucket = fakes.FakeGCSBucket()
        self.s3 = fakes.FakeS3(bucket="slmap-data")
        self.listing: list[dict] = []
        self.started: list[R.RunId] = []
        self.fetched: list[str] = []
        self.services = R.Services(
            bucket=self.bucket, ops=self.ops, start_export=self.start, now=lambda: NOW,
            fetch=self.fetch, sleep=lambda s: None, git_sha=lambda: "2" * 40,
        )
        self.ticks = 0

    # -- the services -------------------------------------------------------

    def ops(self, description):
        return R.ops_for(description, self.listing)

    def start(self, run):
        self.started.append(run)
        self.listing += fakes.fake_ops(run.description, ("PENDING", NOW, None, None),
                                       project=f"attempt{len(self.started)}")
        return f"TASK{len(self.started)}"

    def fetch(self, url, dest):
        """The CDN in front of R2: a GET of a published key, 404 for any
        other."""
        self.fetched.append(url)
        found = self.s3.objects.get(url.removeprefix(f"{CDN}/"))
        if found is None:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        dest.write_bytes(found.body)

    # -- what Earth Engine does -----------------------------------------------

    def export_succeeds(self, run, *, split=(3, 3), seed=0, **kw) -> list:
        """Earth Engine finishes `run`'s export: the attempt it was running
        (if any) is listed SUCCEEDED, and its files are under the run's
        prefix. Earlier failed attempts stay listed, as Earth Engine keeps
        them."""
        now = self.services.now()
        self.listing = [o for o in self.listing
                        if o["metadata"]["description"] != run.description or
                        o["metadata"]["state"] != "PENDING"]
        self.listing += fakes.fake_ops(
            run.description, ("SUCCEEDED", now - timedelta(hours=6), now - timedelta(hours=1),
                              None, 5400), project=f"done{len(self.listing)}")
        ee_dir = self.tmp / f"ee-{len(self.listing)}"
        paths = make_export(ee_dir, stem=run.description, bbox=run.bbox, split=split, seed=seed,
                            **kw)
        return [self.bucket.put(f"{run.prefix}{p.name}", p.read_bytes(),
                                time_created=now - timedelta(hours=2)) for p in paths]

    # -- the workflow's jobs ----------------------------------------------------

    def new_job(self):
        """A fresh runner: nothing in pipeline/out/ or the handoff."""
        for d in (C.OUT, C.HANDOFF):
            shutil.rmtree(d, ignore_errors=True)

    def tick(self, *flags) -> tuple[int, dict[str, str]]:
        self.ticks += 1
        out = self.tmp / f"github_output_{self.ticks}"
        summary = self.tmp / f"summary_{self.ticks}.md"
        code = R.main(["advance", *flags, "--github-output", str(out), "--summary", str(summary)],
                      services=self.services)
        self.summary = summary.read_text()
        return code, dict(line.split("=", 1) for line in out.read_text().splitlines())

    def publish(self, *flags) -> int:
        return publish.main(list(flags))

    def finalize(self) -> int:
        return R.main(["finalize", "--handoff", str(C.HANDOFF / "handoff.json")],
                      services=self.services)

    def check_publishable(self, handoff=None) -> int:
        """The publish job's keyless check, before publish.py runs for real."""
        return R.main(["check-publishable", "--handoff",
                       str(handoff or C.HANDOFF / "handoff.json")], services=self.services)

    # -- reading the results ----------------------------------------------------

    def out_files(self) -> list[str]:
        if not C.OUT.is_dir():
            return []
        return sorted(p.relative_to(C.OUT).as_posix() for p in C.OUT.rglob("*") if p.is_file())

    def handoff(self) -> dict:
        return json.loads((C.HANDOFF / "handoff.json").read_text())

    def published(self) -> dict:
        """The flood layer in the manifest now live on R2."""
        m = json.loads(self.s3.objects["manifest.json"].body)
        return next(l for l in m["layers"] if l["id"] == FLOOD)

    def under(self, prefix) -> list[str]:
        return [b.name for b in self.bucket.list_blobs(prefix=prefix)]


@pytest.fixture
def world(tmp_path, monkeypatch):
    for name in ("OUT", "WORK", "HANDOFF"):
        monkeypatch.setattr(C, name, tmp_path / name.lower())
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(C.MANIFEST.read_bytes())
    monkeypatch.setattr(C, "MANIFEST", manifest)
    monkeypatch.setattr(C, "BBOX", SMALL)
    monkeypatch.setattr(C, "FREETOWN_BBOX", SMALL_CANARY)
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "slmap-staging")
    monkeypatch.setattr(C, "CDN_BASE", CDN)
    monkeypatch.setattr(C, "R2_ENDPOINT", "https://account.r2.test")
    monkeypatch.setattr(C, "R2_BUCKET", "slmap-data")
    for var in ("GITHUB_RUN_ID", "GITHUB_SHA", "GITHUB_SERVER_URL", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(var, raising=False)
    w = World(tmp_path)
    monkeypatch.setattr(r2, "client", lambda: w.s3)
    # Every tile is still read back and checked; fewer pixels are re-derived
    # by the slow scalar path. geo/test_rastertiles.py holds that path to the
    # full count.
    monkeypatch.setattr(RT, "verify_tiles", functools.partial(RT.verify_tiles, samples=400))
    return w


@pytest.fixture(autouse=True)
def the_real_manifest_is_never_written():
    before = C.MANIFEST.read_bytes()
    yield
    assert C.MANIFEST.read_bytes() == before, "data/manifest.json was written by a test"


def first_month(world) -> tuple[R.RunId, list]:
    """The run due, exported, collected, published and finalized."""
    run = R.expected_run(NOW.date())
    staged = world.export_succeeds(run)
    assert world.tick()[0] == 0
    assert world.publish() == 0
    assert world.finalize() == 0
    return run, staged


def held(layer: dict) -> bool:
    return layer["status"] == "pending" and layer["citation"] is None


# --- the first month ---------------------------------------------------------------------


def test_first_month(world, capsys):
    run = R.expected_run(NOW.date())
    staged = world.export_succeeds(run, split=(3, 3))
    assert len(staged) == 9

    # tick: collect, check, build; nothing leaves the bucket yet.
    code, outputs = world.tick()
    assert code == 0
    assert outputs == {"action": "process", "built": "true", "canary": "false",
                       "description": run.description}
    assert world.out_files() == [R.DOWNLOAD_REL, R.TILES_REL]
    assert world.bucket.deleted == []
    assert not (C.WORK / run.description).exists(), "the scratch space is cleaned up"
    h = world.handoff()
    cog, tiles = C.OUT / R.DOWNLOAD_REL, C.OUT / R.TILES_REL
    cog_sha, tiles_sha = publish.sha256_of(cog), publish.sha256_of(tiles)
    assert h["artefacts"] == {R.DOWNLOAD_REL: {"sha256": cog_sha, "bytes": cog.stat().st_size},
                              R.TILES_REL: {"sha256": tiles_sha, "bytes": tiles.stat().st_size}}
    assert h["staged"] == [{"name": b.name, "generation": b.generation} for b in staged]
    assert h["source_sha256"] == staging.data_digest(cog)
    assert h["ee_operation"]["eecu_seconds"] == 5400 and h["qc"]["valid_fraction"] > 0.5
    assert "| Staged | 9 file(s)" in world.summary and "1.50 EECU-hours" in world.summary
    with rasterio.open(cog) as src:
        assert src.tags()["SLMAP_EE_OPERATION"] == h["ee_operation"]["name"]
        assert src.tags()["SLMAP_GATE"].startswith("held: ")
    capsys.readouterr()

    # publish: content-addressed keys, a download entry, still held.
    assert world.publish() == 0
    assert "uploaded but HELD at pending: flood-frequency" in capsys.readouterr().out
    layer = world.published()
    tiles_key = publish.content_key(R.TILES_REL, tiles_sha)
    cog_key = publish.content_key(R.DOWNLOAD_REL, cog_sha)
    assert layer["url"] == tiles_key
    assert layer["downloads"] == [{"url": cog_key, "format": "COG", "bytes": cog.stat().st_size,
                                   "sha256": cog_sha, "licence": C.DATA_LICENCE}]
    assert held(layer)
    assert set(world.s3.objects) == {"manifest.json", tiles_key, cog_key}

    # finalize: the marker names what was published; exactly what was
    # collected is deleted.
    assert world.finalize() == 0
    marker, _ = R.read_marker(world.bucket, run)
    assert marker["keys"] == {R.TILES_REL: tiles_key, R.DOWNLOAD_REL: cog_key}
    assert marker["packager"] == R.packager_digest(publish.load(), R.flood_layer(publish.load()))
    assert sorted(world.bucket.deleted) == sorted((b.name, b.generation) for b in staged)
    assert world.under(run.prefix) == []


def test_second_tick_is_done(world):
    run, _ = first_month(world)
    world.new_job()
    calls, deleted = len(world.s3.calls), list(world.bucket.deleted)

    code, outputs = world.tick()
    assert (code, outputs["action"], outputs["built"]) == (0, "done", "false")
    assert world.out_files() == []
    assert len(world.s3.calls) == calls, "a DONE tick uploads nothing"
    assert world.bucket.deleted == deleted, "and deletes nothing"
    assert world.started == []


def test_a_dry_run_builds_but_publishes_deletes_and_marks_nothing(world, capsys):
    """How the first real run is checked before it is trusted: the
    artefacts are built and publish.py's credential-free checks pass, and
    the bucket is exactly as it was."""
    run = R.expected_run(NOW.date())
    staged = world.export_succeeds(run)
    code, outputs = world.tick("--dry-run")
    assert (code, outputs["built"]) == (0, "true")
    assert world.handoff()["dry_run"] is True
    assert world.publish("--dry-run", "--fail-on-orphans") == 0
    assert world.s3.calls == []
    assert world.finalize() == 1
    assert world.bucket.deleted == [] and world.bucket.get_blob(run.marker) is None
    assert sorted(world.under(run.prefix)) == sorted(b.name for b in staged)


# --- what changes, and what does not ---------------------------------------------------


def test_palette_edit_repackages_without_ee(world, monkeypatch, capsys):
    """A colour stop changes after publication. The tiles no longer match the
    legend, so they are re-rendered from the published download, fetched from
    the CDN, with no Earth Engine run; the download is re-tagged, its numbers
    unchanged."""
    run, _ = first_month(world)
    before = world.published()
    old_source = R.read_marker(world.bucket, run)[0]["source_sha256"]
    world.new_job()

    edited = copy.deepcopy(palettes.load())
    edited["palettes"]["water"][-1] = "#0369a2"
    monkeypatch.setattr(palettes, "load", lambda *a, **k: copy.deepcopy(edited))

    code, outputs = world.tick()
    assert (code, outputs["action"], outputs["built"]) == (0, "repackage", "true")
    assert world.started == [], "no Earth Engine export"
    assert world.fetched == [f"{CDN}/manifest.json", f"{CDN}/{before['downloads'][0]['url']}"]
    cog = C.OUT / R.DOWNLOAD_REL
    assert staging.data_digest(cog) == old_source
    assert world.handoff()["staged"] == []

    assert world.publish() == 0
    after = world.published()
    assert after["url"] != before["url"]
    assert after["downloads"][0]["url"] != before["downloads"][0]["url"]
    assert held(after)
    with rasterio.open(cog) as src:
        assert src.tags()["SLMAP_SOURCE_SHA256"] == old_source
        assert src.tags()["SLMAP_PACKAGER"] == world.handoff()["packager"]

    assert world.finalize() == 0
    marker, _ = R.read_marker(world.bucket, run)
    assert marker["action"] == "repackage"
    assert marker["packager"] == world.handoff()["packager"]
    world.new_job()
    assert world.tick()[1]["action"] == "done"


def test_a_rolled_back_run_is_never_repackaged_back_live(world, monkeypatch, capsys):
    """docs/runbook.md's rollback replaces manifest.json on R2 by hand and
    leaves the bad run's done-marker. The next legend, citation or methods
    edit changes the packager digest; REPACKAGE must not then re-render the
    rolled-back download and put it live again. It fails, builds nothing,
    and the live manifest stays the rolled-back one."""
    # The manifest from before the bad publish: nothing published yet.
    rolled_back = C.MANIFEST.read_bytes()
    run, _ = first_month(world)
    # Roll back to it, as the runbook does.
    r2.put_manifest(world.s3, "slmap-data", rolled_back)
    assert world.published()["url"] is None
    world.new_job()
    calls = len(world.s3.calls)

    edited = copy.deepcopy(palettes.load())
    edited["palettes"]["water"][-1] = "#0369a2"
    monkeypatch.setattr(palettes, "load", lambda *a, **k: copy.deepcopy(edited))
    code, outputs = world.tick()
    assert (code, outputs["action"], outputs["built"]) == (1, "repackage", "false")
    assert world.fetched == [f"{CDN}/manifest.json"], "the rolled-back download is not fetched"
    assert world.out_files() == [] and not (C.HANDOFF / "handoff.json").exists()
    assert world.s3.objects["manifest.json"].body == rolled_back
    assert len(world.s3.calls) == calls
    assert "it was rolled back or replaced" in capsys.readouterr().err
    assert R.read_marker(world.bucket, run)[0]["action"] == "process", "the marker is untouched"


def test_an_older_runs_publish_is_refused_once_a_later_one_is_live(world, monkeypatch, tmp_path):
    """Yesterday's publish failed; today's tick rebuilt from the same staged
    export, published and finalized. 'Re-run failed jobs' on yesterday's
    run would put its artefacts and its commit's manifest back over
    today's. The keyless check before publish.py refuses it, and passes the
    run that is live retrying its own publish."""
    run = R.expected_run(NOW.date())
    world.export_succeeds(run)
    assert world.tick()[0] == 0
    yesterday = tmp_path / "yesterday-handoff.json"
    shutil.copyfile(C.HANDOFF / "handoff.json", yesterday)
    world.s3.fail_after_puts = 1
    assert world.publish() == 1

    world.new_job()
    world.s3.fail_after_puts = None
    world.services.now = lambda: NOW + timedelta(days=1)
    # A commit landed in between, so today's files are not yesterday's. (Two
    # ticks of one commit build the same bytes, and re-publishing those
    # changes nothing: the check lets them through.)
    world.services.git_sha = lambda: "3" * 40
    monkeypatch.setattr(publish, "now", lambda: (NOW + timedelta(days=1, hours=1)).isoformat())
    assert world.tick()[1]["action"] == "process"
    assert world.check_publishable() == 0
    assert world.publish() == 0
    assert world.finalize() == 0

    assert world.check_publishable(yesterday) == 1
    assert world.check_publishable() == 0, "today's own publish, retried"


def test_the_download_is_moved_into_out_before_the_tiles(world, monkeypatch):
    """Alone, a download is refused by publish.py: a move cut short between
    the two can then never publish tiles without their download."""
    run = R.expected_run(NOW.date())
    world.export_succeeds(run)
    order, real = [], R._move

    def recording(src, dst):
        order.append(dst.relative_to(C.OUT).as_posix())
        real(src, dst)

    monkeypatch.setattr(R, "_move", recording)
    assert world.tick()[0] == 0
    assert order == [R.DOWNLOAD_REL, R.TILES_REL]


def test_process_refuses_an_object_older_than_the_export(world, capsys):
    """An object created before the export started was left by an earlier
    export of the same name; collecting it would mix two exports."""
    run = R.expected_run(NOW.date())
    staged = world.export_succeeds(run)
    name = staged[0].name
    world.bucket.put(name, world.bucket.get_blob(name).download_as_bytes(),
                     time_created=hours_ago(30))
    code, outputs = world.tick()
    assert (code, outputs["built"]) == (1, "false")
    assert world.out_files() == []
    err = capsys.readouterr().err
    assert "left from an earlier export" in err and name.rsplit("/", 1)[-1] in err


def test_publish_failure_keeps_staged(world):
    """R2 fails part-way through the upload. finalize does not run, the
    staged export stays, and the next tick builds and publishes it again."""
    run = R.expected_run(NOW.date())
    staged = world.export_succeeds(run)
    assert world.tick()[0] == 0
    world.s3.fail_after_puts = 1
    assert world.publish() == 1
    assert "manifest.json" not in world.s3.objects
    # The workflow's finalize runs only after publish succeeded.
    assert world.bucket.deleted == []
    assert sorted(world.under(run.prefix)) == sorted(b.name for b in staged)

    world.new_job()
    world.s3.fail_after_puts = None
    code, outputs = world.tick()
    assert (code, outputs["action"]) == (0, "process")
    assert world.publish() == 0
    assert world.finalize() == 0
    assert world.under(run.prefix) == []
    assert held(world.published())


def test_single_file_ee_cog(world):
    """An unsplit export is one COG, which Earth Engine writes with its own
    overviews. It goes through the same merge, and is only ever read."""
    run = R.expected_run(NOW.date())
    [staged] = world.export_succeeds(run, split=None, as_ee_cog=True)
    original = world.bucket.get_blob(staged.name).download_as_bytes()
    code, outputs = world.tick()
    assert (code, outputs["built"]) == (0, "true")
    assert world.publish("--dry-run", "--fail-on-orphans") == 0
    assert world.bucket.get_blob(staged.name).download_as_bytes() == original


def test_threshold_change_between_start_and_collect(world, monkeypatch):
    """A threshold merged while the export ran: the export in the bucket was
    computed with the old one, so it is never collected under the new one.
    The run due has a new name, and starts its own export."""
    before = R.expected_run(NOW.date())
    staged = world.export_succeeds(before)
    monkeypatch.setattr(C, "S1_WATER_THRESHOLD_DB", C.S1_WATER_THRESHOLD_DB - 1)

    code, outputs = world.tick()
    assert (code, outputs["action"], outputs["built"]) == (0, "start", "false")
    [after] = world.started
    assert after.description != before.description
    assert outputs["description"] == after.description
    assert world.bucket.deleted == []
    assert sorted(world.under(before.prefix)) == sorted(b.name for b in staged)
    assert world.out_files() == []


def test_an_export_that_fails_its_checks_is_kept_for_a_person(world, capsys):
    """Frequency scaled to a percentage in one file: QC refuses it, nothing
    reaches pipeline/out/, and the staged export stays, so a fix to the code
    would need no new export."""
    run = R.expected_run(NOW.date())

    def percent(f):
        if f.index == (1, 1):
            valid = f.bands[0] != C.EXPORT_NODATA
            f.bands[0][valid] *= 100
        return f

    staged = world.export_succeeds(run, mutate=percent)
    code, outputs = world.tick()
    assert (code, outputs["action"], outputs["built"]) == (1, "process", "false")
    assert world.out_files() == []
    assert world.bucket.deleted == []
    assert sorted(world.under(run.prefix)) == sorted(b.name for b in staged)
    assert "| QC | valid" in world.summary and "frequency outside 0-1" in world.summary
    assert "The staged export is kept" in capsys.readouterr().err


# --- the canary ----------------------------------------------------------------------------


def test_canary(world):
    """Freetown in small files: collected, merged from a split, checked and
    packaged as a real run is, then thrown away. It never reaches R2, never
    writes a marker, and leaves nothing staged."""
    canary = R.expected_run(NOW.date(), canary=True, nonce="77")
    staged = world.export_succeeds(canary, split=(4, 4))
    assert len(staged) == 16
    code, outputs = world.tick("--canary", "--nonce", "77")
    assert outputs == {"action": "process", "built": "true", "canary": "true",
                       "description": canary.description}
    assert code == 0
    assert world.handoff()["run"]["canary"] is True
    # The tick job's credential-free check runs for a canary too.
    assert world.publish("--dry-run", "--fail-on-orphans") == 0

    assert world.finalize() == 0
    assert world.s3.calls == []
    assert world.under("state/") == []
    assert world.under(canary.prefix) == []
    assert sorted(world.bucket.deleted) == sorted((b.name, b.generation) for b in staged)


def test_the_canary_starts_waits_and_collects_in_one_dispatch(world):
    """The workflow dispatches the canary with --wait-minutes: one job
    starts the export, waits for it, and builds."""
    canary = R.expected_run(NOW.date(), canary=True, nonce="88")

    def earth_engine_finishes(seconds):
        world.export_succeeds(canary, split=(2, 2))

    world.services.sleep = earth_engine_finishes
    code, outputs = world.tick("--canary", "--nonce", "88", "--wait-minutes", "30")
    assert (code, outputs["action"], outputs["built"]) == (0, "process", "true")
    assert world.started == [canary]


# --- held, whatever happens -------------------------------------------------------------


def test_flood_ends_pending_on_every_path(world, monkeypatch, capsys):
    """Publishing a layer is not promoting it. However the run gets to R2 —
    first month, repackage, or a retry after Earth Engine failed — the live
    manifest says pending, with no citation, and publish.py says why."""
    def published_held():
        out = capsys.readouterr().out
        assert "uploaded but HELD at pending: flood-frequency" in out
        assert held(world.published())
        assert held(R.flood_layer(publish.load()))

    run, _ = first_month(world)
    published_held()

    world.new_job()
    edited = copy.deepcopy(palettes.load())
    edited["palettes"]["water"][0] = "#f0f9fe"
    monkeypatch.setattr(palettes, "load", lambda *a, **k: copy.deepcopy(edited))
    assert world.tick()[1]["action"] == "repackage"
    assert world.publish() == 0
    published_held()
    assert world.finalize() == 0

    # Next month: Earth Engine fails once, the retry succeeds.
    world.new_job()
    later = NOW + timedelta(days=31)
    world.services.now = lambda: later
    december = R.expected_run(later.date())
    assert december.description != run.description
    world.listing += fakes.fake_ops(december.description,
                                    ("FAILED", later - timedelta(hours=9),
                                     later - timedelta(hours=8), "Computation timed out."))
    code, outputs = world.tick()
    assert (code, outputs["action"]) == (1, "retry")
    assert world.started == [december]
    world.export_succeeds(december)
    code, outputs = world.tick()
    assert (code, outputs["action"]) == (0, "process")
    assert world.publish() == 0
    published_held()
    assert world.finalize() == 0
    world.new_job()
    assert world.tick()[1]["action"] == "done"
