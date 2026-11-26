"""pipeline/staging.py: from the objects Earth Engine wrote to one merged
file, with nothing lost, added, moved or mixed in. ROADMAP 3.2.

An export is collected without anyone watching. A stray object read as part
of the export, two exports mixed by a rewrite mid-download, a split file a
pixel out of place, or Earth Engine's COG opened for writing would each give
a map that looks right and is not. These tests build Earth Engine-like
exports with fixtures.py, stage them in fakes.FakeGCSBucket, and hold each
hop to its proof.
"""
import dataclasses
import os
import shutil
from collections import namedtuple
from datetime import UTC, date, datetime, timedelta

import config as C
import fakes
import numpy as np
import pytest
import rasterio
import staging
from fixtures import make_export
from flood import run as R
from rasterio.transform import Affine

SPEC = R.EXPORT
#: About 190 x 190 pixels inside Freetown: big enough to split three ways,
#: small enough to be quick.
SMALL_BBOX = (-13.30, 8.40, -13.25, 8.45)
CREATED = datetime(2026, 11, 6, 4, 41, tzinfo=UTC)


@pytest.fixture(scope="module")
def run() -> R.RunId:
    return R.expected_run(date(2026, 11, 25), canary=True, nonce="4242")


@pytest.fixture(scope="module")
def unsplit(tmp_path_factory, run):
    """The whole Freetown export as one Earth Engine COG, the reference every
    split is merged against."""
    [path] = make_export(tmp_path_factory.mktemp("unsplit"), stem=run.description,
                         bbox=run.bbox)
    return path


def read(path):
    with rasterio.open(path) as src:
        return src.read(), src.transform, src.descriptions, [src.tags(i) for i in src.indexes]


def stage(bucket, run, paths, **put):
    for p in paths:
        bucket.put(run.prefix + p.name, p.read_bytes(), **put)


# --- the merge: completeness by geometry ---------------------------------------------


@pytest.mark.parametrize("split", [(2, 3), (3, 3)])
def test_split_and_unsplit_merge_to_the_same_digest(tmp_path, run, unsplit, split):
    """A split export, merged, is bit for bit the unsplit export: the same
    numbers on the same grid, down to the transform's last bit. The files
    are handed over in reverse, so nothing rests on their order."""
    paths = make_export(tmp_path / "ee", stem=run.description, bbox=run.bbox, split=split)
    grid = staging.inspect_tiles(reversed(paths), SPEC)
    assert len(grid.windows) == split[0] * split[1]
    merged = staging.merge(grid, tmp_path / "merged.tif", SPEC)

    one = staging.merge(staging.inspect_tiles([unsplit], SPEC), tmp_path / "one.tif", SPEC,
                        keep_sources=True)
    assert staging.data_digest(merged) == staging.data_digest(one) == staging.data_digest(
        unsplit)
    (got, t_got, desc, units), (want, t_want, *_) = read(merged), read(unsplit)
    assert np.array_equal(got, want)
    assert tuple(t_got) == tuple(t_want)
    assert desc == ("frequency", "n_obs")
    assert units == [{"UNITS": b.units} for b in SPEC.bands]


def test_the_merged_file_is_a_plain_tiled_geotiff_that_stays_writable(tmp_path, run, unsplit):
    merged = staging.merge(staging.inspect_tiles([unsplit], SPEC), tmp_path / "m.tif", SPEC,
                           keep_sources=True)
    with rasterio.open(merged) as src:
        structure = src.tags(ns="IMAGE_STRUCTURE")
        assert src.block_shapes == [(512, 512)] * 2 and src.overviews(1) == []
        assert src.nodatavals == (C.EXPORT_NODATA,) * 2
    assert structure.get("LAYOUT") != "COG"
    assert (structure["COMPRESSION"], structure["PREDICTOR"]) == ("DEFLATE", "3")


