"""The colour ramps, read from data/palettes.json — the copy the legend uses.

apps/web draws each layer's legend as a CSS linear-gradient over these stops,
spread evenly across the layer's manifest `domain`. A raster layer reaches the
map as pre-coloured tiles, so the pipeline has to paint every pixel with
exactly the colour the legend shows for its value. This module is that
function, and nothing else in the pipeline may colour a pixel.

Stdlib only, so it is importable from publish.py and the light CI job.
colour_array needs numpy and imports it when called; only the tiler, which
has numpy anyway, calls it.
"""
import json
import math
import re
import struct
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


def colour_array(rgb_stops: list[tuple[int, int, int]], t):
    """colour_at over an array of positions: shape (...) in, uint8 (..., 3)
    out. ROADMAP 3.6.

    A country render colours hundreds of millions of pixels, and a Python
    call for each would dominate the run. This is the same rule, operation
    for operation in float64 — clamp, segment, fraction, a + (b - a) * u +
    0.5, floor — so every pixel is byte for byte what colour_at gives, ties
    at .5 included. It is not a second colouring rule but a vectorised copy
    of the one rule; geo/test_colour_array.py holds it to that.

    A non-finite position is refused. colour_at would quietly paint NaN as
    the first stop; the caller must mask no-data before it gets here, because
    a pixel with no value must never be given a colour.
    """
    import numpy as np  # here, not at the top: publish.py and the light job have no numpy

    S = np.asarray(rgb_stops, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    if not np.isfinite(t).all():
        bad = int(np.count_nonzero(~np.isfinite(t)))
        raise ValueError(
            f"{bad} position(s) are NaN or infinite. Mask no-data before colouring: "
            f"a pixel with no value must never be painted."
        )
    t = np.clip(t, 0.0, 1.0)
    n = len(S) - 1
    s = np.minimum(np.floor(t * n), n - 1).astype(np.intp)
    u = t * n - s
    a, b = S[s], S[s + 1]
    return np.floor(a + (b - a) * u[..., None] + 0.5).astype(np.uint8)


def _bits(x: float) -> int:
    """A non-negative double as an integer that orders the same way, so a
    bisection can step through every representable float in a range."""
    return struct.unpack("<q", struct.pack("<d", x))[0]


def _from_bits(i: int) -> float:
    return struct.unpack("<d", struct.pack("<q", i))[0]


def _first_float(pred, lo: float, hi: float) -> float:
    """The smallest float x in [lo, hi] with pred(x), for a pred that is
    False then True across the range and True at hi."""
    a, b = _bits(lo), _bits(hi)
    while a < b:
        m = (a + b) // 2
        if pred(_from_bits(m)):
            b = m
        else:
            a = m + 1
    return _from_bits(a)


def ramp_colours(rgb_stops: list[tuple[int, int, int]]) -> frozenset[tuple[int, int, int]]:
    """Every colour colour_at can return for this ramp, and nothing else.
    ROADMAP 3.6.

    The tile check uses this to prove that every opaque pixel is a colour the
    legend can show. It is exact for colour_at as evaluated in IEEE doubles,
    not for the ideal real-valued ramp, and the difference matters. Where two
    channels cross a rounding point at the same t in exact arithmetic, the
    doubles move them a few floats apart, so colour_at paints a combination
    the real-valued ramp never has, for an interval far narrower than any
    sampling grid (water at t = 1/16 is one; test_palettes.py pins it).
    Missing such a colour would make a correct tile fail the check.

    Within a segment each channel is a monotone step function of t: every
    operation colour_at applies (multiply, subtract, add, floor) is monotone
    under IEEE rounding. So the colour is constant between the points where
    some channel first takes a new value, and those points are found exactly
    by bisecting over the representable floats. The set is colour_at at the
    start of each segment and at each of those points.
    """
    n = len(rgb_stops) - 1

    def segment(t: float) -> int:
        return min(math.floor(t * n), n - 1)

    starts = [0.0] + [
        _first_float(lambda t, k=k: segment(t) >= k, 0.0, 1.0) for k in range(1, n)
    ]
    ends = [math.nextafter(x, 0.0) for x in starts[1:]] + [1.0]

    points = set(starts)
    for lo, hi in zip(starts, ends, strict=True):
        first, last = colour_at(rgb_stops, lo), colour_at(rgb_stops, hi)
        for c in range(3):
            step = 1 if last[c] >= first[c] else -1
            for v in range(first[c] + step, last[c] + step, step):
                def reached(t, c=c, v=v, step=step):
                    return (colour_at(rgb_stops, t)[c] - v) * step >= 0

                points.add(_first_float(reached, lo, hi))
    return frozenset(colour_at(rgb_stops, t) for t in points)


def render_contract(pid: str, domain, doc: dict | None = None) -> dict:
    """What a layer's legend promises about its tiles' colours: the stops,
    the domain they are spread across, and how they are interpolated.
    ROADMAP 3.6.

    This is the one definition of that promise. The tiler embeds it in every
    raster PMTiles it writes, and publish.py compares the embedded copy with
    this function applied to the manifest's palette and domain — the values
    Legend.tsx draws from. Tiles rendered under any other contract are
    refused before upload, so the legend cannot describe a map that is not
    on screen.

    The stops are the hex strings verbatim, not parsed triples: they are what
    the browser reads, and a change to any of them must change the contract.
    """
    doc = doc or load()
    stops(pid, doc)  # an unknown palette is an error here too, never a fallback
    if (
        not isinstance(domain, list | tuple)
        or len(domain) != 2
        or not all(
            isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)
            for v in domain
        )
    ):
        raise PaletteError(f"domain {domain!r} is not two finite numbers")
    position(domain[0], domain)  # refuses a domain with no width
    return {
        "palette": pid,
        "stops": list(doc["palettes"][pid]),
        "domain": [domain[0], domain[1]],
        "interpolation": IMPLEMENTS,
    }
