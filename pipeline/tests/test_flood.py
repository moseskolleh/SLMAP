"""The parts of flood/wofs.py that can be checked without Earth Engine.
ROADMAP 3.2, 3.4, 3.5.

The Earth Engine graph itself cannot run here. What can is the arithmetic it
rests on: which months a run covers, the layover/shadow geometry, the slope
correction, and the refusal to export anywhere Earth Engine cannot reach. And,
against a stand-in `ee` module that records every call, exactly what the
export asks Earth Engine for.
"""
import math
import sys
from datetime import UTC, date, datetime
from unittest import mock

import config as C
import fakes
import pytest
from flood import run, wofs

# --- 3.5: the end date follows the run ------------------------------------


@pytest.mark.parametrize(
    ("today", "end"),
    [
        (date(2026, 9, 23), "2026-09-01"),
        (date(2026, 9, 1), "2026-09-01"),
        (date(2027, 1, 15), "2027-01-01"),
    ],
)
def test_end_date_is_the_start_of_the_current_month(today, end):
    assert wofs.default_end(today) == end


def test_end_date_is_not_frozen():
    """The bug: a hard-coded "2026-01-01" silently stopped including data."""
    assert wofs.default_end(date(2031, 6, 5)) == "2031-06-01"


@pytest.mark.parametrize(
    ("end", "label"),
    [
        ("2026-09-01", "2015-01_2026-08"),
        ("2027-01-01", "2015-01_2026-12"),
    ],
)
def test_period_label_names_the_last_complete_month(end, label):
    assert wofs.period_label("2015-01-01", end) == label


# --- 3.4: layover and shadow, not a flat slope cut -------------------------

INCIDENCE = 38.0  # mid-swath for Sentinel-1 IW
LOOK = 80.0  # towards the sensor, roughly, on a descending pass over Salone


def test_flat_ground_is_always_seen():
    assert wofs.sees_ground(0, 0, LOOK, INCIDENCE)


def test_a_moderate_slope_is_kept_whichever_way_it_faces():
    """The old rule threw away everything steeper than 5°. That is most of the
    Freetown Peninsula's settled hillside, and most of it is seen fine."""
    for aspect in range(0, 360, 15):
        assert wofs.sees_ground(15, aspect, LOOK, INCIDENCE), aspect


def test_a_slope_facing_the_sensor_steeper_than_incidence_is_layover():
    assert not wofs.sees_ground(INCIDENCE + 5, LOOK, LOOK, INCIDENCE)
    assert wofs.sees_ground(INCIDENCE - 5, LOOK, LOOK, INCIDENCE)


def test_a_slope_facing_away_steeper_than_grazing_is_shadow():
    away = (LOOK + 180) % 360
    grazing = 90 - INCIDENCE
    assert not wofs.sees_ground(grazing + 5, away, LOOK, INCIDENCE)
    assert wofs.sees_ground(grazing - 5, away, LOOK, INCIDENCE)


def test_a_slope_across_the_look_direction_is_seen_even_when_steep():
    """Only the component of slope along the range direction matters."""
    assert wofs.sees_ground(60, (LOOK + 90) % 360, LOOK, INCIDENCE)


def test_the_opposite_pass_sees_what_this_one_cannot():
    """Why the mask is per pass: a slope in layover on one orbit direction
    faces away from the other, and is outside both layover and active shadow
    there — unless it is steeper than that pass's grazing angle (90° − θ).
    Its backscatter on that pass is dark for geometric reasons, which is what
    the slope correction below is for."""
    slope, aspect = INCIDENCE + 5, LOOK
    assert not wofs.sees_ground(slope, aspect, LOOK, INCIDENCE)
    assert wofs.sees_ground(slope, aspect, (LOOK + 180) % 360, INCIDENCE)


def test_a_slope_steeper_than_grazing_is_seen_by_neither_pass():
    """Layover on one orbit direction, active shadow on the other."""
    slope, aspect = 95 - INCIDENCE, LOOK
    assert not wofs.sees_ground(slope, aspect, LOOK, INCIDENCE)
    assert not wofs.sees_ground(slope, aspect, (LOOK + 180) % 360, INCIDENCE)


