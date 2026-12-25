"""Digital Earth Africa's tiles, joined and put on the map's grid.

The numbers are theirs. What can go wrong here is where they are put: a tile in
its neighbour's place, or an average that is a pixel off, would look like a map
and be one of somewhere else.
"""
import config as C
import deafrica as D
import numpy as np
import pytest
from dea_store import FakeStore
from rasterio.transform import from_origin
from rasterio.warp import transform

PRODUCT = D.Product("ndvi_anomaly")
WEST, EAST = D.Tile(168, 88), D.Tile(169, 88)


def lon_lat(column: float, row: float, frame: D.Frame) -> tuple[float, float]:
    x, y = frame.transform * (column, row)
    [lon], [lat] = transform(D.CRS, "EPSG:4326", [x], [y])
    return lon, lat


def test_sierra_leone_is_twenty_tiles():
    tiles = D.tiles_over(C.BBOX)
    assert {t.x for t in tiles} == set(range(167, 171))
    assert {t.y for t in tiles} == set(range(86, 91))
    assert len(tiles) == 20


def test_names_are_the_ones_in_the_bucket():
    assert PRODUCT.key(D.Tile(168, 88), "2026-11--P1M", "ndvi_mean") == (
        "ndvi_anomaly/1-0-0/x168/y088/2026-11--P1M/"
        "ndvi_anomaly_x168y088_2026-11--P1M_ndvi_mean.tif"
    )


def test_a_period_counts_only_when_every_tile_has_it(tmp_path):
    store = FakeStore(tmp_path)
    store.held = {
        (PRODUCT.name, WEST): {"2026-09--P1M", "2026-10--P1M", "2026-11--P1M", "2026--P1Y"},
        (PRODUCT.name, EAST): {"2026-09--P1M", "2026-10--P1M"},
    }
    sea = D.Tile(167, 86)
    have = D.covered(store, PRODUCT, [WEST, EAST, sea], r"\d{4}-\d{2}--P1M")
    assert set(have) == {WEST, EAST}
    assert D.in_all(have) == ["2026-09--P1M", "2026-10--P1M"]
    assert D.in_all({}) == []


def test_a_tile_of_land_that_has_nothing_is_not_taken_for_the_sea(tmp_path):
    """Its district would be blank, and nothing would say so."""
    store = FakeStore(tmp_path)
    store.held = {(PRODUCT.name, WEST): {"2026-11--P1M"}}
    with pytest.raises(D.DEAfricaError, match=f"nothing for {EAST.name}"):
        D.covered(store, PRODUCT, [WEST, EAST, D.Tile(167, 86)], r"\d{4}-\d{2}--P1M")


def test_a_file_made_again_in_one_tile_is_noticed(tmp_path):
    store = FakeStore(tmp_path)
    store.held = {(PRODUCT.name, t): {"2025-11--P1M", "2026-11--P1M"} for t in (WEST, EAST)}
    given = store, PRODUCT, [WEST, EAST], ["2025-11--P1M", "2026-11--P1M"], ["ndvi_mean"]
    before = D.fingerprint(*given)
    assert D.fingerprint(*given) == before
    listed, key = store.prints, PRODUCT.key(EAST, "2025-11--P1M", "ndvi_mean")
    store.prints = lambda product, tile: {k: "another" if k == key else v
                                          for k, v in listed(product, tile).items()}
    assert D.fingerprint(*given) != before


def test_the_bucket_is_read_to_the_last_page(monkeypatch):
    """It lists a thousand files at a time, and says where the next begin."""
    asked = []

    def get(url):
        asked.append(url)
        last = "continuation-token" in url
        key = PRODUCT.key(WEST, "2026-11--P1M" if last else "2026-10--P1M", "ndvi_mean")
        more = "" if last else "<NextContinuationToken>t/1=</NextContinuationToken>"
        return (f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{more}'
                f"<Contents><Key>{key}</Key><ETag>&quot;{int(last)}&quot;</ETag></Contents>"
                "</ListBucketResult>").encode()

    monkeypatch.setattr(D.web, "get", get)
    assert D.Store("https://bucket.test").prints(PRODUCT, WEST) == {
        PRODUCT.key(WEST, "2026-10--P1M", "ndvi_mean"): '"0"',
        PRODUCT.key(WEST, "2026-11--P1M", "ndvi_mean"): '"1"'}
    assert len(asked) == 2 and "t%2F1%3D" in asked[1]


