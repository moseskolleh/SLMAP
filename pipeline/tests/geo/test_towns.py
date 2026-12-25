"""Which ground belongs to a town. The map of built-up ground is DLR's. What can go wrong
here is where it is laid, what "around" means, and a file that is missing without a word."""
import math

import config as C
import deafrica as D
import landcover
import numpy as np
import pytest
import rasterio
import towns
from rasterio.transform import from_origin
from rasterio.warp import transform

TILE = D.Tile(168, 88)
FRAME = D.Frame.of([TILE])
#: A pixel of theirs, degrees.
STEP = 8.983152841195215e-05
WIDE, TALL = 34.0, 26.0


class Files:
    """A bucket with these files in it."""

    base = "a bucket"

    def __init__(self, root, keys):
        self.root, self.held = root, {k: f"print of {k}" for k in keys}

    def etags(self, prefix):
        return {k: v for k, v in self.held.items() if k.startswith(prefix)}

    def fetch(self, key, to):
        return self.root / key


def middle_of(frame) -> tuple[float, float]:
    x, y = frame.transform * (D.TILE_PX / 2, D.TILE_PX / 2)
    [lng], [lat] = transform(D.CRS, "EPSG:4326", [x], [y])
    return lng, lat


@pytest.fixture
def around_the_middle(tmp_path, monkeypatch):
    """Puts squares of built-up ground around the middle of TILE, in files of their own."""

    def make(*pieces, crs="EPSG:4326", dtype="uint8"):
        lng, lat = middle_of(FRAME)
        for n, (west, north, array) in enumerate(pieces):
            array = np.asarray(array, dtype)
            with rasterio.open(tmp_path / f"{n}.tif", "w", driver="GTiff", count=1, dtype=dtype,
                               height=array.shape[0], width=array.shape[1], crs=crs,
                               transform=from_origin(lng + west * STEP, lat + north * STEP,
                                                     STEP, STEP)) as dst:
                dst.write(array, 1)
        names = [f"{n}.tif" for n in range(len(pieces))]
        monkeypatch.setattr(towns, "files", lambda: names)
        return towns.Footprint(Files(tmp_path, names))

    return make


def square(size: int, built: int, value=towns.BUILT):
    """`size` pixels each way, with `built` by `built` in the middle of it."""
    out = np.zeros((size, size), np.uint8)
    edge = (size - built) // 2
    out[edge:edge + built, edge:edge + built] = value
    return out


def test_which_files_the_country_needs():
    """Named for their lower left corner. The country begins at 6.9 degrees north, in the
    row called 6, and 13.3 west is in the column called -14."""
    names = [k.split("/")[1] for k in towns.files()]
    assert names == ["-14_6", "-14_8", "-14_10", "-12_6", "-12_8", "-12_10"]
    assert towns.files()[1] == "wsf_2019/-14_8/WSF2019_v1_-14_8.tif"
    assert [k.split("/")[1] for k in towns.files((-13.3, 8.3, -13.1, 8.6))] == ["-14_8"]


