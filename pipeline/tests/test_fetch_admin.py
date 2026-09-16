"""The COD-AB fetcher. ROADMAP 1.1.

Nothing here touches the network. The service responses are synthetic, which is
the point: what needs proving is that the script correctly *rejects* a bad
boundary set, and the real service — when it is working — returns a good one.
The failure paths are the ones that would otherwise never be exercised until
the day they mattered.
"""
import json

import boundaries.fetch_admin as fa
import pytest

# --- fixtures ---------------------------------------------------------------

SQUARE = {"type": "Polygon", "coordinates": [[[-13, 8], [-12, 8], [-12, 9], [-13, 9], [-13, 8]]]}


def arcgis_feature(level: int, pcode: str, name: str, parent: str | None) -> dict:
    """What the ITOS COD-AB feature service actually returns: a property per
    level, named ADM{n}_PCODE / ADM{n}_EN."""
    props = {f"ADM{level}_PCODE": pcode, f"ADM{level}_EN": name, "ADM0_EN": "Sierra Leone"}
    if parent:
        props[f"ADM{level - 1}_PCODE"] = parent
    return {"type": "Feature", "properties": props, "geometry": SQUARE}


def good_collections() -> dict[str, dict]:
    """A boundary set that should pass every check: post-2017 counts, unique
    p-codes, and a hierarchy with no orphans."""
    adm1 = [
        ("SL1", "Eastern"), ("SL2", "Northern"), ("SL3", "North West"),
        ("SL4", "Southern"), ("SL5", "Western"),
    ]
    adm2 = [(f"SL{1 + i // 4}{i:02d}", n, f"SL{1 + i // 4}") for i, n in enumerate(
        ["Kailahun", "Kenema", "Kono", "Bombali", "Falaba", "Koinadugu", "Tonkolili",
         "Kambia", "Karene", "Port Loko", "Bo", "Bonthe", "Moyamba", "Pujehun",
         "Western Area Rural", "Western Area Urban"]
    )]
    adm3 = [
        (f"C{i:03d}", f"Chiefdom {i}", adm2[i % len(adm2)][0]) for i in range(190)
    ]
    return {
        "ADM1": {"type": "FeatureCollection", "features": [
            fa.normalise(arcgis_feature(1, p, n, None), "ADM1") for p, n in adm1]},
        "ADM2": {"type": "FeatureCollection", "features": [
            fa.normalise(arcgis_feature(2, p, n, par), "ADM2") for p, n, par in adm2]},
        "ADM3": {"type": "FeatureCollection", "features": [
            fa.normalise(arcgis_feature(3, p, n, par), "ADM3") for p, n, par in adm3]},
    }


# --- normalisation ----------------------------------------------------------


def test_normalise_keeps_the_pcode_and_the_parent():
    f = fa.normalise(arcgis_feature(2, "SL04", "Falaba", "SL2"), "ADM2")
    assert f["properties"] == {
        "pcode": "SL04", "name": "Falaba", "parent": "SL2", "level": "adm2"
    }
    assert f["geometry"] == SQUARE


def test_normalise_has_no_parent_at_adm1():
    assert fa.normalise(arcgis_feature(1, "SL3", "North West", None), "ADM1")["properties"][
        "parent"
    ] is None


def test_normalise_refuses_a_feature_with_no_pcode():
    """A name is not a key. "Western Area Urban" is spelled several ways across
    published Sierra Leone datasets, so a file with no p-codes cannot be joined
    to anything and must not be written."""
    bad = {"type": "Feature", "properties": {"ADM2_EN": "Falaba"}, "geometry": SQUARE}
    with pytest.raises(RuntimeError, match="no p-code"):
        fa.normalise(bad, "ADM2")


def test_normalise_accepts_the_alternate_hdx_column_names():
    alt = {
        "type": "Feature",
        "properties": {"admin2Pcode": "SL04", "admin2Name_en": "Falaba", "admin1Pcode": "SL2"},
        "geometry": SQUARE,
    }
    assert fa.normalise(alt, "ADM2")["properties"]["pcode"] == "SL04"


# --- validation -------------------------------------------------------------


def test_a_correct_boundary_set_passes():
    assert fa.validate(good_collections()) == []


def test_rejects_the_pre_2017_counts():
    c = good_collections()
    c["ADM2"]["features"] = c["ADM2"]["features"][:14]
    problems = fa.validate(c)
    assert any("got 14 features, expected 16" in p for p in problems)


