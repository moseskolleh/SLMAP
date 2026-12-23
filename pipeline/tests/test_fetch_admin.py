"""The COD-AB fetcher. ROADMAP 1.1.

Nothing here touches the network. The archives are synthetic, which is the
point: what needs proving is that the script correctly *rejects* a bad
boundary set, lands the one it is given faithfully, and blocks the level that
has not earned publication. The failure paths are the ones that would
otherwise never be exercised until the day they mattered.
"""
import hashlib
import io
import json
import zipfile

import boundaries.fetch_admin as fa
import pytest

# --- fixtures ---------------------------------------------------------------

SQUARE = {"type": "Polygon", "coordinates": [[[-13, 8], [-12, 8], [-12, 9], [-13, 9], [-13, 8]]]}

PROVINCES = [
    ("SL01", "Eastern"), ("SL02", "Northern"), ("SL03", "Southern"),
    ("SL04", "Western"), ("SL05", "North Western"),
]
DISTRICTS = [
    ("SL0101", "Kailahun", "SL01"), ("SL0102", "Kenema", "SL01"), ("SL0103", "Kono", "SL01"),
    ("SL0201", "Bombali", "SL02"), ("SL0203", "Koinadugu", "SL02"),
    ("SL0205", "Tonkolili", "SL02"), ("SL0206", "Fabala", "SL02"),
    ("SL0301", "Bo", "SL03"), ("SL0302", "Bonthe", "SL03"), ("SL0303", "Moyamba", "SL03"),
    ("SL0304", "Pujehun", "SL03"), ("SL0401", "Western Area Rural", "SL04"),
    ("SL0402", "Western Area Urban", "SL04"), ("SL0501", "Kambia", "SL05"),
    ("SL0502", "Karene", "SL05"), ("SL0503", "Port Loko", "SL05"),
]


def hdx_feature(level: int, pcode: str, name: str, parent: str | None, geom=SQUARE) -> dict:
    """What the HDX COD-AB GeoJSON actually carries: lower-case adm{n}_pcode /
    adm{n}_name, plus a pile of language and date columns."""
    props = {
        f"adm{level}_pcode": pcode, f"adm{level}_name": name, f"adm{level}_name1": None,
        "adm0_pcode": "SL", "adm0_name": "Sierra Leone", "version": "v02",
    }
    if parent:
        props[f"adm{level - 1}_pcode"] = parent
    return {"type": "Feature", "properties": props, "geometry": geom}


def raw_set(chiefdoms: int = 167) -> dict[str, list[dict]]:
    return {
        "ADM1": [hdx_feature(1, p, n, None) for p, n in PROVINCES],
        "ADM2": [hdx_feature(2, p, n, par) for p, n, par in DISTRICTS],
        "ADM3": [
            hdx_feature(3, f"{DISTRICTS[i % 16][0]}{i:02d}", f"Chiefdom {i}", DISTRICTS[i % 16][0])
            for i in range(chiefdoms)
        ],
    }


def collections_of(raw) -> dict[str, dict]:
    return fa.build(raw)


