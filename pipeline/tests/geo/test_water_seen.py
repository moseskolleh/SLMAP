"""How often a place was water, out of the views that count, and what gets no value.

The counts are Digital Earth Africa's. What can go wrong here is the adding up,
and saying "never" where the truth is "nobody could see". The second half is about
check_places.py, whose numbers are what docs/flood-check.md is written from."""
import json
import math
import re
import urllib.parse
from types import SimpleNamespace

import config as C
import deafrica as D
import fields
import numpy as np
import pytest
import rasterio
import rasterio.features
from dea_store import FakeFootprint, FakeStore
from flood import check_places as K
from flood import water_seen as F
from rasterio.warp import transform

#: All of it is land, in the middle of the country.
TILE = D.Tile(168, 88)
#: All sea, and one with the coast across it.
SEA, COAST = D.Tile(167, 86), D.Tile(168, 86)
#: The one with Freetown in it, and the sea in front of it.
FREETOWN = D.Tile(167, 88)
ENOUGH = C.WOFS_MIN_CLEAR_VIEWS
SHAPE = (D.TILE_PX, D.TILE_PX)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE, SEA])
    # A map of the whole country at 30 m, a dozen times over, takes a minute.
    monkeypatch.setattr(C, "WOFS_PIXEL_M", 90)
    monkeypatch.setattr(F.towns, "Footprint", FakeFootprint)
    return FakeStore(tmp_path / "dea")


def year(store, name: int, *, wet=0, clear=ENOUGH, tile=TILE):
    period = f"{name}--P1Y"
    store.put(F.ANNUAL, tile, period, "count_wet", wet, dtype="int16")
    store.put(F.ANNUAL, tile, period, "count_clear", clear, dtype="int16")


def left(share: float, one, other):
    """`one` in the left `share` of the tile and `other` in the rest."""
    return np.broadcast_to(np.where(np.arange(D.TILE_PX) < share * D.TILE_PX, one, other), SHAPE)


def drawn(field):
    """The value of every pixel that has one."""
    with rasterio.open(field.path) as src:
        assert src.descriptions == (F.BAND,)
        band = src.read(1)
        return band[band != src.nodata]


def made(store, tmp_path):
    return drawn(F.plan(store).build(tmp_path))


def share_drawn(values, tile_share=1.0):
    """How much of the tile has a value, as a fraction of `tile_share` of it."""
    return values.size * C.WOFS_PIXEL_M**2 / (D.TILE_M**2 * tile_share)


# --- the sum ---------------------------------------------------------------------------


def test_the_years_are_added_before_they_are_divided(store, tmp_path):
    """10 of 100 and 10 of 25 are 20 of 125, which is 16%, and not the mean of
    10% and 40%."""
    year(store, 2015, wet=10, clear=100)
    year(store, 2016, wet=10, clear=25)
    field = F.plan(store).build(tmp_path)
    assert drawn(field) == pytest.approx(16)
    assert field.period == "2015-2016"
    assert field.updated == "2016--P-28T00:00:00Z"  # the newest year's, as the fake store has it


def test_the_band_says_that_it_is_percent(store, tmp_path):
    """wofs.py writes the same thing as a fraction, and a threshold that is one,
    0.20, would take ground that was wet in a fifth of a percent of its views."""
    year(store, 2015, wet=30, clear=100)
    field = F.plan(store).build(tmp_path)
    assert field.band.startswith("percent")
    assert drawn(field) == pytest.approx(30)  # which also asks for that name in the file


def test_a_year_without_a_picture_counts_for_nothing(store, tmp_path):
    """-999 is "no picture". Added up as a number it would make a desert of a
    lake, or the other way about."""
    year(store, 2015, wet=20, clear=100)
    year(store, 2016, wet=left(0.5, F.EMPTY, 20), clear=left(0.5, F.EMPTY, 100))
    values = made(store, tmp_path)
    assert values == pytest.approx(20)
    # 100 less 999 would be too few views, and that half would just be gone.
    assert share_drawn(values) == pytest.approx(1, abs=0.03)


def test_a_large_sum_does_not_run_over(store, tmp_path):
    for y in (2015, 2016, 2017):
        year(store, y, wet=3_000, clear=30_000)
    wet, clear = F.sums(store, TILE, [f"{y}--P1Y" for y in (2015, 2016, 2017)], tmp_path)
    assert wet.dtype == clear.dtype == np.int32
    assert (wet == 9_000).all() and (clear == 90_000).all()


@pytest.mark.parametrize(("wet", "clear"), [(6, 5), (-1, 5), (F.EMPTY, 5), (0, F.EMPTY)])
def test_what_is_not_a_count_stops_the_layer(store, tmp_path, wet, clear):
    year(store, 2015, wet=left(0.01, wet, 0), clear=left(0.01, clear, 100))
    with pytest.raises(D.DEAfricaError, match="not counts of views"):
        F.plan(store).build(tmp_path)


def test_what_it_says_of_the_map_when_it_makes_it(store, tmp_path, capsys):
    """docs/flood-check.md takes the share of the map that is exactly zero from
    this line. Little is not never, and ground without a value is in neither."""
    along = np.arange(D.TILE_PX) / D.TILE_PX
    wet = np.select([along < 0.5, along < 0.7, along < 0.8, along < 0.9], [0, 1, 4, 5], 80)
    year(store, 2015, wet=np.broadcast_to(wet, SHAPE), clear=100)
    F.plan(store).build(tmp_path)
    out = capsys.readouterr().out
    assert "2015 to 2015: 100.0% of the country has a value, 0.0% was not seen often enough, " \
           "0.0% is left out as Freetown and 0.0% as other towns. 10.0% is permanent water" in out
    [never, often] = re.findall(r"never seen wet: ([\d.]+)% .* or more: ([\d.]+)%", out)[0]
    assert float(never) == pytest.approx(50, abs=0.3)
    assert float(often) == pytest.approx(20, abs=0.3)


# --- what has no value ---------------------------------------------------------------------------


def test_too_few_clear_views_is_no_value_and_never_zero(store, tmp_path):
    year(store, 2015, wet=0, clear=left(0.5, ENOUGH - 1, ENOUGH))
    values = made(store, tmp_path)
    assert (values == 0).all()
    assert share_drawn(values, 0.5) == pytest.approx(1, abs=0.03)


def test_steep_ground_that_is_never_counted_is_no_value(store, tmp_path):
    """Their count of clear views there is a plain 0, not -999."""
    year(store, 2015, wet=left(0.25, 0, 10), clear=left(0.25, 0, 100))
    values = made(store, tmp_path)
    assert values == pytest.approx(10)
    assert share_drawn(values, 0.75) == pytest.approx(1, abs=0.03)


@pytest.mark.parametrize("wet", [100, 150, 200])
def test_rivers_have_the_top_of_the_legend(store, tmp_path, wet):
    """However often they were water. Left empty, they would have the lines on the map
    that stand for "not known"."""
    top = 100 * C.WOFS_PERMANENT_WATER
    year(store, 2015, wet=left(0.25, wet, 20), clear=200)
    values = made(store, tmp_path)
    assert share_drawn(values) == pytest.approx(1, abs=0.03)
    assert values.max() == top
    assert (values == top).mean() == pytest.approx(0.25, abs=0.01)
    assert (values == 10).mean() == pytest.approx(0.75, abs=0.01)


def test_a_river_is_held_at_the_top_before_the_mean_is_taken(store, tmp_path):
    """docs/methods/water-seen.md, steps 4 and 5. The other way about, a pixel of the
    map with a sliver of river in it would be as dark as the river itself."""
    river = np.arange(D.TILE_PX) % 4 == 0  # one pixel wide, and always water
    year(store, 2015, wet=np.broadcast_to(np.where(river, 100, 0), SHAPE), clear=100)
    values = made(store, tmp_path)
    assert values.mean() == pytest.approx(F.top() / 4, rel=0.01)


