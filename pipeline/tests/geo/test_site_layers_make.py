"""From a layer's numbers to the file that goes out with the site.

pipeline/tests/test_site_layers.py decides, with a stand-in for all of this,
when a layer is made. Here it is made: a small field over the whole country, by
the real tiler, and read back the way publish.py and a browser read it.
"""
import hashlib
import json
import types
from dataclasses import replace

import config as C
import fields
import numpy as np
import palettes
import publish
import pytest
import rasterio
import rastertiles as R
import site_layers as S
import staging
from pmtiles.reader import MmapSource, Reader
from rasterio.transform import from_origin

LAYER = "vegetation-anomaly"
CREDIT = "Somebody's satellite, CC BY 4.0"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
RECIPE = "feedfacefeedface"

WEST, SOUTH, EAST, NORTH = C.BBOX
#: A kilometre or so. The tiles stop at zoom 8, and there are few of them.
PIXEL = 0.01
MIDDLE = (WEST + EAST) / 2
#: North of this line the field is blank.
BLANK_FROM = 9.05


def field(work, low=None, high=None, beyond=False) -> fields.Field:
    """`low` in the west of the country and `high` in the east, the ends of the
    legend if no others are given, and nothing in the north: turned over or
    round, it would look different."""
    ends = layer_of(publish.load())["domain"]
    low, high = ends[0] if low is None else low, ends[1] if high is None else high
    height, width = round((NORTH - SOUTH) / PIXEL), round((EAST - WEST) / PIXEL)
    lon = WEST + (np.arange(width) + 0.5) * PIXEL
    lat = NORTH - (np.arange(height) + 0.5) * PIXEL
    values = np.broadcast_to(np.where(lon < MIDDLE, low, high), (height, width))
    if not beyond:
        values = fields.held(values, *ends)
    valid = np.broadcast_to(lat[:, None] < BLANK_FROM, (height, width))
    path = fields.write(work / "field.tif", values, valid, from_origin(WEST, NORTH, PIXEL, PIXEL),
                        "z")
    return fields.Field(path=path, band="z", period="2026-10", updated="2026-10-28T06:00:00Z",
                        credit=CREDIT)


@pytest.fixture(autouse=True)
def checkout(tmp_path, monkeypatch):
    """A manifest and a work folder that are nobody's."""
    copy = tmp_path / "manifest.json"
    copy.write_bytes(C.MANIFEST.read_bytes())
    monkeypatch.setattr(C, "MANIFEST", copy)
    monkeypatch.setattr(C, "WORK", tmp_path / "work")
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def layer_of(m: dict, lid: str = LAYER) -> dict:
    return next(l for l in m["layers"] if l["id"] == lid)


@pytest.fixture
def made(tmp_path) -> S.Made:
    return S.make(layer_of(publish.load()), fields.Plan({}, field), RECIPE, tmp_path / "make")


def accepted(path) -> dict:
    """What publish.py makes of it: the archive's own account of itself."""
    return publish.check_artefacts(
        publish.load(), [(path, f"{LAYER}.pmtiles", f"layer:{LAYER}")])[LAYER]


def test_publish_accepts_it_and_it_says_what_it_is(made):
    layer = layer_of(publish.load())
    block = accepted(made.path)
    assert block["params_hash"] == RECIPE
    assert block["period"] == "2026-10"
    assert block["git_sha"] == COMMIT
    assert block["render"] == palettes.render_contract(layer["palette"], layer["domain"])
    assert block["unit"] == layer["unit"]
    # The numbers as they are, not a hundred times them.
    assert (block["band"], block["scale"]) == ("z", 1.0)
    assert block["masking"]["nodata"] == fields.NODATA
    assert block["masking"]["min_valid_observations"] is None
    assert block["source_sha256"] == staging.data_digest(made.path.with_name("field.tif"))


def test_it_thanks_whoever_made_the_data_and_says_how_to_cite_it(made):
    with made.path.open("rb") as f:
        attribution = Reader(MmapSource(f)).metadata()["attribution"]
    assert CREDIT in attribution
    assert layer_of(publish.load())["citation"] in attribution


def test_the_index_describes_the_file(made):
    body = made.path.read_bytes()
    assert made.entry == {
        "recipe": RECIPE,
        "period": "2026-10",
        "updated": "2026-10-28T06:00:00Z",
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
    }


