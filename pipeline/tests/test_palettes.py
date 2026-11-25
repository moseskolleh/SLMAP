"""One copy of the colour ramps, read by both sides. ROADMAP 3.6.

A raster layer reaches the map as tiles the pipeline has already coloured, and
the legend beside it is drawn by the browser from the same stops. If the two
ever disagree the legend describes colours that are not on the map — a wrong
reading with nothing on screen to show it. These tests hold the pipeline's
colouring to the CSS rule and the file to the shape both sides assume.
"""
import json

import config as C
import palettes as P
import pytest


@pytest.fixture(scope="module")
def doc():
    return P.load()


def test_the_file_loads_and_says_how_to_interpolate(doc):
    assert doc["interpolation"] == P.IMPLEMENTS


def test_the_web_app_reads_this_file_and_has_no_copy_of_its_own(root):
    """The point of the file is that there is one copy. If palettes.ts grows
    its own hex literals again, the two can drift."""
    ts = (root / "apps" / "web" / "src" / "lib" / "palettes.ts").read_text()
    assert 'from "../../../../data/palettes.json"' in ts
    assert "#" not in "".join(
        line for line in ts.splitlines() if "PALETTES" in line and "=" in line
    )
    for hexes in doc_hexes(root):
        assert hexes not in ts, f"{hexes} is hard-coded in palettes.ts"


def doc_hexes(root):
    d = json.loads((root / "data" / "palettes.json").read_text())
    return [h for stops in d["palettes"].values() for h in stops]


def test_every_palette_the_schema_allows_exists(doc, schema):
    allowed = set(schema["$defs"]["layer"]["properties"]["palette"]["enum"])
    assert allowed == set(doc["palettes"])


def test_every_layer_names_a_palette_that_exists(doc, manifest):
    for layer in manifest["layers"]:
        if "palette" in layer:
            P.stops(layer["palette"], doc)


def test_an_unknown_palette_is_an_error_not_a_fallback(doc):
    with pytest.raises(P.PaletteError, match="unknown palette"):
        P.stops("chartreuse", doc)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda d: d.update(interpolation="oklab"), "interpolation"),
        (lambda d: d["palettes"]["water"].__setitem__(0, "#F0F9FF"), "lower-case"),
        (lambda d: d["palettes"]["water"].__setitem__(0, "oklch(0.9 0.1 200)"), "lower-case"),
        (lambda d: d["palettes"].__setitem__("water", ["#ffffff"]), "two stops"),
        (lambda d: d["sequential"].append("chartreuse"), "unknown"),
    ],
)
def test_refuses_what_it_cannot_reproduce(tmp_path, change, match):
    d = json.loads(P.PALETTES_JSON.read_text())
    change(d)
    f = tmp_path / "palettes.json"
    f.write_text(json.dumps(d))
    with pytest.raises(P.PaletteError, match=match):
        P.load(f)


# --- the colour rule --------------------------------------------------------


def test_the_ends_are_the_first_and_last_stops(doc):
    water = P.stops("water", doc)
    assert P.colour_at(water, 0.0) == water[0]
    assert P.colour_at(water, 1.0) == water[-1]


def test_every_stop_sits_at_an_even_position(doc):
    """A CSS gradient with unpositioned stops places stop k of n+1 at k/n."""
    for pid in doc["palettes"]:
        s = P.stops(pid, doc)
        n = len(s) - 1
        for k, stop in enumerate(s):
            assert P.colour_at(s, k / n) == stop, (pid, k)


def test_between_stops_each_channel_is_linear_in_srgb():
    s = [(0, 0, 0), (255, 100, 10)]
    assert P.colour_at(s, 0.5) == (128, 50, 5)  # 127.5 rounds half up
    assert P.colour_at(s, 0.25) == (64, 25, 3)  # 63.75, 25, 2.5


def test_positions_outside_the_ramp_clamp_to_its_ends(doc):
    water = P.stops("water", doc)
    assert P.colour_at(water, -0.2) == water[0]
    assert P.colour_at(water, 7.0) == water[-1]


def test_the_ramp_is_monotonic_in_lightness_where_the_legend_says_so(doc):
    """Sampled finely, a sequential ramp must not reverse anywhere between its
    stops either — the tiles are the samples a reader actually sees.

    Up to one 8-bit step of tolerance: terrain's first segment takes blue from
    0x2e to 0x2d while red and green rise, so at one sample rounding drops
    blue a step before the others move — a 7.8e-5 dip in relative luminance,
    the smallest change 8-bit colour can make. Anything larger is a real
    reversal."""
    one_step = 2e-4
    def lum(rgb):
        def ch(v):
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        r, g, b = (ch(x) for x in rgb)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    for pid in doc["sequential"]:
        s = P.stops(pid, doc)
        ls = [lum(P.colour_at(s, i / 1000)) for i in range(1001)]
        diffs = [b - a for a, b in zip(ls, ls[1:], strict=False)]
        assert all(d <= one_step for d in diffs) or all(d >= -one_step for d in diffs), pid


# --- domain -----------------------------------------------------------------


def test_position_maps_the_manifest_domain_to_the_ramp():
    assert P.position(0, (0, 100)) == 0.0
    assert P.position(25, (0, 100)) == 0.25
    assert P.position(100, (0, 100)) == 1.0


def test_position_clamps_outside_the_domain():
    assert P.position(-5, (0, 100)) == 0.0
    assert P.position(140, (0, 100)) == 1.0


def test_position_supports_a_reversed_domain():
    assert P.position(80, (100, 0)) == pytest.approx(0.2)


def test_a_domain_with_no_width_is_an_error():
    with pytest.raises(P.PaletteError, match="no width"):
        P.position(1, (3, 3))


def test_the_flood_layer_is_painted_on_its_manifest_domain(manifest):
    """Frequency is exported as 0-1; the legend's domain is percent. The
    packager scales by 100 before colouring — pinned here so a change to
    either side is a visible decision."""
    flood = next(l for l in manifest["layers"] if l["id"] == "flood-frequency")
    assert flood["palette"] == "water"
    assert flood["domain"] == [0, 100]
    assert flood["unit"] == "% of observations"
    assert C.EXPORT_NODATA < 0
