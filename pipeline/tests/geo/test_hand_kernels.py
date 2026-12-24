"""Height above the nearest drainage, on landscapes small enough to check.

Two kinds of test. Landscapes whose answer is known without any program: a
valley, a valley with a dam, a hollow, a lake. And rough ones, where the
compiled loops have to agree with the same rules written out a second time,
slowly and plainly, below.
"""
import heapq

import numpy as np
import pytest
from terrain import kernels as K


def drainage(heights, *, cutoff, reach=15):
    heights = np.asarray(heights, dtype=np.float32)
    sea = K.sea_of(heights)
    direction, order = K.route(heights, sea)
    columns = heights.shape[1]
    through = K.gather(direction, order, columns)
    stream = K.bed(heights, direction, order, through, columns, cutoff, reach)
    is_stream = np.isfinite(stream).reshape(heights.shape)
    height = K.above(heights, direction, order, stream, columns)
    return {"sea": sea, "direction": direction.reshape(heights.shape), "order": order,
            "through": through.reshape(heights.shape), "stream": is_stream, "above": height}


def valley(rows=60, columns=41, fall=0.05, side=1.0, mouth=0.5):
    """A straight valley that falls to the south, into the sea."""
    r, c = np.mgrid[:rows, :columns]
    h = mouth + fall * (rows - 1 - r) + side * np.abs(c - columns // 2)
    h[-1] = 0
    return h


# --- landscapes whose answer is known ---------------------------------------

def test_the_side_of_a_valley_is_as_high_as_it_is_above_the_stream():
    h = valley()
    got = drainage(h, cutoff=100)
    middle = 20
    assert got["stream"][10:-1, middle].all()
    assert got["stream"][:, :middle].sum() == got["stream"][:, middle + 1:].sum() == 0
    # Ten cells to the side is ten metres up. Water runs down the side and a
    # little downstream, so it meets the stream a few centimetres lower.
    assert got["above"][30, middle + 10] == pytest.approx(10, abs=0.6)
    assert got["above"][30, middle] == 0


def test_every_cell_drains_and_nothing_goes_round_in_a_circle():
    h = np.random.default_rng(1).random((80, 90)) * 5 + 1
    got = drainage(h, cutoff=50)
    assert (got["direction"] != K.UNSEEN).all()
    assert len(set(got["order"].tolist())) == h.size
    place = np.empty(h.size, dtype=int)
    place[got["order"]] = np.arange(h.size)
    for i, k in enumerate(got["direction"].ravel()):
        if k >= 0:
            assert place[i + K.DOWN[k] * 90 + K.ACROSS[k]] < place[i]
    out = got["through"][got["direction"] == K.OUT].sum()
    assert out == h.size


def test_a_steep_stream_starts_where_it_starts():
    """Three metres down for each cell, as in the hills above Freetown."""
    got = drainage(valley(rows=80, fall=3.0, side=5.0), cutoff=60)
    assert got["stream"][:, 20].sum() > 70
    assert np.abs(got["above"][got["stream"]]).max() < 0.01


def test_a_bridge_does_not_raise_the_valley_behind_it():
    h = valley(rows=120, fall=0.2)
    level = drainage(h, cutoff=100)["above"]
    dam = h.copy()
    dam[60] = np.maximum(dam[60], h[60, 20] + 6)  # one cell long, six metres up
    got = drainage(dam, cutoff=100)
    behind = got["above"][40:59, 5:36]
    assert np.abs(behind - level[40:59, 5:36]).max() < 0.3
    assert got["stream"][61:-1, 20].all() and got["stream"][20:60, 20].all()


def test_a_dam_as_long_as_a_hill_is_a_hill():
    h = valley(rows=160, fall=0.2)
    h[60:100] = np.maximum(h[60:100], h[60, 20] + 9)  # forty cells along the stream
    got = drainage(h, cutoff=100, reach=15)
    # What is behind it has to get over it, and is measured from there: the
    # floor of the valley is lower, and hand.py makes nought of that.
    assert got["above"][55, 20] < -5
    assert got["above"][55, 25] < 0


def test_a_hole_in_the_stream_does_not_lower_it():
    h = valley(rows=120)
    level = drainage(h, cutoff=100)["above"]
    pit = h.copy()
    pit[60, 20] -= 30
    got = drainage(pit, cutoff=100)["above"]
    ring = np.ones_like(h, bool)
    ring[58:63, 18:23] = False
    ring[-1] = False
    # Just below the hole the stream may come out lower by what it falls in the
    # length of the window: some 17 cells of five centimetres.
    assert np.abs(got - level)[ring].max() < 0.9


def test_ground_that_drains_straight_to_the_sea_is_measured_from_the_sea():
    r, _ = np.mgrid[:30, :30]
    h = (29 - r) * 0.8
    got = drainage(h, cutoff=10_000)
    assert not got["stream"].any()
    # The three other sides are the edge of the window, where water leaves
    # without having come to anything.
    assert got["above"][25, 15] == pytest.approx(3.2)


def test_a_lake_at_sea_level_is_not_the_sea():
    h = np.full((40, 40), 5.0)
    h[-3:] = 0
    h[10:15, 10:15] = 0
    sea = K.sea_of(h.astype(np.float32))
    assert sea[-3:].all()
    assert sea.sum() == 3 * 40


def test_what_leaves_the_window_before_a_stream_has_no_height():
    r, c = np.mgrid[:20, :20]
    got = drainage(10 + r + c, cutoff=10_000)
    assert np.isnan(got["above"]).all()


# --- the same rules, written a second time ------------------------------------

STEPS = [(-1, 0), (0, -1), (0, 1), (1, 0), (-1, -1), (-1, 1), (1, -1), (1, 1)]


def slowly(h, cutoff, reach):
    """The rules of kernels.py as a person would write them down."""
    h = np.asarray(h, dtype=np.float32)
    rows, columns = h.shape
    cells = [(r, c) for r in range(rows) for c in range(columns)]

    def near(cell):
        for k, (dr, dc) in enumerate(STEPS):
            r, c = cell[0] + dr, cell[1] + dc
            if 0 <= r < rows and 0 <= c < columns:
                yield k, (r, c)

    def on_edge(cell):
        return cell[0] in (0, rows - 1) or cell[1] in (0, columns - 1)

    sea, grow = set(), [x for x in cells if on_edge(x) and h[x] <= 0]
    while grow:
        cell = grow.pop()
        if cell not in sea:
            sea.add(cell)
            grow += [n for k, n in near(cell) if k < 4 and h[n] == 0]

    turn, waiting, listed, reached, drains = 0, [], set(sea), set(sea), {}
    order = []
    key = {x: int((float(h[x]) + 1000) * 1e4) for x in cells}
    for cell in cells:
        if cell not in sea and (on_edge(cell) or any(n in sea for _, n in near(cell))):
            heapq.heappush(waiting, (key[cell], turn, cell))
            listed.add(cell)
            turn += 1
    while waiting:
        _, _, cell = heapq.heappop(waiting)
        best, to = -np.inf, None
        for k, n in near(cell):
            if n in reached:
                fall = float(h[cell]) - float(h[n])
                fall = fall * (1 if k < 4 else 0.70710678) if fall >= 0 else fall
                if fall > best:
                    best, to = fall, n
            elif n not in listed:
                heapq.heappush(waiting, (key[n], turn, n))
                listed.add(n)
                turn += 1
        drains[cell] = None if on_edge(cell) and best <= 0 else to
        order.append(cell)
        reached.add(cell)

    through = dict.fromkeys(order, 1)
    for cell in reversed(order):
        if drains[cell] is not None and drains[cell] not in sea:
            through[drains[cell]] += through[cell]
    streams = [x for x in order if through[x] >= cutoff]
    known = set(streams)
    down = {x: drains[x] if drains[x] in known else None for x in streams}
    main: dict = {}
    for x in streams:
        d = down[x]
        if d is not None and (d not in main or through[main[d]] < through[x]):
            main[d] = x

    def along(cell, step):
        for _ in range(reach + 1):
            if cell is None:
                return
            yield cell
            cell = step.get(cell)

    cut = {x: min(float(h[y]) for y in along(x, main)) for x in streams}
    level = {x: max(cut[y] for y in along(x, down)) for x in streams}
    for x in streams:  # each after the one below it
        if down[x] is not None:
            level[x] = max(level[x], level[down[x]])

    above = np.full(h.shape, np.nan)
    base: dict = {}
    for x in order:
        if x in level:
            base[x] = level[x]
        elif drains[x] in sea:
            base[x] = 0.0
        else:
            base[x] = base.get(drains[x], np.nan)
        above[x] = float(h[x]) - base[x]
    return above, sea, drains


def rough(seed: int, shape=(48, 53)):
    """Hills at several sizes, with bridges, pits, a coast and level ground."""
    rng = np.random.default_rng(seed)
    r, c = np.mgrid[:shape[0], :shape[1]]
    h = 0.25 * (shape[0] - r) + 0.0
    for size in (16, 8, 4, 2):
        a = rng.normal(size=(shape[0] // size + 2, shape[1] // size + 2)) * size / 4
        h = h + a[r // size, c // size]
    h[rng.random(shape) < 0.01] += 8
    h[rng.random(shape) < 0.01] -= 8
    if seed % 2:
        h = np.round(h)  # many ties, and level fields
    h[h < 1] = 0
    h[-4:] = 0
    return h


@pytest.mark.parametrize("seed", range(8))
def test_the_compiled_loops_follow_the_rules(seed):
    h = rough(seed)
    for cutoff, reach in ((20, 3), (60, 6)):
        want, sea, drains = slowly(h, cutoff, reach)
        got = drainage(h, cutoff=cutoff, reach=reach)
        assert {tuple(x) for x in np.argwhere(got["sea"])} == sea
        for cell, to in drains.items():
            k = got["direction"][cell]
            assert (None if k < 0 else (cell[0] + K.DOWN[k], cell[1] + K.ACROSS[k])) == to
        land = ~got["sea"]
        np.testing.assert_allclose(got["above"][land], want[land], atol=2e-3)
