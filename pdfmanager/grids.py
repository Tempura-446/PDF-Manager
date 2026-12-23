# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The grids that lines on a page make: tables with their column widths, row
heights and merged cells, empty ones too (for PDF → Word). Works on what
drawn.py found; the text inside only tells a table from a chart."""

import bisect

from pdfmanager.drawn import Box, Stroke

TOUCH = 2.5     # points: lines that near each other meet
SAME = 3.0      # lines that near each other are one column's or row's edge
MOST_CELLS = 6000


class Cell:
    """Of a grid: its first row and column, how many it covers, and the
    lines at its sides: {"top": (width, colour), ...}."""

    def __init__(self, row, col, rows, cols, borders):
        self.row, self.col, self.rows, self.cols, self.borders = row, col, rows, cols, borders


class Grid:
    """``xs`` and ``ys``: the edges of the columns and rows; ``cells``: the
    Cells, together covering all of it, in reading order."""

    def __init__(self, xs, ys, cells):
        self.xs, self.ys, self.cells = xs, ys, cells
        self.box = (xs[0], ys[0], xs[-1], ys[-1])

    def cell_box(self, cell):
        return (self.xs[cell.col], self.ys[cell.row],
                self.xs[cell.col + cell.cols], self.ys[cell.row + cell.rows])


def _sides(things):
    """(level, upright) lines: [(at, from, to, width, colour, thing's index)]."""
    level, upright = [], []
    for k, t in enumerate(things):
        if isinstance(t, Stroke):
            if t.level:
                level.append((t.y0, t.x0, t.x1, t.width, t.color, k))
            else:
                upright.append((t.x0, t.y0, t.y1, t.width, t.color, k))
        elif isinstance(t, Box) and t.stroke is not None:
            level += [(y, t.x0, t.x1, t.width, t.stroke, k) for y in (t.y0, t.y1)]
            upright += [(x, t.y0, t.y1, t.width, t.stroke, k) for x in (t.x0, t.x1)]
    return level, upright


def _joined(level, upright):
    """Lines in groups that touch: [([level], [upright])]."""
    parent = list(range(len(level) + len(upright)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(level)), key=lambda i: level[i][0])
    ats = [level[i][0] for i in order]
    for j, (x, y0, y1, *_) in enumerate(upright):
        for k in range(bisect.bisect_left(ats, y0 - TOUCH), bisect.bisect_right(ats, y1 + TOUCH)):
            _, x0, x1, *_ = level[order[k]]
            if x0 - TOUCH <= x <= x1 + TOUCH:
                parent[find(order[k])] = find(len(level) + j)
    groups = {}
    for i, line in enumerate(level + upright):
        groups.setdefault(find(i), ([], []))[i >= len(level)].append(line)
    return [g for g in groups.values() if len(g[0]) >= 2 and len(g[1]) >= 2]


def _edges(ats):
    """Positions that near each other as one: their middle, sorted."""
    out = []
    for at in sorted(ats):
        if out and at - out[-1][-1] <= SAME and at - out[-1][0] <= 2 * SAME:
            out[-1].append(at)
        else:
            out.append([at])
    return [(g[0] + g[-1]) / 2 for g in out]


def _borders(lines, ats, cuts):
    """[[(width, colour) or None of the line along edge ``i`` of ``ats``
    between ``cuts[j]`` and ``cuts[j + 1]``]]."""
    along = [[] for _ in ats]
    for line in lines:
        i = min(range(len(ats)), key=lambda i: abs(ats[i] - line[0]))
        if abs(ats[i] - line[0]) <= 2 * SAME:
            along[i].append(line)
    out = []
    for here in along:
        here.sort(key=lambda line: line[5])  # as drawn: of two at one place the last one shows
        row = []
        for a, b in zip(cuts, cuts[1:]):
            spans, best = [], None
            for _, x0, x1, width, color, _ in here:
                lo, hi = max(a, x0 - TOUCH), min(b, x1 + TOUCH)
                if hi > lo:
                    spans.append((lo, hi))
                    if best is None or width >= 0.8 * best[0] and hi - lo >= 0.7 * (b - a):
                        best = (width, color)
            covered, end = 0.0, a
            for lo, hi in sorted(spans):
                covered += max(0.0, hi - max(lo, end))
                end = max(end, hi)
            row.append(best if covered >= 0.7 * (b - a) else None)
        out.append(row)
    return out


def _cells(xs, ys, level, upright):
    """(the cells between the edges, merged where no line is drawn; how much
    of the whole is in cells closed above and below: a table may be open at
    its left and right)."""
    flat = _borders(level, ys, xs)                                        # [edge][column]
    tall = _borders(upright, xs, ys)                                      # [edge][row]
    rows, cols = len(ys) - 1, len(xs) - 1
    seen, cells, closed = {}, [], 0.0

    def region(start):
        group, todo, is_open = {start}, [start], False
        while todo:
            r, c = todo.pop()
            for edge, nr, nc in ((flat[r][c], r - 1, c), (flat[r + 1][c], r + 1, c),
                                 (tall[c][r], r, c - 1), (tall[c + 1][r], r, c + 1)):
                if edge is not None:
                    continue
                if not 0 <= nr < rows:
                    is_open = True
                elif 0 <= nc < cols and (nr, nc) not in group:
                    group.add((nr, nc))
                    todo.append((nr, nc))
        return group, is_open

    def add(r, c, nr, nc):
        def side(edges, ats):
            """The line along a side when most of its length is drawn."""
            sizes = [b - a for a, b in zip(ats, ats[1:])]
            there = [(size, e) for size, e in zip(sizes, edges) if e is not None]
            return max(there)[1] if there and sum(t[0] for t in there) >= 0.7 * sum(sizes) else None

        wide, high = xs[c:c + nc + 1], ys[r:r + nr + 1]
        cells.append(Cell(r, c, nr, nc, {name: line for name, line in (
            ("top", side(flat[r][c:c + nc], wide)), ("bottom", side(flat[r + nr][c:c + nc], wide)),
            ("left", side(tall[c][r:r + nr], high)), ("right", side(tall[c + nc][r:r + nr], high))) if line}))

    for r in range(rows):
        for c in range(cols):
            if (r, c) in seen:
                continue
            group, is_open = region((r, c))
            seen.update(dict.fromkeys(group, True))
            r0, r1 = min(g[0] for g in group), max(g[0] for g in group) + 1
            c0, c1 = min(g[1] for g in group), max(g[1] for g in group) + 1
            if not is_open:
                closed += sum((ys[a + 1] - ys[a]) * (xs[b + 1] - xs[b]) for a, b in group)
            if len(group) == (r1 - r0) * (c1 - c0):
                add(r0, c0, r1 - r0, c1 - c0)
                continue
            for row in range(r0, r1):  # not a rectangle: its parts, row by row
                start = None
                for col in range(c0, c1 + 1):
                    if (row, col) in group:
                        start = col if start is None else start
                    elif start is not None:
                        add(row, start, 1, col - start)
                        start = None
    cells.sort(key=lambda cell: (cell.row, cell.col))
    return cells, closed / max(1e-6, (xs[-1] - xs[0]) * (ys[-1] - ys[0]))


def find(things, texts=()):
    """([Grid], the indexes in ``things`` that are part of one). ``things``:
    what drawn.read found; ``texts``: the boxes of the lines of text."""
    level, upright = _sides(things)
    if len(level) + len(upright) > 12000:
        return [], set()
    grids, used = [], set()
    for flat, tall in _joined(level, upright):
        ys, xs = _edges([ln[0] for ln in flat]), _edges([ln[0] for ln in tall])
        # Edges set by a line's end as well: rows ruled past the last upright
        # line (a table open at its sides).
        lo, hi = min(ln[1] for ln in flat), max(ln[2] for ln in flat)
        xs = ([lo] if xs[0] - lo > 2 * SAME else []) + xs + ([hi] if hi - xs[-1] > 2 * SAME else [])
        if len(xs) < 2 or len(ys) < 2 or not 2 <= (len(xs) - 1) * (len(ys) - 1) <= MOST_CELLS:
            continue
        cells, closed = _cells(xs, ys, flat, tall)
        if len(cells) < 2 or closed < 0.5:
            continue  # boxes joined by lines (a flow diagram), a single box
        grid = Grid(xs, ys, cells)
        x0, y0, x1, y1 = grid.box
        inside = [t for t in texts if x0 - 1 <= (t[0] + t[2]) / 2 <= x1 + 1 and y0 - 1 <= (t[1] + t[3]) / 2 <= y1 + 1]
        bars = [t for t in things if not isinstance(t, Stroke) and getattr(t, "stroke", None) is None
                and x0 <= t.x0 and t.x1 <= x1 and y0 <= t.y0 and t.y1 <= y1
                and not (_on(xs, t.x0) and _on(xs, t.x1))]
        if len(bars) >= 3 and len(bars) > len(inside):
            continue  # a chart: bars and curves over its grid lines
        narrow = min(b - a for ats in (xs, ys) for a, b in zip(ats, ats[1:]))
        if len(cells) > 12 and narrow < 6 and len(inside) < 0.25 * len(cells):
            continue  # part of a drawing: lines across each other with hardly a word between
        grids.append(grid)
        used |= {ln[5] for ln in flat + tall}
        # The tint of its cells is read off the page itself.
        used |= {k for k, t in enumerate(things) if isinstance(t, Box) and x0 - SAME <= t.x0 and t.x1 <= x1 + SAME
                 and y0 - SAME <= t.y0 and t.y1 <= y1 + SAME and _on(xs, t.x0) and _on(xs, t.x1)
                 and _on(ys, t.y0) and _on(ys, t.y1)}
    return grids, used


def _on(edges, at):
    k = bisect.bisect_left(edges, at)
    return any(abs(edges[i] - at) <= 2 * SAME for i in (k - 1, k) if 0 <= i < len(edges))
