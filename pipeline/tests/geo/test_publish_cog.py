"""publish.py against a real COG download and real libraries. ROADMAP 2.2, 3.6,
7.4.

The light tier tests every decision in publish.py with the download's tags
patched in, because it has no GDAL to read them. Here the download is a COG
written the way the pipeline writes one (rio-cogeo, tags set at translation),
so the tags publish.py compares are the ones it will really read. Also here:
the stdlib PMTiles reader against the pmtiles package, and the R2 client
against botocore, which the light tier has neither of.
"""
from dataclasses import asdict

import config as C
import fakes
import numpy as np
import palettes as P
import pmtiles_meta
import publish
import pytest
import r2
import rasterio
from fixtures import make_export
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer
from rasterio.transform import from_bounds
from rio_cogeo.cogeo import cog_translate
from rio_cogeo.profiles import cog_profiles

SOURCE = "cd" * 32
FLOOD = "flood-frequency"
#: A few dozen pixels a side inside Freetown: enough to be a real COG.
SMALL_BBOX = (-13.30, 8.40, -13.28, 8.42)

# rio-cogeo 7.0.4 multiplies Affines with `*` inside cog_translate, which
# affine 3 deprecates. Its code, not this repository's.
pytestmark = pytest.mark.filterwarnings("ignore:Use `@` matmul:PendingDeprecationWarning")


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    d = tmp_path / "out"
    d.mkdir()
    monkeypatch.setattr(C, "OUT", d)
    return d


def tiles(out_dir, manifest):
    flood = next(l for l in manifest["layers"] if l["id"] == FLOOD)
    return fakes.fake_pmtiles(
        out_dir / f"{FLOOD}.pmtiles", layer_id=FLOOD,
        render=P.render_contract(flood["palette"], flood["domain"]), unit=flood["unit"],
        source_sha256=SOURCE, period="2015-01_2026-10",
    )


def download(out_dir, tmp_path, **tags):
    """downloads/flood-frequency.tif as a COG carrying these tags, over the
    ones a correct download carries."""
    [src] = make_export(tmp_path / "export", stem="x", bbox=SMALL_BBOX)
    dst = out_dir / "downloads" / f"{FLOOD}.tif"
    dst.parent.mkdir()
    cog_translate(
        src, dst, cog_profiles.get("deflate"), quiet=True,
        additional_cog_metadata={"SLMAP_LAYER_ID": FLOOD, "SLMAP_LICENCE": C.DATA_LICENCE,
                                 "SLMAP_SOURCE_SHA256": SOURCE, **tags},
    )
    return dst


def test_both_artefacts_in_a_dry_run_are_held_at_pending(manifest, out_dir, tmp_path, capsys):
    tiles(out_dir, manifest)
    tif = download(out_dir, tmp_path)
    assert publish.cog_tags(tif)["SLMAP_SOURCE_SHA256"] == SOURCE

    assert publish.main(["--dry-run", "--fail-on-orphans"]) == 0
    out = capsys.readouterr().out
    assert f"downloads/{FLOOD}.{publish.sha256_of(tif)[:16]}.tif" in out
    assert "HELD at pending: flood-frequency" in out


def test_a_download_of_other_numbers_is_refused(manifest, out_dir, tmp_path, capsys):
    """The tiles say they were rendered from one set of numbers and the COG
    holds another: the map and the download would disagree."""
    tiles(out_dir, manifest)
    download(out_dir, tmp_path, SLMAP_SOURCE_SHA256="ef" * 32)
    assert publish.main(["--dry-run"]) == 4
    assert "the download and the map would not show the same data" in capsys.readouterr().err


def test_a_download_under_another_licence_is_refused(manifest, out_dir, tmp_path, capsys):
    """The manifest states config.DATA_LICENCE for the file; the file must say
    the same about itself, since it travels without the manifest."""
    tiles(out_dir, manifest)
    download(out_dir, tmp_path, SLMAP_LICENCE="All rights reserved")
    assert publish.main(["--dry-run"]) == 4
    assert "licensed 'All rights reserved'" in capsys.readouterr().err


