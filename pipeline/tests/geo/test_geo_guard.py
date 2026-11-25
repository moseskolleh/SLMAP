"""With SLMAP_REQUIRE_GEO=1 a skip anywhere in the geo tier fails the run.
ROADMAP 0.3, 0.9.

The pipeline-geo CI job is the only place the code that stages, verifies and
tiles real data is tested. If one of its tests could skip - an importorskip
for a module the lock stopped providing, a skipif that became true - the job
would go green having tested nothing. These run geo/conftest.py, as it is,
over throwaway test files in a subprocess, and check the exit status a CI
runner would see. (test_fakes.py checks the other half: the stack missing.)
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

GEO_CONFTEST = Path(__file__).with_name("conftest.py")

SKIP_IN_TEST = "import pytest\n\ndef test_skips():\n    pytest.skip('gone')\n"
SKIP_AT_IMPORT = "import pytest\n\npytest.importorskip('no_such_module_slmap')\n"
PASSES = "def test_passes():\n    assert True\n"
XFAILS = "import pytest\n\n@pytest.mark.xfail(strict=True)\ndef test_xfails():\n    assert False\n"


def run(tmp_path: Path, files: dict[str, str], *, require: bool) -> subprocess.CompletedProcess:
    (tmp_path / "pytest.ini").write_text("[pytest]\n")  # rootdir here, not the repository
    shutil.copy(GEO_CONFTEST, tmp_path / "conftest.py")
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    env = {k: v for k, v in os.environ.items()
           if k not in ("SLMAP_REQUIRE_GEO", "SLMAP_PRETEND_MISSING")}
    if require:
        env["SLMAP_REQUIRE_GEO"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-rs", str(tmp_path)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )


@pytest.mark.parametrize(
    "files",
    [
        {"test_ok.py": PASSES, "test_skip.py": SKIP_IN_TEST},
        {"test_ok.py": PASSES, "test_skip_module.py": SKIP_AT_IMPORT},
    ],
    ids=["skip-in-a-test", "importorskip-at-module-level"],
)
def test_a_skip_fails_the_required_geo_run(tmp_path, files):
    result = run(tmp_path, files, require=True)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "SLMAP_REQUIRE_GEO=1: these skips fail the run" in result.stdout
    [skipped] = [n for n in files if n != "test_ok.py"]
    assert skipped in result.stdout


def test_without_the_requirement_a_skip_is_only_a_skip(tmp_path):
    """On a laptop, a skip in the geo tier is a skip."""
    result = run(tmp_path, {"test_ok.py": PASSES, "test_skip.py": SKIP_IN_TEST}, require=False)
    assert result.returncode == 0, result.stdout + result.stderr


def test_an_xfail_is_not_a_skip(tmp_path):
    """An xfail is reported as skipped by pytest, but it is a declared
    expectation about one test, not a dependency gone missing."""
    result = run(tmp_path, {"test_ok.py": PASSES, "test_xfail.py": XFAILS}, require=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_clean_required_run_passes(tmp_path):
    result = run(tmp_path, {"test_ok.py": PASSES}, require=True)
    assert result.returncode == 0, result.stdout + result.stderr
