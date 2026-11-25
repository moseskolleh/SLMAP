"""Cloudflare R2, through its S3 API: every write publish.py makes to object
storage. ROADMAP 0.4, 2.2.

Two kinds of object, written two ways:

  artefacts      PMTiles, COGs, stats. Each goes to a key named for its own
                 sha256 (publish.content_key) and is written once. Readers
                 fetch them with HTTP Range requests, a piece at a time, so
                 bytes under a key must never change: a reader holding a
                 cached directory from the old file and fetching tiles from
                 the new one would draw a map that is neither. A key that
                 already holds the same bytes is left alone; one that holds
                 different bytes is refused.
  manifest.json  the one key that moves. Writing it is what switches every
                 reader from one consistent set of artefacts to the next, so
                 it is written last, read back, and cached for minutes, not
                 a day.

Every write is checked against what R2 then holds, and a mismatch raises
before the manifest moves, so readers stay on the previous version.

boto3 is imported inside client(), never at the top: publish.py imports this
module in dry runs and in the light CI job, which have neither boto3 nor
credentials.
"""
from pathlib import Path

import config as C

#: An artefact never changes under its key, so browsers and the CDN may keep
#: it as long as they like.
IMMUTABLE = "public, max-age=31536000, immutable"

#: How long a client that fetches manifest.json from R2 directly may keep
#: the previous one after a publish. It was a day, which kept such a client
#: on yesterday's map for a day after a fix. It bounds nothing else: the app
#: reads the manifest through /api/manifest, which caches it for an hour with
#: a day of stale-while-revalidate, and an open tab keeps the copy it loaded.
#: publish.prune protects the replaced manifest's keys for that reason.
MANIFEST_CACHE = "public, max-age=300"

#: How a missing key is reported. HEAD has no body, so S3 can only give the
#: bare status; GET says NoSuchKey; some S3-compatible stores say NotFound.
NOT_FOUND = frozenset({"404", "NoSuchKey", "NotFound"})


class R2Error(RuntimeError):
    """A write that did not land as sent. Raised before manifest.json moves,
    so readers keep the previous, consistent version."""


class ImmutableKeyError(R2Error):
    """A content key already holds different bytes."""


class ReadBackError(R2Error):
    """What R2 holds after a write is not what was sent."""


def client():
    """An S3 client for R2.

    region_name 'auto' is what R2 expects. The two checksum settings put
    boto3 back to sending and checking checksums only where the S3 API
    requires them: from boto3 1.36 it adds CRC headers to every upload by
    default, which S3-compatible stores do not all accept. Integrity does
    not rest on them here; it rests on the sha256 read-back in
    put_immutable.
    """
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=C.R2_ENDPOINT,
        config=Config(
            region_name="auto",
            retries={"mode": "standard", "max_attempts": 10},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def not_found(e: BaseException) -> bool:
    response = getattr(e, "response", None)
    if not isinstance(response, dict):
        return False
    return response.get("Error", {}).get("Code") in NOT_FOUND


def head(c, bucket: str, key: str) -> dict | None:
    """The object's metadata, or None if there is no such key. Any other
    failure (credentials, a wrong bucket) raises."""
    try:
        return c.head_object(Bucket=bucket, Key=key)
    except Exception as e:
        if not_found(e):
            return None
        raise


def _check(found: dict | None, key: str, size: int, sha256: str) -> None:
    if found is None:
        raise ReadBackError(f"{key}: R2 has no such key after the upload")
    have_size = found.get("ContentLength")
    have_sha = (found.get("Metadata") or {}).get("sha256")
    if have_size != size or have_sha != sha256:
        raise ReadBackError(
            f"{key}: R2 holds {have_size} bytes with sha256 {have_sha}; "
            f"{size} bytes with sha256 {sha256} were sent"
        )


def put_immutable(
    c,
    bucket: str,
    key: str,
    path: Path,
    sha256: str,
    content_type: str,
    disposition: str | None = None,
) -> bool:
    """Write `path` to `key` once, and prove R2 holds it.

    Returns True if it was uploaded, False if the key already held these
    bytes (an identical re-run, or a retry after a later step failed).
    Raises ImmutableKeyError if the key holds anything else, and
    ReadBackError if what R2 holds afterwards is not this file.
    """
    path = Path(path)
    size = path.stat().st_size
    found = head(c, bucket, key)
    if found is not None:
        have = (found.get("Metadata") or {}).get("sha256")
        if have != sha256:
            raise ImmutableKeyError(
                f"{key} already holds different bytes (sha256 {have}); this file's is "
                f"{sha256}. A content key naming two contents means a hand upload or a "
                f"broken hash, so it is not overwritten."
            )
        _check(found, key, size, sha256)
        return False

    extra = {
        "ContentType": content_type,
        "CacheControl": IMMUTABLE,
        "Metadata": {"sha256": sha256},
    }
    if disposition:
        extra["ContentDisposition"] = disposition
    c.upload_file(str(path), bucket, key, ExtraArgs=extra)
    _check(head(c, bucket, key), key, size, sha256)
    return True


def put_manifest(c, bucket: str, body: bytes, key: str = "manifest.json") -> None:
    """Write the manifest, the one key that moves, and read it back whole."""
    c.put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="application/json",
        CacheControl=MANIFEST_CACHE,
    )
    got = c.get_object(Bucket=bucket, Key=key)["Body"].read()
    if got != body:
        raise ReadBackError(
            f"{key}: R2 returned {len(got)} bytes that differ from the {len(body)} sent"
        )


def list_keys(c, bucket: str, prefix: str) -> list[dict]:
    """Every object under `prefix`, as {'Key', 'LastModified'}, across as many
    pages as the listing takes."""
    out = []
    for page in c.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        out += [{"Key": o["Key"], "LastModified": o["LastModified"]}
                for o in page.get("Contents", [])]
    return out


def delete_keys(c, bucket: str, keys: list[str]) -> None:
    """Delete these keys, a thousand to a request (the API's limit). A key
    that is already gone counts as deleted; any other failure raises."""
    for i in range(0, len(keys), 1000):
        chunk = keys[i : i + 1000]
        response = c.delete_objects(
            Bucket=bucket,
            Delete={"Objects": [{"Key": k} for k in chunk], "Quiet": True},
        )
        errors = response.get("Errors") or []
        if errors:
            raise R2Error(
                "could not delete "
                + ", ".join(f"{e.get('Key')} ({e.get('Code')}: {e.get('Message')})"
                            for e in errors)
            )
