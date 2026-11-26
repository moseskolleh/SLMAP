"""rastertiles: every tile pixel is the colour the legend gives its value.
ROADMAP 3.6.

The map shows a raster layer only through these tiles, and nothing on screen
could reveal a tile that disagrees with the legend beside it. So the tests
hold each step to an independent derivation: the grid to mercantile, the
native-zoom pixels to a scalar lookup of the source pixel under each centre,
the overview means to an exact rational-arithmetic sum, and the finished
archive to the read-back that guards the real run.
"""
import copy
import hashlib
import math
import os
import random
import re
import struct
from datetime import date
from fractions import Fraction

import config as C
import mercantile
import numpy as np
import palettes
import pmtiles_meta
import publish
import pytest
import rasterio
import rastertiles as RT
import staging
from fixtures import ExportFile, make_export, make_field, write_geotiff
from flood import run as R
from pmtiles.reader import MmapSource, all_tiles
from pmtiles.tile import Compression, TileType, deserialize_header, zxy_to_tileid
from pmtiles.writer import Writer
from rasterio.transform import Affine

# rio-cogeo 7.0.4 multiplies Affines with `*` inside cog_translate, which
# affine 3 deprecates. Its code, not this repository's.
pytestmark = pytest.mark.filterwarnings("ignore:Use `@` matmul:PendingDeprecationWarning")

FLOOD = "flood-frequency"
#: The export's pixel, in degrees: 30 m at the equatorial degree.
PIXEL = C.EXPORT_SCALE_M / staging.METRES_PER_DEGREE
#: Part of Freetown, about 370 pixels a side: tiles at every zoom, quickly.
AREA = (-13.30, 8.36, -13.20, 8.46)
WATER = palettes.stops("water")
SENTINEL = "Contains modified Copernicus Sentinel data"


def spec(manifest, pixel_deg=PIXEL, **kw) -> RT.RenderSpec:
    return RT.spec_for(manifest, FLOOD, pixel_deg, **kw)


def meta_for(cog) -> RT.TileMeta:
    return RT.TileMeta(
        period="2015-01_2026-10", params_hash="0123456789",
        source_sha256=staging.data_digest(cog), packager="p" * 12,
        gate="held: test tiles", ee_operation=None, git_sha="0" * 40,
        attribution=RT.attribution(SENTINEL, None),
    )


def write_source(path, f, n, *, west, north, a):
    """A two-band export-like GeoTIFF of exactly these arrays."""
    return write_geotiff(path, ExportFile(
        name=path.name, index=(0, 0), row_off=0, col_off=0,
        bands=[np.asarray(f, np.float32), np.asarray(n, np.float32)],
        transform=Affine(a, 0.0, west, 0.0, -a, north),
    ), cog=False)


def drawn(value: float) -> tuple[int, int, int, int]:
    """What the legend shows for a stored fraction, with alpha."""
    return (*palettes.colour_at(WATER, palettes.position(value * 100.0, (0, 100))), 255)


def random_source(h, w, *, west, north, seed, valid_share=0.7) -> RT.Source:
    rng = np.random.default_rng(seed)
    print(f"random_source({h}, {w}, seed={seed})")
    f = rng.random((h, w)).astype(np.float32)
    valid = rng.random((h, w)) < valid_share
    return RT.Source.from_arrays(f, valid, west=west, north=north, a=PIXEL)


def tiles_of(source, z):
    xs, ys = RT.tile_range(source.bounds, z)
    return [(x, y) for x in xs for y in ys]


@pytest.fixture(scope="module")
def rendered(tmp_path_factory, manifest):
    """AREA as Earth Engine would export it, rendered once: (cog, archive,
    spec, report)."""
    tmp = tmp_path_factory.mktemp("rendered")
    [cog] = make_export(tmp / "ee", stem="area", bbox=AREA)
    s = spec(manifest)
    report = RT.render(cog, tmp / "area.pmtiles", s, meta_for(cog))
    return cog, tmp / "area.pmtiles", s, report


def read_all(path) -> dict[tuple[int, int, int], bytes]:
    with path.open("rb") as f:
        return dict(all_tiles(MmapSource(f)))


# --- what to render ---------------------------------------------------------------


@pytest.mark.parametrize("metres, zoom", [(30, 13), (10, 14)])
def test_native_maxzoom(metres, zoom):
    """The first zoom whose pixels are no wider than the export's: coarser
    would hide exported pixels, finer would only repeat them. A tile pixel
    spans the same longitude at every latitude, so the answer depends on the
    pixel size alone."""
    assert RT.native_maxzoom(metres / staging.METRES_PER_DEGREE) == zoom


