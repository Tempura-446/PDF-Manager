# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What is left of a drawing outside redaction boxes: redactcontent.py puts
it in place of the drawing, so that nothing of its shape can be found under
a box. Points and boxes (x0, y0, x1, y1) are in page space."""

import numpy as np

EPS = 0.01     # points: what counts as level, upright, or the same place
MANY = 1500    # boxes over one shape: more are too many to cut out one by one


class CannotCut(Exception):
    """A slanted line or a curve goes under a box."""


def box_of(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _meets(box, area, grow=0.0):
    return (box[0] - grow < area[2] and box[2] + grow > area[0]
            and box[1] - grow < area[3] and box[3] + grow > area[1])


def rectangle(points):
    """The level rectangle with these corners (in order; the first may come
    again at the end), as its box; None for any other shape."""
    if len(points) == 5 and _same(points[0], points[4]):
        points = points[:4]
    if len(points) != 4:
        return None
    x0, y0, x1, y1 = box = box_of(points)
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for turn in (corners, corners[::-1]):
        for k in range(4):
            if all(_same(p, q) for p, q in zip(points, turn[k:] + turn[:k])):
                return box
    return None


def _same(p, q):
    return abs(p[0] - q[0]) <= EPS and abs(p[1] - q[1]) <= EPS


def _signed(points):
    return sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(points, points[1:] + points[:1]))


def rectangle_outside(points, areas):
    """The outlines (lists of points, to be closed) of what a filled
    rectangle covers outside ``areas``. They run the way ``points`` do, holes
    the other way, so both of PDF's ways to fill a path fill the same."""
    x0, y0, x1, y1 = box_of(points)
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
        raise CannotCut  # nothing to fill, but viewers draw a hairline
    cut = [(max(a[0], x0), max(a[1], y0), min(a[2], x1), min(a[3], y1))
           for a in areas if _meets((x0, y0, x1, y1), a)]
    if len(cut) > MANY:
        raise CannotCut
    xs = np.unique([x0, x1] + [v for a in cut for v in (a[0], a[2])])
    ys = np.unique([y0, y1] + [v for a in cut for v in (a[1], a[3])])
    # (with a row and a column around it that are not filled)
    filled = np.zeros((len(ys) + 1, len(xs) + 1), dtype=bool)
    filled[1:-1, 1:-1] = True
    for a in cut:
        i0, i1 = np.searchsorted(ys, (a[1], a[3])) + 1
        j0, j1 = np.searchsorted(xs, (a[0], a[2])) + 1
        filled[i0:i1, j0:j1] = False
    # The sides between a filled field and one that isn't, the filled one on their left.
    after = {}

    def side(i, j, di, dj, fi, fj):
        for a, b in zip(i.tolist(), j.tolist()):
            after.setdefault((a + di, b + dj), []).append((a + fi, b + fj))

    inner = filled[1:-1, 1:-1]
    side(*np.nonzero(inner & ~filled[:-2, 1:-1]), 0, 0, 0, 1)
    side(*np.nonzero(inner & ~filled[1:-1, 2:]), 0, 1, 1, 1)
    side(*np.nonzero(inner & ~filled[2:, 1:-1]), 1, 1, 1, 0)
    side(*np.nonzero(inner & ~filled[1:-1, :-2]), 1, 0, 0, 0)
    outlines = []
    while after:
        first = here = next(iter(after))
        loop = []
        while True:
            ends = after[here]
            there = ends.pop()
            if not ends:
                del after[here]
            loop.append(here)
            here = there
            if here == first:
                break
        corners = [p for k, p in enumerate(loop)
                   if (loop[k - 1][0] == p[0]) != (p[0] == loop[(k + 1) % len(loop)][0])]
        outlines.append([(float(xs[j]), float(ys[i])) for i, j in corners])
    if _signed(list(points[:4])) < 0:
        outlines = [outline[::-1] for outline in outlines]
    return outlines


def line_outside(p, q, areas):
    """The parts [(start, end)] of a level or upright line outside ``areas``,
    from ``p`` to ``q``. A box that covers only an edge of the line, not its
    middle, hides nothing of where it runs: it stays whole there."""
    if abs(p[1] - q[1]) <= EPS:
        along = 0
    elif abs(p[0] - q[0]) <= EPS:
        along = 1
    else:
        raise CannotCut
    level = (p[1 - along] + q[1 - along]) / 2
    low, high = sorted((p[along], q[along]))
    parts = [(low, high)]
    for a in areas:
        if not a[1 - along] <= level <= a[3 - along]:
            continue
        rest = []
        for start, end in parts:
            if a[along + 2] <= start or a[along] >= end:
                rest.append((start, end))
                continue
            if start < a[along]:
                rest.append((start, a[along]))
            if a[along + 2] < end:
                rest.append((a[along + 2], end))
        parts = rest
    parts = [(start, end) for start, end in parts if end - start > EPS]
    if p[along] > q[along]:
        parts = [(end, start) for start, end in reversed(parts)]
    return [tuple((v, level) if along == 0 else (level, v) for v in part) for part in parts]


def stroke_outside(pieces, closed, areas, grow):
    """What a line drawn along ``pieces`` ([(operator, start, its points)])
    shows outside ``areas``: [(start, [(operator, points)])], or None when no
    part of it goes under a box."""
    chains, whole = [], True
    for op, start, points in pieces:
        box = box_of([start, *points])
        near = [a for a in areas if _meets(box, a, grow)]
        if not near:
            parts = [(start, op, points)]
        elif op != "l":
            raise CannotCut
        else:
            parts = [(p, "l", [q]) for p, q in line_outside(start, points[0], near)]
            if len(parts) == 1 and _same(parts[0][0], start) and _same(parts[0][2][0], points[0]):
                parts = [(start, op, points)]
            else:
                whole = False
        for begin, how, to in parts:
            if chains and _same(chains[-1][1][-1][1][-1], begin):
                chains[-1][1].append((how, to))
            else:
                chains.append((begin, [(how, to)]))
    if whole:
        return None
    if closed and len(chains) > 1 and _same(chains[-1][1][-1][1][-1], chains[0][0]):
        begin, steps = chains.pop()
        chains[0] = (begin, steps + chains[0][1])
    return chains
