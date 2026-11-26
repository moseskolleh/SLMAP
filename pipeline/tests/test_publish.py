"""publish.py is the only thing that touches both sides of the contract.
ROADMAP 0.4, 0.9, 2.2, 3.6, 7.4.

The important behaviour is not that it uploads — it is what it refuses to do:
promote a layer to `ready` that has not earned it, write a manifest that does
not validate, publish tiles the legend does not describe, and change the
bytes under a key a reader may be part-way through.

Light tier: real runs go to fakes.FakeS3 through a patched r2.client, and
boto3 is never imported. Downloads are COGs, which need GDAL to read, so here
their tags come from a patched cog_tags; geo/test_publish_cog.py reads real
ones.
"""
import builtins
import hashlib
import json
import re
import sys
from datetime import UTC, datetime

import config as C
import fakes
import palettes as P
import publish
import pytest
import r2

SOURCE = "cd" * 32  # the data digest the fake tiles say they were rendered from
PERIOD = "2015-01_2026-10"
FLOOD = "flood-frequency"
HEX16 = re.compile(r"^[0-9a-f]{16}$")


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    """Point config at a throwaway pipeline/out/."""
    d = tmp_path / "out"
    d.mkdir()
    monkeypatch.setattr(C, "OUT", d)
    return d


def artefact(d, name: str, size: int = 1024):
    p = d / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\0" * size)
    return p


def layer_of(m: dict, lid: str) -> dict:
    return next(l for l in m["layers"] if l["id"] == lid)


def tiles(d, m: dict, lid: str = FLOOD, *, name: str | None = None, **over):
    """Tiles as the tiler writes them for this layer of manifest `m`: its
    render contract, its unit, its id. `over` replaces any of those."""
    layer = layer_of(m, lid)
    args = {
        "layer_id": lid,
        "render": P.render_contract(layer["palette"], layer["domain"]),
        "unit": layer["unit"],
        "source_sha256": SOURCE,
        "period": PERIOD,
    }
    return fakes.fake_pmtiles(d / (name or f"{lid}.pmtiles"), **{**args, **over})


def good_tags(lid: str = FLOOD, **over) -> dict:
    return {"SLMAP_LAYER_ID": lid, "SLMAP_LICENCE": C.DATA_LICENCE,
            "SLMAP_SOURCE_SHA256": SOURCE, **over}


@pytest.fixture
def cog(monkeypatch):
    """A download whose tags say what cog_tags is set to return. The light
    tier has no GDAL to read a real COG's tags."""
    tags = good_tags()
    monkeypatch.setattr(publish, "cog_tags", lambda path: dict(tags))
    return tags


def no_import(monkeypatch, *names: str):
    """Fail the test if any of these modules is imported, even one already in
    sys.modules: an `import` statement still goes through __import__."""
    real_import = builtins.__import__

    def guarded(name, *a, **k):
        root = name.partition(".")[0]
        assert root not in names, f"{name} was imported"
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", guarded)


@pytest.fixture
def live(tmp_path, monkeypatch):
    """A real run, configured, against an in-memory R2. The manifest it reads
    and writes is a copy, never data/manifest.json."""
    s3 = fakes.FakeS3(bucket="slmap-data")
    copy = tmp_path / "manifest.json"
    copy.write_bytes(C.MANIFEST.read_bytes())
    monkeypatch.setattr(C, "MANIFEST", copy)
    monkeypatch.setattr(C, "CDN_BASE", "https://data.salone.test")
    monkeypatch.setattr(C, "R2_ENDPOINT", "https://account.r2.test")
    monkeypatch.setattr(C, "R2_BUCKET", "slmap-data")
    monkeypatch.setattr(r2, "client", lambda: s3)
    no_import(monkeypatch, "boto3", "botocore", "rasterio")
    return s3


def sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def published(s3: fakes.FakeS3) -> dict:
    return json.loads(s3.objects["manifest.json"].body)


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


@pytest.mark.parametrize(
    ("rel", "role"),
    [
        ("flood-frequency.pmtiles", "layer:flood-frequency"),
        ("downloads/flood-frequency.tif", "download:flood-frequency"),
        ("terrain-susceptibility.pmtiles", "layer:terrain-susceptibility"),
        ("stats.geojson", "stats"),
        ("downloads/unknown.tif", "orphan"),
        ("notes/readme.txt", "orphan"),
        ("flood-frequency.tif", "error"),
        ("flood-frequency.tiff", "error"),
        ("flood-frequency.png", "error"),
        ("sub/flood-frequency.pmtiles", "error"),
        ("downloads/flood-frequency.png", "error"),
        ("downloads/flood-frequency.pmtiles", "error"),
        ("downloads/stats.json", "error"),
        (".cache/flood-frequency.pmtiles", "skipped"),
        ("downloads/.flood-frequency.tif", "skipped"),
    ],
)
def test_the_role_of_a_file_is_its_name_and_its_place(manifest, out_dir, rel, role):
    """Tiles at the top, downloads in downloads/. A file named for a layer
    anywhere else was meant for that layer and would silently not ship, so
    it is an error, not an orphan."""
    artefact(out_dir, rel)
    if role == "error":
        with pytest.raises(publish.ArtefactError, match=re.escape(rel)):
            publish.discover(manifest)
        return
    matched, orphans = publish.discover(manifest)
    if role == "skipped":
        assert (matched, orphans) == ([], [])
    elif role == "orphan":
        assert matched == [] and [p.relative_to(out_dir).as_posix() for p in orphans] == [rel]
    else:
        assert [(key, target) for _p, key, target in matched] == [(rel, role)]
        assert orphans == []


