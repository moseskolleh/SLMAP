"""flood/run.py: which export the flood layer is due, and what to do about it.
ROADMAP 3.2, 3.5, 10.1.

The unattended pipeline is one decision made every day: wait, start, retry,
collect, re-render, or ask for a person. Every rule of it is here, against
fakes.fake_ops and fakes.FakeGCSBucket, because the real services cannot be
reached from a test and a rule that misfires costs an eleven-year Earth
Engine export or publishes the wrong month.

Light tier: run.py imports neither Earth Engine nor any Google library until
it connects, and nothing here connects.
"""
import copy
import json
import math
import re
from datetime import UTC, date, datetime, timedelta

import config as C
import fakes
import palettes
import publish
import pytest
from flood import run as R
from flood import wofs

NOW = datetime(2026, 11, 25, 4, 41, tzinfo=UTC)
EE_DESCRIPTION = re.compile(r"[A-Za-z0-9_-]{1,100}")


def ops(run: R.RunId, *specs) -> list[R.Op]:
    """This run's operations, parsed as ee_ops parses listOperations."""
    return R.ops_for(run.description, fakes.fake_ops(run.description, *specs))


def hours_ago(h: float) -> datetime:
    return NOW - timedelta(hours=h)


def days_ago(d: float) -> datetime:
    return NOW - timedelta(days=d)


@pytest.fixture
def run() -> R.RunId:
    return R.expected_run(NOW.date())


# --- 3.5: the run due trails the calendar by the ingest lag ---------------------------


@pytest.mark.parametrize(
    ("today", "end"),
    [
        # Day 3: Earth Engine may not yet hold November's last passes.
        (date(2026, 12, 3), "2026-11-01"),
        (date(2026, 12, 5), "2026-11-01"),
        # Day 6: November is complete.
        (date(2026, 12, 6), "2026-12-01"),
        # Across the year: 3 January less 5 days is 29 December.
        (date(2027, 1, 3), "2026-12-01"),
        (date(2027, 1, 6), "2027-01-01"),
    ],
)
def test_the_run_due_waits_for_earth_engine_to_ingest_the_month(today, end):
    assert R.expected_end(today) == end


def test_without_a_lag_the_run_due_is_the_calendar_month():
    """default_end and its tests stay: the lag is applied to the date it is
    given, not written into it."""
    assert R.expected_end(date(2026, 12, 3), lag_days=0) == "2026-12-01"
    assert R.expected_end(date(2026, 12, 3), lag_days=0) == wofs.default_end(date(2026, 12, 3))


def test_the_lag_is_read_from_config_when_called(monkeypatch):
    monkeypatch.setattr(C, "S1_INGEST_LAG_DAYS", 0)
    assert R.expected_end(date(2026, 12, 3)) == "2026-12-01"


def test_the_period_across_a_year_boundary_names_the_last_complete_month():
    assert R.expected_run(date(2027, 1, 3)).period == "2015-01_2026-11"


# --- identity: a run is named for what it computes ------------------------------------


def test_the_identity_covers_every_setting_that_changes_an_exported_pixel():
    """Pinned, so a pixel-changing setting cannot be added to the export without
    a decision about whether it belongs in the identity. EXPORT_FILE_DIM does
    not: it only decides how the files are cut."""
    assert set(R.export_params(C.BBOX)) == {
        "FLOOD_START", "MIN_VALID_OBSERVATIONS", "S1_WATER_THRESHOLD_DB",
        "S1_EDGE_MIN_ANGLE", "S1_EDGE_MAX_ANGLE", "EXPORT_NODATA",
        "PERMANENT_WATER_MAX_OCCURRENCE", "EXPORT_SCALE_M", "FLOOD_ALGORITHM_VERSION",
        "bbox", "crs",
    }
    assert R.export_params(C.BBOX)["crs"] == "EPSG:4326"


def test_the_params_hash_ignores_key_order():
    p = R.export_params(C.BBOX)
    assert R.params_hash(p) == R.params_hash(dict(reversed(list(p.items()))))
    assert re.fullmatch(r"[0-9a-f]{10}", R.params_hash(p))


