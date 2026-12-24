"""The low ground layer, from the ground to the file that the tiles are drawn
from. How the water is routed is tested in test_hand_kernels.py."""
import json
import re
from pathlib import Path

import config as C
import fields
import numpy as np
import publish
import pytest
import rasterio
from terrain import fabdem, hand

PAGE = Path(__file__).resolve().parents[3] / "docs" / "methods" / "terrain-susceptibility.md"


@pytest.fixture
def ground(monkeypatch):
    """The country at 36 pixels to a degree: a plain that falls to the west by
    2 m a pixel, cut every twelve rows by a valley 40 m deep, and a sea."""
    monkeypatch.setattr(fabdem, "PER_DEGREE", 36)
    monkeypatch.setattr(C, "HAND_ACCUMULATION_THRESHOLD", 40)
    monkeypatch.setattr(C, "HAND_SENSITIVITY", (20, 200))

    def heights(window, work):
        r, c = np.mgrid[:window.height, :window.width]
        h = 1.03 + 2.0 * c + 40 * np.abs((r % 12) - 6) / 6
        h[:, :4] = 0
        return h.astype(np.float32)

    monkeypatch.setattr(fabdem, "heights", heights)
    return heights


def test_the_file_holds_low_ground_in_the_country_and_nothing_else(ground, tmp_path):
    field = hand.build(tmp_path)
    window = fabdem.Window.around(C.BBOX, hand.MARGIN)
    with rasterio.open(field.path) as src:
        assert src.crs.to_epsg() == 4326
        assert src.transform.almost_equals(window.transform, 1e-9)
        assert src.shape == window.shape
        assert src.nodata == fields.NODATA
        assert src.descriptions == (hand.BAND,)
        got = src.read(1)
    shown = got != fields.NODATA
    above = hand.Drainage(ground(window, tmp_path)).above()
    inside = hand.country(window)
    np.testing.assert_array_equal(shown, inside & (above <= C.HAND_MAX_M))
    assert 0 < shown.sum() < inside.sum()
    np.testing.assert_allclose(got[shown], above[shown], atol=C.HAND_STEP_M / 2 + 1e-5)
    np.testing.assert_array_equal(got[shown] % C.HAND_STEP_M, 0)


def test_what_a_reader_is_told_about_it(ground, tmp_path):
    field = hand.build(tmp_path)
    schema = json.loads((C.DATA / "manifest.schema.json").read_text())
    [pattern] = re.findall(r'"period": \{[^}]*?"pattern": "([^"]+)"', json.dumps(schema))
    assert re.fullmatch(json.loads(f'"{pattern}"'), field.period)
    # The two things that FABDEM's licence asks for.
    assert "CC BY-NC-SA 4.0" in field.credit
    assert "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018" in field.credit


def test_a_country_that_drains_nowhere_is_refused(ground, tmp_path, monkeypatch):
    # No stream is this large, so what does not run to the sea has no answer.
    monkeypatch.setattr(C, "HAND_ACCUMULATION_THRESHOLD", 10**9)
    monkeypatch.setattr(fabdem, "heights",
                        lambda window, work: np.full(window.shape, 5, np.float32))
    with pytest.raises(ValueError, match="no height above drainage"):
        hand.build(tmp_path)


def test_a_legend_that_starts_above_zero_is_refused(ground, tmp_path, monkeypatch):
    manifest = publish.load()
    [entry] = [x for x in manifest["layers"] if x["id"] == hand.LAYER]
    entry["domain"] = [1, 25]
    monkeypatch.setattr(publish, "load", lambda: manifest)
    with pytest.raises(ValueError, match="nothing is below its stream"):
        hand.build(tmp_path)


def test_a_legend_that_does_not_end_at_the_limit_is_refused(ground, tmp_path, monkeypatch):
    """The methods page gives config's number, and the words beside the legend
    are held to it by test_thresholds.py. A legend that went further would
    leave both behind."""
    monkeypatch.setattr(C, "HAND_MAX_M", 30)
    with pytest.raises(ValueError, match="ends at 25 m, and config.HAND_MAX_M.* is 30"):
        hand.build(tmp_path)


@pytest.mark.parametrize("name, value", [
    ("HAND_ACCUMULATION_THRESHOLD", 999), ("HAND_BRIDGE_CELLS", 3), ("HAND_STEP_M", 1.0),
    ("HAND_MAX_M", 30), ("HAND_ALGORITHM_VERSION", 99), ("OVERVIEW_MIN_VALID_FRACTION", 0.9),
])
def test_a_setting_that_changes_the_map_changes_the_recipe(name, value, monkeypatch):
    before = hand.plan().recipe
    monkeypatch.setattr(C, name, value)
    assert hand.plan().recipe != before


def test_the_country_is_cut_to_the_outline_that_is_in_the_recipe(ground, only_the_west):
    window = fabdem.Window.around(C.BBOX, hand.MARGIN)
    before = hand.country(window).sum(), hand.plan().recipe
    only_the_west()
    after = hand.country(window).sum(), hand.plan().recipe
    assert 0 < after[0] < before[0]
    assert after[1] != before[1]


def test_the_table_on_the_methods_page_is_the_one_that_is_printed(ground, tmp_path, monkeypatch):
    """Not the numbers, which take the whole country: the columns, and one row
    for each size of stream."""
    printed = hand.sensitivity(tmp_path).splitlines()
    page = PAGE.read_text().splitlines()
    start = page.index(printed[0])
    monkeypatch.undo()
    rows = [line.split("|")[1].strip(" *") for line in page[start + 2:start + 7]]
    sizes = sorted({*C.HAND_SENSITIVITY, C.HAND_ACCUMULATION_THRESHOLD})
    assert rows == [f"{n:,} cells" for n in sizes]
    assert len(printed) == 2 + 3