def archive(raw: dict[str, list[dict]], extra: dict[str, bytes] | None = None) -> bytes:
    """A zip laid out like HDX's sle_admin_boundaries.geojson.zip, including
    the edge-matched decoys that must never be read."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for level, feats in raw.items():
            n = level[-1]
            fc = json.dumps({"type": "FeatureCollection", "features": feats})
            z.writestr(f"sle_admin{n}.geojson", fc)
            z.writestr(f"sle_admin{n}_em.geojson", json.dumps(
                {"type": "FeatureCollection", "features": feats[:1]}
            ))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


# --- normalisation ----------------------------------------------------------


def test_normalise_keeps_the_pcode_and_the_parent():
    f = fa.normalise(hdx_feature(2, "SL0502", "Karene", "SL05"), "ADM2")
    assert f["properties"] == {
        "pcode": "SL0502", "name": "Karene", "parent": "SL05", "level": "adm2"
    }


def test_normalise_has_no_parent_at_adm1():
    f = fa.normalise(hdx_feature(1, "SL05", "North Western", None), "ADM1")
    assert f["properties"]["parent"] is None


def test_normalise_accepts_the_older_column_names():
    for props in (
        {"ADM2_PCODE": "SL0502", "ADM2_EN": "Karene", "ADM1_PCODE": "SL05"},
        {"admin2Pcode": "SL0502", "admin2Name_en": "Karene", "admin1Pcode": "SL05"},
    ):
        f = fa.normalise({"type": "Feature", "properties": props, "geometry": SQUARE}, "ADM2")
        assert (f["properties"]["pcode"], f["properties"]["parent"]) == ("SL0502", "SL05")


def test_normalise_refuses_a_feature_with_no_pcode():
    """A name is not a key. A file with no p-codes cannot be joined to
    anything and must not be written."""
    bad = {"type": "Feature", "properties": {"adm2_name": "Karene"}, "geometry": SQUARE}
    with pytest.raises(RuntimeError, match="no p-code"):
        fa.normalise(bad, "ADM2")


def test_fabala_is_corrected_to_falaba_and_the_source_spelling_kept():
    f = fa.normalise(hdx_feature(2, "SL0206", "Fabala", "SL02"), "ADM2")
    assert f["properties"]["name"] == "Falaba"
    assert f["properties"]["source_name"] == "Fabala"


def test_a_correction_only_touches_the_pcode_it_was_written_for():
    """Keyed by p-code so it cannot rename some other unit that happens to
    share the misspelling — a chiefdom, say."""
    f = fa.normalise(hdx_feature(3, "SL020601", "Fabala", "SL0206"), "ADM3")
    assert f["properties"]["name"] == "Fabala"
    assert "source_name" not in f["properties"]


def test_a_correction_is_a_no_op_once_upstream_fixes_the_name():
    f = fa.normalise(hdx_feature(2, "SL0206", "Falaba", "SL02"), "ADM2")
    assert f["properties"]["name"] == "Falaba"
    assert "source_name" not in f["properties"]
    c = {"ADM2": {"features": [f]}}
    assert fa.stale_corrections(c) == ["SL0206: source now says 'Falaba', not 'Fabala'"]


def test_coordinates_are_rounded_to_six_decimals():
    geom = {"type": "Polygon", "coordinates": [[
        [-13.123456789012345, 8.987654321098765], [-12.0, 8.0], [-12.0, 9.0],
        [-13.123456789012345, 8.987654321098765],
    ]]}
    ring = fa.round_geometry(geom)["coordinates"][0]
    assert ring[0] == [-13.123457, 8.987654]


def test_rounding_removes_the_zero_length_edges_it_creates():
    geom = {"type": "Polygon", "coordinates": [[
        [-13.0, 8.0], [-13.00000001, 8.00000001], [-12.0, 8.0], [-12.0, 9.0], [-13.0, 8.0],
    ]]}
    ring = fa.round_geometry(geom)["coordinates"][0]
    assert ring == [[-13.0, 8.0], [-12.0, 8.0], [-12.0, 9.0], [-13.0, 8.0]]


def test_rounding_keeps_multipolygon_structure():
    geom = {"type": "MultiPolygon", "coordinates": [SQUARE["coordinates"], SQUARE["coordinates"]]}
    out = fa.round_geometry(geom)
    assert out["type"] == "MultiPolygon"
    assert len(out["coordinates"]) == 2


def test_a_ring_collapsed_by_rounding_is_degenerate():
    sliver = {"type": "Polygon", "coordinates": [[[-13.0, 8.0], [-13.0, 8.0000001], [-13.0, 8.0]]]}
    assert fa.degenerate(fa.round_geometry(sliver))
    assert not fa.degenerate(SQUARE)


def test_a_ring_flattened_to_zero_area_is_degenerate():
    """Four closed positions, but rounding has put the third vertex on the
    line through the other two. The first review's case: a count of positions
    alone let this through."""
    sliver = {"type": "Polygon", "coordinates": [[
        [-11.0, 8.0], [-10.99, 8.0], [-10.995, 8.0000004], [-11.0, 8.0],
    ]]}
    ring = sliver["coordinates"][0]
    real_area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:], strict=False))
    assert real_area != 0  # a real, if thin, triangle before rounding
    assert fa.degenerate(fa.round_geometry(sliver))


def test_a_ring_that_doubles_back_on_itself_is_degenerate():
    back_and_forth = {"type": "Polygon", "coordinates": [[
        [-11.0, 8.0], [-10.0, 8.0], [-11.0, 8.0], [-10.0, 8.0], [-11.0, 8.0],
    ]]}
    assert fa.degenerate(back_and_forth)


@pytest.mark.parametrize(
    "geom",
    [{"type": "Polygon", "coordinates": []}, {"type": "MultiPolygon", "coordinates": [[]]}],
)
def test_a_polygon_with_no_rings_is_degenerate(geom):
    assert fa.degenerate(geom)


# --- validation -------------------------------------------------------------


def test_the_current_cod_ab_lands_with_chiefdoms_blocked():
    """5 / 16 / 167: provinces and districts current, chiefdoms not."""
    problems, blocked = fa.validate(collections_of(raw_set()))
    assert problems == []
    assert set(blocked) == {"ADM3"}
    assert "190" in blocked["ADM3"]


def test_the_reason_given_to_readers_is_true_of_the_file_that_landed():
    """The reason is on the map. The one written for COD-AB v02 says its third
    level is the 149 pre-2017 chiefdoms; a release with 209 units there is not
    that, and must not be described as if it were."""
    _, known = fa.validate(collections_of(raw_set(chiefdoms=167)))
    assert known["ADM3"] == fa.MAY_LAND_BLOCKED["ADM3"]

    _, other = fa.validate(collections_of(raw_set(chiefdoms=209)))
    assert "209 units" in other["ADM3"]
    assert "149" not in other["ADM3"]
    assert "190" in other["ADM3"]


def test_a_cod_ab_with_all_190_chiefdoms_lands_unblocked():
    """The blocked state follows the count, not a flag. No code change is
    needed the day upstream catches up."""
    problems, blocked = fa.validate(collections_of(raw_set(chiefdoms=190)))
    assert problems == []
    assert blocked == {}


def test_rejects_the_pre_2017_districts():
    raw = raw_set()
    new = ("SL0206", "SL0502")
    raw["ADM2"] = [f for f in raw["ADM2"] if f["properties"]["adm2_pcode"] not in new]
    raw["ADM3"] = [f for f in raw["ADM3"] if f["properties"]["adm2_pcode"] not in new]
    problems, _ = fa.validate(collections_of(raw))
    assert "ADM2: got 14 features, expected 16" in problems


def test_rejects_the_right_count_of_the_wrong_units():
    """Counting alone would accept sixteen districts that are not Sierra
    Leone's sixteen."""
    raw = raw_set()
    raw["ADM2"][6] = hdx_feature(2, "SL0206", "Koinadugu North", "SL02")
    problems, _ = fa.validate(collections_of(raw))
    assert any("'Falaba'" in p for p in problems)