def _changed(value):
    if isinstance(value, bool):
        return not value
    if isinstance(value, int | float):
        return value + 1
    if isinstance(value, str):
        return value + "x"
    if isinstance(value, list):
        return [*value[:-1], value[-1] + 0.01]
    raise TypeError(value)


@pytest.mark.parametrize("key", sorted(R.export_params(C.BBOX)))
def test_the_params_hash_changes_with_any_one_param(key):
    p = R.export_params(C.BBOX)
    assert R.params_hash({**p, key: _changed(p[key])}) != R.params_hash(p)


@pytest.mark.parametrize(
    "name",
    ["FLOOD_START", "MIN_VALID_OBSERVATIONS", "S1_WATER_THRESHOLD_DB", "S1_EDGE_MIN_ANGLE",
     "S1_EDGE_MAX_ANGLE", "EXPORT_NODATA", "PERMANENT_WATER_MAX_OCCURRENCE", "EXPORT_SCALE_M",
     "FLOOD_ALGORITHM_VERSION", "BBOX"],
)
def test_a_threshold_merged_mid_export_names_a_different_run(monkeypatch, name):
    """The guard against labelling an export with thresholds it was not
    computed with: change one, and the run in flight is no longer the run
    due, so it is never collected."""
    before = R.expected_run(NOW.date())
    value = getattr(C, name)
    monkeypatch.setattr(C, name, tuple(_changed(list(value))) if name == "BBOX"
                        else _changed(value))
    after = R.expected_run(NOW.date())
    assert after.params_hash != before.params_hash
    assert after.description != before.description
    assert after.prefix != before.prefix


def test_the_file_size_is_not_part_of_the_identity(monkeypatch):
    before = R.expected_run(NOW.date())
    monkeypatch.setattr(C, "EXPORT_FILE_DIM", 2 * C.EXPORT_FILE_DIM)
    after = R.expected_run(NOW.date())
    assert after.description == before.description
    assert after.file_dim == 2 * before.file_dim


def test_a_run_names_its_export_prefix_objects_and_marker(run):
    d = run.description
    assert d == f"flood-frequency_2015-01_2026-10_{run.params_hash}"
    assert EE_DESCRIPTION.fullmatch(d)
    assert run.prefix == f"flood/{d}/"
    assert run.object_stem == f"flood/{d}/{d}"
    assert run.marker == f"state/flood-frequency/{d}.json"
    assert run.bbox == C.BBOX and run.file_dim == C.EXPORT_FILE_DIM and not run.canary
    # The marker sits outside the prefixes the bucket's lifecycle rule reaps.
    assert not run.marker.startswith(("flood/", "canary/"))


def test_a_canary_never_shares_a_name_or_prefix_with_the_real_run(run):
    canary = R.expected_run(NOW.date(), canary=True, nonce="12345678901")
    assert canary.description.startswith("flood-frequency-canary_2015-01_2026-10_")
    assert canary.description.endswith("_12345678901")
    assert EE_DESCRIPTION.fullmatch(canary.description)
    assert canary.prefix == f"canary/flood/{canary.description}/"
    assert canary.object_stem == canary.prefix + canary.description
    assert canary.bbox == C.FREETOWN_BBOX
    assert canary.file_dim == R.CANARY_FILE_DIM != run.file_dim
    assert canary.params_hash != run.params_hash
    other = R.expected_run(NOW.date(), canary=True, nonce="12345678902")
    assert other.prefix != canary.prefix


