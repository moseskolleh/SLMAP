"""Administrative boundaries are the join key for every statistic this project
will ever publish, and a boundary error is silent: every polygon renders, every
number computes, and the map looks correct. ROADMAP 0.9, 1.2.

Two different things are checked here, and the difference matters:

  * That the repository is HONEST about what it ships. These pass today.
  * That what it ships is the CURRENT vintage. This fails today, on purpose,
    and is marked strict-xfail so that the day it starts passing — the day
    ROADMAP 1.1 lands COD-AB — pytest reports an unexpected pass and forces
    the marker to be removed. A gate that disarms itself.
"""
import json
from pathlib import Path

import pytest

# Post-2017 Sierra Leone. Falaba was split from Koinadugu, Karene from Bombali,
# and North West Province created from part of Northern Province.
EXPECTED = {"adm1": 5, "adm2": 16, "adm3": 190}
LEVEL_FILES = {"adm1": "sle-adm1.geojson", "adm2": "sle-adm2.geojson", "adm3": "sle-adm3.geojson"}


def feature_count(path: Path) -> int:
    return len(json.loads(path.read_text())["features"])


def test_fetcher_expects_the_post_2017_structure():
    """The numbers the fetcher refuses to publish around must not drift."""
    import boundaries.fetch_admin as fetch_admin

    assert fetch_admin.EXPECTED == {"ADM1": 5, "ADM2": 16, "ADM3": 190}


def test_manifest_expects_the_post_2017_structure(manifest):
    got = {lvl["id"]: lvl["expected"] for lvl in manifest["admin"]["levels"]}
    assert got == EXPECTED


def test_manifest_counts_match_the_files_on_disk(manifest, root):
    """The manifest must report what is actually in data/, not what we wish
    were there. A manifest that overstates its own boundary file is how a
    blocker gets lost."""
    for lvl in manifest["admin"]["levels"]:
        path = root / "data" / LEVEL_FILES[lvl["id"]]
        assert path.exists(), f"{path} is missing"
        assert lvl["count"] == feature_count(path), (
            f"manifest says {lvl['id']} has {lvl['count']} features; "
            f"{path.name} actually has {feature_count(path)}"
        )


def test_manifest_is_blocked_while_the_counts_are_wrong(manifest):
    """If any level is the wrong vintage, the manifest must say so in a way the
    app and publish.py both act on. Silence here is the dangerous case."""
    mismatched = [
        lvl["id"] for lvl in manifest["admin"]["levels"] if lvl["count"] != lvl["expected"]
    ]
    if mismatched:
        assert manifest["admin"].get("status") == "blocked", (
            f"levels {mismatched} are the wrong vintage but admin.status is not 'blocked'"
        )
        assert manifest["admin"].get("blocker"), "a blocker must explain itself"


def test_every_boundary_file_is_valid_geojson(root):
    for name in LEVEL_FILES.values():
        gj = json.loads((root / "data" / name).read_text())
        assert gj["type"] == "FeatureCollection"
        assert gj["features"], f"{name} has no features"
        for f in gj["features"]:
            assert f["geometry"] is not None, f"{name} has a feature with no geometry"


@pytest.mark.parametrize("level", sorted(EXPECTED))
@pytest.mark.xfail(
    strict=True,
    reason=(
        "ROADMAP 1.1 — the shipped files are geoBoundaries gbOpen SLE, which is "
        "the pre-2017 structure (4/14/165). Replace with OCHA COD-AB from HDX. "
        "When this starts passing, delete this marker: the gate has done its job."
    ),
)
def test_boundaries_are_the_current_vintage(level, root):
    assert feature_count(root / "data" / LEVEL_FILES[level]) == EXPECTED[level]