def test_the_layer_does_not_use_an_old_copy_of_a_year(store, tmp_path, monkeypatch):
    """A year that is made again has the name it had, and a file that is there already
    is not downloaded. So other files have a folder of their own."""
    year(store, 2015)
    folders = []
    monkeypatch.setattr(F, "build", lambda store, tiles, made, work, towns_in: folders.append(work))
    F.plan(store).build(tmp_path)
    F.plan(store).build(tmp_path)
    store.made[F.ANNUAL.name, "2015--P1Y"] = "2027-02-01T00:00:00Z"
    F.plan(store).build(tmp_path)
    assert folders[0] == folders[1] != folders[2]


def test_the_layer_does_not_use_an_old_copy_of_the_towns(store, tmp_path):
    """The same goes for the map of the towns, if DLR makes that again."""
    year(store, 2015)
    folders = []

    class Noted(FakeFootprint):
        def over(self, frame, work):
            folders.append(work)
            return super().over(frame, work)

    for name in ("2019", "2019", "made again"):
        F.plan(store, Noted(name=name)).build(tmp_path)
    assert folders[0] == folders[1] != folders[2]


def test_the_legend_has_to_end_where_the_layer_does(store, tmp_path, monkeypatch):
    year(store, 2015)
    monkeypatch.setattr(C, "WOFS_PERMANENT_WATER", 0.6)
    with pytest.raises(ValueError, match="legend of water-seen"):
        F.plan(store).build(tmp_path)


# --- Freetown ------------------------------------------------------------------------------------


def places_in_freetown():
    """Every spot that docs/flood-check.md is about: the four, and the other positions."""
    doc = json.loads((C.DATA / "places-freetown.json").read_text())
    ours = [dict(zip(doc["columns"], row, strict=False)) for row in doc["places"]]
    return [(p["id"], p["lng"], p["lat"]) for p in ours if p["id"] in K.FREETOWN] + \
           [(p.id, p.lng, p.lat) for p in K.SECOND]


def test_freetown_has_no_value_whatever_the_record_says(store, tmp_path, monkeypatch, capsys):
    """Wet or dry, seen often or not: its zeros are known to be false. Around it the
    layer goes on."""
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [FREETOWN])
    monkeypatch.setattr(C, "WOFS_PIXEL_M", 30)
    year(store, 2015, wet=left(0.7, 0, 100), clear=200, tile=FREETOWN)
    field = F.plan(store).build(tmp_path)
    assert not re.search(r" 0\.0% is left out as Freetown", capsys.readouterr().out)
    with rasterio.open(field.path) as src:
        band = src.read(1)

        def at(lng, lat):
            return band[src.index(lng, lat)]

        assert len(places_in_freetown()) == len(K.FREETOWN) + len(K.SECOND)
        for name, lng, lat in places_in_freetown():
            assert at(lng, lat) == src.nodata, name
        # Regent, Waterloo and Lungi, which are not in the city.
        for lng, lat in ((-13.2185, 8.4355), (-13.0696, 8.339), (-13.2266, 8.6402)):
            assert at(lng, lat) != src.nodata, (lng, lat)
        # And no pixel whose middle is in the city.
        inside = rasterio.features.rasterize(fields.districts(["SL0402"]), band.shape,
                                             transform=src.transform).astype(bool)
    assert inside.sum() > 50_000
    assert not (band[inside] != src.nodata).any()


# --- the other towns ------------------------------------------------------------------------------


def test_a_town_has_no_value_but_its_river_has(store, tmp_path, capsys):
    """Dry, wet now and then, and always wet, in the town and out of it. Only what is
    known to be water is still drawn in it: its zeros say no more than Freetown's."""
    row = np.arange(D.TILE_PX)[:, None] / D.TILE_PX
    wet = np.broadcast_to(np.select([row < 0.4, row < 0.8], [0, 20], 90), SHAPE)
    year(store, 2015, wet=wet, clear=100)
    town = FakeFootprint(lambda frame: left(0.25, True, False))
    values = drawn(F.plan(store, town).build(tmp_path))
    assert "2015 to 2015: 80.0% of the country has a value, 0.0% was not seen often enough, " \
           "0.0% is left out as Freetown and 20.0% as other towns. 20.0% is permanent water" \
           in capsys.readouterr().out
    size = D.TILE_M**2 / C.WOFS_PIXEL_M**2
    for value, share in ((0, 0.4 * 0.75), (20, 0.4 * 0.75), (50, 0.2)):
        assert (np.abs(values - value) < 1e-3).sum() / size == pytest.approx(share, abs=0.01)


def test_another_map_of_the_towns_is_another_recipe(store):
    store.held[F.ANNUAL.name, TILE] = {"2015--P1Y"}
    one, other = (F.plan(store, FakeFootprint(name=n)).recipe for n in ("2019", "a later one"))
    assert one != other
    assert one == F.plan(store, FakeFootprint(name="2019")).recipe


def test_the_towns_are_credited():
    assert "World Settlement Footprint" in F.CREDIT and "DLR" in F.CREDIT


def test_judging_a_pixel():
    wet = np.array([0, 0, 1, 24, 25, 50, 0], np.int32)
    clear = np.array([0, 49, 50, 50, 50, 50, 50], np.int32)
    percent, enough, permanent = F.judge(wet, clear)
    assert enough.tolist() == [False, False, True, True, True, True, True]
    assert permanent.tolist() == [False, False, False, False, True, True, False]
    assert percent[enough].tolist() == [2, 48, 50, 100, 0]


@pytest.mark.parametrize("percent", range(1, 100))
def test_a_pixel_at_the_limit_is_permanent_water(monkeypatch, percent):
    """At any limit, 55% too, although 100 * 0.55 is a little more than 55."""
    monkeypatch.setattr(C, "WOFS_PERMANENT_WATER", percent / 100)
    _, _, permanent = F.judge(np.array([percent - 1, percent]), np.array([100, 100]))
    assert permanent.tolist() == [False, True]


def test_no_pixel_with_enough_views_is_an_error(store, tmp_path):
    year(store, 2015, clear=ENOUGH - 1)
    with pytest.raises(D.DEAfricaError, match="no pixel has"):
        F.plan(store).build(tmp_path)


def test_only_the_country_is_drawn(store, tmp_path, monkeypatch):
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [COAST, SEA])
    year(store, 2015, wet=1, clear=100, tile=COAST)
    year(store, 2015, wet=1, clear=100, tile=SEA)
    values = made(store, tmp_path)
    ground = D.land(D.Frame.of([COAST])).mean()
    assert 0.1 < ground < 0.9
    # A pixel is drawn when half of it is land, so the shore evens out.
    assert share_drawn(values, ground) == pytest.approx(1, abs=0.03)
    # A tile without land is not downloaded.
    assert not [k for k in store.fetched if SEA.name in k]


def test_a_flood_is_drawn_where_it_was(store, tmp_path, monkeypatch):
    """The tiles are cut down to the country before they are moved onto the
    map's grid. The cut must not shift them: this looks a wet square up again
    by its longitude and latitude, in a tile that is half sea."""
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [COAST, SEA])
    monkeypatch.setattr(C, "WOFS_PIXEL_M", 30)
    row, column = 400, 2400  # inland
    wet = np.zeros(SHAPE, np.int16)
    wet[row - 10:row + 10, column - 10:column + 10] = 30
    year(store, 2015, wet=wet, clear=100, tile=COAST)
    year(store, 2015, tile=SEA)
    field = F.plan(store).build(tmp_path)
    x, y = D.Frame.of([COAST]).transform * (column, row)
    [lon], [lat] = transform(D.CRS, "EPSG:4326", [x], [y])
    with rasterio.open(field.path) as src:
        band = np.ma.masked_equal(src.read(1), src.nodata)
        r, c = np.nonzero(band.filled(0) > 15)
        assert band.max() == pytest.approx(30)
        middle = src.transform * (c.mean() + 0.5, r.mean() + 0.5)
    # A third of a pixel, which is ten metres.
    assert abs(middle[0] - lon) < 1e-4 and abs(middle[1] - lat) < 1e-4


