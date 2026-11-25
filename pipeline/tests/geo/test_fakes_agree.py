"""The stdlib fakes agree with the libraries they stand in for. ROADMAP 3.2,
3.6.

The light tier tests publish.py and the reconciler against fakes.py because
it has no GDAL or Google libraries. That is only worth something if a fake
behaves like the real thing, so where the real library is installed - here -
each fake is checked against it.
"""
import random
import sys
from datetime import UTC, datetime

import fakes
import numpy as np
import pytest
from pmtiles.reader import MmapSource, Reader, all_tiles
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from rasterio.io import MemoryFile


def test_tile_ids_match_the_pmtiles_package():
    for z in range(8):
        for x in range(1 << z):
            for y in range(1 << z):
                assert fakes.zxy_to_tileid(z, x, y) == zxy_to_tileid(z, x, y), (z, x, y)


# A PNG tile carries no georeferencing, and is not meant to.
@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")
def test_fake_pmtiles_is_read_by_the_pmtiles_package(tmp_path):
    render = {"palette": "water", "stops": ["#f0f9ff", "#0369a1"], "domain": [0, 100],
              "interpolation": "srgb"}
    path = fakes.fake_pmtiles(tmp_path / "flood-frequency.pmtiles", layer_id="flood-frequency",
                              render=render, unit="% of observations",
                              source_sha256="ab" * 32, period="2015-01_2026-10")
    with path.open("rb") as f:
        reader = Reader(MmapSource(f))
        header = reader.header()
        meta = reader.metadata()
        tiles = list(all_tiles(reader.get_bytes))
    assert header["tile_type"] == TileType.PNG
    assert header["internal_compression"] == Compression.GZIP
    assert header["tile_compression"] == Compression.NONE
    assert meta["slmap"]["render"] == render
    assert meta["slmap"]["unit"] == "% of observations"
    [((z, _x, _y), tile)] = tiles
    assert z == header["min_zoom"] == header["max_zoom"]

    with MemoryFile(tile) as mem, mem.open() as png:
        rgba = png.read()
    assert rgba.shape == (4, 256, 256) and rgba.dtype == np.uint8
    assert not rgba.any(), "the fake tile is fully transparent, RGB 0"


def test_fake_operations_parse_with_earth_engines_own_converter():
    """The shape the reconciler reads is the shape earthengine-api handles."""
    ee_utils = pytest.importorskip("ee._cloud_api_utils")
    created = datetime(2026, 11, 6, 4, 41, 12, 345000, tzinfo=UTC)
    ops = fakes.fake_ops(
        "flood-frequency_2015-01_2026-10_0123456789",
        ("FAILED", datetime(2026, 11, 7, 4, 41), datetime(2026, 11, 7, 9), "quota exceeded"),
        ("SUCCEEDED", created, datetime(2026, 11, 6, 9), None, 7200),
        ("RUNNING", datetime(2026, 11, 8, 4, 41), None, None),
    )
    tasks = [ee_utils.convert_operation_to_task(op) for op in ops]
    assert [t["state"] for t in tasks] == ["FAILED", "COMPLETED", "RUNNING"]
    assert tasks[0]["error_message"] == "quota exceeded"
    assert tasks[1]["batch_eecu_usage_seconds"] == 7200.0
    assert tasks[1]["creation_timestamp_ms"] == round(created.timestamp() * 1000)
    assert all(t["id"] == op["name"].rsplit("/", 1)[1] for t, op in zip(tasks, ops, strict=True))


def test_fake_gcs_raises_google_api_core_exceptions():
    from google.api_core import exceptions

    assert fakes.NotFound is exceptions.NotFound
    assert fakes.PreconditionFailed is exceptions.PreconditionFailed
    bucket = fakes.FakeGCSBucket()
    with pytest.raises(exceptions.NotFound):
        bucket.blob("absent").delete()


def test_fake_s3_raises_botocore_client_errors():
    from botocore.exceptions import ClientError

    with pytest.raises(ClientError) as e:
        fakes.FakeS3().head_object(Bucket="b", Key="absent")
    assert e.value.response["Error"]["Code"] == "404"


def test_pure_python_crc32c_matches_google_crc32c(monkeypatch):
    import google_crc32c

    data = random.Random(1).randbytes(4096)
    fast = fakes.crc32c(data)
    monkeypatch.setitem(sys.modules, "google_crc32c", None)  # import now fails
    assert fakes.crc32c(data) == fast == google_crc32c.value(data)
