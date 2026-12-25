"""The count of a rainy season, on pictures of our own. test_rainy_seasons.py, one folder up,
is about what becomes of the counts."""
import datetime as dt
import http.server
import threading
import time

import config as C
import deafrica as D
import numpy as np
import pytest
import rasterio
from flood import radar
from flood import rainy_seasons as S
from radar_store import FakeRadar, gamma, without_the_web

#: 500 by 500 pixels, across the line where the ground goes over from track 60 to track 162.
BOX = S.Box.of("here", -12.57, 8.45, -12.47, 8.55)
SQUARE = "N08W013"
WEST, EAST, _ = S.TRACKS
LAKE = np.s_[200:300, 150:400]
DRY, WET = -8, -20


def rectangle(west, south, east, north):
    return {"type": "Polygon", "coordinates": [[
        [west, south], [east, south], [east, north], [west, north], [west, south]]]}


@pytest.fixture(autouse=True)
def all_of_it_is_the_country(monkeypatch):
    monkeypatch.setattr(S.fields, "outline", lambda: [rectangle(*BOX.bounds)])
    monkeypatch.setattr(S, "country", lambda: BOX)


@pytest.fixture
def store(tmp_path, monkeypatch) -> FakeRadar:
    return without_the_web(FakeRadar(tmp_path / "bucket"), monkeypatch)


def ground(db=DRY, lake=WET, angle=37.0):
    out = np.full(BOX.shape, gamma(db, angle), np.float32)
    out[LAKE] = gamma(lake, angle)
    return out


def put(store, day, power=None, track=WEST, **how):
    """A picture of the whole box, on a day of 2024."""
    at = f"{track.at // 60}:{track.at % 60:02d}"
    return store.put(f"2024-{day}T{at}", ground() if power is None else power, box=BOX,
                     track=track.number, square=SQUARE, **how)


def counted(store, year=2024):
    """The four numbers of every pixel of the box."""
    every = S.passes(store, S.pictures(store, year, BOX))
    return S.rows_of(S.count(store, every, BOX), BOX, slice(0, BOX.shape[0]))


