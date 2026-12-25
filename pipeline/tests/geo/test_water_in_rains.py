"""Under water in the rains, from counts of our own: which ground has a number, which number,
and which has none.

The counts come in as rainy_seasons.py writes them. test_rainy_seasons_count.py is about how
it gets them."""
import json
import re

import config as C
import deafrica as D
import numpy as np
import publish
import pytest
import rasterio
from dea_store import FakeFootprint, FakeStore
from flood import radar
from flood import rainy_seasons as S
from flood import water_in_rains as L
from flood import water_seen as W
from flood.check_places import rows_of
from radar_store import FakeRadar

#: 500 by 500 pixels in the middle of the country, and the tile of Digital Earth Africa's
#: that they are in.
BOX = S.Box.of("here", -12.1, 8.5, -12.0, 8.6)
TILE = D.Tile(168, 88)
YEARS = range(2018, 2027)
WET, SEEN = C.RAINS_WET_PASSES, C.RAINS_MIN_PASSES


def rectangle(west, south, east, north):
    return {"type": "Polygon", "coordinates": [[
        [west, south], [east, south], [east, north], [west, north], [west, south]]]}


def patch(rows, columns, value=True, other=False):
    """`value` in a rectangle of pixels, and `other` around it."""
    out = np.full(BOX.shape, other)
    out[rows, columns] = value
    return out


class FakeCover:
    """The map of the ground, without a map: what each kind covers."""

    def __init__(self, mark=None, name="nothing hard"):
        self.mark, self.name, self.asked = mark, name, []

    def fingerprint(self):
        return self.name

    def has(self, kinds, box, work):
        self.asked.append((kinds, work))
        return np.zeros(box.shape, bool) if self.mark is None else self.mark


class Desk:
    def __init__(self, tmp_path, monkeypatch):
        self.public, self.work = tmp_path / "public", tmp_path / "work"
        self.store, self.pictures = FakeStore(tmp_path / "dea"), FakeRadar(tmp_path / "radar")
        self.seasons: dict[int, dict] = {}
        monkeypatch.setattr(S, "PUBLIC", self.public)
        self.landsat()
        self.slopes()

    def landsat(self, wet=0, clear=C.WOFS_MIN_CLEAR_VIEWS):
        for band, values in (("count_wet", wet), ("count_clear", clear)):
            self.store.put(W.ANNUAL, TILE, "2015--P1Y", band, values, dtype="int16")

    def slopes(self, tilt=0):
        """By how many degrees the ground is turned: one number for the box, or an array of it."""
        for one, angle in zip(S.TRACKS, S.angles(BOX), strict=True):
            level = S.spread(angle, slice(0, 500), slice(0, 500))
            self.pictures.put(f"{one.day}T19:00", 1, box=BOX, track=one.number, square="N08W013",
                              angle=np.round(level + tilt))

    def season(self, year, water=0, seen=SEEN, low_water=None, low_seen=None, **entry):
        """Counts of a season: one number for the box, or an array of it."""
        four = [water, seen, water if low_water is None else low_water,
                seen if low_seen is None else low_seen]
        whole = np.stack([np.broadcast_to(np.asarray(n, np.uint8), BOX.shape) for n in four])
        path = self.public / S.FOLDER / f"{year}-x.tif"
        S.write(path, [(one, whole[:, one.rows, one.columns]) for one in S.grounds(BOX)], BOX, year)
        self.seasons[year] = {"recipe": f"count of {year}", "way": S.way(), "file": path.name,
                              "counted": f"2026-12-{year - 2000:02d}T06:00:00+00:00", **entry}
        S.put(path.parent, self.seasons)

    def nine(self, water=0, **how):
        for year in YEARS:
            self.season(year, water, **how)

    def plan(self, footprint=None, cover=None):
        return L.plan(self.store, footprint or FakeFootprint(), cover or FakeCover(),
                      self.pictures)

    def made(self, footprint=None, cover=None):
        """The numbers of the layer, 0 where it has none."""
        field = self.plan(footprint, cover).build(self.work)
        with rasterio.open(field.path) as src:
            assert src.shape == BOX.shape and src.descriptions == (L.BAND,)
            assert src.transform.almost_equals(BOX.transform)
            band = src.read(1)
        shown = band != src.nodata
        assert ((band[shown] >= 1) & (band[shown] <= C.RAINS_SEASONS)).all()
        return np.where(shown, band, 0)