def test_the_canary_export_is_always_split():
    """The canary exists to exercise the merge every time it runs. At 30 m its
    Freetown box must come out as several files a side, or it tests the
    single-file path the country export never takes."""
    pixel_deg = C.EXPORT_SCALE_M / 111319.49079327357
    west, south, east, north = C.FREETOWN_BBOX
    cols = math.ceil(math.ceil((east - west) / pixel_deg) / R.CANARY_FILE_DIM)
    rows = math.ceil(math.ceil((north - south) / pixel_deg) / R.CANARY_FILE_DIM)
    assert (rows, cols) == (4, 4)


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"canary": True, "nonce": ""}, "needs a nonce"),
        ({"canary": True, "nonce": "a/b"}, "needs a nonce"),
        ({"canary": True, "nonce": "9" * 60}, "not a valid Earth Engine description"),
        ({"canary": False, "nonce": "123"}, "only a canary takes a nonce"),
        ({"file_dim": 300}, "multiple of 256"),
        ({"file_dim": 0}, "multiple of 256"),
    ],
)
def test_a_run_that_earth_engine_or_the_reconciler_could_not_tell_apart_is_refused(
    run, kwargs, match
):
    fields = {"period": run.period, "end": run.end, "params": run.params,
              "params_hash": run.params_hash, "bbox": run.bbox, **kwargs}
    with pytest.raises(ValueError, match=match):
        R.RunId(**fields)


def test_both_file_sizes_are_multiples_of_earth_engines_shard_size():
    assert C.EXPORT_FILE_DIM % R.EE_SHARD_SIZE == 0
    assert R.CANARY_FILE_DIM % R.EE_SHARD_SIZE == 0


# --- reading Earth Engine's operations ------------------------------------------------


def test_operations_parse_with_times_errors_and_cost(run):
    [failed, succeeded] = ops(
        run,
        ("FAILED", hours_ago(10), hours_ago(9), "Earth Engine capacity exceeded"),
        ("SUCCEEDED", days_ago(3), days_ago(2), None, 7200),
    )
    assert failed.state == "FAILED" and failed.error == "Earth Engine capacity exceeded"
    assert failed.create_time == hours_ago(10) and failed.create_time.tzinfo is not None
    assert failed.end_time == hours_ago(9)
    assert failed.description == run.description
    assert succeeded.error is None and succeeded.eecu_seconds == 7200.0


def test_operations_are_this_runs_newest_first_whatever_order_they_come_in(run):
    listing = (fakes.fake_ops("flood-frequency_2015-01_2026-09_0123456789",
                              ("RUNNING", hours_ago(1), None, None))
               + fakes.fake_ops(run.description, ("FAILED", days_ago(3), days_ago(3), "x"),
                                ("FAILED", days_ago(2), days_ago(2), "y"),
                                ("SUCCEEDED", days_ago(1), days_ago(1), None)))
    found = R.ops_for(run.description, listing)
    assert [o.state for o in found] == ["SUCCEEDED", "FAILED", "FAILED"]
    assert [o.error for o in found] == [None, "y", "x"]


def test_nanosecond_timestamps_parse():
    assert R.parse_time("2026-11-25T04:41:00.123456789Z") == datetime(
        2026, 11, 25, 4, 41, 0, 123456, tzinfo=UTC)


def test_an_operation_missing_what_decisions_rest_on_is_an_error_not_no_export(run):
    [raw] = fakes.fake_ops(run.description, ("RUNNING", hours_ago(1), None, None))
    del raw["metadata"]["createTime"]
    with pytest.raises(ValueError, match="createTime"):
        R.ops_for(run.description, [raw])
    with pytest.raises(ValueError, match="time zone"):
        R.parse_time("2026-11-25T04:41:00")


# --- decide() -------------------------------------------------------------------------

PACKAGER = "0123456789ab"
MARKER = {"packager": PACKAGER}
A = R.Action


