"""Cutting the background map out of a map of the world. ROADMAP 2.1.

The world here is a small one, five zooms deep, whose tiles say which tile they
are. It is written by code in this file and not by the cutter's own, so a
mistake about the format cannot agree with itself. geo/test_basemap_readers.py
does the same with the format's own library.
"""
import datetime as dt
import gzip
import http.client
import io
import json
import random
import struct
import urllib.error

import pmtiles_meta as pm
import pytest
from basemap import cut_basemap as cb

DEEP = 5
#: About where Sierra Leone is, in a world this coarse.
BOX = (-13.4, 6.85, -10.25, 10.05)
SEA = gzip.compress(b"sea", mtime=0)


def tile(z, x, y):
    """The west and south of this world are one empty sea."""
    if x < (1 << z) // 2 - 1 or y > (1 << z) // 2:
        return SEA
    return gzip.compress(f"{z}/{x}/{y}".encode(), mtime=0)


def hilbert(z):
    """Every tile of a zoom in the order of the curve: four copies of the one
    before, the first and the last of them turned over so that the ends meet."""
    if z == 0:
        return [(0, 0)]
    before, n = hilbert(z - 1), 1 << (z - 1)
    return [
        *((y, x) for x, y in before),
        *((x, y + n) for x, y in before),
        *((x + n, y + n) for x, y in before),
        *((n - 1 - y + n, n - 1 - x) for x, y in before),
    ]


def varint(n):
    out = b""
    while n > 127:
        out += bytes([n % 128 + 128])
        n //= 128
    return out + bytes([n])


def directory(rows):
    """rows of (first tile, run, length, offset), written the plain way."""
    ids = [r[0] for r in rows]
    steps = [b - a for a, b in zip([0, *ids], ids, strict=False)]
    numbers = [len(rows), *steps, *(r[1] for r in rows), *(r[2] for r in rows),
               *(r[3] + 1 for r in rows)]
    return gzip.compress(b"".join(map(varint, numbers)))


def world(*, layout="4.15.2", kind=1, without=(), spoil=None, zooms=DEEP):
    """A PMTiles file of the whole of this world, in leaves of 100 entries."""
    body, at, rows, n = b"", {}, [], 0
    for z in range(zooms + 1):
        for x, y in hilbert(z):
            t = b"not gzip" if (z, x, y) == spoil else tile(z, x, y)
            if t not in at:
                at[t] = len(body)
                body += t
            if (z, x, y) not in without:
                rows.append((n, 1, len(t), at[t]))
            n += 1
    leaves, pointers = b"", []
    for i in range(0, len(rows), 100):
        leaf = directory(rows[i : i + 100])
        pointers.append((rows[i][0], 0, len(leaf), len(leaves)))
        leaves += leaf
    root = directory(pointers)
    meta = gzip.compress(json.dumps({"version": layout, "vector_layers": []}).encode())
    # Room between the parts, as a file of the world has.
    parts, out = [root, meta, leaves, body], bytearray(127)
    offsets = []
    for part in parts:
        out += b"\0" * 11
        offsets += [len(out), len(part)]
        out += part
    out[:127] = struct.pack("<7sB11Q6B4iB2i", b"PMTiles", 3, *offsets, len(rows), len(rows),
                            len(at), 1, 2, 2, kind, 0, zooms,
                            -1800000000, -850000000, 1800000000, 850000000, 0, 0, 0)
    return bytes(out)


class Server:
    """Answers reads from a file, as Remote.read does, and remembers them."""

    def __init__(self, raw):
        self.raw, self.reads = raw, []

    def read(self, offset, length):
        self.reads.append((offset, length))
        return self.raw[offset : offset + length]


def small_cut(raw, **how):
    # The first read is as long as the file at most, as it would be on a server.
    return cb.cut(Server(raw).read, "world", BOX, how.pop("max_zoom", DEEP), **how)


def contents(raw):
    """Every tile in a file the cutter wrote, by number, read the plain way."""
    h = pm.parse_header(raw, "cut")
    out = {}

    def visit(offset, length):
        v = []
        n = shift = 0
        for byte in gzip.decompress(raw[offset : offset + length]):
            n += (byte % 128) << shift
            shift += 7
            if byte < 128:
                v.append(n)
                n = shift = 0
        count, v = v[0], v[1:]
        first = after = 0
        for i in range(count):
            first += v[i]
            run, size, start = v[count + i], v[2 * count + i], v[3 * count + i]
            start = after if start == 0 else start - 1
            after = start + size
            if run == 0:
                visit(h.leaf_directory_offset + start, size)
            for j in range(run):
                begin = h.tile_data_offset + start
                out[first + j] = raw[begin : begin + size]

    visit(h.root_offset, h.root_length)
    return out


