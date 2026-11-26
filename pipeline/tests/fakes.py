"""Offline stand-ins for the services the flood pipeline talks to. ROADMAP 0.9,
3.2, 3.6.

The unattended path is Earth Engine -> a Cloud Storage bucket -> this runner ->
R2. None of those services can be reached from a test (conftest.py unplugs the
network), so every test that exercises that path talks to one of these
instead:

  FakeS3          the boto3 S3 client publish.py and r2.py drive against R2
  FakeGCSBucket   the google-cloud-storage bucket Earth Engine exports land in
  fake_pmtiles    a minimal, valid PMTiles v3 archive carrying the `slmap`
                  metadata block the tiler writes
  fake_ops        ee.data.listOperations() results for one export
  FakeGitHub      the REST calls pipeline/ops/ makes: alert issues, workflow
                  state and runs, and an empty commit

Stdlib only, so both test tiers can use it: the light CI job has no boto3,
google libraries or GDAL. Where the real exception classes are importable they
are the ones raised, so code under test that catches them by type behaves as
it will in production; otherwise local classes of the same name and shape
stand in.

Each fake does what the real service does on the paths the pipeline uses, and
refuses loudly - TypeError, ValueError - on anything it does not model, so a
test can never pass because a fake quietly ignored an argument.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import math
import re
import struct
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import config as C

try:
    from botocore.exceptions import ClientError
except ImportError:  # the light tier

    class ClientError(Exception):
        """botocore's shape: `.response['Error']['Code']` is how a caller tells
        a missing key from every other failure."""

        def __init__(self, error_response: dict, operation_name: str):
            self.response = error_response
            self.operation_name = operation_name
            err = error_response.get("Error", {})
            super().__init__(
                f"An error occurred ({err.get('Code')}) when calling the "
                f"{operation_name} operation: {err.get('Message')}"
            )


try:
    from google.api_core.exceptions import NotFound, PreconditionFailed
except ImportError:  # the light tier

    class NotFound(Exception):
        code = 404

    class PreconditionFailed(Exception):
        code = 412


def _client_error(code: str, message: str, operation: str, status: int) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": message},
         "ResponseMetadata": {"HTTPStatusCode": status}},
        operation,
    )


def _as_bytes(data: bytes | str | Path | io.IOBase) -> bytes:
    if isinstance(data, bytes):
        return data
    if isinstance(data, str):
        return data.encode("utf-8")
    if isinstance(data, Path):
        return data.read_bytes()
    if hasattr(data, "read"):
        return data.read()
    raise TypeError(f"cannot store a {type(data).__name__}")


# --- R2 (S3 API) -------------------------------------------------------------


@dataclass
class S3Object:
    body: bytes
    ContentType: str = "application/octet-stream"
    CacheControl: str | None = None
    ContentDisposition: str | None = None
    Metadata: dict[str, str] = field(default_factory=dict)
    LastModified: datetime = datetime(2026, 1, 1, tzinfo=UTC)

    @property
    def ETag(self) -> str:
        return f'"{hashlib.md5(self.body, usedforsecurity=False).hexdigest()}"'


class FakeS3:
    """An in-memory boto3 S3 client for one R2 bucket.

    `objects` is the bucket, key -> S3Object. `calls` records every client
    call, in order, as (operation, kwargs).

    Failure injection, for proving a publish stops before the manifest moves:
      fail_after_puts=N     put number N+1 (upload_file or put_object) raises
      corrupt_length_for=K  key K is stored one byte short, as a truncated
                            upload would be, so the read-back sees it
    """

    #: list_objects_v2 returns at most this many keys a page, whatever MaxKeys
    #: says, so every listing test also exercises the continuation path.
    PAGE_SIZE = 2

    #: The upload_file ExtraArgs this fake stores. boto3 rejects unknown keys
    #: with ValueError; so does this, and for valid ones it does not model.
    UPLOAD_ARGS = frozenset({"ContentType", "CacheControl", "ContentDisposition", "Metadata"})

    _TOKEN = "fake-continuation:"

    def __init__(
        self,
        *,
        bucket: str | None = None,
        fail_after_puts: int | None = None,
        corrupt_length_for: str | None = None,
    ):
        self.bucket = bucket
        self.fail_after_puts = fail_after_puts
        self.corrupt_length_for = corrupt_length_for
        self.objects: dict[str, S3Object] = {}
        self.calls: list[tuple[str, dict]] = []
        self.puts = 0
        self._clock = datetime(2026, 1, 1, tzinfo=UTC)

    # -- test-side helpers, not part of the client API ------------------------

    def seed(self, key: str, body: bytes = b"", *, last_modified: datetime | None = None,
             **fields) -> S3Object:
        """Put an object in the bucket without recording a call, as if an
        earlier run had published it."""
        if "Metadata" in fields:
            fields["Metadata"] = {k.lower(): v for k, v in fields["Metadata"].items()}
        obj = S3Object(body=body, LastModified=last_modified or self._tick(), **fields)
        self.objects[key] = obj
        return obj

    def operations(self) -> list[str]:
        return [op for op, _kw in self.calls]

    # -- the client API ---------------------------------------------------------

    def upload_file(self, Filename, Bucket, Key, ExtraArgs=None, Callback=None, Config=None):
        self._record("upload_file", Filename=str(Filename), Bucket=Bucket, Key=Key,
                     ExtraArgs=ExtraArgs)
        extra = dict(ExtraArgs or {})
        unknown = set(extra) - self.UPLOAD_ARGS
        if unknown:
            raise ValueError(
                f"FakeS3.upload_file does not model ExtraArgs {sorted(unknown)}; "
                f"model them here if boto3 accepts them"
            )
        self._put("PutObject", Key, Path(Filename).read_bytes(), extra)

    def put_object(self, *, Bucket, Key, Body=b"", ContentType=None, CacheControl=None,
                   ContentDisposition=None, Metadata=None):
        self._record("put_object", Bucket=Bucket, Key=Key, ContentType=ContentType,
                     CacheControl=CacheControl, ContentDisposition=ContentDisposition,
                     Metadata=Metadata)
        fields = {"ContentType": ContentType, "CacheControl": CacheControl,
                  "ContentDisposition": ContentDisposition, "Metadata": Metadata}
        obj = self._put("PutObject", Key, _as_bytes(Body),
                        {k: v for k, v in fields.items() if v is not None})
        return {"ETag": obj.ETag}

    def head_object(self, *, Bucket, Key):
        self._record("head_object", Bucket=Bucket, Key=Key)
        obj = self.objects.get(Key)
        if obj is None:
            # HEAD has no body, so S3 cannot say NoSuchKey: the code is the
            # bare status. r2.py has to accept both spellings.
            raise _client_error("404", "Not Found", "HeadObject", 404)
        return self._describe(obj)

    def get_object(self, *, Bucket, Key):
        self._record("get_object", Bucket=Bucket, Key=Key)
        obj = self.objects.get(Key)
        if obj is None:
            raise _client_error("NoSuchKey", "The specified key does not exist.",
                                "GetObject", 404)
        return {**self._describe(obj), "Body": io.BytesIO(obj.body)}

    def delete_objects(self, *, Bucket, Delete):
        keys = [o["Key"] for o in Delete["Objects"]]
        self._record("delete_objects", Bucket=Bucket, Keys=keys)
        if not 1 <= len(keys) <= 1000:
            raise _client_error("MalformedXML", "DeleteObjects takes 1 to 1000 keys",
                                "DeleteObjects", 400)
        for k in keys:
            # S3 reports a missing key as deleted, not as an error.
            self.objects.pop(k, None)
        # Quiet mode reports only failures, and there are none here.
        return {} if Delete.get("Quiet") else {"Deleted": [{"Key": k} for k in keys]}

    def list_objects_v2(self, *, Bucket, Prefix="", ContinuationToken=None, MaxKeys=1000):
        self._record("list_objects_v2", Bucket=Bucket, Prefix=Prefix,
                     ContinuationToken=ContinuationToken, MaxKeys=MaxKeys)
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        if ContinuationToken is not None:
            if not ContinuationToken.startswith(self._TOKEN):
                raise _client_error("InvalidArgument", "The continuation token provided "
                                    "is incorrect", "ListObjectsV2", 400)
            after = ContinuationToken.removeprefix(self._TOKEN)
            keys = [k for k in keys if k > after]
        page, rest = keys[: min(MaxKeys, self.PAGE_SIZE)], keys[min(MaxKeys, self.PAGE_SIZE):]
        out: dict = {"Prefix": Prefix, "MaxKeys": MaxKeys, "KeyCount": len(page),
                     "IsTruncated": bool(rest)}
        if page:  # S3 leaves Contents out of an empty page altogether
            out["Contents"] = [
                {"Key": k, "Size": len(self.objects[k].body),
                 "LastModified": self.objects[k].LastModified, "ETag": self.objects[k].ETag}
                for k in page
            ]
        if ContinuationToken is not None:
            out["ContinuationToken"] = ContinuationToken
        if rest:
            out["NextContinuationToken"] = self._TOKEN + page[-1]
        return out

    def get_paginator(self, operation_name: str):
        if operation_name != "list_objects_v2":
            raise NotImplementedError(f"FakeS3 has no paginator for {operation_name}")
        return _ListPaginator(self)

    # -- internals -------------------------------------------------------------

    def _record(self, op: str, **kwargs):
        self.calls.append((op, kwargs))
        bucket = kwargs.get("Bucket")
        if self.bucket is not None and bucket != self.bucket:
            raise _client_error("NoSuchBucket", f"no bucket {bucket!r}", op, 404)

    def _tick(self) -> datetime:
        # A clock that only moves forward, one second a write, so ordering by
        # LastModified is deterministic.
        self._clock += timedelta(seconds=1)
        return self._clock

    def _put(self, op: str, key: str, body: bytes, fields: dict) -> S3Object:
        if self.fail_after_puts is not None and self.puts >= self.fail_after_puts:
            raise _client_error("InternalError",
                                f"injected failure after {self.puts} put(s)", op, 500)
        self.puts += 1
        meta = fields.get("Metadata") or {}
        if not all(isinstance(v, str) for v in meta.values()):
            raise TypeError(f"S3 metadata values must be str, got {meta!r}")
        if key == self.corrupt_length_for:
            body = body[:-1] if body else b"\0"
        obj = S3Object(
            body=body,
            LastModified=self._tick(),
            # S3 and R2 both return user metadata keys in lower case.
            Metadata={k.lower(): v for k, v in meta.items()},
            **{k: v for k, v in fields.items() if k != "Metadata"},
        )
        self.objects[key] = obj
        return obj

    @staticmethod
    def _describe(obj: S3Object) -> dict:
        out = {"ContentLength": len(obj.body), "ContentType": obj.ContentType,
               "Metadata": dict(obj.Metadata), "LastModified": obj.LastModified,
               "ETag": obj.ETag}
        for k in ("CacheControl", "ContentDisposition"):
            if getattr(obj, k) is not None:
                out[k] = getattr(obj, k)
        return out


class _ListPaginator:
    def __init__(self, s3: FakeS3):
        self._s3 = s3

    def paginate(self, **kwargs):
        token = None
        while True:
            page = self._s3.list_objects_v2(**kwargs, **(
                {"ContinuationToken": token} if token else {}))
            yield page
            token = page.get("NextContinuationToken")
            if not token:
                return


# --- Cloud Storage -------------------------------------------------------------

_CRC32C_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0x82F63B78 if _c & 1 else _c >> 1
    _CRC32C_TABLE.append(_c)


def crc32c(data: bytes) -> int:
    """CRC-32C (Castagnoli), the checksum Cloud Storage keeps for every object.
    The C implementation when google-crc32c is installed, which the geo tier's
    multi-megabyte fixtures need; a pure-Python one otherwise."""
    try:
        import google_crc32c
    except ImportError:
        c = 0xFFFFFFFF
        for b in data:
            c = _CRC32C_TABLE[(c ^ b) & 0xFF] ^ (c >> 8)
        return c ^ 0xFFFFFFFF
    return google_crc32c.value(data)


@dataclass
class _Stored:
    data: bytes
    generation: int
    time_created: datetime
    metadata: dict[str, str] | None
    content_type: str | None
    metageneration: int = 1
    _crc32c: str | None = None

    @property
    def crc32c(self) -> str:
        # As the JSON API reports it: base64 of the big-endian checksum.
        if self._crc32c is None:
            self._crc32c = base64.b64encode(struct.pack(">I", crc32c(self.data))).decode()
        return self._crc32c


class FakeGCSBucket:
    """An in-memory google.cloud.storage Bucket: the staging bucket Earth
    Engine exports to, and where the done-markers live.

    Generations behave as Cloud Storage's do: every write of a name gets a new,
    larger one, and an `if_generation_match` precondition that does not hold
    raises PreconditionFailed (412) instead of acting. 0 means "only if the
    object does not exist". That is the whole of the protection against
    collecting one export while Earth Engine rewrites it, and against two runs
    writing one marker, so the fake enforces it exactly.

    `deleted` and `downloaded` record (name, generation) for every delete and
    download that happened.
    """

    def __init__(self, name: str = "slmap-staging"):
        self.name = name
        self._objects: dict[str, _Stored] = {}
        # Real generations are microsecond timestamps; only the order matters.
        self._generation = 1_767_225_600_000_000
        self.deleted: list[tuple[str, int]] = []
        self.downloaded: list[tuple[str, int]] = []

    # -- test-side helper, not part of the client API ---------------------------

    def put(self, name: str, data: bytes | str | Path, *, time_created: datetime | None = None,
            metadata: dict[str, str] | None = None, content_type: str | None = None) -> FakeBlob:
        """Write an object the way Earth Engine (or an earlier run) would have,
        and return it as a listing would."""
        self._write(name, _as_bytes(data), time_created=time_created, metadata=metadata,
                    content_type=content_type)
        return FakeBlob(self, name, self._objects[name])

    # -- the client API -----------------------------------------------------------

    def blob(self, name: str) -> FakeBlob:
        """A handle that has not been fetched: generation, size and the rest are
        None until reload(), as in google-cloud-storage."""
        return FakeBlob(self, name)

    def get_blob(self, name: str) -> FakeBlob | None:
        stored = self._objects.get(name)
        return None if stored is None else FakeBlob(self, name, stored)

    def list_blobs(self, prefix: str | None = None):
        return iter([FakeBlob(self, n, s) for n, s in sorted(self._objects.items())
                     if n.startswith(prefix or "")])

    # -- internals -------------------------------------------------------------

    def _write(self, name, data, *, time_created=None, metadata=None, content_type=None):
        self._generation += 1
        self._objects[name] = _Stored(
            data=data,
            generation=self._generation,
            time_created=time_created or datetime.now(UTC),
            metadata=metadata,
            content_type=content_type,
        )

    def _get(self, name: str, if_generation_match: int | None) -> _Stored:
        stored = self._objects.get(name)
        if stored is None:
            raise NotFound(f"404 No such object: {self.name}/{name}")
        if if_generation_match is not None and stored.generation != if_generation_match:
            raise PreconditionFailed(
                f"412 {self.name}/{name} is at generation {stored.generation}, "
                f"not {if_generation_match}: conditionNotMet"
            )
        return stored


_CHECKSUMS = (None, "auto", "md5", "crc32c")


class FakeBlob:
    def __init__(self, bucket: FakeGCSBucket, name: str, stored: _Stored | None = None):
        self.bucket = bucket
        self.name = name
        self._load(stored)

    def _load(self, stored: _Stored | None):
        self.generation = stored.generation if stored else None
        self.metageneration = stored.metageneration if stored else None
        self.size = len(stored.data) if stored else None
        self.time_created = stored.time_created if stored else None
        self.metadata = dict(stored.metadata) if stored and stored.metadata else None
        self.content_type = stored.content_type if stored else None
        self._stored = stored

    @property
    def crc32c(self) -> str | None:
        return self._stored.crc32c if self._stored else None

    def reload(self):
        self._load(self.bucket._get(self.name, None))

    def exists(self) -> bool:
        return self.name in self.bucket._objects

    def download_to_filename(self, filename, *, if_generation_match: int | None = None,
                             checksum: str | None = "auto"):
        data = self._read(if_generation_match, checksum)
        Path(filename).write_bytes(data)

    def download_as_bytes(self, *, if_generation_match: int | None = None,
                          checksum: str | None = "auto") -> bytes:
        return self._read(if_generation_match, checksum)

    def delete(self, *, if_generation_match: int | None = None):
        stored = self.bucket._get(self.name, if_generation_match)
        del self.bucket._objects[self.name]
        self.bucket.deleted.append((self.name, stored.generation))

    def upload_from_string(self, data: bytes | str, content_type: str = "text/plain", *,
                           if_generation_match: int | None = None):
        current = self.bucket._objects.get(self.name)
        if if_generation_match is not None:
            have = current.generation if current else 0
            if have != if_generation_match:
                raise PreconditionFailed(
                    f"412 {self.bucket.name}/{self.name} is at generation {have}, "
                    f"not {if_generation_match}: conditionNotMet"
                )
        self.bucket._write(self.name, _as_bytes(data), content_type=content_type,
                           metadata=self.metadata)
        self._load(self.bucket._objects[self.name])

    def _read(self, if_generation_match, checksum) -> bytes:
        if checksum not in _CHECKSUMS:
            raise ValueError(f"checksum must be one of {_CHECKSUMS}, got {checksum!r}")
        stored = self.bucket._get(self.name, if_generation_match)
        self.bucket.downloaded.append((self.name, stored.generation))
        return stored.data


# --- PMTiles ---------------------------------------------------------------------

#: PMTiles v3 header byte layout: magic, version, eleven uint64 offsets and
#: counts, six uint8 flags and zooms, four int32 bounds, center zoom and two
#: int32 center coordinates. 127 bytes, little-endian.
PMTILES_HEADER = struct.Struct("<7sB11Q6B4iB2i")
assert PMTILES_HEADER.size == 127

#: tile_type codes, as the spec numbers them, and the TileJSON format names.
TILE_FORMATS = {1: "pbf", 2: "png", 3: "jpg", 4: "webp", 5: "avif"}
GZIP, NONE = 2, 1


def zxy_to_tileid(z: int, x: int, y: int) -> int:
    """The PMTiles tile id: tiles of all lower zooms first, then the position
    along the zoom's Hilbert curve. The pmtiles package's algorithm, so the
    light tier can address a tile without it; the geo tier checks they agree."""
    acc = ((1 << (2 * z)) - 1) // 3
    for a in range(z - 1, -1, -1):
        s = 1 << a
        rx, ry = s & x, s & y
        acc += ((3 * rx) ^ ry) << a
        if ry == 0:
            if rx != 0:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
    return acc


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte, n = n & 0x7F, n >> 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def png_rgba(width: int, height: int, rgba: tuple[int, int, int, int] = (0, 0, 0, 0)) -> bytes:
    """A valid one-colour RGBA PNG, built with zlib alone: no Pillow."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    rows = (b"\0" + bytes(rgba) * width) * height  # filter byte 0 on every row
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9))
            + chunk(b"IEND", b""))


