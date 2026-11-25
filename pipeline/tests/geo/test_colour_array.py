"""The tiler's colouring is colour_at, byte for byte. ROADMAP 3.6.

colour_at is the rule the legend is held to (test_palettes.py); the tiler
cannot afford a Python call per pixel, so it paints with colour_array. If the
two ever differed by one step in one channel, the tiles would carry colours
the legend never shows, and the tile check (ramp_colours) would either reject
a correct archive or, if it were built from the same mistake, pass a wrong
one. These tests compare both against an independent, dense sampling of the
one rule.
"""
import math
from fractions import Fraction

import numpy as np
import palettes as P
import pytest

SEED = 20261125
ULPS = 16  # how far either side of an exact rounding point to walk, in floats

PIDS = sorted(P.load()["palettes"])


def rounding_points(rgb_stops) -> list[float]:
    """Every t where some channel's a + (b - a) * u + 0.5 is exactly an
    integer in real arithmetic, and the ULPS floats either side of it. These
    are the ties, where float64 rounding decides the byte, and where two
    channels changing at nearly the same t can produce colours a sampled grid
    never sees."""
    n = len(rgb_stops) - 1
    out = []
    for s in range(n):
        a, b = rgb_stops[s], rgb_stops[s + 1]
        for c in range(3):
            d = b[c] - a[c]
            for k in range(min(a[c], b[c]), max(a[c], b[c])):
                u = (Fraction(k) + Fraction(1, 2) - a[c]) / d
                x = float((s + u) / n)
                below = above = x
                out.append(x)
                for _ in range(ULPS):
                    below, above = math.nextafter(below, -1.0), math.nextafter(above, 2.0)
                    out += [below, above]
    return out


def positions(rgb_stops) -> np.ndarray:
    """A 1e-6 grid, seeded random values, the stops and the floats either side
    of each, every rounding point, and positions outside [0, 1]."""
    n = len(rgb_stops) - 1
    grid = np.arange(1_000_001, dtype=np.float64) / 1_000_000
    rng = np.random.default_rng(SEED)
    at_stops = []
    for k in range(n + 1):
        x = k / n
        at_stops += [x, math.nextafter(x, -1.0), math.nextafter(x, 2.0)]
    outside = [-1.0, -1e-12, -0.0, 1.0 + 1e-12, 2.0, 1e300, -1e300]
    return np.concatenate([
        grid,
        rng.random(100_000),
        np.array(at_stops + outside + rounding_points(rgb_stops)),
    ])


@pytest.fixture(scope="module")
def sampled() -> dict:
    """For each palette: the positions, and colour_at evaluated at each one
    in plain Python. Built once: a few seconds, nearly all of it colour_at."""
    out = {}
    for pid in PIDS:
        s = P.stops(pid)
        t = positions(s)
        ref = np.array([P.colour_at(s, x) for x in t.tolist()], dtype=np.uint8)
        out[pid] = (s, t, ref)
    return out


@pytest.mark.parametrize("pid", PIDS)
def test_bit_identical_to_colour_at(sampled, pid):
    """Every position, ties and clamped ends included, gets exactly colour_at's
    bytes. A float32 intermediate, a fused multiply-add or a different
    rounding (np.round is half-to-even) would each show up here as a one-step
    difference at the ties."""
    s, t, ref = sampled[pid]
    got = P.colour_array(s, t)
    assert got.dtype == np.uint8
    wrong = np.flatnonzero((got != ref).any(axis=1))
    assert wrong.size == 0, (
        f"{pid}: {wrong.size} of {t.size} positions differ from colour_at (seed {SEED}); "
        f"first at t={t[wrong[0]]!r}: colour_array {tuple(got[wrong[0]])}, "
        f"colour_at {tuple(ref[wrong[0]])}"
    )


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_raises(bad):
    """colour_at would paint NaN as the first stop. No-data must be masked
    before colouring, so a NaN reaching here is a bug upstream, not a pixel."""
    s = P.stops("water")
    with pytest.raises(ValueError, match="NaN or infinite"):
        P.colour_array(s, bad)
    with pytest.raises(ValueError, match="1 position"):
        P.colour_array(s, np.array([[0.1, 0.2], [bad, 0.4]]))


def test_shape_is_preserved():
    """The tiler hands over a tile's (H, W) positions and writes back an
    (H, W, 3) image. A flattened or transposed result would scramble the tile
    while every colour on it still looked legitimate."""
    s = P.stops("water")
    t = np.linspace(0, 1, 256 * 200).reshape(256, 200)
    got = P.colour_array(s, t)
    assert got.shape == (256, 200, 3)
    assert tuple(got[0, 0]) == P.colour_at(s, 0.0)
    assert tuple(got[-1, -1]) == P.colour_at(s, 1.0)
    assert tuple(got[3, 7]) == P.colour_at(s, float(t[3, 7]))
    assert P.colour_array(s, 0.5).shape == (3,)
    assert P.colour_array(s, [0.5]).shape == (1, 3)
    assert P.colour_array(s, np.empty((0,))).shape == (0, 3)


@pytest.mark.parametrize("pid", PIDS)
def test_ramp_colours_is_exact(sampled, pid):
    """The tile check accepts an opaque pixel only if its colour is in
    ramp_colours. Missing a colour colour_at can produce would fail a correct
    archive; an extra one would let a wrong pixel through. So the set must be
    exactly what the dense sampling above produces: everything sampled is a
    member, and every member was produced at some sampled t."""
    s, _t, ref = sampled[pid]
    packed = np.unique(ref.astype(np.uint32) @ np.array([1 << 16, 1 << 8, 1], np.uint32))
    seen = {(int(v) >> 16, (int(v) >> 8) & 255, int(v) & 255) for v in packed}
    members = P.ramp_colours(s)
    assert seen - members == set(), (
        f"{pid}: colour_at produces colours ramp_colours lacks: {sorted(seen - members)[:5]}"
    )
    assert members - seen == set(), (
        f"{pid}: ramp_colours lists colours no sampled t produced: {sorted(members - seen)[:5]}"
    )
