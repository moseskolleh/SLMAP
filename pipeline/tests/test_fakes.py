"""The fakes in fakes.py, and the two guards around the test suite itself.
ROADMAP 0.9, 3.2, 3.6.

Light tier: stdlib only. The fakes stand in for R2, Cloud Storage and Earth
Engine in every test of the unattended pipeline, so what they enforce - a
missing key is a 404, a stale generation is a 412 - is what those tests can
prove. geo/test_fakes_agree.py checks them against the real libraries.
"""
import gzip
import json
import os
import socket
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import config as C
import fakes
import pytest

GEO_TESTS = Path(__file__).parent / "geo"

RENDER = {"palette": "water", "stops": ["#f0f9ff", "#7dd3fc", "#0369a1"], "domain": [0, 100],
          "interpolation": "srgb"}


# --- the guards around the suite -------------------------------------------------


def test_network_is_blocked():
    """A test that reached a real service would pass with credentials on a
    laptop and fail on CI, or write to a real bucket. conftest.py refuses
    both the name lookup and the connection."""
    with pytest.raises(RuntimeError, match="tests must not reach the network"):
        socket.create_connection(("example.org", 80), timeout=1)
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s,
        pytest.raises(RuntimeError, match="tests must not reach the network"),
    ):
        s.connect(("192.0.2.1", 80))  # an address, so no lookup happens first


def test_tests_see_no_aws_settings_from_the_machine_running_them():
    """A CI runner has no AWS credentials or profile. A laptop or container
    with them would let a boto3 client built without credentials pass here
    and fail on CI, as the R2 client test once did. conftest.py removes them
    for every test."""
    files = ("AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE")
    assert [n for n in os.environ if n.startswith("AWS_") and n not in files] == []
    for name in files:
        assert not os.path.exists(os.environ[name]), f"{name} points at a real file"


def test_test_module_basenames_are_unique_and_shadow_nothing():
    """pytest imports test files and their helpers by basename: there is no
    __init__.py, and the default import mode puts each directory on sys.path.
    So geo/test_x.py beside test_x.py fails collection, and a helper named
    like a pipeline module (geo/palettes.py) would be imported in its place."""
    tests = Path(__file__).parent
    names = [p.stem for p in tests.rglob("*.py")
             if p.name != "conftest.py" and "__pycache__" not in p.parts]
    assert sorted({n for n in names if names.count(n) > 1}) == []
    pipeline = C.ROOT / "pipeline"
    importable = {p.stem for p in pipeline.glob("*.py")} | {
        d.name for d in pipeline.iterdir()
        if d.is_dir() and d.name not in ("tests", "__pycache__") and any(d.glob("*.py"))
    }
    assert "flood" in importable and "config" in importable
    assert sorted(set(names) & importable) == []


def geo_run(**env_extra: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items()
           if k not in ("SLMAP_REQUIRE_GEO", "SLMAP_PRETEND_MISSING")}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", str(GEO_TESTS)],
        cwd=C.ROOT, env={**env, **env_extra}, capture_output=True, text=True, timeout=300,
    )


def test_geo_guard_fails_loudly():
    """The pipeline-geo job sets SLMAP_REQUIRE_GEO=1. If the geo stack is not
    importable there, the job must fail, not collect nothing and go green.
    SLMAP_PRETEND_MISSING makes this testable where rasterio is installed;
    where it is not, it is really missing and the result is the same."""
    result = geo_run(SLMAP_REQUIRE_GEO="1", SLMAP_PRETEND_MISSING="rasterio")
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "SLMAP_REQUIRE_GEO=1 but the geo stack is not importable" in output
    assert "rasterio" in output


def test_without_the_guard_the_geo_tier_is_not_collected():
    """The other side: a laptop without GDAL, or the light CI job, collects no
    geo test at all rather than failing on an import. pytest exits 5, 'no
    tests ran': not an error during collection (2) or in a conftest (4)."""
    result = geo_run(SLMAP_PRETEND_MISSING="rasterio")
    assert result.returncode == 5, result.stdout + result.stderr