def test_the_correction_is_undefined_exactly_where_the_mask_applies():
    """The factor is negative in layover and shadow, so the flattened value
    there is NaN. That is why wofs masks before the speckle filter: an
    unmasked NaN would leak into every valid neighbour's median."""
    for incidence in (31, 38, 45):
        # Skip the two boundaries themselves, where tan(90°) and tan(0°) make
        # the factor infinite or zero; the mask excludes both.
        for r in (x for x in range(-89, 90) if x not in (incidence, incidence - 90)):
            valid = -(90 - incidence) < r < incidence
            assert (wofs.volume_factor(r, incidence) > 0) == valid, (incidence, r)


# --- 3.4: the slope correction that makes dropping the 5° cut safe ---------


def db(x: float) -> float:
    return 10 * math.log10(x)


def test_the_correction_leaves_flat_ground_alone():
    """So S1_WATER_THRESHOLD_DB keeps its meaning where it was calibrated."""
    assert wofs.volume_factor(0, INCIDENCE) == pytest.approx(1)


def test_the_correction_darkens_foreslopes_and_brightens_backslopes():
    fore = wofs.range_slope(20, LOOK, LOOK)
    back = wofs.range_slope(20, (LOOK + 180) % 360, LOOK)
    assert fore > 0 > back
    assert wofs.volume_factor(fore, INCIDENCE) > 1
    assert wofs.volume_factor(back, INCIDENCE) < 1


def test_a_dark_backslope_is_not_water_once_corrected():
    """The failure the review caught: without a correction, a 30° backslope
    read darker than the threshold for geometry alone and became water."""
    raw = C.S1_WATER_THRESHOLD_DB - 2  # below the threshold as observed
    back = wofs.range_slope(30, (LOOK + 180) % 360, LOOK)
    assert wofs.sees_ground(30, (LOOK + 180) % 360, LOOK, INCIDENCE)
    corrected = raw - db(wofs.volume_factor(back, INCIDENCE))
    assert corrected > C.S1_WATER_THRESHOLD_DB


def test_the_correction_depends_only_on_the_range_component():
    assert wofs.range_slope(40, (LOOK + 90) % 360, LOOK) == pytest.approx(0, abs=1e-9)


# --- 3.3: swath-edge border noise -----------------------------------------


def test_the_edge_mask_keeps_the_interior_of_the_iw_swath():
    """IW spans roughly 29°-46° of incidence; the mask trims only its edges."""
    assert 29 < C.S1_EDGE_MIN_ANGLE < INCIDENCE < C.S1_EDGE_MAX_ANGLE < 46


# --- 3.2: Earth Engine cannot export to R2 ---------------------------------


def test_export_refuses_without_a_staging_bucket(monkeypatch):
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "")
    with pytest.raises(RuntimeError, match="GCS_STAGING_BUCKET"):
        wofs.export_to_staging(image=None, name="x")


def test_the_export_no_data_value_cannot_be_mistaken_for_data():
    """Earth Engine writes masked pixels as 0 unless told otherwise, and 0 is
    a legitimate frequency: "never seen flooded"."""
    assert not 0 <= C.EXPORT_NODATA <= 1
    assert C.EXPORT_NODATA < C.MIN_VALID_OBSERVATIONS
    source = (C.ROOT / "pipeline" / "flood" / "wofs.py").read_text()
    assert "unmask(C.EXPORT_NODATA)" in source
    assert '"noData": C.EXPORT_NODATA' in source


def test_export_does_not_target_the_r2_bucket():
    source = (C.ROOT / "pipeline" / "flood" / "wofs.py").read_text()
    assert "bucket=C.R2_BUCKET" not in source
    assert "bucket=C.GCS_STAGING_BUCKET" in source


def test_main_refuses_without_a_staging_bucket(monkeypatch, capsys):
    monkeypatch.setattr(C, "GEE_PROJECT", "some-project")
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "")
    assert wofs.main() == 1
    assert "GCS_STAGING_BUCKET" in capsys.readouterr().err