# --- which years ---------------------------------------------------------------------------------


def test_a_year_counts_only_when_every_tile_has_it(store):
    year(store, 2014, clear=1)
    year(store, 2015)
    year(store, 2016)
    store.held[F.ANNUAL.name, SEA] = {"2014--P1Y", "2015--P1Y"}
    assert list(F.plan(store).recipe["years"]) == ["2015--P1Y"]


@pytest.mark.parametrize("years", [(2016, 2017), (2015, 2017), (2013, 2014)])
def test_a_missing_year_is_an_error(store, years):
    """The map says "since 2015"."""
    for y in years:
        store.held.setdefault((F.ANNUAL.name, TILE), set()).add(f"{y}--P1Y")
    with pytest.raises(D.DEAfricaError, match="does not have every year from 2015"):
        F.plan(store)


def test_land_without_a_listing_is_an_error_and_not_a_hole(store, monkeypatch):
    """A tile that is all sea has no years, and that is as it should be."""
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE, COAST, SEA])
    store.held[F.ANNUAL.name, TILE] = {"2015--P1Y"}
    with pytest.raises(D.DEAfricaError, match=f"{F.ANNUAL.name}.*{COAST.name}"):
        F.plan(store)
    store.held[F.ANNUAL.name, COAST] = {"2015--P1Y"}
    F.plan(store)


def test_a_year_that_is_made_again_is_another_recipe(store, tmp_path):
    """Under the same name, as Digital Earth Africa does it. The layer then also
    has to say that it is newer, though the last year is the same."""
    year(store, 2015)
    year(store, 2016)
    before = F.plan(store)
    store.made[F.ANNUAL.name, "2015--P1Y"] = "2027-02-01T00:00:00Z"
    after = F.plan(store)
    assert after.recipe != before.recipe
    assert after.build(tmp_path).updated == "2027-02-01T00:00:00Z"


def test_one_tile_that_is_made_again_is_another_recipe(store, monkeypatch):
    """The dates of the years are read from one tile, and this is not that one."""
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE, COAST])
    for tile in (TILE, COAST):
        store.held[F.ANNUAL.name, tile] = {"2015--P1Y"}
    before, prints = F.plan(store).recipe, store.prints
    remade = []
    monkeypatch.setattr(store, "prints", lambda product, tile: {
        **prints(product, tile), **{key: "another" for key in remade if f"/{tile.path}/" in key}})
    assert F.plan(store).recipe == before
    for tile in (TILE, COAST):
        for band in ("count_wet", "count_clear"):
            remade[:] = [F.ANNUAL.key(tile, "2015--P1Y", band)]
            after = F.plan(store).recipe
            assert after["years"] == before["years"] and after != before


def test_a_new_outline_is_another_recipe(store, only_the_west):
    store.held[F.ANNUAL.name, TILE] = {"2015--P1Y"}
    before, settings = F.plan(store).recipe, F.settings()
    assert settings.items() <= before.items()
    only_the_west()
    assert F.plan(store).recipe != before
    assert F.settings() != settings


def test_another_city_limit_is_another_recipe(store, tmp_path, monkeypatch):
    """What is left out belongs to the settings: a copy that was made with another
    limit may not stay up."""
    store.held[F.ANNUAL.name, TILE] = {"2015--P1Y"}
    before, settings = F.plan(store).recipe, F.settings()
    districts = json.loads(fields.DISTRICTS.read_text())
    [city] = [f for f in districts["features"] if f["properties"]["pcode"] == "SL0402"]
    city["geometry"]["coordinates"].pop()
    (tmp_path / "districts.geojson").write_text(json.dumps(districts))
    monkeypatch.setattr(fields, "DISTRICTS", tmp_path / "districts.geojson")
    assert F.settings() != settings
    assert F.plan(store).recipe != before


def test_a_district_that_is_not_there_is_an_error(monkeypatch):
    """A new release could number them otherwise. The city would then be back on the
    map, and nothing would say so."""
    monkeypatch.setattr(C, "WOFS_LEFT_OUT", ("SL0499",))
    with pytest.raises(ValueError, match="SL0499"):
        F.settings()


def test_a_new_year_is_another_recipe(store):
    store.held[F.ANNUAL.name, TILE] = {"2015--P1Y"}
    before = F.plan(store).recipe
    assert F.plan(store).recipe == before
    store.held[F.ANNUAL.name, TILE] = {"2015--P1Y", "2016--P1Y"}
    assert F.plan(store).recipe != before


@pytest.mark.parametrize("name", ["WOFS_MIN_CLEAR_VIEWS", "WOFS_PERMANENT_WATER", "WOFS_PIXEL_M",
                                  "WOFS_TOWN_BUILT", "WOFS_TOWN_REACH_M",
                                  "WOFS_ALGORITHM_VERSION", "OVERVIEW_MIN_VALID_FRACTION"])
def test_a_new_setting_is_another_recipe(store, monkeypatch, name):
    store.held[F.ANNUAL.name, TILE] = {"2015--P1Y"}
    before = F.plan(store).recipe
    monkeypatch.setattr(C, name, getattr(C, name) * 2)
    assert F.plan(store).recipe != before


# --- check_places.py: what is near what ----------------------------------------------------------

#: A pixel of the grid at Freetown.
WIDE, TALL = 34.0, 26.0


def spots(shape, n, seed=1):
    mask = np.zeros(shape, bool)
    mask.flat[np.random.default_rng(seed).choice(mask.size, n, replace=False)] = True
    return mask


@pytest.mark.parametrize("piece", [7, 1000])
@pytest.mark.parametrize("metres", [0, 26, 33.9, 100, 150, 500])
def test_within_is_a_true_distance(metres, piece):
    """Against every pixel measured to every other: in one piece and in small
    ones, each of which needs what lies beyond its edge."""
    mask = spots((70, 50), 3)
    r, c = np.mgrid[:70, :50]
    away = np.min([np.hypot((r - y) * TALL, (c - x) * WIDE) for y, x in np.argwhere(mask)], axis=0)
    near = K.within(mask, metres, WIDE, TALL, piece)
    assert (near == (away <= metres)).all()
    assert mask.sum() <= near.sum() < mask.size


def test_nothing_is_near_nothing():
    assert not K.within(np.zeros((9, 9), bool), 150, WIDE, TALL).any()


def test_the_largest_body_of_water():
    """Against pouring paint into each pixel, which runs over corners too."""
    mask = spots((40, 31), 500, seed=2)

    def poured(start):
        paint = np.zeros((42, 33), bool)
        paint[start[0] + 1, start[1] + 1] = True
        while True:
            wider = np.max([paint[1 + i:41 + i, 1 + j:32 + j]
                            for i in (-1, 0, 1) for j in (-1, 0, 1)], axis=0) & mask
            if (wider == paint[1:-1, 1:-1]).all():
                return wider
            paint[1:-1, 1:-1] = wider

    largest = max((poured(at) for at in np.argwhere(mask)), key=np.sum)
    assert 10 < largest.sum() < mask.sum()
    assert (K.largest_body(mask) == largest).all()
    assert not K.largest_body(np.zeros((4, 4), bool)).any()
    assert K.largest_body(np.ones((4, 4), bool)).all()


def test_a_circle_is_round_on_the_ground():
    """The grid's pixels are wider than they are tall. 500 metres have to be
    500 metres both ways, by a map that keeps distances."""
    [place] = [p for p in K.places()[0] if p.id == "culvert"]
    assert D.ground_size(8.49) == pytest.approx((34.2, 26.3), abs=0.1)
    near = K.Around(place, 600)
    r, c = np.mgrid[:near.away.shape[0], :near.away.shape[1]]
    x, y = near.transform * (c + 0.5, r + 0.5)
    east, north = transform(D.CRS, "EPSG:32628", x.ravel(), y.ravel())
    [x], [y] = transform("EPSG:4326", "EPSG:32628", [place.lng], [place.lat])
    assert near.away.ravel() == pytest.approx(np.hypot(np.subtract(east, x),
                                                       np.subtract(north, y)), abs=3)