def test_rejects_a_missing_north_west_province():
    raw = raw_set()
    raw["ADM1"][4] = hdx_feature(1, "SL05", "Northern Two", None)
    problems, _ = fa.validate(collections_of(raw))
    assert any("'North West'" in p for p in problems)


def test_rejects_duplicate_pcodes():
    raw = raw_set()
    raw["ADM2"][1] = hdx_feature(2, "SL0101", "Kenema", "SL01")
    problems, _ = fa.validate(collections_of(raw))
    assert any("duplicate p-codes ['SL0101']" in p for p in problems)


def test_rejects_a_chiefdom_whose_district_does_not_exist():
    raw = raw_set()
    raw["ADM3"][0] = hdx_feature(3, "SL999901", "Nowhere", "SL9999")
    problems, _ = fa.validate(collections_of(raw))
    assert any("ADM3: 1 units have no parent in ADM2" in p for p in problems)


def test_rejects_a_feature_with_no_geometry():
    raw = raw_set()
    raw["ADM2"][0] = hdx_feature(2, "SL0101", "Kailahun", "SL01", geom=None)
    problems, _ = fa.validate(collections_of(raw))
    assert "ADM2: some features have no geometry" in problems


def test_a_chiefdom_file_with_too_few_units_is_refused_not_landed_blocked():
    """Fewer than the 149 pre-2017 chiefdoms is a broken file, not an older
    vintage. An empty member must not pass as "the old chiefdoms"."""
    for n in (0, 148):
        problems, blocked = fa.validate(collections_of(raw_set(chiefdoms=n)))
        assert f"ADM3: got {n} features, expected 190" in problems, n
        assert "ADM3" not in blocked