def test_a_geotiff_beside_the_tiles_is_refused_not_made_the_layer_url(manifest, out_dir):
    """The bug this layout exists to fix. Matched by stem, both files were
    `layer:flood-frequency`; sorted last, the .tif won, and MapView would
    have asked pmtiles:// for a GeoTIFF."""
    tiles(out_dir, manifest)
    artefact(out_dir, "flood-frequency.tif")
    with pytest.raises(publish.ArtefactError, match="flood-frequency.tif is named for layer"):
        publish.discover(manifest)


def test_keys_keep_their_directory(manifest, out_dir):
    """Keys were file names, so out/x/flood-frequency.pmtiles would have
    overwritten the real one at the bucket root."""
    tiles(out_dir, manifest)
    artefact(out_dir, "downloads/flood-frequency.tif")
    matched, _ = publish.discover(manifest)
    assert sorted(key for _p, key, _t in matched) == [
        "downloads/flood-frequency.tif", "flood-frequency.pmtiles"]


def test_two_files_for_one_target_are_refused(manifest, out_dir):
    for name in ("stats.json", "stats.geojson"):
        artefact(out_dir, name)
    with pytest.raises(publish.ArtefactError, match="both for stats"):
        publish.discover(manifest)


def test_every_misplaced_file_is_reported_at_once(manifest, out_dir):
    for name in ("flood-frequency.tif", "sub/terrain-susceptibility.pmtiles"):
        artefact(out_dir, name)
    with pytest.raises(publish.ArtefactError) as e:
        publish.discover(manifest)
    assert len(e.value.problems) == 2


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




# --- the artefacts are checked before anything is uploaded ------------------


def refused(m, out_dir) -> list[str]:
    with pytest.raises(publish.ArtefactError) as e:
        publish.check_artefacts(m, publish.discover(m)[0])
    return e.value.problems


def test_tiles_rendered_under_the_manifest_legend_pass(manifest, out_dir):
    tiles(out_dir, manifest)
    checked = publish.check_artefacts(manifest, publish.discover(manifest)[0])
    assert checked[FLOOD]["source_sha256"] == SOURCE


def test_a_zero_byte_archive_is_refused(manifest, out_dir):
    """What the old dry-run tests published without complaint."""
    artefact(out_dir, "flood-frequency.pmtiles", size=0)
    assert any("0 bytes" in p for p in refused(manifest, out_dir))


def test_tiles_rendered_with_another_domain_are_refused(manifest, out_dir):
    """The manifest domain edited to [0, 50] after the tiles were rendered on
    [0, 100]: the legend would put 50% where the tiles have 100%."""
    tiles(out_dir, manifest)
    m = json.loads(json.dumps(manifest))
    layer_of(m, FLOOD)["domain"] = [0, 50]
    [problem] = refused(m, out_dir)
    assert "tiles were rendered with" in problem and "the manifest legend says" in problem
    assert '"domain": [0, 100]' in problem and '"domain": [0, 50]' in problem


def test_tiles_rendered_with_another_ramp_are_refused(manifest, out_dir):
    """A stop edited in data/palettes.json changes the render contract too."""
    render = P.render_contract("water", [0, 100])
    render["stops"] = [*render["stops"][:-1], "#000000"]
    tiles(out_dir, manifest, render=render)
    assert any("tiles were rendered with" in p for p in refused(manifest, out_dir))


def test_tiles_with_another_unit_are_refused(manifest, out_dir):
    """The x100 from a 0-1 fraction to '% of observations' is display
    scaling; tiles rendered as a fraction must not ship under a % legend."""
    tiles(out_dir, manifest, unit="fraction of observations")
    [problem] = refused(manifest, out_dir)
    assert "tiles were rendered with unit 'fraction of observations'" in problem


def test_tiles_for_another_layer_are_refused(manifest, out_dir):
    tiles(out_dir, manifest, layer_id="terrain-susceptibility")
    assert any("rendered for layer 'terrain-susceptibility'" in p
               for p in refused(manifest, out_dir))