def _cases():
    """(id, ops specs, staged, marker, force, action, reason fragment)."""
    lifecycle = C.STAGING_LIFECYCLE_DAYS
    return [
        ("nothing-yet", [], 0, None, False, A.START, "no export"),
        ("running", [("RUNNING", hours_ago(2), None, None)], 0, None, False, A.WAIT, "RUNNING"),
        ("pending", [("PENDING", hours_ago(1), None, None)], 0, None, False, A.WAIT, "PENDING"),
        ("cancelling", [("CANCELLING", hours_ago(1), None, None)], 0, None, False, A.WAIT,
         "CANCELLING"),
        ("stuck", [("PENDING", hours_ago(C.EXPORT_MAX_HOURS + 1), None, None)], 0, None, False,
         A.FAIL, "stuck"),
        # The marker is not consulted while an export runs: a forced export
        # has superseded it.
        ("marker-and-running", [("RUNNING", hours_ago(2), None, None)], 0, MARKER, False,
         A.WAIT, "RUNNING"),
        ("an-older-export-still-running",
         [("FAILED", hours_ago(1), hours_ago(1), "boom"), ("RUNNING", hours_ago(5), None, None)],
         0, None, False, A.WAIT, "RUNNING"),
        ("done", [("SUCCEEDED", days_ago(20), days_ago(19), None)], 0, MARKER, False, A.DONE,
         "published"),
        ("done-with-leftovers", [("SUCCEEDED", days_ago(2), days_ago(1), None)], 4, MARKER,
         False, A.DONE, "published"),
        ("done-record-expired", [], 0, MARKER, False, A.DONE, "published"),
        ("legend-changed", [], 0, {"packager": "ffffffffffff"}, False, A.REPACKAGE,
         "ffffffffffff"),
        ("collect", [("SUCCEEDED", hours_ago(6), hours_ago(1), None)], 16, None, False,
         A.PROCESS, "succeeded"),
        # Earth Engine forgets old operations; the files are what count.
        ("collect-record-expired", [], 16, None, False, A.PROCESS, "no export record"),
        ("collect-after-retries",
         [("SUCCEEDED", hours_ago(6), hours_ago(1), None),
          ("FAILED", days_ago(2), days_ago(2), "x"), ("FAILED", days_ago(3), days_ago(3), "y")],
         16, None, False, A.PROCESS, "succeeded"),
        ("staged-and-failed", [("FAILED", hours_ago(6), hours_ago(1), "quota")], 3, None, False,
         A.RETRY, "quota"),
        ("failed", [("FAILED", hours_ago(6), hours_ago(1), "quota")], 0, None, False, A.RETRY,
         "attempt 2 of 3"),
        ("cancelled", [("CANCELLED", hours_ago(6), hours_ago(1), None)], 0, None, False,
         A.RETRY, "CANCELLED"),
        ("third-attempt",
         [("FAILED", hours_ago(6), hours_ago(1), "b"), ("CANCELLED", days_ago(2), days_ago(2),
                                                        None)],
         0, None, False, A.RETRY, "attempt 3 of 3"),
        ("exhausted",
         [("FAILED", hours_ago(6), hours_ago(1), "quota exceeded"),
          ("FAILED", days_ago(2), days_ago(2), "b"), ("FAILED", days_ago(3), days_ago(3), "c")],
         0, None, False, A.FAIL, "attempts exhausted"),
        ("exhausted-with-staged",
         [("FAILED", hours_ago(6), hours_ago(1), "quota exceeded"),
          ("CANCELLED", days_ago(2), days_ago(2), None), ("FAILED", days_ago(3), days_ago(3), "c")],
         5, None, False, A.FAIL, "quota exceeded"),
        ("reaped-by-lifecycle",
         [("SUCCEEDED", days_ago(lifecycle + 2), days_ago(lifecycle + 1), None)], 0, None, False,
         A.START, "lifecycle"),
        ("succeeded-but-nothing-staged",
         [("SUCCEEDED", days_ago(lifecycle - 2), days_ago(lifecycle - 1), None)], 0, None, False,
         A.FAIL, "wrong bucket, IAM or naming"),
        ("force", [("SUCCEEDED", days_ago(20), days_ago(19), None)], 0, MARKER, True, A.START,
         "forced"),
        ("force-after-exhaustion",
         [("FAILED", hours_ago(6), hours_ago(1), "a"), ("FAILED", days_ago(2), days_ago(2), "b"),
          ("FAILED", days_ago(3), days_ago(3), "c")], 0, None, True, A.START, "forced"),
        ("force-while-running", [("RUNNING", hours_ago(2), None, None)], 0, MARKER, True,
         A.FAIL, "cancel it in the Earth Engine task manager"),
    ]


