#!/usr/bin/env python3
"""Cut the background map out of a map of the world. ROADMAP 2.1.

Stdlib only, so this runs before you install anything.

    python3 pipeline/basemap/cut_basemap.py
    python3 pipeline/basemap/cut_basemap.py --out apps/web/public/sierra-leone-basemap.pmtiles

Protomaps draws all of OpenStreetMap into one PMTiles file every day, about
140 GB, puts it at build.protomaps.com for anyone to cut a piece from, and keeps
it for about a week. PMTiles is made to be read in pieces: this reads the
file's index, works out which bytes are Sierra Leone, and asks for those alone.
That is about 100 MB in some 90 requests, and takes seconds.

Every tile that touches config.BBOX is copied, byte for byte. Nothing is redrawn
and nothing is left out, so what the map shows is what OpenStreetMap holds. The
licence stays OpenStreetMap's too, the ODbL: the credit on the map is a condition
of it.

Why not a demo server
---------------------
The map used to read demo-bucket.protomaps.com, a file of the whole world put
there for trying things out. One day the file was gone, and every reader had a
grey rectangle for a map. A copy of our own cannot be taken away. For the same
reason --or-copy names the copy the site serves now: when no build can be read,
that one is carried over, and the map is a little older rather than missing.

Why zoom 15
-----------
It doubles the size of the file against zoom 14, and at 14 the small houses on
the shore of Kroo Bay are not there. Those are the ones this project is about.

Why not the official tool
-------------------------
`pmtiles extract --bbox` does the same, and the two were compared tile by tile
when this was written. That is a Go program. Every deployment would have to
compile it, which takes longer than the rest of the build together, or trust a
binary; a contributor would need it installed. This needs Python.
"""
import argparse
import bisect
import datetime as dt
import gzip
import http.client
import json
import math
import os
import sys
import time
import traceback
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config as C  # noqa: E402
import pmtiles_meta as pm  # noqa: E402

BUILDS = "https://build.protomaps.com/{day:%Y%m%d}.pmtiles"
#: A build appears around 10:00 UTC and is kept for about a week.
DAYS_KEPT = 8
MAX_ZOOM = 15
#: The layout of the tiles that the app's style is written for. In another one
#: the roads could be under another name, and the map would lose them silently.
LAYOUT = "4"

#: The server turns away Python's own name for itself.
CLIENT = "pmtiles-cut/1.0"
TIMEOUT = 60
#: Seconds before the second try of a read, and before the third.
WAITS = (2, 8)
READERS = 8

#: The format keeps the header and the root directory within the first 16 KiB,
#: so that one read gets both. Files written here have to keep to it.
FIRST_READ = 16384
#: Entries to a leaf directory, about 9 KB of them.
LEAF = 4096
#: Two pieces this close together are asked for as one. What lies between them
#: is thrown away: a request costs more than 64 KiB does.
GAP = 64 * 1024
#: The most one request asks for, so that a lost one costs little to repeat.
LARGEST_READ = 16 * 1024 * 1024

#: read(offset, length) -> bytes
Read = Callable[[int, int], bytes]


class CutError(RuntimeError):
    """The map cannot be cut, or the result is not one the app could read."""


def unpack(raw: bytes, what: str) -> bytes:
    try:
        return gzip.decompress(raw)
    except (OSError, EOFError, zlib.error) as e:
        raise CutError(f"{what} does not unpack: {e}") from e


# --- reading a file on a server, a piece at a time ---------------------------


class Remote:
    """A file on a web server, read by HTTP range."""

    def __init__(self, url: str):
        self.url = url
        self.version: str | None = None

    def read(self, offset: int, length: int) -> bytes:
        for wait in (*WAITS, None):
            try:
                return self._read(offset, length)
            except (OSError, http.client.HTTPException, CutError) as e:
                # A build that is not there will not appear while we wait.
                gone = isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429
                if gone or wait is None:
                    raise
                time.sleep(wait)
        raise AssertionError("unreachable")

    def _read(self, offset: int, length: int) -> bytes:
        request = urllib.request.Request(
            self.url,
            headers={
                "Range": f"bytes={offset}-{offset + length - 1}",
                "User-Agent": CLIENT,
            },
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT) as r:
            if r.status != 206:
                raise CutError(f"{self.url} answered {r.status} to a request for part of it")
            version = r.headers.get("ETag")
            if self.version is None:
                self.version = version
            elif version != self.version:
                raise CutError(f"{self.url} changed while it was being read")
            data = r.read()
        if len(data) != length:
            raise CutError(f"{self.url} sent {len(data)} bytes of {length} at {offset}")
        return data


