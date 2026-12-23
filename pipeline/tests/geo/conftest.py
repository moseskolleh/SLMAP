"""The geo tier: tests that need GDAL, numpy and the Google client libraries.
ROADMAP 0.3, 0.9, 3.2, 3.6.

Two tiers, and no pytest markers to choose between them:

  light  pipeline/tests/*.py. The `pipeline` CI job and any laptop: stdlib,
         jsonschema and pyyaml (requirements-dev.txt). All the decision
         logic is tested here.
  geo    pipeline/tests/geo/. The `pipeline-geo` CI job: the hashed lock the
         unattended pipeline itself installs (requirements-flood.txt), so the
         tests run against the bytes that will publish data.

Without the geo stack this directory is not collected at all, so a laptop
without GDAL and the light job pass without it. That convenience is exactly
what would let the geo job go green having tested nothing, so with
SLMAP_REQUIRE_GEO=1 (set by that job and nowhere else):

  - a missing module is an error before collection, not a silent skip;
  - any test or module that skips - an importorskip, a skipif - fails the
    session, and the reason is printed.

SLMAP_PRETEND_MISSING (comma-separated module names) makes this file treat
those modules as absent, so the guard itself can be tested where they are
installed.

Test modules here are imported by basename (no __init__.py, pytest's default
import mode), so each basename must be unique across pipeline/tests.
"""
import importlib
import json
import os

import pytest

#: What the geo tier needs, by import name. Each is in requirements-flood.txt.
GEO_MODULES = ("rasterio", "rio_cogeo", "pmtiles", "mercantile", "numpy", "numba",
               "google.cloud.storage")

REQUIRE = os.environ.get("SLMAP_REQUIRE_GEO") == "1"
_PRETEND = {m.strip() for m in os.environ.get("SLMAP_PRETEND_MISSING", "").split(",") if m.strip()}


def _missing() -> dict[str, str]:
    out = {}
    for name in GEO_MODULES:
        if name in _PRETEND:
            out[name] = "SLMAP_PRETEND_MISSING"
            continue
        try:
            importlib.import_module(name)
        except Exception as e:  # a broken install fails as surely as an absent one
            out[name] = f"{type(e).__name__}: {e}"
    return out


MISSING = _missing()
_HAVE = not MISSING

if not _HAVE:
    if REQUIRE:
        raise RuntimeError(
            "SLMAP_REQUIRE_GEO=1 but the geo stack is not importable:\n"
            + "".join(f"  {name}: {why}\n" for name, why in MISSING.items())
            + "Install it with: pip install --require-hashes -r pipeline/requirements-flood.txt"
        )
    # Paths relative to this directory. fixtures.py is not a test module and
    # is only ever imported by the tests ignored here.
    collect_ignore_glob = ["test_*.py"]


# --- with SLMAP_REQUIRE_GEO=1, a skip is a failure ---------------------------

_SKIPPED: list[str] = []


def _reason(report) -> str:
    longrepr = report.longrepr
    if isinstance(longrepr, tuple) and len(longrepr) == 3:  # (path, line, "Skipped: why")
        return str(longrepr[2])
    return str(longrepr)


def pytest_collectreport(report):
    """A module-level importorskip or skip skips the whole module at
    collection, before any test report exists."""
    if REQUIRE and report.skipped:
        _SKIPPED.append(f"{report.nodeid} (at collection): {_reason(report)}")


def pytest_runtest_logreport(report):
    # An xfail also reports as skipped. It is a declared expectation about
    # one test's outcome, not a dependency gone missing, so it does not count.
    if REQUIRE and report.skipped and not hasattr(report, "wasxfail"):
        _SKIPPED.append(f"{report.nodeid}: {_reason(report)}")


def pytest_sessionfinish(session, exitstatus):
    if _SKIPPED and session.exitstatus == 0:
        session.exitstatus = 1  # pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter):
    if _SKIPPED:
        terminalreporter.section("SLMAP_REQUIRE_GEO=1: these skips fail the run", red=True)
        for line in _SKIPPED:
            terminalreporter.write_line(line)


# --- shared by the tests of what cuts a layer to the country ------------------


@pytest.fixture
def only_the_west(tmp_path, monkeypatch):
    """Call it, and from then on the country is the Western Area alone."""
    import fields  # here, because test_geo_guard.py loads this file by itself

    def cut():
        outline = json.loads(fields.OUTLINE.read_text())
        outline["features"] = [f for f in outline["features"] if f["properties"]["pcode"] == "SL04"]
        assert len(outline["features"]) == 1
        path = tmp_path / "outline.geojson"
        path.write_text(json.dumps(outline))
        monkeypatch.setattr(fields, "OUTLINE", path)

    return cut