def test_single_ee_cog_is_never_opened_for_update(tmp_path, monkeypatch, run, unsplit):
    """minimal's bug: Earth Engine's COG opened r+ and written into. The one
    file goes through the same writer as a split, read-only, and its bytes
    are the same afterwards."""
    src = tmp_path / unsplit.name
    src.write_bytes(unsplit.read_bytes())
    before = src.read_bytes()
    opened = []
    real_open = rasterio.open

    def spy(path, mode="r", *args, **kwargs):
        opened.append((os.fspath(path), mode))
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(rasterio, "open", spy)
    grid = staging.inspect_tiles([src], SPEC)
    merged = staging.merge(grid, tmp_path / "merged.tif", SPEC, keep_sources=True)
    monkeypatch.undo()

    assert {mode for path, mode in opened if path == str(src)} == {"r"}
    assert src.read_bytes() == before
    assert staging.data_digest(merged) == staging.data_digest(src)


def test_the_downloaded_files_go_once_the_merge_is_complete_and_not_before(
        tmp_path, monkeypatch, run):
    paths = make_export(tmp_path / "ee", stem=run.description, bbox=SMALL_BBOX, split=(2, 2))
    grid = staging.inspect_tiles(paths, SPEC)

    def no_rename(*_a):
        raise OSError("disk full")

    monkeypatch.setattr(staging.os, "replace", no_rename)
    with pytest.raises(OSError, match="disk full"):
        staging.merge(grid, tmp_path / "merged.tif", SPEC)
    assert all(p.exists() for p in paths), "a failed merge must keep its inputs"
    assert sorted(tmp_path.iterdir()) == [tmp_path / "ee"], "nothing half-written is left"

    monkeypatch.undo()
    staging.merge(grid, tmp_path / "merged.tif", SPEC)
    assert not any(p.exists() for p in paths)


def test_the_digest_is_the_numbers_not_the_file_layout(tmp_path, run):
    """SLMAP_SOURCE_SHA256 ties the download to the tiles. Re-tiling,
    recompressing or re-tagging must not change it; one pixel, or the grid
    moved by one pixel, must."""
    [cog] = make_export(tmp_path / "a", stem="x", bbox=SMALL_BBOX)
    [plain] = make_export(tmp_path / "b", stem="x", bbox=SMALL_BBOX, as_ee_cog=False)
    assert cog.read_bytes() != plain.read_bytes()
    assert staging.data_digest(cog) == staging.data_digest(plain)

    def one_pixel(f):
        f.bands[1][50, 60] += 1
        return f

    def moved(f):
        return dataclasses.replace(f, transform=f.transform @ Affine.translation(1, 0))

    for name, change in (("pixel", one_pixel), ("origin", moved),
                         ("nodata", _set(nodata=-9999.0))):
        [other] = make_export(tmp_path / name, stem="x", bbox=SMALL_BBOX, mutate=change)
        assert staging.data_digest(other) != staging.data_digest(cog), name


# --- inspect_tiles refuses anything that is not an exact tiling ----------------------


def _at(index, change):
    """A fixtures mutate hook that changes only the file at split `index`."""
    def mutate(f):
        return change(f) if f.index == index else f
    return mutate


def _set(**fields):
    return lambda f: dataclasses.replace(f, **fields)


def _shift_half_a_pixel(f):
    return dataclasses.replace(f, transform=f.transform @ Affine.translation(0.5, 0))


def _one_column_wider(f):
    return dataclasses.replace(f, bands=[np.pad(b, ((0, 0), (0, 1)), constant_values=0.5)
                                         for b in f.bands])


def _one_column_narrower(f):
    return dataclasses.replace(f, bands=[b[:, :-1] for b in f.bands])


def _finer_pixels(f):
    t = f.transform
    return dataclasses.replace(f, transform=Affine(t.a * 0.999, 0, t.c, 0, t.e * 0.999, t.f))