@pytest.mark.parametrize(
    ("specs", "staged", "marker", "force", "action", "fragment"),
    [c[1:] for c in _cases()],
    ids=[c[0] for c in _cases()],
)
def test_decide(run, specs, staged, marker, force, action, fragment):
    d = R.decide(run, ops=ops(run, *specs), staged_count=staged, marker=marker,
                 packager=PACKAGER, now=NOW, force=force)
    assert (d.action, fragment in d.reason) == (action, True), d.reason


def test_an_operation_state_nobody_wrote_a_rule_for_fails_loudly(run):
    for staged in (0, 3):
        odd = R.Op(name="projects/p/operations/X", state="SUSPENDED",
                   description=run.description, create_time=hours_ago(1))
        d = R.decide(run, ops=[odd], staged_count=staged, marker=None, packager=PACKAGER,
                     now=NOW)
        assert d.action == A.FAIL and "SUSPENDED" in d.reason


def test_a_retry_quotes_earth_engine_and_carries_the_failed_operation(run):
    found = ops(run, ("FAILED", hours_ago(6), hours_ago(1), "User memory limit exceeded."))
    d = R.decide(run, ops=found, staged_count=0, marker=None, packager=PACKAGER, now=NOW)
    assert d.action == A.RETRY
    assert "User memory limit exceeded." in d.reason
    assert d.op == found[0]


def test_a_stuck_export_is_reported_never_cancelled(run):
    found = ops(run, ("RUNNING", hours_ago(C.EXPORT_MAX_HOURS + 5), None, None))
    d = R.decide(run, ops=found, staged_count=0, marker=None, packager=PACKAGER, now=NOW)
    assert d.action == A.FAIL
    assert "never cancelled automatically" in d.reason and found[0].name in d.reason


@pytest.mark.parametrize(
    ("action", "code"),
    [(A.DONE, 0), (A.WAIT, 0), (A.START, 0), (A.PROCESS, 0), (A.REPACKAGE, 0), (A.RETRY, 1),
     (A.FAIL, 1)],
)
def test_exit_codes_keep_a_self_healing_failure_loud(action, code):
    """RETRY starts the next attempt and still exits 1, so a failure Earth
    Engine reported reaches the alert even when the pipeline recovers."""
    assert R.Decision(action, "why").exit_code == code


def test_every_action_has_a_lower_case_name_for_the_workflow_outputs():
    assert [str(a) for a in A] == ["done", "wait", "start", "retry", "process", "repackage",
                                   "fail"]


# --- packager_digest: when the published files no longer say what the manifest says --


@pytest.fixture
def flood(manifest):
    return R.flood_layer(manifest)


def test_the_packager_digest_is_stable(manifest, flood):
    assert R.packager_digest(manifest, flood) == R.packager_digest(copy.deepcopy(manifest),
                                                                   copy.deepcopy(flood))
    assert re.fullmatch(r"[0-9a-f]{12}", R.packager_digest(manifest, flood))


def test_a_colour_stop_change_repackages(manifest, flood):
    doc = palettes.load()
    edited = copy.deepcopy(doc)
    edited["palettes"]["water"][-1] = "#0369a2"
    assert R.packager_digest(manifest, flood, edited) != R.packager_digest(manifest, flood, doc)


@pytest.mark.parametrize(
    ("field", "value"),
    [("domain", [0, 50]), ("unit", "fraction of observations"), ("palette", "terrain"),
     ("citation", "Salone Watch (2027). Flood frequency. doi:10.0000/example")],
)
def test_a_legend_or_citation_change_repackages(manifest, flood, field, value):
    assert R.packager_digest(manifest, {**flood, field: value}) != R.packager_digest(
        manifest, flood)


def test_a_corrected_citation_repackages_though_the_gate_has_not_moved(manifest, flood):
    """The citation is tagged into the download. Correcting it changes no
    blocking reason, so only the citation itself can make the digest move."""
    first = {**flood, "citation": "Salone Watch (2027). Flood frequency. v1"}
    second = {**flood, "citation": "Salone Watch (2027). Flood frequency. v2"}
    assert publish.blocking_reasons(manifest, first) == publish.blocking_reasons(manifest, second)
    assert R.packager_digest(manifest, first) != R.packager_digest(manifest, second)


