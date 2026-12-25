"""What covers the ground, from the files of a map that has a number for every 10 m."""
import config as C
import deafrica as D
import landcover
import numpy as np
import pytest
import rasterio
from flood import radar
from rasterio.transform import from_origin

#: Across the line between two of the files, 12 W, and a tenth of a degree each way.
BOX = radar.Box.of("here", -12.05, 8.45, -11.95, 8.55)
FINE = 3 / 36000


class Bucket:
    """The files that a box needs, less all of them that is far from it."""

    base = "the bucket"

    def __init__(self, root, values):
        self.root, self.asked = root, []
        self.held = {key: f"mark of {key}" for key in landcover.files()}
        for key, west in ((landcover.files()[0], -12.1), (landcover.files()[1], -12.0)):
            with rasterio.open(root / key.rsplit("/", 1)[1], "w", driver="GTiff", width=1200,
                               height=2400, count=1, dtype="uint8", crs="EPSG:4326", nodata=0,
                               transform=from_origin(west, 8.6, FINE, FINE)) as dst:
                x = west + (np.arange(1200) + 0.5) * FINE
                y = 8.6 - (np.arange(2400) + 0.5) * FINE
                dst.write(values(*np.meshgrid(x, y)).astype(np.uint8), 1)

    def etags(self, prefix):
        return {key: mark for key, mark in self.held.items() if key.startswith(prefix)}

    def fetch(self, key, to):
        self.asked.append(key)
        return self.root / key.rsplit("/", 1)[1]


def ground(lng, lat):
    """Trees, a town in the south, and a bare strip across the line between the files."""
    kinds = np.where(lat < 8.48, landcover.BUILT_UP, landcover.TREES)
    return np.where((abs(lng + 12) < 0.01) & (lat > 8.5), landcover.BARE, kinds)


def test_the_country_is_in_four_files():
    assert [key.rsplit("_", 2)[1] for key in landcover.files()] == [
        "N06W015", "N06W012", "N09W015", "N09W012"]
    assert all(key.startswith("v200/2021/map/ESA_WorldCover_10m_2021_v200_")
               for key in landcover.files())
    assert [key.rsplit("_", 2)[1] for key in landcover.files(BOX.bounds)] == ["N06W015", "N06W012"]


@pytest.mark.parametrize("kinds", [
    (landcover.BUILT_UP,), (landcover.BARE,), (landcover.BUILT_UP, landcover.BARE),
    (landcover.MANGROVES,)])
def test_a_pixel_of_the_radar_has_the_ground_at_its_middle(tmp_path, kinds):
    """On both sides of the line between two files."""
    bucket = Bucket(tmp_path, ground)
    rows, columns = BOX.shape
    lng = BOX.west + (np.arange(columns) + 0.5) * radar.STEP
    lat = BOX.north - (np.arange(rows) + 0.5) * radar.STEP
    want = np.isin(ground(*np.meshgrid(lng, lat)), kinds)
    got = landcover.WorldCover(bucket).has(kinds, BOX, tmp_path)
    assert (got == want).all() and got.any() == (kinds != (landcover.MANGROVES,))
    assert bucket.asked == landcover.files(BOX.bounds)


def test_another_edition_of_a_file_is_another_map(tmp_path):
    bucket = Bucket(tmp_path, ground)
    before = landcover.WorldCover(bucket).fingerprint()
    assert landcover.WorldCover(bucket).fingerprint() == before
    bucket.held[landcover.files()[2]] = "another mark"
    assert landcover.WorldCover(bucket).fingerprint() != before
    del bucket.held[landcover.files()[2]]
    with pytest.raises(D.DEAfricaError, match="does not have .*N09W015"):
        landcover.WorldCover(bucket).fingerprint()


def test_the_files_are_those_of_the_countrys_box():
    west, south, east, north = C.BBOX
    corners = {(int(k[-11:-8]) * -1, int(k[-14:-12])) for k in landcover.files()}
    assert min(x for x, _ in corners) <= west and max(x for x, _ in corners) + 3 >= east
    assert min(y for _, y in corners) <= south and max(y for _, y in corners) + 3 >= north
