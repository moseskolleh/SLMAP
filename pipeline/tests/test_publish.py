"""publish.py is the only thing that touches both sides of the contract.
ROADMAP 0.4, 0.9.

The important behaviour is not that it uploads — it is what it refuses to do:
promote a layer to `ready` that has not earned it, and write a manifest that
does not validate.
"""
import json

import config as C
import publish
import pytest


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    """Point config at a throwaway pipeline/out/."""
    d = tmp_path / "out"
    d.mkdir()
    monkeypatch.setattr(C, "OUT", d)
    return d


def artefact(d, name: str, size: int = 1024):
    p = d / name
    p.write_bytes(b"\0" * size)
    return p


# --- discovery -------------------------------------------------------------


def test_discovers_nothing_when_out_is_absent(manifest, tmp_path, monkeypatch):
    monkeypatch.setattr(C, "OUT", tmp_path / "does-not-exist")
    assert publish.discover(manifest) == ([], [])


def test_matches_an_artefact_to_its_layer_by_filename(manifest, out_dir):
    artefact(out_dir, "flood-frequency.pmtiles")
    matched, orphans = publish.discover(manifest)
    assert orphans == []
    assert [(p.name, target) for p, _key, target in matched] == [
        ("flood-frequency.pmtiles", "layer:flood-frequency")
    ]


def test_matches_the_three_non_layer_artefacts(manifest, out_dir):
    for name in ("sle-admin.pmtiles", "sierra-leone-basemap.pmtiles", "stats.json"):
        artefact(out_dir, name)
    _matched, orphans = publish.discover(manifest)
    targets = {t for _p, _k, t in _matched}
    assert targets == {"admin", "basemap", "stats"}
    assert orphans == []


def test_reports_an_unclaimed_artefact_as_an_orphan(manifest, out_dir):
    """A file with no manifest entry is invisible to the app, and is almost
    always a naming mistake. Uploading it silently would hide that."""
    artefact(out_dir, "flood_frequency.pmtiles")  # underscore, not hyphen
    matched, orphans = publish.discover(manifest)
    assert matched == []
    assert [p.name for p in orphans] == ["flood_frequency.pmtiles"]


def test_ignores_dotfiles(manifest, out_dir):
    artefact(out_dir, ".DS_Store")
    assert publish.discover(manifest) == ([], [])


# --- the promotion gate ----------------------------------------------------


def test_holds_a_layer_with_no_citation(manifest):
    layer = next(l for l in manifest["layers"] if l["id"] == "flood-frequency")
    reasons = publish.blocking_reasons(manifest, layer)
    assert any("citation" in r for r in reasons)


def test_holds_a_layer_whose_methods_page_is_unfinished(manifest):
    layer = next(l for l in manifest["layers"] if l["id"] == "flood-frequency")
    reasons = publish.blocking_reasons(manifest, layer)
    assert any("TO BE WRITTEN" in r for r in reasons)


def per_unit_layer(manifest, **extra) -> dict:
    layer = dict(next(l for l in manifest["layers"] if l["kind"] == "vector"))
    layer.pop("adminLevel", None)
    layer.update(extra)
    return layer


def test_holds_a_per_unit_layer_on_a_blocked_level(manifest):
    """ROADMAP 1.1 and 5.1. A vector layer carries a number per admin unit; if
    the units are the wrong vintage the number lands in the wrong place, and
    that is the number most likely to be quoted. Chiefdoms are blocked."""
    reasons = publish.blocking_reasons(manifest, per_unit_layer(manifest, adminLevel="adm3"))
    assert any("adm3 boundaries are blocked" in r for r in reasons)


def test_holds_a_per_unit_layer_that_does_not_say_which_level(manifest):
    """Undeclared means it could be chiefdoms. Hold it until it says."""
    reasons = publish.blocking_reasons(manifest, per_unit_layer(manifest))
    assert any("does not declare its adminLevel" in r for r in reasons)


def test_does_not_hold_a_per_unit_layer_on_a_current_level(manifest):
    """Districts are the 2017 structure. A district number is not held on
    account of the boundaries — only, if at all, for its own reasons."""
    reasons = publish.blocking_reasons(manifest, per_unit_layer(manifest, adminLevel="adm2"))
    assert not any("boundaries" in r or "adminLevel" in r for r in reasons)


def test_an_unknown_level_is_blocked(manifest):
    assert publish.level_blocked(manifest, "adm4") is True


def test_a_duplicated_level_id_fails_closed(manifest):
    """A shadow "ok" entry ahead of the real, blocked one must not unblock it.
    The second review's case: before this, a per-chiefdom layer was promoted."""
    m = json.loads(json.dumps(manifest))
    shadow = {"id": "adm3", "label": "Chiefdom", "sourceLayer": "adm3",
              "count": 190, "expected": 190, "status": "ok"}
    m["admin"]["levels"].insert(2, shadow)
    assert publish.level_blocked(m, "adm3") is True
    assert publish.blocked_levels(m) == ["adm3"]
    reasons = publish.blocking_reasons(m, per_unit_layer(m, adminLevel="adm3"))
    assert reasons