# --- the index of a PMTiles file ---------------------------------------------
# https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md


class Entry(NamedTuple):
    """One line of a directory: where a tile's bytes are, for `run` tiles from
    `tile` on. With a run of 0 it is where another directory is, for the tiles
    from `tile` on."""

    tile: int
    run: int
    length: int
    offset: int


def _varints(raw: bytes) -> list[int]:
    out, n, shift = [], 0, 0
    for byte in raw:
        n |= (byte & 0x7F) << shift
        if byte & 0x80:
            shift += 7
        else:
            out.append(n)
            n = shift = 0
    return out


def _varint(n: int) -> bytes:
    out = bytearray()
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out)


def read_directory(raw: bytes) -> list[Entry]:
    count, *v = _varints(unpack(raw, "a directory"))
    if len(v) != 4 * count:
        raise CutError(f"a directory of {count} entries holds {len(v)} numbers")
    entries: list[Entry] = []
    tile = end = 0
    for step, run, length, offset in zip(
        v[:count], v[count : 2 * count], v[2 * count : 3 * count], v[3 * count :], strict=True
    ):
        tile += step
        # 0 is "straight after the one before", anything else is offset + 1.
        start = end if offset == 0 and entries else offset - 1
        entries.append(Entry(tile, run, length, start))
        end = start + length
    return entries


def write_directory(entries: list[Entry]) -> bytes:
    steps, offsets = [], []
    tile = 0
    end = None
    for e in entries:
        steps.append(e.tile - tile)
        offsets.append(0 if e.offset == end else e.offset + 1)
        tile, end = e.tile, e.offset + e.length
    numbers = [len(entries), *steps]
    numbers += [e.run for e in entries]
    numbers += [e.length for e in entries]
    numbers += offsets
    return gzip.compress(b"".join(map(_varint, numbers)), mtime=0)


def write_index(entries: list[Entry]) -> tuple[bytes, bytes]:
    """The root directory and the leaves it points to.

    Every reader begins with the root. So it lists the tiles of the smaller
    zooms itself, as many whole zooms as there is room for, and the first look
    at the country needs no leaf: one trip to the server fewer, which on a slow
    connection is a good part of the wait. The rest are in leaves.
    """
    room = FIRST_READ - pm.HEADER.size
    size = LEAF
    while True:
        for z in reversed(range(MAX_ZOOM + 2)):
            listed = bisect.bisect_left(entries, tile_id(z, 0, 0), key=lambda e: e.tile)
            pointers, leaves = [], bytearray()
            for i in range(listed, len(entries), size):
                leaf = write_directory(entries[i : i + size])
                pointers.append(Entry(entries[i].tile, 0, len(leaf), len(leaves)))
                leaves += leaf
            root = write_directory([*entries[:listed], *pointers])
            if len(root) <= room:
                return root, bytes(leaves)
        size *= 2


# --- which tiles -------------------------------------------------------------


def tile_id(z: int, x: int, y: int) -> int:
    """A tile's number: every smaller zoom's tiles first, then its place along
    the Hilbert curve that visits this zoom's."""
    n = ((1 << 2 * z) - 1) // 3
    for bit in reversed(range(z)):
        s = 1 << bit
        right, down = x & s, y & s
        n += ((3 * right) ^ down) << bit
        x, y = x & (s - 1), y & (s - 1)
        if not down:
            if right:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
    return n


def tiles_in(bbox: tuple[float, float, float, float], z: int) -> Iterable[tuple[int, int]]:
    """The x and y of every tile of zoom z that touches the box."""
    west, south, east, north = bbox
    side = 1 << z

    def column(lon: float) -> int:
        return min(side - 1, int((lon + 180) / 360 * side))

    def row(lat: float) -> int:
        phi = math.radians(lat)
        return min(side - 1, int((1 - math.asinh(math.tan(phi)) / math.pi) / 2 * side))

    for x in range(column(west), column(east) + 1):
        for y in range(row(north), row(south) + 1):
            yield x, y


