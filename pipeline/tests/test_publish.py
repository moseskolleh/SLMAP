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


def test_holds_a_per_unit_layer_while_the_boundaries_are_wrong(manifest):
    """ROADMAP 1.1 and 5.1. A vector layer carries a number per admin unit; if
    the units are the wrong vintage the number lands in the wrong place, and
    that is the number most likely to be quoted."""
    layer = next(l for l in manifest["layers"] if l["kind"] == "vector")
    reasons = publish.blocking_reasons(manifest, layer)
    assert any("vintage" in r for r in reasons)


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


def test_admin_blocked_matches_the_manifest(manifest):
    assert publish.admin_blocked(manifest) is True


def test_admin_unblocks_when_the_counts_line_up(manifest):
    m = json.loads(json.dumps(manifest))
    m["admin"]["status"] = "ok"
    m["admin"].pop("blocker")
    for lvl in m["admin"]["levels"]:
        lvl["count"] = lvl["expected"]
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