def test_titles_and_blurbs_are_in_neither_file_and_do_not_repackage(manifest, flood):
    edited = {**flood, "title": {"en": "Water", "kri": "Wata"}, "blurb": {"en": "Elsewhere."}}
    assert R.packager_digest(manifest, edited) == R.packager_digest(manifest, flood)


def test_the_methods_page_being_written_repackages(manifest, flood, monkeypatch, tmp_path):
    """The gate is tagged into the download. When the methods page loses TO BE
    WRITTEN the gate changes, and the published files must say so. The real
    page is not touched: config's ROOT is pointed at a copy."""
    real = (C.ROOT / "docs" / "methods" / "flood-frequency.md").read_text()
    assert "TO BE WRITTEN" in real
    before = R.packager_digest(manifest, flood)

    methods = tmp_path / "docs" / "methods"
    methods.mkdir(parents=True)
    page = methods / "flood-frequency.md"
    monkeypatch.setattr(C, "ROOT", tmp_path)

    page.write_text(real)
    assert R.packager_digest(manifest, flood) == before, "the copy must stand in for the page"
    page.write_text(real.replace("TO BE WRITTEN", "Written."))
    assert R.packager_digest(manifest, flood) != before


def test_a_new_tiler_version_repackages(manifest, flood, monkeypatch):
    before = R.packager_digest(manifest, flood)
    monkeypatch.setattr(C, "RASTER_PACKAGER_VERSION", C.RASTER_PACKAGER_VERSION + 1)
    assert R.packager_digest(manifest, flood) != before


@pytest.mark.parametrize("field", ["palette", "domain"])
def test_a_layer_the_tiler_could_not_colour_has_no_digest(manifest, flood, field):
    with pytest.raises(palettes.PaletteError):
        R.packager_digest(manifest, {k: v for k, v in flood.items() if k != field})


# --- download_tags: what the download says about itself -------------------------------

SHA = "ab" * 32


def tags_for(manifest, run, **kw):
    return R.download_tags(manifest, run, **{
        "source_sha256": SHA, "ee_operation": "projects/slmap-test/operations/X",
        "git_sha": "1" * 40, **kw})


def test_the_download_says_it_is_held_and_cannot_be_cited_yet(manifest, run):
    """A GeoTIFF travels without the page it came from. Until the layer clears
    the gate, the file itself must say it is unvalidated, why, and that there
    is nothing to cite — never an empty tag a reader could take for 'none
    needed'."""
    tags = tags_for(manifest, run)
    assert tags["SLMAP_CITATION"] == "none - not yet citable: unvalidated, held at pending"
    assert tags["SLMAP_GATE"].startswith("held: ")
    assert "TO BE WRITTEN" in tags["SLMAP_GATE"] and "citation" in tags["SLMAP_GATE"]
    assert tags["SLMAP_LICENCE"] == C.DATA_LICENCE
    assert tags["SLMAP_METHODS"] == f"{C.REPO_URL}/blob/main/docs/methods/flood-frequency.md"
    assert tags["TIFFTAG_COPYRIGHT"].startswith(f"{C.DATA_LICENCE}, Salone Watch. Contains "
                                                f"modified Copernicus Sentinel data 2015-")


def test_a_cited_layer_carries_its_citation(manifest, run):
    cited = copy.deepcopy(manifest)
    R.flood_layer(cited)["citation"] = "Salone Watch (2027). Flood frequency. v1"
    tags = tags_for(cited, run)
    assert tags["SLMAP_CITATION"] == "Salone Watch (2027). Flood frequency. v1"
    # The methods page still owes its Processing section: still held.
    assert tags["SLMAP_GATE"].startswith("held: ") and "citation" not in tags["SLMAP_GATE"]