def test_raster_tiles_must_be_png(manifest, out_dir):
    tiles(out_dir, manifest, tile_type=4)
    assert any("its tiles are WebP, not PNG" in p for p in refused(manifest, out_dir))


def test_a_raster_layer_with_no_legend_cannot_have_its_tiles_checked(manifest, out_dir):
    """Without a palette the Legend falls back to water on [0, 1], describing
    tiles nobody rendered. Refuse rather than fall back."""
    tiles(out_dir, manifest)
    m = json.loads(json.dumps(manifest))
    del layer_of(m, FLOOD)["palette"]
    assert any("no legend its tiles can be checked against" in p for p in refused(m, out_dir))


def test_a_vector_layers_tiles_need_only_parse(manifest, out_dir):
    """There is no legend contract for vector tiles yet; they must still be
    a PMTiles archive."""
    fakes.fake_pmtiles(out_dir / "population-exposure.pmtiles", layer_id="x", render={},
                       unit="x", source_sha256="0" * 64, period="p", tile_type=1)
    assert publish.check_artefacts(manifest, publish.discover(manifest)[0]) == {}


def test_a_layer_listed_twice_is_refused(manifest, out_dir, live, capsys):
    """The tiles were checked against the last entry with the id and their
    url written into both, while the app's Legend (getLayer, the first entry)
    drew the first entry's domain over them. Here the first copy says
    [0, 50] and the tiles were rendered on [0, 100]."""
    m = json.loads(C.MANIFEST.read_text())
    m["layers"].append(json.loads(json.dumps(layer_of(m, FLOOD))))
    layer_of(m, FLOOD)["domain"] = [0, 50]
    C.MANIFEST.write_text(json.dumps(m, indent=2) + "\n")
    tiles(out_dir, manifest)
    before = C.MANIFEST.read_bytes()

    assert publish.main([]) == 4
    assert "lists layer 'flood-frequency' more than once" in capsys.readouterr().err
    assert live.calls == []
    assert C.MANIFEST.read_bytes() == before


def test_an_oversized_artefact_is_refused(manifest, out_dir, monkeypatch):
    tiles(out_dir, manifest)
    monkeypatch.setattr(C, "MAX_ARTEFACT_BYTES", 100)
    assert any("over config.MAX_ARTEFACT_BYTES" in p for p in refused(manifest, out_dir))


def test_a_download_without_its_tiles_is_refused(manifest, out_dir):
    """Never publish a download the map does not show. Refused before its
    tags are read, so this needs no GDAL."""
    artefact(out_dir, "downloads/flood-frequency.tif")
    [problem] = refused(manifest, out_dir)
    assert "has no flood-frequency.pmtiles beside it" in problem


def test_a_cog_download_needs_a_raster_layer(manifest, out_dir, cog):
    fakes.fake_pmtiles(out_dir / "population-exposure.pmtiles", layer_id="x", render={},
                       unit="x", source_sha256="0" * 64, period="p", tile_type=1)
    artefact(out_dir, "downloads/population-exposure.tif")
    assert refused(manifest, out_dir) == [
        "downloads/population-exposure.tif is a COG, and population-exposure is a "
        "vector layer"]


@pytest.mark.parametrize(
    ("tag", "value", "says"),
    [
        ("SLMAP_SOURCE_SHA256", "ef" * 32, "the download and the map would not show the same"),
        ("SLMAP_LICENCE", "CC BY-NC 4.0", "licensed 'CC BY-NC 4.0' in its own tags"),
        ("SLMAP_LAYER_ID", "terrain-susceptibility", "says it is layer 'terrain-suscept"),
        ("SLMAP_LICENCE", None, "licensed None"),
    ],
)
def test_a_download_must_say_it_holds_the_numbers_the_map_draws(
        manifest, out_dir, cog, tag, value, says):
    tiles(out_dir, manifest)
    artefact(out_dir, "downloads/flood-frequency.tif")
    if value is None:
        del cog[tag]
    else:
        cog[tag] = value
    [problem] = refused(manifest, out_dir)
    assert says in problem


def test_a_download_whose_tags_agree_passes(manifest, out_dir, cog):
    tiles(out_dir, manifest)
    artefact(out_dir, "downloads/flood-frequency.tif")
    publish.check_artefacts(manifest, publish.discover(manifest)[0])


def test_tiles_that_do_not_name_their_source_cannot_vouch_for_a_download(
        manifest, out_dir, cog):
    """Otherwise a COG with no digest tag and tiles with none would agree."""
    tiles(out_dir, manifest, source_sha256=None)
    artefact(out_dir, "downloads/flood-frequency.tif")
    del cog["SLMAP_SOURCE_SHA256"]
    assert any("does not say which numbers it was rendered from" in p
               for p in refused(manifest, out_dir))


def test_a_period_that_cannot_name_a_file_is_refused(manifest, out_dir, cog):
    tiles(out_dir, manifest, period='2015"; evil=1')
    artefact(out_dir, "downloads/flood-frequency.tif")
    assert any("cannot name the download's file" in p for p in refused(manifest, out_dir))