# --- PMTiles ---------------------------------------------------------------------


def varints(buf: bytes) -> list[int]:
    out, n, shift = [], 0, 0
    for b in buf:
        n |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            out.append(n)
            n, shift = 0, 0
    return out


def test_fake_pmtiles_is_a_valid_v3_archive(tmp_path):
    """Read back by the byte offsets in the PMTiles v3 specification, not by
    fakes.py's own struct, so a layout mistake in the fake cannot hide."""
    path = fakes.fake_pmtiles(tmp_path / "flood-frequency.pmtiles", layer_id="flood-frequency",
                              render=RENDER, unit="% of observations",
                              source_sha256="ab" * 32, period="2015-01_2026-10")
    data = path.read_bytes()

    def u64(at: int) -> int:
        return int.from_bytes(data[at:at + 8], "little")

    assert data[:7] == b"PMTiles" and data[7] == 3
    root_off, root_len, meta_off, meta_len = u64(8), u64(16), u64(24), u64(32)
    tile_off, tile_len = u64(56), u64(64)
    assert root_off == 127
    assert (u64(72), u64(80), u64(88)) == (1, 1, 1)
    assert data[97] == 2, "internal compression gzip"
    assert data[98] == 1, "tile compression none"
    assert data[99] == 2, "tile type PNG"
    assert data[100] == data[101] == C.TILE_MIN_ZOOM

    # one entry: count, tile id delta, run length, length, offset + 1
    n, tile_id, run, length, offset = varints(gzip.decompress(data[root_off:root_off + root_len]))
    assert (n, run, length, offset) == (1, 1, tile_len, 1)
    assert tile_id == fakes.zxy_to_tileid(6, 29, 30), "the z6 tile over config.CENTER"
    assert data[tile_off:tile_off + tile_len].startswith(b"\x89PNG\r\n\x1a\n")
    assert tile_off + tile_len == len(data)

    meta = json.loads(gzip.decompress(data[meta_off:meta_off + meta_len]))
    assert meta["format"] == "png" and meta["tileSize"] == 256
    slmap = meta["slmap"]
    assert slmap["layer_id"] == "flood-frequency"
    assert slmap["render"] == RENDER
    assert slmap["unit"] == "% of observations"
    assert slmap["source_sha256"] == "ab" * 32
    assert slmap["period"] == "2015-01_2026-10"
    assert slmap["masking"]["nodata"] == C.EXPORT_NODATA


def test_fake_pmtiles_can_leave_metadata_uncompressed(tmp_path):
    path = fakes.fake_pmtiles(tmp_path / "x.pmtiles", layer_id="x", render=RENDER, unit="%",
                              source_sha256="0" * 64, period="p", internal_compression=1,
                              tile_type=1, slmap_extra={"gate": "cleared"})
    data = path.read_bytes()
    meta_off = int.from_bytes(data[24:32], "little")
    meta_len = int.from_bytes(data[32:40], "little")
    assert data[97] == 1 and data[99] == 1
    meta = json.loads(data[meta_off:meta_off + meta_len])
    assert meta["format"] == "pbf"
    assert meta["slmap"]["gate"] == "cleared"


@pytest.mark.parametrize(
    ("zxy", "tile_id"),
    [((0, 0, 0), 0), ((1, 0, 0), 1), ((1, 0, 1), 2), ((1, 1, 1), 3), ((1, 1, 0), 4),
     ((2, 0, 0), 5), ((12, 3423, 1763), 19078479)],
)
def test_tile_ids_follow_the_pmtiles_specification(zxy, tile_id):
    assert fakes.zxy_to_tileid(*zxy) == tile_id


# --- R2 ----------------------------------------------------------------------------