def test_which_way_the_other_positions_are():
    town = {p.id: p for p in K.places()[0]}
    assert [K.way(town[p.of], p) for p in K.SECOND] == [
        "3 km to the north-west", "500 m to the south-west", "900 m to the south-west",
        "2 km to the south"]
    # The map of each says so on its face.
    assert "Culvert may be 3 km to the north-west of here" in K.doubt(town["culvert"])
    assert "Lumley may be 500 m to the south-west of here" in K.doubt(town["lumley"])
    assert K.doubt(town["kroo-bay"]) == ""


# --- the layer around a place, on ground that is made up -----------------------------------------


@pytest.fixture
def one_tile(store, tmp_path, monkeypatch):
    """The store, when TILE is all that there is."""
    monkeypatch.setattr(K, "WORK", tmp_path / "work")
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE])
    return store


@pytest.fixture
def near(one_tile):
    """The surroundings of a place in the middle of the tile."""
    x, y = D.Frame.of([TILE]).transform * (1600.5, 1600.5)
    [lng], [lat] = transform(D.CRS, "EPSG:4326", [x], [y])
    near = K.Around(K.Place("here", "Here", lng, lat), 1100)
    assert near.tiles == [TILE] and near.land.all()
    return near


@pytest.fixture
def country(near):
    """(near, wet, clear): a river from north to south, 100 to 200 m to the east;
    a strip along the south that was hardly ever seen; the sea beyond it; and
    some wet ground at distances that are known."""
    wet, clear = np.zeros(near.away.shape, np.int32), np.full(near.away.shape, 100, np.int32)
    wet[(near.east > 100) & (near.east < 200)] = 80
    near.land &= near.south < 400
    wet[~near.land] = 40
    thin = (near.south > 300) & near.land
    wet[thin], clear[thin] = ENOUGH - 1, ENOUGH - 1

    def at(east, south, times):
        wet.flat[np.hypot(near.east - east, near.south - south).argmin()] = times

    at(50, 0, 30)  # on the bank
    for n, times in enumerate((1, 2, 3, 4, 5, 30)):
        at(-200, -100 * n + 100, times)
    at(-600, 0, 45)  # outside the circle
    return near, wet, clear


def test_the_line_on_a_place(country):
    near, wet, clear = country
    circle = near.away <= 500
    river = (near.east > 100) & (near.east < 200)
    dry_land = circle & (near.south < 300)
    # The river runs from edge to edge, so what is near it is near in the east.
    bank = np.abs(near.east[0][:, None] - near.east[0][river[0]]).min(1) <= 100
    ashore = dry_land & ~river & ~bank
    line = dict(zip(K.HEAD, K.describe(near, 500, wet, clear), strict=True))
    assert line == {
        "land pixels": (circle & (near.south < 400)).sum(),
        "too few views": (circle & (near.south > 300) & (near.south < 400)).sum(),
        "clear views, min / median / max": "100 / 100 / 100",
        "permanent water": (dry_land & river).sum(),
        "wet in 5% or more": 3,
        "in over 20%": 2,
        "over 100 m from permanent water": ashore.sum(),
        "never wet": ashore.sum() - 6,
        "wet in over 2%": 4,
        "in 5% or more": 2,
        "most wet views of one": 30,
        "highest share": "30.00%",
        "within 100 m of it": (dry_land & bank & ~river).sum(),
        "never wet there": (dry_land & bank & ~river).sum() - 1,
        "highest share there": "30.00%",
    }
    assert min(line["too few views"], line["permanent water"]) > 50
    assert line["over 100 m from permanent water"] < line["land pixels"] - 200


def test_a_line_where_there_is_nothing(country):
    near, wet, clear = country
    line = K.describe(near, 500, wet, np.zeros_like(clear))
    assert line[:4] == [line[0], line[0], "none", 0]
    assert set(line[4:]) == {0, "0.00%"}


def test_the_kinds_of_ground(one_tile, monkeypatch):
    store = one_tile
    counts = [(0, 100), (1, 100), (2, 100), (3, 100), (4, 100), (5, 100), (49, 100), (50, 100),
              (100, 100), (0, ENOUGH - 1), (ENOUGH - 1, ENOUGH - 1), (0, 0), (1, ENOUGH), (55, 100)]
    wet, clear = (np.resize([c[i] for c in counts], D.TILE_PX) for i in (0, 1))
    year(store, 2015, wet=wet, clear=clear)
    years = F.plan(store).recipe["years"]

    def kinds():
        frame, k = K.classes(store, years)
        return k[frame.place(TILE)][5, :len(counts)].tolist()

    dry, seldom, some, often, always, unseen = (K.NEVER, K.SELDOM, K.SOMETIMES, K.OFTEN, K.ALWAYS,
                                                K.UNSEEN)
    assert kinds() == [dry, seldom, seldom, some, some, often, often, always, always, unseen,
                       unseen, unseen, seldom, always]
    # What is kept on disk is not taken for the answer to another question.
    monkeypatch.setattr(C, "WOFS_PERMANENT_WATER", 0.60)
    assert kinds()[-1] == often
    monkeypatch.setattr(K, "WET", 3)
    assert kinds()[3] == often
    # The same years, one of them made again and with other numbers.
    K.tile_sums.cache_clear()
    K.folder.cache_clear()
    store.made[F.ANNUAL.name, "2015--P1Y"] = "2027-02-01T00:00:00Z"
    year(store, 2015, wet=0, clear=clear)
    years = F.plan(store).recipe["years"]
    assert kinds()[1] == dry


def rows_of(text: str, title: str) -> dict[str, list[str]]:
    """A printed table by the first cell of each row."""
    lines = text.split(f"### {title}")[1].split("\n\n")[1].splitlines()
    cells = [[c.strip() for c in line.strip("| ").split(" | ")] for line in lines]
    return {c[0]: c[1:] for c in cells[2:]}


def test_the_country_and_its_sea(one_tile, capsys):
    """A sea, a smaller lake, and three pieces of ground that is often wet: one
    by each of them, and one by neither."""
    store = one_tile
    wet = np.zeros(SHAPE, np.int16)
    wet[:, 3100:] = 90
    wet[500:2500, 1000:1010] = 90
    for left_side in (1010, 2000, 3090):
        wet[500:2500, left_side:left_side + 10] = 20
    year(store, 2015, wet=wet, clear=100)
    K.show_country(store, F.plan(store).recipe["years"])
    out = capsys.readouterr().out
    km2 = 2000 * 10 * 900 / 1e6
    kinds = rows_of(out, "The country, 2015 to 2015")
    assert kinds["wet in 5% to 50%"][0] == f"{3 * km2:.0f}"
    assert kinds["permanent water, 50% or more"][0] == f"{(3200 * 100) * 9e-4 + km2:.0f}"
    # A pixel is 34 m wide, so two of the ten columns are within 100 m.
    assert rows_of(out, "Where the") == {
        "within 100 m of the sea or water joined to it": [f"{km2 / 5:.0f}", "7%"],
        "within 1,000 m of the sea or water joined to it": [f"{km2:.0f}", "33%"],
        "within 100 m of any permanent water": [f"{2 * km2 / 5:.0f}", "13%"],
    }


def test_the_shore_year_by_year(store, near):
    """The pixels within 500 m that are often wet, and no others."""
    shape = near.away.shape

    def tile(values):
        out = np.zeros(SHAPE, np.int16)
        out[near.rows, near.columns] = values
        return out

    edge = np.zeros(shape, bool)
    edge[(np.abs(near.east) < 100) & (np.abs(near.south) < 100)] = True
    far = np.hypot(near.east, near.south) > 600
    year(store, 2015, wet=tile(np.where(edge, 40, np.where(far, 49, 1))), clear=100)
    year(store, 2016, wet=tile(np.where(edge, 10, np.where(far, 49, 1))), clear=100)
    years = ["2015--P1Y", "2016--P1Y"]
    percent, enough, permanent = F.judge(*near.counts(store, years))
    shown = enough & ~permanent
    assert (K.near_shore(near, percent, shown) == edge).all()
    assert [K.shore_share(store, near, percent, shown, [y]) for y in years] == [0.4, 0.1]
    assert K.shore_share(store, near, percent, shown & ~edge, years) is None