def test_a_period_ending_in_a_newline_is_refused(manifest, out_dir, cog):
    """`$` matches before a trailing newline. Passed by the dry run, this
    period would have put a newline in the Content-Disposition header and
    failed the real run part-way through its uploads, not before them."""
    tiles(out_dir, manifest, period=PERIOD + "\n")
    artefact(out_dir, "downloads/flood-frequency.tif")
    assert any("cannot name the download's file" in p for p in refused(manifest, out_dir))


def test_a_source_digest_ending_in_a_newline_cannot_vouch_for_a_download(
        manifest, out_dir, cog):
    tiles(out_dir, manifest, source_sha256=SOURCE + "\n")
    artefact(out_dir, "downloads/flood-frequency.tif")
    cog["SLMAP_SOURCE_SHA256"] = SOURCE + "\n"
    assert any("does not say which numbers it was rendered from" in p
               for p in refused(manifest, out_dir))


# --- content-addressed keys ----------------------------------------------------


def test_content_keys_carry_the_digest_before_the_suffix():
    digest = hashlib.sha256(b"tiles").hexdigest()
    assert publish.content_key("flood-frequency.pmtiles", digest) == (
        f"flood-frequency.{digest[:16]}.pmtiles")
    assert publish.content_key("downloads/flood-frequency.tif", digest) == (
        f"downloads/flood-frequency.{digest[:16]}.tif")
    assert publish.content_key("stats.json", digest) == f"stats.{digest[:16]}.json"
    with pytest.raises(ValueError, match="not a lower-case hex sha256"):
        publish.content_key("stats.json", digest.upper())
    with pytest.raises(ValueError, match="not a lower-case hex sha256"):
        publish.content_key("stats.json", digest + "\n")


def test_a_dry_run_prints_the_real_keys(manifest, out_dir, capsys):
    """Hashed in the dry run too, so what it says is what a real run does."""
    path = tiles(out_dir, manifest)
    assert publish.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    key = f"flood-frequency.{sha(path)[:16]}.pmtiles"
    assert f"[dry] {key}" in out
    assert f"-> {C.CDN_BASE}/{key}" in out


# --- the dry run writes and uploads nothing --------------------------------


def test_dry_run_touches_nothing(manifest, out_dir, monkeypatch, capsys):
    tiles(out_dir, manifest)
    before = C.MANIFEST.read_bytes()
    monkeypatch.setattr("sys.argv", ["publish.py", "--dry-run"])

    assert publish.main() == 0
    assert C.MANIFEST.read_bytes() == before, "a dry run must not write the manifest"

    out = capsys.readouterr().out
    assert "[dry]" in out
    assert "nothing written, nothing uploaded" in out


def test_dry_run_never_builds_an_s3_client(manifest, out_dir, monkeypatch):
    """boto3 is imported inside r2.client() precisely so that a dry run never
    needs credentials, and rasterio only to read a download's tags. Prove it
    stays that way: tiles alone need neither."""
    tiles(out_dir, manifest)
    monkeypatch.setattr("sys.argv", ["publish.py", "--dry-run"])
    monkeypatch.setattr(r2, "client", lambda: pytest.fail("a dry run built an S3 client"))
    no_import(monkeypatch, "boto3", "botocore", "rasterio", "numpy")
    assert publish.main() == 0


def test_dry_run_explains_why_a_layer_is_held(manifest, out_dir, monkeypatch, capsys):
    tiles(out_dir, manifest)
    monkeypatch.setattr("sys.argv", ["publish.py", "--dry-run"])
    publish.main()
    out = capsys.readouterr().out
    assert "HELD at pending: flood-frequency" in out
    assert "citation" in out


def test_refused_artefacts_exit_4_before_any_upload(manifest, out_dir, live, capsys):
    tiles(out_dir, manifest)
    artefact(out_dir, "flood-frequency.tif")
    before = C.MANIFEST.read_bytes()
    assert publish.main([]) == 4
    assert live.calls == []
    assert C.MANIFEST.read_bytes() == before
    assert "ARTEFACTS REFUSED — nothing has been uploaded" in capsys.readouterr().err


def test_a_legend_mismatch_exits_4_in_a_dry_run_too(manifest, out_dir, capsys):
    """The scheduled workflow checks the artefacts with --dry-run, with no
    credentials, before the job that holds the R2 keys runs."""
    tiles(out_dir, manifest, unit="%")
    assert publish.main(["--dry-run"]) == 4
    assert "tiles were rendered with unit" in capsys.readouterr().err