def test_fake_s3_head_of_a_missing_key_is_a_404():
    """r2.py tells "not published yet" from every other failure by this code.
    HEAD has no body, so S3 says '404', not 'NoSuchKey'; GET says the latter."""
    s3 = fakes.FakeS3()
    with pytest.raises(fakes.ClientError) as e:
        s3.head_object(Bucket="slmap-data", Key="flood-frequency.0123456789abcdef.pmtiles")
    assert e.value.response["Error"]["Code"] == "404"
    with pytest.raises(fakes.ClientError) as e:
        s3.get_object(Bucket="slmap-data", Key="absent")
    assert e.value.response["Error"]["Code"] == "NoSuchKey"


def test_fake_s3_keeps_what_upload_file_was_told(tmp_path):
    src = tmp_path / "a.pmtiles"
    src.write_bytes(b"0123456789")
    s3 = fakes.FakeS3(bucket="slmap-data")
    s3.upload_file(str(src), "slmap-data", "a.pmtiles", ExtraArgs={
        "ContentType": "application/vnd.pmtiles",
        "CacheControl": "public, max-age=31536000, immutable",
        "ContentDisposition": 'attachment; filename="a.pmtiles"',
        "Metadata": {"SHA256": "ab" * 32},
    })
    head = s3.head_object(Bucket="slmap-data", Key="a.pmtiles")
    assert head["ContentLength"] == 10
    assert head["CacheControl"] == "public, max-age=31536000, immutable"
    assert head["ContentDisposition"] == 'attachment; filename="a.pmtiles"'
    assert head["Metadata"] == {"sha256": "ab" * 32}, "S3 lower-cases metadata keys"
    assert s3.get_object(Bucket="slmap-data", Key="a.pmtiles")["Body"].read() == b"0123456789"
    assert s3.operations() == ["upload_file", "head_object", "get_object"]

    with pytest.raises(fakes.ClientError) as e:
        s3.head_object(Bucket="another-bucket", Key="a.pmtiles")
    assert e.value.response["Error"]["Code"] == "NoSuchBucket"


def test_fake_s3_refuses_upload_arguments_it_does_not_model(tmp_path):
    """A misspelt ExtraArgs key is a ValueError in boto3. A fake that ignored
    it would let a test pass for an upload that never set its CacheControl."""
    src = tmp_path / "a"
    src.write_bytes(b"x")
    with pytest.raises(ValueError, match="Cache-Control"):
        fakes.FakeS3().upload_file(str(src), "b", "a", ExtraArgs={"Cache-Control": "no-store"})
    with pytest.raises(TypeError, match="metadata values must be str"):
        fakes.FakeS3().put_object(Bucket="b", Key="a", Body=b"x", Metadata={"bytes": 1})


def test_fake_s3_lists_two_keys_a_page():
    """Prune lists a layer's versions. Paging two at a time means a prune that
    reads only the first page is caught by any test with three versions."""
    s3 = fakes.FakeS3()
    for k in ("flood-frequency.1.pmtiles", "flood-frequency.2.pmtiles",
              "flood-frequency.3.pmtiles", "flood-frequency.4.pmtiles",
              "flood-frequency.5.pmtiles", "manifest.json"):
        s3.seed(k, b"x")

    keys, token, pages = [], None, 0
    while True:
        page = s3.list_objects_v2(Bucket="b", Prefix="flood-frequency.",
                                  **({"ContinuationToken": token} if token else {}))
        pages += 1
        keys += [o["Key"] for o in page["Contents"]]
        token = page.get("NextContinuationToken")
        assert page["IsTruncated"] is bool(token)
        if not token:
            break
    assert pages == 3
    assert keys == [f"flood-frequency.{i}.pmtiles" for i in range(1, 6)]

    paged = s3.get_paginator("list_objects_v2").paginate(Bucket="b", Prefix="flood-frequency.")
    assert [o["Key"] for p in paged for o in p["Contents"]] == keys
    assert "Contents" not in s3.list_objects_v2(Bucket="b", Prefix="nothing/")


def test_fake_s3_orders_writes_in_time():
    s3 = fakes.FakeS3()
    s3.put_object(Bucket="b", Key="old", Body=b"1")
    s3.put_object(Bucket="b", Key="new", Body=b"2")
    assert s3.objects["old"].LastModified < s3.objects["new"].LastModified