def test_the_map_s_pixels_are_the_layer_s(store, near, tmp_path, monkeypatch):
    """as_drawn() makes a corner of the layer by itself. It has to be the same
    corner, to the pixel."""
    monkeypatch.setattr(C, "WOFS_PIXEL_M", 30)
    wet = np.random.default_rng(3).integers(0, 40, SHAPE)
    year(store, 2015, wet=wet, clear=left(0.499, 100, 40))
    percent, enough, permanent = F.judge(*near.counts(store, ["2015--P1Y"]))
    out, valid, away = K.as_drawn(near, np.minimum(percent, F.top()), near.land & enough)
    with rasterio.open(F.plan(store).build(tmp_path).path) as src:
        row, column = src.index(near.place.lng, near.place.lat)
        band = src.read(1, window=((row - 30, row + 30), (column - 30, column + 30)))
        r, c = np.mgrid[row - 30:row + 30, column - 30:column + 30]
        lng, lat = src.transform * (c + 0.5, r + 0.5)
        here = np.hypot(*K.offset_of(near.place, lng, lat)) <= 500
        layer = band[here & (band != src.nodata)]
    corner = out[valid & (away <= 500)]
    assert 200 < corner.size < 0.6 * here.sum()  # the rest was hardly ever seen
    assert np.sort(corner) == pytest.approx(np.sort(layer), abs=1e-3)


def test_the_country_district_by_district(monkeypatch):
    """All of a district, half of another, and one with nothing in it."""
    def square(west, east):
        ring = [[west, 8.0], [east, 8.0], [east, 8.1], [west, 8.1], [west, 8.0]]
        return {"type": "Polygon", "coordinates": [ring]}

    names = {"Dry": square(-12.0, -11.9), "Half": square(-11.9, -11.8), "Wet": square(-11.8, -11.7)}
    monkeypatch.setattr(K.json, "loads", lambda text: {"features": [
        {"properties": {"name": name}, "geometry": shape} for name, shape in names.items()]})
    frame = D.Frame.of(D.tiles_over((-12.0, 8.0, -11.7, 8.1)))
    x = np.arange(frame.shape[1]) * 30.0 + frame.transform.c + 15
    [middle] = transform("EPSG:4326", D.CRS, [-11.85], [8.05])[0]
    wet = np.broadcast_to(x > middle, frame.shape)
    land = np.ones(frame.shape, bool)
    [first, second, third] = K.by_district(frame, land, wet)
    assert [first[0], second[0], third] == ["Wet", "Half", ("Dry", 0, third[2])]
    assert first[1] == first[2] > 100_000
    assert second[1] / second[2] == pytest.approx(0.5, abs=0.01)
    # What is not land is in no district.
    assert K.by_district(frame, land & wet, wet)[-1] == ("Dry", 0, 0)


def test_the_clear_views_of_each_month(one_tile, near):
    """A different count in each month, and more of them further out. The median
    is of the land within 500 m."""
    assert K.MONTHS[6] == "jul" and K.MONTHS[7] == "aug"
    for i, month in enumerate(K.MONTHS):
        views = np.full(SHAPE, 90, np.int16)
        inside = np.full(near.away.shape, 90, np.int16)
        inside[near.away <= 500] = 10 + i
        inside[(near.away <= 500) & (near.east > 100)] = 60
        views[near.rows, near.columns] = inside
        one_tile.put(K.MONTHLY, TILE, K.MONTHLY_PERIOD, f"count_{month}", views, dtype="int16")
    assert K.month_views(one_tile, [near.place]) == {"Here": list(range(10, 22))}


# --- single pictures -----------------------------------------------------------------------------

YEARS = [f"{y}--P1Y" for y in range(2015, 2020)]


def pictures_of(place_id: str, days, tiers, flags=K.DRY):
    [place] = [p for p in K.places()[0] if p.id == place_id]
    [x], [y] = transform("EPSG:4326", "EPSG:32628", [place.lng], [place.lat])
    n = len(days)
    return place, K.Scenes(
        days=list(days), tiers=list(tiers), satellites=["landsat-8"] * n,
        flags=np.full((n, 40, 40), flags, np.uint8),
        transform=rasterio.transform.from_origin(x - 600, y + 600, 30, 30), crs="EPSG:32628")


#: Sixty months, all of them in the layer of YEARS.
SIXTY = [f"20{15 + i // 12}-{i % 12 + 1:02d}-15" for i in range(60)]


@pytest.fixture
def pictures():
    """Sixty tier 1 pictures of Culvert's surroundings, all clear and dry."""
    return pictures_of("culvert", SIXTY, ["T1"] * 60)


def test_a_view_counts_only_when_no_flag_is_up(pictures):
    place, seen = pictures
    seen.flags[0] = K.WATER
    seen.flags[1] = K.WATER | 64  # water, but under a cloud
    seen.flags[2] = 32
    clear, wet, total, _ = K.clear_and_wet(seen, place, 500, YEARS)
    # A circle of 500 metres holds 873 squares of 30 by 30.
    assert total == pytest.approx(873, abs=8)
    assert clear[:4].tolist() == [total, 0, 0, total]
    assert wet[:4].tolist() == [total, 0, 0, 0]


def test_ground_that_is_always_steep_is_not_expected_to_be_clear(pictures):
    place, seen = pictures
    seen.flags[:, :, :20] |= 16
    clear, _, total, _ = K.clear_and_wet(seen, place, 500, YEARS)
    assert total == pytest.approx(873 / 2, abs=8)
    assert (clear == total).all()


def test_a_river_and_its_banks_are_left_out(pictures):
    place, seen = pictures
    seen.flags[:, :, 25:27] = K.WATER
    _, wet, _, here = K.clear_and_wet(seen, place, 500, YEARS)
    # Three pixels are 90 metres.
    assert np.flatnonzero(~here.any(0)).tolist()[3:-3] == list(range(22, 30))
    assert not wet.any()


def test_the_sea_is_left_out():
    place, seen = pictures_of("kroo-bay", SIXTY, ["T1"] * 60)
    _, _, total, here = K.clear_and_wet(seen, place, 500, YEARS)
    assert (here == (seen.land & (seen.away(place) <= 500))).all()
    assert 400 < total < 750


def test_only_the_layer_s_pictures_say_which_ground_counts():
    """Tier 2 pictures, and those from before and after the layer's years, are
    counted when somebody asks what they saw, and decide nothing else. Here all
    of them show water everywhere, which would make it a lake."""
    others = [("2014-01-15", "T1"), ("2020-07-15", "T1"), ("2016-07-20", "T2")] * 40
    place, seen = pictures_of("culvert", SIXTY + [d for d, _ in others],
                              ["T1"] * 60 + [t for _, t in others])
    seen.flags[60:] = K.WATER
    clear, wet, total, _ = K.clear_and_wet(seen, place, 500, YEARS)
    assert total == pytest.approx(873, abs=8)
    assert (clear == total).all()
    assert (wet == np.repeat([0, total], [60, 120])).all()
    # And none of them is a wet view "in the layer".
    seen.flags[SIXTY.index("2016-12-15"), 20, 20] = K.WATER
    seen.flags[SIXTY.index("2016-07-15"), 20, 20:23] = K.WATER
    assert K.after_the_rains(place, seen, YEARS) == 0.25


def test_a_place_at_the_edge_of_what_was_read_is_an_error(pictures):
    place, seen = pictures
    with pytest.raises(ValueError, match="more than was read"):
        K.clear_and_wet(seen, place, 650, YEARS)


