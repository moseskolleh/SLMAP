"""The CI boundary gate. ROADMAP 1.2.

check_vintage.py is what stops a per-unit number being published on
boundaries of the wrong vintage. These run it against copies of the
committed data with one thing wrong at a time.
"""
import json
import shutil

import boundaries.check_vintage as cv
import pytest


@pytest.fixture
def data(tmp_path, monkeypatch, root):
    d = tmp_path / "data"
    shutil.copytree(root / "data", d)
    monkeypatch.setattr(cv, "DATA", d)
    return d


def edit_manifest(d, change):
    path = d / "manifest.json"
    m = json.loads(path.read_text())
    change(m)
    path.write_text(json.dumps(m))


def level(m, i):
    return next(lvl for lvl in m["admin"]["levels"] if lvl["id"] == i)


def test_the_committed_data_passes(data):
    assert cv.main() == 0


def test_an_undeclared_wrong_vintage_level_fails(data):
    edit_manifest(data, lambda m: level(m, "adm3").update(status="ok"))
    assert cv.main() == 1


def test_a_blocked_level_with_no_reason_fails(data):
    edit_manifest(data, lambda m: level(m, "adm3").pop("blocker"))
    assert cv.main() == 1


def test_a_count_that_disagrees_with_the_file_fails(data):
    edit_manifest(data, lambda m: level(m, "adm2").update(count=15))
    assert cv.main() == 1


def test_a_duplicated_level_id_fails(data):
    """The second review's case: a shadow "ok" adm3 ahead of the real one."""
    shadow = {"id": "adm3", "label": "Chiefdom", "sourceLayer": "adm3",
              "count": 167, "expected": 190, "status": "ok"}
    edit_manifest(data, lambda m: m["admin"]["levels"].insert(2, shadow))
    assert cv.main() == 1


def test_a_declared_blocked_level_is_never_listed_as_safe(data, capsys):
    """Even one whose count is right — blocked by declaration is blocked."""
    edit_manifest(data, lambda m: level(m, "adm2").update(status="blocked", blocker="test"))
    assert cv.main() == 0
    out = capsys.readouterr().out
    assert "adm2" in out.split("BLOCKED at")[1].splitlines()[0]
    safe = next(line for line in out.splitlines() if "safe to publish" in line)
    assert "adm2" not in safe