def test_the_download_names_its_run_and_the_numbers_it_holds(manifest, run):
    """The tags that tie a file found on its own back to the export, the
    settings that made its pixels, and the tiles drawn from it."""
    tags = tags_for(manifest, run)
    assert json.loads(tags["SLMAP_PARAMS"]) == run.params
    assert tags["SLMAP_PARAMS_HASH"] == run.params_hash
    assert tags["SLMAP_RUN"] == run.description
    assert tags["SLMAP_PERIOD"] == run.period
    assert tags["SLMAP_SOURCE_SHA256"] == SHA
    assert tags["SLMAP_PACKAGER"] == R.packager_digest(manifest, R.flood_layer(manifest))
    assert tags["SLMAP_EE_OPERATION"] == "projects/slmap-test/operations/X"
    assert tags["SLMAP_GIT_SHA"] == "1" * 40


def test_a_forgotten_export_is_said_to_be_unknown_not_left_blank(manifest, run):
    assert tags_for(manifest, run, ee_operation=None)["SLMAP_EE_OPERATION"].startswith("unknown")


def test_the_copyright_years_end_with_the_last_month_covered(manifest):
    """The end date is exclusive: a run ending 2027-01-01 covers December
    2026, and no 2027 data."""
    jan = R.expected_run(date(2027, 1, 10))
    assert jan.end == "2027-01-01"
    assert tags_for(manifest, jan)["TIFFTAG_COPYRIGHT"].endswith("data 2015-2026")
    assert tags_for(manifest, R.expected_run(date(2027, 2, 10)))[
        "TIFFTAG_COPYRIGHT"].endswith("data 2015-2027")


def test_the_description_says_the_values_are_a_fraction_and_what_minus_one_means(
        manifest, run):
    """The map shows percentages; the file holds fractions. Someone opening
    it in QGIS must not read 0.4 as 0.4%, nor -1 as a value."""
    text = tags_for(manifest, run)["TIFFTAG_IMAGEDESCRIPTION"]
    for band in R.EXPORT.bands:
        assert band.name in text and band.units in text
    assert "x100" in text and "never zero" in text
    assert f"fewer than {C.MIN_VALID_OBSERVATIONS} valid observations" in text
    assert "permanent water" in text and "outside coverage" in text


def test_every_tag_is_text_and_the_tiff_tags_are_ascii(manifest, run):
    """TIFF's own tags are ASCII by the format's definition, and GDAL writes
    tags as text: a number would be written as whatever str() made of it."""
    tags = tags_for(manifest, run)
    assert all(isinstance(v, str) and v for v in tags.values())
    assert all(v.isascii() for k, v in tags.items() if k.startswith("TIFFTAG_"))


def test_the_export_is_frequency_then_n_obs_as_wofs_computes_it():
    """The band order every staging and QC check assumes, and the one
    s1_water_frequency builds: freq.addBands(n_obs)."""
    assert R.EXPORT.names == ("frequency", "n_obs")
    assert R.EXPORT.dtype == "float32" and R.EXPORT.nodata == C.EXPORT_NODATA
    source = (C.ROOT / "pipeline" / "flood" / "wofs.py").read_text()
    assert 'rename("frequency")' in source and 'rename("n_obs")' in source
    assert "freq.addBands(n_obs)" in source


# --- the flood layer stays held -------------------------------------------------------


def test_flood_frequency_is_still_held(manifest, flood):
    """Nothing in this module may move the layer towards ready: it is pending,
    uncited, and its methods page still owes its Processing section."""
    assert flood["status"] == "pending" and flood["citation"] is None
    reasons = publish.blocking_reasons(manifest, flood)
    assert any("citation" in r for r in reasons)
    assert any("TO BE WRITTEN" in r for r in reasons)


# --- the staging bucket: what is there, and the done-marker --------------------------


def test_staged_objects_are_counted_under_the_runs_prefix_only(run):
    bucket = fakes.FakeGCSBucket()
    for i in range(3):
        bucket.put(f"{run.object_stem}-000000000{i}-0000000000.tif", b"tile")
    bucket.put(f"flood/{run.description}-other/x.tif", b"not this run")
    bucket.put(run.marker, b"{}")
    assert R.count_staged(bucket, run) == 3
    assert R.count_staged(fakes.FakeGCSBucket(), run) == 0