def test_fake_s3_deletes_and_reports_missing_keys_as_deleted():
    s3 = fakes.FakeS3()
    s3.seed("a", b"1")
    s3.seed("b", b"2")
    out = s3.delete_objects(Bucket="x", Delete={"Objects": [{"Key": "a"}, {"Key": "zz"}]})
    assert out["Deleted"] == [{"Key": "a"}, {"Key": "zz"}]
    assert set(s3.objects) == {"b"}
    with pytest.raises(fakes.ClientError, match="1 to 1000"):
        s3.delete_objects(Bucket="x", Delete={"Objects": [{"Key": str(i)} for i in range(1001)]})


def test_fake_s3_injects_a_failed_put():
    s3 = fakes.FakeS3(fail_after_puts=1)
    s3.put_object(Bucket="b", Key="first", Body=b"1")
    with pytest.raises(fakes.ClientError) as e:
        s3.put_object(Bucket="b", Key="second", Body=b"2")
    assert e.value.response["Error"]["Code"] == "InternalError"
    assert set(s3.objects) == {"first"}


def test_fake_s3_injects_a_truncated_upload():
    """What a read-back after upload exists to catch."""
    s3 = fakes.FakeS3(corrupt_length_for="manifest.json")
    s3.put_object(Bucket="b", Key="manifest.json", Body=b"{}\n")
    s3.put_object(Bucket="b", Key="other", Body=b"{}\n")
    assert s3.head_object(Bucket="b", Key="manifest.json")["ContentLength"] == 2
    assert s3.head_object(Bucket="b", Key="other")["ContentLength"] == 3


# --- Cloud Storage -----------------------------------------------------------------


def test_fake_gcs_enforces_the_generation_on_download(tmp_path):
    """Staging pins each file to the generation it listed, so an export
    rewritten mid-download cannot hand over a mix of two exports."""
    bucket = fakes.FakeGCSBucket()
    listed = bucket.put("flood/x/x.tif", b"first export")
    dest = tmp_path / "x.tif"

    bucket.blob("flood/x/x.tif").download_to_filename(
        dest, if_generation_match=listed.generation, checksum="crc32c")
    assert dest.read_bytes() == b"first export"

    rewritten = bucket.put("flood/x/x.tif", b"second export")
    assert rewritten.generation > listed.generation
    dest.unlink()
    with pytest.raises(fakes.PreconditionFailed):
        bucket.blob("flood/x/x.tif").download_to_filename(
            dest, if_generation_match=listed.generation)
    assert not dest.exists()
    with pytest.raises(fakes.NotFound):
        bucket.blob("flood/x/absent.tif").download_to_filename(dest)
    assert bucket.downloaded == [("flood/x/x.tif", listed.generation)]
    with pytest.raises(ValueError, match="checksum"):
        bucket.blob("flood/x/x.tif").download_as_bytes(checksum="sha256")


def test_fake_gcs_enforces_the_generation_on_delete():
    """Delete after publish removes the export that was published, never a
    newer one Earth Engine wrote under the same name since."""
    bucket = fakes.FakeGCSBucket()
    old = bucket.put("flood/x/x.tif", b"1").generation
    new = bucket.put("flood/x/x.tif", b"2").generation

    with pytest.raises(fakes.PreconditionFailed):
        bucket.blob("flood/x/x.tif").delete(if_generation_match=old)
    assert bucket.get_blob("flood/x/x.tif") is not None

    bucket.blob("flood/x/x.tif").delete(if_generation_match=new)
    assert bucket.get_blob("flood/x/x.tif") is None
    assert bucket.deleted == [("flood/x/x.tif", new)]
    with pytest.raises(fakes.NotFound):
        bucket.blob("flood/x/x.tif").delete()


