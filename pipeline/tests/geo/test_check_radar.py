"""check_radar.py, whose numbers are what docs/radar-check.md is written from, on pictures
of our own."""
import contextlib
import json
import math
import re
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import config as C
import deafrica as D
import numpy as np
import pytest
import rasterio
import towns
from flood import check_radar as R
from rasterio.transform import from_origin
from rasterio.warp import Resampling, transform

#: A box of 60 by 50 pixels in one square, a little west of Mambolo.
BOX = R.Box.of("here", -13.05, 8.90, -13.04, 8.912)


def gamma(db: float, angle: float = 37) -> float:
    """What a file of theirs holds where the ground is so bright: gamma nought, in power."""
    return 10 ** (db / 10) / math.cos(math.radians(angle))


# --- the grid ------------------------------------------------------------------------------


def test_a_box_is_whole_pixels_of_their_grid():
    assert BOX.shape == (60, 50) and BOX.squares() == ["N08W014"]
    wider = R.Box.of("x", -13.05007, 8.90013, -13.04001, 8.91211)
    assert wider.bounds == (-13.0502, 8.9000, -13.0400, 8.9122)
    for box in (BOX, wider):
        for side in box.bounds:
            assert side / R.STEP == pytest.approx(round(side / R.STEP), abs=1e-6)


def test_a_square_is_named_for_its_lower_left_corner():
    assert R.Box.of("x", -13.32, 8.66, -12.80, 9.16).squares() == [
        "N08W014", "N08W013", "N09W014", "N09W013"]
    # A box that ends where a square does has nothing in the next one.
    assert R.Box.of("x", -13.0, 8.0, -12.5, 9.0).squares() == ["N08W013"]
    assert R.Box.of("x", -0.5, -0.5, 0.5, 0.5).squares() == ["S01W001", "S01E000", "N00W001",
                                                             "N00E000"]


def test_metres_from_a_place():
    place = R.K.Place(id="x", name="x", lng=-13.045, lat=8.906)
    away = BOX.away(place)
    r, c = np.unravel_index(away.argmin(), away.shape)
    # The place is on the corner of four pixels in the middle.
    assert r in (29, 30) and c in (24, 25) and away.min() == pytest.approx(
        math.hypot(*BOX.pixel) / 2, rel=0.01)
    assert BOX.pixel == (pytest.approx(22.0, abs=0.1), pytest.approx(22.2, abs=0.1))


# --- brightness ------------------------------------------------------------------------------


def test_the_threshold_falls_between_two_steps():
    """A pixel is dark below -16 dB, and not at it."""
    angle = 41.0
    db = np.array([-16.01, -15.99, -60, 40, 0], np.float64)
    got = R.steps(np.array([gamma(v, angle) for v in db]), angle)
    assert (got <= R.DARK).tolist() == [True, False, True, False, False]
    assert got.tolist()[2:4] == [1, 255]  # as dark and as bright as it goes
    assert R.steps(np.array([np.nan, 0.0]), angle).tolist() == [0, 0]
    assert (C.S1_WATER_THRESHOLD_DB - R.LOWEST) / R.FINE == R.DARK


def test_a_brightness_comes_back_to_an_eighth_of_a_decibel():
    db = np.linspace(-35, 10, 2000)
    back = 10 * np.log10(R.power_of(R.steps(10 ** (db / 10), 0.0)))
    assert np.abs(back - db).max() <= R.FINE / 2 + 1e-4
    assert np.isnan(R.power_of(np.array([0], np.uint8))[0])