def test_an_undeclared_mismatch_blocks_every_level(manifest):
    """A level that is the wrong vintage and says it is fine is a data error,
    not a known gap — the same rule the app applies."""
    m = json.loads(json.dumps(manifest))
    adm2 = next(l for l in m["admin"]["levels"] if l["id"] == "adm2")
    adm2["count"] = 14
    assert publish.level_blocked(m, "adm1") is True
    assert publish.blocked_levels(m) == ["adm1", "adm2", "adm3"]


def test_the_exposure_layer_declares_the_district_level(manifest):
    """Its methods page says it publishes per district; the manifest must say
    so too, or publish.py holds it for not saying."""
    exposure = next(l for l in manifest["layers"] if l["id"] == "population-exposure")
    assert exposure["adminLevel"] == "adm2"
    assert not any("adminLevel" in r or "boundaries" in r
                   for r in publish.blocking_reasons(manifest, exposure))


def test_a_level_whose_count_is_wrong_is_blocked_whatever_it_says(manifest):
    m = json.loads(json.dumps(manifest))
    adm2 = next(l for l in m["admin"]["levels"] if l["id"] == "adm2")
    adm2["count"] = 14
    assert adm2["status"] == "ok"
    assert publish.level_blocked(m, "adm2") is True


def test_a_wholly_blocked_admin_set_blocks_every_level(manifest):
    m = json.loads(json.dumps(manifest))
    m["admin"]["status"] = "blocked"
    m["admin"]["blocker"] = "test"
    assert publish.blocked_levels(m) == ["adm1", "adm2", "adm3"]


def test_promotes_a_layer_that_has_cleared_the_gate(manifest, root):
    layer = {
        "id": "vegetation-anomaly",
        "kind": "raster",
        "methods": "vegetation-anomaly",
        "citation": "Copernicus Sentinel-2, 2026",
    }
    # vegetation-anomaly.md has no TO BE WRITTEN left in it.
    assert "TO BE WRITTEN" not in (root / "docs/methods/vegetation-anomaly.md").read_text()
    assert publish.blocking_reasons(manifest, layer) == []


def test_blocked_levels_match_the_manifest(manifest):
    """Provinces and districts are current; chiefdoms are not."""
    assert publish.blocked_levels(manifest) == ["adm3"]
    assert publish.admin_blocked(manifest) is True


def test_admin_unblocks_when_the_counts_line_up(manifest):
    m = json.loads(json.dumps(manifest))
    for lvl in m["admin"]["levels"]:
        lvl["count"] = lvl["expected"]
        lvl["status"] = "ok"
        lvl.pop("blocker", None)
    assert publish.admin_blocked(m) is False


# --- validation ------------------------------------------------------------


def test_refuses_an_invalid_manifest(manifest):
    m = json.loads(json.dumps(manifest))
    m["layers"][0]["status"] = "ready"  # ready, but no url/updated/citation
    assert publish.validate(m)


def test_accepts_the_committed_manifest(manifest):
    assert publish.validate(manifest) == []


# --- the dry run writes and uploads nothing --------------------------------


def test_dry_run_touches_nothing(manifest, out_dir, monkeypatch, capsys):
    artefact(out_dir, "flood-frequency.pmtiles")
    before = C.MANIFEST.read_bytes()
    monkeypatch.setattr("sys.argv", ["publish.py", "--dry-run"])

    assert publish.main() == 0
    assert C.MANIFEST.read_bytes() == before, "a dry run must not write the manifest"

    out = capsys.readouterr().out
    assert "[dry]" in out
    assert "nothing written, nothing uploaded" in out


def test_dry_run_never_builds_an_s3_client(out_dir, monkeypatch):
    """boto3 is imported inside upload() precisely so that a dry run never
    needs credentials. Prove it stays that way."""
    artefact(out_dir, "flood-frequency.pmtiles")
    monkeypatch.setattr("sys.argv", ["publish.py", "--dry-run"])

    import builtins

    real_import = builtins.__import__

    def guarded(name, *a, **k):
        assert name != "boto3", "a dry run must not import boto3"
        return real_import(name, *a, **k)

    monkeypatch.setattr("builtins.__import__", guarded)
    assert publish.main() == 0


def test_dry_run_explains_why_a_layer_is_held(manifest, out_dir, monkeypatch, capsys):
    artefact(out_dir, "flood-frequency.pmtiles")
    monkeypatch.setattr("sys.argv", ["publish.py", "--dry-run"])
    publish.main()
    out = capsys.readouterr().out
    assert "HELD at pending: flood-frequency" in out
    assert "citation" in out