def test_main_ignores_the_test_runners_argv(monkeypatch):
    """main() with no arguments means no arguments, never sys.argv. Inside
    pytest that is pytest's own command line: parsed, '--weird' would end the
    call with SystemExit(2). The config is set so the call gets as far as
    argparse, and `ee` is made unimportable, so getting past argparse shows
    up as ImportError instead. (With the config unset, main() returns before
    argparse runs, and the test would pass whatever it parsed.)"""
    monkeypatch.setattr(sys, "argv", ["pytest", "-q", "--weird"])
    monkeypatch.setattr(C, "GEE_PROJECT", "some-project")
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "some-bucket")
    monkeypatch.setitem(sys.modules, "ee", None)
    with pytest.raises(ImportError):
        wofs.main()


def test_an_unknown_flag_is_refused_before_earth_engine(monkeypatch):
    """A flag wofs.py does not have — someone hoping for a dry run — must stop
    it, not be ignored while an eleven-year export starts. `ee` is made
    unimportable, so reaching Earth Engine would raise ImportError instead."""
    monkeypatch.setattr(C, "GEE_PROJECT", "some-project")
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "some-bucket")
    monkeypatch.setitem(sys.modules, "ee", None)
    with pytest.raises(SystemExit) as exit_:
        wofs.main(["--no-such-flag"])
    assert exit_.value.code == 2


# --- 3.2: what the export asks Earth Engine for -------------------------------


class FakeTask:
    """What Export.image.toCloudStorage returns: a task that records start()."""

    def __init__(self):
        self.id = "ABCDEFGHIJKLMNOPQRSTUVWX"
        self.name = f"projects/slmap-test/operations/{self.id}"
        self.started = 0

    def start(self):
        self.started += 1


@pytest.fixture
def fake_ee(monkeypatch):
    """An `ee` module in sys.modules that records every call and builds no
    graph. Export.image.toCloudStorage returns a FakeTask, and getOperation
    reports it under whatever description it was started with, as Earth
    Engine does."""
    ee = mock.MagicMock(name="ee")
    task = FakeTask()

    def export(**kwargs):
        task.description = kwargs["description"]
        return task

    def get_operation(name):
        assert name == task.name, "asked about an operation nobody started"
        [op] = fakes.fake_ops(task.description, ("PENDING", datetime.now(UTC), None, None))
        return {**op, "name": name}

    ee.batch.Export.image.toCloudStorage.side_effect = export
    ee.data.getOperation.side_effect = get_operation
    ee.task = task
    monkeypatch.setitem(sys.modules, "ee", ee)
    monkeypatch.setattr(C, "GEE_PROJECT", "slmap-test")
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "slmap-staging")
    return ee


def exported(ee) -> dict:
    [call] = ee.batch.Export.image.toCloudStorage.call_args_list
    return call.kwargs


def rectangles(ee) -> set[tuple]:
    return {tuple(c.args[0]) for c in ee.Geometry.Rectangle.call_args_list}


def test_the_export_is_named_split_and_placed_by_its_run(fake_ee):
    """Everything the next tick needs to find this export again comes from
    the run: its description, its objects under flood/<description>/, and a
    split into files no larger than EXPORT_FILE_DIM, said explicitly so that
    collecting a country export always merges."""
    creds = object()
    r = run.expected_run(date(2026, 11, 25))
    assert wofs.start_export(r, creds) == fake_ee.task.id

    fake_ee.Initialize.assert_called_once_with(credentials=creds, project="slmap-test")
    kw = exported(fake_ee)
    assert kw["description"] == r.description
    assert kw["fileNamePrefix"] == r.object_stem
    assert kw["fileNamePrefix"].startswith(f"flood/{r.description}/")
    assert kw["bucket"] == "slmap-staging"
    assert kw["fileDimensions"] == C.EXPORT_FILE_DIM
    assert kw["skipEmptyTiles"] is False
    assert kw["scale"] == C.EXPORT_SCALE_M == 30
    assert kw["crs"] == "EPSG:4326"
    # The 1-arc-second grid pin is deferred until the owner signs it off.
    assert "crsTransform" not in kw
    assert kw["formatOptions"] == {"cloudOptimized": True, "noData": C.EXPORT_NODATA}
    assert rectangles(fake_ee) == {C.BBOX}
    assert fake_ee.task.started == 1
    fake_ee.data.getOperation.assert_called_once_with(fake_ee.task.name)