def by_track():
    """True where a pixel goes by the western track, worked out by itself."""
    lng = BOX.west + (np.arange(500) // 10 * 10 + 5) * S.STEP
    lat = BOX.north - (np.arange(500) // 10 * 10 + 5) * S.STEP
    x, y = lng[None] + 12, lat[:, None] - 8.5
    west, east = (np.abs(a + b * x + c * y + d * x * x + e * x * y + f * y * y - 38.9)
                  for a, b, c, d, e, f in (one.angle for one in (WEST, EAST)))
    return west < east


# --- the country, for real -----------------------------------------------------------------


def test_the_whole_country_goes_by_the_three_tracks(monkeypatch):
    monkeypatch.undo()
    box = S.country()
    assert box.shape == (16000, 15750) and len(S.squares(box)) == 13
    of = {one.track.number: one for one in S.grounds(box)}
    assert list(of) == [60, 162, 89]
    # No cell twice, and none of the country left over.
    whole = np.zeros(S.shape_in(box, S.CELL), int)
    for one in of.values():
        rows, columns = one.rows.start // S.CELL, one.columns.start // S.CELL
        whole[rows:rows + one.mine.shape[0], columns:columns + one.mine.shape[1]] += one.mine
        assert (one.read | ~one.mine).all()
    there = S.spread(S.lots(box), slice(0, whole.shape[0]), slice(0, whole.shape[1]), 25)
    assert (whole == there).all()
    # A track sees between 30.6 and 45.2 degrees. A little of the ground lies beyond it on
    # paper, and the pictures have it.
    angle, by = S.angles(box), S.whose(box)
    mine = np.take_along_axis(angle, by[None], axis=0)[0][there]
    assert mine.min() > C.S1_EDGE_MIN_ANGLE
    assert (mine > C.S1_EDGE_MAX_ANGLE).mean() < 0.04


def test_where_the_tide_shows_a_place_goes_by_the_track_that_leaves_it_out(monkeypatch):
    """The mouth of the Scarcies. That of the Sewa goes by the next track, which comes at
    another hour of the tide, and where nothing shows."""
    monkeypatch.undo()
    box, by = S.country(), S.whose(S.country())

    def track(lng, lat):
        return S.TRACKS[by[int((box.north - lat) / S.STEP) // S.CELL,
                           int((lng - box.west) / S.STEP) // S.CELL]]

    assert track(-13.00, 8.85).tidal and track(-13.04, 8.91).tidal
    assert not track(-11.79, 7.23).tidal and not track(-12.04, 8.88).tidal


# --- which passes ----------------------------------------------------------------------------


def test_only_pictures_of_the_season_with_both_their_files_are_read(store):
    for day in ("06-30", "07-01", "11-30", "12-01"):
        put(store, day)
    lost = put(store, "08-10")
    (store.root / f"{lost}_MASK.tif").unlink()
    found = S.pictures(store, 2024, BOX)
    assert sorted(name.rsplit("_", 3)[0][-7:] + name[-6:] for name in found) == [
        f"{SQUARE}_07_01"[-13:], f"{SQUARE}_11_30"[-13:]]
    # A file that is made again shows, and each of the two that are read does.
    first = min(found)
    for band in ("VV", "MASK"):
        path = store.root / f"{first}_{band}.tif"
        path.write_bytes(path.read_bytes() + b"made again")
        before, found = found, S.pictures(store, 2024, BOX)
        assert set(found) == set(before)
        assert [name for name in found if found[name] != before[name]] == [first], band


def test_the_passes_that_count_are_twelve_days_apart_and_in_the_evening(store):
    """With two satellites there is one every six days, and in 2026 some in the morning."""
    for day in ("07-05", "07-11", "07-17", "07-23", "07-30", "08-11"):
        put(store, day)
    put(store, "09-01", rising=False)
    every = S.passes(store, S.pictures(store, 2024, BOX))
    assert [one.when[5:10] for one in S.picked(every, WEST)] == [
        "07-05", "07-17", "07-30", "08-11"]
    assert S.picked(every, EAST) == []


def test_a_pass_whose_record_has_no_track_is_known_by_the_hour(store):
    put(store, "07-05")
    folder = store.root / radar.PRODUCT / SQUARE / "2024/07/05/AA"
    [record] = folder.glob("*_metadata.json")
    record.write_text(record.read_text().replace('"sat:relative_orbit": 60', '"other": 60'))
    [one] = S.passes(store, S.pictures(store, 2024, BOX))
    assert one.track == 60


def test_high_tide_is_the_four_days_before_a_new_or_a_full_moon():
    """The new moon of 3 September 2024 was at 1:55."""
    def low(when):
        return S.low_tide(S.Pass(when, True, 60, ()))

    assert low("2024-08-29T19:07") and not low("2024-08-30T19:07")
    assert not low("2024-09-02T19:07") and low("2024-09-03T19:07")


# --- the four numbers -------------------------------------------------------------------------


def test_each_place_is_counted_by_its_own_track(store):
    """Three passes of the western track, of which one has no lake, and two of the next."""
    for day, lake in (("07-06", WET), ("07-18", WET), ("07-30", DRY)):
        put(store, day, ground(lake=lake))
    for day in ("07-12", "07-24"):
        put(store, day, track=EAST)
    water, seen, low_water, low_seen = counted(store)
    west = by_track()
    assert 0.2 < west.mean() < 0.8
    assert (seen == np.where(west, 3, 2)).all()
    middle = np.s_[205:295, 155:395]
    assert (water[middle] == 2).all()
    outside = np.ones(BOX.shape, bool)
    outside[195:305, 145:405] = False
    assert not water[outside].any()
    # The new moon was on the evening before the first of them, and the full moon three days
    # after the second.
    low = [S.low_tide(S.Pass(f"2024-07-{day}T19:07", True, 60, ())) for day in ("06", "18", "30")]
    assert low == [True, False, True]
    assert (low_seen == 2).all()
    assert (low_water[middle] == np.where(west[middle], 1, 2)).all()


def test_the_water_is_that_of_the_rule(store):
    """Speckle and all, the same as radar.is_water has on the whole of the picture."""
    rng = np.random.default_rng(5)
    db = rng.normal(-14.5, 3, BOX.shape)
    db[LAKE] = rng.normal(-19, 3, (100, 250))
    angle = np.where(by_track(), S.spread(S.angles(BOX)[0], *[slice(0, 500)] * 2),
                     S.spread(S.angles(BOX)[1], *[slice(0, 500)] * 2))
    power = (10 ** (db / 10) / np.cos(np.radians(angle))).astype(np.float32)
    mask = (rng.random(BOX.shape) > 0.1).astype(np.uint8)
    for track in (WEST, EAST):
        put(store, "07-05", power, track=track, mask=mask, scene=f"S{track.number}")
    water, seen, *_ = counted(store)
    want = radar.is_water(np.where(mask == 1, np.where(db < -16, 1, -1), 0).astype(np.int8), BOX)
    assert (seen == mask).all()
    # Along the line between the tracks both have it, each by its own angle.
    line = np.zeros(BOX.shape, bool)
    west = by_track()
    line[:, 1:] |= west[:, 1:] != west[:, :-1]
    line[1:] |= west[1:] != west[:-1]
    beside = D.adds_up(line, 80, *BOX.pixel, 1)
    assert (water == want)[~beside].all() and 0.1 < want.mean() < 0.4
    assert (water != want).sum() < 100


def test_the_threshold_is_for_level_ground(store):
    """Their pictures hold the brightness for a surface that faces the satellite, which is
    more by the angle: a decibel at 38."""
    angle = S.angles(BOX)[0]
    assert 44 < angle.min() < angle.max() < 47
    for day, db in (("07-05", -16.1), ("07-17", -15.9)):
        flat = 10 ** (db / 10) / np.cos(np.radians(S.spread(angle, *[slice(0, 500)] * 2)))
        put(store, day, flat)
    water, seen, *_ = counted(store)
    west = by_track()
    assert (seen[west] == 2).all() and (water[west] == 1).mean() > 0.999


def test_of_two_pictures_of_a_square_the_first_has_the_ground_in_common(store):
    """They overlap by a strip, and one pass is one look."""
    upper, lower = np.zeros(BOX.shape, np.uint8), np.zeros(BOX.shape, np.uint8)
    upper[:300], lower[250:] = 1, 1
    first = put(store, "07-05", ground(lake=WET), mask=upper, scene="AA")
    second = put(store, "07-05", ground(lake=DRY), mask=lower, scene="BB")
    assert first < second
    water, seen, *_ = counted(store)
    west = by_track()
    assert (seen[west] == 1).all() and not seen[~west].any()
    assert (water[205:295, 155:200] == west[205:295, 155:200]).all()


@pytest.mark.parametrize("how", [
    {}, {"tiled": True, "blockxsize": 256, "blockysize": 256},
    {"tiled": True, "blockxsize": 128, "blockysize": 128, "compress": "deflate"}])
def test_it_reads_only_the_squares_it_needs_and_gets_the_same(store, monkeypatch, how):
    """The blocks of the files have changed before, and PART is a matter of speed."""
    power = ground()
    power[:, ::7] = 0
    put(store, "07-05", power, **how)
    want = counted(store)
    monkeypatch.setattr(S, "PART", 64)
    assert (counted(store) == want).all()
    assert want[1][by_track()].mean() == pytest.approx(6 / 7, abs=0.01), "0 is not seen"


def test_a_picture_may_begin_and_end_anywhere(store):
    """Theirs are of a square degree, and the country's box cuts through some of them."""
    r, c = 37, 41
    small = S.Box("small", BOX.west + c * S.STEP, BOX.south + 60 * S.STEP,
                  BOX.east - 30 * S.STEP, BOX.north - r * S.STEP)
    store.put("2024-07-05T19:07", ground()[r:440, c:470], box=small, track=60, square=SQUARE)
    wide = S.Box("wide", BOX.west - 20 * S.STEP, BOX.south - 10 * S.STEP,
                 BOX.east + 15 * S.STEP, BOX.north + 25 * S.STEP)
    padded = np.pad(ground(), ((25, 10), (20, 15)), constant_values=gamma(DRY))
    store.put("2024-07-17T19:07", padded, box=wide, track=60, square=SQUARE)
    water, seen, *_ = counted(store)
    west = by_track()
    assert (seen[37:440, 41:470] == 2 * west[37:440, 41:470]).all()
    assert (seen[:37] == west[:37]).all()
    middle = np.s_[205:295, 155:200]
    assert (water[middle] == 2 * west[middle]).all()


def test_ground_in_shadow_is_not_seen(store):
    """Their file has 1 where the radar saw the ground, and 0 outside of the picture. Another
    number is ground that it did not see, and that is as dark as water."""
    mask = np.ones(BOX.shape, np.uint8)
    for i, what in enumerate((0, 2, 3, 255)):
        mask[205 + 20 * i:225 + 20 * i] = what
    put(store, "07-05", mask=mask)
    water, seen, *_ = counted(store)
    west = by_track()
    assert (seen == (west & (mask == 1))).all()
    assert not water[mask != 1].any() and water[290:295, 155:200][west[290:295, 155:200]].all()


def test_pictures_that_are_off_the_grid_are_an_error(store):
    put(store, "07-05", shift=S.STEP / 3)
    with pytest.raises(D.DEAfricaError, match="not on the grid"):
        counted(store)


@pytest.mark.parametrize("other", [
    S.Box("a pixel to the east", *(n + S.STEP * (i % 2 == 0) for i, n in enumerate(BOX.bounds))),
    S.Box("shorter", BOX.west, BOX.south + 50 * S.STEP, BOX.east, BOX.north),
], ids=["beside it", "shorter"])
def test_two_files_of_a_picture_that_are_of_other_ground_are_an_error(store, other):
    """The one says where the other is to be believed."""
    name = put(store, "07-05")
    away = store.put("2024-07-17T19:07", 1, box=other, track=60, square=SQUARE)
    (store.root / f"{away}_MASK.tif").replace(store.root / f"{name}_MASK.tif")
    with pytest.raises(D.DEAfricaError, match="not of the same ground"):
        counted(store)


# --- enough of them ------------------------------------------------------------------------------


def test_a_season_with_too_few_passes_is_refused_before_it_is_read(store):
    for month, day in ((7, 5), (8, 5), (9, 5), (10, 5)):
        put(store, f"{month:02d}-{day:02d}")
    every = S.passes(store, S.pictures(store, 2024, BOX))
    store.opened.clear()
    with pytest.raises(D.DEAfricaError, match="100% of the country was seen on fewer than 8"):
        S.check_passes(every, BOX)
    assert store.opened == []


def test_the_passes_at_high_tide_do_not_help_where_they_are_left_out():
    """Ten passes of each track, three of them at high tide."""
    first = dt.date(2024, 7, 4)
    days = [first + dt.timedelta(days=12 * n) for n in range(10)]
    every = [S.Pass(f"{day}T19:00", True, track.number, ()) for day in days
             for track in (WEST, EAST)]
    low = sum(map(S.low_tide, S.picked(every, WEST)))
    assert low == 7 < C.RAINS_MIN_PASSES < 10
    with pytest.raises(D.DEAfricaError, match="track 60 has 7, track 162 has 10"):
        S.check_passes(every, BOX)


def test_the_least_number_of_passes_is_that_of_the_settings():
    """Of all of them, and where the tide shows of those without it."""
    def counts(tidal, other):
        out = []
        for one in S.grounds(BOX):
            seen = tidal if one.track.tidal else other
            out.append((one, np.stack([np.full(one.shape, n, np.uint8) for n in (
                0, seen[0], 0, seen[1])])))
        return out

    enough = C.RAINS_MIN_PASSES
    S.check_count(counts((99, enough), (enough, 0)), BOX)
    for few in (counts((99, enough - 1), (enough, 0)), counts((99, enough), (enough - 1, 99))):
        with pytest.raises(D.DEAfricaError, match="was seen on fewer than 8 passes"):
            S.check_count(few, BOX)


def test_a_count_in_which_the_country_was_not_seen_is_refused():
    """The passes were there, and their pictures were half empty."""
    whole = [(one, np.full((4, *one.shape), 10, np.uint8)) for one in S.grounds(BOX)]
    S.check_count(whole, BOX)
    for _, total in whole:
        total[:, :100] = 0
    with pytest.raises(D.DEAfricaError, match="20% of the country was seen on fewer"):
        S.check_count(whole, BOX)
    # A corner of it may be.
    for _, total in whole:
        total[:, :100] = 10
        total[:, :100, :60] = 0
    S.check_count(whole, BOX)


# --- the file ------------------------------------------------------------------------------------


def test_the_file_gives_back_what_was_counted(store, tmp_path):
    for day in ("07-06", "07-18", "07-30"):
        put(store, day)
    put(store, "07-12", track=EAST)
    every = S.passes(store, S.pictures(store, 2024, BOX))
    path = tmp_path / "2024.tif"
    S.write(path, S.count(store, every, BOX), BOX, 2024)
    water, seen, low_water, low_seen = counted(store)
    west = by_track()
    rows = slice(100, 350)
    got = S.water_and_seen(path, rows)
    assert (got[0] == np.where(west, low_water, water)[rows]).all()
    assert (got[1] == np.where(west, low_seen, seen)[rows]).all()
    assert (got[1] == np.where(west, 2, 1)[rows]).all(), "the west without its high tide"
    got = S.water_and_seen(path, rows, tides=True)
    assert (got[0] == water[rows]).all() and (got[1] == seen[rows]).all()
    with rasterio.open(path) as src:
        assert src.tags()["what"] == S.WHAT and "2024" in src.tags()["credit"]
    assert [p.name for p in tmp_path.glob("2024*")] == ["2024.tif"]


def test_a_file_of_something_else_is_not_taken_for_a_count(tmp_path, monkeypatch):
    path = tmp_path / "2024.tif"
    whole = [(one, np.zeros((4, *one.shape), np.uint8)) for one in S.grounds(BOX)]
    S.write(path, whole, BOX, 2024)
    wider = S.Box.of("wider", -12.57, 8.45, -12.47, 8.56)
    monkeypatch.setattr(S, "country", lambda: wider)
    with pytest.raises(D.DEAfricaError, match="not a count of the country"):
        S.water_and_seen(path, slice(0, 10))


# --- a season, all of it ---------------------------------------------------------------------


def a_season(store, track, passes=13, **how):
    """Every twelve days from the first of July."""
    for n in range(passes):
        day = dt.date(2024, 7, 1) + dt.timedelta(days=12 * n)
        put(store, f"{day:%m-%d}", track=track, scene=f"S{track.number}", **how)


def test_a_season_from_the_bucket_to_the_list(store, tmp_path):
    # Ten of the thirteen passes are not at high tide, which is enough.
    a_season(store, WEST)
    a_season(store, EAST)
    # One in the morning, and one six days after another, are not counted.
    put(store, "09-05", rising=False)
    put(store, "09-05", track=EAST, scene="S9")
    found = S.pictures(store, 2024, BOX)
    assert len(found) == 28
    entry = S.season(store, 2024, found, None, tmp_path, BOX)
    assert entry["file"] == f"2024-{entry['recipe']}.tif"
    assert entry["pictures"] == {SQUARE: 26} and entry["passes"] == {"60": 13, "162": 13, "89": 0}
    assert entry["way"] == S.way() and entry["bytes"] == (tmp_path / entry["file"]).stat().st_size
    assert dt.datetime.fromisoformat(entry["counted"]).tzinfo is not None
    store.opened.clear()
    assert S.season(store, 2024, found, entry, tmp_path, BOX) is entry
    assert store.opened == [], "it has not changed, so nothing is read"


def test_a_season_of_which_little_was_seen_makes_no_file(store, tmp_path):
    """Too few passes, and then enough of them, with next to nothing in their pictures."""
    a_season(store, WEST, 4)
    a_season(store, EAST, 4)
    store.opened.clear()
    with pytest.raises(D.DEAfricaError, match="fewer than 8 passes .*: track 60 has "):
        S.season(store, 2024, S.pictures(store, 2024, BOX), None, tmp_path, BOX)
    assert store.opened == [], "that shows before anything is read"
    corner = np.zeros(BOX.shape, np.uint8)
    corner[:, :20] = corner[:, -20:] = 1
    a_season(store, WEST, mask=corner)
    a_season(store, EAST, mask=corner)
    with pytest.raises(D.DEAfricaError, match="was seen on fewer than 8 passes that count, and"):
        S.season(store, 2024, S.pictures(store, 2024, BOX), None, tmp_path, BOX)
    assert store.opened != []
    assert not list(tmp_path.glob("2024*"))


def test_the_way_of_counting_knows_the_ground_and_the_recipe_knows_the_pictures(monkeypatch):
    before = S.way(), S.recipe({"a": "1"})
    assert S.recipe({"a": "2"}) != before[1] and S.recipe({"a": "1"}) == before[1]
    monkeypatch.setattr(S.fields, "outline", lambda: [
        rectangle(BOX.west, BOX.south, BOX.west + 0.04, BOX.north)])
    assert S.way() != before[0] and S.recipe({"a": "1"}) != before[1]


# --- which ground slopes ---------------------------------------------------------------------


def level(i):
    """The angle of a track on level ground, for every pixel of the box."""
    return S.spread(S.angles(BOX)[i], *[slice(0, 500)] * 2)


def put_angles(store, track, angle, scene="AA"):
    return put(store, track.day[5:], track=track, scene=scene,
               angle=np.clip(np.round(angle), 0, 255))


def slopes(store):
    return S.slopes(store, S.angle_files(store, BOX), BOX, store.root / "work")


def test_a_slope_is_turned_towards_the_satellite_or_away_from_it(store):
    tilt = np.zeros(BOX.shape)
    tilt[50:100], tilt[100:150], tilt[150:200] = 7, -7, 3
    for i, track in enumerate((WEST, EAST)):
        angle = level(i) + tilt
        angle[400:410] = S.NO_ANGLE
        put_angles(store, track, angle)
    want = np.full(BOX.shape, -1)
    want[50:150], want[400:410] = 1, 0
    assert (slopes(store) == want).all()


def test_each_place_slopes_as_its_own_track_sees_it(store):
    put_angles(store, WEST, level(0) + 9)
    put_angles(store, EAST, level(1))
    assert (slopes(store) == np.where(by_track(), 1, -1)).all()


def test_the_angles_are_of_a_day_that_does_not_change(store):
    """So the layer is not made again whenever the satellite has come by."""
    for i, track in enumerate((WEST, EAST)):
        put_angles(store, track, level(i))
    before = S.angle_files(store, BOX)
    assert [len(some) for some in before] == [1, 1, 0]
    put(store, "10-28", angle=60)
    assert S.angle_files(store, BOX) == before
    put_angles(store, WEST, level(0) + 9, scene="BB")
    assert S.angle_files(store, BOX) != before


def test_pictures_of_slopes_may_begin_and_end_anywhere(store):
    """Theirs are of a square degree, and the first of two that overlap has the ground."""
    small = S.Box("small", BOX.west + 41 * S.STEP, BOX.south, BOX.east, BOX.north - 37 * S.STEP)
    wide = S.Box("wide", BOX.west - 20 * S.STEP, BOX.south - 10 * S.STEP,
                 BOX.east + 15 * S.STEP, BOX.north + 25 * S.STEP)
    for i, track in enumerate((WEST, EAST)):
        when = f"{track.day}T{track.at // 60}:{track.at % 60:02d}"
        store.put(when, 1, box=small, track=track.number, square=SQUARE, scene="AA",
                  angle=np.round(level(i))[37:, 41:])
        hill = np.full(BOX.shape, 9)
        hill[10:20], hill[:, 5:15] = 0, 0
        padded = np.pad(np.round(level(i)) + hill, ((25, 10), (20, 15)))
        store.put(when, 1, box=wide, track=track.number, square=SQUARE, scene="BB", angle=padded)
    want = np.full(BOX.shape, 1)
    want[10:20], want[:, 5:15], want[37:, 41:] = -1, -1, -1
    assert (slopes(store) == want).all()


def test_without_the_angles_of_a_track_there_is_no_map_of_the_slopes(store):
    put_angles(store, WEST, level(0))
    with pytest.raises(D.DEAfricaError, match=r"\d\d% of the country .* 2024-10-11, .* have no "
                                              "angle"):
        slopes(store)


# --- the web ---------------------------------------------------------------------------------


class Silent(http.server.BaseHTTPRequestHandler):
    """A server with one file. The first time that anybody asks for much of it, it begins to
    answer, and then says no more."""

    protocol_version = "HTTP/1.1"
    body, stopped = b"", threading.Event()

    def do_HEAD(self):
        self.answer(200, 0, len(self.body) - 1)

    def do_GET(self):
        first, last = self.headers["Range"].removeprefix("bytes=").split("-")
        self.answer(206, int(first), min(int(last), len(self.body) - 1))

    def answer(self, status, first, last):
        self.send_response(status)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(last - first + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {first}-{last}/{len(self.body)}")
        self.end_headers()
        if status == 200:
            return
        body = self.body[first:last + 1]
        if len(body) > 100_000 and not self.stopped.is_set():
            self.stopped.set()
            self.wfile.write(body[:500])
            self.wfile.flush()
            over.wait(60)
            return
        self.wfile.write(body)

    def log_message(self, *_):
        pass


#: Set when the test is over, so that no thread is left waiting.
over = threading.Event()


def test_a_connection_that_goes_dead_is_given_up_and_the_file_read_again(tmp_path, monkeypatch):
    """GDAL would wait for ever, and the two hours of the step would go by. This one is given
    a second, and not half a minute."""
    array = np.random.default_rng(3).integers(0, 255, (1500, 1500), np.uint8)
    path = tmp_path / "a.tif"
    with rasterio.open(path, "w", driver="GTiff", width=1500, height=1500, count=1, dtype="uint8",
                       transform=BOX.transform, crs="EPSG:4326") as dst:
        dst.write(array, 1)
    monkeypatch.setattr(Silent, "body", path.read_bytes())
    monkeypatch.setattr(radar, "WAIT", 0)
    assert radar.GIVE_UP["GDAL_HTTP_CONNECTTIMEOUT"] == "30"
    monkeypatch.setitem(radar.GIVE_UP, "GDAL_HTTP_LOW_SPEED_TIME", "1")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Silent)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def read():
        with rasterio.open(f"/vsicurl/http://127.0.0.1:{server.server_port}/a.tif") as src:
            return src.read(1)

    began = time.monotonic()
    try:
        assert (radar.patiently(read) == array).all()
    finally:
        over.set()
        server.shutdown()
        server.server_close()
    assert Silent.stopped.is_set() and time.monotonic() - began < 30


# --- the angles ------------------------------------------------------------------------------


def test_the_angles_of_a_track_come_from_its_pictures():
    """Through the slopes, which are a tenth of the ground and all on one side."""
    rng = np.random.default_rng(2)
    x, y = rng.uniform(-1.3, 1.7, 4000), rng.uniform(-1.6, 1.5, 4000)
    a, b, c, d, e, f = EAST.angle
    angle = a + b * x + c * y + d * x * x + e * x * y + f * y * y + rng.normal(0, 0.1, 4000)
    angle[:400] += rng.uniform(1, 9, 400)
    assert S.fit(x, y, angle) == pytest.approx(EAST.angle, abs=0.03)
