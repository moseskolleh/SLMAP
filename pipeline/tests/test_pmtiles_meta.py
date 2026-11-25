"""pmtiles_meta.py reads what publish.py checks before an upload: a PMTiles
archive's header and its metadata. ROADMAP 3.6.

Light tier: the archives are fakes.fake_pmtiles, written by the byte layout
of the specification; geo/test_publish_cog.py holds this reader to the
pmtiles package's on an archive the package wrote.
"""
import math

import config as C
import fakes
import pmtiles_meta as PM
import pytest

RENDER = {"palette": "water", "stops": ["#f0f9ff", "#7dd3fc", "#0369a1"], "domain": [0, 100],
          "interpolation": "srgb"}


def archive(tmp_path, **kw):
    args = {"layer_id": "flood-frequency", "render": RENDER, "unit": "% of observations",
            "source_sha256": "ab" * 32, "period": "2015-01_2026-10"}
    return fakes.fake_pmtiles(tmp_path / "flood-frequency.pmtiles", **{**args, **kw})


def patched(path, at: int, value: bytes):
    data = bytearray(path.read_bytes())
    data[at:at + len(value)] = value
    path.write_bytes(bytes(data))
    return path


def test_reads_the_header_and_metadata_the_tiler_writes(tmp_path):
    path = archive(tmp_path)
    h = PM.read_header(path)
    assert h.version == 3
    assert h.tile_type == PM.TILE_PNG and h.tile_type_name == "PNG"
    assert h.internal_compression == PM.COMPRESSION_GZIP
    assert h.tile_compression == PM.COMPRESSION_NONE
    assert h.min_zoom == h.max_zoom == C.TILE_MIN_ZOOM
    assert h.root_offset == 127
    assert h.clustered is True
    west, south, east, north = C.BBOX
    # e7 bounds rounded outward, as the specification's readers expect
    assert (h.min_lon_e7, h.min_lat_e7) == (math.floor(west * 1e7), math.floor(south * 1e7))
    assert (h.max_lon_e7, h.max_lat_e7) == (math.ceil(east * 1e7), math.ceil(north * 1e7))

    meta = PM.read_metadata(path, h)
    assert meta["slmap"]["render"] == RENDER
    assert meta["slmap"]["layer_id"] == "flood-frequency"
    assert PM.read_metadata(path) == meta, "reading the header itself gives the same answer"


def test_reads_uncompressed_metadata_too(tmp_path):
    path = archive(tmp_path, internal_compression=1, slmap_extra={"gate": "cleared"})
    h = PM.read_header(path)
    assert h.internal_compression == PM.COMPRESSION_NONE
    assert PM.read_metadata(path, h)["slmap"]["gate"] == "cleared"


def test_refuses_a_file_that_is_not_pmtiles(tmp_path):
    """A zero-byte file is what the old tests published without complaint."""
    empty = tmp_path / "empty.pmtiles"
    empty.write_bytes(b"")
    with pytest.raises(PM.PMTilesError, match="0 bytes, shorter than the 127-byte"):
        PM.read_header(empty)

    with pytest.raises(PM.PMTilesError, match="not a PMTiles archive"):
        PM.read_header(patched(archive(tmp_path), 0, b"MBTiles"))


def test_refuses_pmtiles_version_2(tmp_path):
    """Version 2 has a different layout; reading it as 3 would return
    nonsense offsets rather than fail."""
    with pytest.raises(PM.PMTilesError, match="version 2"):
        PM.read_header(patched(archive(tmp_path), 7, bytes([2])))


def test_refuses_a_truncated_archive(tmp_path):
    """An archive cut short by a failed copy still has a whole header. The
    offsets in it are what show the loss."""
    path = archive(tmp_path)
    path.write_bytes(path.read_bytes()[:-10])
    with pytest.raises(PM.PMTilesError, match="tile data runs to byte .* truncated"):
        PM.read_header(path)


def test_refuses_metadata_it_cannot_decompress_or_parse(tmp_path):
    brotli = patched(archive(tmp_path), 97, bytes([3]))
    with pytest.raises(PM.PMTilesError, match="compressed with brotli"):
        PM.read_metadata(brotli)

    # gzip flag on, plain bytes underneath
    plain = patched(archive(tmp_path, internal_compression=1), 97, bytes([2]))
    with pytest.raises(PM.PMTilesError, match="not valid gzip"):
        PM.read_metadata(plain)


def test_refuses_metadata_that_is_not_a_json_object(tmp_path):
    path = archive(tmp_path, internal_compression=1)
    h = PM.read_header(path)
    n = h.metadata_length
    # Overwritten in place, so every offset in the header still holds.
    patched(path, h.metadata_offset, b"[]".ljust(n))
    with pytest.raises(PM.PMTilesError, match="a JSON list, not an object"):
        PM.read_metadata(path)
    patched(path, h.metadata_offset, b"{".ljust(n))
    with pytest.raises(PM.PMTilesError, match="not JSON"):
        PM.read_metadata(path)