@pytest.mark.parametrize(
    ("defect", "mutate", "found"),
    [
        ("gap", _at((1, 1), lambda f: None), "gap: no file covers the cell at row"),
        ("overlap", _at((1, 1), _one_column_wider), "overlap: "),
        ("half_pixel_offset", _at((2, 0), _shift_half_a_pixel), "off the mosaic's pixel grid"),
        ("nodata_mismatch", _at((0, 2), _set(nodata=0.0)), "no-data [0.0, 0.0], not -1.0"),
        ("dtype_mismatch", _at((2, 2), _set(dtype="float64")), "float64 band(s), not float32"),
        ("res_mismatch", _at((1, 0), _finer_pixels), "do not share one pixel size"),
    ],
)
def test_merge_rejects(tmp_path, run, defect, mutate, found):
    paths = make_export(tmp_path, stem=run.description, bbox=SMALL_BBOX, split=(3, 3),
                        mutate=mutate)
    with pytest.raises(staging.StagingError) as e:
        staging.inspect_tiles(paths, SPEC)
    assert any(found in p for p in e.value.problems), e.value.problems


def test_a_file_narrower_than_its_column_is_a_gap(tmp_path, run):
    """Every cell has a file, so only the widths can show it: one file a
    pixel short of the next column. Missed, merge would fill that strip with
    -1, which QC accepts in both bands as no data, and a strip of the map
    would be published as missing with no error at all."""
    paths = make_export(tmp_path, stem=run.description, bbox=SMALL_BBOX, split=(3, 3),
                        mutate=_at((0, 0), _one_column_narrower))
    with pytest.raises(staging.StagingError) as e:
        staging.inspect_tiles(paths, SPEC)
    assert any(p.startswith(f"gap: {paths[0].name} is ")
               and "pixels in width, but the next column" in p
               for p in e.value.problems), e.value.problems


def test_two_files_at_the_same_offset_are_refused(tmp_path, run):
    """inspect_tiles places files by their geotransform alone, so a copy of
    one under another name lands on the same cell. Merged, one would hide
    the other, and nothing says which export wrote what is shown."""
    paths = make_export(tmp_path, stem=run.description, bbox=SMALL_BBOX, split=(3, 3))
    dup = paths[4].with_name(paths[4].stem + "-copy.tif")
    shutil.copy(paths[4], dup)
    with pytest.raises(staging.StagingError) as e:
        staging.inspect_tiles([*paths, dup], SPEC)
    assert any("overlap: 2 files start at" in p and dup.name in p
               for p in e.value.problems), e.value.problems


def test_every_problem_is_listed_not_only_the_first(tmp_path, run):
    def two_defects(f):
        if f.index == (0, 1):
            return dataclasses.replace(f, nodata=0.0)
        if f.index == (2, 1):
            return dataclasses.replace(f, dtype="float64", descriptions=("n_obs", "frequency"))
        return f

    paths = make_export(tmp_path, stem=run.description, bbox=SMALL_BBOX, split=(3, 3),
                        mutate=two_defects)
    with pytest.raises(staging.StagingError) as e:
        staging.inspect_tiles(paths, SPEC)
    problems = e.value.problems
    assert any(paths[1].name in p and "no-data" in p for p in problems)
    assert any(paths[7].name in p and "float64" in p for p in problems)
    assert any(paths[7].name in p and "band order" in p for p in problems)
    assert any("band descriptions differ" in p for p in problems)


def test_a_file_that_is_not_a_geotiff_is_named(tmp_path, run):
    paths = make_export(tmp_path, stem=run.description, bbox=SMALL_BBOX, split=(2, 2))
    paths[3].write_bytes(paths[3].read_bytes()[:100])
    with pytest.raises(staging.StagingError, match=paths[3].name):
        staging.inspect_tiles(paths, SPEC)


def test_nothing_to_merge_is_an_error(run):
    with pytest.raises(staging.StagingError, match="no staged files"):
        staging.inspect_tiles([], SPEC)


# --- list_staged: Earth Engine's files and nothing else ------------------------------