def _tile_of(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return x, y


def fake_pmtiles(
    path: Path,
    *,
    layer_id: str,
    render: dict,
    unit: str,
    source_sha256: str,
    period: str,
    tile_type: int = 2,
    internal_compression: int = GZIP,
    slmap_extra: dict | None = None,
) -> Path:
    """Write a minimal valid PMTiles v3 archive: the 127-byte header, a
    one-entry root directory, JSON metadata and one transparent 256 px tile at
    the map's lowest zoom over config.CENTER.

    The metadata's `slmap` block has the shape the tiler writes (plan step 7),
    so publish.py's artefact checks can be tested without GDAL. `render`,
    `unit`, `layer_id`, `source_sha256` and `period` are the fields those
    checks compare; the rest are fixed placeholders, which `slmap_extra`
    overrides.

    internal_compression applies to the directory and the metadata alike:
    2 (gzip, what the tiler writes) or 1 (none).
    """
    if internal_compression not in (GZIP, NONE):
        raise ValueError("internal_compression must be 1 (none) or 2 (gzip)")
    if tile_type not in TILE_FORMATS:
        raise ValueError(f"tile_type must be one of {sorted(TILE_FORMATS)}")

    def pack(raw: bytes) -> bytes:
        return gzip.compress(raw, mtime=0) if internal_compression == GZIP else raw

    z = C.TILE_MIN_ZOOM
    x, y = _tile_of(*C.CENTER, z)
    tile = png_rgba(256, 256) if tile_type == 2 else b"fake tile, not a PNG"

    slmap = {
        "layer_id": layer_id,
        "period": period,
        "params_hash": hashlib.sha256(b"fake params").hexdigest()[:10],
        "source_sha256": source_sha256,
        "packager": hashlib.sha256(b"fake packager").hexdigest()[:12],
        "gate": "held: fake tiles written by pipeline/tests/fakes.py",
        "ee_operation": "projects/slmap-test/operations/FAKE",
        "git_sha": "0" * 40,
        "render": render,
        "unit": unit,
        "scale": 100.0,
        "band": "frequency",
        "masking": {
            "nodata": C.EXPORT_NODATA,
            "min_valid_observations": C.MIN_VALID_OBSERVATIONS,
            "overview_min_valid_fraction": C.OVERVIEW_MIN_VALID_FRACTION,
        },
        "resampling": {
            "maxzoom": "nearest",
            "overviews": "area-weighted mean of valid source pixels",
        },
        **(slmap_extra or {}),
    }
    metadata = pack(json.dumps({
        "name": layer_id,
        "attribution": "Contains modified Copernicus Sentinel data; unvalidated - see methods",
        "type": "overlay",
        "format": TILE_FORMATS[tile_type],
        "tileSize": 256,
        "slmap": slmap,
    }).encode())

    # One entry: tile id, run length 1, its length, offset 0 written as 0 + 1.
    directory = pack(_varint(1) + _varint(zxy_to_tileid(z, x, y)) + _varint(1)
                     + _varint(len(tile)) + _varint(1))

    root_offset = PMTILES_HEADER.size
    metadata_offset = root_offset + len(directory)
    leaf_offset = metadata_offset + len(metadata)
    tile_offset = leaf_offset  # no leaf directories

    def e7(v: float, rounding) -> int:
        return int(rounding(v * 1e7))

    west, south, east, north = C.BBOX
    header = PMTILES_HEADER.pack(
        b"PMTiles", 3,
        root_offset, len(directory),
        metadata_offset, len(metadata),
        leaf_offset, 0,
        tile_offset, len(tile),
        1, 1, 1,  # addressed tiles, tile entries, tile contents
        1,  # clustered
        internal_compression,
        NONE,  # tile compression: PNG is compressed already
        tile_type,
        z, z,  # min and max zoom
        e7(west, math.floor), e7(south, math.floor), e7(east, math.ceil), e7(north, math.ceil),
        z, e7(C.CENTER[0], round), e7(C.CENTER[1], round),
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        for part in (header, directory, metadata, tile):
            f.write(part)
    return path


# --- Earth Engine --------------------------------------------------------------

#: Operation states, as listOperations reports them (not the legacy task names).
EE_STATES = ("PENDING", "RUNNING", "CANCELLING", "SUCCEEDED", "CANCELLED", "FAILED")
_DONE = {"SUCCEEDED", "CANCELLED", "FAILED"}


def _rfc3339(t: datetime | str | None) -> str | None:
    if t is None or isinstance(t, str):
        return t
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def fake_ops(description: str, *ops: tuple, project: str = "slmap-test") -> list[dict]:
    """ee.data.listOperations() entries for one export description.

    Each op is (state, create_time, end_time, error_message), optionally with a
    fifth element, batchEecuUsageSeconds. Times are datetimes (naive means
    UTC) or RFC 3339 strings; end_time and error_message may be None. Pass them
    newest first; they are returned in the order given. To model a project's
    whole listing, concatenate the results for several descriptions.

    The shape is the Cloud API Operation that earthengine-api 1.7 returns,
    which the geo tier checks against earthengine-api's own parser.
    """
    out = []
    for i, (state, create, end, error, *rest) in enumerate(ops):
        if state not in EE_STATES:
            raise ValueError(f"{state!r} is not an Earth Engine operation state")
        op_id = base64.b32encode(
            hashlib.sha256(f"{project}/{description}/{i}".encode()).digest()
        ).decode()[:24]
        meta: dict = {
            "@type": "type.googleapis.com/google.earthengine.v1alpha.OperationMetadata",
            "state": state,
            "description": description,
            "type": "EXPORT_IMAGE",
            "priority": 100,
            "createTime": _rfc3339(create),
            "updateTime": _rfc3339(end or create),
        }
        if state != "PENDING":
            meta["startTime"] = _rfc3339(create)
            meta["attempt"] = 1
            meta["batchEecuUsageSeconds"] = float(rest[0]) if rest else 1800.0
        if end is not None:
            meta["endTime"] = _rfc3339(end)
        op: dict = {"name": f"projects/{project}/operations/{op_id}", "metadata": meta}
        if state in _DONE:
            op["done"] = True
        if error is not None:
            op["error"] = {"code": 2, "message": error}
        elif state == "CANCELLED":
            op["error"] = {"code": 1, "message": "Cancelled."}
        elif state == "SUCCEEDED":
            op["response"] = {"@type": "type.googleapis.com/google.protobuf.Empty"}
        out.append(op)
    return out



# --- GitHub's REST API ---------------------------------------------------------------


class FakeGitHub:
    """The slice of GitHub's REST API that pipeline/ops/ calls, as an
    alert.GitHub transport: alert issues with their label and comments, a
    workflow's state and runs, and the git data calls of an empty commit.

    Statuses are GitHub's: 201 for a created label, issue, comment or commit,
    422 for a label that exists, an assignee who cannot be assigned, or a ref
    update a protection rule or a non-fast-forward refuses, 204 for an
    enable, 401 for a wrong token. A route it does not model raises
    AssertionError, so a mistyped path can never pass as a 404.

    `fail` is a queue consumed one per request before anything else: an int
    is answered as that status, an exception is raised as the network would,
    and None lets that request through.
    `calls` records (method, path, query, body) for every request.
    """

    API = "https://api.github.com"

    def __init__(self, repo: str = "owner/slmap", token: str = "ghs_test", *,
                 now: datetime | None = None, assignable=("maintainer",),
                 default_branch: str = "main"):
        self.repo = repo
        self.token = token
        self.now = now or datetime(2026, 11, 30, 7, 53, tzinfo=UTC)
        self.assignable = set(assignable)
        self.labels: set[str] = set()
        self.issues: dict[int, dict] = {}
        self.comments: dict[int, list[str]] = {}
        self.workflows: dict[str, str] = {"flood.yml": "active", "watchdog.yml": "active"}
        self.runs: list[dict] = []
        self.branch = default_branch
        self.refs: dict[str, str] = {}
        self.commits: dict[str, dict] = {}
        self.protected = False
        self.fail: list = []
        self.calls: list[tuple[str, str, dict, dict | None]] = []

    # --- arranging a world ---

    def add_issue(self, title: str, *, created: datetime, label: str = "pipeline-failure",
                  state: str = "open") -> int:
        n = len(self.issues) + 1
        self.issues[n] = {"number": n, "title": title, "state": state, "body": "",
                          "labels": [{"name": label}], "assignees": [],
                          "created_at": _rfc3339(created).replace(".000000", "")}
        self.comments[n] = []
        return n

    def add_run(self, workflow: str, *, started: datetime, event: str = "schedule",
                conclusion: str = "success") -> None:
        t = _rfc3339(started).replace(".000000", "")
        self.runs.append({"workflow": workflow, "event": event, "conclusion": conclusion,
                          "created_at": t, "run_started_at": t,
                          "html_url": f"https://github.com/{self.repo}/actions/runs/"
                                      f"{len(self.runs) + 1}"})

    def add_commit(self, *, date: datetime, message: str = "a commit") -> str:
        parent = self.refs.get(self.branch)
        sha = hashlib.sha1(f"{parent}{message}{date}".encode()).hexdigest()
        self.commits[sha] = {"tree": hashlib.sha1(message.encode()).hexdigest(),
                             "parents": [parent] if parent else [], "message": message,
                             "date": _rfc3339(date).replace(".000000", "")}
        self.refs[self.branch] = sha
        return sha

    def paths(self, method: str | None = None) -> list[str]:
        return [f"{m} {p}" for m, p, _q, _b in self.calls if method in (None, m)]

    # --- the transport ---

    def __call__(self, method: str, url: str, headers: dict, body: bytes | None,
                 timeout: float) -> tuple[int, bytes]:
        assert url.startswith(self.API + "/"), url
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query))
        data = json.loads(body) if body else None
        self.calls.append((method, parts.path, query, data))
        x = self.fail.pop(0) if self.fail else None
        if isinstance(x, BaseException):
            raise x
        if x is not None:
            return x, json.dumps({"message": f"injected {x}"}).encode()
        if headers.get("Authorization") != f"Bearer {self.token}":
            return 401, b'{"message": "Bad credentials"}'
        prefix = f"/repos/{self.repo}"
        assert parts.path.startswith(prefix), f"FakeGitHub serves {self.repo} only: {url}"
        status, out = self._route(method, parts.path[len(prefix):], query, data)
        return status, b"" if out is None else json.dumps(out).encode()

    def _route(self, method: str, path: str, query: dict, data):
        def match(pattern):
            return re.fullmatch(pattern, path)

        if method == "GET" and path == "":
            return 200, {"full_name": self.repo, "default_branch": self.branch}
        if method == "POST" and path == "/labels":
            if data["name"] in self.labels:
                return 422, {"message": "Validation Failed",
                             "errors": [{"resource": "Label", "code": "already_exists"}]}
            self.labels.add(data["name"])
            return 201, {"name": data["name"]}
        if method == "GET" and path == "/issues":
            want = query.get("labels")
            found = [i for i in self.issues.values()
                     if i["state"] == query.get("state", "open")
                     and (want is None or want in [x["name"] for x in i["labels"]])]
            return 200, sorted(found, key=lambda i: -i["number"])
        if method == "POST" and path == "/issues":
            who = data.get("assignees") or []
            if any(w not in self.assignable for w in who):
                return 422, {"message": "Validation Failed",
                             "errors": [{"field": "assignees", "code": "invalid"}]}
            n = len(self.issues) + 1
            self.issues[n] = {
                "number": n, "title": data["title"], "body": data.get("body", ""),
                "state": "open", "labels": [{"name": x} for x in data.get("labels", [])],
                "assignees": [{"login": w} for w in who],
                "created_at": _rfc3339(self.now).replace(".000000", ""),
            }
            self.comments[n] = []
            return 201, self.issues[n]
        if m := match(r"/issues/(\d+)/comments"):
            n = int(m[1])
            if method != "POST" or n not in self.issues:
                return 404, {"message": "Not Found"}
            self.comments[n].append(data["body"])
            return 201, {"id": len(self.comments[n])}
        if (m := match(r"/issues/(\d+)")) and method == "PATCH":
            issue = self.issues.get(int(m[1]))
            if issue is None:
                return 404, {"message": "Not Found"}
            issue.update({k: data[k] for k in ("state", "state_reason") if k in data})
            return 200, issue
        if m := match(r"/actions/workflows/([\w.-]+)(/enable|/runs)?"):
            wf, what = m[1], m[2]
            if wf not in self.workflows:
                return 404, {"message": "Not Found"}
            if what is None and method == "GET":
                return 200, {"path": f".github/workflows/{wf}", "state": self.workflows[wf]}
            if what == "/enable" and method == "PUT":
                self.workflows[wf] = "active"
                return 204, None
            if what == "/runs" and method == "GET":
                runs = [r for r in self.runs if r["workflow"] == wf
                        and r["event"] == query.get("event", r["event"])
                        and r["conclusion"] == query.get("status", r["conclusion"])]
                runs.sort(key=lambda r: r["created_at"], reverse=True)
                runs = runs[:int(query.get("per_page", 30))]
                return 200, {"total_count": len(runs), "workflow_runs": runs}
        if (m := match(r"/git/ref/heads/(.+)")) and method == "GET":
            sha = self.refs.get(m[1])
            if sha is None:
                return 404, {"message": "Not Found"}
            return 200, {"ref": f"refs/heads/{m[1]}", "object": {"sha": sha, "type": "commit"}}
        if (m := match(r"/git/commits/([0-9a-f]{40})")) and method == "GET":
            c = self.commits.get(m[1])
            if c is None:
                return 404, {"message": "Not Found"}
            return 200, {"sha": m[1], "message": c["message"], "tree": {"sha": c["tree"]},
                         "parents": [{"sha": p} for p in c["parents"]],
                         "committer": {"date": c["date"]}}
        if method == "POST" and path == "/git/commits":
            if any(p not in self.commits for p in data["parents"]):
                return 422, {"message": "Parent SHA does not exist"}
            sha = hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()
            self.commits[sha] = {"tree": data["tree"], "parents": data["parents"],
                                 "message": data["message"],
                                 "date": _rfc3339(self.now).replace(".000000", "")}
            return 201, {"sha": sha}
        if (m := match(r"/git/refs/heads/(.+)")) and method == "PATCH":
            if self.protected:
                return 422, {"message": "Protected branch update failed for refs/heads/"
                                        f"{m[1]}."}
            new = self.commits.get(data["sha"])
            if new is None:
                return 422, {"message": "Object does not exist"}
            if not data.get("force") and self.refs.get(m[1]) not in new["parents"]:
                return 422, {"message": "Update is not a fast forward"}
            self.refs[m[1]] = data["sha"]
            return 200, {"ref": f"refs/heads/{m[1]}", "object": {"sha": data["sha"]}}
        raise AssertionError(f"FakeGitHub does not model {method} {path}")