def test_wet_views_beside_a_cloud(pictures):
    """150 metres are five pixels. A picture without a cloud has nothing beside
    one, not even in its corner."""
    _, seen = pictures
    here = np.ones((40, 40), bool)
    seen.flags[0, 20, 20] = 64
    seen.flags[0, 20, [15, 26]] = K.WATER
    seen.flags[1, 0, 0] = K.WATER
    wet, dry = K.beside_cloud(seen, here, [0, 1])
    assert wet == pytest.approx(1 / 3)
    # 81 squares of 30 m have their centres in a circle of five.
    assert dry == pytest.approx((81 - 2) / (2 * 1600 - 4))


def cells(text: str, title: str) -> dict[str, dict[str, str]]:
    """A printed table by the first cell of each row and the head of each column.
    Where two columns have one head, the first is meant."""
    head = text.split(f"### {title}")[1].split("\n\n")[1].splitlines()[0]
    head = [c.strip() for c in head.strip("|").split("|")]
    return {name: dict(reversed(list(zip(head[1:], row, strict=True))))
            for name, row in rows_of(text, title).items()}


@pytest.fixture
def rainy_years():
    """Two years with a picture on the 15th of each month, and in 2016 one more
    on the 25th of June to October, tier 2. July to September of 2015 are all
    cloud. In the Augusts of 2016 six tenths of the place are clear, and in its
    Septembers four tenths."""
    days = [(f"{y}-{m:02d}-15", "T1") for y in (2015, 2016) for m in range(1, 13)]
    days += [(f"2016-{m:02d}-25", "T2") for m in range(6, 11)]
    # The year after the layer's last: nothing below may count it as in the layer.
    days = sorted([*days, ("2017-07-15", "T1")])
    place, seen = pictures_of("culvert", [d for d, _ in days], [t for _, t in days])
    column = np.arange(40)
    for i, (day, _) in enumerate(days):
        if day[:7] in ("2015-07", "2015-08", "2015-09"):
            seen.flags[i] = 64
        if day[:7] == "2016-08":
            seen.flags[i][:, column >= 22] = 32
        if day[:7] == "2016-09":
            seen.flags[i][:, column >= 18] = 64
    return place, seen, ["2015--P1Y", "2016--P1Y"]


def test_how_often_the_place_was_seen_in_the_rains(rainy_years, monkeypatch, capsys):
    place, seen, years = rainy_years
    monkeypatch.setattr(C, "WOFS_MIN_CLEAR_VIEWS", 5)
    K.show_rains([place], seen, years)
    out = capsys.readouterr().out
    seasons = cells(out, "Pictures taken in 2015 to 2016")
    assert list(seasons) == ["July to September", "June to October", "November to May"]
    # Nine pictures, three of them tier 2. More than half of the place is clear in
    # both of July 2016 and both of August.
    assert seasons["July to September"] == {
        "pictures": "9 (6)", "not in the layer": "33%", "days for each picture": "20.4",
        "Culvert": "4 (2)"}
    assert seasons["June to October"] == {
        "pictures": "15 (10)", "not in the layer": "33%", "days for each picture": "20.4",
        "Culvert": "10 (6)"}
    assert seasons["November to May"] == {
        "pictures": "14 (14)", "not in the layer": "0%", "days for each picture": "30.3",
        "Culvert": "14 (14)"}
    by_year = cells(out, "The same by year")
    assert list(by_year) == ["2015", "2016", "2017, not in the layer"]
    assert by_year["2015"] == {"pictures, June to October": "5 (5)", "Culvert": "2 (2), 0 (0)"}
    assert by_year["2016"] == {"pictures, June to October": "10 (5)", "Culvert": "8 (4), 4 (2)"}
    by_month = cells(out, "The same by month")
    assert by_month["Jul"] == {"pictures": "4 (3)", "Culvert": "3 (2)"}
    assert by_month["Sep"] == {"pictures": "3 (2)", "Culvert": "0 (0)"}


def test_when_the_wet_views_were(rainy_years, monkeypatch, capsys):
    place, seen, years = rainy_years
    monkeypatch.setattr(C, "WOFS_MIN_CLEAR_VIEWS", 5)
    monkeypatch.setattr(C, "WOFS_PERMANENT_WATER", 0.9)
    at = seen.days.index
    # Each in ground of its own, so that none is wet often enough to be a river.
    for row, day, n in ((8, "2015-12-15", 5), (10, "2016-01-15", 1), (12, "2016-02-15", 2),
                        (14, "2016-06-15", 3), (16, "2016-08-15", 4), (18, "2016-07-25", 6),
                        (20, "2017-07-15", 7)):
        seen.flags[at(day), row, 10:10 + n] = K.WATER
    # The shadow of August's cloud is more than 150 m, five pixels, from its wet
    # ground. This one, in December, is no more than that from three of the five.
    seen.flags[at("2015-12-15"), 8, 17] = 32
    K.show_rains([place], seen, years)
    [line] = cells(capsys.readouterr().out, "Every wet view").values()
    assert line["of which wet"] == "15"
    assert line["in November to January"] == "40%"
    assert line["wet in June to October"] == "7"
    assert line["of those July to September"] == "4"
    assert line["July to September with tier 2"] == "10"
    assert line["wet views within 150 m of cloud or its shadow"] == "20%"
    assert line["days with the most, wet of clear pixels"].startswith("2015-12-15 (5 of ")
    assert line["the same, June to October"].startswith("2016-08-15 (4 of ")
    assert ", 2016-06-15 (3 of " in line["the same, June to October"]
    assert line["days in July to September, tier 2 as well"].startswith("2016-07-25 (6 of ")


def test_a_creek_is_told_from_a_flood(pictures, capsys):
    """Beside a river, two pixels that are wet once in every month of the year
    and two that were wet in one rainy season."""
    place, seen = pictures
    seen.flags[:, :, 28:30] = K.WATER
    for m in range(12):
        seen.flags[m + 12 * (m % 5), 20, 26:28] = K.WATER
    K.show_wettest([place], seen, YEARS)
    [creek] = cells(capsys.readouterr().out, "The wettest ground").values()
    assert creek["wet in over 2%"] == creek["wet in 5% or more"] == "2"
    assert creek["wet views of those"] == "24" and creek["days on which one was wet"] == "12"
    assert creek["months of the year in which one was"] == "12"
    assert creek["wet share of the clear views, by month"] == "20% to 20%"
    # A picture that the layer leaves out changes nothing.
    seen.tiers[1] = "T2"
    seen.flags[1, 20, 26:28] = K.WATER
    K.show_wettest([place], seen, YEARS)
    [again] = cells(capsys.readouterr().out, "The wettest ground").values()
    assert again["days on which one was wet"] == "12"
    seen.tiers[1] = "T1"
    seen.flags[:, 20, 26:28] = K.DRY
    seen.flags[[6, 7, 8], 20, 26:28] = K.WATER  # 5% of sixty
    seen.flags[0, 22, 20] = K.WATER             # less than 2%
    seen.flags[:2, 24, 20] = K.WATER            # between the two
    K.show_wettest([place], seen, YEARS)
    [flood] = cells(capsys.readouterr().out, "The wettest ground").values()
    assert [flood["wet in over 2%"], flood["wet in 5% or more"]] == ["3", "2"]
    assert flood["months of the year in which one was"] == "3"
    assert flood["wet share of the clear views, by month"] == "0% to 20%"


def test_what_the_pictures_after_a_flood_saw():
    days = ["2017-08-20", "2017-08-26", "2017-08-28", "2017-09-05"]
    _, seen = pictures_of("culvert", days, ["T1", "T1", "T2", "T1"])
    counts = np.array([9, 0, 7, 9]), np.array([0, 0, 2, 0]), 10, None
    assert K.after_flood(seen, counts, "2017-08-26") == (
        K.SEEN, "2017-08-28, +2 days: 7 of 10 clear, 2 wet")
    assert K.after_flood(seen, counts, "2017-08-22")[0] == K.HIDDEN
    assert K.after_flood(seen, counts, "2017-08-29") == (K.NO_PICTURE, "")
    # The pictures end before the days that count do.
    assert K.after_flood(seen, counts, "2017-09-06") == (K.NOT_YET, "")


