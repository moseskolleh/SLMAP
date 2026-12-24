"""Which month the vegetation layer shows, and which pixels it believes."""
import datetime as dt
import shutil
import warnings

import config as C
import deafrica as D
import fields
import numpy as np
import pytest
import rasterio
from dea_store import FakeStore
from rasterio.warp import transform
from vegetation import anomaly as V

#: All of it is land, in the middle of the country.
TILE = D.Tile(168, 88)
WATER = "1984--P42Y"
#: Years before 2026 that a pixel needs, and the middle of them here.
ENOUGH = C.NDVI_MIN_EARLIER_YEARS
EARLIER = tuple(range(2026 - ENOUGH, 2026))
USUAL = 0.60


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE, D.Tile(167, 86)])
    s = FakeStore(tmp_path / "dea")
    s.put(V.WATER, TILE, WATER, "frequency", 0.0)
    return s


def month(store, name: str, *, ndvi=USUAL, views=4, tile=TILE):
    """A month of the store: how green it was, and how many clear views that is
    from. Blank where nothing was seen, as Digital Earth Africa's is."""
    shape = (D.TILE_PX, D.TILE_PX)
    views = np.broadcast_to(views, shape)
    store.put(V.GREENNESS, tile, f"{name}--P1M", "clear_count", views, dtype="int8")
    store.put(V.GREENNESS, tile, f"{name}--P1M", "ndvi_mean", np.where(views > 0, ndvi, np.nan))


def before(store, number: str, *, years=EARLIER, ndvi=USUAL, views=4, tile=TILE):
    """The same month, `11`, in the years before 2026."""
    for year in years:
        month(store, f"{year}-{number}", ndvi=ndvi, views=views, tile=tile)


def left(share: float, one, other):
    """`one` in the left `share` of the tile and `other` in the rest."""
    return np.where(np.arange(D.TILE_PX) < share * D.TILE_PX, one, other)


def drawn(field):
    """The value of every pixel that has one."""
    with rasterio.open(field.path) as src:
        assert src.descriptions == (V.BAND,)
        band = src.read(1)
        return band[band != src.nodata]


def share_of_tile(values) -> float:
    return values.size * C.NDVI_PIXEL_M**2 / (D.TILE_PX**2 * 900)


def test_a_month_is_set_against_the_middle_of_the_years_before(store, tmp_path):
    """The middle one, not the average: a year in which a cloud was missed is
    not what is usual."""
    for year, ndvi in zip(EARLIER, (0.10, 0.58, 0.60, 0.62, 0.64), strict=True):
        month(store, f"{year}-11", ndvi=ndvi)
    month(store, "2026-11", ndvi=0.65)
    field = V.plan(store).build(tmp_path)
    assert field.period == "2026-11"
    assert field.updated == "2026-12-05T00:00:00Z"
    assert drawn(field) == pytest.approx(0.05, abs=1e-6)


def test_other_months_and_later_years_have_no_part_in_it():
    months = ["2024-10--P1M", "2024-11--P1M", "2025-11--P1M", "2025-12--P1M", "2026-11--P1M",
              "2027-11--P1M"]
    assert V.years_before("2026-11--P1M", months) == ["2024-11--P1M", "2025-11--P1M"]


def test_the_middle_is_the_median_of_the_years_that_are_there():
    rng = np.random.default_rng(1)
    stack = rng.random((9, 40, 50), dtype="float32")
    stack[rng.random(stack.shape) < 0.4] = np.nan
    stack[:, 0, 0] = np.nan
    stack[1:, 0, 1] = np.nan
    stack[:, 0, 2] = 0.5
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # of a pixel with no year
        expected = np.nanmedian(stack, axis=0)
    np.testing.assert_allclose(V.middle(stack.copy()), expected, rtol=1e-6)
    assert np.isnan(V.middle(stack.copy())[0, 0])