def test_native_maxzoom_at_its_edges():
    exactly = 360 / (256 * 2**13)
    assert RT.native_maxzoom(exactly) == 13
    assert RT.native_maxzoom(math.nextafter(exactly, 0)) == 14
    for bad in (0, -PIXEL, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            RT.native_maxzoom(bad)


def test_spec_comes_from_the_manifest_legend(manifest):
    s = spec(manifest)
    assert s.contract == palettes.render_contract("water", [0, 100])
    assert (s.unit, s.scale, s.band) == ("% of observations", 100.0, "frequency")
    assert (s.minzoom, s.maxzoom, s.coverage_min) == (C.TILE_MIN_ZOOM, 13, 0.5)
    assert s.rgb_stops == tuple(WATER)


@pytest.mark.parametrize("edit, why", [
    (lambda l: l.pop("palette"), "no palette"),
    (lambda l: l.update(domain=None), "no domain"),
    (lambda l: l.update(palette="sunset"), "unknown palette"),
    (lambda l: l.update(domain=[5, 5]), "no width"),
    (lambda l: l.update(unit="mm"), "needs a unit starting '%'"),
    (lambda l: l.update(domain=[0, 150]), "a domain within [0, 100]"),
    (lambda l: l.update(kind="vector"), "not a raster one"),
])
def test_spec_for_refuses_missing_palette_or_domain_and_unit_scale_mismatch(
        manifest, edit, why):
    """Never the Legend's silent fallback to `water` over [0, 1], and never a
    x100 on numbers that are not a 0-1 fraction drawn as a percentage."""
    m = copy.deepcopy(manifest)
    edit(next(l for l in m["layers"] if l["id"] == FLOOD))
    with pytest.raises(RT.SpecError, match=re.escape(why)):
        spec(m)


def test_spec_for_refuses_an_unknown_or_repeated_layer(manifest):
    with pytest.raises(RT.SpecError, match="0 layers"):
        RT.spec_for(manifest, "no-such-layer", PIXEL)
    m = copy.deepcopy(manifest)
    m["layers"].append(copy.deepcopy(m["layers"][0]))
    with pytest.raises(RT.SpecError, match="2 layers"):
        spec(m)


def test_tile_meta_refuses_what_publish_would():
    """Caught before minutes of rendering, not at the publish check."""
    good = {"period": "2015-01_2026-10", "params_hash": "h", "source_sha256": "ab" * 32,
            "packager": "p", "gate": "g", "ee_operation": None, "git_sha": "0" * 40,
            "attribution": "a"}
    RT.TileMeta(**good)
    with pytest.raises(ValueError, match="sha256"):
        RT.TileMeta(**{**good, "source_sha256": "AB" * 32})
    with pytest.raises(ValueError, match="cannot name a download"):
        RT.TileMeta(**{**good, "period": "2015-01_2026-10\n"})


# --- the grid ---------------------------------------------------------------------


def test_tile_range_matches_mercantile():
    """Random bounds at random zooms, tiny ones (less than a tile), and bounds
    that are exactly the edges of a block of tiles: no tile beyond an edge."""
    rng = random.Random(7)
    print("seed 7")
    cases = []
    for _ in range(400):
        z = rng.randrange(0, 15)
        west = rng.uniform(-179.0, 176.0)
        south = rng.uniform(-80.0, 80.0)
        size = 10 ** rng.uniform(-6, 0.4)
        cases.append(((west, south, west + size, south + size), z))
    for _ in range(200):
        z = rng.randrange(3, 15)
        x0, y0 = rng.randrange(2**z - 3), rng.randrange(2**z - 3)
        if abs(mercantile.ul(0, y0, z).lat) > 80:
            continue
        x1, y1 = x0 + rng.randrange(1, 4), y0 + rng.randrange(1, 4)
        ul, lr = mercantile.bounds(x0, y0, z), mercantile.bounds(x1 - 1, y1 - 1, z)
        bounds = (ul.west, lr.south, lr.east, ul.north)
        xs, ys = RT.tile_range(bounds, z)
        assert (xs, ys) == (range(x0, x1), range(y0, y1)), (bounds, z)
        cases.append((bounds, z))
    for bounds, z in cases:
        xs, ys = RT.tile_range(bounds, z)
        assert {(x, y) for x in xs for y in ys} == {
            (t.x, t.y) for t in mercantile.tiles(*bounds, [z])
        }, (bounds, z)


def test_the_country_is_7212_tiles():
    tiles = RT.expected_tiles(C.BBOX, range(C.TILE_MIN_ZOOM, 14))
    assert sum(len(t) for t in tiles.values()) == 7212
    assert len(tiles[13]) == 5328


@pytest.mark.parametrize("bounds", [
    (170.0, 0.0, -170.0, 1.0),  # across the antimeridian
    (0.0, 80.0, 1.0, 85.06),  # past Web Mercator's edge
    (0.0, 1.0, 1.0, 1.0),  # no height
])
def test_tile_range_refuses_bounds_it_cannot_tile(bounds):
    with pytest.raises(ValueError):
        RT.tile_range(bounds, 8)


def test_pixel_coordinates_match_mercantile_and_inverse():
    rng = random.Random(3)
    for _ in range(2000):
        z = rng.randrange(0, 20)
        lon, lat = rng.uniform(-180, 180), rng.uniform(-85, 85)
        x, y = mercantile.xy(lon, lat)
        world = 256 * 2**z
        assert RT.px(lon, z) == pytest.approx((x + math.pi * 6378137) / (2 * math.pi * 6378137)
                                              * world, abs=1e-6)
        assert RT.py(lat, z) == pytest.approx((math.pi * 6378137 - y) / (2 * math.pi * 6378137)
                                              * world, abs=1e-6)
        assert RT.lon_of(RT.px(lon, z), z) == pytest.approx(lon, abs=1e-11)
        assert RT.lat_of(RT.py(lat, z), z) == pytest.approx(lat, abs=1e-9)
        tx, ty = rng.randrange(2**z), rng.randrange(2**z)
        ul = mercantile.ul(tx, ty, z)
        assert RT.lon_of(tx * 256, z) == pytest.approx(ul.lng, abs=1e-12)
        assert RT.lat_of(ty * 256, z) == pytest.approx(ul.lat, abs=1e-12)


# --- the pixels -------------------------------------------------------------------


def test_maxzoom_pixels_are_exact_source_pixels(manifest):
    """Every z13 pixel is the source pixel under its centre, found here by a
    separate scalar path: opaque with that pixel's exact colour if it is
    valid, transparent if not. The north quarter of the field is masked, so a
    y-flip or an off-by-one row shows."""
    s = spec(manifest)
    h, w = 120, 110
    west, north = -13.29, 8.45
    field = make_field(h, w, seed=5)
    source = RT.Source.from_arrays(field.frequency, field.valid, west=west, north=north,
                                   a=PIXEL)
    opaque_seen = transparent_seen = 0
    for x, y in tiles_of(source, 13):
        got = RT.colourise(RT.tile_pixels(source, s, 13, x, y), s)
        b = mercantile.xy_bounds(x, y, 13)
        step = (b.right - b.left) / 256

        def cell(k: float, n: int) -> int | None:
            assert abs(k - round(k)) > 1e-9, "a centre on a pixel edge; move the fixture"
            k = math.floor(k)
            return k if 0 <= k < n else None

        cols = [cell((mercantile.lnglat(b.left + (i + 0.5) * step, 0).lng - west) / PIXEL, w)
                for i in range(256)]
        rows = [cell((mercantile.lnglat(0, b.top - (j + 0.5) * step).lat - north) / -PIXEL, h)
                for j in range(256)]
        for j, r in enumerate(rows):
            for i, c in enumerate(cols):
                if r is not None and c is not None and field.valid[r, c]:
                    want = drawn(float(field.frequency[r, c]))
                    opaque_seen += 1
                else:
                    want = (0, 0, 0, 0)
                    transparent_seen += 1
                assert tuple(got[j, i]) == want, (x, y, i, j, r, c)
    assert opaque_seen > 5000 and transparent_seen > 5000


def exact_pixel(f, valid, west, north, z, x, y, i, j):
    """(coverage, mean) of one overview pixel in exact rational arithmetic
    over mercantile's tile bounds."""
    b = mercantile.xy_bounds(x, y, z)
    step = (b.right - b.left) / 256
    nw = mercantile.lnglat(b.left + i * step, b.top - j * step)
    se = mercantile.lnglat(b.left + (i + 1) * step, b.top - (j + 1) * step)
    a = Fraction(PIXEL)
    c0, c1 = (Fraction(nw.lng) - Fraction(west)) / a, (Fraction(se.lng) - Fraction(west)) / a
    r0, r1 = (Fraction(north) - Fraction(nw.lat)) / a, (Fraction(north) - Fraction(se.lat)) / a
    num = den = Fraction(0)
    for r in range(max(0, math.floor(r0)), min(f.shape[0], math.ceil(r1))):
        over_r = min(r + 1, r1) - max(r, r0)
        for c in range(max(0, math.floor(c0)), min(f.shape[1], math.ceil(c1))):
            over_c = min(c + 1, c1) - max(c, c0)
            if over_r > 0 and over_c > 0 and valid[r, c]:
                den += over_r * over_c
                num += over_r * over_c * Fraction(float(f[r, c]))
    return den / ((c1 - c0) * (r1 - r0)), (num / den if den else None)


@pytest.fixture(scope="module")
def noisy():
    return random_source(150, 140, west=-13.287, north=8.443, seed=11)


def test_overview_mean_matches_bruteforce(manifest, noisy):
    """z8-z12 pixels, vectorised, against an exact sum over every source
    pixel each footprint touches: the mean within 1e-9, the coverage too,
    and the colour equal. verify_tiles' scalar path is held to the same sum."""
    s = spec(manifest)
    arr = RT.Arrays(np.where(noisy.valid, noisy.values, np.float32(-1)), None,
                    noisy.west, noisy.north, noisy.a, noisy.e)
    rng = random.Random(1)
    checked = 0
    for z in range(8, 13):
        for x, y in tiles_of(noisy, z):
            p = RT.tile_pixels(noisy, s, z, x, y)
            rgba = RT.colourise(p, s)
            x0, x1 = (RT.px(noisy.bounds[k], z) - x * 256 for k in (0, 2))
            y0, y1 = (RT.py(noisy.bounds[k], z) - y * 256 for k in (3, 1))
            for _ in range(60):
                i = min(255, max(0, int(rng.uniform(x0 - 1, x1 + 1))))
                j = min(255, max(0, int(rng.uniform(y0 - 1, y1 + 1))))
                cov, mean = exact_pixel(noisy.values, noisy.valid, noisy.west, noisy.north,
                                        z, x, y, i, j)
                assert p.coverage[j, i] == pytest.approx(float(cov), abs=1e-9)
                [(ref_cov, ref_mean)] = RT.reference_pixel(arr, s, z, x, y, i, j)
                assert ref_cov == pytest.approx(float(cov), abs=RT.TIE)
                if abs(cov - s.coverage_min) < 1e-9:
                    continue
                assert bool(p.opaque[j, i]) == (cov >= s.coverage_min)
                if p.opaque[j, i]:
                    assert p.mean[j, i] == pytest.approx(float(mean), abs=1e-9)
                    assert ref_mean == pytest.approx(float(mean), abs=RT.TIE)
                    assert tuple(rgba[j, i]) == drawn(float(mean))
                    checked += 1
                else:
                    assert tuple(rgba[j, i]) == (0, 0, 0, 0)
    assert checked > 100


def test_overview_value_within_contributing_range(manifest, noisy):
    """A mean lies between the smallest and largest valid value under its
    footprint: weights that do not sum to the valid area would break this."""
    s = spec(manifest)
    for z in range(6, 13):
        for x, y in tiles_of(noisy, z):
            p = RT.tile_pixels(noisy, s, z, x, y)
            for j, i in zip(*np.nonzero(p.opaque), strict=True):
                b = mercantile.bounds(x, y, z)
                lon = b.west + (b.east - b.west) * np.array([i, i + 1]) / 256
                lat = [RT.lat_of(y * 256 + j + k, z) for k in (0, 1)]
                c0, c1 = np.floor((lon - noisy.west) / noisy.a).astype(int)
                r0, r1 = np.floor((noisy.north - np.array(lat)) / noisy.a).astype(int)
                under = noisy.values[max(r0, 0):r1 + 1, max(c0, 0):c1 + 1]
                ok = noisy.valid[max(r0, 0):r1 + 1, max(c0, 0):c1 + 1]
                lo, hi = float(under[ok].min()), float(under[ok].max())
                assert lo - 1e-12 <= p.mean[j, i] <= hi + 1e-12


def test_chunked_accumulation_equals_unchunked(manifest, noisy):
    """The sums are taken a few thousand rows at a time on a country export.
    Seven rows at a time must give the same tiles."""
    s = spec(manifest)
    for z in range(6, 13):
        for x, y in tiles_of(noisy, z):
            whole = RT.tile_pixels(noisy, s, z, x, y)
            chunked = RT.tile_pixels(noisy, s, z, x, y, chunk_rows=7)
            np.testing.assert_allclose(chunked.mean, whole.mean, rtol=0, atol=1e-12)
            np.testing.assert_allclose(chunked.coverage, whole.coverage, rtol=0, atol=1e-12)
            assert np.array_equal(chunked.opaque, whole.opaque)
            assert np.array_equal(RT.colourise(chunked, s), RT.colourise(whole, s))


def aligned(z: int, per_pixel: int, mask, *, values=None, size=6):
    """A source whose columns are exactly `per_pixel` to a zoom-z tile pixel,
    its west edge on a tile pixel edge, covering size x size tile pixels.
    `mask(rows, cols)` gives validity. Returns the source and the global pixel
    of its north-west interior pixel: every footprint from there for
    size - 2 pixels each way lies wholly inside the raster."""
    gx0, gy0 = math.floor(RT.px(-13.25, z)), math.floor(RT.py(8.45, z))  # Freetown
    a = 360 / (256 * 2**z) / per_pixel
    west, north = RT.lon_of(gx0, z), RT.lat_of(gy0, z)
    height = math.ceil((north - RT.lat_of(gy0 + size, z)) / a)
    rows, cols = np.indices((height, per_pixel * size))
    v = np.full(rows.shape, 0.37, np.float32) if values is None else values(rows, cols)
    return RT.Source.from_arrays(v, mask(rows, cols), west=west, north=north, a=a), gx0 + 1, gy0 + 1


@pytest.mark.parametrize("pattern, per_pixel, drawn_", [
    (lambda r, c: (r + c) % 2 == 0, 2, True),  # checkerboard: exactly half
    (lambda r, c: (r % 2 == 0) & (c % 2 == 0), 2, False),  # a quarter
    (lambda r, c: c % 100 < 49, 100, False),  # stripes, 0.49
    (lambda r, c: c % 100 < 50, 100, True),  # stripes, 0.5
    (lambda r, c: c % 100 < 51, 100, True),  # stripes, 0.51
])
def test_valid_fraction_threshold(manifest, pattern, per_pixel, drawn_):
    """A pixel is drawn when its valid source pixels cover at least
    OVERVIEW_MIN_VALID_FRACTION of its footprint — exactly half included,
    whatever the last bits of the sums — and not below."""
    s = spec(manifest)
    z = 10
    source, gx, gy = aligned(z, per_pixel, pattern)
    p = RT.block_pixels(source, s, z, gx, gy, 4, 4)
    assert p.opaque.all() if drawn_ else not p.opaque.any(), p.coverage
    if drawn_:
        assert np.allclose(p.mean, np.float32(0.37), rtol=0, atol=1e-12)


def test_no_valid_pixel_is_transparent_and_never_divides_by_zero(manifest):
    s = spec(manifest)
    source, gx, gy = aligned(10, 2, lambda r, c: np.zeros(r.shape, bool))
    with np.errstate(all="raise"):
        p = RT.block_pixels(source, s, 10, gx, gy, 4, 4)
    assert not p.opaque.any() and (p.coverage == 0).all()


def test_colouring_after_averaging(manifest):
    """Two equal areas at 20% and 60% are drawn as the legend's 40%,
    (149, 219, 252) — not the average of their colours, (139, 213.5, 248.5),
    which the ramp does not have."""
    s = spec(manifest)
    source, gx, gy = aligned(10, 2, lambda r, c: np.ones(r.shape, bool),
                             values=lambda r, c: np.where(c % 2, 0.6, 0.2))
    rgba = RT.colourise(RT.block_pixels(source, s, 10, gx, gy, 4, 4), s)
    assert drawn(0.4) == (149, 219, 252, 255)
    assert (rgba.reshape(-1, 4) == drawn(0.4)).all()
    assert drawn(0.2)[:3] == (197, 234, 253) and drawn(0.6)[:3] == (81, 193, 244)


@pytest.fixture(scope="module")
def corner_source():
    """Random values around the corner of four z11 tiles in Freetown."""
    z = 11
    cx, cy = round(RT.px(-13.25, z) / 256), round(RT.py(8.45, z) / 256)
    lon, lat = RT.lon_of(cx * 256, z), RT.lat_of(cy * 256, z)
    return random_source(560, 560, west=lon - 280 * PIXEL, north=lat + 280 * PIXEL,
                         seed=13), (cx, cy)


@pytest.mark.parametrize("z", [11, 12, 13])
def test_no_seams(manifest, corner_source, z):
    """Four tiles computed one by one equal one 512 x 512 computation of the
    same pixels: a pixel's value depends on where it is, never on the tile
    that computes it."""
    s = spec(manifest)
    source, (cx, cy) = corner_source
    x0, y0 = cx * 2 ** (z - 11) - 1, cy * 2 ** (z - 11) - 1
    whole = RT.block_pixels(source, s, z, x0 * 256, y0 * 256, 512, 512)
    assert whole.opaque.sum() > 1000
    for dx in (0, 1):
        for dy in (0, 1):
            tile = RT.tile_pixels(source, s, z, x0 + dx, y0 + dy)
            part = np.s_[dy * 256:(dy + 1) * 256, dx * 256:(dx + 1) * 256]
            assert np.array_equal(tile.opaque, whole.opaque[part])
            np.testing.assert_allclose(tile.mean, whole.mean[part], rtol=0, atol=1e-12)
            assert np.array_equal(RT.colourise(tile, s),
                                  RT.colourise(RT.Pixels(whole.mean[part],
                                                         whole.coverage[part],
                                                         whole.opaque[part]), s))


def test_out_of_domain_raises_not_clamps(manifest, tmp_path):
    """A manifest domain of [0, 50] over data reaching 100%: refused before a
    tile is drawn, and nothing written. Clamped, every pixel above 50% would
    be drawn as 50%."""
    m = copy.deepcopy(manifest)
    next(l for l in m["layers"] if l["id"] == FLOOD)["domain"] = [0, 50]
    [cog] = make_export(tmp_path / "ee", stem="x", bbox=AREA)
    dst = tmp_path / "work" / "x.pmtiles"
    with pytest.raises(RT.DomainError, match=r"valid pixels of x.tif lie outside the legend's "
                                             r"domain \[0, 50\].*not clamped"):
        RT.render(cog, dst, spec(m), meta_for(cog))
    assert not dst.exists() and not dst.with_name("x.pmtiles.part").exists()


def test_a_drawn_value_off_the_legend_or_not_a_number_is_refused(manifest):
    s = spec(manifest)
    opaque = np.ones((1, 3), bool)
    for bad in (1.0 + 1e-6, -1e-6, float("nan")):
        mean = np.array([[0.5, bad, 0.25]])
        with pytest.raises(RT.DomainError, match="1 tile pixels"):
            RT.colourise(RT.Pixels(mean, np.ones((1, 3)), opaque), s)
    # Rounding slack is clipped, not refused: only a mean of in-domain values gets there.
    edge = RT.colourise(RT.Pixels(np.array([[1.0 + 1e-12, -1e-12]]), np.ones((1, 2)),
                                  np.ones((1, 2), bool)), s)
    assert [tuple(p) for p in edge[0]] == [drawn(1.0), drawn(0.0)]


# --- the archive ------------------------------------------------------------------


def test_pmtiles_roundtrip(rendered):
    cog, path, s, report = rendered
    with path.open("rb") as f:
        h = deserialize_header(f.read(127))
    assert h["tile_type"] == TileType.PNG
    assert h["tile_compression"] == Compression.NONE
    assert h["internal_compression"] == Compression.GZIP
    assert (h["min_zoom"], h["max_zoom"]) == (6, 13)
    assert h["clustered"]
    with rasterio.open(cog) as src:
        west, south, east, north = src.bounds
    assert (h["min_lon_e7"], h["min_lat_e7"], h["max_lon_e7"], h["max_lat_e7"]) == (
        math.floor(west * 1e7), math.floor(south * 1e7),
        math.ceil(east * 1e7), math.ceil(north * 1e7))
    assert h["min_lon_e7"] <= west * 1e7 and h["max_lat_e7"] >= north * 1e7

    meta = pmtiles_meta.read_metadata(path)
    assert meta["slmap"]["render"] == palettes.render_contract("water", [0, 100])
    assert meta["slmap"]["source_sha256"] == staging.data_digest(cog)
    assert meta["attribution"] == f"{SENTINEL}; unvalidated - see methods"
    assert (meta["format"], meta["tileSize"], meta["type"]) == ("png", 256, "overlay")

    tiles = read_all(path)
    assert set(tiles) == {(t.z, t.x, t.y) for t in mercantile.tiles(west, south, east, north,
                                                                     range(6, 14))}
    assert report.tiles_per_zoom == {z: sum(1 for t in tiles if t[0] == z) for z in range(6, 14)}


def test_bounds_round_outward():
    """The header's bounds hold the data: west and south rounded down to the
    1e-7 degree, east and north up."""
    assert RT.e7_bounds((-13.30000004, 8.30000004, -13.20000004, 8.40000004)) == (
        -133000001, 83000000, -132000000, 84000001)
    assert RT.e7_bounds((-13.3, 8.3, -13.2, 8.4)) == (-133000000, 83000000, -132000000, 84000000)


def test_wholly_transparent_tiles_are_written_too(manifest, tmp_path):
    """The app's pmtiles library returns no data for a missing tile, and what
    MapLibre then draws from a parent tile is untested; a present transparent
    tile has defined behaviour. The west 440 columns here are masked: more
    than two z13 tiles wide, so at least one whole tile column is empty."""
    f = np.full((100, 520), 0.37, np.float32)
    n = np.full((100, 520), 50, np.float32)
    f[:, :440] = n[:, :440] = C.EXPORT_NODATA
    west, north = -13.29, 8.45
    cog = write_source(tmp_path / "w.tif", f, n, west=west, north=north, a=PIXEL)
    RT.render(cog, tmp_path / "w.pmtiles", spec(manifest), meta_for(cog))
    tiles = read_all(tmp_path / "w.pmtiles")
    masked_east = west + 440 * PIXEL
    empty = [(13, x, y) for (z, x, y) in tiles
             if z == 13 and mercantile.bounds(x, y, z).east <= masked_east]
    assert empty
    for k in empty:
        assert not RT.decode_png(tiles[k]).any(), k


def test_the_metadata_block_is_the_shape_the_fake_mirrors(rendered, tmp_path):
    """fakes.fake_pmtiles stands in for this archive in the light tier's
    publish tests; the two `slmap` blocks must have the same fields."""
    import fakes

    _cog, path, s, _report = rendered
    fake = fakes.fake_pmtiles(tmp_path / "f.pmtiles", layer_id=FLOOD, render=s.contract,
                              unit=s.unit, source_sha256="ab" * 32, period="p")
    real, mirrored = (pmtiles_meta.read_metadata(p)["slmap"] for p in (path, fake))
    assert real.keys() == mirrored.keys()
    for k in ("render", "unit", "scale", "band", "masking", "resampling"):
        assert real[k] == mirrored[k], k


def test_binary_alpha_and_transparent_rgb_zero(rendered):
    for (z, x, y), data in read_all(rendered[1]).items():
        img = RT.decode_png(data)
        assert img.shape == (4, 256, 256) and img.dtype == np.uint8
        assert set(np.unique(img[3])) <= {0, 255}, (z, x, y)
        assert not img[:3, img[3] == 0].any(), (z, x, y)
        # colour type 6 (RGBA), 8 bits a channel: what MapLibre decodes.
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR"
        assert struct.unpack(">IIBB", data[16:26]) == (256, 256, 8, 6)
        # No tIME or text chunk: the same pixels must always be the same bytes,
        # or every render would get new content keys.
        assert png_chunks(data) == [b"IHDR", b"IDAT", b"IEND"], (z, x, y)


def png_chunks(data: bytes) -> list[bytes]:
    out, k = [], 8
    while k < len(data):
        (length,) = struct.unpack(">I", data[k:k + 4])
        tag = data[k + 4:k + 8]
        if not out or out[-1] != tag:
            out.append(tag)
        k += 12 + length
    return out


def test_every_opaque_colour_is_on_the_ramp(rendered):
    ramp = palettes.ramp_colours(WATER)
    by_zoom = {}
    for (z, _x, _y), data in read_all(rendered[1]).items():
        img = RT.decode_png(data)
        rgb = img[:3, img[3] == 255].T
        by_zoom.setdefault(z, set()).update(map(tuple, rgb.tolist()))
    assert set(by_zoom) == set(range(6, 14))
    for z, colours in by_zoom.items():
        assert colours, f"zoom {z} draws nothing"
        assert colours <= ramp, (z, sorted(colours - ramp)[:5])


def test_constant_field_is_one_colour_at_every_zoom(manifest, tmp_path):
    """Averaging a constant gives the constant, so every opaque pixel at
    every zoom is the legend's colour for it, half the field masked or not."""
    h = w = 300
    f = np.full((h, w), 0.37, np.float32)
    n = np.full((h, w), 50, np.float32)
    f[:, : w // 2] = n[:, : w // 2] = C.EXPORT_NODATA
    cog = write_source(tmp_path / "c.tif", f, n, west=-13.29, north=8.45, a=PIXEL)
    s = spec(manifest)
    path = tmp_path / "c.pmtiles"
    RT.render(cog, path, s, meta_for(cog))
    seen = set()
    for (z, _x, _y), data in read_all(path).items():
        img = RT.decode_png(data)
        colours = {tuple(p) for p in img.reshape(4, -1).T.tolist()}
        assert colours <= {drawn(float(np.float32(0.37))), (0, 0, 0, 0)}, z
        if drawn(float(np.float32(0.37))) in colours:
            seen.add(z)
    assert seen == set(range(6, 14))


def test_too_few_observations_is_transparent(manifest, tmp_path):
    """The export masks pixels under MIN_VALID_OBSERVATIONS; if that mask were
    ever lost, the tiler still would not paint them."""
    f = np.full((80, 80), 0.37, np.float32)
    n = np.full((80, 80), C.MIN_VALID_OBSERVATIONS - 1, np.float32)
    cog = write_source(tmp_path / "thin.tif", f, n, west=-13.29, north=8.45, a=PIXEL)
    RT.render(cog, tmp_path / "thin.pmtiles", spec(manifest), meta_for(cog))
    assert not any(RT.decode_png(d)[3].any() for d in read_all(tmp_path / "thin.pmtiles").values())


def test_render_is_deterministic(rendered, tmp_path):
    cog, first, s, _report = rendered
    again = tmp_path / "again.pmtiles"
    RT.render(cog, again, s, meta_for(cog))
    assert hashlib.sha256(again.read_bytes()).digest() == hashlib.sha256(
        first.read_bytes()).digest()


def test_render_refuses_a_destination_under_out(rendered, tmp_path, monkeypatch):
    """publish.py uploads whatever is in pipeline/out/: an archive gets there
    only after verify_tiles."""
    cog, _path, s, _report = rendered
    monkeypatch.setattr(C, "OUT", tmp_path / "out")
    with pytest.raises(ValueError, match="verify_tiles"):
        RT.render(cog, tmp_path / "out" / "x.pmtiles", s, meta_for(cog))
    assert not (tmp_path / "out").exists()


def test_render_refuses_a_spec_made_for_another_pixel_size(rendered, manifest, tmp_path):
    cog, _path, _s, _report = rendered
    with pytest.raises(RT.SpecError, match="native at zoom 13"):
        RT.render(cog, tmp_path / "x.pmtiles", spec(manifest, PIXEL / 3), meta_for(cog))


# --- the read-back ----------------------------------------------------------------


def test_verify_tiles_passes_a_good_render(rendered):
    cog, path, s, report = rendered
    v = RT.verify_tiles(path, s, report, cog, seed=1)
    assert v.tiles == sum(report.tiles_per_zoom.values())
    assert v.samples >= RT.SAMPLES * 0.9 and v.opaque_pixels > 100_000


def rewrite(src, dst, change=lambda tiles: tiles, edit_meta=lambda meta: meta):
    """Copy the archive at `src` to `dst` through the pmtiles Writer, with
    `change(tiles)` applied to the {(z, x, y): bytes} it holds and
    `edit_meta` to its metadata; its header otherwise as it was."""
    with src.open("rb") as f:
        header = deserialize_header(f.read(127))
    meta = edit_meta(pmtiles_meta.read_metadata(src))
    tiles = change(read_all(src))
    with dst.open("wb") as f:
        w = Writer(f)
        for (z, x, y), data in sorted(tiles.items(), key=lambda kv: zxy_to_tileid(*kv[0])):
            w.write_tile(zxy_to_tileid(z, x, y), data)
        w.finalize(header, meta)
    return dst


def repaint(data: bytes, paint) -> bytes:
    img = np.moveaxis(RT.decode_png(data), 0, -1).copy()
    paint(img)
    return RT.encode_png(img)


def busiest(tiles, z):
    return max((k for k in tiles if k[0] == z), key=lambda k: RT.decode_png(tiles[k])[3].sum())


def flip_a_byte(path, tmp_path, report):
    h = pmtiles_meta.read_header(path)
    data = bytearray(path.read_bytes())
    data[h.tile_data_offset + 60] ^= 0xFF
    (tmp_path / "t.pmtiles").write_bytes(bytes(data))
    return tmp_path / "t.pmtiles", report


def swap_two_tiles(path, tmp_path, report):
    """Two tiles' bytes exchanged, as a directory offset bug or a collision in
    the Writer's hash()-based deduplication would: each is a valid PNG of
    on-ramp colours, so only the recorded hashes are sure to see it."""
    def swap(tiles):
        a, b = sorted((k for k in tiles if k[0] == 13),
                      key=lambda k: RT.decode_png(tiles[k])[3].sum())[-2:]
        tiles[a], tiles[b] = tiles[b], tiles[a]
        return tiles
    return rewrite(path, tmp_path / "t.pmtiles", swap), report


def drop_an_entry(path, tmp_path, report):
    def drop(tiles):
        del tiles[max(tiles)]
        return tiles
    return rewrite(path, tmp_path / "t.pmtiles", drop), report


def one_off_ramp_pixel(path, tmp_path, report):
    """One pixel in a colour the ramp never has, the tile's recorded hash
    updated so only the colour check can see it."""
    shas = dict(report.tile_sha256)

    def paint(tiles):
        k = busiest(tiles, 13)
        tiles[k] = repaint(tiles[k], lambda img: img.__setitem__((100, 100), (1, 2, 3, 255)))
        shas[zxy_to_tileid(*k)] = hashlib.sha256(tiles[k]).hexdigest()
        return tiles
    out = rewrite(path, tmp_path / "t.pmtiles", paint)
    return out, RT.RenderReport(report.tiles_per_zoom, shas, out.stat().st_size)


def a_wrong_colour_on_the_ramp(path, tmp_path, report):
    """Every opaque pixel of one tile drawn as 0%: on the ramp, so only the
    independent re-derivation can see it."""
    shas = dict(report.tile_sha256)

    def paint(tiles):
        k = busiest(tiles, 13)
        tiles[k] = repaint(tiles[k], lambda img: img.__setitem__(img[..., 3] == 255,
                                                                 drawn(0.0)))
        shas[zxy_to_tileid(*k)] = hashlib.sha256(tiles[k]).hexdigest()
        return tiles
    out = rewrite(path, tmp_path / "t.pmtiles", paint)
    return out, RT.RenderReport(report.tiles_per_zoom, shas, out.stat().st_size)


def a_header_bound_rounded_inward(path, tmp_path, report):
    """The west edge 1e-7 degrees in, every tile intact: a client clips the
    layer to the header's bounds, so the last sliver of data would never be
    drawn, and only the header check sees it."""
    with path.open("rb") as f:
        header = deserialize_header(f.read(127))
    header["min_lon_e7"] += 1
    meta, tiles = pmtiles_meta.read_metadata(path), read_all(path)
    out = tmp_path / "t.pmtiles"
    with out.open("wb") as f:
        w = Writer(f)
        for (z, x, y), data in sorted(tiles.items(), key=lambda kv: zxy_to_tileid(*kv[0])):
            w.write_tile(zxy_to_tileid(z, x, y), data)
        w.finalize(header, meta)  # Writer keeps the bounds, zooms and centre given
    return out, RT.RenderReport(report.tiles_per_zoom, report.tile_sha256, out.stat().st_size)


def _repaint_one(path, tmp_path, report, rgba, where_alpha):
    """One pixel of the busiest z13 tile, chosen where alpha is
    `where_alpha`, repainted `rgba`; the tile's recorded hash updated so only
    the pixel checks can see it."""
    shas = dict(report.tile_sha256)

    def change(tiles):
        k = busiest(tiles, 13)
        j, i = map(int, np.argwhere(RT.decode_png(tiles[k])[3] == where_alpha)[0])
        tiles[k] = repaint(tiles[k], lambda img: img.__setitem__((j, i), rgba))
        shas[zxy_to_tileid(*k)] = hashlib.sha256(tiles[k]).hexdigest()
        return tiles
    out = rewrite(path, tmp_path / "t.pmtiles", change)
    return out, RT.RenderReport(report.tiles_per_zoom, shas, out.stat().st_size)


def a_half_transparent_pixel(path, tmp_path, report):
    """Partial alpha blends with whatever is under it: on screen it is a
    colour the legend never shows."""
    return _repaint_one(path, tmp_path, report, (0, 0, 0, 128), 255)


def a_transparent_pixel_with_colour(path, tmp_path, report):
    """Invisible at its own pixel, but the map's linear filtering above z13
    can blend its colour into the pixels beside it."""
    return _repaint_one(path, tmp_path, report, (5, 5, 5, 0), 0)


@pytest.mark.parametrize("corrupt, finds", [
    (flip_a_byte, "tile bytes"),
    (swap_two_tiles, "tile bytes"),
    (drop_an_entry, "missing: 13/"),
    (one_off_ramp_pixel, "off the ramp"),
    (a_wrong_colour_on_the_ramp, "re-derived"),
    (a_header_bound_rounded_inward, "header: bounds"),
    (a_half_transparent_pixel, "alpha: "),
    (a_transparent_pixel_with_colour, "transparent: "),
])
def test_verify_tiles_detects_corruption(rendered, tmp_path, corrupt, finds):
    cog, path, s, report = rendered
    bad, bad_report = corrupt(path, tmp_path, report)
    with pytest.raises(RT.TilesInvalid) as e:
        RT.verify_tiles(bad, s, bad_report, cog, samples=2000)
    assert any(finds in p for p in e.value.problems), e.value.problems


def test_an_archive_over_the_size_limit_fails_verification(rendered, monkeypatch):
    """Far larger than a country archive should be means something upstream
    went wrong: the run stops before the file is moved or uploaded."""
    cog, path, s, report = rendered
    monkeypatch.setattr(C, "MAX_ARTEFACT_BYTES", path.stat().st_size - 1)
    with pytest.raises(RT.TilesInvalid, match="over config.MAX_ARTEFACT_BYTES"):
        RT.verify_tiles(path, s, report, cog, samples=100)


def test_verify_tiles_detects_a_legend_the_tiles_were_not_rendered_under(rendered, tmp_path):
    """Tiles rendered under one domain, checked against a spec with another:
    the metadata says which, and so do the pixels."""
    cog, path, s, report = rendered
    other = RT.RenderSpec(**{**s.__dict__, "contract": {**s.contract, "domain": [0, 80]}})
    with pytest.raises(RT.TilesInvalid) as e:
        RT.verify_tiles(path, other, report, cog, samples=500)
    text = "\n".join(e.value.problems)
    assert "slmap.render" in text and "re-derived" in text


def test_verify_tiles_detects_tiles_of_other_numbers(rendered, tmp_path):
    """Tiles checked against a COG they were not rendered from."""
    _cog, path, s, report = rendered
    [other] = make_export(tmp_path / "ee", stem="other", bbox=AREA, seed=99)
    with pytest.raises(RT.TilesInvalid, match="slmap.source_sha256"):
        RT.verify_tiles(path, s, report, other, samples=500)


def test_verify_tiles_reads_the_metadata_publish_reads(rendered, tmp_path):
    """The `slmap` block publish.py checks against the manifest is read back
    with publish.py's own reader: a unit that drifted fails here first."""
    cog, path, s, report = rendered

    def drift(meta):
        meta["slmap"]["unit"] = "%"
        return meta
    bad = rewrite(path, tmp_path / "t.pmtiles", edit_meta=drift)
    bad_report = RT.RenderReport(report.tiles_per_zoom, report.tile_sha256, bad.stat().st_size)
    with pytest.raises(RT.TilesInvalid, match="slmap.unit is '%'"):
        RT.verify_tiles(bad, s, bad_report, cog, samples=100)


# --- end to end -------------------------------------------------------------------


RUN = R.expected_run(date(2026, 11, 25), canary=True, nonce="77")
OP = "projects/slmap-test/operations/OP"


def test_tiler_output_passes_publish_and_stays_held(manifest, tmp_path, monkeypatch, capsys):
    """The path PROCESS will take, offline: a split export merged, the
    download COG written and tagged, the tiles rendered from it and read
    back, both moved into pipeline/out/ — and publish.py's own checks, in a
    dry run, accept the pair and keep the layer held at pending."""
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(C, "OUT", out)
    work = tmp_path / "work"

    paths = make_export(work / "ee", stem=RUN.description, bbox=RUN.bbox, split=(2, 2))
    merged = staging.merge(staging.inspect_tiles(paths, R.EXPORT), work / "merged.tif", R.EXPORT)
    digest = staging.data_digest(merged)
    tags = R.download_tags(manifest, RUN, source_sha256=digest, ee_operation=OP,
                           git_sha="2" * 40)
    cog = staging.write_download_cog(merged, work / "downloads" / f"{FLOOD}.tif", tags)

    with rasterio.open(cog) as src:
        pixel = src.transform.a
    s = RT.spec_for(manifest, R.LAYER_ID, pixel, scale=R.DISPLAY_SCALE)
    meta = RT.TileMeta(
        period=RUN.period, params_hash=RUN.params_hash, source_sha256=digest,
        packager=tags["SLMAP_PACKAGER"], gate=tags["SLMAP_GATE"], ee_operation=OP,
        git_sha="2" * 40, attribution=RT.attribution(SENTINEL, R.flood_layer(manifest)["citation"]),
    )
    tiles = work / f"{FLOOD}.pmtiles"
    report = RT.render(cog, tiles, s, meta)
    RT.verify_tiles(tiles, s, report, cog)

    (out / "downloads").mkdir()
    os.replace(tiles, out / f"{FLOOD}.pmtiles")
    os.replace(cog, out / "downloads" / f"{FLOOD}.tif")
    assert publish.main(["--dry-run", "--fail-on-orphans"]) == 0
    text = capsys.readouterr().out
    assert f"{FLOOD}.{publish.sha256_of(out / f'{FLOOD}.pmtiles')[:16]}.pmtiles" in text
    assert f"downloads/{FLOOD}." in text
    assert "HELD at pending: flood-frequency" in text

    matched, _ = publish.discover(manifest)
    block = publish.check_artefacts(manifest, matched)[FLOOD]
    assert block["source_sha256"] == digest == publish.cog_tags(
        out / "downloads" / f"{FLOOD}.tif")["SLMAP_SOURCE_SHA256"]
    assert block["period"] == RUN.period and block["gate"].startswith("held: ")
