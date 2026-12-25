"""A radar satellite of our own, for the tests: whatever they say it saw, on the real grid,
under the real names, on this disk. And their bucket's edges: files of a whole square, a
quarter of a second to make, or only the piece of one that a test looks at."""
import json
import math

import deafrica as D
import numpy as np
import rasterio
from flood import radar as R
from rasterio.transform import from_origin


def gamma(db: float, angle: float = 37) -> float:
    """What a file of theirs holds where the ground is so bright: gamma nought, in power."""
    return 10 ** (db / 10) / math.cos(math.radians(angle))


class FakeRadar(D.Store):
    """Its bucket."""

    def __init__(self, root):
        super().__init__(str(root))
        self.root, self.records, self.opened = root, 0, []

    def etags(self, prefix):
        return {str(p.relative_to(self.root)): f'"{p.stat().st_size}-{p.stat().st_mtime_ns}"'
                for p in self.root.rglob("*") if p.is_file()
                and str(p.relative_to(self.root)).startswith(prefix)}

    def fetch(self, key, to):
        return self.root / key

    def put(self, when, power, *, box, rising=True, track=60, angle=37.0, mask=1,
            square="N08W014", scene="AA", shift=0.0, **how):
        """`power`, `mask` and `angle`: one number for the whole box, or an array of it."""
        day, name = when[:10], f"s1_rtc_{scene}_{square}_{when[:10].replace('-', '_')}"
        folder = self.root / R.PRODUCT / square / day.replace("-", "/") / scene
        folder.mkdir(parents=True, exist_ok=True)
        for band, values, dtype in (("VV", power, "float32"), ("MASK", mask, "uint8"),
                                    ("ANGLE", angle, "uint8")):
            array = np.broadcast_to(np.asarray(values, dtype), box.shape)
            with rasterio.open(folder / f"{name}_{band}.tif", "w", driver="GTiff", count=1,
                               width=box.shape[1], height=box.shape[0], dtype=dtype,
                               crs="EPSG:4326", transform=from_origin(
                                   box.west + shift, box.north, R.STEP, R.STEP), **how) as dst:
                dst.write(array, 1)
        properties = {"datetime": f"{when}:12.5Z",
                      "sat:orbit_state": "ascending" if rising else "descending"}
        if track:
            properties["sat:relative_orbit"] = track
        (folder / f"{name}_metadata.json").write_text(json.dumps({"properties": properties}))
        return f"{R.PRODUCT}/{square}/{day.replace('-', '/')}/{scene}/{name}"


def without_the_web(store: FakeRadar, monkeypatch) -> FakeRadar:
    """From now on what radar.py reads of the bucket it reads of the disk."""
    def get(url):
        store.records += 1
        return open(url, "rb").read()

    def address(store, key):
        store.opened.append(key)
        return f"{store.base}/{key}"

    monkeypatch.setattr(R.web, "get", get)
    monkeypatch.setattr(R, "address", address)
    return store
