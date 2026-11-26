"""flood/qc.py and staging.verify_structure: an export is refused unless its
grid is the one the run asked for and its numbers are what the method says.
ROADMAP 3.2, 3.3, 3.8.

What Earth Engine writes is assumed, not observed. Each assumption that
would make a wrong map look right — bands in the other order, a frequency
already scaled to a percentage, a 10 m export where 30 m was asked for,
values resampled on the way, one band masked and not the other, an empty
export — is broken here on purpose, alone, and must be caught where it is.
"""
import dataclasses

import config as C
import numpy as np
import pytest
import rasterio
import staging
from fixtures import MAX_OBS as FIXTURE_MAX_OBS
from fixtures import PIXEL_DEG, make_export, make_field, read_bands
from flood import qc
from flood import run as R
from rasterio.transform import Affine

SPEC = R.EXPORT
SMALL_BBOX = (-13.30, 8.40, -13.25, 8.45)
MAX_OBS = qc.max_observations("2026-11-01")
#: A pixel in the second row and column of 512-pixel blocks of the Freetown
#: export, so its reported position proves the block offsets are added.
PIXEL = (700, 600)


def country_like(bbox, *, canary=False) -> R.RunId:
    """A run over `bbox` that is held to the country run's rules (the valid
    floor) unless it is a canary."""
    params = R.export_params(bbox)
    return R.RunId(period="2015-01_2026-10", end="2026-11-01", params=params,
                   params_hash=R.params_hash(params), bbox=tuple(bbox), canary=canary,
                   nonce="7" if canary else "")


@pytest.fixture(scope="module")
def freetown(tmp_path_factory):
    [path] = make_export(tmp_path_factory.mktemp("ft"), stem="ft", bbox=C.FREETOWN_BBOX)
    return path


# --- a faithful export passes, and the report is right -------------------------------


def test_a_faithful_field_passes_with_the_correct_stats(freetown):
    """The report is computed block by block; every figure in it must equal
    the same figure computed over the whole file at once."""
    report = qc.verify(freetown, country_like(C.FREETOWN_BBOX))
    f, n = read_bands(freetown)
    valid = f != C.EXPORT_NODATA
    fv, nv = f[valid].astype(np.float64), n[valid]
    product = fv * nv

    assert (report.pixels, report.valid) == (f.size, int(valid.sum()))
    assert report.valid_fraction == valid.sum() / f.size
    assert (report.frequency_min, report.frequency_max) == (0.0, 1.0)
    assert report.frequency_mean == pytest.approx(fv.mean(), rel=1e-12)
    assert report.frequency_histogram == tuple(np.histogram(fv, bins=10, range=(0, 1))[0])
    assert report.share_high == (fv >= 0.8).sum() / fv.size
    for q, got in ((5, report.n_obs_p5), (50, report.n_obs_p50), (95, report.n_obs_p95)):
        assert got == np.percentile(nv, q, method="inverted_cdf")
    assert report.max_residual == np.abs(product - np.rint(product)).max()
    assert 0 < report.max_residual < FIXTURE_MAX_OBS * qc.RESIDUAL_PER_OBSERVATION
    assert set(report.as_dict()) == {fl.name for fl in dataclasses.fields(report)}


def test_percentiles_are_observed_counts_even_on_a_tie():
    """Half the pixels seen 20 times and half 30: the median is 20, an
    observed count, as numpy's inverted_cdf says — not 25, and not 30."""
    n = np.array([[20.0] * 10 + [30.0] * 10], dtype=np.float32)
    f = np.zeros_like(n)
    tally = qc.Tally(MAX_OBS)
    tally.add(qc.check_block(f[:, :7], n[:, :7], min_obs=20, max_obs=MAX_OBS))
    tally.add(qc.check_block(f[:, 7:], n[:, 7:], min_obs=20, max_obs=MAX_OBS, col_off=7))
    report = tally.report()
    assert report.n_obs_p50 == np.percentile(n, 50, method="inverted_cdf") == 20
    assert (report.n_obs_p5, report.n_obs_p95) == (20, 30)


def test_the_bound_on_observations_is_two_a_day_since_the_start():
    assert qc.max_observations("2015-01-02") == 2
    assert qc.max_observations("2026-11-01") == 2 * 4322


# --- every invariant, broken alone, is caught at its pixel ---------------------------


def _field():
    fld = make_field(40, 50, seed=3)
    return fld.frequency.copy(), fld.n_obs.copy()


