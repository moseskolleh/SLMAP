"""Administrative boundaries are the join key for every statistic this project
will ever publish, and a boundary error is silent: every polygon renders, every
number computes, and the map looks correct. ROADMAP 0.9, 1.1, 1.2.

Three different things are checked here, and the difference matters:

  * That the repository is HONEST about what it ships, level by level.
  * That provinces and districts ARE the current structure. They are, since
    COD-AB landed, and these are now plain assertions.
  * That chiefdoms are the current structure. They are not — COD-AB carries
    the 149 pre-2017 chiefdoms, not the 190 — so that check is strict-xfail.
    The day it starts passing, pytest reports an unexpected pass and forces
    the marker off, and the level's blocker with it. A gate that disarms
    itself.
"""
import json
from pathlib import Path

import pytest

# Post-2017 Sierra Leone. Falaba was split from Koinadugu, Karene from Bombali,
# North West Province created from part of Northern Province, and 41 merged
# chiefdoms restored, taking 149 to 190.
EXPECTED = {"adm1": 5, "adm2": 16, "adm3": 190}
LEVEL_FILES = {"adm1": "sle-adm1.geojson", "adm2": "sle-adm2.geojson", "adm3": "sle-adm3.geojson"}


def load(root: Path, level: str) -> dict:
    return json.loads((root / "data" / LEVEL_FILES[level]).read_text())


def feature_count(path: Path) -> int:
    return len(json.loads(path.read_text())["features"])


def test_fetcher_expects_the_post_2017_structure():
    """The numbers the fetcher refuses to publish around must not drift."""
    import boundaries.fetch_admin as fetch_admin

    assert fetch_admin.EXPECTED == {"ADM1": 5, "ADM2": 16, "ADM3": 190}


def test_only_chiefdoms_may_land_blocked():
    """Provinces and districts are what district statistics join on. They are
    current or nothing is written; only the chiefdom level may land blocked."""
    import boundaries.fetch_admin as fetch_admin

    assert set(fetch_admin.REQUIRED) == {"ADM1", "ADM2"}
    assert set(fetch_admin.MAY_LAND_BLOCKED) == {"ADM3"}
    assert set(fetch_admin.MIN_BLOCKED_COUNT) == set(fetch_admin.MAY_LAND_BLOCKED)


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


def test_every_wrong_vintage_level_is_declared_blocked(manifest):
    """If a level is the wrong vintage, the manifest must say so in a way the
    app and publish.py both act on. Silence here is the dangerous case."""
    admin = manifest["admin"]
    for lvl in admin["levels"]:
        if lvl["count"] != lvl["expected"]:
            assert admin.get("status") == "blocked" or lvl.get("status") == "blocked", (
                f"{lvl['id']} is the wrong vintage but nothing declares it blocked"
            )
            assert lvl.get("blocker") or admin.get("blocker"), "a blocker must explain itself"


def test_chiefdoms_are_blocked_and_districts_are_not(manifest):
    """The decision of 2026-11-25, as a check: per-district statistics may be
    published; per-chiefdom statistics may not."""
    by_id = {lvl["id"]: lvl for lvl in manifest["admin"]["levels"]}
    assert by_id["adm1"].get("status") == "ok"
    assert by_id["adm2"].get("status") == "ok"
    assert by_id["adm3"].get("status") == "blocked"
    assert manifest["admin"].get("status") != "blocked"


def test_every_boundary_file_is_valid_geojson(root):
    for name in LEVEL_FILES.values():
        gj = json.loads((root / "data" / name).read_text())
        assert gj["type"] == "FeatureCollection"
        assert gj["features"], f"{name} has no features"
        for f in gj["features"]:
            assert f["geometry"] is not None, f"{name} has a feature with no geometry"


@pytest.mark.parametrize("level", sorted(LEVEL_FILES))
def test_every_unit_has_a_unique_pcode(root, level):
    """A name is not a key. Every unit must carry the p-code official data is
    keyed on, and no two may share one."""
    pcodes = [f["properties"]["pcode"] for f in load(root, level)["features"]]
    assert all(pcodes), f"{level} has units with no p-code"
    assert len(set(pcodes)) == len(pcodes), f"{level} has duplicate p-codes"


@pytest.mark.parametrize(("child", "parent"), [("adm2", "adm1"), ("adm3", "adm2")])
def test_every_unit_rolls_up_to_a_parent_that_exists(root, child, parent):
    """Aggregation from chiefdom to district to province follows these links.
    A dangling parent sends a number to a unit that is not on the map."""
    parents = {f["properties"]["pcode"] for f in load(root, parent)["features"]}
    orphans = [
        f["properties"]["name"]
        for f in load(root, child)["features"]
        if f["properties"]["parent"] not in parents
    ]
    assert not orphans, f"{child} units with no {parent} parent: {orphans}"


def test_the_2017_units_are_present_by_name(root):
    adm1 = {f["properties"]["name"] for f in load(root, "adm1")["features"]}
    adm2 = {f["properties"]["name"] for f in load(root, "adm2")["features"]}
    assert any("north west" in n.lower() for n in adm1)
    assert {"Falaba", "Karene"} <= adm2


def test_falaba_is_spelled_correctly_and_the_source_spelling_is_kept(root):
    """COD-AB spells it "Fabala". The map must not, and the correction must be
    visible rather than silent."""
    falaba = next(f for f in load(root, "adm2")["features"] if f["properties"]["name"] == "Falaba")
    assert falaba["properties"]["source_name"] == "Fabala"


def test_provenance_records_exactly_what_was_landed(root):
    prov = json.loads((root / "data" / "boundaries-provenance.json").read_text())
    assert "COD-AB" in prov["source"]
    assert len(prov["sha256"]) == 64
    assert "CC BY-IGO" in prov["licence"]
    assert prov["counts"] == {"ADM1": 5, "ADM2": 16, "ADM3": feature_count(
        root / "data" / LEVEL_FILES["adm3"]
    )}
    assert set(prov["blocked_levels"]) == {"ADM3"}


@pytest.mark.parametrize("level", ["adm1", "adm2"])
def test_provinces_and_districts_are_the_current_vintage(level, root):
    assert feature_count(root / "data" / LEVEL_FILES[level]) == EXPECTED[level]


@pytest.mark.xfail(
    strict=True,
    reason=(
        "ROADMAP 1.1 — OCHA COD-AB v02 carries the 149 pre-2017 chiefdoms (167 "
        "units with the Western Area and city units), not the 190 of 2017. When "
        "this starts passing, follow 'When COD-AB carries the 190' in "
        "docs/methods/admin-boundaries.md."
    ),
)
def test_chiefdoms_are_the_current_vintage(root):
    assert feature_count(root / "data" / LEVEL_FILES["adm3"]) == EXPECTED["adm3"]