def test_water_is_where_the_middle_value_is_dark():
    """Against the median itself, with holes in the picture."""
    rng = np.random.default_rng(3)
    ground = rng.normal(-15.5, 3, BOX.shape)
    ground[20:40, 10:30] = rng.normal(-21, 3, (20, 20))
    brightness = R.steps(10 ** (ground / 10), 0.0)
    brightness[rng.random(BOX.shape) < 0.2] = 0
    r, c = np.mgrid[:60, :50]
    wide, tall = BOX.pixel
    want = np.zeros(BOX.shape, bool)
    for y in range(60):
        for x in range(50):
            near = brightness[np.hypot((r - y) * tall, (c - x) * wide) <= R.AROUND]
            near = np.sort(near[near > 0])
            # Of an even number the brighter of the two in the middle: water is where more
            # than half is dark.
            want[y, x] = brightness[y, x] > 0 and near[near.size // 2] <= R.DARK
    got = R.is_water(brightness, BOX)
    assert (got == want).all() and 0 < got.sum() < got.size
    assert not got[brightness == 0].any()


def test_the_middle_value_is_taken_as_far_around_as_in_wofs():
    """Then a dark strip of 66 m is water, and one of 22 m is not."""
    rule = (Path(R.__file__).parent / "wofs.py").read_text()
    assert f'focal_median({R.AROUND}, "circle", "meters")' in rule
    brightness = np.full(BOX.shape, 200, np.uint8)
    brightness[:, 10:13] = brightness[:, 30] = 1
    assert R.is_water(brightness, BOX).all(axis=0).nonzero()[0].tolist() == [10, 11, 12]


# --- the ground ------------------------------------------------------------------------------


def rectangle(west, south, east, north):
    return {"type": "Polygon", "coordinates": [[
        [west, south], [east, south], [east, north], [west, north], [west, south]]]}


def test_the_ground_is_land_away_from_the_water(monkeypatch):
    """Over 100 m, so more than four pixels, from a river and from the end of the land."""
    monkeypatch.setattr(R.fields, "outline", lambda: [
        rectangle(BOX.west + 10 * R.STEP, 8, -13, 9)])
    river = np.zeros(BOX.shape, bool)
    river[:, 30] = True
    got = R.ground(BOX, river)
    assert got.all(axis=0).nonzero()[0].tolist() == [*range(14, 26), *range(35, 50)]
    assert not (got.any(axis=0) & ~got.all(axis=0)).any()
    half = R.ground(BOX, river, [rectangle(-14, BOX.north - 20 * R.STEP, -12, 10)])
    assert (half[:20] == got[:20]).all() and not half[20:].any()


def test_landsat_is_laid_on_the_radars_pixels(monkeypatch):
    """Each has what the pixel of 30 m has that its middle is in. It is permanent water where
    the layer has it so, and -1 is what was seen too seldom."""
    def grid(frame):
        return np.mgrid[:frame.shape[0], :frame.shape[1]]

    def sums(store, tile, years):
        assert years == ("2015--P1Y", "2016--P1Y")
        r, c = grid(D.Frame.of([tile]))
        return (r + 3 * c) % 100, np.where(r % 7 == 0, C.WOFS_MIN_CLEAR_VIEWS - 1, 100)

    monkeypatch.setattr(R.K, "tile_sums", sums)
    monkeypatch.setattr(R.D, "land", lambda frame: np.ones(1, bool))
    percent, permanent = R.landsat(None, ["2015--P1Y", "2016--P1Y"], BOX)
    [tile] = D.tiles_over(BOX.bounds)
    r, c = np.mgrid[:60, :50] + 0.5
    x, y = transform("EPSG:4326", D.CRS, (BOX.west + c * R.STEP).ravel(),
                     (BOX.north - r * R.STEP).ravel())
    column, row = (np.floor(v).astype(int) for v in
                   ~D.Frame.of([tile]).transform * (np.array(x), np.array(y)))
    want = np.where(row % 7 == 0, -1, (row + 3 * column) % 100).reshape(BOX.shape)
    # Where a middle lies on the edge of two, it may go to either.
    assert (percent == want).mean() > 0.97 and (want == -1).any()
    line = 100 * C.WOFS_PERMANENT_WATER
    assert (permanent == (percent >= line)).all() and (percent == line).any()


@pytest.mark.parametrize("nothing", [0, np.nan])
def test_a_map_from_the_web_is_laid_on_the_radars_pixels(monkeypatch, tmp_path, nothing):
    """In its own pixels, which are larger here. It ends north of the last rows."""
    fine, tall = 0.0005, 20
    values = 1 + np.arange(tall * 30, dtype=np.float32).reshape(tall, 30)
    with rasterio.open(tmp_path / "map.tif", "w", driver="GTiff", count=1, width=30, height=tall,
                       dtype="float32", crs="EPSG:4326",
                       transform=from_origin(BOX.west - fine, BOX.north + fine, fine, fine)) as dst:
        dst.write(values, 1)
    whole = rasterio.open
    monkeypatch.setattr(rasterio, "open", lambda path, *a, **k: whole(
        str(path).removeprefix("/vsicurl/"), *a, **k))
    got = R.from_the_web(BOX, str(tmp_path / "map.tif"), nothing)
    r, c = np.mgrid[:60, :50]
    row, column = (((v + 0.5) * R.STEP / fine + 1).astype(int) for v in (r, c))
    there = row < tall
    assert 0 < there.sum() < there.size
    assert (got[there] == values[row[there], column[there]]).mean() > 0.97
    assert (np.isnan(got[~there]) if nothing != 0 else got[~there] == 0).all()


# --- the bucket ------------------------------------------------------------------------------


class FakeRadar(D.Store):
    """A bucket of our own, on the disk."""

    def __init__(self, root):
        super().__init__(str(root))
        self.root, self.records, self.opened = root, 0, []

    def etags(self, prefix):
        return {str(p.relative_to(self.root)): f'"{p.stat().st_size}-{p.stat().st_mtime_ns}"'
                for p in self.root.rglob("*") if p.is_file()
                and str(p.relative_to(self.root)).startswith(prefix)}

    def put(self, when, power, *, box=BOX, rising=True, track=60, angle=37.0, mask=1,
            square="N08W014", scene="AA", shift=0.0):
        day, name = when[:10], f"s1_rtc_{scene}_{square}_{when[:10].replace('-', '_')}"
        folder = self.root / R.PRODUCT / square / day.replace("-", "/") / scene
        folder.mkdir(parents=True, exist_ok=True)
        for band, values, dtype in (("VV", power, "float32"), ("MASK", mask, "uint8"),
                                    ("ANGLE", angle, "uint8")):
            array = np.broadcast_to(np.asarray(values, dtype), box.shape)
            with rasterio.open(folder / f"{name}_{band}.tif", "w", driver="GTiff", count=1,
                               width=box.shape[1], height=box.shape[0], dtype=dtype,
                               crs="EPSG:4326", transform=from_origin(
                                   box.west + shift, box.north, R.STEP, R.STEP)) as dst:
                dst.write(array, 1)
        properties = {"datetime": f"{when}:12.5Z",
                      "sat:orbit_state": "ascending" if rising else "descending"}
        if track:
            properties["sat:relative_orbit"] = track
        (folder / f"{name}_metadata.json").write_text(json.dumps({"properties": properties}))


@pytest.fixture
def radar(tmp_path, monkeypatch):
    store = FakeRadar(tmp_path / "bucket")

    def get(url):
        store.records += 1
        return open(url, "rb").read()

    def address(store, key):
        store.opened.append(key)
        return f"{store.base}/{key}"

    monkeypatch.setattr(R, "WORK", tmp_path / "work")
    monkeypatch.setattr(R.web, "get", get)
    monkeypatch.setattr(R, "address", address)
    return store


def test_the_pictures_of_an_evening_are_one_pass(radar):
    radar.put("2024-09-10T19:08", gamma(-5))
    radar.put("2024-09-10T19:09", gamma(-5), scene="AB")
    radar.put("2024-09-10T06:34", gamma(-5), scene="AC", rising=False, track=154)
    # Another track in the same evening is another pass.
    radar.put("2024-09-10T19:00", gamma(-5), scene="AE", track=162)
    got = R.passes(radar, BOX)
    assert [(p.when, p.rising, p.track, len(p.pictures)) for p in got] == [
        ("2024-09-10T06:34", False, 154, 1), ("2024-09-10T19:08", True, 60, 2),
        ("2024-09-10T19:00", True, 162, 1)]
    assert radar.records == 4
    # The records are kept, and only that of a new or another picture is read again.
    radar.put("2024-09-22T19:08", gamma(-5), scene="AF")
    radar.put("2024-09-10T19:00", gamma(-6), scene="AE", track=162)
    assert len(R.passes(radar, BOX)) == 4 and radar.records == 6


def test_a_pass_without_a_number_has_that_of_the_same_time_of_day(radar):
    """As on four evenings of 2026. The tide goes by the track."""
    radar.put("2026-09-19T19:08", gamma(-5))
    radar.put("2026-09-14T18:59", gamma(-5), scene="AB", track=162)
    radar.put("2026-09-07T19:06", gamma(-5), scene="AC", track=0)
    radar.put("2026-09-07T19:07", gamma(-5), scene="AD")
    radar.put("2026-09-02T19:00", gamma(-5), scene="AE", track=0)
    radar.put("2026-09-08T06:34", gamma(-5), scene="AF", rising=False, track=0)
    radar.put("2026-09-13T19:14", gamma(-5), scene="AG", track=0)
    assert [(p.when, p.track, len(p.pictures)) for p in R.passes(radar, BOX)] == [
        ("2026-09-02T19:00", 162, 1), ("2026-09-07T19:06", 60, 2),
        ("2026-09-08T06:34", 0, 1),  # no other in the morning
        ("2026-09-13T19:14", 0, 1),  # none within three minutes
        ("2026-09-14T18:59", 162, 1), ("2026-09-19T19:08", 60, 1)]


def test_what_a_pass_saw(radar):
    """Two pictures that overlap, ground in shadow in one of them, and ground in neither."""
    first, second = np.full(BOX.shape, gamma(-10, 35)), np.full(BOX.shape, gamma(-18, 35))
    ones, twos = np.ones(BOX.shape, "uint8"), np.ones(BOX.shape, "uint8")
    ones[:, 30:], twos[:, :20] = 0, 0
    ones[:5], twos[5:10, 25:] = 2, 2
    radar.put("2024-09-10T19:08", first, mask=ones, angle=35)
    radar.put("2024-09-10T19:09", second, mask=twos, angle=35, scene="AB")
    [one] = R.passes(radar, BOX)
    brightness, angle = R.read(radar, BOX, one)
    assert angle == 35
    level = {name: int(R.steps(np.array([gamma(v, 35)]), 35)[0])
             for name, v in (("bright", -10), ("dark", -18))}
    assert (brightness[10:, :30] == level["bright"]).all()
    assert (brightness[10:, 30:] == level["dark"]).all()
    assert (brightness[:5, :20] == 0).all()  # in shadow, and the other did not reach it
    assert (brightness[:5, 20:] == level["dark"]).all()
    assert (brightness[5:10, 30:] == 0).all()


def test_a_pass_has_the_middle_one_of_its_angles(radar):
    angles = np.broadcast_to(np.arange(50) // 8 * 2 + 31, BOX.shape)  # 31 to 43
    radar.put("2024-09-10T19:08", gamma(-10), angle=angles)
    [one] = R.passes(radar, BOX)
    assert R.read(radar, BOX, one)[1] == pytest.approx(37, abs=1)


def test_a_box_beyond_the_picture_is_not_seen(radar):
    radar.put("2024-09-10T19:08", gamma(-10))
    wider = R.Box.of("wider", BOX.west - 0.002, BOX.south, BOX.east, BOX.north + 0.001)
    [one] = R.passes(radar, wider)
    brightness, _ = R.read(radar, wider, one)
    assert (brightness[5:, 10:] > 0).all()
    assert not brightness[:5].any() and not brightness[:, :10].any()


def test_a_picture_on_another_grid_is_refused(radar):
    radar.put("2024-09-10T19:08", gamma(-10), shift=R.STEP / 3)
    [one] = R.passes(radar, BOX)
    with pytest.raises(D.DEAfricaError, match="grid"):
        R.read(radar, BOX, one)


def test_a_pass_is_read_once_and_a_new_one_is_added(radar):
    radar.put("2024-09-10T19:08", gamma(-10))
    first = list(R.looks(radar, BOX, R.passes(radar, BOX)))
    assert [p.when for p, *_ in first] == ["2024-09-10T19:08"]
    radar.opened.clear()
    radar.put("2024-09-22T19:08", gamma(-20), scene="AB")
    both = list(R.looks(radar, BOX, R.passes(radar, BOX)))
    assert [p.when for p, *_ in both] == ["2024-09-10T19:08", "2024-09-22T19:08"]
    assert all("2024/09/22" in key for key in radar.opened) and radar.opened
    assert R.is_water(both[1][1], BOX).all() and not R.is_water(both[0][1], BOX).any()


@pytest.mark.parametrize("breaks", [R.TRIES - 1, R.TRIES])
def test_a_connection_that_breaks_off_is_tried_again(radar, monkeypatch, breaks):
    radar.put("2022-08-28T19:08", power=gamma(-20))
    monkeypatch.setattr(R, "WAIT", 0)
    whole, tried = R.address, []

    def address(store, key):
        tried.append(key)
        return whole(store, key) if len(tried) > breaks else str(radar.root / "not a picture")

    monkeypatch.setattr(R, "address", address)
    if breaks < R.TRIES:
        assert len(list(R.looks(radar, BOX, R.passes(radar, BOX)))) == 1
    else:
        with pytest.raises(rasterio.errors.RasterioIOError):
            list(R.looks(radar, BOX, R.passes(radar, BOX)))


@pytest.mark.parametrize("angle, kept", [(30, 0), (31, 1), (45, 1), (46, 0)])
def test_the_edges_of_the_swath_are_left_out(radar, angle, kept):
    """Where wofs.py leaves them out: at 30.64 and 45.24 degrees."""
    radar.put("2024-09-10T19:08", gamma(-10, angle), angle=angle)
    assert len(list(R.looks(radar, BOX, R.passes(radar, BOX)))) == kept


def test_a_pass_that_saw_nothing_is_no_pass(radar):
    radar.put("2024-09-10T19:08", np.nan, mask=0, angle=R.NOTHING)
    assert list(R.looks(radar, BOX, R.passes(radar, BOX))) == []


# --- the moon ------------------------------------------------------------------------------


@pytest.mark.parametrize("phase", ["2018-01-02T02:24", "2022-08-27T08:17", "2024-09-03T01:55",
                                   "2024-09-18T02:34", "2026-08-12T17:37"])
def test_the_moon(phase):
    """New and full moons from an almanac."""
    for days in (0.5, 3, 13):
        before = datetime.fromisoformat(phase) - timedelta(days=days)
        assert R.moon(before.isoformat(timespec="minutes")) == pytest.approx(days, abs=1 / 24)


# --- a flood on a plain -------------------------------------------------------------------------


SEPTEMBER = ("2024-09-01", "2024-09-30")


def rains(days, wet, tidal=False, floods=(SEPTEMBER,), box=BOX):
    """A plain with a pass on each of the days. `wet` gives the rows that were water."""
    land = np.ones(box.shape, bool)
    out = R.Rains(R.Plain(box, "the plain", floods, tidal=tidal), land, np.zeros(box.shape),
                  [], [])
    for day, rows in zip(days, wet, strict=True):
        water = np.zeros(box.shape, bool)
        water[rows] = True
        out.passes.append(R.Pass(f"{day}T19:08", True, 60, ()))
        out.wet.append(np.packbits(water))
    return out


def test_ground_is_flooded_when_it_is_wet_then_and_not_as_a_rule():
    days = [f"{year}-09-{day}" for year in (2022, 2023) for day in ("05", "17", "29")]
    here = rains([*days, "2024-09-10", "2024-09-30", "2024-10-04", "2023-11-01"],
                 [slice(0, 10)] * 5 + [slice(0, 11)]  # wet every September, and once a bit more
                 + [slice(0, 30), slice(5, 25), slice(40, 50), slice(0, 60)])
    assert here.during(SEPTEMBER) == [6, 7]  # the pass of October came after it
    assert here.usual(SEPTEMBER) == list(range(6))  # and November is another month
    flood = here.flooded(SEPTEMBER)
    assert flood[11:25].all() and not flood[:11].any() and not flood[25:].any()
    assert here.km2(6) == pytest.approx(30 * 50 * BOX.km2)
    assert (here.water(7)[5:25]).all() and here.water(7).sum() == 20 * 50


def test_a_short_flood_is_judged_by_the_first_pass_after_it():
    short = ("2024-09-01", "2024-09-02")
    here = rains(["2023-09-12", "2024-08-29", "2024-09-10", "2024-09-22"],
                 [slice(0, 5), slice(0, 60), slice(0, 20), slice(0, 30)], floods=(short,))
    assert here.during(short) == [2] and here.usual(short) == [0]
    assert here.flooded(short)[5:20].all() and here.flooded(short).sum() == 15 * 50
    with pytest.raises(ValueError, match="no pass"):
        here.during(("2024-09-23", "2024-09-24"))


def test_a_year_with_another_flood_is_not_usual():
    earlier = ("2022-08-31", "2022-09-06")
    here = rains(["2021-09-05", "2022-09-05", "2024-09-05"], [slice(0, 1)] * 3,
                 floods=(earlier, SEPTEMBER))
    assert here.usual(SEPTEMBER) == here.usual(earlier) == [0]


def test_high_tides_are_not_what_is_usual():
    """The 24th of September 2025 was three days after the new moon, and the 18th three
    days before it."""
    days = ["2025-09-18", "2025-09-24", "2024-09-10"]
    assert rains(days, [slice(0, 1)] * 3).usual(SEPTEMBER) == [0, 1]
    assert rains(days, [slice(0, 1)] * 3, tidal=True).usual(SEPTEMBER) == [1]


def test_a_year_counts_the_ground_that_was_wet_twice():
    days = ["2024-09-05", "2024-09-17", "2024-09-29", "2025-09-18", "2025-09-24", "2025-10-06"]
    wet = [slice(0, 10), slice(5, 30), slice(20, 40), slice(0, 60), slice(0, 60), slice(50, 60)]
    years = rains(days, wet).years()
    assert list(years) == ["2024", "2025"]
    assert years["2024"][5:10].all() and years["2024"][20:30].all()
    assert years["2024"].sum() == 15 * 50
    # The 24th came six days after the 18th, and is left out, as are high tides on a tidal
    # plain. Then that year has only one pass left, and no ground was wet at two.
    assert years["2025"][50:].all() and years["2025"].sum() == 10 * 50
    assert not rains(days, wet, tidal=True).years()["2025"].any()


def told(capsys):
    """What was printed, with one space for any white."""
    return " ".join(capsys.readouterr().out.split())


def test_land_under_water_from_july_to_november(radar, monkeypatch):
    """Not in June or December, not beyond the land, and not at a pass that saw less than
    nine tenths of it."""
    land = np.ones(BOX.shape, bool)
    land[:, :20] = False
    monkeypatch.setattr(R, "landsat", lambda store, years, box: ("the percent", ~land))
    monkeypatch.setattr(R, "ground", lambda box, permanent: ~permanent)
    dark = np.full(BOX.shape, gamma(-10))
    dark[:30] = gamma(-20)
    for n, day in enumerate(("2024-06-30", "2024-07-01", "2024-09-10", "2024-11-30",
                             "2024-12-01")):
        mask = np.ones(BOX.shape, "uint8")
        mask[:, 46:] = day != "2024-09-10"
        radar.put(f"{day}T19:08", dark, mask=mask, scene=f"A{n}")
    here = R.in_the_rains(radar, [], R.Plain(BOX, "the plain", ()))
    assert [one.when[:10] for one in here.passes] == ["2024-07-01", "2024-11-30"]
    assert here.percent == "the percent" and (here.land == land).all()
    water = here.water(1)
    assert water[:29, 21:].all() and not water[:, :20].any() and not water[31:].any()
    assert here.km2(1) == pytest.approx(water.sum() * 22.0 * 22.2 / 1e6, rel=0.01)


WIDE = R.Box.of("wide", -13.1, 8.8, -13.0, 8.92)


@pytest.fixture
def bare(monkeypatch):
    """Ground without a town, a tree or a house on it."""
    for what in ("in_a_town", "under_trees", "built_on"):
        monkeypatch.setattr(R, what, lambda box, *_: np.zeros(box.shape, bool))


def test_what_is_said_of_a_plain(bare, capsys):
    """Its rows are 0.24 km² each. The first pass is one of the morning, and counts too."""
    days = ["2023-09-05", "2023-09-17", "2023-09-29", "2024-09-10", "2024-09-22"]
    here = rains(days, [slice(0, n) for n in (10, 20, 120, 200, 300)], box=WIDE)
    here.passes[0] = replace(here.passes[0], rising=False)
    here.percent[:] = 2
    here.percent[:150], here.percent[150:170] = 0, 10
    R.show_plain(here)
    said = told(capsys)
    assert "| 2023 | 5/9: 2, 17/9: 5, 29/9: 29 |" in said
    # Water at both passes of the flood and at none of the usual ones: the rows 120 to 200.
    assert ("| 2024-09-01 to 2024-09-30 | 48.9 on 2024-09-10, 73.3 on 2024-09-22 | 3 | 4.9 | 24.4 "
            "| 29.3 | 19.6 | 38% | 25% |") in said
    R.show_years(here)
    said = told(capsys)
    # At two passes or more: the rows to 20 in 2023, and to 200 in 2024.
    assert "| 2023 | 4.9 | | | 2024 | 48.9 | yes |" in said
    assert "| 1 | 44.0 | | 2 | 4.9 |" in said
    # Of the five passes the rows to 10 were water at all, to 20 at four, to 120 at three,
    # to 200 at two and to 300 at one, which is no more than 20%.
    assert ("| water on 2024-09-22 | 73.3 | 40.0% | 66.7% | 67% | "
            "| 2024-09-01 to 2024-09-30 | flooded, as above | 19.6 | 40.0% | 100.0% | 100% |"
            ) in said


def test_a_flood_is_counted_in_each_district_by_itself(monkeypatch, capsys):
    """The border leaves a fifth of the plain to the first of them."""
    border = WIDE.west + 100 * R.STEP
    halves = {"SL0302": rectangle(-14, 8, border, 10), "SL0304": rectangle(border, 8, -12, 10)}
    monkeypatch.setattr(R.fields, "districts", lambda codes: [halves[code] for code in codes])
    here = rains(["2023-09-05", "2024-09-10", "2024-09-22"],
                 [slice(0, n) for n in (100, 200, 300)], box=WIDE)
    R.show_plain(here)
    assert "by district" not in told(capsys)
    here.plain = replace(here.plain, districts=("SL0302", "SL0304"))
    R.show_plain(here)
    said = told(capsys)
    assert ("| 2024-09-01 to 2024-09-30 | Bonthe | 9.8 on 2024-09-10, 14.7 on 2024-09-22 | 1 "
            "| 4.9 | 4.9 | 4.9 |") in said
    assert ("| 2024-09-01 to 2024-09-30 | Pujehun | 39.1 on 2024-09-10, 58.7 on 2024-09-22 | 1 "
            "| 19.6 | 19.6 | 19.6 |") in said


def test_a_map_of_the_years_is_blank_where_the_radar_cannot_tell(monkeypatch, capsys):
    """In a town, whatever it has there. Under trees, where Landsat has seen water, and two
    pixels to each side of a house, only if it has none. A pixel that is more than one of
    these counts as the first. For a house it is enough that any of the ground is built on. And
    what it says of the villages: one at each edge of the land that has a colour and of the land
    that has none, one in the town, one beside the house and one where it is not counted. A
    hamlet is not one, and nor is a village elsewhere, to whichever side."""
    def columns(first, last):
        return np.broadcast_to((np.arange(500) >= first) & (np.arange(500) < last), WIDE.shape)

    monkeypatch.setattr(R, "in_a_town", lambda box: columns(0, 100))
    monkeypatch.setattr(R, "under_trees", lambda box: columns(50, 200))
    monkeypatch.setattr(R, "built_on", lambda box, least=128: columns(400, 401) & (least == 0))
    monkeypatch.setattr(R.K, "rows_of", lambda file: [
        {"kind": kind, "lng": WIDE.west + (column + 0.5) * R.STEP,
         "lat": WIDE.north - (row + 0.5) * R.STEP} for kind, row, column in (
            ("village", 0, 100), ("village", 99, 499), ("village", 100, 300),
            ("village", 100, 499), ("village", 499, 300), ("village", 0, 0),
            ("village", 300, 402), ("village", 99, 400),
            ("village", 500, 300), ("hamlet", 300, 400), ("village", 700, 300),
            ("village", -150, 300),
            ("village", 300, -1), ("village", 300, 500))] if "osm" in file else None)
    here = rains(["2023-09-05", "2024-09-10", "2024-09-22"],
                 [slice(0, 300), slice(0, 100), slice(0, 100)], box=WIDE)
    here.land[500:] = False
    here.percent[columns(150, 300)], here.percent[columns(300, 400)] = R.K.WET, R.K.WET - 0.1
    ever = np.arange(600)[:, None] < 100  # once in 2023 is not enough
    town, trees, landsat, houses = R.blank(here, ever & here.land).values()
    dry = here.land & ~ever
    assert (town == columns(0, 100) & here.land).all()
    assert (trees == columns(100, 200) & dry).all()
    assert (landsat == columns(200, 300) & dry).all()
    assert (houses == columns(398, 403) & dry).all()
    R.show_years(here)
    said, pixel = told(capsys), WIDE.km2
    assert "| share of the land | villages, of 8 |" in said
    assert "or of the border, which is blank too: 1." in said
    for what, wide, tall, villages in (
            ("in one year or more", 400, 100, 3), ("in none", 195, 400, 3),
            ("blank: a town or a larger village", 100, 500, 1),
            ("blank: under trees", 100, 400, 0),
            ("blank: water that only Landsat has seen", 100, 400, 0),
            ("blank: a house within 50 m", 5, 400, 1)):
        area = wide * tall
        assert (f"| {what} | {area * pixel:.1f} | {area / (500 * 500):.1%} | {villages} |"
                ) in said
    assert (f"5% of its clear views or more on {150 * 500 * pixel:.0f} km² of this land. On 80% of "
            f"that the radar has none in any year.") in said
    assert "Landsat has as never wet on 50% of it." in said


def test_the_water_by_the_moon(capsys):
    """The 18th of September 2023 was over ten days before the full moon, and the 24th over
    four."""
    here = rains(["2023-09-18", "2023-09-24", "2024-09-10"],
                 [slice(0, 100), slice(0, 200), slice(0, 300)], box=WIDE)
    R.show_tide(here)
    said = told(capsys)
    assert "without 2024" in said
    assert "| 4 to 7 | 1 | 48.9 | 48.9 | 1.0 |" in said
    assert "| 10 to 15 | 1 | 24.4 | 24.4 | 0.5 |" in said


def test_landsats_pictures_of_a_flood(monkeypatch, capsys, tmp_path):
    """Of the larger of two, from eight days before to sixteen after. In one of the pictures
    the northern third is water and the rest dry, and in the other all of it is under cloud."""
    larger = ("2024-09-10", "2024-09-22")
    days = ["2022-09-05", "2023-09-05", "2024-09-10", "2024-09-22"]
    here = rains(days, [slice(0, 5), slice(0, 0), slice(0, 60), slice(0, 60)],
                 floods=(("2022-09-04", "2022-09-06"), larger))
    corner = 714_000, 986_100
    lat = np.array(transform("EPSG:32628", "EPSG:4326", [corner[0]] * 80,
                             [corner[1] - 30 * (n + 0.5) for n in range(80)])[1])
    third = np.where(lat > BOX.north - 20 * R.STEP, R.K.WATER, R.K.DRY)[:, None]
    pictures = {"2024-09-01": third, "2024-09-02": third, "2024-10-08": np.uint8([[64]]),
                "2024-10-09": third, "2022-09-05": third}
    for day, flags in pictures.items():
        with rasterio.open(tmp_path / f"x_{day}_water.tif", "w", driver="GTiff", count=1, width=90,
                           height=80, dtype="uint8", crs="EPSG:32628",
                           transform=from_origin(*corner, 30, 30)) as dst:
            dst.write(np.broadcast_to(np.uint8(flags), (80, 90)), 1)
    monkeypatch.setattr(R.K, "scene_list", lambda track: {
        f"x_{day}_water.tif": "" for day in sorted(pictures)})
    monkeypatch.setattr(R.K, "open_scene", lambda key, bucket=None: (
        contextlib.nullcontext(), tmp_path / key))
    monkeypatch.setattr(R.K, "scene_record", lambda key: ("T1", "landsat-9"))
    monkeypatch.setattr(R.K, "brightness", lambda *_: 0.05)
    R.show_landsat_then(here)
    said = capsys.readouterr().out
    assert "from 2024-09-10 to 2024-09-22" in said
    rows = [[x.strip() for x in line.split("|")[1:-1]] for line in said.splitlines()
            if line.startswith("| 20")]
    assert [row[0] for row in rows] == ["2024-09-02", "2024-10-08"]
    pixels = int(rows[0][2])
    assert pixels == pytest.approx(BOX.shape[0] * BOX.shape[1] * BOX.km2 * 1e6 / 900, rel=0.02)
    assert rows[0][3] == rows[0][2] and int(rows[0][4]) == pytest.approx(pixels / 3, rel=0.05)
    assert rows[1][3:] == ["0", "0", ""]


def test_where_the_water_lies(monkeypatch, capsys):
    """Half of the land is low, and nearly all of the water is on it. A third of the low land
    is under trees, and all of the high land."""
    above = np.full(BOX.shape, 3.0)
    above[:30] = 1.0
    above[:, 0] = np.nan  # where it is not known, it does not count
    trees = np.zeros(BOX.shape, bool)
    trees[20:] = True
    monkeypatch.setattr(R, "height", lambda box: above)
    monkeypatch.setattr(R, "under_trees", lambda box: trees)
    R.show_height(rains(["2024-09-05", "2024-09-17"], [slice(0, 20), slice(20, 40)]))
    said = " ".join(capsys.readouterr().out.split())
    assert "50% of this land, and 50% to 100% of the water" in said
    assert "Trees cover 33% of that low land" in said


def test_trees_and_heights_are_read_from_every_square(monkeypatch):
    """The heights come in squares of one degree and the cover in squares of three. A box
    across the corner of four needs all of them, and mangroves are trees too."""
    box, asked = R.Box.of("corner", -12.004, 8.996, -11.996, 9.004), []

    def read(box, url, nothing):
        asked.append(url.rsplit("/", 1)[1])
        out = np.full(box.shape, nothing, np.float32)
        half = [slice(0, box.shape[0] // 2), slice(box.shape[0] // 2, None)]
        north, west = ("N09" in url), ("W015" in url or "W013" in url)
        out[half[not north], half[not west]] = {
            (True, True): 10, (True, False): 95, (False, True): 50, (False, False): 0}[
                north, west]
        return out

    monkeypatch.setattr(R, "from_the_web", read)
    trees = R.under_trees(box)
    half = box.shape[0] // 2
    assert trees[:half].all() and not trees[half:].any()
    assert [name.split("_")[-2] for name in asked] == ["N06W015", "N06W012", "N09W015", "N09W012"]
    asked.clear()
    assert np.unique(R.height(box)).tolist() == [0, 10, 50, 95]
    assert sorted(name.split("_")[4] + name.split("_")[6] for name in asked) == [
        "N08W012", "N08W013", "N09W012", "N09W013"]


def test_how_much_of_the_country_is_under_trees(monkeypatch, tmp_path):
    """Two of the files of that map, with pixels of half a degree, one in two of them each
    way. The country is two degrees across: the last row of the one that is south, all trees,
    and two rows of the other, with mangroves on one pixel. A row in the north has less
    ground. The three other pixels of each four are trees where that one is not, and the
    small copy that the file carries goes by those. It is not to be read."""
    assert [url.split("_")[-2] for url in R.covers(C.BBOX)] == [
        "N06W015", "N06W012", "N09W015", "N09W012"]
    south, north = np.full((3, 3), 10), np.full((3, 3), 30)
    south[1:], north[2, 2] = 30, 95
    for lat, cover in ((9, south), (12, north)):
        full = np.where(cover == 30, 10, 30).repeat(2, axis=0).repeat(2, axis=1)
        full[1::2, 1::2] = cover
        with rasterio.open(tmp_path / f"{lat}.tif", "w", driver="GTiff", count=1, width=6,
                           height=6, dtype="uint8", crs="EPSG:4326",
                           transform=from_origin(-15, lat, 0.5, 0.5)) as dst:
            dst.write(full.astype("uint8"), 1)
            dst.build_overviews([2], Resampling.mode)
        with rasterio.open(tmp_path / f"{lat}.tif") as src:
            small = src.read(1, out_shape=(3, 3))
        assert (np.isin(small, R.TREES) != np.isin(cover, R.TREES)).all()
    whole = rasterio.open
    monkeypatch.setattr(rasterio, "open", lambda path, *a, **k: whole(
        str(path).removeprefix("/vsicurl/"), *a, **k))
    monkeypatch.setattr(R, "covers", lambda bounds: [str(tmp_path / f"{lat}.tif")
                                                     for lat in (9, 12)])
    monkeypatch.setattr(R, "THIN", 2)
    monkeypatch.setattr(R, "TILES", 2)
    monkeypatch.setattr(R.C, "BBOX", (-14, 8, -12, 11))
    monkeypatch.setattr(R.fields, "outline", lambda: [rectangle(-14, 8, -12, 11)])
    first, second, third = (math.cos(math.radians(lat)) for lat in (8.5, 9.5, 10.5))
    assert R.wooded() == pytest.approx(
        (2 * first + second) / (2 * (first + second + third)), abs=1e-6)


# --- the city ------------------------------------------------------------------------------------


def city(values, wet):
    """A city of one place that fills the box. `values`: decibels, one row for each pass."""
    steps = np.array([np.bincount(R.steps(10 ** (np.array(row) / 10), 0.0), minlength=256)
                      for row in values])
    days = ("2022-08-04", "2022-08-16", "2022-08-28", "2022-09-09")[:len(values)]
    return R.Survey(BOX, {"kroo-bay": np.ones(BOX.shape, bool)},
                  [R.Pass(f"{day}T19:08", True, 60, ()) for day in days], {"kroo-bay": steps},
                  {"kroo-bay": np.array(wet)}, None, None)


def test_the_brightness_of_a_place():
    here = city([[-5.0, -5.0, -15.0, np.nan], [-11.9, -12.1, -16.1, -3.0]], [0, 0])
    assert here.seen("kroo-bay").tolist() == [3, 4]
    mean = 10 * math.log10((2 * 10 ** -0.5 + 10 ** -1.5) / 3)
    assert here.bright("kroo-bay")[0] == pytest.approx(mean, abs=0.13)
    assert here.darker("kroo-bay", -12).tolist() == pytest.approx([1 / 3, 1 / 2])
    assert here.darker("kroo-bay", -16).tolist() == pytest.approx([0, 1 / 4])


@pytest.mark.parametrize("flood, which, after", [
    ("2022-08-04", 0, 0.8), ("2022-08-05", 1, 11.8), ("2022-08-28", 2, 0.8)])
def test_the_next_pass_after_a_flood(flood, which, after):
    i, days = R.next_pass(city([[-5.0]] * 3, [0] * 3), flood)
    assert i == which and days == pytest.approx(after, abs=0.01)


def test_after_the_last_pass_there_is_none():
    with pytest.raises(ValueError, match="no pass"):
        R.next_pass(city([[-5.0]] * 3, [0] * 3), "2022-08-29")


PLACE = R.K.Place("x", "The Place", BOX.west + 32 * R.STEP, BOX.north - 30 * R.STEP)


def built_in_the_north(frame):
    """Over a frame of the map: True where it lies in the northern half of BOX, or beyond."""
    y = frame.transform.f + (np.arange(frame.shape[0]) + 0.5) * frame.transform.e
    _, lat = transform(D.CRS, "EPSG:4326", [frame.transform.c] * y.size, y)
    return np.broadcast_to(np.array(lat)[:, None] > PLACE.lat, frame.shape)


class Houses:
    built = staticmethod(lambda frame, work: built_in_the_north(frame) * np.uint8(towns.BUILT))
    over = staticmethod(lambda frame, work: built_in_the_north(frame))


@pytest.mark.parametrize("squares, most, some", [
    (0, False, False), (1, False, True), (4, False, True), (5, True, True), (9, True, True)])
def test_what_is_built_on(monkeypatch, squares, most, some):
    """A pixel of the map is nine squares of 10 m. So many of them have a house."""
    class Nine:
        built = staticmethod(lambda frame, work: np.full(frame.shape, squares * towns.BUILT / 9,
                                                         np.uint8))

    monkeypatch.setattr(R, "footprint", lambda: (Nine, None))
    assert (R.built_on(BOX) == most).all() and (R.built_on(BOX, 0) == some).all()


@pytest.fixture
def by_the_sea(radar, monkeypatch):
    """Land with the sea to the west of it, and houses on its northern half. The outline of
    the country takes in a little of the sea."""
    monkeypatch.setattr(R.fields, "outline", lambda: [
        rectangle(BOX.west + 8 * R.STEP, 8, -12, 10)])
    monkeypatch.setattr(R.fields, "districts", lambda codes: [rectangle(-14, 8, -12, 10)])
    monkeypatch.setattr(R, "footprint", lambda: (Houses, None))
    monkeypatch.setattr(R, "landsat", lambda store, years, box: (
        None, box.west + (np.arange(box.shape[1]) + 0.5) * R.STEP
        < BOX.west + 10 * R.STEP + np.zeros(box.shape)))
    return radar


def test_a_flood_in_the_city_is_counted_at_its_place(by_the_sea, monkeypatch, capsys):
    """On the evening of the second flood there is water at the place, on the shore near it and
    in a corner beyond 500 m, and on the morning after it at the place alone."""
    def put(when, *wet, mask=1, **more):
        power = np.full(BOX.shape, gamma(-5))
        power[:, :10] = gamma(-25)
        for some in wet:
            power[some] = gamma(-20)
        by_the_sea.put(when, power, mask=mask, scene=when[5:10].replace("-", ""), **more)

    here, corner = np.s_[25:35, 25:35], np.s_[:6, 40:]
    shore, far = np.s_[25:35, 10:14], np.s_[:4, 10:14]
    put("2022-08-04T19:08")
    put("2022-08-16T19:08", here, mask=np.arange(60)[:, None] > 10)  # it saw too little
    put("2022-08-28T19:08", here, corner, shore, far)
    put("2022-08-29T06:42", here, rising=False, track=52)
    monkeypatch.setattr(R, "city_box", lambda: BOX)
    monkeypatch.setattr(R, "city_places", lambda: (PLACE,))
    monkeypatch.setattr(R, "FLOODS", {"2022-08-03": ("x",), "2022-08-28": ("x",)})
    monkeypatch.setattr(R, "STOOD", ("x", "2022-08-28", "2022-08-28"))
    city = R.freetown(by_the_sea, [])
    assert [one.when[:10] for one in city.passes] == ["2022-08-04", "2022-08-28", "2022-08-29"]
    assert R.evenings(city) == [0, 1]

    # The land is over 100 m from the sea, the place within 500 m, the rest of the city
    # built up and beyond that, and the sea over 100 m from the land.
    away = BOX.away(PLACE)
    land = np.broadcast_to(np.arange(50) >= 14, BOX.shape)
    north = np.broadcast_to(np.arange(60)[:, None] < 30, BOX.shape)
    assert (city.zones[R.ALL] == land).all() and (city.zones["x"] == land & (away <= 500)).all()
    rest = land & (away > 500) & north
    assert rest.any() and (city.zones[R.REST] == rest)[[*range(29), *range(31, 60)]].all()
    assert city.zones[R.SEA].all(axis=0).nonzero()[0].tolist() == [*range(6)]
    assert (city.zones[R.STRIP] == np.isin(np.arange(50), range(10, 14))).all()

    # The median takes the corners off a square of water.
    at_the_place, beyond = int(city.wet["x"][1]), int(city.wet[R.REST][1])
    assert 80 < at_the_place <= 100 and 50 < beyond <= 60
    assert city.wet["x"].tolist() == [0, at_the_place, at_the_place]
    assert city.wet[R.ALL].tolist() == [0, at_the_place + beyond, at_the_place]
    assert (city.wet[R.SEA] == 6 * 60).all() and (city.often == 3).all()
    assert city.water[30, 30] == 2 and city.water[2, 45] == 1 and city.water[45, 30] == 0

    R.show_reported(by_the_sea, city)
    said = told(capsys)
    seen = int((land & (away <= 500)).sum())
    share = f"{2 * at_the_place / (3 * seen):.2%}"
    assert (f"| 2022-08-03 | The Place | 2022-08-04 19:08 | 1.8 | {seen} | 0 | {share} | 0 | "
            f"100% |") in said
    # On the shore as well, but not where that is further away.
    on_the_shore = int(re.search(rf"\| 0.8 \| {seen} \| {at_the_place} \| {share} "
                                 r"\| (\d+) \| 100% \|", said)[1])
    assert int(city.wet[R.STRIP][1]) - 16 <= on_the_shore <= 4 * 10
    assert 30 <= on_the_shore < int(city.wet[R.STRIP][1])
    assert (f"| all of Freetown | 2022-08-28 19:08 | 0.8 | {60 * 36} | {at_the_place + beyond} | "
            ) in said
    assert (f"called {at_the_place} of its pixels water at most | pass (UTC) | pixels seen "
            f"| called water | |---|---|---| | 2022-08-28 19:08 | {seen} | {at_the_place} |"
            ) in said
    assert "| 2022-08-29 06:42 |" not in said
    R.show_every_pass(city)
    said = told(capsys)
    assert "3 passes over Freetown from 2022-08-04 to 2022-08-29, 2 of them in the evening" in said


def test_how_much_of_the_sea_nearby_was_found(by_the_sea, monkeypatch, capsys):
    """On a stormy evening the rule misses two thirds of it, of what the pass saw: the first
    ten rows are not in the picture. Further away than it asks for it is as smooth as ever."""
    power = np.full(BOX.shape, gamma(-5))
    power[:, :10] = gamma(-25)
    power[20:, :10] = gamma(-12)
    by_the_sea.put("2022-08-28T19:08", power, mask=np.arange(60)[:, None] >= 10)
    monkeypatch.setattr(R, "COVER", 0.5)
    monkeypatch.setattr(R, "city_box", lambda: BOX)
    monkeypatch.setattr(R, "city_places", lambda: (PLACE,))
    monkeypatch.setattr(R, "FLOODS", {"2022-08-28": ("x",)})
    monkeypatch.setattr(R, "STOOD", ("x", "2022-08-28", "2022-08-28"))
    city = R.freetown(by_the_sea, [])
    for metres, share in ((2000, 10 / 50), (650, None)):
        monkeypatch.setattr(R, "SEAWARD", metres)
        R.show_reported(by_the_sea, city)
        found = re.search(r"\| The Place \| (?:[^|]*\|){6} (\d+)% \|", told(capsys))
        there = city.zones[R.SEA] & (BOX.away(PLACE) <= metres) & (np.arange(60)[:, None] >= 10)
        if share is None:
            share = (np.nonzero(there)[0] < 20).mean()
            assert 0 < share < 0.2
        assert int(found[1]) == pytest.approx(100 * share, abs=1.5)


def test_a_flood_in_another_town_is_counted_where_the_map_is_blank(by_the_sea, monkeypatch, capsys):
    """That is its northern half here, and there is water in both. Of the third flood only the
    day of the report is known. The satellite saw its water the evening before, and none after."""
    monkeypatch.setattr(R.K, "from_osm", lambda: {"n1": PLACE})
    monkeypatch.setattr(R.K, "TOWNS", (R.K.Town(
        "n1", 600, (), ("2022-08-03", "2022-08-28", "2022-09-10"), posted=("2022-09-10",)),))
    box = R.Box.around("n1", PLACE, 600)
    middle = box.shape[0] // 2

    def houses_in_the_west(frame, work):
        """As far as the 33rd column of the box."""
        x = frame.transform.c + (np.arange(frame.shape[1]) + 0.5) * frame.transform.a
        lng, _ = transform(D.CRS, "EPSG:4326", x, [frame.transform.f] * x.size)
        return np.broadcast_to(np.array(lng) < box.west + 33 * R.STEP, frame.shape) * np.uint8(255)

    monkeypatch.setattr(Houses, "built", staticmethod(houses_in_the_west))
    dry = np.full(box.shape, gamma(-5))
    near, far = dry.copy(), dry.copy()
    near[middle - 10:middle + 10, 30:40] = gamma(-20)
    far[:10, 30:38] = gamma(-20)
    for when, power in (("2022-08-04", dry), ("2022-08-28", near), ("2022-09-09", far),
                        ("2022-09-21", dry), ("2022-12-14", np.minimum(near, far))):
        by_the_sea.put(f"{when}T19:08", power, box=box, square=box.squares()[0],
                       scene=when[5:].replace("-", ""))
    R.show_towns(by_the_sea, [])
    rows = [[x.strip() for x in line.split("|")[1:-1]]
            for line in capsys.readouterr().out.splitlines() if line.startswith("| The Place")]
    first, then, before, after, every = rows
    assert [row[1:4] for row in (first, then, before, after)] == [
        ["2022-08-03", "2022-08-04 19:08", "1.8"], ["2022-08-28", "2022-08-28 19:08", "0.8"],
        ["2022-09-10", "2022-09-09 19:08", "-0.2"], ["2022-09-10", "2022-09-21 19:08", "11.8"]]
    assert first[5:8] == after[5:8] == ["0", "", "0"] and first[9] == after[9] == "0"
    # Half of the 20 rows of water, in both the town and its middle. Three of its ten columns
    # are on houses, give or take one, because the map of houses has larger pixels.
    pixels, water = int(then[4]), int(then[5])
    assert 90 <= water <= 100 and then[6] == "0.2" and then[9] == str(water)
    assert int(then[7]) == pytest.approx(0.3 * water, abs=10)
    assert pixels == pytest.approx(box.shape[1] * middle, rel=0.35) and int(then[8]) < pixels
    gone = int(before[5])
    assert 60 <= gone <= 80 and before[6] == "0.5" and int(before[9]) < gone
    # In December there was more.
    assert every[:5] == ["The Place", "0 km", f"{water} on 2022-08-28", "5", str(pixels)]
    assert int(every[5]) == pytest.approx(pixels - water - gone, abs=5)
    assert float(every[6][:-1]) == pytest.approx(40 * (water + gone) / pixels, abs=0.1)


def test_a_flood_is_compared_with_the_rest_of_the_city(monkeypatch, capsys):
    """On the evening after it the place was two decibels brighter than usual and the rest of
    the city one. A pass that came on the third day tells nothing."""
    here = city([[-5.0], [-5.0], [-3.0], [-20.0]], [0] * 4)
    rest = city([[-8.0], [-8.0], [-7.0], [-20.0]], [0] * 4)
    here.passes[3] = R.Pass("2022-08-29T06:42", False, 52, ())
    here.zones[R.REST], here.steps[R.REST] = here.zones["kroo-bay"], rest.steps["kroo-bay"]
    monkeypatch.setattr(R, "FLOODS", {"2022-08-26": ("kroo-bay",), "2022-08-27": ("kroo-bay",)})
    R.show_brightness(here)
    said = told(capsys)
    assert "| 2022-08-27 | Kroo Bay | +2.0 | +1.0 | +1.0 | 0.5 | 0 of 3 |" in said
    assert "2022-08-26" not in said
    R.show_other_thresholds(here)
    assert "| 2022-08-27 | Kroo Bay" + " | 0.0% (0.0%)" * 5 in told(capsys)


def test_every_flood_has_a_place_on_the_map():
    known = {p.id for p in R.city_places()}
    for flood, places in R.FLOODS.items():
        assert flood >= "2018" and places and set(places) <= known
    assert R.STOOD[0] in known and R.STOOD[1] < R.STOOD[2]


# --- the whole country ---------------------------------------------------------------------------


def test_a_chiefdom_is_counted_over_all_its_squares(monkeypatch, tmp_path):
    """One lies across two squares and the other in one. Their pixels are a hundredth of a
    degree here. The south of the land is under water."""
    monkeypatch.setattr(R, "STEP", 0.01)
    monkeypatch.setattr(R, "WORK", tmp_path)
    monkeypatch.setattr(R, "chiefdoms", lambda: {
        "both": {"geometry": rectangle(-13.1, 8.4, -12.9, 8.5)},
        "one": {"geometry": rectangle(-13.5, 8.1, -13.4, 8.2)}})
    monkeypatch.setattr(R, "landsat", lambda store, years, box: (None, np.zeros(box.shape, bool)))

    def ground(box, permanent):
        out = ~permanent
        out[80] = False  # 8.19 to 8.20
        return out

    monkeypatch.setattr(R, "ground", ground)
    evening, noise = R.Pass("2024-09-10T19:08", True, 60, ()), R.Pass("2024-09-12T19:00", True,
                                                                     162, (("noise", "1"),))
    some = [evening, noise, R.Pass("2024-08-29T19:08", True, 60, ()),
            R.Pass("2024-09-11T06:42", False, 52, ())]
    monkeypatch.setattr(R, "passes", lambda store, box: some)
    looked = []

    def read(store, box, one, whole):
        looked.append((box.name, one.when))
        brightness = np.full(box.shape, 200, np.uint8)
        brightness[-15:] = 1  # below 8.15 degrees
        if box.name == "N08W013":
            brightness[50:58] = 1  # 8.42 to 8.50
            brightness[:, 5:] = 0  # not seen east of 12.95
        return brightness, 28.0 if one is noise else 41.0

    monkeypatch.setattr(R, "read", read)
    for _ in range(2):
        land, found = R.by_chiefdom(None, [], 9)
        km2 = R.Box.of("x", -14, 8, -13, 9).km2
        assert land == {"both": pytest.approx(200 * km2), "one": pytest.approx(90 * km2)}
        assert list(found) == [(evening.day, 60)]
        assert found[evening.day, 60] == {"both": pytest.approx((150 * km2, 40 * km2)),
                                          "one": pytest.approx((90 * km2, 50 * km2))}
    # Neither of the other month nor in the morning, and nothing twice.
    assert sorted(looked) == [(square, one.when) for square in ("N08W013", "N08W014")
                              for one in (evening, noise)]


def test_the_wettest_pass_of_each_year():
    day = datetime.fromisoformat
    found = {(day(when).date(), track): {"x": counts} for when, track, counts in (
        ("2023-09-04", 162, (100, 3)),
        ("2023-09-05", 60, (50, 2)),  # half of it, so 4
        ("2023-09-28", 162, (49, 40)),  # less than half
        ("2024-09-02", 60, (100, 9)),  # the evening before a new moon, in the west
        ("2024-09-02", 162, (100, 5)),  # the same evening elsewhere
        ("2024-09-08", 162, (100, 8)),  # too soon after it
        ("2024-09-14", 162, (100, 6)),
        ("2024-09-26", 162, (100, 1)))}
    assert R.wettest(found, "x", 100) == {"2023": 4, "2024": 6}
    assert R.wettest(found, "x", 100, 2) == {"2023": 3, "2024": 5}
    # In 2023 there was no third, and it could not have been more than the second.
    assert R.wettest(found, "x", 100, 3) == {"2023": 3, "2024": 1}
    assert R.wettest(found, "y", 100) == {}


@pytest.mark.parametrize("then, others, out", [
    (3.0, (1.0, 2.0, 2.9), True), (2.9, (1.0, 2.0, 2.9), False),
    (1.49, (0.9, 1.0, 1.1), False), (1.5, (0.9, 1.0, 1.1), True)])
def test_what_stands_out(then, others, out):
    most = {"2024": then, **{str(2018 + n): km2 for n, km2 in enumerate(others)}}
    assert R.stands_out(most, "2024") is out
    assert not R.stands_out(most, "2025") and not R.stands_out({"2024": 9.0}, "2024")


def test_which_chiefdoms_stand_out_is_told_by_their_districts(monkeypatch, capsys):
    """All as wet as each other in 2023. In 2024 one that was named is wetter, and one that
    was not. At a second pass the one that was named still is, and two others are."""
    of = {f["properties"]["name"]: code for code, f in R.chiefdoms().items()}
    land = dict.fromkeys(R.chiefdoms(), 100.0)
    dry = dict.fromkeys(land, (100.0, 1.0))
    wet = {**dry, of["Mambolo"]: (100.0, 5.0), of["Jong"]: (100.0, 4.0)}
    then = {**dry, of["Mambolo"]: (100.0, 5.0), of["Neya"]: (100.0, 1.4)}
    days = [(datetime(year, 9, day).date(), 162) for year in (2023, 2024) for day in (4, 16)]
    monkeypatch.setattr(R, "by_chiefdom", lambda store, years, month: (
        land, dict(zip(days, (dry, dry, wet, then), strict=True))) if month == 9 else None)
    monkeypatch.setattr(R, "wooded", lambda: 0.123)
    R.show_country(None, [])
    said = capsys.readouterr().out
    assert "stand out in September" in said and "cover 12% of the country" in said
    assert "| 2023 | 2 | 0 of 25 | 0 of 129 | 0 of 25 | 0 of 129 | 154 |" in said
    assert "| 2024 | 2 | 1 of 25 | 1 of 129 | 1 of 25 | 0 of 129 | 161 |" in said
    assert "Named, and stand out in 2024-09: Kambia: Mambolo\n" in said
    assert "Stand out, and were not named in 2024-09: Bonthe: Jong\n" in said
    assert "Kambia: Samu, Tonko Limba; " in said


def test_the_named_chiefdoms_are_on_the_map():
    names = {code: f["properties"]["name"] for code, f in R.chiefdoms().items()}
    assert len(set(R.LISTED)) == len(R.LISTED) == 25 and set(R.LISTED) <= set(names)
    assert {"Mambolo", "Samu", "Tonko Limba", "Bum", "Barri"} <= {names[c] for c in R.LISTED}
    assert not any("Central" in name for name in names.values())  # Freetown


# --- the start of it ------------------------------------------------------------------------------


def test_it_says_at_once_when_it_cannot_draw(monkeypatch, capsys, tmp_path):
    """And not at the end, after a quarter of an hour."""
    monkeypatch.setattr(R.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(R, "freetown", lambda *a: pytest.fail("it began"))
    with pytest.raises(SystemExit) as stopped:
        R.main(["--figures", str(tmp_path)])
    assert stopped.value.code == 2 and "needs matplotlib" in capsys.readouterr().err


# --- against Landsat ------------------------------------------------------------------------------


def test_the_radar_beside_landsat(radar, monkeypatch, capsys):
    """The north was never wet for Landsat, and is dark to the radar in the odd months. The
    south is a lake that it has in every pass. The shore between them counts for neither, but
    the lake is counted to its edge."""
    monkeypatch.setattr(R.K, "places", lambda: ([], [PLACE]))
    monkeypatch.setattr(R.K, "WIDE", 400)
    box = R.Box.around("x", PLACE, 1000)
    lake = np.zeros(box.shape, bool)
    lake[box.shape[0] // 2:] = True
    monkeypatch.setattr(R, "landsat", lambda store, years, box: (np.where(lake, 90, 0), lake))
    monkeypatch.setattr(R, "ground", lambda box, permanent: ~R.K.within(permanent, 100, *box.pixel))
    for month in range(1, 13):
        power = np.where(lake, gamma(-20), gamma(-20 if month % 2 else -10))
        radar.put(f"2024-{month:02d}-10T19:08", power, box=box, square=box.squares()[0],
                  scene=f"A{month:x}")
    R.show_against_landsat(radar, [])
    said = told(capsys)
    near = box.away(PLACE) <= 400
    dry = near & (np.arange(box.shape[0])[:, None] < box.shape[0] // 2 - 4)
    assert f"| The Place | 12 | never | {dry.sum()} | 50.0% |" in said
    assert f"| The Place | 12 | 50% or more | {(near & lake).sum()} | 100.0% |" in said
    assert "| The Place | never | " + "100% | 0% | " * 6 in said


def test_every_share_is_in_one_class():
    percent = np.array([-1, 0, 0.01, 1.99, 2, 4.99, 5, 19.9, 20, 49.9, 50, 100])
    counts = sum(R.which(percent, low, high).astype(int) for _, low, high in R.CLASSES)
    assert counts.tolist() == [0] + [1] * 11
    never = R.which(percent, *R.CLASSES[0][1:])
    assert never.nonzero()[0].tolist() == [1]