def test_rejects_a_unit_rounding_has_collapsed():
    raw = raw_set()
    sliver = {"type": "Polygon", "coordinates": [[[-13.0, 8.0], [-13.0, 8.0000001], [-13.0, 8.0]]]}
    raw["ADM2"][0] = hdx_feature(2, "SL0101", "Kailahun", "SL01", geom=sliver)
    problems, _ = fa.validate(collections_of(raw))
    assert any("collapsed by rounding" in p and "SL0101" in p for p in problems)


# --- the archive ------------------------------------------------------------


def test_reads_the_authoritative_files_not_the_edge_matched_ones():
    """OCHA: the _em files do not replace the authoritative set. The decoys in
    the fixture hold one feature each, so reading them would show."""
    raw = fa.read_archive(archive(raw_set()))
    assert [len(raw[lvl]) for lvl in ("ADM1", "ADM2", "ADM3")] == [5, 16, 167]


def test_an_archive_missing_a_level_is_refused():
    raw = raw_set()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("sle_admin1.geojson", json.dumps({"features": raw["ADM1"]}))
    with pytest.raises(RuntimeError, match="admin2"):
        fa.read_archive(buf.getvalue())


@pytest.mark.parametrize(
    "member",
    [{"error": "not found"}, [], {"type": "FeatureCollection"}, {"features": "none"}],
)
def test_an_archive_member_that_is_not_a_feature_collection_is_refused(member):
    raw = raw_set()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("sle_admin1.geojson", json.dumps({"features": raw["ADM1"]}))
        z.writestr("sle_admin2.geojson", json.dumps({"features": raw["ADM2"]}))
        z.writestr("sle_admin3.geojson", json.dumps(member))
    with pytest.raises(RuntimeError, match="not a GeoJSON FeatureCollection"):
        fa.read_archive(buf.getvalue())


def test_something_that_is_not_a_zip_is_refused():
    with pytest.raises(RuntimeError, match="not a zip"):
        fa.read_archive(b"<html>an error page from a proxy</html>")


def test_finds_the_one_geojson_bundle_among_the_resources():
    pkg = {"resources": [
        {"name": "sle_admin_boundaries.gdb.zip", "url": "https://x/sle_admin_boundaries.gdb.zip"},
        {"name": "sle_admin_boundaries.geojson.zip", "url": "https://x/sle_admin_boundaries.geojson.zip"},
        {"name": "sle_admin_boundaries.xlsx", "url": "https://x/sle_admin_boundaries.xlsx"},
    ]}
    assert fa.find_archive(pkg)["name"] == "sle_admin_boundaries.geojson.zip"


@pytest.mark.parametrize("n", [0, 2])
def test_refuses_to_guess_when_the_bundle_is_ambiguous_or_absent(n):
    pkg = {"resources": [{"name": f"r{i}", "url": f"https://x/{i}.geojson.zip"} for i in range(n)]}
    with pytest.raises(RuntimeError, match="exactly one"):
        fa.find_archive(pkg)