def test_rejects_a_set_with_the_right_count_but_the_wrong_units():
    """Counting alone would accept a file with sixteen districts, none of them
    Falaba. The 2017 reorganisation is checked by name as well as by number."""
    c = good_collections()
    for f in c["ADM2"]["features"]:
        if f["properties"]["name"] in ("Falaba", "Karene"):
            f["properties"]["name"] = "Somewhere Else"
    problems = fa.validate(c)
    assert any("Falaba" in p for p in problems)
    assert any("Karene" in p for p in problems)


def test_rejects_a_missing_north_west_province():
    c = good_collections()
    c["ADM1"]["features"][2]["properties"]["name"] = "Northern"
    assert any("North West" in p for p in fa.validate(c))


def test_rejects_duplicate_pcodes():
    c = good_collections()
    feats = c["ADM2"]["features"]
    feats[1]["properties"]["pcode"] = feats[0]["properties"]["pcode"]
    assert any("duplicate p-codes" in p for p in fa.validate(c))


def test_rejects_a_chiefdom_whose_district_does_not_exist():
    """A dangling parent breaks every roll-up from chiefdom to district, which
    is how every published statistic gets aggregated."""
    c = good_collections()
    c["ADM3"]["features"][7]["properties"]["parent"] = "NOT-A-DISTRICT"
    assert any("no parent in ADM2" in p for p in fa.validate(c))


def test_rejects_a_feature_with_no_geometry():
    c = good_collections()
    c["ADM1"]["features"][0]["geometry"] = None
    assert any("no geometry" in p for p in fa.validate(c))


# --- the service client -----------------------------------------------------


def test_discovers_layer_ids_by_name_not_by_position(monkeypatch):
    """ArcGIS layer ordering is not guaranteed. Reading the ids rather than
    assuming 0/1/2 is the difference between provinces and chiefdoms being
    swapped silently."""
    monkeypatch.setattr(fa, "get_json", lambda url: {
        "layers": [
            {"id": 7, "name": "Sierra Leone ADM3 Chiefdoms"},
            {"id": 3, "name": "Sierra Leone ADM1 Provinces"},
            {"id": 5, "name": "Sierra Leone ADM2 Districts"},
        ]
    })
    assert fa.discover_layers() == {"ADM1": 3, "ADM2": 5, "ADM3": 7}


def test_discovery_fails_loudly_when_a_level_is_absent(monkeypatch):
    monkeypatch.setattr(fa, "get_json", lambda url: {
        "layers": [{"id": 0, "name": "ADM1"}, {"id": 1, "name": "ADM2"}]
    })
    with pytest.raises(RuntimeError, match="ADM3"):
        fa.discover_layers()


def test_pages_through_a_capped_service(monkeypatch):
    """Services cap a response and signal it by returning a full page. 190
    chiefdoms fits today, but the cliff should not exist."""
    monkeypatch.setattr(fa, "PAGE", 100)
    calls: list[int] = []

    def fake(url: str) -> dict:
        offset = int(url.split("resultOffset=")[1].split("&")[0])
        calls.append(offset)
        remaining = max(0, 250 - offset)
        n = min(100, remaining)
        return {"features": [arcgis_feature(3, f"C{offset + i}", "x", "SL01") for i in range(n)]}

    monkeypatch.setattr(fa, "get_json", fake)
    assert len(fa.fetch_layer(0)) == 250
    assert calls == [0, 100, 200]


def test_surfaces_a_service_error_rather_than_returning_nothing(monkeypatch):
    monkeypatch.setattr(fa, "get_json", lambda url: {"error": {"code": 500, "message": "boom"}})
    with pytest.raises(RuntimeError, match="feature service error"):
        fa.fetch_layer(0)


# --- manifest update (ROADMAP 1.5) -----------------------------------------


def test_landing_codab_clears_the_manifest_blocker(monkeypatch, tmp_path, manifest):
    """Clearing the blocker is part of landing the data, not a separate step
    someone has to remember afterwards."""
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    monkeypatch.setattr(fa, "DATA", tmp_path)

    fa.update_manifest(good_collections(), {"source": "OCHA COD-AB", "vintage": "post-2017"})

    admin = json.loads(path.read_text())["admin"]
    assert admin["status"] == "ok"
    assert "blocker" not in admin
    assert [lvl["count"] for lvl in admin["levels"]] == [5, 16, 190]


def test_the_fallback_source_leaves_the_blocker_in_place(monkeypatch, tmp_path, manifest):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    monkeypatch.setattr(fa, "DATA", tmp_path)

    c = good_collections()
    c["ADM2"]["features"] = c["ADM2"]["features"][:14]
    fa.update_manifest(c, {"source": "geoBoundaries gbOpen SLE", "vintage": "pre-2017"})

    admin = json.loads(path.read_text())["admin"]
    assert admin["status"] == "blocked"
    assert [lvl["count"] for lvl in admin["levels"]] == [5, 14, 190]