# --- numbering ----------------------------------------------------------------


def test_tiles_are_numbered_along_the_curve():
    n = 0
    for z in range(DEEP + 1):
        for x, y in hilbert(z):
            assert cb.tile_id(z, x, y) == n, (z, x, y)
            n += 1


def test_a_number_the_specification_gives():
    assert cb.tile_id(12, 3423, 1763) == 19078479


def test_the_tiles_of_a_box_touch_it_and_no_others_do():
    # Freetown's harbour at zoom 10, and one step beyond on each side.
    assert list(cb.tiles_in((-13.25, 8.48, -13.24, 8.49), 10)) == [(474, 487)]
    assert set(cb.tiles_in((-13.36, 8.48, -13.24, 8.49), 10)) == {(473, 487), (474, 487)}
    # The edges of the world are in it.
    assert len(list(cb.tiles_in((-180, -85.06, 180, 85.06), 3))) == 64


# --- the index ----------------------------------------------------------------


def test_a_directory_reads_back_as_it_was_written():
    entries = [cb.Entry(0, 1, 300, 0), cb.Entry(1, 40, 20, 300), cb.Entry(41, 1, 5, 0),
               cb.Entry(500, 0, 7, 9000), cb.Entry(90_000_000_000, 1, 1, 140_000_000_000)]
    assert cb.read_directory(cb.write_directory(entries)) == entries


def test_a_directory_cut_short_is_refused():
    raw = gzip.compress(b"\x02\x00\x01\x01")
    with pytest.raises(cb.CutError, match="2 entries holds 3 numbers"):
        cb.read_directory(raw)
    with pytest.raises(cb.CutError, match="does not unpack"):
        cb.read_directory(b"nonsense")


@pytest.mark.parametrize("largest", [200, 200_000])
def test_the_root_fits_in_the_first_read_and_lists_the_wide_views_itself(largest):
    """However well or badly the entries pack."""
    dice = random.Random(largest)
    offset, entries = 0, []
    for t in range(60_000):
        length = dice.randint(1, largest)
        entries.append(cb.Entry(t, 1, length, offset))
        offset += length
    root, leaves = cb.write_index(entries)
    assert len(root) + pm.HEADER.size <= cb.FIRST_READ
    rows = cb.read_directory(root)
    listed = [r for r in rows if r.run]
    # Whole zooms, from the widest, and as many as there is room for.
    assert len(listed) in {cb.tile_id(z, 0, 0) for z in range(6, 9)}
    assert listed == entries[: len(listed)]
    rest = [e for r in rows if not r.run
            for e in cb.read_directory(leaves[r.offset : r.offset + r.length])]
    assert listed + rest == entries


def test_one_entry_more_than_the_root_has_room_for_makes_a_leaf():
    dice = random.Random(3)
    entries = [cb.Entry(t, 1, dice.randint(1, 200_000), t * 200_000) for t in range(20_000)]
    room = cb.FIRST_READ - pm.HEADER.size
    fits, too_many = 0, len(entries)
    while too_many - fits > 1:
        n = (fits + too_many) // 2
        if len(cb.write_directory(entries[:n])) <= room:
            fits = n
        else:
            too_many = n
    assert cb.write_index(entries[:fits])[1] == b""
    root, leaves = cb.write_index(entries[:too_many])
    assert leaves
    assert len(root) <= room


# --- cutting ------------------------------------------------------------------


@pytest.mark.parametrize("box", [
    BOX,
    (-120, -60, 60, 60),  # with bits of the one sea all over it, and gaps between
    (-180, -85.06, 180, 85.06),
])
def test_the_cut_holds_every_tile_that_touches_the_box_and_no_other(box):
    got = contents(cb.cut(Server(world()).read, "world", box, DEEP))
    want = {cb.tile_id(z, x, y): tile(z, x, y)
            for z in range(DEEP + 1) for x, y in cb.tiles_in(box, z)}
    assert got == want