def test_fetch_hdx_records_where_the_bytes_came_from(monkeypatch):
    blob = archive(raw_set())
    pkg = {"success": True, "result": {
        "title": "Sierra Leone - Subnational Administrative Boundaries", "name": "cod-ab-sle",
        "metadata_modified": "2026-11-23T09:39:04", "dataset_source": "Government of Sierra Leone",
        "license_title": "CC BY-IGO",
        "resources": [
            {"name": "b.geojson.zip", "url": "https://h/b.geojson.zip", "last_modified": "x"}
        ],
    }}
    monkeypatch.setattr(fa, "get_json", lambda url: pkg)
    monkeypatch.setattr(fa, "get", lambda url: blob)
    got, source = fa.fetch_hdx()
    assert got == blob
    assert source["resource_url"] == "https://h/b.geojson.zip"
    assert source["dataset_source"] == "Government of Sierra Leone"


def test_fetch_hdx_surfaces_an_api_error(monkeypatch):
    monkeypatch.setattr(fa, "get_json", lambda url: {"success": False, "error": {"message": "no"}})
    with pytest.raises(RuntimeError, match="HDX refused"):
        fa.fetch_hdx()


# --- landing ----------------------------------------------------------------


@pytest.fixture
def data_dir(tmp_path, monkeypatch, manifest):
    """A throwaway data/ holding a copy of the committed manifest."""
    d = tmp_path / "data"
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(fa, "DATA", d)
    return d


def run(monkeypatch, *argv) -> int:
    monkeypatch.setattr("sys.argv", ["fetch_admin.py", *argv])
    return fa.main()


def test_landing_sets_each_level_status_in_the_manifest(monkeypatch, tmp_path, data_dir):
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(archive(raw_set()))
    assert run(monkeypatch, "--from-file", str(z), "--write-manifest") == 0

    admin = json.loads((data_dir / "manifest.json").read_text())["admin"]
    by_id = {lvl["id"]: lvl for lvl in admin["levels"]}
    assert (by_id["adm1"]["status"], by_id["adm2"]["status"]) == ("ok", "ok")
    assert by_id["adm3"]["status"] == "blocked"
    assert "190" in by_id["adm3"]["blocker"]
    assert [by_id[i]["count"] for i in ("adm1", "adm2", "adm3")] == [5, 16, 167]
    assert admin["status"] == "ok"
    assert "blocker" not in admin
    assert admin["licence"] == "CC BY-IGO"


def test_landing_all_190_clears_every_blocker(monkeypatch, tmp_path, data_dir):
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(archive(raw_set(chiefdoms=190)))
    assert run(monkeypatch, "--from-file", str(z), "--write-manifest") == 0
    admin = json.loads((data_dir / "manifest.json").read_text())["admin"]
    assert all(lvl["status"] == "ok" and "blocker" not in lvl for lvl in admin["levels"])
    assert admin["vintage"] == "post-2017"


def test_landing_writes_provenance_that_pins_the_exact_file(monkeypatch, tmp_path, data_dir):
    blob = archive(raw_set())
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(blob)
    assert run(monkeypatch, "--from-file", str(z)) == 0

    prov = json.loads((data_dir / "boundaries-provenance.json").read_text())
    assert prov["sha256"] == hashlib.sha256(blob).hexdigest()
    assert prov["counts"] == {"ADM1": 5, "ADM2": 16, "ADM3": 167}
    assert prov["name_corrections"] == [
        {"pcode": "SL0206", "source": "Fabala", "corrected": "Falaba"}
    ]
    assert prov["version"] == "v02"
    adm2 = json.loads((data_dir / "sle-adm2.geojson").read_text())
    assert {f["properties"]["name"] for f in adm2["features"]} >= {"Falaba", "Karene"}


def test_a_changed_source_file_is_reported(monkeypatch, tmp_path, data_dir, capsys):
    """HDX is versioned by date, not pinned by URL. A different file from last
    time is not refused, but it is never silent."""
    (data_dir / "boundaries-provenance.json").write_text(json.dumps({"sha256": "0" * 64}))
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(archive(raw_set()))
    assert run(monkeypatch, "--from-file", str(z)) == 0
    assert "the source file has changed since the last landing" in capsys.readouterr().out