def test_the_export_covers_the_runs_period_without_permanent_water(fake_ee, monkeypatch):
    """The pixels must be the run's: Sentinel-1 from FLOOD_START up to
    run.end (exclusive), with JRC permanent water masked. Otherwise the
    description, params_hash and SLMAP_PERIOD name an image Earth Engine
    never built, and no offline test downstream can see the Earth Engine
    graph to notice. A run from 2021, well away from today, so code that
    ignored the run's end (default_end(), with no ingest lag) cannot pass by
    coincidence."""
    seen = {}
    real_freq, real_mask = wofs.s1_water_frequency, wofs.permanent_water_mask
    monkeypatch.setattr(wofs, "s1_water_frequency",
                        lambda *a: seen.setdefault("freq", real_freq(*a)))
    monkeypatch.setattr(wofs, "permanent_water_mask",
                        lambda: seen.setdefault("mask", real_mask()))
    r = run.expected_run(date(2021, 3, 3))
    assert r.end == "2021-02-01" != wofs.default_end()
    wofs.start_export(r, object())

    s1 = fake_ee.ImageCollection.return_value.filterBounds.return_value
    s1.filterDate.assert_called_once_with(C.FLOOD_START, r.end)
    fake_ee.ImageCollection.assert_called_once_with("COPERNICUS/S1_GRD")
    fake_ee.Image.assert_any_call("JRC/GSW1_4/GlobalSurfaceWater")
    seen["freq"].updateMask.assert_called_once_with(seen["mask"])
    assert exported(fake_ee)["image"] is (
        seen["freq"].updateMask.return_value.toFloat.return_value.unmask.return_value)


def test_masked_pixels_are_exported_as_no_data(fake_ee):
    image = mock.MagicMock(name="image")
    wofs.export_to_staging(image, "x")
    image.toFloat.return_value.unmask.assert_called_once_with(C.EXPORT_NODATA)
    assert exported(fake_ee)["image"] is image.toFloat.return_value.unmask.return_value


def test_a_bare_export_gets_a_prefix_of_its_own(fake_ee):
    wofs.export_to_staging(mock.MagicMock(name="image"), "x")
    kw = exported(fake_ee)
    assert kw["fileNamePrefix"] == "flood/x/x"
    assert kw["fileDimensions"] == C.EXPORT_FILE_DIM
    assert rectangles(fake_ee) == {C.BBOX}


def test_the_canary_exports_freetown_in_small_files_under_canary(fake_ee):
    r = run.expected_run(date(2026, 11, 25), canary=True, nonce="9876543210")
    wofs.start_export(r, object())
    kw = exported(fake_ee)
    assert kw["fileDimensions"] == run.CANARY_FILE_DIM
    assert kw["fileNamePrefix"].startswith(f"canary/flood/{r.description}/")
    assert rectangles(fake_ee) == {C.FREETOWN_BBOX}


def test_an_export_earth_engine_files_under_another_name_is_an_error(fake_ee):
    """The pipeline finds exports by description. One recorded under any
    other name would never be collected, and every tick would start another."""
    [op] = fakes.fake_ops("myExportImageTask", ("PENDING", datetime.now(UTC), None, None))
    fake_ee.data.getOperation.side_effect = None
    fake_ee.data.getOperation.return_value = op
    r = run.expected_run(date(2026, 11, 25))
    with pytest.raises(RuntimeError, match="myExportImageTask"):
        wofs.start_export(r, object())


def test_main_is_run_start_after_its_own_config_checks(monkeypatch):
    """wofs.py starts the run due today through the reconciler, which refuses
    while an export of it is running, published or waiting to be collected."""
    calls = []
    monkeypatch.setattr(run, "main", lambda argv: calls.append(argv) or 7)
    monkeypatch.setattr(C, "GEE_PROJECT", "some-project")
    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "some-bucket")
    assert wofs.main() == 7
    assert wofs.main(["--help-me"]) == 7
    assert calls == [["start"], ["start", "--help-me"]]

    monkeypatch.setattr(C, "GCS_STAGING_BUCKET", "")
    assert wofs.main() == 1
    assert len(calls) == 2, "the config checks come first"
