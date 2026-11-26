"""staging.write_download_cog: the file a reader downloads holds exactly the
exported numbers and says what they are. ROADMAP 3.2, 7.4.

The download is the published archive: the tiles are rendered from it, a
repackage re-tags it, and publish.py matches its digest against the tiles.
So it must be a strict COG, its numbers bit-identical to the verified merge,
on the same grid (no reprojection), its overviews never synthesising a value,
and its tags saying — inside the file — that the layer is held. Any failure
leaves nothing behind, least of all in pipeline/out/, which publish.py
uploads.
"""
import json
from datetime import date

import config as C
import fakes
import numpy as np
import palettes
import publish
import pytest
import rasterio
import staging
from fixtures import make_export
from flood import qc
from flood import run as R
from rio_cogeo.cogeo import cog_validate

# rio-cogeo 7.0.4 multiplies Affines with `*` inside cog_translate, which
# affine 3 deprecates. Its code, not this repository's.
pytestmark = pytest.mark.filterwarnings("ignore:Use `@` matmul:PendingDeprecationWarning")

RUN = R.expected_run(date(2026, 11, 25), canary=True, nonce="99")


@pytest.fixture(scope="module")
def merged(tmp_path_factory):
    """Freetown, exported as a 2 x 2 split, merged and verified: what PROCESS
    hands write_download_cog."""
    tmp = tmp_path_factory.mktemp("merged")
    paths = make_export(tmp / "ee", stem=RUN.description, bbox=RUN.bbox, split=(2, 2))
    path = staging.merge(staging.inspect_tiles(paths, R.EXPORT), tmp / "merged.tif", R.EXPORT)
    qc.verify(path, RUN)
    return path


def tags_for(source: str, manifest=None) -> dict[str, str]:
    return R.download_tags(manifest or publish.load(), RUN, source_sha256=source,
                           ee_operation="projects/slmap-test/operations/OP", git_sha="2" * 40)


@pytest.fixture(scope="module")
def cog(merged, tmp_path_factory):
    dst = tmp_path_factory.mktemp("work") / "downloads" / "flood-frequency.tif"
    return staging.write_download_cog(merged, dst, tags_for(staging.data_digest(merged)))


def test_the_download_is_a_strictly_valid_cog(cog):
    assert cog_validate(cog, strict=True, quiet=True) == (True, [], [])
    with rasterio.open(cog) as src:
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert src.block_shapes == [(512, 512)] * 2
        assert src.overviews(1), "a Freetown-sized file has at least one overview"


def test_the_download_holds_exactly_the_merged_numbers_on_the_same_grid(cog, merged):
    """No reprojection, no resampling, no rounding: the digest publish.py
    compares against the tiles is the merged file's."""
    assert staging.data_digest(cog) == staging.data_digest(merged)
    with rasterio.open(cog) as a, rasterio.open(merged) as b:
        assert (a.crs, tuple(a.transform), a.shape) == (b.crs, tuple(b.transform), b.shape)
        assert a.nodatavals == b.nodatavals == (C.EXPORT_NODATA,) * 2
        assert np.array_equal(a.read(), b.read())
        assert a.transform.a == pytest.approx(R.EXPORT.pixel_deg, rel=1e-12)


def test_overviews_are_nearest(cog):
    """A zoomed-out reader sees exported pixels, never an average: an averaged
    n_obs is not a count, and an averaged frequency is not wet / n_obs."""
    with rasterio.open(cog) as src:
        assert src.tags()["OVERVIEW_RESAMPLING"] == "NEAREST"
        full = src.read()
    with rasterio.open(cog, overview_level=0) as ov:
        small = ov.read()
    # Every overview pixel is one source pixel: its (frequency, n_obs) pair,
    # bit for bit, as one 64-bit key.
    def keys(a):
        bits = a.reshape(2, -1).view(np.uint32).astype(np.uint64)
        return (bits[0] << np.uint64(32)) | bits[1]

    assert np.isin(keys(small), keys(full)).all()
    stats = qc.check_block(small[0], small[1], min_obs=C.MIN_VALID_OBSERVATIONS,
                           max_obs=qc.max_observations(RUN.end))
    assert stats.failures == ()


def test_the_download_says_what_it_is_and_that_it_is_held(cog, merged):
    with rasterio.open(cog) as src:
        tags = src.tags()
        descriptions = src.descriptions
        units = [src.tags(i).get("UNITS") for i in src.indexes]
    assert tags["SLMAP_LICENCE"] == C.DATA_LICENCE
    assert tags["SLMAP_CITATION"].startswith("none - not yet citable")
    assert tags["SLMAP_GATE"].startswith("held: ") and "TO BE WRITTEN" in tags["SLMAP_GATE"]
    assert tags["SLMAP_PARAMS_HASH"] == RUN.params_hash
    assert json.loads(tags["SLMAP_PARAMS"]) == RUN.params
    assert tags["SLMAP_SOURCE_SHA256"] == staging.data_digest(merged)
    assert tags["SLMAP_LAYER_ID"] == "flood-frequency"
    assert tags["TIFFTAG_COPYRIGHT"].startswith(C.DATA_LICENCE)
    assert "never zero" in tags["TIFFTAG_IMAGEDESCRIPTION"]
    assert descriptions == ("frequency", "n_obs")
    assert units == ["fraction of valid observations, 0-1", "count"]