@pytest.fixture
def desk(tmp_path, monkeypatch) -> Desk:
    monkeypatch.setattr(S.fields, "outline", lambda: [rectangle(-13, 8, -11, 9)])
    monkeypatch.setattr(S, "country", lambda: BOX)
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE])
    return Desk(tmp_path, monkeypatch)


# --- the number ------------------------------------------------------------------------------


def test_it_is_the_number_of_seasons_with_water_on_two_passes(desk):
    """In column n of ten stripes there was water in n of the seasons. Once in a season is
    not enough, however many seasons have it."""
    stripe = np.broadcast_to(np.arange(500) // 50, BOX.shape)
    for i, year in enumerate(YEARS):
        desk.season(year, np.where(stripe > i, WET, WET - 1))
    assert (desk.made() == stripe).all()


def test_more_passes_with_water_make_no_larger_number(desk):
    desk.nine(SEEN)
    assert (desk.made() == 9).all()


def test_a_place_without_water_is_blank_and_not_zero(desk):
    desk.nine()
    desk.season(2021, patch(np.s_[100:200], np.s_[100:200], WET, 0))
    values = desk.made()
    assert (values[100:200, 100:200] == 1).all()
    assert (values > 0).sum() == 100 * 100


def test_nothing_at_all_is_an_error(desk):
    desk.nine(WET - 1)
    with pytest.raises(D.DEAfricaError, match="no place was under water"):
        desk.made()


# --- what has none ------------------------------------------------------------------------------


def test_a_season_that_did_not_see_a_place_blanks_it(desk):
    """Two of the last nine would be two of the last eight there."""
    desk.nine(WET)
    desk.season(2020, WET, patch(np.s_[:], np.s_[:100], SEEN - 1, SEEN))
    values = desk.made()
    assert not values[:, :100].any() and (values[:, 100:] == 9).all()


def test_towns_and_freetown_are_blank(desk, monkeypatch):
    desk.nine(WET)
    # Across the middle of it, on the grid of 30 m.
    monkeypatch.setattr(L.fields, "districts", lambda pcodes: [
        rectangle(BOX.west, BOX.north - 0.02, BOX.east, BOX.north)] if pcodes == ("SL0402",)
        else pytest.fail("another district"))
    half = FakeFootprint(lambda frame: radar_west_of(frame, -12.05))
    values = desk.made(half)
    assert not values[:100].any()
    assert not values[:, :248].any() and (values[101:, 252:] == 9).all()


def radar_west_of(frame, lng):
    from rasterio.warp import transform

    columns = np.arange(frame.shape[1])
    xs = frame.transform.c + (columns + 0.5) * frame.transform.a
    west, _ = transform(D.CRS, "EPSG:4326", xs, [frame.transform.f - 1] * len(xs))
    return np.broadcast_to(np.array(west) < lng, frame.shape)


def test_rivers_are_blank_and_so_is_the_shore(desk, monkeypatch):
    """What Landsat had wet in half of its views, and 100 m along that. Where it had too few
    views it cannot say, and the radar's word stands."""
    frame = D.Frame.of([TILE])
    west = radar_west_of(frame, -12.06)
    middle = ~west & radar_west_of(frame, -12.03)
    views = C.WOFS_MIN_CLEAR_VIEWS
    desk.landsat(wet=np.select([west, middle], [views // 2, views // 2 - 1], views - 1),
                 clear=np.where(west | middle, views, views - 1))
    desk.nine(WET)
    values = desk.made()
    shore = 100 / BOX.pixel[0]
    wet = np.flatnonzero((values == 9).all(axis=0))
    assert not values[:, :200].any()
    # A pixel of Landsat's is one and a half of the radar's.
    assert 200 + shore - 2 <= wet[0] <= 200 + shore + 2
    assert wet.tolist() == list(range(wet[0], 500))


def test_where_landsat_had_too_few_views_it_does_not_say_dry(desk):
    """The tables of the methods page have a line for ground without a word from Landsat."""
    views = C.WOFS_MIN_CLEAR_VIEWS
    west = radar_west_of(D.Frame.of([TILE]), -12.05)
    desk.landsat(wet=np.where(west, views // 5, views - 1), clear=np.where(west, views, views - 1))
    around = L.Around(desk.store, FakeFootprint(), FakeCover(), desk.pictures)
    share = around.landsat(desk.work)
    assert (share[:, :248] == 20).all() and (share[:, 252:] == -1).all()


def test_ground_as_smooth_as_water_is_blank_and_so_is_what_lies_beside_it(desk):
    """A runway, a quarry, sand."""
    desk.nine(WET)
    cover = FakeCover(patch(np.s_[200:300], np.s_[200:300]))
    values = desk.made(cover=cover)
    [(kinds, _)] = cover.asked
    assert set(kinds) == {50, 60}  # WorldCover's numbers for built-up and bare
    assert not values[200:300, 200:300].any()
    row = np.flatnonzero(values[250] == 0)
    beside = int(C.RAINS_HARD_M / BOX.pixel[0])
    assert row.tolist() == list(range(200 - beside, 300 + beside))


def test_ground_that_slopes_is_blank(desk):
    """Whichever way it is turned. Its edge is where it is half of what lies around."""
    desk.nine(WET)
    desk.slopes(patch(np.s_[200:300], np.s_[200:300], 8, 0) + patch(
        np.s_[350:450], np.s_[200:300], -8, 0))
    values = desk.made()
    for middle in (250, 400):
        assert np.flatnonzero(values[middle] == 0).tolist() == list(range(200, 300))
    around = int(C.RAINS_SLOPE_M / BOX.pixel[0])
    assert (values[:200 - around] == 9).all() and (values[:, 300 + around:] == 9).all()


def test_the_edge_of_a_wood_is_not_a_slope(desk):
    """The heights that the angles come from are those of the treetops."""
    desk.nine(WET)
    desk.slopes(patch(np.s_[:], np.s_[200:203], 25, 0))
    assert (desk.made() == 9).all()


def test_the_airfields_are_blank(desk, monkeypatch):
    desk.nine(WET)
    monkeypatch.setattr(C, "RAINS_AIRFIELDS", (("Here", -12.05, 8.55, 1000),))
    values = desk.made()
    gone = values == 0
    assert gone[250, 250] and gone.sum() * BOX.km2 == pytest.approx(np.pi, rel=0.01)
    rows, columns = (np.flatnonzero(gone.any(axis=a)) for a in (1, 0))
    wide, tall = BOX.pixel
    assert columns.size * wide == pytest.approx(2000, abs=2 * wide)
    assert rows.size * tall == pytest.approx(2000, abs=2 * tall)


def test_the_two_airfields_are_where_they_are():
    """By OpenStreetMap's places: a wrong number would blank some swamp, and leave the airfield."""
    near = {"Lungi": 5000, "Bonthe": 3000}
    assert [name for name, *_ in C.RAINS_AIRFIELDS] == list(near)
    towns = {p["name"]: p for p in rows_of("places-osm.json") if p["name"] in near
             and p["kind"] in ("town", "city")}
    for name, lng, lat, _ in C.RAINS_AIRFIELDS:
        town = towns[name]
        away = np.hypot((town["lng"] - lng) * 110_000, (town["lat"] - lat) * 111_132)
        assert away < near[name]


def test_it_ends_at_the_border(desk, monkeypatch):
    desk.nine(WET)
    monkeypatch.setattr(S.fields, "outline", lambda: [
        rectangle(-13, 8, BOX.west + 100 * radar.STEP, 9)])
    desk.nine(WET)
    values = desk.made()
    assert (values[:, :100] == 9).all() and not values[:, 100:].any()


# --- what a reader is told -----------------------------------------------------------------------


def test_the_field_says_which_seasons_and_when_they_were_counted(desk):
    desk.nine(WET)
    field = desk.plan().build(desk.work)
    assert field.period == "2018-2026"
    assert field.updated == "2026-12-26T06:00:00+00:00", "that of the last to be counted"
    assert field.cover == C.RAINS_OVERVIEW_FRACTION < C.OVERVIEW_MIN_VALID_FRACTION
    for who in ("Contains modified Copernicus Sentinel data 2018-2026", "Digital Earth Africa",
                "U.S. Geological Survey", "World Settlement Footprint 2019 by DLR",
                "ESA WorldCover"):
        assert who in field.credit


def test_the_legend_goes_from_one_to_the_number_of_seasons(desk, monkeypatch):
    [entry] = [x for x in publish.load()["layers"] if x["id"] == L.LAYER]
    assert entry["domain"] == [1, C.RAINS_SEASONS]
    desk.nine(WET)
    monkeypatch.setattr(C, "RAINS_SEASONS", 8)
    with pytest.raises(ValueError, match="legend of water-in-rains"):
        desk.made()


# --- what it is made from ------------------------------------------------------------------------


def test_it_is_not_made_without_nine_seasons_in_a_row(desk):
    for year in (*range(2017, 2022), *range(2023, 2027)):
        desk.season(year)
    with pytest.raises(D.DEAfricaError, match="does not have the counts of 9 rainy seasons in a "
                                              "row, made with the settings of today. It has 2017"):
        desk.plan()
    desk.season(2022)
    assert list(desk.plan().recipe["seasons_counted"]) == [str(y) for y in YEARS]


def test_it_is_not_made_of_counts_that_were_made_in_another_way(desk):
    """The page describes one way of counting. Until all nine have been counted anew there is no
    map: the site's copy of it was made with other settings too, and does not stay up."""
    desk.nine()
    desk.season(2019, way="a threshold of -17 dB")
    with pytest.raises(D.DEAfricaError, match="2018, 2020, 2021"):
        desk.plan()


def test_without_any_counts_it_says_who_makes_them(desk):
    with pytest.raises(D.DEAfricaError, match="It has none. rainy_seasons.py makes them"):
        desk.plan()


def test_the_recipe_names_all_that_the_layer_comes_from(desk):
    desk.nine()
    before = desk.plan().recipe
    assert desk.plan().recipe == before
    assert json.loads(json.dumps(before)) == before, "it is compared as JSON"
    assert desk.plan(FakeFootprint(name="other towns")).recipe != before
    assert desk.plan(cover=FakeCover(name="another map of the ground")).recipe != before
    desk.season(2022, recipe="one picture more")
    assert desk.plan().recipe != before
    desk.nine()
    assert desk.plan().recipe == before
    desk.slopes(1)
    assert desk.plan().recipe != before
    desk.slopes()
    before = desk.plan().recipe
    desk.store.made[W.ANNUAL.name, "2015--P1Y"] = "2027-02-01T00:00:00Z"
    assert desk.plan().recipe != before


def test_it_does_not_use_an_old_copy_of_a_map(desk):
    """A file that is there already is not downloaded. So other files have another folder."""
    desk.nine(WET)
    folders = []
    for name in ("2021", "2021", "made again"):
        cover = FakeCover(name=name)
        desk.made(cover=cover)
        folders.append(cover.asked[0][1])
    assert folders[0] == folders[1] != folders[2]


# --- the numbers of the methods page -----------------------------------------------------


def printed(desk, monkeypatch, capsys):
    """What the program says when it is run by itself, and how to get at a row of its tables."""
    monkeypatch.setattr(C, "WORK", desk.work)
    monkeypatch.setattr(L.towns, "Footprint", FakeFootprint)
    monkeypatch.setattr(L.landcover, "WorldCover", FakeCover)
    monkeypatch.setattr(D, "Store", lambda bucket=None: {
        None: desk.store, radar.BUCKET: desk.pictures}[bucket])
    assert L.main() == 0
    out = capsys.readouterr().out

    def row(what):
        [found] = re.findall(rf"^\| {re.escape(what)} \| (.*) \|$", out, re.M)
        return [cell.strip() for cell in found.split("|")]

    return out, row


def test_the_tables_of_the_page(desk, monkeypatch, capsys):
    """Run by itself. In five stripes of a fifth: two were under water in all nine seasons, by
    a single pass more than is needed, and one in the last two. One was in 2019, and had water
    on one pass of 2020. The last never was."""
    stripe = np.broadcast_to(np.arange(500) // 100, BOX.shape)
    for year in YEARS:
        fourth = {2019: WET, 2020: WET - 1}.get(year, 0)
        third = {2025: WET, 2026: WET + 1}.get(year, 0)
        desk.season(year, np.choose(stripe, [WET + 1, WET + 1, third, fourth, 0]), low_water=0)
    frame = D.Frame.of([TILE])
    desk.landsat(wet=np.where(radar_west_of(frame, -12.06), 2, 0), clear=100)
    # Nothing of the box goes by the track with the tide.
    assert not any(S.TRACKS[i].tidal for i in np.unique(S.whose(BOX)))
    out, row = printed(desk, monkeypatch, capsys)
    fifth = 500 * 100 * BOX.km2

    def sizes(*of):
        return [f"{n * fifth:,.0f}" for n in of]

    assert [row(str(n)) for n in (1, 2, 5, 9)] == [
        [*sizes(1), "25%"], [*sizes(1), "25%"], ["0", "0%"], [*sizes(2), "50%"]]
    assert f"Together {4 * fifth:,.0f} km²" in out
    assert row("2019") == sizes(3, 1)
    assert row("2020") == sizes(2, 0) and row("2026") == sizes(3, 0)
    # Two columns lie within 50 m of the stripe beside it.
    assert row("within 50 m of ground with more") == [f"{0.02 * fifth:,.0f}", "2%"]
    assert row("further off, with water on one pass of another season") == [
        f"{0.98 * fifth:,.0f}", "98%"]
    assert row("further off, and never") == ["0", "0%"]
    assert row("as on the map") == row("with the ground that slopes") == sizes(4, 2, 2)
    assert row("water on 1 pass makes a season") == sizes(4, 2, 2)
    assert row("water on 3 passes makes a season") == sizes(3, 2, 2)
    # The first two fifths of the box were wet in 2 of 100 clear views, and three have none. Of
    # the four with a value that is half.
    for what in ("wet in up to 5% of the clear views", "seen wet"):
        assert row(what) == [*sizes(2), "50%", "40%"]
    assert row("never seen wet") == [*sizes(2), "50%", "60%"]
    # The box is in one district or two, and they make up all of it.
    districts = re.findall(r"^\| ([A-Z][\w ]+) \| ([\d.]+) \| [\d.]+% \|$", out, re.M)
    assert sum(float(n) for _, n in districts) == pytest.approx(4 * fifth, abs=0.4)
    inside = [p["name"] for p in rows_of("places-osm.json")
              if -12.1 <= p["lng"] < -12.02 and 8.5 < p["lat"] <= 8.6]
    assert inside and f"{len(inside)} have their point on ground with a value" in out
    assert all(name in out for name in inside)


def test_the_tables_leave_out_what_the_map_leaves_out(desk, monkeypatch, capsys):
    """The north of the box slopes, and there is an airfield in the south."""
    desk.nine(WET)
    desk.slopes(patch(np.s_[:250], np.s_[:], 9, 0))
    monkeypatch.setattr(C, "RAINS_AIRFIELDS", (("Here", -12.05, 8.52, 1000),))
    out, row = printed(desk, monkeypatch, capsys)
    made = np.count_nonzero(desk.made()) * BOX.km2
    whole = 500 * 500 * BOX.km2
    assert made == pytest.approx(whole / 2 - np.pi, rel=0.01)
    assert f"Together {made:,.0f} km²" in out and row("as on the map")[0] == f"{made:,.0f}"
    assert float(row("with the ground that slopes")[0]) == pytest.approx(whole - np.pi, abs=0.6)


def test_a_place_outside_the_map_is_on_no_ground():
    everywhere = np.ones(BOX.shape, bool)
    assert L.at(everywhere, BOX, -12.0999, 8.5999) and L.at(everywhere, BOX, -12.0001, 8.5001)
    for lng, lat in ((-12.1001, 8.55), (-11.9999, 8.55), (-12.05, 8.6001), (-12.05, 8.4999)):
        assert not L.at(everywhere, BOX, lng, lat)
