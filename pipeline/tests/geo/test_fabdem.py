"""Reading the ground: which tiles, from which archive, and put where.

The real tiles are 3,600 pixels a side. Here a degree is 36, and everything
else is the same, so that a country's worth of them is made in no time.
"""
import zipfile

import numpy as np
import pytest
import rasterio
from terrain import fabdem

N = 36


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(fabdem, "PER_DEGREE", N)


def ground(row, column):
    """Metres at a pixel of the world: another number for every one nearby."""
    return (row % 997) + (column % 991) / 1000


def tile_file(path, south, west, *, shift=0, change=None):
    row, column = (89 - south) * N, (west + 180) * N
    r, c = np.mgrid[row:row + N, column:column + N]
    values = ground(r, c).astype(np.float32)
    if change:
        change(values)
    transform = fabdem.Window(column + shift, row, N, N).transform
    with rasterio.open(path, "w", driver="GTiff", width=N, height=N, count=1, dtype="float32",
                       crs="EPSG:4326", transform=transform, nodata=-9999.0) as dst:
        dst.write(values, 1)


@pytest.fixture
def bristol(small, tmp_path, monkeypatch):
    """The archives, as files here. Returns a function that adds one."""
    shelf = tmp_path / "bristol"
    shelf.mkdir()
    asked = []

    def add(name, tiles, **how):
        with zipfile.ZipFile(shelf / name, "w") as z:
            for south, west in tiles:
                loose = tmp_path / "loose.tif"
                tile_file(loose, south, west, **how)
                z.write(loose, fabdem.member(south, west))

    def remote(url):
        asked.append(url)
        return open(shelf / url.rsplit("/", 1)[1], "rb", buffering=0)

    monkeypatch.setattr(fabdem.web, "Remote", remote)
    add.asked = asked
    return add


def test_the_names_are_bristols():
    assert fabdem.member(8, -14) == "N08W014_FABDEM_V1-2.tif"
    assert fabdem.archive(8, -14) == "N00W020-N10W010_FABDEM_V1-2.zip"
    assert fabdem.archive(10, -13) == "N10W020-N20W010_FABDEM_V1-2.zip"
    # A tile is named for its lower left corner, also south and east.
    assert fabdem.member(-1, 5) == "S01E005_FABDEM_V1-2.tif"
    assert fabdem.archive(-1, 5) == "S10E000-N00E010_FABDEM_V1-2.zip"


def test_the_first_row_of_a_tile_is_on_its_northern_edge():
    n = fabdem.PER_DEGREE
    top = fabdem.Window((-14 + 180) * n, (90 - 9) * n, n, n)
    assert top.tiles() == [(8, -14)]
    assert top.transform.f == pytest.approx(9 + 0.5 / n)
    assert top.transform.c == pytest.approx(-14 - 0.5 / n)
    one_up = fabdem.Window(top.column, top.row - 1, n, n)
    assert one_up.tiles() == [(9, -14), (8, -14)]
    one_left = fabdem.Window(top.column - 1, top.row, n, n)
    assert one_left.tiles() == [(8, -15), (8, -14)]


def test_a_window_holds_the_box_and_the_margin():
    window = fabdem.Window.around((-13.5, 6.8, -10.1, 10.1), 0.15)
    west, north = window.transform * (0, 0)
    east, south = window.transform * (window.width, window.height)
    step = 1 / fabdem.PER_DEGREE
    assert west == pytest.approx(-13.65, abs=step)
    assert north == pytest.approx(10.25, abs=step)
    assert east == pytest.approx(-9.95, abs=step)
    assert south == pytest.approx(6.65, abs=step)
    assert len(window.tiles()) == 5 * 5


def test_every_pixel_lands_where_it_belongs(bristol, tmp_path):
    bristol("N00W020-N10W010_FABDEM_V1-2.zip", [(9, -12), (9, -11)])
    bristol("N10W020-N20W010_FABDEM_V1-2.zip", [(10, -12), (10, -11)])
    window = fabdem.Window.around((-11.4, 9.6, -10.7, 10.4), 0.1)
    got = fabdem.heights(window, tmp_path / "tiles")
    r, c = np.mgrid[window.row:window.row + window.height,
                    window.column:window.column + window.width]
    np.testing.assert_allclose(got, ground(r, c), rtol=1e-6)


def test_a_tile_that_is_not_there_is_the_sea_and_so_is_a_pixel_without_a_height(
        bristol, tmp_path):
    def hole(values):
        values[3, 4] = -9999
        values[5, 6] = np.nan

    bristol("N00W020-N10W010_FABDEM_V1-2.zip", [(8, -13)], change=hole)
    window = fabdem.Window((-14 + 180) * N, (90 - 9) * N, 2 * N, N)
    got = fabdem.heights(window, tmp_path / "tiles")
    assert (got[:, :N] == 0).all()
    land = got[:, N:]
    assert land[3, 4] == land[5, 6] == 0
    assert (np.delete(land.ravel(), [3 * N + 4, 5 * N + 6]) > 0).all()


def test_a_tile_that_was_fetched_is_not_fetched_again(bristol, tmp_path):
    bristol("N00W020-N10W010_FABDEM_V1-2.zip", [(8, -13)])
    window = fabdem.Window((-13 + 180) * N, (90 - 9) * N, N, N)
    first = fabdem.heights(window, tmp_path / "tiles")
    asked = len(bristol.asked)
    np.testing.assert_array_equal(fabdem.heights(window, tmp_path / "tiles"), first)
    assert len(bristol.asked) == asked == 1
    assert not list((tmp_path / "tiles").glob("*.part"))


def test_a_tile_that_lies_elsewhere_is_refused(bristol, tmp_path):
    bristol("N00W020-N10W010_FABDEM_V1-2.zip", [(8, -13)], shift=1)
    window = fabdem.Window((-13 + 180) * N, (90 - 9) * N, N, N)
    with pytest.raises(fabdem.FabdemError, match="not where its name says"):
        fabdem.heights(window, tmp_path / "tiles")


def test_an_archive_of_something_else_is_not_taken_for_the_sea(bristol, tmp_path):
    bristol("N00W020-N10W010_FABDEM_V1-2.zip", [])
    window = fabdem.Window((-13 + 180) * N, (90 - 9) * N, N, N)
    with pytest.raises(fabdem.FabdemError, match="holds no tiles"):
        fabdem.heights(window, tmp_path / "tiles")