def test_publish_accepts_the_download_beside_tiles_rendered_from_it(cog, tmp_path, monkeypatch,
                                                                    manifest):
    """The other end of the contract: publish.py's own checks, against the
    file this module writes, with tiles claiming the same numbers."""
    out = tmp_path / "out"
    (out / "downloads").mkdir(parents=True)
    (out / "downloads" / "flood-frequency.tif").write_bytes(cog.read_bytes())
    flood = R.flood_layer(manifest)
    fakes.fake_pmtiles(
        out / "flood-frequency.pmtiles", layer_id="flood-frequency",
        render=palettes.render_contract(flood["palette"], flood["domain"]),
        unit=flood["unit"], source_sha256=staging.data_digest(cog), period=RUN.period)
    monkeypatch.setattr(C, "OUT", out)
    matched, orphans = publish.discover(manifest)
    assert orphans == []
    assert set(publish.check_artefacts(manifest, matched)) == {"flood-frequency"}


# --- failure leaves nothing behind ---------------------------------------------------


def _cog_invalid(monkeypatch):
    import rio_cogeo.cogeo

    monkeypatch.setattr(rio_cogeo.cogeo, "cog_validate",
                        lambda *_a, **_k: (False, ["injected: not a COG"], []))
    return "not a valid COG: injected"


def _digest_differs(monkeypatch):
    real = staging.data_digest
    monkeypatch.setattr(staging, "data_digest",
                        lambda p: "0" * 64 if p.name.endswith(".part") else real(p))
    return "the translation changed data"


def _source_truncated(monkeypatch, src):
    src.write_bytes(src.read_bytes()[:2000])
    return None


@pytest.mark.parametrize("failure", [_cog_invalid, _digest_differs, _source_truncated])
def test_failed_checks_leave_nothing_in_out(merged, tmp_path, monkeypatch, failure):
    out = tmp_path / "out"
    out.mkdir()
    (out / "stats.json").write_text("{}")
    before = {p: p.read_bytes() for p in out.rglob("*")}
    monkeypatch.setattr(C, "OUT", out)
    monkeypatch.setattr(C, "WORK", tmp_path / "work")

    src = tmp_path / "merged.tif"
    src.write_bytes(merged.read_bytes())
    args = (monkeypatch, src) if failure is _source_truncated else (monkeypatch,)
    found = failure(*args)
    dst = C.WORK / "downloads" / "flood-frequency.tif"
    with pytest.raises(Exception) as e:
        staging.write_download_cog(src, dst, tags_for("ab" * 32))
    if found is not None:
        assert isinstance(e.value, staging.StagingError) and found in str(e.value)

    assert {p: p.read_bytes() for p in out.rglob("*")} == before
    assert list(dst.parent.iterdir()) == [], "no download, and no half-written one"


def _translate_with(monkeypatch, **override):
    """The real cog_translate, with some of its arguments overridden (a
    callable is applied to the argument it replaces): a translation that
    drops what it was asked to write, as a rio-cogeo or GDAL change could."""
    import rio_cogeo.cogeo

    real = rio_cogeo.cogeo.cog_translate

    def wrapped(src, dst, profile, **kw):
        for k, v in override.items():
            kw[k] = v(kw[k]) if callable(v) else v
        return real(src, dst, profile, **kw)

    monkeypatch.setattr(rio_cogeo.cogeo, "cog_translate", wrapped)


def _tag_dropped(monkeypatch):
    _translate_with(monkeypatch, additional_cog_metadata=lambda tags: {
        k: v for k, v in tags.items() if k != "SLMAP_GATE"})
    return "tags ['SLMAP_GATE'] did not read back as written"


def _band_tags_dropped(monkeypatch):
    _translate_with(monkeypatch, forward_band_tags=False)
    return "its band tags is [{}, {}]"


@pytest.mark.parametrize("failure", [_tag_dropped, _band_tags_dropped])
def test_tags_that_do_not_read_back_are_refused(merged, tmp_path, monkeypatch, failure):
    """A download without SLMAP_GATE no longer says, inside the file, that
    the layer is held; one without its bands' UNITS no longer says that
    frequency is a 0-1 fraction, not the map's percentage. Either is refused
    with its numbers intact, and nothing is left at the destination."""
    monkeypatch.setattr(C, "OUT", tmp_path / "out")
    found = failure(monkeypatch)
    dst = tmp_path / "work" / "downloads" / "flood-frequency.tif"
    with pytest.raises(staging.StagingError) as e:
        staging.write_download_cog(merged, dst, tags_for("ab" * 32))
    assert found in str(e.value)
    assert list(dst.parent.iterdir()) == []


def test_a_download_is_never_built_in_out(merged, tmp_path, monkeypatch):
    """publish.py uploads whatever is in pipeline/out/. A download is built in
    WORK and moved there only once the tiles made from it pass their checks."""
    monkeypatch.setattr(C, "OUT", tmp_path / "out")
    dst = tmp_path / "out" / "downloads" / "flood-frequency.tif"
    with pytest.raises(staging.StagingError, match="which publish.py uploads"):
        staging.write_download_cog(merged, dst, tags_for("ab" * 32))
    assert not (tmp_path / "out").exists()


def test_tags_must_be_text(merged, tmp_path):
    with pytest.raises(TypeError, match="SLMAP_PARAMS"):
        staging.write_download_cog(merged, tmp_path / "x.tif",
                                   {**tags_for("ab" * 32), "SLMAP_PARAMS": {"a": 1}})
    assert list(tmp_path.iterdir()) == []