def test_the_houses_are_laid_where_they_are(around_the_middle, tmp_path):
    """A kilometre of houses in the middle of the tile, by its longitude and latitude."""
    built = around_the_middle((-150, 150, square(300, 100))).built(FRAME, tmp_path)
    rows, columns = np.nonzero(built > towns.BUILT / 2)
    assert rows.mean() + 0.5 == pytest.approx(D.TILE_PX / 2, abs=0.6)
    assert columns.mean() + 0.5 == pytest.approx(D.TILE_PX / 2, abs=0.6)
    side = 100 * STEP * 111_195 * np.array([1, np.cos(np.radians(middle_of(FRAME)[1]))])
    assert built.sum() / towns.BUILT * D.PIXEL_M**2 == pytest.approx(side.prod(), rel=0.02)
    # Whole pixels in it are full: a share is a share of the pixel, not of the file.
    assert built[D.TILE_PX // 2, D.TILE_PX // 2] == towns.BUILT


def test_two_files_that_overlap_do_not_wipe_each_other(around_the_middle, tmp_path):
    left, right = square(200, 40), np.zeros((200, 200), np.uint8)
    together = around_the_middle((-150, 100, left), (-100, 100, right)).built(FRAME, tmp_path)
    alone = around_the_middle((-150, 100, left)).built(FRAME, tmp_path)
    assert (together == alone).all() and alone.any()


@pytest.mark.parametrize("wrong", [{"crs": D.CRS}, {"dtype": "int16"}])
def test_another_kind_of_file_is_an_error(around_the_middle, tmp_path, wrong):
    with pytest.raises(D.DEAfricaError, match="not a map of 10 m"):
        around_the_middle((-20, 20, square(40, 20)), **wrong).built(FRAME, tmp_path)


def test_a_country_without_houses_is_an_error(around_the_middle, tmp_path):
    """It would put every town back on the map as ground that was never wet."""
    with pytest.raises(D.DEAfricaError, match="not one pixel"):
        around_the_middle((-20, 20, square(40, 0))).built(FRAME, tmp_path)


def test_a_missing_file_is_an_error_and_a_new_one_another_name(tmp_path):
    files = Files(tmp_path, towns.files())
    before = towns.Footprint(files).fingerprint()
    assert before == towns.Footprint(files).fingerprint()
    files.held[towns.files()[-1]] = "made again"
    assert towns.Footprint(files).fingerprint() != before
    del files.held[towns.files()[2]]
    with pytest.raises(D.DEAfricaError, match="-14_10"):
        towns.Footprint(files).fingerprint()


@pytest.mark.parametrize("metres", [0, 33.9, 100, 250])
def test_the_share_around_a_pixel(metres):
    """Against every pixel measured to every other. Beyond the edge nothing is built, and
    that counts as ground."""
    built = np.random.default_rng(4).integers(0, 256, (60, 45), dtype=np.uint8)
    built[20:35, 10:30] = 0
    r, c = np.mgrid[:60, :45]
    size = (np.hypot(*np.meshgrid(np.arange(-40, 41) * TALL, np.arange(-40, 41) * WIDE))
            <= metres).sum()
    mean = np.array([[built[np.hypot((r - y) * TALL, (c - x) * WIDE) <= metres].sum()
                      for x in range(45)] for y in range(60)]) / size
    for least in (30, 100, 127.5):
        got = towns.built_around(built, metres, WIDE, TALL, least)
        assert (got == (mean >= least)).all()
        assert 0 < got.sum() < got.size


def test_small_patches_go_and_small_gaps_are_filled():
    """Smaller than the circle, which is 218 pixels at 250 m."""
    mask = np.zeros((200, 200), bool)
    mask[10:24, 10:24] = True      # 196: a hamlet
    mask[10:25, 100:115] = True    # 225: a village
    mask[60:180, 20:180] = True    # a town
    mask[80:94, 40:54] = False     # 196: a swamp in it
    mask[120:135, 100:115] = False  # 225: a forest in it
    got = towns.whole(mask, 250)
    assert not got[:50, :50].any()
    assert got[10:25, 100:115].all()
    assert got[80:94, 40:54].all()
    assert not got[120:135, 100:115].any()
    assert got.sum() == 225 + 120 * 160 - 225


def test_a_town_is_found_by_the_ground_and_tidied():
    """What the map uses. The ground around the hamlet passes too, but its patch is smaller
    than the circle, and that of the village is a little larger. The edge of the town is
    where a tenth is built on in metres of the ground here, where a pixel is not a square."""
    built = np.zeros((200, 200), np.uint8)
    town, village, hamlet = np.s_[90:130, 90:130], np.s_[20:27, 100:107], np.s_[20:26, 20:25]
    for houses in (town, village, hamlet):
        built[houses] = towns.BUILT
    wide, tall = D.ground_size(C.CENTER[1])
    around = towns.built_around(built, 250, wide, tall, 0.1 * towns.BUILT)
    circle = math.pi * 250**2 / (wide * tall)
    assert 0 < around[:60, :60].sum() < circle < around[:60, 60:].sum() < 1.05 * circle
    got = towns.town(built, 0.1, 250)
    assert not got[:60, :60].any()
    assert (got[60:] == around[60:]).all() and got[60:].any()
    assert (got[:60, 60:] == around[:60, 60:]).all()
    assert towns.town(built, 0.1, 250, smallest=60)[23, 22]


def test_a_town_and_a_farm(around_the_middle, tmp_path):
    """Houses on every third pixel over a kilometre are a town, with the ground between
    them. One farm is not, however solid."""
    streets = np.zeros((600, 300), np.uint8)
    streets[:100:3, 100:200:2] = towns.BUILT
    streets[500:505, 150:155] = towns.BUILT
    found = around_the_middle((-150, 550, streets)).over(FRAME, tmp_path)
    # All but the corners, where most of what is around is fields.
    rows, columns = np.nonzero(found)
    assert found.dtype == bool and 0.7 < found.sum() * D.PIXEL_M**2 / 1e6 < 1
    assert rows.max() < D.TILE_PX / 2 - 100  # the farm is a little below the middle
    centre = round(rows.mean()), round(columns.mean())
    assert found[centre] and found[centre[0] - 10:centre[0] + 10, centre[1]].all()


def test_the_numbers_are_the_settings(around_the_middle, tmp_path, monkeypatch):
    houses = around_the_middle((-150, 150, square(300, 60)))
    sizes = []
    for share, reach in ((0.1, 250), (0.5, 250), (0.1, 100)):
        monkeypatch.setattr(C, "WOFS_TOWN_BUILT", share)
        monkeypatch.setattr(C, "WOFS_TOWN_REACH_M", reach)
        sizes.append(int(houses.over(FRAME, tmp_path).sum()))
    assert sizes[0] > sizes[1] > 0 and sizes[0] > sizes[2] > 0


# --- what docs/methods/water-seen.md is written from ----------------------------------------------


def test_the_other_map_is_laid_like_the_first(around_the_middle, tmp_path, monkeypatch):
    """The same houses, with the number that ESA WorldCover has for them, and trees around."""
    ours = around_the_middle((-150, 150, square(300, 100))).built(FRAME, tmp_path)
    kinds = np.where(square(300, 100) > 0, landcover.BUILT_UP, landcover.TREES)
    around_the_middle((-150, 150, kinds))
    asked = []

    class Store:
        def __init__(self, base):
            assert base == landcover.BUCKET

        def fetch(self, key, to):
            asked.append(key)
            return tmp_path / "0.tif"

    monkeypatch.setattr(D, "Store", Store)
    theirs = towns.worldcover(FRAME, tmp_path)
    # Four files of three degrees have the country in them.
    assert [k.split("_")[-2] for k in asked] == ["N06W015", "N06W012", "N09W015", "N09W012"]
    assert theirs.sum() == pytest.approx(ours.sum(), rel=0.02)
    assert abs(theirs.astype(int) - ours).max() <= 0.5 * towns.BUILT
    assert theirs[D.TILE_PX // 2, D.TILE_PX // 2] == towns.BUILT


def test_how_far_a_town_is_from_its_point():
    found = np.zeros((400, 400), bool)
    found[100:120, 100:120] = True
    wide, tall = D.ground_size(C.CENTER[1])
    assert towns.nearest(found, 110, 110) == 0
    assert towns.nearest(found, 110, 124) == pytest.approx(5 * wide)
    assert towns.nearest(found, 122, 122) == pytest.approx(np.hypot(3 * wide, 3 * tall))
    assert towns.nearest(found, 110, 119 + int(towns.CLOSE / wide) + 1) == np.inf
    assert towns.nearest(found, 0, 0) == np.inf


def test_what_is_in_a_patch_and_what_is_not(monkeypatch, capsys):
    """Three patches: a town with a village in it, a hamlet, and one without a name."""
    found = np.zeros((300, 300), bool)
    found[10:50, 10:50] = found[100:130, 100:130] = found[200:220, 200:220] = True
    places = {"city": [], "town": [("Bo", 20, 20), ("Beside", 60, 20)],
              "village": [("In Bo", 30, 30), ("Far", 280, 10), ("Off", 290, 10)],
              "hamlet": [("Small", 110, 110)]}
    monkeypatch.setattr(towns, "named", lambda frame, *kinds: [p for k in kinds
                                                               for p in places[k]])
    ground = np.ones(found.shape, bool)
    ground[:, 250:] = False
    built = np.where(found, towns.BUILT, 0)
    built[150:170, 0:125] = towns.BUILT  # as much as is in the patches, and in none of them
    built[:, 250:] = towns.BUILT  # another country
    assert found.sum() == 1600 + 900 + 400
    towns.show_found(built, found, ground, FRAME)
    out = capsys.readouterr().out
    assert "Of 2 places that are a city or town in OpenStreetMap, 1 have their point in it" in out
    tall = D.ground_size(C.CENTER[1])[1]
    assert f"The others are beside it: Beside by {11 * tall:.0f} m." in out
    assert "Of 3 places that are a village in OpenStreetMap, 1 have" in out
    assert "Of its 3 patches 1 have the point of a city or town, of the others 0 have the point " \
           "of a village, of the others 1 have the point of a hamlet, and 1 have none." in out
    assert f"Not in it: {2500 / 5400:.0%} of that." in out


def test_every_town_has_a_name_and_a_place():
    frame = D.Frame.of(D.tiles_over())
    big = towns.named(frame, "city", "town")
    assert {"Bo", "Kenema", "Makeni"} <= {name for name, *_ in big}
    # The city is left out by its limit. OpenStreetMap has a village inside that, Oku Town.
    villages = {name for name, *_ in towns.named(frame, "village")}
    assert "Oku Town" not in villages and "Regent" in villages
    assert all(0 <= row < frame.shape[0] and 0 <= column < frame.shape[1] for _, row, column in big)
