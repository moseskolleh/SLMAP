"""Which month the vegetation layer shows, and which pixels it believes."""
import config as C
import deafrica as D
import numpy as np
import pytest
import rasterio
from dea_store import FakeStore
from vegetation import anomaly as V

#: All of it is land, in the middle of the country.
TILE = D.Tile(168, 88)
WATER = "1984--P42Y"
ENOUGH = C.NDVI_MIN_BASELINE_OBS


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "tiles_over", lambda bbox=C.BBOX: [TILE, D.Tile(167, 86)])
    s = FakeStore(tmp_path / "dea")
    s.put(V.WATER, TILE, WATER, "frequency", 0.0)
    return s


def month(store, name: str, *, z=0.5, views=4, baseline=ENOUGH):
    """A month of the store: its anomaly, blank where the baseline is thin or
    nothing was seen, as Digital Earth Africa's is."""
    period = f"{name}--P1M"
    shape = (D.TILE_PX, D.TILE_PX)
    views, baseline = np.broadcast_to(views, shape), np.broadcast_to(baseline, shape)
    given = np.where((baseline >= ENOUGH) & (views > 0), z, np.nan)
    store.put(V.ANOMALY, TILE, period, "clear_count", views, dtype="int8")
    store.put(V.ANOMALY, TILE, period, "ndvi_std_anomaly", given)
    store.put(V.BASELINE, TILE, V.BASELINE_PERIOD, f"count_{V.MONTHS[int(name[5:]) - 1]}",
              baseline, dtype="int16")


def left(share: float, one, other):
    """`one` in the left `share` of the tile and `other` in the rest."""
    return np.where(np.arange(D.TILE_PX) < share * D.TILE_PX, one, other)


def drawn(field):
    """The value of every pixel that has one."""
    with rasterio.open(field.path) as src:
        assert src.descriptions == (V.BAND,)
        band = src.read(1)
        return band[band != src.nodata]


def test_the_baseline_is_the_one_the_methods_page_names():
    assert V.BASELINE_PERIOD == "1984--P37Y"  # 1984 to 2020, both ends counted


def test_the_newest_month_is_shown_when_most_of_the_country_has_it(store, tmp_path):
    month(store, "2026-10", z=-1.0)
    month(store, "2026-11", z=0.5)
    field = V.plan(store).build(tmp_path)
    values = drawn(field)
    assert field.period == "2026-11"
    assert field.updated == "2026-11-28T00:00:00Z"
    assert values == pytest.approx(0.5)


def test_in_the_rains_the_last_clear_month_stays(store, tmp_path):
    month(store, "2026-04", z=1.0)
    month(store, "2026-05", z=0.0, baseline=left(C.NDVI_MIN_MONTH_COVER - 0.05, ENOUGH, 0))
    month(store, "2026-06", z=0.0, baseline=0)
    field = V.plan(store).build(tmp_path)
    assert field.period == "2026-04"
    # The large file is fetched for that month and for no other.
    assert [k for k in store.fetched if "std_anomaly" in k] == [
        V.ANOMALY.key(TILE, "2026-04--P1M", "ndvi_std_anomaly")]


def test_no_clear_month_in_a_year_is_an_error(store, tmp_path):
    month(store, "2026-06", baseline=0)
    month(store, "2026-07", baseline=0)
    with pytest.raises(D.DEAfricaError, match="none of the last"):
        V.plan(store).build(tmp_path)


def test_one_clear_view_is_not_enough(store, tmp_path):
    month(store, "2026-11", z=0.5, views=left(0.8, C.NDVI_MIN_CLEAR_VIEWS, 1))
    values = drawn(V.plan(store).build(tmp_path))
    everything = D.TILE_PX**2 * 900 / C.NDVI_PIXEL_M**2
    assert values.size / everything == pytest.approx(0.8, abs=0.02)


def test_rivers_are_left_out(store, tmp_path):
    month(store, "2026-11", z=left(0.25, -2.0, 0.5))
    store.put(V.WATER, TILE, WATER, "frequency", left(0.25, C.NDVI_MAX_WATER_FREQUENCY, 0.49))
    values = drawn(V.plan(store).build(tmp_path))
    assert values == pytest.approx(0.5)


def test_ground_that_was_never_seen_clearly_is_not_taken_for_a_river(store, tmp_path):
    month(store, "2026-11", z=0.5)
    store.put(V.WATER, TILE, WATER, "frequency", np.nan)
    values = drawn(V.plan(store).build(tmp_path))
    assert values.size > 0


def test_a_wild_pixel_counts_as_the_end_of_the_legend(store, tmp_path):
    """Nine pixels make one. Eight at zero and one at -22 are -2/9, not -2.4."""
    z = np.zeros((D.TILE_PX, D.TILE_PX))
    z[::3, ::3] = -22.0
    month(store, "2026-11", z=z)
    values = drawn(V.plan(store).build(tmp_path))
    assert values.mean() == pytest.approx(-2 / 9, abs=0.01)
    assert values.min() >= -2


def test_a_change_of_their_rule_stops_the_layer(store, tmp_path):
    """The month is chosen by a rule read off their files. If they start to
    want 20 clear views in the baseline, the choice and the page are wrong."""
    month(store, "2026-11", z=0.5, baseline=left(0.5, 2 * ENOUGH, ENOUGH))
    store.put(V.ANOMALY, TILE, "2026-11--P1M", "ndvi_std_anomaly", left(0.5, 0.5, np.nan))
    with pytest.raises(D.DEAfricaError, match="no longer follows the rule"):
        V.plan(store).build(tmp_path)


def test_a_new_month_is_another_recipe(store):
    month(store, "2026-10")
    before = V.plan(store).recipe
    assert V.plan(store).recipe == before
    month(store, "2026-11")
    assert V.plan(store).recipe != before