def test_in_the_rains_the_last_clear_month_stays(store, tmp_path):
    before(store, "04")
    month(store, "2026-04", ndvi=0.70)
    before(store, "05")
    month(store, "2026-05", views=left(C.NDVI_MIN_MONTH_COVER - 0.05, 4, 0))
    before(store, "06", views=0)
    month(store, "2026-06")
    field = V.plan(store).build(tmp_path)
    assert field.period == "2026-04"
    assert drawn(field) == pytest.approx(0.10, abs=1e-6)
    # The large files are fetched for that month and its years, and no other.
    assert {k.split("/")[4] for k in store.fetched if "ndvi_mean" in k} == {
        f"{year}-04--P1M" for year in (*EARLIER, 2026)}


#: The coast, to the west of TILE. About a quarter of it is land.
COAST = D.Tile(167, 88)


@pytest.fixture
def two_tiles(store, monkeypatch):
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE, COAST])
    store.put(V.WATER, COAST, WATER, "frequency", 0.0)
    return store


def at(field, lon: float, lat: float) -> float | None:
    """The value of the layer at a place, None where it has none."""
    with rasterio.open(field.path) as src:
        [[value]] = src.sample([(lon, lat)])
        return None if value == src.nodata else float(value)


def test_each_tile_is_set_against_its_own_years(two_tiles, tmp_path):
    """With one tile alone nothing would show that a tile was put in another's
    place, or that all of them were set against the years of the first."""
    before(two_tiles, "11", ndvi=0.60)
    before(two_tiles, "11", ndvi=0.30, tile=COAST)
    month(two_tiles, "2026-11", ndvi=0.65)
    month(two_tiles, "2026-11", ndvi=0.22, tile=COAST)
    field = V.plan(two_tiles).build(tmp_path)
    land = D.land(D.Frame.of([COAST]))
    assert at(field, *place(TILE, D.land(D.Frame.of([TILE])))) == pytest.approx(0.05, abs=1e-6)
    assert at(field, *place(COAST, land)) == pytest.approx(-0.08, abs=1e-6)
    # The numbers go on over the sea in this store. The map ends at the shore.
    assert at(field, *place(COAST, ~land)) is None


def test_the_cover_is_a_share_of_the_country_and_not_of_the_tiles(two_tiles, tmp_path):
    """Sea and neighbours are most of the tiles on the edge. Counted along, they
    would keep every month from being shown, or make a cloudy one pass."""
    before(two_tiles, "10")
    before(two_tiles, "10", tile=COAST)
    month(two_tiles, "2026-10")
    month(two_tiles, "2026-10", tile=COAST)
    # November has all of the coast's tile, sea and land, and half of the other.
    # That is three quarters of the pixels, and 61% of the country.
    before(two_tiles, "11")
    before(two_tiles, "11", tile=COAST)
    month(two_tiles, "2026-11", views=left(0.5, 4, 0))
    month(two_tiles, "2026-11", tile=COAST)
    land = {t: D.land(D.Frame.of([t])).mean() for t in (TILE, COAST)}
    country = (0.5 * land[TILE] + land[COAST]) / (land[TILE] + land[COAST])
    assert country < C.NDVI_MIN_MONTH_COVER <= (0.5 + 1) / 2
    assert V.plan(two_tiles).build(tmp_path).period == "2026-10"


def test_a_month_that_one_tile_does_not_have_is_not_used(two_tiles, tmp_path):
    for tile in (TILE, COAST):
        before(two_tiles, "10", tile=tile)
        before(two_tiles, "11", tile=tile)
        month(two_tiles, "2026-10", tile=tile)
    month(two_tiles, "2026-11")
    assert V.plan(two_tiles).build(tmp_path).period == "2026-10"


