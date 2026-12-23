"""The background map's cutter against the PMTiles format's own library, in both
directions. ROADMAP 2.1.

basemap/cut_basemap.py reads and writes the format with code of its own. Here
the pmtiles package writes the map of the world that is cut, and then reads the
piece: if either side had a detail of the format wrong, they would not meet.
"""
import gzip
import hashlib

import pmtiles_meta as pm
from basemap import cut_basemap as cb
from pmtiles.reader import MemorySource, Reader, all_tiles
from pmtiles.tile import Compression, TileType, tileid_to_zxy
from pmtiles.writer import Writer

DEEP = 7


def tile(z, x, y):
    """A third of this world is one empty sea. The rest is of every length, so
    that the directories are too long for one and leaves are needed."""
    here = hashlib.sha256(f"{z}/{x}/{y}".encode()).digest() * 8
    return gzip.compress(b"sea" if x % 3 == 0 else here[: 9 + here[0]], mtime=0)


def test_the_package_reads_every_tile_of_what_was_cut_from_a_world_it_wrote(tmp_path):
    path = tmp_path / "world.pmtiles"
    with path.open("wb") as f:
        w = Writer(f)
        for n in range(cb.tile_id(DEEP + 1, 0, 0)):
            w.write_tile(n, tile(*tileid_to_zxy(n)))
        w.finalize(
            {
                "tile_type": TileType.MVT,
                "tile_compression": Compression.GZIP,
                "min_lon_e7": -1800000000, "min_lat_e7": -850000000,
                "max_lon_e7": 1800000000, "max_lat_e7": 850000000,
                "center_zoom": 0, "center_lon_e7": 0, "center_lat_e7": 0,
            },
            {"version": "4.15.2"},
        )
    assert pm.read_header(path).leaf_directory_length > 0  # or this tests half of it

    def read(offset, length):
        with path.open("rb") as f:
            f.seek(offset)
            return f.read(length)

    box = (-60.0, -30.0, 40.0, 50.0)
    source = MemorySource(cb.cut(read, "world", box, DEEP))

    wanted = {(z, x, y) for z in range(DEEP + 1) for x, y in cb.tiles_in(box, z)}
    assert dict(all_tiles(source)) == {at: tile(*at) for at in wanted}

    reader = Reader(source)
    assert reader.metadata() == {"version": "4.15.2"}
    assert reader.header()["max_zoom"] == DEEP
    for z, x, y in ((0, 0, 0), (DEEP, 70, 60), (DEEP, 69, 60)):
        assert reader.get(z, x, y) == tile(z, x, y)
    assert reader.get(DEEP, 0, 0) is None


def test_the_package_numbers_tiles_the_same_way():
    for n in (0, 1, 4, 5, 20, 21, 1000, 19078479, 1_234_567_890):
        assert cb.tile_id(*tileid_to_zxy(n)) == n
