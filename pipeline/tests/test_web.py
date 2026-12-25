"""Fetching a file when the other side stumbles.

What comes through web.py is drawn on the map. A file that stopped half way,
or one that is not the file that was meant, would be drawn as if it were right.

urllib and http.client run for real here, down to the socket, because what they
make of a reply that stops half way is what web.py has to deal with. Only the
socket is ours. No test waits: `waits` holds what the waiting would have been.
"""
import hashlib
import http.client
import io
import urllib.error

import pytest
import web

URL = "https://salone.test/layers/tiles.bin"
BODY = b"a whole file, every byte of it"


def reply(body: bytes = BODY, status: str = "200 OK", *, size: int | None = None) -> bytes:
    """An answer that says it has `size` bytes, or as many as it does have."""
    size = len(body) if size is None else size
    return f"HTTP/1.1 {status}\r\nContent-Length: {size}\r\n\r\n".encode() + body


SHORT = reply(BODY[:9], size=len(BODY))
#: The same without a size at the top: this kind of reply marks its own end.
CHUNKED = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n" % len(BODY)
ALL_CHUNKS = CHUNKED + BODY + b"\r\n0\r\n\r\n"

#: What may well be better a few seconds later.
TROUBLE = {
    "503": reply(b"", "503 Service Unavailable"),
    "429": reply(b"", "429 Too Many Requests"),
    "refused": ConnectionRefusedError("refused"),
    "dropped before the answer": b"",
    "dropped half way": SHORT,
    "dropped within a chunk": CHUNKED + BODY[:9],
}


class Wire:
    """The far end. It gives one reply to each connection, in order."""

    def __init__(self):
        self.replies: list[bytes | Exception] = []
        self.asked: list[str] = []

    def connect(self, connection):
        assert self.replies, "asked once more than there was a reason to"
        self.now = self.replies.pop(0)
        if isinstance(self.now, Exception):
            self.asked.append("")
            raise self.now
        connection.sock = self

    # What http.client wants of a socket.

    def sendall(self, request: bytes):
        self.asked.append(request.split(b" ")[1].decode())

    def makefile(self, *_args):
        return io.BytesIO(self.now)

    def close(self):
        pass


@pytest.fixture
def wire(monkeypatch):
    w = Wire()
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", lambda c: w.connect(c))
    return w


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    waited = []
    monkeypatch.setattr(web.time, "sleep", waited.append)
    return waited


def trouble(kinds=TROUBLE):
    return pytest.mark.parametrize("trouble", [TROUBLE[k] for k in kinds], ids=list(kinds))


# --- asking again, or not --------------------------------------------------------


def test_a_file_comes_as_it_was_sent(wire, waits):
    wire.replies = [reply()]
    assert web.get(URL) == BODY
    assert wire.asked == ["/layers/tiles.bin"]
    assert waits == []


def test_a_file_that_is_not_there_is_reported_at_once(wire, waits):
    wire.replies = [reply(b"not found", "404 Not Found"), reply()]
    with pytest.raises(urllib.error.HTTPError) as e:
        web.get(URL)
    assert e.value.code == 404
    assert len(wire.asked) == 1
    assert waits == []


@trouble()
def test_trouble_that_passes_is_waited_out(wire, waits, trouble):
    wire.replies = [trouble, trouble, reply()]
    assert web.get(URL) == BODY
    assert waits == list(web.WAITS[:2])


@trouble()
def test_trouble_that_stays_is_raised(wire, waits, trouble):
    """Never half a file, and never an empty one, in place of the error."""
    wire.replies = [trouble] * (len(web.WAITS) + 1)
    with pytest.raises((OSError, http.client.HTTPException)):
        web.get(URL)
    assert wire.replies == []
    assert waits == list(web.WAITS)


def test_a_reply_that_does_not_give_its_size_can_still_be_whole(wire):
    wire.replies = [ALL_CHUNKS]
    assert web.get(URL) == BODY


# --- onto the disk ---------------------------------------------------------------


def test_a_download_lands_under_its_name_and_no_other(wire, tmp_path):
    wire.replies = [reply()]
    path = tmp_path / "work" / "tiles.bin"
    assert web.download(URL, path, hashlib.sha256(BODY).hexdigest()) == path
    assert path.read_bytes() == BODY
    assert list(path.parent.iterdir()) == [path]


@trouble()
def test_a_second_try_starts_the_file_again(wire, tmp_path, trouble):
    wire.replies = [trouble, reply(b"short")]
    assert web.download(URL, tmp_path / "tiles.bin").read_bytes() == b"short"
    assert [p.name for p in tmp_path.iterdir()] == ["tiles.bin"]


@trouble()
def test_a_download_that_fails_leaves_nothing(wire, tmp_path, trouble):
    wire.replies = [trouble] * (len(web.WAITS) + 1)
    with pytest.raises((OSError, http.client.HTTPException)):
        web.download(URL, tmp_path / "tiles.bin")
    assert list(tmp_path.iterdir()) == []


def test_a_download_that_is_not_there_leaves_nothing(wire, tmp_path):
    wire.replies = [reply(b"not found", "404 Not Found")]
    with pytest.raises(urllib.error.HTTPError):
        web.download(URL, tmp_path / "tiles.bin")
    assert list(tmp_path.iterdir()) == []


def test_another_file_than_the_one_asked_for_is_not_kept(wire, tmp_path):
    """It came whole, and it is not the one."""
    meant = hashlib.sha256(b"the file that was meant").hexdigest()
    wire.replies = [reply()]
    with pytest.raises(OSError, match=meant):
        web.download(URL, tmp_path / "tiles.bin", meant)
    assert list(tmp_path.iterdir()) == []


def test_a_file_that_is_there_is_not_asked_for_again(wire, tmp_path):
    path = tmp_path / "tiles.bin"
    path.write_bytes(BODY)
    assert web.download(URL, path) == path
    assert path.read_bytes() == BODY
    assert wire.asked == []


# --- a caller that waits longer, and one that asks what went wrong --------------------------------


@trouble()
def test_who_has_time_can_wait_longer(wire, waits, tmp_path, trouble):
    longer = (*web.WAITS, 300, 600)
    wire.replies = [*[trouble] * 5, reply()] * 2
    assert web.get(URL, longer) == BODY
    assert waits == list(longer)
    assert web.download(URL, tmp_path / "tiles.bin", waits=longer).read_bytes() == BODY
    assert waits == list(longer) * 2


def test_a_wrong_file_can_be_told_from_trouble(wire, tmp_path):
    """To try the first again is of no use."""
    wire.replies = [reply()]
    with pytest.raises(web.WrongFile):
        web.download(URL, tmp_path / "tiles.bin", "0" * 64)
    wire.replies = [SHORT] * (len(web.WAITS) + 1)
    with pytest.raises(OSError) as e:
        web.download(URL, tmp_path / "tiles.bin", "0" * 64)
    assert not isinstance(e.value, web.WrongFile)
