"""The colour ramps, read from data/palettes.json — the copy the legend uses.

apps/web draws each layer's legend as a CSS linear-gradient over these stops,
spread evenly across the layer's manifest `domain`. A raster layer reaches the
map as pre-coloured tiles, so the pipeline has to paint every pixel with
exactly the colour the legend shows for its value. This module is that
function, and nothing else in the pipeline may colour a pixel.

Stdlib only, so it is importable from publish.py and the light CI job.
"""
import json
import math
import re
from pathlib import Path

PALETTES_JSON = Path(__file__).resolve().parents[1] / "data" / "palettes.json"

#: The only interpolation implemented here: what browsers do for a CSS
#: linear-gradient whose stops are legacy hex colours with no positions —
#: stops evenly spaced, each channel interpolated linearly in gamma-encoded
#: 0-255 sRGB. Opaque stops make premultiplied interpolation moot.
IMPLEMENTS = "srgb"

_HEX = re.compile(r"^#[0-9a-f]{6}$")


class PaletteError(ValueError):
    pass


def load(path: Path = PALETTES_JSON) -> dict:
    """The palettes file, refused if it asks for anything this module does
    not implement exactly."""
    doc = json.loads(path.read_text())
    if doc.get("interpolation") != IMPLEMENTS:
        raise PaletteError(
            f"data/palettes.json asks for {doc.get('interpolation')!r} interpolation; "
            f"pipeline/palettes.py implements only {IMPLEMENTS!r}. Tiles painted any "
            f"other way would not match the legend."
        )
    for pid, stops in doc["palettes"].items():
        if len(stops) < 2:
            raise PaletteError(f"palette {pid!r} needs at least two stops")
        bad = [s for s in stops if not _HEX.match(s)]
        if bad:
            raise PaletteError(
                f"palette {pid!r} has stops {bad} that are not lower-case #rrggbb. "
                f"Any other syntax can change how a browser interpolates the legend."
            )
    unknown = set(doc.get("sequential", [])) - set(doc["palettes"])
    if unknown:
        raise PaletteError(f"sequential names unknown palettes {sorted(unknown)}")
    return doc


def stops(pid: str, doc: dict | None = None) -> list[tuple[int, int, int]]:
    """A palette's stops as RGB triples. An unknown id is an error: the web
    app quietly falls back to `water`, and a pipeline that did the same would
    paint tiles in colours no legend describes."""
    doc = doc or load()
    if pid not in doc["palettes"]:
        raise PaletteError(f"unknown palette {pid!r}; known: {sorted(doc['palettes'])}")
    return [tuple(int(h[i : i + 2], 16) for i in (1, 3, 5)) for h in doc["palettes"][pid]]


def position(value: float, domain: tuple[float, float]) -> float:
    """Where `value` sits along the legend, 0 at the domain's first number and
    1 at its last, clamped — the legend shows nothing beyond its ends."""
    lo, hi = domain
    if hi == lo:
        raise PaletteError(f"domain {domain!r} has no width")
    return min(1.0, max(0.0, (value - lo) / (hi - lo)))


def colour_at(rgb_stops: list[tuple[int, int, int]], t: float) -> tuple[int, int, int]:
    """The gradient's colour at position t in [0, 1], rounded half up.

    With n + 1 stops, stop k sits at k / n. Between two stops each channel is
    linear in its 0-255 value.
    """
    t = min(1.0, max(0.0, t))
    n = len(rgb_stops) - 1
    s = min(math.floor(t * n), n - 1)
    u = t * n - s
    a, b = rgb_stops[s], rgb_stops[s + 1]
    return tuple(math.floor(a[c] + (b[c] - a[c]) * u + 0.5) for c in range(3))
