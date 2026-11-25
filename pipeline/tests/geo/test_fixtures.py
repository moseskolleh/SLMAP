"""The synthetic Earth Engine exports are what they claim to be. ROADMAP 3.2.

Every staging, QC and tiling test downstream trusts these fixtures. A fixture
whose split windows overlapped, or whose frequency was not wet/n_obs, would
make the merge and the f x n check pass or fail for reasons that have nothing
to do with the code under test.
"""
import math

import config as C
import numpy as np
import palettes
import pytest
import rasterio
from fixtures import (
    DESCRIPTIONS,
    MAX_OBS,
    grid_for,
    make_export,
    make_field,
    read_bands,
)
from rio_cogeo.cogeo import cog_validate

STEM = "flood-frequency_2015-01_2026-10_0123456789"


@pytest.fixture(scope="module")
def unsplit(tmp_path_factory):
    [path] = make_export(tmp_path_factory.mktemp("unsplit"), stem=STEM)
    return path


@pytest.mark.parametrize("split", [(2, 3), (3, 3), (4, 4)])
def test_split_windows_partition_the_grid_exactly(tmp_path, unsplit, split):
    """Every pixel of the unsplit export is in exactly one split file, at the
    offset its geotransform says, with the same value. Windows cut from
    different arrays, or offset by a pixel, would make the merge test compare
    a misaligned input with itself."""
    paths = make_export(tmp_path, stem=STEM, split=split)
    assert len(paths) == split[0] * split[1]

    with rasterio.open(unsplit) as src:
        whole = src.read()
        t0 = src.transform
    covered = np.zeros(whole.shape[1:], dtype=np.int32)
    for p in paths:
        with rasterio.open(p) as src:
            t, part = src.transform, src.read()
        assert (t.a, t.b, t.d, t.e) == (t0.a, t0.b, t0.d, t0.e)
        # Origins are computed in floating point, Earth Engine's as much as
        # these; staging allows the same 1e-6 of a pixel.
        col, row = (t.c - t0.c) / t0.a, (t.f - t0.f) / t0.e
        assert abs(col - round(col)) < 1e-6 and abs(row - round(row)) < 1e-6, (
            f"{p.name} is off the pixel grid"
        )
        r, c = round(row), round(col)
        assert p.name == f"{STEM}-{r:010d}-{c:010d}.tif"
        h, w = part.shape[1:]
        covered[r:r + h, c:c + w] += 1
        np.testing.assert_array_equal(part, whole[:, r:r + h, c:c + w])
    assert (covered == 1).all(), "the split leaves a gap or an overlap"


def test_split_files_are_equal_windows_but_the_last(tmp_path):
    """fileDimensions cuts full-size files and leaves the remainder last."""
    paths = make_export(tmp_path, stem=STEM, split=(3, 3))
    shapes = {}
    for p in paths:
        with rasterio.open(p) as src:
            shapes[p.name] = (src.height, src.width)
    heights = sorted({h for h, _w in shapes.values()}, reverse=True)
    widths = sorted({w for _h, w in shapes.values()}, reverse=True)
    assert len(heights) <= 2 and len(widths) <= 2
    grid = grid_for(C.FREETOWN_BBOX)
    assert heights[0] == math.ceil(grid.height / 3) and widths[0] == math.ceil(grid.width / 3)


@pytest.mark.parametrize("split", [None, (4, 4)])
def test_fixture_files_are_cogs_as_earth_engine_writes_them(tmp_path, split):
    """cloudOptimized=True: tiled, with internal overviews. The merge must
    only ever read these, never open one for update."""
    for p in make_export(tmp_path, stem=STEM, split=split):
        assert cog_validate(p, strict=True) == (True, [], []), p.name


def test_plain_fixture_is_not_a_cog(tmp_path):
    [p] = make_export(tmp_path, stem=STEM, as_ee_cog=False)
    assert cog_validate(p)[0] is False


def test_fixture_has_the_assumed_earth_engine_layout(unsplit):
    with rasterio.open(unsplit) as src:
        assert src.crs.to_epsg() == 4326
        assert src.count == 2
        assert src.dtypes == ("float32", "float32")
        assert src.nodatavals == (C.EXPORT_NODATA, C.EXPORT_NODATA)
        assert src.descriptions == DESCRIPTIONS
        t = src.transform
        assert t.b == t.d == 0 and t.a == -t.e > 0
        west, south, east, north = C.FREETOWN_BBOX
        assert (t.c, t.f) == (west, north)
        assert src.bounds.right >= east and src.bounds.bottom <= south