def test_it_was_updated_when_the_last_of_its_tiles_was_made(two_tiles, tmp_path):
    for tile in (TILE, COAST):
        before(two_tiles, "11", tile=tile)
        month(two_tiles, "2026-11", tile=tile)
    made = two_tiles.processed
    two_tiles.processed = lambda product, tile, period: (
        "2026-12-06T03:00:00Z" if tile == TILE and period == "2026-11--P1M"
        else made(product, tile, period))
    assert V.plan(two_tiles).build(tmp_path).updated == "2026-12-06T03:00:00Z"


def place(tile, where) -> tuple[float, float]:
    """A place on the map that is well inside `where`, a mask of the tile."""
    far = 40
    inner = where[far:-far, far:-far].copy()
    for shifted in (where[: -2 * far, far:-far], where[2 * far :, far:-far],
                    where[far:-far, : -2 * far], where[far:-far, 2 * far :]):
        inner &= shifted
    rows, columns = np.nonzero(inner)
    frame = D.Frame.of([tile])
    west, south, east, north = C.BBOX
    for n in range(0, rows.size, 997):
        x, y = frame.transform @ (columns[n] + far + 0.5, rows[n] + far + 0.5)
        [lon], [lat] = transform(D.CRS, "EPSG:4326", [x], [y])
        if west < lon < east and south < lat < north:
            return lon, lat
    raise AssertionError("no such place on the map")


def test_no_clear_month_in_a_year_is_an_error(store, tmp_path):
    before(store, "07", views=0)
    month(store, "2026-07", views=0)
    with pytest.raises(D.DEAfricaError, match="none of the last"):
        V.plan(store).build(tmp_path)


def test_one_clear_view_is_not_enough(store, tmp_path):
    before(store, "11")
    month(store, "2026-11", views=left(0.8, C.NDVI_MIN_CLEAR_VIEWS, 1))
    values = drawn(V.plan(store).build(tmp_path))
    assert share_of_tile(values) == pytest.approx(0.8, abs=0.02)


def test_a_pixel_needs_enough_earlier_years(store, tmp_path):
    """In a year with one clear view the pixel was not seen well enough, and that
    year counts for nothing: not among the years, and not in their middle."""
    before(store, "11", years=EARLIER[1:])
    month(store, f"{EARLIER[0]}-11", ndvi=0.0, views=left(0.8, C.NDVI_MIN_CLEAR_VIEWS, 1))
    month(store, "2026-11")
    values = drawn(V.plan(store).build(tmp_path))
    assert share_of_tile(values) == pytest.approx(0.8, abs=0.02)

    month(store, "2020-11", ndvi=0.0, views=1)
    values = drawn(V.plan(store).build(tmp_path / "again"))
    assert values == pytest.approx(0.0, abs=1e-6)
    assert share_of_tile(values) == pytest.approx(0.8, abs=0.02)


def test_rivers_are_left_out(store, tmp_path):
    before(store, "11")
    month(store, "2026-11", ndvi=left(0.25, 0.0, USUAL))
    store.put(V.WATER, TILE, WATER, "frequency", left(0.25, C.NDVI_MAX_WATER_FREQUENCY, 0.49))
    values = drawn(V.plan(store).build(tmp_path))
    assert values == pytest.approx(0.0, abs=1e-6)


def test_ground_that_was_never_seen_clearly_is_not_taken_for_a_river(store, tmp_path):
    before(store, "11")
    month(store, "2026-11")
    store.put(V.WATER, TILE, WATER, "frequency", np.nan)
    assert drawn(V.plan(store).build(tmp_path)).size > 0


def test_a_wild_pixel_counts_as_the_end_of_the_legend(store, tmp_path):
    """Nine pixels make one. Eight that are as usual and one that is bare are a
    ninth of the legend's end, not a ninth of the whole fall."""
    lo, _ = V.limits()
    ndvi = np.full((D.TILE_PX, D.TILE_PX), USUAL)
    ndvi[::3, ::3] = 0.0
    before(store, "11")
    month(store, "2026-11", ndvi=ndvi)
    values = drawn(V.plan(store).build(tmp_path))
    assert values.mean() == pytest.approx(lo / 9, abs=0.001)
    assert values.min() >= lo