# --- cutting -----------------------------------------------------------------


def find(read: Read, header: pm.Header, root: bytes, wanted: list[int]) -> list[Entry]:
    """Where the bytes of each wanted tile are, in the order asked for, which
    has to be ascending. A tile the file does not have is left out."""
    base = header.leaf_directory_offset
    found: list[Entry] = []
    level = [(read_directory(root), wanted)]
    while level:
        below: dict[Entry, list[int]] = {}
        for entries, tiles in level:
            starts = [e.tile for e in entries]
            for t in tiles:
                i = bisect.bisect_right(starts, t) - 1
                if i < 0:
                    continue
                e = entries[i]
                if e.run == 0:
                    below.setdefault(e, []).append(t)
                elif t < e.tile + e.run:
                    found.append(Entry(t, 1, e.length, e.offset))
        pointers = list(below)
        raw = gather(read, [(base + e.offset, e.length) for e in pointers])
        level = [
            (read_directory(raw[base + e.offset]), tiles) for e, tiles in below.items()
        ]
    return sorted(found)


def gather(read: Read, pieces: Iterable[tuple[int, int]]) -> dict[int, bytes]:
    """The bytes at each (offset, length), by offset. Neighbours are read
    together, and several reads go on at once."""
    spans: list[list[tuple[int, int]]] = []
    for offset, length in sorted(set(pieces)):
        if spans:
            first, (last, last_length) = spans[-1][0][0], spans[-1][-1]
            near = offset - (last + last_length) <= GAP
            if near and offset + length - first <= LARGEST_READ:
                spans[-1].append((offset, length))
                continue
        spans.append([(offset, length)])

    def one(span: list[tuple[int, int]]) -> dict[int, bytes]:
        start = span[0][0]
        raw = read(start, span[-1][0] + span[-1][1] - start)
        return {o: raw[o - start : o - start + n] for o, n in span}

    out: dict[int, bytes] = {}
    with ThreadPoolExecutor(READERS) as pool:
        for part in pool.map(one, spans):
            out.update(part)
    return out


def cut(read: Read, name: str, bbox=C.BBOX, max_zoom: int = MAX_ZOOM) -> bytes:
    """A PMTiles file of the tiles of `name` that touch the box."""
    first = read(0, FIRST_READ)
    source = pm.parse_header(first, name)
    if source.tile_type != pm.TILE_MVT:
        raise CutError(f"{name} holds {source.tile_type_name} tiles, not vector ones")
    if {source.internal_compression, source.tile_compression} != {pm.COMPRESSION_GZIP}:
        raise CutError(f"{name} is not compressed with gzip")
    if source.max_zoom < max_zoom:
        raise CutError(f"{name} stops at zoom {source.max_zoom}; the map needs {max_zoom}")
    metadata = read(source.metadata_offset, source.metadata_length)
    layout = str(json.loads(unpack(metadata, f"the metadata of {name}")).get("version"))
    if layout.split(".")[0] != LAYOUT:
        raise CutError(f"{name} is in layout {layout}; the app's style reads layout {LAYOUT}")

    wanted = sorted(tile_id(z, x, y) for z in range(max_zoom + 1) for x, y in tiles_in(bbox, z))
    root = first[source.root_offset : source.root_offset + source.root_length]
    found = find(read, source, root, wanted)
    if len(found) != len(wanted):
        # The world is covered, sea included, so a gap is a broken build.
        raise CutError(f"{name} has {len(found)} of the {len(wanted)} tiles wanted")
    data = source.tile_data_offset
    tiles = gather(read, [(data + e.offset, e.length) for e in found])

    # The same bytes are written once however many tiles they are (the open
    # sea is one tile, thousands of times over), and in the order of the
    # tiles, so that what is next to each other on the map is in the file.
    body = bytearray()
    placed: dict[int, int] = {}
    entries: list[Entry] = []
    for t, _, length, offset in found:
        if offset not in placed:
            tile = tiles[data + offset]
            unpack(tile, f"tile {t} of {name}")
            placed[offset] = len(body)
            body += tile
        at = placed[offset]
        last = entries[-1] if entries else None
        if last and last.offset == at and last.tile + last.run == t:
            entries[-1] = last._replace(run=last.run + 1)
        else:
            entries.append(Entry(t, 1, length, at))

    root, leaves = write_index(entries)
    root_at = pm.HEADER.size
    metadata_at = root_at + len(root)
    leaves_at = metadata_at + len(metadata)
    body_at = leaves_at + len(leaves)
    west, south, east, north = (round(v * 1e7) for v in bbox)
    header = pm.HEADER.pack(
        pm.MAGIC, 3,
        root_at, len(root), metadata_at, len(metadata), leaves_at, len(leaves), body_at, len(body),
        len(found), len(entries), len(placed),
        1, pm.COMPRESSION_GZIP, pm.COMPRESSION_GZIP, pm.TILE_MVT, 0, max_zoom,
        west, south, east, north,
        7, round(C.CENTER[0] * 1e7), round(C.CENTER[1] * 1e7),
    )
    return b"".join((header, root, metadata, leaves, body))