def test_orphans_fail_the_run_only_when_asked(manifest, out_dir, capsys):
    tiles(out_dir, manifest)
    artefact(out_dir, "flood_frequency.pmtiles")
    assert publish.main(["--dry-run"]) == 0
    assert "! orphan  flood_frequency.pmtiles" in capsys.readouterr().out
    assert publish.main(["--dry-run", "--fail-on-orphans"]) == 4
    assert "flood_frequency.pmtiles is claimed by no manifest entry" in (
        capsys.readouterr().err)


def test_main_reads_the_arguments_it_is_given(manifest, out_dir, monkeypatch):
    """main(argv) parses argv, not the test runner's own command line."""
    monkeypatch.setattr("sys.argv", ["pytest", "-q", "--weird"])
    assert publish.main(["--dry-run"]) == 0


# --- a real run, against FakeS3 ---------------------------------------------------


def test_artefacts_are_immutable_and_the_manifest_is_not(manifest, out_dir, live, capsys):
    path = tiles(out_dir, manifest)
    key = f"flood-frequency.{sha(path)[:16]}.pmtiles"

    assert publish.main([]) == 0
    obj = live.objects[key]
    assert obj.body == path.read_bytes()
    assert obj.CacheControl == "public, max-age=31536000, immutable"
    assert obj.ContentType == "application/vnd.pmtiles"
    assert obj.Metadata == {"sha256": sha(path)}

    manifest_obj = live.objects["manifest.json"]
    assert manifest_obj.CacheControl == "public, max-age=300"
    assert manifest_obj.ContentType == "application/json"
    assert manifest_obj.body == C.MANIFEST.read_bytes(), "the local copy is what went live"
    assert layer_of(published(live), FLOOD)["url"] == key
    assert sorted(live.objects) == [key, "manifest.json"]
    assert "ok    manifest.json -> https://data.salone.test/manifest.json" in (
        capsys.readouterr().out)


def test_the_manifest_goes_up_last(manifest, out_dir, live):
    tiles(out_dir, manifest)
    assert publish.main([]) == 0
    puts = [kw.get("Key") for op, kw in live.calls if op in ("upload_file", "put_object")]
    assert puts[-1] == "manifest.json" and len(puts) == 2


def test_an_identical_rerun_uploads_no_artefact(manifest, out_dir, live, capsys):
    """A retry after a later step failed, or a re-run of the same month."""
    tiles(out_dir, manifest)
    assert publish.main([]) == 0
    live.calls.clear()
    assert publish.main([]) == 0
    assert [op for op in live.operations() if op == "upload_file"] == []
    assert "(already on R2 with this sha256)" in capsys.readouterr().out


def test_different_bytes_under_a_published_key_are_refused(manifest, out_dir, live, capsys):
    """Readers fetch byte ranges. Bytes changing under a key they are part-way
    through would draw a map that is neither version."""
    path = tiles(out_dir, manifest)
    key = f"flood-frequency.{sha(path)[:16]}.pmtiles"
    live.seed(key, b"other bytes", Metadata={"sha256": "ef" * 32})
    before = C.MANIFEST.read_bytes()

    assert publish.main([]) == 1
    err = capsys.readouterr().err
    assert "ImmutableKeyError" in err and "already holds different bytes" in err
    assert "manifest.json did not move" in err
    assert "manifest.json" not in live.objects
    assert live.objects[key].body == b"other bytes"
    assert C.MANIFEST.read_bytes() == before


def test_a_truncated_upload_stops_the_run_before_the_manifest_moves(
        manifest, out_dir, live, capsys):
    path = tiles(out_dir, manifest)
    live.corrupt_length_for = f"flood-frequency.{sha(path)[:16]}.pmtiles"
    assert publish.main([]) == 1
    assert "ReadBackError" in capsys.readouterr().err
    assert "manifest.json" not in live.objects


def test_a_retry_does_not_make_live_a_truncated_object_a_failed_run_left(
        manifest, out_dir, live, capsys):
    """The failed run's read-back stopped it, but the short object and its
    sha256 metadata stayed on R2. A matching sha256 is not enough to reuse
    it: put_immutable checks the size of what is already there too."""
    path = tiles(out_dir, manifest)
    key = f"flood-frequency.{sha(path)[:16]}.pmtiles"
    live.corrupt_length_for = key
    assert publish.main([]) == 1
    live.corrupt_length_for = None
    capsys.readouterr()
    assert publish.main([]) == 1
    assert "ReadBackError" in capsys.readouterr().err
    assert "manifest.json" not in live.objects


def test_a_failed_upload_stops_the_run_before_the_manifest_moves(
        manifest, out_dir, live, capsys):
    tiles(out_dir, manifest)
    live.fail_after_puts = 0
    assert publish.main([]) == 1
    assert "manifest.json did not move" in capsys.readouterr().err
    assert "manifest.json" not in live.objects


def test_a_manifest_that_does_not_read_back_fails_the_run(manifest, out_dir, live, capsys):
    tiles(out_dir, manifest)
    live.corrupt_length_for = "manifest.json"
    before = C.MANIFEST.read_bytes()
    assert publish.main([]) == 1
    assert "MANIFEST UPLOAD FAILED" in capsys.readouterr().err
    assert C.MANIFEST.read_bytes() == before