def test_clear_views_without_a_value_stop_the_layer(store, tmp_path):
    """The month is chosen by the numbers of clear views. If those no longer say
    where there is a value, the choice and the methods page are wrong."""
    before(store, "11")
    month(store, "2026-11", ndvi=left(0.1, np.nan, USUAL))
    with pytest.raises(D.DEAfricaError, match="no NDVI"):
        V.plan(store).build(tmp_path)


def test_the_large_files_do_not_stay_on_the_disk(store, tmp_path):
    """Six gigabytes, on a machine that has fourteen."""
    before(store, "11")
    month(store, "2026-11")
    held = []
    fetch = store.fetch

    def copied(key, to):
        to.mkdir(parents=True, exist_ok=True)
        held.append(to)
        return shutil.copy(fetch(key, to), to)

    store.fetch = copied
    V.plan(store).build(tmp_path / "work")
    large = {to for to in held if TILE.name in to.name}
    assert large and not any(to.exists() for to in large)


@pytest.mark.parametrize("lo, hi", [(-0.15, 0.15), (-2, 2), (0, 25), (-0.2, 0.7)])
def test_the_ends_of_the_legend_are_not_passed_in_32_bits(lo, hi):
    """Not by the width of a hair either: the tiler refuses such a file."""
    kept = fields.held(np.array([-99.0, 0.1, 99.0]), lo, hi)
    assert kept.dtype == np.float32
    assert lo <= float(kept[0]) and float(kept[2]) <= hi
    assert kept == pytest.approx([lo, 0.1, hi], abs=1e-6)


# --- when a month is made, and when it is made again --------------------------------


def listed(store, *names: str):
    """The months are there, as far as plan() looks. Nobody opens a file."""
    store.held[V.GREENNESS.name, TILE] = {f"{name}--P1M" for name in names}


def test_a_new_month_is_another_recipe(store):
    listed(store, "2026-10")
    before = V.plan(store).recipe
    assert V.plan(store).recipe == before
    listed(store, "2026-10", "2026-11")
    assert V.plan(store).recipe != before


def test_a_month_that_comes_out_of_turn_is_another_recipe(store):
    """April comes after May, and May cannot be shown. The newest month is the
    same one as before, but not the one that the map should show."""
    listed(store, "2026-02", "2026-03", "2026-05")
    before = V.plan(store)
    listed(store, "2026-02", "2026-03", "2026-04", "2026-05")
    after = V.plan(store)
    assert before.newest == after.newest == "2026-05"
    assert before.recipe != after.recipe


def test_a_month_that_is_made_again_is_another_recipe(store):
    listed(store, "2026-10", "2026-11")
    before = V.plan(store).recipe
    store.made[V.GREENNESS.name, "2026-10--P1M"] = "2026-12-18T09:41:31Z"
    assert V.plan(store).recipe != before


def test_an_earlier_year_that_is_made_again_is_another_recipe(store):
    """It cannot be shown, but what is shown is set against it."""
    names = [f"{year}-{m:02d}" for year in (2024, 2025) for m in range(1, 13)]
    listed(store, *names)
    before = V.plan(store).recipe
    assert [m[:7] for m in before["months"]] == names
    store.made[V.GREENNESS.name, "2024-02--P1M"] = "2026-01-18T09:41:31Z"
    assert V.plan(store).recipe != before


def test_a_part_made_month_is_not_one_of_the_earlier_years(store, tmp_path):
    before(store, "11")
    month(store, f"{EARLIER[0] - 1}-11", ndvi=0.0)
    month(store, "2026-11")
    store.made[V.GREENNESS.name, f"{EARLIER[0] - 1}-11--P1M"] = f"{EARLIER[0] - 1}-11-08T20:14:29Z"
    plan = V.plan(store)
    assert f"{EARLIER[0] - 1}-11--P1M" not in plan.recipe["months"]
    plan.build(tmp_path)
    assert not [k for k in store.fetched if f"{EARLIER[0] - 1}-11" in k]