def test_the_same_source_file_is_not_reported_as_changed(data_dir):
    (data_dir / "boundaries-provenance.json").write_text(json.dumps({"sha256": "a" * 64}))
    assert fa.source_changed("a" * 64) is None
    assert fa.source_changed("b" * 64) == "a" * 64


def test_a_first_landing_has_nothing_to_compare_with(data_dir):
    assert fa.source_changed("a" * 64) is None


def test_a_rejected_set_writes_nothing(monkeypatch, tmp_path, data_dir):
    raw = raw_set()
    raw["ADM2"] = raw["ADM2"][:14]
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(archive(raw))
    before = (data_dir / "manifest.json").read_bytes()

    assert run(monkeypatch, "--from-file", str(z), "--write-manifest") == 2
    assert not (data_dir / "sle-adm2.geojson").exists()
    assert not (data_dir / "boundaries-provenance.json").exists()
    assert (data_dir / "manifest.json").read_bytes() == before


def test_an_unreadable_file_fails_cleanly(monkeypatch, tmp_path, data_dir):
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(b"not a zip")
    assert run(monkeypatch, "--from-file", str(z)) == 1
    assert not (data_dir / "sle-adm1.geojson").exists()


def renumbered(raw: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """The same units under a new numbering, as HDX published on 18 December
    2026: SL0206 became SLE.002.004, and so on at every level. That release
    spells Falaba correctly."""
    out: dict[str, list[dict]] = {}
    for level, feats in raw.items():
        n = int(level[-1])
        out[level] = []
        for f in feats:
            props = dict(f["properties"])
            for i in range(1, n + 1):
                if f"adm{i}_pcode" in props:
                    props[f"adm{i}_pcode"] = props[f"adm{i}_pcode"].replace("SL", "SLE.")
            if props[f"adm{n}_name"] == "Fabala":
                props[f"adm{n}_name"] = "Falaba"
            out[level].append({**f, "properties": props})
    return out


def test_a_file_that_renumbers_the_units_is_refused(monkeypatch, tmp_path, data_dir, capsys):
    """Every structural check passes on it: 5, 16, unique codes, sound parents.
    The only thing wrong is that nothing keyed on the old codes would match."""
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(archive(raw_set()))
    assert run(monkeypatch, "--from-file", str(z), "--write-manifest") == 0
    before = {p.name: p.read_bytes() for p in data_dir.iterdir()}

    z.write_bytes(archive(renumbered(raw_set())))
    assert fa.validate(collections_of(renumbered(raw_set())))[0] == []
    assert run(monkeypatch, "--from-file", str(z), "--write-manifest") == 2
    err = capsys.readouterr().err
    assert "P-CODES WOULD CHANGE" in err
    assert "ADM2: 16 units" in err
    assert {p.name: p.read_bytes() for p in data_dir.iterdir()} == before


def test_new_pcodes_land_only_when_asked_for(monkeypatch, tmp_path, data_dir, capsys):
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(archive(raw_set()))
    assert run(monkeypatch, "--from-file", str(z)) == 0

    z.write_bytes(archive(renumbered(raw_set())))
    assert run(monkeypatch, "--from-file", str(z), "--accept-new-pcodes") == 0
    assert "p-codes dropped, as asked" in capsys.readouterr().out
    adm2 = json.loads((data_dir / "sle-adm2.geojson").read_text())
    assert "SLE.0206" in {f["properties"]["pcode"] for f in adm2["features"]}


def test_a_first_landing_has_no_pcodes_to_lose(data_dir):
    assert fa.lost_pcodes(collections_of(raw_set())) == {}


def test_units_added_by_a_later_file_are_not_a_loss(monkeypatch, tmp_path, data_dir):
    """The day a file adds the missing chiefdoms, keeping the codes there
    already, it lands with no flag."""
    z = tmp_path / "b.geojson.zip"
    z.write_bytes(archive(raw_set(chiefdoms=167)))
    assert run(monkeypatch, "--from-file", str(z)) == 0
    assert fa.lost_pcodes(collections_of(raw_set(chiefdoms=190))) == {}
