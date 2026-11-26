"""The done-marker in the staging bucket, against the exceptions the real
client raises. ROADMAP 3.2.

The marker is the one record the reconciler keeps: its presence means the
run is published, its absence only ever means 'not done yet'. So every write
of it is conditional on the generation the writer expects, and a lost race
must fail loudly. Here fakes.FakeGCSBucket raises google-api-core's own
PreconditionFailed, as google-cloud-storage does, so the handling in run.py
is proven against the class production will see; the light tier sees only
fakes.py's stand-in.
"""
import json
from datetime import UTC, date, datetime

import fakes
import pytest
from flood import run as R
from google.api_core import exceptions as gexc

RUN = R.expected_run(date(2026, 11, 25))
NOW = datetime(2026, 11, 25, 4, 41, 7, tzinfo=UTC)


def test_the_fake_raises_google_api_cores_own_exceptions():
    """Otherwise the rest of this file would prove nothing the light tier
    has not."""
    assert fakes.PreconditionFailed is gexc.PreconditionFailed
    assert fakes.NotFound is gexc.NotFound


def test_a_marker_reads_back_as_written_with_its_generation():
    bucket = fakes.FakeGCSBucket()
    generation = R.write_marker(bucket, RUN.marker, {"packager": "p1", "n": 1}, 0)
    assert R.read_marker(bucket, RUN) == ({"packager": "p1", "n": 1}, generation)
    assert bucket.get_blob(RUN.marker).content_type == "application/json"


def test_a_first_marker_is_written_only_where_there_is_none():
    """Two runs finalizing one export must not both believe they wrote the
    record: the second fails, and the first's marker stands."""
    bucket = fakes.FakeGCSBucket()
    first = R.write_marker(bucket, RUN.marker, {"packager": "p1"}, 0)
    with pytest.raises(R.MarkerConflict, match="expected absent") as e:
        R.write_marker(bucket, RUN.marker, {"packager": "p2"}, 0)
    assert isinstance(e.value.__cause__, gexc.PreconditionFailed)
    assert R.read_marker(bucket, RUN) == ({"packager": "p1"}, first)


def test_a_repackage_write_with_a_stale_generation_fails():
    """A repackage replaces the marker it read. If anything rewrote it since,
    that record is not overwritten blind."""
    bucket = fakes.FakeGCSBucket()
    read = R.write_marker(bucket, RUN.marker, {"packager": "p1"}, 0)
    newer = R.write_marker(bucket, RUN.marker, {"packager": "p2"}, read)
    assert newer > read
    with pytest.raises(R.MarkerConflict, match=f"at generation {read}"):
        R.write_marker(bucket, RUN.marker, {"packager": "p3"}, read)
    assert R.read_marker(bucket, RUN) == ({"packager": "p2"}, newer)


def test_force_moves_the_marker_to_superseded():
    bucket = fakes.FakeGCSBucket()
    R.write_marker(bucket, RUN.marker, {"packager": "p1", "keys": {"a": "b"}}, 0)
    original = bucket.get_blob(RUN.marker).download_as_bytes()
    dest = R.supersede_marker(bucket, RUN, NOW)
    assert dest == f"state/flood-frequency/superseded/{RUN.description}.20261125T044107Z.json"
    assert bucket.get_blob(dest).download_as_bytes() == original
    assert json.loads(original)["keys"] == {"a": "b"}
    assert bucket.get_blob(RUN.marker) is None
    # Outside the prefixes the bucket's lifecycle rule reaps.
    assert not dest.startswith(("flood/", "canary/"))


def test_superseding_nothing_does_nothing():
    bucket = fakes.FakeGCSBucket()
    assert R.supersede_marker(bucket, RUN, NOW) is None
    assert list(bucket.list_blobs()) == []


class RewritesTheMarker(fakes.FakeGCSBucket):
    """A bucket in which another run rewrites the marker just after it is
    read: between the copy and the delete of a supersede."""

    armed = False

    def blob(self, name):
        if name == RUN.marker and self.armed:
            self.armed = False
            self.put(name, json.dumps({"packager": "rewritten"}))
        return super().blob(name)


def test_a_marker_rewritten_while_it_is_moved_aside_is_kept():
    bucket = RewritesTheMarker()
    R.write_marker(bucket, RUN.marker, {"packager": "p1"}, 0)
    bucket.armed = True
    with pytest.raises(R.MarkerConflict, match="changed while it was being moved"):
        R.supersede_marker(bucket, RUN, NOW)
    assert R.read_marker(bucket, RUN)[0] == {"packager": "rewritten"}
