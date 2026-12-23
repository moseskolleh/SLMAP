"""Read a PMTiles v3 archive's header and metadata, with the standard library
alone. ROADMAP 3.6.

publish.py opens every .pmtiles it is about to upload, to check that it is an
archive at all and that raster tiles were rendered under the legend the
manifest describes: the `slmap` block the tiler writes into the metadata. It
has to do that in a dry run, with no credentials, and in the light CI job,
which has neither the pmtiles package nor GDAL. So this reads only the two
fixed-layout parts of the format, with struct and gzip: the 127-byte header,
and the JSON metadata it points to. Directories and tiles are not read here;
the tiler's own read-back (pipeline/rastertiles.py) checks every tile, and
basemap/cut_basemap.py, which reads and writes directories, has its own code
for them.

The layout is the PMTiles v3 specification's,
https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md, and the field
names are the pmtiles package's, so geo/test_publish_cog.py can hold the two
readers to the same answer on an archive the package wrote.
"""
import gzip
import json
import struct
import zlib
from dataclasses import dataclass, fields
from pathlib import Path

MAGIC = b"PMTiles"

#: magic, version, eleven uint64 offsets and counts, six uint8 flags and
#: zooms, four int32 bounds, the centre zoom and two int32 centre coordinates.
#: Little-endian, 127 bytes.
HEADER = struct.Struct("<7sB11Q6B4iB2i")

#: tile_type codes, as the specification numbers them.
TILE_TYPES = {0: "unknown", 1: "MVT", 2: "PNG", 3: "JPEG", 4: "WebP", 5: "AVIF"}
TILE_PNG = 2
TILE_MVT = 1

#: compression codes, for internal_compression and tile_compression.
COMPRESSIONS = {0: "unknown", 1: "none", 2: "gzip", 3: "brotli", 4: "zstd"}
COMPRESSION_NONE = 1
COMPRESSION_GZIP = 2


class PMTilesError(ValueError):
    """The file is not a PMTiles v3 archive this module can read, or it is
    cut short. The message names the file and says what is wrong."""


@dataclass(frozen=True)
class Header:
    version: int
    root_offset: int
    root_length: int
    metadata_offset: int
    metadata_length: int
    leaf_directory_offset: int
    leaf_directory_length: int
    tile_data_offset: int
    tile_data_length: int
    addressed_tiles_count: int
    tile_entries_count: int
    tile_contents_count: int
    clustered: bool
    internal_compression: int
    tile_compression: int
    tile_type: int
    min_zoom: int
    max_zoom: int
    min_lon_e7: int
    min_lat_e7: int
    max_lon_e7: int
    max_lat_e7: int
    center_zoom: int
    center_lon_e7: int
    center_lat_e7: int

    @property
    def tile_type_name(self) -> str:
        return TILE_TYPES.get(self.tile_type, f"undefined ({self.tile_type})")


assert HEADER.size == 127 and len(fields(Header)) == len(HEADER.unpack(bytes(127))) - 1


def parse_header(raw: bytes, name: str) -> Header:
    """The header in an archive's first 127 bytes, refused unless it is PMTiles
    version 3. `name` is what the messages call the archive."""
    if len(raw) < HEADER.size:
        raise PMTilesError(
            f"{name} is {len(raw)} bytes, shorter than the {HEADER.size}-byte PMTiles header"
        )
    magic, version, *rest = HEADER.unpack(raw[: HEADER.size])
    if magic != MAGIC:
        raise PMTilesError(f"{name} is not a PMTiles archive: it starts {magic!r}")
    if version != 3:
        raise PMTilesError(
            f"{name} is PMTiles version {version}; only version 3 is read here, and "
            f"only version 3 is what the app's pmtiles library reads"
        )
    values = dict(zip((f.name for f in fields(Header)), [version, *rest], strict=True))
    values["clustered"] = values["clustered"] == 1
    return Header(**values)


def read_header(path: Path) -> Header:
    """The archive's header, refused unless it is PMTiles version 3 and every
    section it points to lies inside the file. A truncated archive is caught
    here, before upload, not as a broken map in a reader's browser."""
    path = Path(path)
    size = path.stat().st_size
    with path.open("rb") as f:
        h = parse_header(f.read(HEADER.size), path.name)
    for name, offset, length in (
        ("root directory", h.root_offset, h.root_length),
        ("metadata", h.metadata_offset, h.metadata_length),
        ("leaf directories", h.leaf_directory_offset, h.leaf_directory_length),
        ("tile data", h.tile_data_offset, h.tile_data_length),
    ):
        if offset + length > size:
            raise PMTilesError(
                f"{path.name}: its {name} runs to byte {offset + length}, but the file is "
                f"{size} bytes. It is truncated or its header is wrong."
            )
    return h


def read_metadata(path: Path, header: Header | None = None) -> dict:
    """The archive's JSON metadata, decompressed as its header says.

    Only uncompressed and gzip metadata are read: those are what the standard
    library can decompress, and gzip is what the tiler writes. Anything else
    is refused rather than guessed at.
    """
    path = Path(path)
    h = header or read_header(path)
    with path.open("rb") as f:
        f.seek(h.metadata_offset)
        raw = f.read(h.metadata_length)
    if h.internal_compression == COMPRESSION_GZIP:
        try:
            raw = gzip.decompress(raw)
        except (OSError, EOFError, zlib.error) as e:
            raise PMTilesError(f"{path.name}: its metadata is not valid gzip ({e})") from e
    elif h.internal_compression != COMPRESSION_NONE:
        name = COMPRESSIONS.get(h.internal_compression, f"code {h.internal_compression}")
        raise PMTilesError(
            f"{path.name}: its metadata is compressed with {name}; only none and gzip are "
            f"read here"
        )
    try:
        meta = json.loads(raw)
    except ValueError as e:
        raise PMTilesError(f"{path.name}: its metadata is not JSON ({e})") from e
    if not isinstance(meta, dict):
        raise PMTilesError(f"{path.name}: its metadata is a JSON {type(meta).__name__}, "
                           f"not an object")
    return meta
