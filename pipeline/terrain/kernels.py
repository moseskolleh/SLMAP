"""The loops of hand.py, compiled by numba. A country is 150 million cells, and
each of them has to be visited in an order that depends on the last.

Cells are numbered row by row. A direction is 0 to 7, the neighbour that a cell
drains to, or one of the two below.
"""
import numpy as np
from numba import njit

#: The sea, and the edge of the window: water that gets there has left.
OUT = np.int8(-1)
#: Not reached yet. None is left when route() is done.
UNSEEN = np.int8(-2)

#: Neighbours: down and across. The last four are the diagonal ones.
DOWN = np.array([-1, 0, 0, 1, -1, -1, 1, 1], dtype=np.int64)
ACROSS = np.array([0, -1, 1, 0, -1, 1, -1, 1], dtype=np.int64)
#: How much further a diagonal neighbour is.
SHORTER = np.array([1, 1, 1, 1, 0.70710678, 0.70710678, 0.70710678, 0.70710678])


@njit(cache=False)
def _up(keys, cells, i):
    key, cell = keys[i], cells[i]
    while i > 0:
        above = (i - 1) >> 1
        if keys[above] <= key:
            break
        keys[i], cells[i] = keys[above], cells[above]
        i = above
    keys[i], cells[i] = key, cell


@njit(cache=False)
def _down(keys, cells, size):
    key, cell = keys[0], cells[0]
    i = 0
    while True:
        below = 2 * i + 1
        if below >= size:
            break
        if below + 1 < size and keys[below + 1] < keys[below]:
            below += 1
        if keys[below] >= key:
            break
        keys[i], cells[i] = keys[below], cells[below]
        i = below
    keys[i], cells[i] = key, cell


@njit(cache=False)
def sea_of(heights):
    """True for the sea: ground at 0 that joins the edge of the window without
    leaving 0. A lake or a flat field at 0 inland does not."""
    rows, columns = heights.shape
    flat = heights.ravel()
    sea = np.zeros(flat.size, dtype=np.bool_)
    stack = np.empty(1 << 20, dtype=np.int64)
    size = 0
    for r in range(rows):
        step = 1 if r in (0, rows - 1) else columns - 1
        for c in range(0, columns, step):
            i = r * columns + c
            if flat[i] <= 0 and not sea[i]:
                sea[i] = True
                if size == stack.size:
                    stack = np.append(stack, np.empty(size, dtype=np.int64))
                stack[size] = i
                size += 1
    while size:
        size -= 1
        i = stack[size]
        r, c = i // columns, i % columns
        for k in range(4):
            rr, cc = r + DOWN[k], c + ACROSS[k]
            if 0 <= rr < rows and 0 <= cc < columns:
                j = rr * columns + cc
                if flat[j] == 0 and not sea[j]:
                    sea[j] = True
                    if size == stack.size:
                        stack = np.append(stack, np.empty(size, dtype=np.int64))
                    stack[size] = j
                    size += 1
    return sea.reshape(rows, columns)


@njit(cache=False)
def route(heights, sea):
    """Which neighbour each cell drains to, and the order in which they were
    reached: every cell comes after the one it drains to.

    The search starts from the sea and the edge and always goes on from the
    lowest cell it knows. So it climbs every valley from its mouth. Where the
    valley is dammed, by a bridge or a row of trees that was left in, it comes
    over the lowest point of the dam and goes down behind it first, along the
    stream, before it climbs again. Nothing is filled and nothing is flat."""
    rows, columns = heights.shape
    flat, gone = heights.ravel(), sea.ravel()
    n = flat.size
    direction = np.full(n, UNSEEN, dtype=np.int8)
    listed = np.zeros(n, dtype=np.bool_)
    order = np.empty(n, dtype=np.int32)
    reached = 0

    keys = np.empty(1 << 22, dtype=np.uint64)
    cells = np.empty(1 << 22, dtype=np.int32)
    size = 0
    # The key is the height to a tenth of a millimetre, and then the turn, so
    # that a level field is crossed evenly from the side the water leaves by.
    turn = np.uint64(0)

    for r in range(rows):
        for c in range(columns):
            i = r * columns + c
            if gone[i]:
                direction[i] = OUT
                listed[i] = True
                continue
            edge = r == 0 or c == 0 or r == rows - 1 or c == columns - 1
            if not edge:
                for k in range(8):
                    if gone[i + DOWN[k] * columns + ACROSS[k]]:
                        edge = True
                        break
            if edge:
                if size == keys.size:
                    keys = np.append(keys, np.empty(size, dtype=np.uint64))
                    cells = np.append(cells, np.empty(size, dtype=np.int32))
                keys[size] = (np.uint64((flat[i] + 1000.0) * 1e4) << np.uint64(32)) | turn
                cells[size] = i
                turn += np.uint64(1)
                size += 1
                _up(keys, cells, size - 1)
                listed[i] = True

    while size:
        i = np.int64(cells[0])
        size -= 1
        keys[0], cells[0] = keys[size], cells[size]
        if size:
            _down(keys, cells, size)
        r, c = i // columns, i % columns
        h = flat[i]
        best, way = -np.inf, OUT
        for k in range(8):
            rr, cc = r + DOWN[k], c + ACROSS[k]
            if not (0 <= rr < rows and 0 <= cc < columns):
                continue
            j = rr * columns + cc
            if direction[j] != UNSEEN:
                # Reached before this one, so the water can go there: the
                # steepest way down, or in a hollow the least way up.
                drop = (h - flat[j]) * SHORTER[k] if h >= flat[j] else h - flat[j]
                if drop > best:
                    best, way = drop, np.int8(k)
            elif not listed[j]:
                if size == keys.size:
                    keys = np.append(keys, np.empty(size, dtype=np.uint64))
                    cells = np.append(cells, np.empty(size, dtype=np.int32))
                keys[size] = (np.uint64((flat[j] + 1000.0) * 1e4) << np.uint64(32)) | turn
                cells[size] = j
                turn += np.uint64(1)
                size += 1
                _up(keys, cells, size - 1)
                listed[j] = True
        # On the edge of the window the water leaves, unless it has somewhere
        # lower to go.
        if (r == 0 or c == 0 or r == rows - 1 or c == columns - 1) and best <= 0:
            way = OUT
        direction[i] = way
        order[reached] = i
        reached += 1
    return direction, order[:reached]