def test_the_floods_of_other_towns(near, one_tile, monkeypatch, capsys):
    """Two days after the first flood the west of the town is water, on the track that has
    the second place in the list. The day after the second flood all is cloud, after the third
    there is no picture, and the last is newer than any."""
    year(one_tile, 2015, wet=0, clear=100)
    floods = ("2024-08-13", "2024-09-09", "2024-10-01", "2024-12-20")
    days = {"201/054": ["2024-09-08", "2024-09-10", "2024-10-06", "2024-12-01"],
            "200/054": ["2024-08-12", "2024-08-15", "2024-11-24"]}
    [x], [y] = transform("EPSG:4326", "EPSG:32628", [near.place.lng], [near.place.lat])
    read = []

    def scenes(track, box, wanted):
        mine = [day for day in days[track] if wanted(day)]
        read.extend(mine)
        flags = np.full((len(mine), 200, 200), K.DRY, np.uint8)
        flags[[day == "2024-09-10" for day in mine]] = 64
        flags[[day == "2024-08-15" for day in mine], :, :100] = K.WATER
        return K.Scenes(mine, ["T1"] * len(mine), ["landsat-8"] * len(mine), flags,
                        rasterio.transform.from_origin(x - 3000, y + 3000, 30, 30), "EPSG:32628")

    monkeypatch.setattr(K, "scenes", scenes)
    monkeypatch.setattr(K, "scene_list", lambda track: {f"{d}_water.tif": "" for d in days[track]})
    monkeypatch.setattr(K, "from_osm", lambda: {"here": near.place})
    monkeypatch.setattr(K, "TOWNS", (K.Town("here", 1000, tuple(days), floods),))
    K.show_other_towns(one_tile, F.plan(one_tile).recipe["years"])
    assert read == ["2024-09-10", "2024-12-01", "2024-08-15", "2024-11-24"]
    out = capsys.readouterr().out
    said = {line.split(" | ")[2]: line.split(" | ")[3:] for line in out.splitlines()
            if line.startswith("| Here")}
    kind, what, middle = said[floods[0]]
    clear, total, wet = map(int, re.search(r"days: (\d+) of (\d+) clear, (\d+) wet", what).groups())
    assert kind == K.SEEN and clear == total and wet == pytest.approx(total / 2, rel=0.05)
    assert total == pytest.approx(math.pi * 1000**2 / 900, rel=0.05)
    assert int(re.search(r"(\d+) of \1 clear", middle).group(1)) < total / 3
    assert [said[flood][0] for flood in floods[1:]] == [K.HIDDEN, K.NO_PICTURE, K.NOT_YET]


def test_every_town_with_a_flood_is_on_the_map():
    for town in K.TOWNS:
        assert town.osm in K.from_osm() and town.floods == tuple(sorted(town.floods))
        assert min(town.floods) >= "2018"


def test_a_cloud_that_the_record_missed_is_not_ground(rainy_years, monkeypatch, capsys):
    """Six pictures of July to September show at least half of the place. In one
    of the layer's and one of the others that is cloud."""
    place, seen, years = rainy_years
    monkeypatch.setattr(C, "WOFS_MIN_CLEAR_VIEWS", 5)
    monkeypatch.setattr(K, "SECOND", ())
    monkeypatch.setattr(K, "REPORTED", {"culvert": ("2016-09-12", "2015-06-12")})
    seen.flags[seen.days.index("2016-07-25")] = K.DRY
    clouds = {"2016-07-15": 0.50, "2016-08-25": 0.40, "2016-09-15": 0.90}

    def colour(seen, i, which, of=K.WEST):
        assert (which, of) == (K.BLUE, K.WEST)
        ground = 0.06 if seen.days[i] > "2016" else 0.05
        light = np.full((40, 40), clouds.get(seen.days[i], ground))
        light[(seen.flags[i] != K.DRY) & (seen.flags[i] != K.WATER)] = 0.99
        light[20, 20] = np.nan
        return light

    monkeypatch.setattr(K, "colour", colour)
    K.show_brightness([place], seen, years)
    out = capsys.readouterr().out
    [line] = rows_of(out, "How bright").values()
    assert line == ["0.05 to 0.06", "4", "2", "2", "1"]
    # And what there was to see after a flood, however little.
    assert rows_of(out, "The same, picture by picture") == {
        "2015-06-15": ["T1", "0.05"], "2016-07-15": ["T1", "0.50"], "2016-07-25": ["T2", "0.06"],
        "2016-08-15": ["T1", "0.06"], "2016-08-25": ["T2", "0.40"], "2016-09-15": ["T1", "0.90"]}


@pytest.fixture
def colours(tmp_path, monkeypatch):
    """The bucket of the colour pictures: the folders that it lists, and what
    was read."""
    held, asked = [], []

    def get(url):
        prefix = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["prefix"][0]
        assert url.startswith(K.COLOUR)
        found = "".join(f"<CommonPrefixes><Prefix>{f}</Prefix></CommonPrefixes>"
                        for f in held if f.startswith(prefix))
        space = D._S3.strip("{}")
        return f'<ListBucketResult xmlns="{space}">{found}</ListBucketResult>'.encode()

    def scene_box(key, crs, corner, shape, bucket, nothing):
        asked.append((key, bucket, corner, nothing))
        values = np.full(shape, 10_000, np.uint16)
        values[0, 0] = 0
        return values

    monkeypatch.setattr(K, "WORK", tmp_path / "work")
    monkeypatch.setattr(K.web, "get", get)
    monkeypatch.setattr(K, "scene_box", scene_box)
    return SimpleNamespace(held=held, asked=asked)


def test_the_colour_picture_of_a_day(pictures, colours):
    _, seen = pictures
    day, other = (f"collection02/level-2/standard/{at}/" for at in (
        "oli-tirs/2015/202/054/LC08_L2SP_202054_20150115_20200909_02_T1",
        "etm/2015/202/054/LE07_L2SP_202054_20150215_20200909_02_T1"))
    colours.held += [day, other]
    light = K.colour(seen, 0, K.BLUE)
    assert np.isnan(light[0, 0]) and light[1, 1] == pytest.approx(0.075)
    name = day.split("/")[-2]
    corner = (seen.transform.c, seen.transform.f)
    assert colours.asked == [(f"{day}{name}_SR_B2.TIF", K.COLOUR, corner, 0)]
    K.colour(seen, 0, K.BLUE)
    assert len(colours.asked) == 1  # it is kept
    K.colour(seen, 0, K.RED)
    assert colours.asked[1][0].endswith("_SR_B4.TIF")
    # Landsat 7 has its blue in the first band, and another name.
    seen.satellites[1] = "landsat-7"
    K.colour(seen, 1, K.BLUE)
    assert colours.asked[2][0].endswith("LE07_L2SP_202054_20150215_20200909_02_T1_SR_B1.TIF")
    with pytest.raises(D.DEAfricaError, match="0 colour pictures of 2015-03-15"):
        K.colour(seen, 2, K.BLUE)
    # Made a second time, it is there twice. Which of them the record came from
    # is not for this to guess.
    third = "collection02/level-2/standard/oli-tirs/2015/202/054/LC08_L2SP_202054_20150315_"
    colours.held += [f"{third}20200909_02_T1/", f"{third}20240101_02_T1/"]
    with pytest.raises(D.DEAfricaError, match="2 colour pictures of 2015-03-15"):
        K.colour(seen, 2, K.BLUE)