def test_the_marker_is_read_with_its_generation(run):
    bucket = fakes.FakeGCSBucket()
    assert R.read_marker(bucket, run) is None
    blob = bucket.put(run.marker, json.dumps(MARKER))
    assert R.read_marker(bucket, run) == (MARKER, blob.generation)
    bucket.put(run.marker, b"[1, 2]")
    with pytest.raises(ValueError, match="not a JSON object"):
        R.read_marker(bucket, run)


# --- `run.py start`, which wofs.py runs -------------------------------------------------


class World:
    """Fake services for one `start`: a staging bucket, Earth Engine's
    listing, and a recorder in place of starting an export."""

    def __init__(self, listing=(), now=NOW):
        self.bucket = fakes.FakeGCSBucket()
        self.listing = list(listing)
        self.started: list[R.RunId] = []
        self.services = R.Services(bucket=self.bucket, ops=self.ops, start_export=self.start,
                                   now=lambda: now)

    def ops(self, description):
        return R.ops_for(description, self.listing)

    def start(self, run):
        self.started.append(run)
        return "TASKID0123456789"


def test_start_starts_the_run_due_when_nothing_says_not_to(capsys):
    world = World()
    assert R.main(["start"], services=world.services) == 0
    assert world.started == [R.expected_run(NOW.date())]
    out = capsys.readouterr().out
    assert world.started[0].description in out
    assert "START" in out and "TASKID0123456789" in out


def test_start_follows_the_ingest_lag():
    world = World(now=datetime(2026, 12, 3, 9, tzinfo=UTC))
    R.main(["start"], services=world.services)
    assert [r.end for r in world.started] == ["2026-11-01"]


@pytest.mark.parametrize("state", ["PENDING", "RUNNING", "CANCELLING"])
def test_start_is_refused_while_an_export_of_the_run_is_active(capsys, run, state):
    world = World(fakes.fake_ops(run.description, (state, hours_ago(3), None, None)))
    assert R.main(["start"], services=world.services) == 1
    assert world.started == []
    out = capsys.readouterr().out
    assert "WAIT" in out and "not starting" in out


def test_start_is_refused_once_the_run_is_published(capsys, run, manifest):
    world = World()
    packager = R.packager_digest(manifest, R.flood_layer(manifest))
    world.bucket.put(run.marker, json.dumps({"packager": packager}))
    assert R.main(["start"], services=world.services) == 1
    assert world.started == []
    assert "DONE" in capsys.readouterr().out


def test_start_is_refused_while_staged_files_wait_to_be_collected(capsys, run):
    world = World()
    world.bucket.put(run.object_stem + ".tif", b"an export nobody has collected")
    assert R.main(["start"], services=world.services) == 1
    assert world.started == []
    assert "PROCESS" in capsys.readouterr().out


def test_start_does_not_retry(capsys, run):
    """A retry clears the run's prefix first, which is the scheduled
    workflow's job; from a terminal, a failed export is reported."""
    world = World(fakes.fake_ops(run.description, ("FAILED", hours_ago(3), hours_ago(2), "x")))
    assert R.main(["start"], services=world.services) == 1
    assert world.started == []
    assert "RETRY" in capsys.readouterr().out


class Untouchable:
    def __getattr__(self, name):
        raise AssertionError(f"services.{name} was used before the arguments were parsed")


def test_an_unknown_flag_stops_the_run_before_anything_outside_is_touched():
    with pytest.raises(SystemExit) as exit_:
        R.main(["start", "--dry-run"], services=Untouchable())
    assert exit_.value.code == 2


def test_no_arguments_means_no_arguments(monkeypatch):
    """Not sys.argv, which inside pytest is pytest's own command line."""
    monkeypatch.setattr("sys.argv", ["pytest", "start"])
    with pytest.raises(SystemExit) as exit_:
        R.main(services=Untouchable())
    assert exit_.value.code == 2