def test_the_colours_are_the_legends_and_in_their_place(made):
    """Brown in the west, green in the east, and in the north nothing."""
    [brown, *_, green] = palettes.stops(layer_of(publish.load())["palette"])

    def seen(lon: float, lat: float) -> tuple[int, ...]:
        with made.path.open("rb") as f:
            reader = Reader(MmapSource(f))
            z = reader.header()["max_zoom"]
            (x, i), (y, j) = (divmod(int(v), R.TILE) for v in (R.px(lon, z), R.py(lat, z)))
            return tuple(int(v) for v in R.decode_png(reader.get(z, x, y))[:, j, i])

    assert seen(-12.5, 8.0) == (*brown, 255)
    assert seen(-11.0, 8.0) == (*green, 255)
    assert seen(-12.5, 9.5) == seen(-11.0, 9.5) == (0, 0, 0, 0)


@pytest.mark.parametrize("cover", [None, 0.25])
def test_from_afar_a_layer_says_itself_how_much_ground_makes_a_colour(tmp_path, cover):
    """A third of this one has a value. Under the rule for all it is gone from the map of the
    whole country, and a layer of small patches can ask for less."""
    def stripes(work):
        whole = field(work)
        with rasterio.open(whole.path, "r+") as dst:
            band = dst.read(1)
            band[:, np.arange(band.shape[1]) % 3 > 0] = fields.NODATA
            dst.write(band, 1)
        return whole if cover is None else replace(whole, cover=cover)

    assert 0.25 < 1 / 3 < C.OVERVIEW_MIN_VALID_FRACTION
    path = S.make(layer_of(publish.load()), fields.Plan({}, stripes), RECIPE, tmp_path / "m").path
    with path.open("rb") as f:
        reader = Reader(MmapSource(f))
        z = C.TILE_MIN_ZOOM
        x, y = (int(v) // R.TILE for v in (R.px(-12.5, z), R.py(8.0, z)))
        tile = reader.get(z, x, y)
    drawn = 0 if tile is None else np.count_nonzero(R.decode_png(tile)[3])
    assert bool(drawn) == (cover is not None)
    assert accepted(path)["masking"]["overview_min_valid_fraction"] == (
        cover or C.OVERVIEW_MIN_VALID_FRACTION)


def test_a_number_beyond_the_legend_stops_it(tmp_path):
    """Drawn as the end of the legend, it would be a number that it is not."""
    plan = fields.Plan({}, lambda work: field(work, high=2.5, beyond=True))
    with pytest.raises(R.DomainError):
        S.make(layer_of(publish.load()), plan, RECIPE, tmp_path / "make")
    assert list((tmp_path / "make").glob("*.pmtiles*")) == []


def test_a_layer_without_a_legend_cannot_be_made(tmp_path):
    """The people in the flood zone, for one."""
    people = layer_of(publish.load(), "population-exposure")
    with pytest.raises(R.SpecError, match="not a raster"):
        S.make(people, fields.Plan({}, field), RECIPE, tmp_path / "make")


def test_a_whole_run_with_the_real_tiler(tmp_path, monkeypatch):
    """The first deployment, with nothing on the site to go by."""
    def nothing_there(url):
        raise OSError(f"nothing at {url}")

    module = types.ModuleType("fake_layer")
    module.settings = lambda: {"threshold": 1000}
    module.plan = lambda: fields.Plan({**module.settings(), "newest_month": "2026-10"}, field)
    monkeypatch.setitem(S.sys.modules, "fake_layer", module)
    monkeypatch.setattr(S, "LAYERS", {LAYER: "fake_layer"})
    monkeypatch.setattr(S.web, "get", nothing_there)
    pages = tmp_path / "docs" / "methods"
    pages.mkdir(parents=True)
    (pages / f"{layer_of(publish.load())['methods']}.md").write_text("# A finished page\n")
    monkeypatch.setattr(C, "ROOT", tmp_path)

    public = tmp_path / "public"
    assert S.main(["--site", "https://salone.test/SLMAP", "--public", str(public)]) == 0

    layer = layer_of(publish.load())
    path = public / "layers" / f"{LAYER}.pmtiles"
    entry = json.loads((public / "layers" / "index.json").read_text())[LAYER]
    assert (layer["status"], layer["period"]) == ("ready", "2026-10")
    assert layer["url"] == f"https://salone.test/SLMAP/layers/{LAYER}.pmtiles"
    assert entry["sha256"] == publish.sha256_of(path)
    assert accepted(path)["params_hash"] == entry["recipe"]
    assert entry["settings"] == S.settings_id(module)


def test_the_field_is_what_this_file_says_it_is(tmp_path):
    """The tests above lean on it."""
    with rasterio.open(field(tmp_path).path) as src:
        band = src.read(1)
        assert tuple(src.bounds) == pytest.approx(C.BBOX)
        lo, hi = layer_of(publish.load())["domain"]
        assert band[-1, 0] == pytest.approx(lo) and band[-1, -1] == pytest.approx(hi)
        assert band[0, 0] == src.nodata == fields.NODATA