# --- where it comes from, and where it goes ----------------------------------


def newest_build(today: dt.date) -> tuple[Remote, dt.date]:
    """The latest build that is there."""
    trouble = "no build"
    for back in range(DAYS_KEPT):
        day = today - dt.timedelta(days=back)
        remote = Remote(BUILDS.format(day=day))
        try:
            remote.read(0, pm.HEADER.size)
        except urllib.error.HTTPError as e:
            trouble = f"{remote.url} answered {e.code}"
        else:
            return remote, day
    raise CutError(f"nothing to cut from in {DAYS_KEPT} days of builds: {trouble}")


def copy(url: str) -> bytes:
    """The map somebody has already cut, if it is one that will do."""
    request = urllib.request.Request(url, headers={"User-Agent": CLIENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as r:
        raw = r.read()
    check(raw, url)
    return raw


def check(raw: bytes, name: str) -> pm.Header:
    """That the app could draw Sierra Leone from this."""
    h = pm.parse_header(raw, name)
    if h.tile_data_offset + h.tile_data_length != len(raw):
        raise CutError(f"{name} is {len(raw)} bytes and says it is "
                       f"{h.tile_data_offset + h.tile_data_length}")
    west, south, east, north = (round(v * 1e7) for v in C.BBOX)
    covers = (h.min_lon_e7 <= west and h.min_lat_e7 <= south
              and h.max_lon_e7 >= east and h.max_lat_e7 >= north)
    if h.tile_type != pm.TILE_MVT or h.max_zoom < MAX_ZOOM or not covers:
        raise CutError(f"{name} is not a map of all of Sierra Leone to zoom {MAX_ZOOM}")
    return h


def write(raw: bytes, path: Path) -> None:
    """All of it or none of it: a half-written map would be found and used."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(raw)
    os.replace(part, path)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Cut the background map out of a map of the world.")
    p.add_argument("--out", type=Path, default=C.OUT / "sierra-leone-basemap.pmtiles",
                   help="where to write it (default: %(default)s, for publish.py)")
    p.add_argument("--build", type=lambda s: dt.datetime.strptime(s, "%Y%m%d").date(),
                   metavar="YYYYMMDD", help="cut from this day's build, not the newest")
    p.add_argument("--or-copy", metavar="URL",
                   help="when no build can be read, take the map that is at this address")
    args = p.parse_args(argv)

    started = time.monotonic()
    try:
        if args.build:
            remote, day = Remote(BUILDS.format(day=args.build)), args.build
        else:
            remote, day = newest_build(dt.datetime.now(dt.UTC).date())
        raw = cut(remote.read, remote.url)
        source = f"cut from the build of {day:%d %B %Y}"
    except Exception as e:
        # Everything, not only what is expected: whatever is wrong with the
        # build, the copy is still good, and a site without a map is worse.
        traceback.print_exc()
        print(f"no build could be cut: {e}", file=sys.stderr)
        if not args.or_copy:
            return 1
        try:
            raw = copy(args.or_copy)
        except (OSError, http.client.HTTPException, CutError, pm.PMTilesError) as again:
            print(f"and there is no copy to use instead: {again}", file=sys.stderr)
            return 1
        source = f"copied from {args.or_copy}"

    h = check(raw, args.out.name)
    write(raw, args.out)
    print(f"{args.out}: {h.addressed_tiles_count:,} tiles to zoom {h.max_zoom}, "
          f"{len(raw) / 1e6:.0f} MB, {source} in {time.monotonic() - started:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