def _valid_pixel(f, n):
    rows, cols = np.nonzero((f > 0) & (f < 1))
    return int(rows[len(rows) // 2]), int(cols[len(cols) // 2])


def nan(f, n, r, c):
    f[r, c] = np.nan


def mask_mismatch(f, n, r, c):
    f[r, c] = C.EXPORT_NODATA


def frequency_above_one(f, n, r, c):
    f[r, c], n[r, c] = 1.5, 40.0  # 60 wet of 40: f x n is whole, n is fine


def too_few_observations(f, n, r, c):
    f[r, c], n[r, c] = np.float32(3 / 7), 7.0


def fractional_count(f, n, r, c):
    f[r, c], n[r, c] = 0.0, 37.5


def too_many_observations(f, n, r, c):
    f[r, c], n[r, c] = 0.0, float(MAX_OBS + 1)


def not_wet_over_n(f, n, r, c):
    f[r, c], n[r, c] = np.float32(0.5004), 100.0


def rounded_to_five_places(f, n, r, c):
    # 123 wet of 397, written as 0.30982: f x n is 122.998..., within a
    # hundredth of whole, and still not wet / n_obs.
    f[r, c], n[r, c] = np.float32(round(123 / 397, 5)), 397.0


@pytest.mark.parametrize(
    ("defect", "check"),
    [(nan, qc.NOT_FINITE), (mask_mismatch, qc.MASK_MISMATCH),
     (frequency_above_one, qc.FREQUENCY_RANGE), (too_few_observations, qc.N_TOO_FEW),
     (fractional_count, qc.N_NOT_WHOLE), (too_many_observations, qc.N_TOO_MANY),
     (not_wet_over_n, qc.NOT_WET_OVER_N), (rounded_to_five_places, qc.NOT_WET_OVER_N)],
)
def test_each_invariant_violated_alone_raises_at_the_right_pixel(defect, check):
    f, n = _field()
    clean = qc.check_block(f, n, min_obs=C.MIN_VALID_OBSERVATIONS, max_obs=MAX_OBS)
    assert clean.failures == ()
    r, c = _valid_pixel(f, n)
    defect(f, n, r, c)
    stats = qc.check_block(f, n, min_obs=C.MIN_VALID_OBSERVATIONS, max_obs=MAX_OBS,
                           row_off=1024, col_off=512)
    [failure] = stats.failures
    assert (failure.check, failure.count, failure.row, failure.col) == (check, 1, 1024 + r,
                                                                        512 + c)
    assert f"first at row {1024 + r}, column {512 + c}" in failure.message()


def test_a_defect_is_reported_at_its_pixel_in_the_file(tmp_path):
    """Through the file and the 512-pixel blocks verify() streams: the
    position is the file's, not the block's."""
    def defect(f):
        for pixel in (PIXEL, (701, 3)):
            f.bands[0][pixel], f.bands[1][pixel] = 1.5, 40.0
        return f

    [path] = make_export(tmp_path, stem="ft", bbox=C.FREETOWN_BBOX, mutate=defect)
    with pytest.raises(staging.ExportInvalid) as e:
        qc.verify(path, country_like(C.FREETOWN_BBOX))
    [problem] = e.value.problems
    # Found in two blocks, counted once each; the first found is in the
    # first block read, row by row of blocks.
    assert problem.startswith(f"{qc.FREQUENCY_RANGE}: 2 pixel(s), first at row 701, column 3")
    assert e.value.report is not None and e.value.report.frequency_max == 1.5


def _swap(f):
    # Earth Engine left the bands unnamed, so only their numbers can show
    # which is which.
    return dataclasses.replace(f, bands=f.bands[::-1], descriptions=None)


def _percent(f):
    freq, n = f.bands
    return dataclasses.replace(f, bands=[np.where(n > 0, freq * 100, freq), n])


def _resampled(f):
    # A 2x2 box average and back: Earth Engine's MEAN pyramid read instead
    # of the full-resolution data.
    def smooth(b):
        out = b.copy()
        h, w = (b.shape[0] // 2) * 2, (b.shape[1] // 2) * 2
        quads = b[:h, :w].reshape(h // 2, 2, w // 2, 2)
        mean = quads.mean(axis=(1, 3), dtype=np.float64).astype(np.float32)
        ok = (quads != C.EXPORT_NODATA).all(axis=(1, 3))
        out[:h, :w] = np.where(np.repeat(np.repeat(ok, 2, 0), 2, 1),
                               np.repeat(np.repeat(mean, 2, 0), 2, 1), b[:h, :w])
        return out
    return dataclasses.replace(f, bands=[smooth(b) for b in f.bands])


def _all_masked(f):
    return dataclasses.replace(f, bands=[np.full_like(b, C.EXPORT_NODATA) for b in f.bands])


@pytest.mark.parametrize(
    ("mutate", "checks"),
    [
        (_swap, {qc.FREQUENCY_RANGE, qc.N_NOT_WHOLE, qc.N_TOO_FEW, qc.NOT_WET_OVER_N}),
        (_percent, {qc.FREQUENCY_RANGE}),
        (_resampled, {qc.N_NOT_WHOLE, qc.NOT_WET_OVER_N}),
    ],
    ids=["bands_swapped", "f_x100", "resampled"],
)
def test_a_whole_file_defect_is_caught_by_its_numbers(tmp_path, mutate, checks):
    [path] = make_export(tmp_path, stem="x", bbox=SMALL_BBOX, mutate=mutate)
    with pytest.raises(staging.ExportInvalid) as e:
        qc.verify(path, country_like(SMALL_BBOX))
    assert checks <= {p.split(":")[0] for p in e.value.problems}


def test_an_all_nodata_export_is_refused_by_the_valid_floor(tmp_path):
    """Every other check passes on an export with nothing in it, and it would
    replace a good layer with an empty one."""
    [path] = make_export(tmp_path, stem="x", bbox=SMALL_BBOX, mutate=_all_masked)
    with pytest.raises(staging.ExportInvalid) as e:
        qc.verify(path, country_like(SMALL_BBOX))
    [problem] = e.value.problems
    assert "only 0.0% of the export is valid" in problem
    assert "EXPORT_MIN_VALID_FRACTION" in problem
    report = e.value.report
    assert (report.valid, report.frequency_mean, report.n_obs_p50) == (0, None, None)


def test_the_canary_is_exempt_from_the_valid_floor(tmp_path):
    [path] = make_export(tmp_path, stem="x", bbox=SMALL_BBOX, mutate=_all_masked)
    assert qc.verify(path, country_like(SMALL_BBOX, canary=True)).valid == 0


# --- verify_structure: the grid and bands the run asked for -------------------------


def _mutated(**fields):
    return lambda f: dataclasses.replace(f, **fields)


def _rotated(f):
    t = f.transform
    return dataclasses.replace(f, transform=Affine(t.a, t.a * 0.01, t.c, 0, t.e, t.f))


def _not_square(f):
    """Pixels a hundredth of a percent shorter than wide: inside the 1% pixel
    size check, so only the squareness check can see it. Tiled as if square,
    the rows would drift further from where their data is, row by row."""
    t = f.transform
    return dataclasses.replace(f, transform=Affine(t.a, 0, t.c, 0, -t.a / 1.0001, t.f))


def _three_bands(f):
    return dataclasses.replace(f, bands=[*f.bands, f.bands[1]], descriptions=None)


@pytest.mark.parametrize(
    ("case", "export", "found"),
    [
        ("wrong_crs", {"mutate": _mutated(crs="EPSG:32628")}, "not EPSG:4326"),
        ("rotation", {"mutate": _rotated}, "not north-up"),
        ("not_square", {"mutate": _not_square}, "not square"),
        ("3_bands", {"mutate": _three_bands}, "has 3 band(s), not 2 (frequency, n_obs)"),
        ("int16", {"mutate": _mutated(dtype="int16")}, "int16 band(s), not float32"),
        ("nodata_0", {"mutate": _mutated(nodata=0.0)}, "no-data [0.0, 0.0], not -1.0"),
        ("pixel_10m_vs_30m", {"pixel_deg": PIXEL_DEG / 3}, "the run exported at 30 m"),
        ("short_of_bbox", {"bbox": (-13.30, 8.40, -13.25 - 2.5 * PIXEL_DEG, 8.45)},
         "more than a pixel short of the run's bbox"),
        ("descriptions_swapped", {"mutate": _mutated(descriptions=("n_obs", "frequency"))},
         "a band order this code does not know"),
    ],
)
def test_verify_structure_rejects(tmp_path, case, export, found):
    [path] = make_export(tmp_path, stem="x", **{"bbox": SMALL_BBOX, **export})
    with pytest.raises(staging.ExportInvalid) as e:
        staging.verify_structure(path, bbox=SMALL_BBOX, spec=SPEC)
    assert any(found in p for p in e.value.problems), e.value.problems


@pytest.mark.parametrize("east", [-13.25 + PIXEL_DEG, -13.25 - 0.9 * PIXEL_DEG])
def test_a_pixel_of_padding_or_shortfall_is_accepted(tmp_path, east):
    """Earth Engine may pad an export by a pixel, or end its last pixel short
    of the bbox's edge: coverage within one pixel, not equality."""
    [path] = make_export(tmp_path, stem="x", bbox=(*SMALL_BBOX[:2], east, SMALL_BBOX[3]))
    staging.verify_structure(path, bbox=SMALL_BBOX, spec=SPEC)


def test_unnamed_bands_pass_the_structure_check(tmp_path):
    """Earth Engine may omit band descriptions; the value checks then prove
    which band is which, and merge names them."""
    [path] = make_export(tmp_path, stem="x", bbox=SMALL_BBOX, descriptions=False)
    staging.verify_structure(path, bbox=SMALL_BBOX, spec=SPEC)
    merged = staging.merge(staging.inspect_tiles([path], SPEC), tmp_path / "m.tif", SPEC)
    qc.verify(merged, country_like(SMALL_BBOX))
    with rasterio.open(merged) as src:
        assert src.descriptions == SPEC.names


def test_a_structural_failure_stops_before_the_pixels_are_read(tmp_path, monkeypatch):
    [path] = make_export(tmp_path, stem="x", bbox=SMALL_BBOX, mutate=_mutated(nodata=0.0))
    monkeypatch.setattr(staging, "blocks", lambda *_a, **_k: pytest.fail("pixels were read"))
    with pytest.raises(staging.ExportInvalid) as e:
        qc.verify(path, country_like(SMALL_BBOX))
    assert e.value.report is None