def test_list_finds_the_runs_files_and_pins_their_generations(run):
    bucket = fakes.FakeGCSBucket()
    names = [f"{run.object_stem}-0000000000-{c:010d}.tif" for c in (0, 256)]
    for n in names:
        bucket.put(n, b"II*\0 not really a tiff", time_created=CREATED)
    bucket.put(f"{run.prefix[:-1]}x/{run.description}x.tif", b"another run")
    bucket.put(f"state/flood-frequency/{run.description}.json", b"{}")

    objs = staging.list_staged(bucket, run)
    assert [o.name for o in objs] == names
    for o in objs:
        blob = bucket.get_blob(o.name)
        assert (o.generation, o.size, o.crc32c, o.time_created) == (
            blob.generation, blob.size, blob.crc32c, CREATED)


def test_an_empty_prefix_lists_nothing(run):
    assert staging.list_staged(fakes.FakeGCSBucket(), run) == []


@pytest.mark.parametrize("stray", [".aux.xml", "-0000000000.tif", "-1-2.tif", ".TIF",
                                   "/nested.tif", "/"])
def test_list_rejects_unexpected_object(run, stray):
    """An EE naming change, a sidecar, a manual upload, a 'folder': each
    fails loudly and by name, rather than reading as 'nothing to collect'."""
    bucket = fakes.FakeGCSBucket()
    bucket.put(run.object_stem + ".tif", b"tiff")
    bucket.put(run.object_stem + stray, b"stray")
    with pytest.raises(staging.StagingError) as e:
        staging.list_staged(bucket, run)
    [problem] = e.value.problems
    assert f"gs://{bucket.name}/{run.object_stem}{stray} is not a file Earth Engine writes" in (
        problem)


def test_list_rejects_mixed_forms(run):
    bucket = fakes.FakeGCSBucket()
    bucket.put(run.object_stem + ".tif", b"one file")
    bucket.put(run.object_stem + "-0000000000-0000000000.tif", b"a split file")
    with pytest.raises(staging.StagingError, match="both .* and split files"):
        staging.list_staged(bucket, run)


def test_list_rejects_zero_byte(run):
    bucket = fakes.FakeGCSBucket()
    bucket.put(run.object_stem + "-0000000000-0000000000.tif", b"tiff")
    bucket.put(run.object_stem + "-0000000000-0000000256.tif", b"")
    with pytest.raises(staging.StagingError, match=r"0000000256\.tif is empty"):
        staging.list_staged(bucket, run)


def test_list_rejects_stale_time_created(run):
    """An object from before the export started is left from an earlier
    export of the same name. A minute of clock skew is not."""
    [op] = R.ops_for(run.description, fakes.fake_ops(
        run.description, ("SUCCEEDED", CREATED, CREATED + timedelta(hours=1), None)))
    bucket = fakes.FakeGCSBucket()
    bucket.put(run.object_stem + "-0000000000-0000000000.tif", b"skewed",
               time_created=CREATED - timedelta(seconds=59))
    assert len(staging.list_staged(bucket, run, op)) == 1

    bucket.put(run.object_stem + "-0000000000-0000000256.tif", b"stale",
               time_created=CREATED - timedelta(minutes=2))
    with pytest.raises(staging.StagingError, match=r"0000000256\.tif was created .* before "
                                                   r"export"):
        staging.list_staged(bucket, run, op)
    assert len(staging.list_staged(bucket, run)) == 2, "without an op record, age is unknown"


# --- download: the generations listed, whole, with room to work ---------------------


@pytest.fixture
def staged(tmp_path, run):
    bucket = fakes.FakeGCSBucket()
    paths = make_export(tmp_path / "ee", stem=run.description, bbox=SMALL_BBOX, split=(2, 2))
    stage(bucket, run, paths)
    return bucket, paths