def test_flood_with_tiles_is_still_held(manifest, out_dir, live, capsys):
    """Published tiles are not a published layer. flood-frequency has no
    citation and its methods page says TO BE WRITTEN; it stays pending,
    however good its tiles. ROADMAP 3.7-3.9 are what change that."""
    path = tiles(out_dir, manifest)
    assert publish.main([]) == 0
    written = json.loads(C.MANIFEST.read_text())
    flood = layer_of(written, FLOOD)
    assert flood["status"] == "pending"
    assert flood["citation"] is None
    assert flood["url"] == f"flood-frequency.{sha(path)[:16]}.pmtiles"
    assert flood["updated"]
    assert "downloads" not in flood
    out = capsys.readouterr().out
    assert "HELD at pending: flood-frequency" in out
    assert "no citation" in out
    assert "docs/methods/flood-frequency.md still says TO BE WRITTEN" in out
    assert publish.validate(written) == []
    assert written == published(live)


def test_a_download_is_published_beside_its_tiles(manifest, out_dir, live, cog):
    """ROADMAP 7.4: the manifest lists the download with its size, digest and
    licence; the file saves under a name that says what it is."""
    tiles(out_dir, manifest)
    tif = artefact(out_dir, "downloads/flood-frequency.tif", size=4096)
    key = f"downloads/flood-frequency.{sha(tif)[:16]}.tif"

    assert publish.main([]) == 0
    flood = layer_of(published(live), FLOOD)
    assert flood["downloads"] == [{
        "url": key, "format": "COG", "bytes": 4096, "sha256": sha(tif),
        "licence": C.DATA_LICENCE,
    }]
    assert flood["status"] == "pending"
    obj = live.objects[key]
    assert obj.ContentDisposition == (
        'attachment; filename="salone-watch_flood-frequency_2015-01_2026-10.tif"')
    assert obj.ContentType == "image/tiff; application=geotiff; profile=cloud-optimized"
    assert obj.CacheControl == "public, max-age=31536000, immutable"
    assert publish.validate(published(live)) == []

    # Tiles published again without a download: the old download described
    # other tiles, so the manifest no longer lists it.
    tif.unlink()
    assert publish.main([]) == 0
    assert "downloads" not in layer_of(published(live), FLOOD)


def test_the_special_artefacts_get_content_keys_too(manifest, out_dir, live):
    stats = out_dir / "stats.json"
    stats.write_text('{"units": []}\n')
    assert publish.main([]) == 0
    assert published(live)["stats"]["url"] == f"stats.{sha(stats)[:16]}.json"


# --- preflight -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("setting", "says"),
    [
        ({"CDN_BASE": publish.PLACEHOLDER_CDN}, "CDN_BASE is still the placeholder"),
        ({"CDN_BASE": publish.PLACEHOLDER_CDN + "/"}, "CDN_BASE is still the placeholder"),
        # Set but empty: `CDN_BASE: ${{ vars.CDN_BASE }}` with no such variable.
        ({"CDN_BASE": ""}, "not an absolute https:// URL"),
        ({"CDN_BASE": "data.salone.test"}, "not an absolute https:// URL"),
        ({"CDN_BASE": "http://data.salone.test"}, "not an absolute https:// URL"),
        ({"R2_ENDPOINT": ""}, "R2_ENDPOINT is unset"),
        ({"jsonschema": None}, "jsonschema is not installed"),
    ],
)
def test_preflight_refuses_a_run_that_could_not_publish_safely(
        manifest, out_dir, live, monkeypatch, capsys, setting, says):
    """Each used to be a warning printed after the upload, or a validation
    quietly skipped."""
    tiles(out_dir, manifest)
    for name, value in setting.items():
        if name == "jsonschema":
            monkeypatch.setitem(sys.modules, "jsonschema", None)  # import fails
        else:
            monkeypatch.setattr(C, name, value)
    before = C.MANIFEST.read_bytes()
    assert publish.main([]) == 5
    assert says in capsys.readouterr().err
    assert live.calls == []
    assert C.MANIFEST.read_bytes() == before


def test_preflight_does_not_apply_to_a_dry_run(manifest, out_dir, monkeypatch):
    tiles(out_dir, manifest)
    monkeypatch.setattr(C, "CDN_BASE", publish.PLACEHOLDER_CDN)
    monkeypatch.setattr(C, "R2_ENDPOINT", "")
    assert publish.main(["--dry-run"]) == 0


# --- prune -------------------------------------------------------------------------