def test_a_month_that_was_made_before_it_was_over_is_not_shown(store, tmp_path, capsys):
    """November 2024, made on the 8th of November 2024. In January most pixels
    would have their two views by then, and the map would say "January"."""
    before(store, "12")
    month(store, "2026-12", ndvi=USUAL - 0.1)
    before(store, "01")
    month(store, "2027-01")
    store.made[V.GREENNESS.name, "2027-01--P1M"] = "2027-01-08T20:14:29Z"
    part = V.plan(store)
    assert "2027-01 is passed by: it was made on 2027-01-08" in capsys.readouterr().out
    assert part.newest == "2026-12"
    field = part.build(tmp_path / "part")
    assert field.period == "2026-12"
    assert drawn(field) == pytest.approx(-0.1, abs=1e-6)

    # Made again in full, it is another recipe, so the site takes it up.
    store.made[V.GREENNESS.name, "2027-01--P1M"] = "2027-02-05T00:06:41Z"
    full = V.plan(store)
    assert full.recipe != part.recipe
    assert full.build(tmp_path / "full").period == "2027-01"


@pytest.mark.parametrize("made, whole", [
    ("2026-11-30T23:59:59Z", False), ("2026-12-01T00:00:00Z", True)])
def test_a_month_is_whole_from_the_first_of_the_next(store, made, whole):
    listed(store, "2026-10", "2026-11")
    store.made[V.GREENNESS.name, "2026-11--P1M"] = made
    assert ("2026-11--P1M" in V.plan(store).recipe["months"]) is whole


def test_nothing_from_before_the_first_year_is_used(store):
    """Digital Earth Africa could add older years to it, from other satellites."""
    first = C.NDVI_FIRST_YEAR
    listed(store, f"{first - 1}-11", f"{first}-11", "2026-11")
    assert V.plan(store).recipe["months"] == [f"{first}-11--P1M", "2026-11--P1M"]


def test_only_the_last_year_of_months_can_be_shown(store, monkeypatch):
    """The older ones are there to be set against. If a whole year has no clear
    month, something is wrong, and the map is not to go back to an old one."""
    names = [f"{y}-{m:02d}" for y in range(2019, 2027) for m in range(1, 13)]
    listed(store, *names)
    given = {}
    monkeypatch.setattr(V, "build", lambda store, tiles, recent, months, *rest: given.update(
        recent=recent, months=months))
    V.plan(store).build(None)
    assert [m[:7] for m in given["recent"]] == names[-12:]
    assert [m[:7] for m in given["months"]] == names


def test_only_part_made_months_is_an_error(store):
    listed(store, "2026-11")
    store.made[V.GREENNESS.name, "2026-11--P1M"] = "2026-11-08T20:14:29Z"
    with pytest.raises(D.DEAfricaError, match="made after it was over"):
        V.plan(store)


def test_a_month_is_over_on_the_first_of_the_next():
    assert fields.ended("2026-11") == dt.date(2026, 12, 1)
    assert fields.ended("2026-12--P1M") == dt.date(2027, 1, 1)
    assert fields.ended("2027-01") == dt.date(2027, 2, 1)


# --- the settings, and the credit -----------------------------------------------------


def test_the_recipe_is_the_settings_and_what_the_source_has(store):
    """site_layers.py asks for the settings alone when the source is down. One
    that is not among them could not be told from an older month."""
    listed(store, "2026-11")
    recipe = V.plan(store).recipe
    assert {k: recipe.pop(k) for k in V.settings()} == V.settings()
    assert set(recipe) == {"months", "files", "water_record"}


def test_the_credit_has_the_years_that_the_map_is_made_from():
    assert "Contains modified Copernicus Sentinel data 2017-2026, and Landsat data" in V.credit(
        "2026-11--P1M")