def test_download_pins_generation_and_checks_size(tmp_path, run, staged):
    bucket, paths = staged
    objs = staging.list_staged(bucket, run)
    got = staging.download(bucket, objs, tmp_path / "work")
    assert [p.read_bytes() for p in got] == [p.read_bytes() for p in paths]
    assert bucket.downloaded == [(o.name, o.generation) for o in objs]

    # Rewritten between the listing and the download: refused, nothing kept.
    dest = tmp_path / "again"
    bucket.put(objs[2].name, paths[2].read_bytes())
    with pytest.raises(staging.StagingError, match="rewritten after it was listed"):
        staging.download(bucket, objs, dest)
    assert list(dest.iterdir()) == [], "half a collection must not be left to merge"
    assert bucket.downloaded[-2:] == [(o.name, o.generation) for o in objs[:2]]

    # Not the size it was listed at.
    objs = staging.list_staged(bucket, run)
    short = dataclasses.replace(objs[0], size=objs[0].size + 1)
    dest = tmp_path / "short"
    with pytest.raises(staging.StagingError, match="listed at"):
        staging.download(bucket, [short], dest)
    assert list(dest.iterdir()) == []


def test_disk_preflight_quotes_both_numbers(tmp_path, monkeypatch, run, staged):
    bucket, _ = staged
    objs = staging.list_staged(bucket, run)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(staging.shutil, "disk_usage", lambda _p: usage(10**12, 0, 1_000_000))
    need = 3 * sum(o.size for o in objs) + staging.DISK_HEADROOM_BYTES
    with pytest.raises(staging.StagingError) as e:
        staging.download(bucket, objs, tmp_path / "work")
    assert "1,000,000 bytes free" in str(e.value) and f"needs {need:,}" in str(e.value)
    assert bucket.downloaded == [], "the check comes before any byte is downloaded"


def test_staged_download_inspect_merge_is_the_export(tmp_path, run, staged):
    bucket, paths = staged
    local = staging.download(bucket, staging.list_staged(bucket, run), tmp_path / "work")
    want = staging.data_digest(staging.merge(staging.inspect_tiles(paths, SPEC),
                                             tmp_path / "direct.tif", SPEC, keep_sources=True))
    merged = staging.merge(staging.inspect_tiles(local, SPEC), tmp_path / "work" / "m.tif", SPEC)
    assert staging.data_digest(merged) == want
    assert sorted(p.name for p in (tmp_path / "work").iterdir()) == ["m.tif"]


# --- delete_staged: exactly what was collected, only that ---------------------------


def test_delete_is_idempotent_and_respects_generations(run, capsys):
    bucket = fakes.FakeGCSBucket()
    for c in range(4):
        bucket.put(f"{run.object_stem}-0000000000-{c * 256:010d}.tif", b"tiff")
    bucket.put("flood/another-run/another-run.tif", b"not ours")
    bucket.put(f"state/flood-frequency/{run.description}.json", b"{}")
    objs = staging.list_staged(bucket, run)

    rewritten = bucket.put(objs[1].name, b"a newer export")
    bucket.get_blob(objs[2].name).delete()
    done = staging.delete_staged(bucket, objs)

    assert done.deleted == [objs[0].name, objs[3].name]
    assert done.gone == [objs[2].name]
    assert done.kept == [objs[1].name]
    assert "WARNING: kept" in capsys.readouterr().err
    assert bucket.get_blob(objs[1].name).generation == rewritten.generation
    assert sorted(n for n, _ in bucket.deleted) == sorted([objs[0].name, objs[2].name,
                                                           objs[3].name])
    left = {b.name for b in bucket.list_blobs()}
    assert {"flood/another-run/another-run.tif", objs[1].name} <= left

    # Again, as finalize re-run after a crash would: nothing more happens.
    again = staging.delete_staged(bucket, [(o.name, o.generation) for o in objs])
    assert (again.deleted, again.gone, again.kept) == (
        [], [objs[0].name, objs[2].name, objs[3].name], [objs[1].name])


def test_a_delete_refused_for_any_other_reason_is_not_swallowed(run):
    class Forbidden(Exception):
        code = 403

    class Refusing(fakes.FakeGCSBucket):
        def blob(self, name):
            blob = super().blob(name)

            def delete(**_kw):
                raise Forbidden("403 the service account may not delete")

            blob.delete = delete
            return blob

    bucket = Refusing()
    bucket.put(run.object_stem + ".tif", b"tiff")
    with pytest.raises(Forbidden):
        staging.delete_staged(bucket, staging.list_staged(bucket, run))