def test_fake_gcs_generation_zero_means_only_if_absent():
    """The done-marker is written with if_generation_match=0, so two runs
    that both think they finished cannot both write it."""
    bucket = fakes.FakeGCSBucket()
    marker = bucket.blob("state/flood-frequency/x.json")
    marker.upload_from_string('{"a": 1}', content_type="application/json",
                              if_generation_match=0)
    first = marker.generation
    with pytest.raises(fakes.PreconditionFailed):
        bucket.blob("state/flood-frequency/x.json").upload_from_string(
            "{}", if_generation_match=0)
    # A repackage rewrites the marker it read, by generation.
    bucket.blob("state/flood-frequency/x.json").upload_from_string(
        '{"a": 2}', if_generation_match=first)
    with pytest.raises(fakes.PreconditionFailed):
        bucket.blob("state/flood-frequency/x.json").upload_from_string(
            "{}", if_generation_match=first)
    with pytest.raises(fakes.PreconditionFailed):
        bucket.blob("state/absent.json").upload_from_string("{}", if_generation_match=first)
    assert bucket.blob("state/flood-frequency/x.json").download_as_bytes() == b'{"a": 2}'


def test_fake_gcs_lists_a_prefix_with_the_fields_staging_reads():
    bucket = fakes.FakeGCSBucket("slmap-staging")
    when = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
    bucket.put("flood/b/b-0000000000-0000004096.tif", b"123456789", time_created=when)
    bucket.put("flood/b/b-0000000000-0000000000.tif", b"", time_created=when)
    bucket.put("flood/c/c.tif", b"x")

    blobs = list(bucket.list_blobs(prefix="flood/b/"))
    assert [b.name for b in blobs] == ["flood/b/b-0000000000-0000000000.tif",
                                       "flood/b/b-0000000000-0000004096.tif"]
    b = blobs[1]
    assert (b.size, b.metageneration, b.time_created) == (9, 1, when)
    assert b.crc32c == "4waSgw==", "CRC-32C of '123456789', base64 big-endian, as GCS reports"

    handle = bucket.blob(b.name)
    assert handle.generation is None, "an unfetched handle knows nothing yet"
    handle.reload()
    assert handle.generation == b.generation


def test_pure_python_crc32c_is_crc32c(monkeypatch):
    monkeypatch.setitem(sys.modules, "google_crc32c", None)  # force the stdlib path
    assert fakes.crc32c(b"123456789") == 0xE3069283
    assert fakes.crc32c(b"") == 0


# --- Earth Engine -------------------------------------------------------------------


def test_fake_ops_have_the_shape_list_operations_returns():
    ops = fakes.fake_ops(
        "flood-frequency_2015-01_2026-10_0123456789",
        ("FAILED", datetime(2026, 11, 7, 4, 41), datetime(2026, 11, 7, 9), "quota exceeded"),
        ("SUCCEEDED", datetime(2026, 11, 6, 4, 41), datetime(2026, 11, 6, 9), None, 7200),
        ("PENDING", "2026-11-08T04:41:00Z", None, None),
        ("CANCELLED", datetime(2026, 11, 5), datetime(2026, 11, 5, 1), None),
    )
    failed, succeeded, pending, cancelled = ops
    assert len({op["name"] for op in ops}) == 4
    assert all(op["name"].startswith("projects/slmap-test/operations/") for op in ops)
    assert all(op["metadata"]["description"] == "flood-frequency_2015-01_2026-10_0123456789"
               for op in ops)

    assert failed["done"] is True and failed["error"]["message"] == "quota exceeded"
    assert failed["metadata"]["createTime"] == "2026-11-07T04:41:00.000000Z"
    assert failed["metadata"]["endTime"] == "2026-11-07T09:00:00.000000Z"
    assert succeeded["metadata"]["batchEecuUsageSeconds"] == 7200.0
    assert "error" not in succeeded and "response" in succeeded
    assert "done" not in pending and "endTime" not in pending["metadata"]
    assert pending["metadata"]["createTime"] == "2026-11-08T04:41:00Z"
    assert "batchEecuUsageSeconds" not in pending["metadata"]
    assert cancelled["error"]["message"] == "Cancelled."

    with pytest.raises(ValueError, match="COMPLETED"):
        fakes.fake_ops("x", ("COMPLETED", datetime(2026, 1, 1), None, None))