def test_the_floods_of_a_place_and_of_the_spots_by_it(monkeypatch):
    """The same day at two spots is one more date. A picture that shows one of
    them, up to four days after, is what the figure must not deny."""
    place, seen = pictures_of("culvert", SIXTY, ["T1"] * 60)
    monkeypatch.setattr(K, "SECOND", (K.Place("a", "A", place.lng, place.lat, of="culvert"),
                                      K.Place("b", "B", place.lng, place.lat, of="culvert"),
                                      K.Place("c", "C", place.lng, place.lat, of="lumley")))
    monkeypatch.setattr(K, "REPORTED", {
        "culvert": ("2015-08-14", "2016-08-14"), "a": ("2016-08-14", "2017-08-10"),
        "b": ("2017-08-10", "2018-08-11"), "c": ("2015-01-15",)})
    assert K.reported(place, seen, YEARS) == ((2, 2), False)
    seen.flags[SIXTY.index("2017-08-15"), 20, 20] = K.WATER  # five days after
    seen.flags[SIXTY.index("2015-01-15"), 20, 20] = K.WATER  # somewhere else's
    assert K.reported(place, seen, YEARS) == ((2, 2), False)
    seen.flags[SIXTY.index("2018-08-15"), 20, 20] = K.WATER
    assert K.reported(place, seen, YEARS) == ((2, 2), True)
    monkeypatch.setattr(K, "REPORTED", {})
    assert K.reported(place, seen, YEARS) == ((0, 0), False)


def test_every_reported_flood_has_a_place():
    ids = {p.id for p in [*K.places()[0], *K.SECOND]}
    assert set(K.REPORTED) <= ids
    assert {p.of for p in K.SECOND} <= ids


def test_the_table_around_a_day_says_where_the_pictures_end(pictures, capsys):
    place, seen = pictures
    K.show_flood([place], seen, "2027-05-01", YEARS)
    out = capsys.readouterr().out
    assert "The pictures go up to 2019-12-15" in out and "| none |" in out


def test_the_seasons_are_those_of_the_layer(monkeypatch, capsys):
    """One pixel that is wet every January, and pictures of the year after the
    layer's last, in which it is dry."""
    place, seen = pictures_of("culvert", SIXTY + [f"2020-{m:02d}-15" for m in range(1, 13)],
                              ["T1"] * 72)
    seen.flags[:60:12, 20, 20] = K.WATER
    monkeypatch.setattr(K, "scenes", lambda track, box, wanted: seen)
    monkeypatch.setattr(K, "WIDE", 500)
    K.show_seasons([place], YEARS)
    out = capsys.readouterr().out
    assert "in all of 2015 to 2019" in out
    assert rows_of(out, "Share of")["Culvert"] == ["1", "100% of 5.00", *["0% of 5.00"] * 11]
    # Ground that never is, is not divided by.
    seen.flags[:] = K.DRY
    K.show_seasons([place], YEARS)
    assert rows_of(capsys.readouterr().out, "Share of")["Culvert"] == ["0", *["-"] * 12]


# --- what is kept on disk ------------------------------------------------------------------------


@pytest.fixture
def bucket(tmp_path, monkeypatch):
    """Pictures by their key, and what was read of them."""
    def key(day):
        return f"wofs_ls/1-0-0/202/054/x/wofs_ls_202054_{day}_water.tif"

    held, read = {key("2026-11-25"): "a1", key("2026-12-03"): "b1"}, []

    def scene_box(k, crs, corner, shape):
        read.append(k[-20:-10])
        return np.full(shape, len(read), np.uint8)

    monkeypatch.setattr(K, "WORK", tmp_path / "work")
    monkeypatch.setattr(K, "scene_list", lambda track: dict(sorted(held.items())))
    monkeypatch.setattr(K, "scene_record", lambda k: ("T1", "landsat-9"))
    monkeypatch.setattr(K, "scene_window", lambda k, box: ("EPSG:32628", (0.0, 0.0), (3, 4)))
    monkeypatch.setattr(K, "scene_box", scene_box)
    return SimpleNamespace(key=key, held=held, read=read, folder=tmp_path / "work")


BOX = (-13.3, 8.4, -13.2, 8.5)


def test_pictures_are_read_once_and_new_ones_are_added(bucket):
    first = K.scenes(K.WEST, BOX)
    assert first.days == ["2026-11-25", "2026-12-03"] and first.flags.shape == (2, 3, 4)
    again = K.scenes(K.WEST, BOX)
    assert len(bucket.read) == 2 and (again.flags == first.flags).all()
    bucket.held[bucket.key("2026-12-19")] = "c1"
    assert K.scenes(K.WEST, BOX).days[-1] == "2026-12-19"
    assert bucket.read[2:] == ["2026-12-19"]
    # A file that is another one under the same name.
    bucket.held[bucket.key("2026-12-03")] = "b2"
    K.scenes(K.WEST, BOX)
    assert bucket.read[3:] == ["2026-12-03"]
    assert K.scenes(K.WEST, BOX, lambda day: day >= "2026-12-01").days == [
        "2026-12-03", "2026-12-19"]


def test_another_box_is_read_anew(bucket):
    """A position that was corrected must not get the old one's pictures."""
    K.scenes(K.WEST, BOX)
    K.scenes(K.WEST, (-13.31, *BOX[1:]))
    assert len(bucket.read) == 4


def test_a_year_that_is_made_again_is_downloaded_again(one_tile):
    """Its files have the names they had, and web.download() does not fetch what
    is there."""
    before = K.folder(one_tile, F.ANNUAL, "2015--P1Y")
    assert before == K.folder(one_tile, F.ANNUAL, "2015--P1Y")
    assert before != K.folder(one_tile, F.ANNUAL, "2016--P1Y")
    K.folder.cache_clear()
    one_tile.made[F.ANNUAL.name, "2015--P1Y"] = "2027-02-01T00:00:00Z"
    assert K.folder(one_tile, F.ANNUAL, "2015--P1Y") != before


def test_a_run_that_breaks_off_leaves_nothing_half_done(bucket, monkeypatch):
    def broken(f, **_):
        f.write(b"half")
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(np, "savez_compressed", broken)
        with pytest.raises(KeyboardInterrupt):
            K.scenes(K.WEST, BOX)
    assert not [p for p in bucket.folder.rglob("*") if p.is_file()]
    assert len(K.scenes(K.WEST, BOX).days) == 2


# --- the words on the figures --------------------------------------------------------------------


def said(**changes):
    seen = {"squares": 564, "ever": 23, "most": 3, "highest": 1.54, "views": 188, "late": 0.77,
            "hidden": (2, 1), "shore": (0.50, 0.10), "floods": (6, 0), "shown": False}
    title, below, foot = K.words("Kroo Bay", YEARS, **{**seen, **changes})
    return title, below, " ".join(foot)


def test_a_figure_says_what_was_measured():
    title, below, foot = said()
    assert title == "Kroo Bay: hardly ever seen wet since 2015"
    assert "in about 190 clear pictures." in below
    assert "23 of 564 squares were ever wet, none more than 3 times." in below
    assert "77% are from November to January" in below
    assert "The shadow of a cloud, or haze, is likelier than a flood." in below
    assert ("It does flood: that was reported here on 6 dates since 2015. No picture shows it."
            in foot and "2 clear views in July" in foot)
    assert "here on 1 date since 2015, and close by on 2 more. No" in said(floods=(1, 2))[2]
    assert "1 clear view in July and 2 in August" in said(hidden=(1, 2))[2]
    assert "50% of the clear pictures of 2015 and 2016, and in 10% of those of 2018 and" in foot
    assert "That fits a shore" in foot


def test_a_figure_does_not_say_what_the_numbers_do_not():
    assert said(highest=2.1)[0] == "Kroo Bay: where Landsat has seen water since 2015"
    assert "It does flood" not in said(highest=2.1)[2]
    assert "It does flood" not in said(floods=(0, 0))[2] and "July" not in said(floods=(0, 0))[2]
    assert "No picture" not in said(shown=True)[2]
    assert "It does flood" in said(hidden=(2, 6))[2] and "July" not in said(hidden=(2, 6))[2]
    assert "shadow" not in said(late=0.4)[1] and "January" not in said(late=0.4)[1]
    assert "That fits a shore" not in said(shore=(0.10, 0.50))[2]
    assert "That fits a shore" not in said(shore=(0.50, 0.45))[2]
    assert said(hidden=(12, 14), shore=None, floods=(0, 0))[2] == ""
    never = said(ever=0, most=0, highest=0.0, late=0.0)[1]
    assert "none of the 564 squares was ever wet." in never and "none more than" not in never