def versions(s3: fakes.FakeS3, prefix: str, suffix: str, n: int) -> list[str]:
    """n earlier versions under content keys, oldest first, all older than
    anything this run writes."""
    keys = []
    for i in range(n):
        key = f"{prefix}.{hashlib.sha256(f'{prefix}{i}'.encode()).hexdigest()[:16]}{suffix}"
        s3.seed(key, b"old", last_modified=datetime(2025, 1 + i, 1, tzinfo=UTC))
        keys.append(key)
    return keys


def test_prune_keeps_the_live_version_and_the_two_before_it(manifest, out_dir, live):
    path = tiles(out_dir, manifest)
    old = versions(live, FLOOD, ".pmtiles", 5)
    old_dl = versions(live, "downloads/flood-frequency", ".tif", 4)
    untouchable = [
        *versions(live, "terrain-susceptibility", ".pmtiles", 4),  # another layer
        "flood-frequency.pmtiles",  # a fixed key from before content keys
        "flood-frequency.0123456789abcdef.pmtiles.bak",
        "flood-frequency.0123456789ABCDEF.pmtiles",
        "flood-frequency-old.0123456789abcdef.pmtiles",
        "sub/flood-frequency.0123456789abcdef.pmtiles",
    ]
    for key in untouchable[4:]:
        live.seed(key, b"x", last_modified=datetime(2020, 1, 1, tzinfo=UTC))

    assert publish.main([]) == 0
    live_key = f"flood-frequency.{sha(path)[:16]}.pmtiles"
    assert set(live.objects) == {
        live_key, *old[-2:], *old_dl[-2:], *untouchable, "manifest.json"}
    [(_op, deleted)] = [(op, kw) for op, kw in live.calls if op == "delete_objects"]
    assert sorted(deleted["Keys"]) == sorted(old[:3] + old_dl[:2])


def test_prune_never_deletes_what_the_manifest_names(manifest, live, out_dir):
    """Even when the live version is the oldest: an identical re-run after
    newer, never-published uploads."""
    old = versions(live, FLOOD, ".pmtiles", 5)
    m = json.loads(json.dumps(manifest))
    layer_of(m, FLOOD)["url"] = old[0]
    deleted = publish.prune(live, "slmap-data", m, [FLOOD], keep=2)
    assert sorted(deleted) == sorted(old[1:3])
    assert set(live.objects) == {old[0], *old[3:]}


def test_prune_keeps_the_version_the_replaced_manifest_named_first(manifest, live):
    """b is what readers of the replaced manifest are on; c and d are newer
    uploads that never went live. Ranked by age alone, c and d would take
    both places and b would go while readers still fetch it."""
    a, b, c, d, e = versions(live, FLOOD, ".pmtiles", 5)
    m = json.loads(json.dumps(manifest))
    layer_of(m, FLOOD)["url"] = e
    deleted = publish.prune(live, "slmap-data", m, [FLOOD], keep=2, protect={b})
    assert sorted(deleted) == sorted([a, c])
    assert set(live.objects) == {b, d, e}


def flood_keys(s3: fakes.FakeS3) -> set[str]:
    return {k for k in s3.objects if re.fullmatch(rf"{FLOOD}\.[0-9a-f]{{16}}\.pmtiles", k)}


def publish_tiles(out_dir, manifest, period: str) -> str:
    """Render tiles for another period and return their content key."""
    path = tiles(out_dir, manifest, period=period)
    return f"{FLOOD}.{sha(path)[:16]}.pmtiles"


def test_prune_keeps_what_the_manifest_on_r2_names(manifest, out_dir, live, monkeypatch):
    """The same case through main(): the manifest.json already on R2 names
    b, and the prune after this publish must leave b alone."""
    monkeypatch.setattr(C, "R2_KEEP_PREVIOUS", 2)
    a, b, c, d = versions(live, FLOOD, ".pmtiles", 4)
    previous = json.loads(C.MANIFEST.read_text())
    layer_of(previous, FLOOD)["url"] = b
    live.seed("manifest.json", json.dumps(previous).encode())
    e = publish_tiles(out_dir, manifest, PERIOD)

    assert publish.main([]) == 0
    assert flood_keys(live) == {b, d, e}


def test_failed_publishes_do_not_push_the_live_version_out(manifest, out_dir, live, monkeypatch):
    """Two runs upload their tiles and then fail to move the manifest. Their
    tiles are newer than the version every reader is still on, which the
    next successful publish must keep."""
    monkeypatch.setattr(C, "R2_KEEP_PREVIOUS", 2)
    a = publish_tiles(out_dir, manifest, "2015-01_2026-07")
    assert publish.main([]) == 0
    for period in ("2015-01_2026-08", "2015-01_2026-09"):
        publish_tiles(out_dir, manifest, period)
        live.fail_after_puts = live.puts + 1  # the tiles land, the manifest does not
        assert publish.main([]) == 1
        assert layer_of(published(live), FLOOD)["url"] == a
    live.fail_after_puts = None
    d = publish_tiles(out_dir, manifest, PERIOD)

    assert publish.main([]) == 0
    assert a in flood_keys(live)
    assert d in flood_keys(live) and len(flood_keys(live)) == 3, "live plus two, no more"