def test_frequency_times_n_obs_is_integral_on_every_valid_pixel(unsplit):
    """frequency is wet/n_obs for a whole number of wet observations, so
    f x n is a whole number to within float32 rounding. Staging QC relies on
    exactly this to catch band swaps, x100 scaling and resampling; a fixture
    without it would fail QC for the wrong reason."""
    f, n = read_bands(unsplit)
    masked = f == C.EXPORT_NODATA
    assert ((n == C.EXPORT_NODATA) == masked).all(), "the two bands mask different pixels"
    fv, nv = f[~masked].astype(np.float64), n[~masked].astype(np.float64)
    assert (nv == np.round(nv)).all()
    assert nv.min() >= C.MIN_VALID_OBSERVATIONS and nv.max() <= MAX_OBS
    assert fv.min() == 0.0 and fv.max() == 1.0
    residual = np.abs(fv * nv - np.round(fv * nv))
    assert (residual <= nv * 2.0**-22).all(), f"max f*n residual {residual.max()}"


def test_frequency_crosses_every_stop_of_the_water_palette(unsplit):
    """The tiler is tested against these fixtures; a field that stayed
    between two stops would never exercise the segments beyond them."""
    f, _n = read_bands(unsplit)
    fv = f[f != C.EXPORT_NODATA]
    stops = len(palettes.stops("water"))
    for k in range(stops - 1):
        lo, hi = k / (stops - 1), (k + 1) / (stops - 1)
        assert ((fv >= lo) & (fv <= hi)).any(), f"no valid pixel between stops {k} and {k + 1}"


def test_masking_is_asymmetric(unsplit):
    """The north quarter is masked and the south is not, and the stripe is
    diagonal: a y-flip, x-flip or transpose in the tiler changes the picture."""
    f, _n = read_bands(unsplit)
    h, _w = f.shape
    masked = f == C.EXPORT_NODATA
    assert masked[: h // 4].all()
    assert not masked[-(h // 4):].all()
    assert not np.array_equal(masked, masked[::-1])
    assert not np.array_equal(masked, masked[:, ::-1])
    assert 0.25 < masked.mean() < 0.5


def test_same_seed_same_export_other_seed_other_export(tmp_path):
    a = read_bands(make_export(tmp_path / "a", stem=STEM, seed=7)[0])
    b = read_bands(make_export(tmp_path / "b", stem=STEM, seed=7)[0])
    c = read_bands(make_export(tmp_path / "c", stem=STEM, seed=8)[0])
    np.testing.assert_array_equal(a[0], b[0])
    assert not np.array_equal(a[1], c[1])


def test_make_field_matches_the_written_export(tmp_path):
    grid = grid_for(C.FREETOWN_BBOX)
    field = make_field(grid.height, grid.width, seed=3)
    f, n = read_bands(make_export(tmp_path, stem=STEM, seed=3)[0])
    np.testing.assert_array_equal(f, field.frequency)
    np.testing.assert_array_equal(n, field.n_obs)
    assert (field.wet[field.valid] == np.round(f * n)[field.valid]).all()


def test_mutate_injects_one_defect_and_can_drop_a_file(tmp_path):
    def defect(f):
        if f.index == (0, 1):
            return None  # a gap
        if f.index == (1, 1):
            f.nodata = 0.0
        return f

    paths = make_export(tmp_path, stem=STEM, split=(2, 2), mutate=defect)
    assert len(paths) == 3
    nodata = {}
    for p in paths:
        with rasterio.open(p) as src:
            nodata[p.name] = src.nodata
    assert sorted(nodata.values()) == [C.EXPORT_NODATA, C.EXPORT_NODATA, 0.0]


def test_descriptions_can_be_left_out(tmp_path):
    """Whether Earth Engine keeps band names is unobserved; staging must cope
    with neither."""
    [p] = make_export(tmp_path, stem=STEM, descriptions=False)
    with rasterio.open(p) as src:
        assert src.descriptions == (None, None)
