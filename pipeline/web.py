"""Fetch files over HTTPS, trying again when the other side stumbles.

Standard library only. When the other side says no (404, 403 and the like) that
is reported at once: it will not change its mind while we wait. Anything else
gets three more tries, or as many as the caller has `waits` for. Whatever goes
wrong in the end is an OSError.

`Remote` is a file on a server that can be read here and there, which is what
zipfile needs to take a few members out of a large archive without the rest.
"""
from __future__ import annotations

import hashlib
import http.client
import io
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

CLIENT = "slmap-pipeline/1.0"
TIMEOUT = 120
#: Seconds before the second try, and before each one after it.
WAITS = (2, 8, 20)


class WrongFile(OSError):
    """It came whole, and is not the one that was asked for."""


def _tries(url: str, take, headers: dict[str, str] | None = None, waits: tuple | None = None):
    for wait in (*(WAITS if waits is None else waits), None):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": CLIENT, **(headers or {})})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
                got = take(answer)
                size = answer.headers.get("Content-Length")
                if size is not None and int(size) != got[1]:
                    raise OSError(f"{url} stopped after {got[1]} of {size} bytes")
                return got[0]
        except (OSError, http.client.HTTPException) as e:
            gone = isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429
            if gone or wait is None:
                if isinstance(e, OSError):
                    raise
                raise OSError(f"{url}: {type(e).__name__}: {e}") from e
            time.sleep(wait)
    raise AssertionError("unreachable")


def get(url: str, waits: tuple | None = None) -> bytes:
    def take(answer):
        body = answer.read()
        return body, len(body)

    return _tries(url, take, waits=waits)


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url: str, path: Path, sha256: str | None = None,
             waits: tuple | None = None) -> Path:
    """Put `url` at `path`, unless it is there already. The file appears whole
    or not at all, and only if it has the digest that was asked for. One that is
    there and has another digest is from another time, and is replaced."""
    if path.exists() and sha256 in (None, digest(path)):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")

    def take(answer):
        with part.open("wb") as out:
            shutil.copyfileobj(answer, out, 1 << 20)
        return None, part.stat().st_size

    try:
        _tries(url, take, waits=waits)
        if sha256 is not None:
            got = digest(part)
            if got != sha256:
                raise WrongFile(f"{url} has sha256 {got}, not {sha256}")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return path


class Remote(io.RawIOBase):
    """A file on a server, read by range request. Put an io.BufferedReader
    around it: every read here is a request."""

    def __init__(self, url: str):
        self.url = url
        self.at = 0
        self.etag: str | None = None
        self.size = 0
        self.size = self._range(0, 0)[1]

    def _range(self, start: int, end: int) -> tuple[bytes, int]:
        """Bytes `start` to `end`, both counted, and the size of the file."""

        def take(answer):
            if answer.status != 206:
                raise OSError(f"{self.url} does not answer range requests: {answer.status}")
            etag = answer.headers.get("ETag")
            if self.size and etag != self.etag:
                raise OSError(f"{self.url} changed while it was being read")
            self.etag = etag
            body = answer.read()
            return (body, int(answer.headers["Content-Range"].rsplit("/", 1)[1])), len(body)

        return _tries(self.url, take, {"Range": f"bytes={start}-{end}"})

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.at

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self.at = {io.SEEK_SET: 0, io.SEEK_CUR: self.at, io.SEEK_END: self.size}[whence] + offset
        return self.at

    def readinto(self, buffer) -> int:
        end = min(self.at + len(buffer), self.size)
        if end <= self.at:
            return 0
        body, _ = self._range(self.at, end - 1)
        buffer[:len(body)] = body
        self.at += len(body)
        return len(body)