@njit(cache=False)
def gather(direction, order, columns):
    """How many cells drain through each cell, itself included."""
    through = np.zeros(direction.size, dtype=np.int32)
    for t in range(order.size - 1, -1, -1):
        i = np.int64(order[t])
        through[i] += 1
        k = direction[i]
        if k >= 0:
            through[i + DOWN[k] * columns + ACROSS[k]] += through[i]
    return through


@njit(cache=False)
def bed(heights, direction, order, through, columns, cutoff, reach):
    """The height of the stream in each cell that is one, and nan elsewhere.

    A stream does not climb. Where the terrain says that it does, it is
    either behind something that crosses it, a bridge, a road or trees, or in a
    hollow that is not there. What rises for less than `reach` cells along the
    stream is taken to cross it and is cut through. What is left is filled."""
    flat = heights.ravel()
    n = 0
    for i in range(through.size):
        if through[i] >= cutoff:
            n += 1
    # The cells of the streams, each after the one it drains to.
    at = np.empty(n, dtype=np.int32)
    place = np.full(through.size, -1, dtype=np.int32)
    m = 0
    for t in range(order.size):
        i = np.int64(order[t])
        if through[i] >= cutoff:
            at[m] = i
            place[i] = m
            m += 1
    after = np.full(m, -1, dtype=np.int32)   # the next one downstream
    before = np.full(m, -1, dtype=np.int32)  # the largest one upstream
    for s in range(m):
        i = np.int64(at[s])
        k = direction[i]
        if k >= 0:
            j = place[i + DOWN[k] * columns + ACROSS[k]]
            after[s] = j
            if j >= 0 and (before[j] < 0 or through[at[before[j]]] < through[i]):
                before[j] = s
    level = np.empty(m, dtype=np.float32)
    for s in range(m):
        level[s] = flat[at[s]]
    # The lowest within `reach` cells upstream, then the highest of those within
    # as many downstream. A rise that is longer than that comes through
    # unchanged. In this order and not the other, or the first cells of a
    # stream, which have nothing upstream, would come out as low as the ones
    # below them.
    for _ in range(reach):
        last = level.copy()
        for s in range(m):
            if before[s] >= 0 and last[before[s]] < level[s]:
                level[s] = last[before[s]]
    for _ in range(reach):
        last = level.copy()
        for s in range(m):
            if after[s] >= 0 and last[after[s]] > level[s]:
                level[s] = last[after[s]]
    for s in range(m):
        if after[s] >= 0 and level[after[s]] > level[s]:
            level[s] = level[after[s]]
    out = np.full(through.size, np.nan, dtype=np.float32)
    for s in range(m):
        out[at[s]] = level[s]
    return out


@njit(cache=False)
def above(heights, direction, order, stream, columns):
    """How far each cell is above the stream that it drains to, or above the
    sea if it gets there first. A cell that drains out of the window before it
    comes to a stream has nothing to be measured from, and is nan."""
    flat = heights.ravel()
    base = stream
    for t in range(order.size):
        i = np.int64(order[t])
        if not np.isnan(base[i]):
            continue
        k = direction[i]
        if k < 0:
            continue
        j = i + DOWN[k] * columns + ACROSS[k]
        base[i] = 0.0 if direction[j] == OUT and flat[j] <= 0 else base[j]
    for i in range(flat.size):
        base[i] = flat[i] - base[i]
    return base.reshape(heights.shape)