def test_the_cut_says_what_it_is():
    raw = small_cut(world())
    h = pm.parse_header(raw, "cut")
    assert (h.min_zoom, h.max_zoom, h.tile_type) == (0, DEEP, pm.TILE_MVT)
    assert (h.min_lon_e7, h.max_lat_e7) == (-134000000, 100500000)
    assert h.tile_data_offset + h.tile_data_length == len(raw)
    assert h.addressed_tiles_count == sum(len(list(cb.tiles_in(BOX, z))) for z in range(DEEP + 1))
    metadata = raw[h.metadata_offset : h.metadata_offset + h.metadata_length]
    assert json.loads(gzip.decompress(metadata))["version"] == "4.15.2"


def test_the_sea_is_written_once():
    whole = (-179, -80, 179, 80)
    raw = cb.cut(Server(world()).read, "world", whole, 3)
    assert raw.count(SEA) == 1
    h = pm.parse_header(raw, "cut")
    assert h.tile_contents_count < h.tile_entries_count < h.addressed_tiles_count


def test_two_cuts_of_one_build_are_the_same_file():
    """So a deployment that changes nothing sends readers nothing new."""
    assert small_cut(world()) == small_cut(world())


def test_neighbouring_pieces_are_read_together_and_distant_ones_are_not():
    server = Server(bytes(10_000_000))
    got = cb.gather(server.read, [(0, 10), (50, 10), (50, 10), (5_000_000, 10)])
    assert sorted(server.reads) == [(0, 60), (5_000_000, 10)]
    assert {o: len(b) for o, b in got.items()} == {0: 10, 50: 10, 5_000_000: 10}


def test_one_read_is_never_very_long(monkeypatch):
    monkeypatch.setattr(cb, "LARGEST_READ", 100)
    server = Server(bytes(range(200)) * 5)
    got = cb.gather(server.read, [(o, 40) for o in range(0, 1000, 40)])
    assert max(length for _, length in server.reads) == 80
    assert all(server.raw[o : o + 40] == b for o, b in got.items())
    assert len(got) == 25


@pytest.mark.parametrize(("broken", "why"), [
    ({"without": {(5, 14, 15)}}, "of the .* tiles wanted"),
    ({"spoil": (4, 7, 7)}, "does not unpack"),
    ({"kind": 2}, "PNG tiles, not vector"),
    ({"zooms": 3}, "stops at zoom 3"),
    ({"layout": "5.0.0"}, "layout 5.0.0"),
])
def test_a_build_the_app_could_not_draw_is_refused(broken, why):
    with pytest.raises(cb.CutError, match=why):
        small_cut(world(**broken))


# --- the server ---------------------------------------------------------------


class Answer(io.BytesIO):
    def __init__(self, body, status=206, etag='"a"'):
        super().__init__(body)
        self.status, self.headers = status, {"ETag": etag}