def test_a_rollback_target_survives_the_next_publish(manifest, out_dir, live, monkeypatch):
    """Rolling back republishes old bytes, so nothing is uploaded and the
    object keeps its old LastModified. At the next publish the rolled-back-to
    version, live until that moment, is the oldest key on R2."""
    monkeypatch.setattr(C, "R2_KEEP_PREVIOUS", 2)
    a = publish_tiles(out_dir, manifest, "2015-01_2026-07")
    assert publish.main([]) == 0
    for period in ("2015-01_2026-08", "2015-01_2026-09"):
        publish_tiles(out_dir, manifest, period)
        assert publish.main([]) == 0
    assert publish_tiles(out_dir, manifest, "2015-01_2026-07") == a  # roll back
    assert publish.main([]) == 0
    assert layer_of(published(live), FLOOD)["url"] == a
    publish_tiles(out_dir, manifest, PERIOD)

    assert publish.main([]) == 0
    assert a in flood_keys(live)


def test_a_live_manifest_that_cannot_be_read_stops_the_run(
        manifest, out_dir, live, monkeypatch, capsys):
    """Without it the prune cannot know what readers are on. Failing before
    the manifest moves leaves them on the previous version, whole."""
    live.seed("manifest.json", b'{"layers": []}')
    real_get = live.get_object

    def denied(*, Bucket, Key):
        if Key == "manifest.json":
            raise fakes.ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "GetObject")
        return real_get(Bucket=Bucket, Key=Key)

    monkeypatch.setattr(live, "get_object", denied)
    tiles(out_dir, manifest)
    assert publish.main([]) == 1
    err = capsys.readouterr().err
    assert "could not read the live manifest" in err and "manifest.json did not move" in err
    assert live.objects["manifest.json"].body == b'{"layers": []}'


def test_a_live_manifest_that_is_not_json_can_be_replaced(manifest, out_dir, live, capsys):
    """It names nothing a reader could be fetching. Refusing to publish over
    it would leave the one tool that can repair it unable to."""
    live.seed("manifest.json", b"<html>502 Bad Gateway</html>")
    tiles(out_dir, manifest)
    assert publish.main([]) == 0
    assert "is not JSON" in capsys.readouterr().out
    assert publish.validate(published(live)) == []


def test_prune_always_keeps_one_previous_version(manifest, live):
    """A reader still holding the previous manifest is reading the previous
    version's files: /api/manifest caches it for an hour and more, and an
    open tab keeps the copy it loaded."""
    with pytest.raises(ValueError, match="previous manifest"):
        publish.prune(live, "slmap-data", manifest, [FLOOD], keep=0)


def test_prune_is_skipped_when_asked_and_in_a_dry_run(manifest, out_dir, live):
    tiles(out_dir, manifest)
    old = versions(live, FLOOD, ".pmtiles", 5)
    assert publish.main(["--no-prune"]) == 0
    assert set(old) <= set(live.objects)
    assert "delete_objects" not in live.operations()

    assert publish.main(["--dry-run"]) == 0
    assert set(old) <= set(live.objects)


def test_a_failed_prune_says_the_manifest_is_live(manifest, out_dir, live, monkeypatch, capsys):
    """A failure, so it alerts, but with its own exit code: flood.yml's
    finalize runs on it. Exit 1 there would leave the published run without
    its done-marker, re-built every day, and re-exported once the lifecycle
    rule reaped the staged export, all for a clean-up of old versions."""
    tiles(out_dir, manifest)
    versions(live, FLOOD, ".pmtiles", 5)

    def broken(*_a, **_k):
        raise r2.R2Error("could not delete flood-frequency.x.pmtiles (AccessDenied)")

    monkeypatch.setattr(r2, "delete_keys", broken)
    assert publish.main([]) == publish.EXIT_LIVE_PRUNE_FAILED == 6
    assert "PRUNE FAILED — the new manifest is live and consistent" in capsys.readouterr().err
    assert "manifest.json" in live.objects


def test_delete_keys_sends_at_most_a_thousand_a_request():
    s3 = fakes.FakeS3()
    keys = [f"k{i:04d}" for i in range(1001)]
    for k in keys:
        s3.seed(k, b"x")
    r2.delete_keys(s3, "b", keys)
    assert s3.objects == {}
    assert [len(kw["Keys"]) for op, kw in s3.calls if op == "delete_objects"] == [1000, 1]


def test_r2_tells_a_missing_key_from_every_other_failure():
    s3 = fakes.FakeS3(bucket="slmap-data")
    assert r2.head(s3, "slmap-data", "absent") is None
    with pytest.raises(fakes.ClientError, match="NoSuchBucket"):
        r2.head(s3, "wrong-bucket", "absent")