def test_every_tile_lands_in_its_own_place(tmp_path):
    store = FakeStore(tmp_path)
    tiles = [D.Tile(168, 87), D.Tile(168, 88), D.Tile(169, 88)]
    for n, tile in enumerate(tiles, 1):
        store.put(PRODUCT, tile, "p", "b", n, dtype="int16")
    frame = D.Frame.of(tiles)
    got = D.mosaic(store, PRODUCT, "p", "b", tiles, frame, fill=-1, dtype="int16", work=tmp_path)
    assert got.shape == frame.shape == (6400, 6400)
    # North is up: y088 is above y087. There is no x169/y087.
    assert (got[:3200, :3200] == 2).all()
    assert (got[:3200, 3200:] == 3).all()
    assert (got[3200:, :3200] == 1).all()
    assert (got[3200:, 3200:] == -1).all()


def test_a_tile_that_is_not_where_its_name_says_is_refused(tmp_path):
    store = FakeStore(tmp_path)
    moved = from_origin(D.ORIGIN[0] + 168 * D.TILE_M + 30, D.ORIGIN[1] + 89 * D.TILE_M, 30, 30)
    store.put(PRODUCT, WEST, "p", "b", 1, transform=moved)
    with pytest.raises(D.DEAfricaError, match="is not tile x168y088"):
        D.mosaic(store, PRODUCT, "p", "b", [WEST], D.Frame.of([WEST]), fill=0, dtype="float32",
                 work=tmp_path)


def test_averages_land_on_the_ground_they_came_from():
    """A field that is its own longitude, and one that is its own latitude:
    after the move to degrees, each pixel has to say where it is."""
    frame = D.Frame.of([WEST])
    centres, known = np.arange(D.TILE_PX) + 0.5, np.linspace(0, D.TILE_PX, 65)
    lon = np.interp(centres, known, [lon_lat(k, 0, frame)[0] for k in known])
    lat = np.interp(centres, known, [lon_lat(0, k, frame)[1] for k in known])
    everywhere = np.ones(frame.shape, bool)
    for field, of in ((np.broadcast_to(lon, frame.shape), 0),
                      (np.broadcast_to(lat[:, None], frame.shape), 1)):
        values, valid, grid = D.to_degrees(field, everywhere, frame, 90)
        r, c = np.nonzero(valid)
        inside = (r > r.min() + 2) & (r < r.max() - 2) & (c > c.min() + 2) & (c < c.max() - 2)
        r, c = r[inside][::997], c[inside][::997]
        there = grid * (c + 0.5, r + 0.5)
        # A tenth of a pixel, which is nine metres.
        assert np.abs(values[r, c] - there[of]).max() < 0.1 * grid.a


def test_a_pixel_needs_half_of_its_ground():
    frame = D.Frame.of([WEST])
    valid = np.zeros(frame.shape, bool)
    valid[:, :1600] = True
    values = np.where(valid, 1.5, 1000.0)  # what is not valid must not count
    out, ok, _ = D.to_degrees(values, valid, frame, 90)
    assert out[ok] == pytest.approx(1.5)
    share = ok.sum() * 90 * 90 / (1600 * 3200 * 900)
    assert share == pytest.approx(1, abs=0.03)


@pytest.mark.parametrize("piece", [7, 1000])
@pytest.mark.parametrize("metres", [0, 25, 60, 250])
def test_what_adds_up_around_a_pixel(metres, piece):
    """Against every pixel measured to every other, in one piece and in small ones, with
    numbers below zero among them."""
    wide, tall = 34.0, 26.0
    values = np.random.default_rng(5).integers(-1, 3, (50, 41), dtype=np.int8)
    r, c = np.mgrid[:50, :41]
    total = np.array([[values[np.hypot((r - y) * tall, (c - x) * wide) <= metres].sum(dtype=int)
                       for x in range(41)] for y in range(50)])
    for least in (-1, 1, int(np.median(total)) + 1):
        got = D.adds_up(values, metres, wide, tall, least, piece)
        assert got.dtype == bool and (got == (total >= least)).all()


def test_the_country_is_where_it_should_be():
    frame = D.Frame.of(D.tiles_over(C.BBOX))
    land = D.land(frame)
    # 72,000 square kilometres, give or take the shore and the rivers' mouths.
    assert land.sum() * 0.0009 == pytest.approx(72_300, rel=0.02)


def test_the_country_is_cut_to_the_outline_that_names_it_in_a_recipe(only_the_west):
    only_the_west()
    land = D.land(D.Frame.of(D.tiles_over(C.BBOX)))
    # The Freetown peninsula and its islands: under 1% of the country.
    assert 0 < land.sum() * 0.0009 < 1_000