@pytest.fixture
def web(monkeypatch):
    """Answers requests from a list, in order; the last one again and again."""
    asked, answers, waits = [], [], []

    def urlopen(request, timeout):
        asked.append(request)
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if callable(answer):
            answer = answer(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(cb.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(cb.time, "sleep", waits.append)
    return asked, answers, waits


def status(code):
    return lambda request: urllib.error.HTTPError(request.full_url, code, "", {}, io.BytesIO())


def test_a_read_asks_for_its_bytes_alone(web):
    asked, answers, _ = web
    answers.append(Answer(b"12345"))
    assert cb.Remote("https://x/y").read(100, 5) == b"12345"
    assert asked[0].headers["Range"] == "bytes=100-104"
    assert "Python" not in asked[0].headers["User-agent"]


@pytest.mark.parametrize("trouble", [
    ConnectionResetError(), status(503), status(429), http.client.IncompleteRead(b""),
    Answer(b"123"), Answer(b"12345", status=200),
])
def test_a_read_that_fails_is_tried_again(web, trouble):
    _, answers, waits = web
    answers += [trouble, Answer(b"12345")]
    assert cb.Remote("https://x/y").read(0, 5) == b"12345"
    assert waits == [cb.WAITS[0]]


def test_a_read_that_keeps_failing_is_given_up(web):
    asked, answers, _ = web
    answers.append(ConnectionResetError())
    with pytest.raises(ConnectionResetError):
        cb.Remote("https://x/y").read(0, 5)
    assert len(asked) == 1 + len(cb.WAITS)


def test_two_versions_of_a_file_are_not_mixed(web):
    _, answers, _ = web
    remote = cb.Remote("https://x/y")
    answers.append(Answer(b"1"))
    remote.read(0, 1)
    answers[:] = [lambda request: Answer(b"2", etag='"b"')]
    with pytest.raises(cb.CutError, match="changed while"):
        remote.read(1, 1)


def test_the_newest_build_that_is_there_is_used(web):
    asked, answers, waits = web
    answers += [status(404), status(404), Answer(bytes(127))]
    remote, day = cb.newest_build(dt.date(2027, 1, 1))
    assert day == dt.date(2026, 12, 30)
    assert remote.url == "https://build.protomaps.com/20261230.pmtiles"
    assert len(asked) == 3
    assert waits == []  # a missing build is not waited for


def test_no_build_at_all_is_said(web):
    asked, answers, _ = web
    answers.append(status(404))
    with pytest.raises(cb.CutError, match="8 days of builds.*404"):
        cb.newest_build(dt.date(2027, 1, 1))
    assert len(asked) == cb.DAYS_KEPT


# --- the command --------------------------------------------------------------


@pytest.fixture
def sizes(monkeypatch):
    """The whole command, on a world this small."""
    monkeypatch.setattr(cb, "MAX_ZOOM", DEEP)
    cut = cb.cut
    monkeypatch.setattr(
        cb, "cut", lambda read, name, bbox=BOX, max_zoom=DEEP: cut(read, name, bbox, max_zoom)
    )


def serving(raw):
    """A server that has this file, whole or in part."""
    def answer(request):
        wanted = request.headers.get("Range")
        if not wanted:
            return Answer(raw, status=200)
        first, last = map(int, wanted.removeprefix("bytes=").split("-"))
        # Beyond the end there is nothing; a file of the world has no such end.
        part = raw[first : last + 1]
        return Answer(part + bytes(last + 1 - first - len(part)))
    return answer


def test_the_command_writes_the_newest_build(web, sizes, tmp_path, capsys):
    web[1].append(serving(world()))
    out = tmp_path / "public" / "map.pmtiles"
    assert cb.main(["--out", str(out)]) == 0
    assert pm.read_header(out).max_zoom == DEEP
    assert "cut from the build of" in capsys.readouterr().out
    assert [p.name for p in out.parent.iterdir()] == ["map.pmtiles"]


def test_without_a_build_the_copy_is_used(web, sizes, tmp_path, capsys):
    good = small_cut(world())
    web[1].append(lambda r: status(404)(r) if "protomaps" in r.full_url else serving(good)(r))
    out = tmp_path / "map.pmtiles"
    assert cb.main(["--out", str(out), "--or-copy", "https://site.example/map.pmtiles"]) == 0
    assert out.read_bytes() == good
    assert "copied from https://site.example/map.pmtiles" in capsys.readouterr().out


def test_a_build_that_breaks_the_code_does_not_cost_the_copy(web, sizes, tmp_path, monkeypatch):
    good = small_cut(world())
    web[1].append(serving(good))
    monkeypatch.setattr(cb, "newest_build", lambda today: 1 / 0)
    out = tmp_path / "map.pmtiles"
    assert cb.main(["--out", str(out), "--or-copy", "https://site.example/map.pmtiles"]) == 0
    assert out.read_bytes() == good


@pytest.mark.parametrize("copy", [
    b"<!doctype html><title>404</title>" + bytes(200),  # a page, not a map
    b"",
    "cut short",
    "somewhere else",
])
def test_a_copy_that_is_no_map_of_the_country_is_not_used(web, sizes, tmp_path, capsys, copy):
    if copy == "cut short":
        copy = small_cut(world())[:-10]
    elif copy == "somewhere else":
        copy = cb.cut(Server(world()).read, "world", (10, 10, 12, 12), DEEP)
    web[1].append(lambda r: status(404)(r) if "protomaps" in r.full_url else serving(copy)(r))
    out = tmp_path / "map.pmtiles"
    out.write_bytes(b"the one from last time")
    assert cb.main(["--out", str(out), "--or-copy", "https://site.example/map.pmtiles"]) == 1
    assert "no copy to use" in capsys.readouterr().err
    assert out.read_bytes() == b"the one from last time"