def test_a_geotiff_that_is_not_cloud_optimized_is_refused(manifest, out_dir, capsys):
    """The manifest will say format COG and the upload's Content-Type
    profile=cloud-optimized. A striped GeoTIFF with no overviews opens, and
    carries the right tags, but a reader fetching it by Range request would
    have to pull most of the file to draw any of it."""
    tiles(out_dir, manifest)
    plain = out_dir / "downloads" / f"{FLOOD}.tif"
    plain.parent.mkdir()
    with rasterio.open(
        plain, "w", driver="GTiff", width=600, height=600, count=1, dtype="float32",
        crs="EPSG:4326", transform=from_bounds(*SMALL_BBOX, 600, 600), tiled=False,
    ) as dst:
        dst.write(np.zeros((1, 600, 600), dtype="float32"))
        dst.update_tags(SLMAP_LAYER_ID=FLOOD, SLMAP_LICENCE=C.DATA_LICENCE,
                        SLMAP_SOURCE_SHA256=SOURCE)
    assert publish.main(["--dry-run"]) == 4
    assert "not a cloud-optimized GeoTIFF" in capsys.readouterr().err


# A PNG carries no georeferencing, and GDAL says so on opening it.
@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")
def test_a_file_that_is_not_a_geotiff_is_refused(manifest, out_dir, capsys):
    tiles(out_dir, manifest)
    fake = out_dir / "downloads" / f"{FLOOD}.tif"
    fake.parent.mkdir()
    fake.write_bytes(fakes.png_rgba(4, 4))
    assert publish.main(["--dry-run"]) == 4
    assert "not a GeoTIFF" in capsys.readouterr().err


@pytest.mark.parametrize("compression", [Compression.GZIP, Compression.NONE])
def test_the_stdlib_reader_agrees_with_the_pmtiles_package(tmp_path, compression):
    """pmtiles_meta reads only the header and the metadata, by struct. On an
    archive the pmtiles package wrote, it must give the package's answer."""
    path = tmp_path / "a.pmtiles"
    meta = {"name": "a", "slmap": {"layer_id": "a", "render": {"domain": [0, 100]}}}
    with path.open("wb") as f:
        w = Writer(f)
        w.write_tile(zxy_to_tileid(6, 29, 30), fakes.png_rgba(256, 256))
        w.write_tile(zxy_to_tileid(7, 58, 61), fakes.png_rgba(256, 256, (1, 2, 3, 255)))
        w.finalize({
            "tile_type": TileType.PNG, "tile_compression": Compression.NONE,
            "internal_compression": compression,
            "min_zoom": 6, "max_zoom": 7,
            "min_lon_e7": -134000000, "min_lat_e7": 68500000,
            "max_lon_e7": -102500000, "max_lat_e7": 100500000,
            "center_zoom": 6, "center_lon_e7": -118000000, "center_lat_e7": 84500000,
        }, meta)

    from pmtiles.reader import MmapSource, Reader

    with path.open("rb") as f:
        reader = Reader(MmapSource(f))
        theirs = {k: getattr(v, "value", v) for k, v in reader.header().items()}
        their_meta = reader.metadata()

    ours = pmtiles_meta.read_header(path)
    assert asdict(ours) == theirs
    assert pmtiles_meta.read_metadata(path, ours) == their_meta == meta


def test_the_r2_client_is_configured_for_an_s3_compatible_store(monkeypatch):
    """boto3 from 1.36 adds checksum headers to every request unless told
    not to, and S3-compatible stores do not all accept them.

    Building the client sends no request only if it finds credentials
    without asking the cloud metadata service, so the test gives it dummy
    ones the way the publish workflow gives it real ones: in the
    environment. conftest.py has removed any the machine had."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-key-id")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")
    monkeypatch.setattr(C, "R2_ENDPOINT", "https://account.r2.test")
    c = r2.client()
    assert c._request_signer._credentials.access_key == "test-key-id"
    assert c.meta.endpoint_url == "https://account.r2.test"
    assert c.meta.region_name == "auto"
    assert c.meta.config.request_checksum_calculation == "when_required"
    assert c.meta.config.response_checksum_validation == "when_required"
    # max_attempts counts retries; botocore stores it as attempts in all.
    assert c.meta.config.retries == {"mode": "standard", "total_max_attempts": 11}


def test_r2_reads_a_missing_key_from_botocores_own_error(monkeypatch):
    """The codes r2.not_found accepts are the ones botocore raises."""
    from botocore.exceptions import ClientError

    for code in ("404", "NoSuchKey", "NotFound"):
        assert r2.not_found(ClientError({"Error": {"Code": code}}, "HeadObject"))
    assert not r2.not_found(ClientError({"Error": {"Code": "403"}}, "HeadObject"))
