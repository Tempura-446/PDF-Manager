# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The straight lines of a scanned drawing, so that the reader can measure from
them as from a drawing's own (static/measuring.js).

A steep line crosses each row of the picture in one short run of dark pixels,
a flat one each column. Runs under one another make a chain; where a chain is
straight its middle, from the grey values, gives the line to a fraction of a
pixel. Chains broken by a crossing line are joined, thick bars (filled walls)
give their two faces instead of their middle, and ends go on to the middle of
the line they meet, so corners are where they were drawn.
"""

from __future__ import annotations

import math

import numpy as np

from pdfmanager import core

MAX_PIXELS = 40_000_000
MAX_DPI = 300
LEAST_DPI = 90          # less than that, and a line isn't told from its neighbour
MAX_LINES = 30_000
MAX_RUNS = 4_000_000    # runs of ink: more is a photo or a halftone, not a drawing
PICTURE = 0.5           # of the page, for it to be a scan
THICK = 1.0 / 25.4      # inches: more than that is a bar with two faces, not a line
SHORTEST = 0.17         # inches: shorter ones are as likely letters
LEAST_ROWS = 5          # pixels: the shortest dash
DASHED = 0.62           # how much of a line with wide gaps has to be there, for it to be a dashed one
NEAR = 1.02             # how far off its direction (dx per row) a line may be


def pictures_of(page):
    """The pictures on a pypdfium2 page (a scan may be in strips or layers):
    (their share of the page, the pixels to a point of the finest of the big
    ones), or (0, 0)."""
    import pypdfium2.raw as pdfium_c

    width, height = page.get_size()
    found = []
    for k, item in enumerate(page.get_objects(max_depth=4)):
        if k > 5000:
            break
        if item.type != pdfium_c.FPDF_PAGEOBJ_IMAGE:
            continue
        try:
            x0, y0, x1, y1 = item.get_bounds()
            across, down = item.get_px_size()
        except Exception:  # nosec B112 - a broken picture isn't the scan
            continue
        found.append((max(0.0, x1 - x0) * max(0.0, y1 - y0) / max(1.0, width * height), max(across, down) / max(1.0, x1 - x0, y1 - y0)))
    if not found:
        return 0.0, 0.0
    biggest = max(share for share, _fine in found)
    return sum(share for share, _fine in found), max(fine for share, fine in found if share >= 0.5 * biggest)


def _ink(grey):
    """How dark each pixel is against the paper round it (0 to 255), and which
    are ink. Light lines on dark paper (a blueprint) work as well."""
    from PIL import Image

    if np.median(grey[::16, ::16]) < 115:
        grey = 255 - grey
    height, width = grey.shape
    block = 48
    small = Image.fromarray(grey).reduce(4)
    rows, cols = max(1, small.height // (block // 4)), max(1, small.width // (block // 4))
    tiles = np.asarray(small)[:rows * (block // 4), :cols * (block // 4)]
    if tiles.size == 0:
        return grey, None
    tiles = tiles.reshape(rows, block // 4, cols, block // 4).transpose(0, 2, 1, 3).reshape(rows, cols, -1)
    paper = np.percentile(tiles, 85, axis=2)
    around = np.pad(paper, 1, mode="edge")   # (a tile that is all wall takes its neighbours' paper)
    paper = np.max([around[1 + a:rows + 1 + a, 1 + b:cols + 1 + b] for a in (-1, 0, 1) for b in (-1, 0, 1)], axis=0)
    paper = np.asarray(Image.fromarray(paper.astype(np.uint8)).resize((width, height), Image.Resampling.BILINEAR))
    ink = np.where(paper > grey, paper - grey, 0).astype(np.uint8)
    strong = ink[::3, ::3]
    strong = strong[strong > 40]
    if strong.size < 50:
        return ink, None
    # Thin light lines count next to nothing, but not what is light only
    # because a dark line is right beside it.
    level = int(max(26, 0.18 * np.percentile(strong, 70)))
    most = ink.copy()
    for axis in (0, 1):
        for step in (1, 2):   # the darkest within three pixels: one, and two more
            a, b = [slice(None)] * 2, [slice(None)] * 2
            a[axis], b[axis] = slice(step, None), slice(None, -step)
            wider = most.copy()
            np.maximum(wider[tuple(b)], most[tuple(a)], out=wider[tuple(b)])
            np.maximum(wider[tuple(a)], most[tuple(b)], out=wider[tuple(a)])
            most = wider
    dark = ink >= level
    dark &= ink >= (np.arange(256) * 0.45).astype(np.uint8)[most]
    return ink, dark


def _chains(dark):
    """Runs of dark pixels, row by row, that go on in the next row: their
    row, start, end and chain, in the order of the chains."""
    height, width = dark.shape
    edged = np.zeros((height, width + 2), dtype=bool)
    edged[:, 1:-1] = dark
    turns = np.flatnonzero(edged[:, 1:] != edged[:, :-1])
    del edged
    if len(turns) > 2 * MAX_RUNS:
        turns = turns[:0]
    row = (turns[::2] // (width + 1)).astype(np.int64)
    start, end = turns[::2] % (width + 1), turns[1::2] % (width + 1)
    n = len(row)
    if not n:
        return row, start, end, row
    stride = width + 8
    first, last = row * stride + start, row * stride + end
    # The runs of the next row that touch it: exactly one, and it exactly one of this row.
    below = np.searchsorted(last, first + stride), np.searchsorted(first, last + stride, side="right")
    one = np.flatnonzero(below[1] - below[0] == 1)
    to = below[0][one]
    above = np.searchsorted(first, last[to] - stride, side="right") - np.searchsorted(last, first[to] - stride)
    wide, next_wide = (end - start)[one], (end - start)[to]
    fine = (above == 1) & (np.maximum(wide, next_wide) <= 1.5 * np.minimum(wide, next_wide) + 2)
    root = np.arange(n)
    root[to[fine]] = one[fine]
    while True:  # each run to the first of its chain
        up = root[root]
        if np.array_equal(up, root):
            break
        root = up
    size = np.bincount(root, minlength=n)
    keep = np.flatnonzero(size[root] >= LEAST_ROWS)
    keep = keep[np.lexsort((row[keep], root[keep]))]
    return row[keep], start[keep], end[keep], root[keep]


def _middles(ink, row, start, end):
    """The middle of each (short) run, weighted by how dark it is."""
    width = ink.shape[1]
    mass, moment = np.zeros(len(row)), np.zeros(len(row))
    for step in range(int((end - start).max(initial=0)) + 2):
        at = start - 1 + step
        on = (at <= end) & (at >= 0) & (at < width)
        value = np.where(on, ink[row, np.clip(at, 0, width - 1)], 0).astype(float)
        mass += value
        moment += value * (at + 0.5)
    return moment / np.maximum(mass, 1e-9)


def _faces(ink, row, start, end):
    """Where a wide run begins and ends, to a fraction of a pixel."""
    width = ink.shape[1]
    out = []
    for edge, way in ((start, 1), (end - 1, -1)):
        full = np.maximum(ink[row, np.clip(edge + 3 * way, 0, width - 1)].astype(float), 1.0)
        filled = np.zeros(len(row))
        for step in range(-2, 3):
            at = edge + step * way
            filled += np.where((at >= 0) & (at < width), np.minimum(ink[row, np.clip(at, 0, width - 1)] / full, 1.0), 0.0)
        # (Dark for ``filled`` of the five pixels that end at ``edge`` + 2.)
        out.append(edge + 3 - filled if way > 0 else edge - 2 + filled)
    return out


class _Lines:
    """Straight pieces, as sums from which any of them joined is fitted
    again: along (the row) and across it (the place in the row)."""

    def __init__(self, n, y, x, yy, xy, xx, first, last, thick, side):
        self.n, self.y, self.x, self.yy, self.xy, self.xx = n, y, x, yy, xy, xx
        self.first, self.last, self.thick, self.side = first, last, thick, side

    def fit(self):
        """(slope, place at row 0, how far off it the middles are)."""
        syy = np.maximum(self.yy - self.y * self.y / self.n, 1e-9)
        sxy = self.xy - self.x * self.y / self.n
        slope = sxy / syy
        off = np.maximum(self.xx - self.x * self.x / self.n - slope * sxy, 0.0)
        return slope, (self.x - slope * self.y) / self.n, np.sqrt(off / self.n)

    def take(self, keep):
        return _Lines(*(getattr(self, k)[keep] for k in ("n", "y", "x", "yy", "xy", "xx", "first", "last", "thick", "side")))

    def joined(self, group, count):
        sums = [np.bincount(group, weights=getattr(self, k), minlength=count) for k in ("n", "y", "x", "yy", "xy", "xx")]
        first, last = np.full(count, np.inf), np.full(count, -np.inf)
        np.minimum.at(first, group, self.first)
        np.maximum.at(last, group, self.last)
        thick = np.bincount(group, weights=self.thick * self.n, minlength=count) / np.maximum(sums[0], 1)
        side = np.zeros(count)
        side[group] = self.side
        return _Lines(*sums, first, last, thick, side)


def _pieces(row, place, chain, thick, side):
    """The straight pieces of chains of points (sorted by chain and row)."""
    bounds = np.flatnonzero(np.diff(chain, prepend=-1, append=-1))
    y, x = row + 0.5, place
    zero = [np.concatenate(([0.0], np.cumsum(v))) for v in (y, x, y * y, x * y, x * x)]

    def straight(a, b):
        n = b - a
        sy, sx, syy, sxy, sxx = (c[b] - c[a] for c in zero)
        vyy, vxy = syy - sy * sy / n, sxy - sx * sy / n
        slope = vxy / np.maximum(vyy, 1e-9)
        return np.sqrt(np.maximum(sxx - sx * sx / n - slope * vxy, 0.0) / n)

    todo, done = np.column_stack((bounds[:-1], bounds[1:])), []
    for _ in range(12):  # cut what isn't straight where it's furthest from the line between its ends
        if not len(todo):
            break
        off = straight(todo[:, 0], todo[:, 1])
        size = todo[:, 1] - todo[:, 0]
        fine = off <= 0.45
        done.append(todo[fine])
        rest = todo[~fine & (size >= 16)]
        cuts = []
        for a, b in rest.tolist():
            t = (y[a:b] - y[a]) / (y[b - 1] - y[a])
            at = a + int(np.argmax(np.abs(x[a:b] - x[a] - t * (x[b - 1] - x[a]))))
            cuts += [(a, max(at, a + 1)), (min(at + 1, b - 1), b)]
        todo = np.array([c for c in cuts if c[1] - c[0] >= LEAST_ROWS], dtype=np.int64).reshape(-1, 2)
    spans = np.concatenate(done) if done else np.zeros((0, 2), dtype=np.int64)
    a, b = spans[:, 0], spans[:, 1]
    sums = [c[b] - c[a] for c in zero]
    return _Lines((b - a).astype(float), *sums, row[a].astype(float), row[np.maximum(b, 1) - 1] + 1.0, thick[a], np.full(len(a), float(side)))


def _join(lines, reach):
    """Join pieces that go on in one another across a gap of ``reach`` rows at most."""
    for _ in range(6):
        n = len(lines.n)
        if n < 2:
            break
        slope, base, _off = lines.fit()
        long = lines.last - lines.first
        end, begin = base + slope * lines.last, base + slope * lines.first
        # Pieces by the row and the place they begin at, to look up what goes on from an end.
        cells: dict[tuple, list] = {}
        for i, (r, c, s) in enumerate(zip((lines.first // 16).astype(int).tolist(), (begin // 8).astype(int).tolist(), lines.side.tolist())):
            cells.setdefault((r, c, s), []).append(i)
        ahead = np.full(n, -1)
        steps = int(reach // 16) + 1
        ends, lasts, sides = end.tolist(), lines.last.tolist(), lines.side.tolist()
        for i in range(n):
            best = None
            r0, tilt = int((lasts[i] - 3) // 16), slope[i]
            for r in range(r0, r0 + steps + 1):
                c = int((ends[i] + tilt * max(0.0, r * 16 + 8 - lasts[i])) // 8)
                for d in (c - 1, c, c + 1):
                    for j in cells.get((r, d, sides[i]), ()):
                        gap = lines.first[j] - lasts[i]
                        if j == i or gap < -2.5 or gap > reach or (best and gap >= best[0]):
                            continue
                        lead = i if long[i] >= long[j] else j   # the longer one says where to go
                        if abs(ends[i] + slope[lead] * gap - begin[j]) > 1.0 + 0.02 * gap \
                                or abs(slope[i] - slope[j]) * min(long[i], long[j]) > 2.0 + 0.1 * min(long[i], long[j]) \
                                or abs(lines.thick[i] - lines.thick[j]) > 2.5 + 0.5 * min(lines.thick[i], lines.thick[j]):
                            continue
                        best = (gap, j)
            if best:
                ahead[i] = best[1]
        # One to one: of several that would go on in the same piece, the nearest.
        order = np.flatnonzero(ahead >= 0)
        order = order[np.argsort(-(lines.first[ahead[order]] - lines.last[order]), kind="stable")]
        back = np.full(n, -1)
        back[ahead[order]] = order
        root = np.where(back >= 0, back, np.arange(n))
        if (back < 0).all():
            break
        while True:
            up = root[root]
            if np.array_equal(up, root):
                break
            root = up
        ids, group = np.unique(root, return_inverse=True)
        whole = lines.joined(group, len(ids))
        bad = whole.fit()[2][group] > 0.6   # not one line after all: left as they were
        if bad.all():
            break
        group = np.where(bad, len(ids) + np.arange(n), group)
        ids, group = np.unique(group, return_inverse=True)
        if len(ids) == n:
            break
        lines = lines.joined(group, len(ids))
    return lines


def _steep(ink, dark, dpi):
    """The lines that go down more than across: [x at the top, top, x at the
    bottom, bottom, thickness, side] in pixels; ``side`` is 0 for a line's
    middle, 1 and -1 for the face of a bar with its ink to the right or left."""
    row, start, end, chain = _chains(dark)
    if not len(row):
        return np.zeros((0, 6))
    firsts = np.flatnonzero(np.diff(chain, prepend=-1))
    counts = np.diff(np.append(firsts, len(chain)))
    wide = np.repeat(np.add.reduceat((end - start).astype(float), firsts) / counts, counts)
    # (How thick it is square to itself.)
    lean = np.repeat((start[firsts + counts - 1] - start[firsts]) / counts, counts)
    thick = wide / np.sqrt(1 + lean * lean)
    bar = thick > THICK * dpi
    found = []
    thin = np.flatnonzero(~bar)
    if len(thin):
        found.append(_pieces(row[thin], _middles(ink, row[thin], start[thin], end[thin]), chain[thin], thick[thin], 0))
    # (Not solid black areas as wide as they're high, such as a photo.)
    solid = np.flatnonzero(bar & (np.repeat(counts, counts) >= 12))
    if len(solid):
        left, right = _faces(ink, row[solid], start[solid], end[solid])
        found += [_pieces(row[solid], left, chain[solid], thick[solid], 1), _pieces(row[solid], right, chain[solid], thick[solid], -1)]
    lines = _Lines(*(np.concatenate([getattr(f, k) for f in found]) for k in ("n", "y", "x", "yy", "xy", "xx", "first", "last", "thick", "side")))
    lines = _join(lines, 0.11 * dpi)
    slope, base, off = lines.fit()
    lines_long = (lines.last - lines.first) * np.sqrt(1 + slope * slope)
    # Mostly there, not a few specks in a row; and longer than a letter.
    good = (np.abs(slope) <= NEAR) & (lines_long >= SHORTEST * dpi) & (lines.n >= 0.35 * (lines.last - lines.first)) & (off <= 0.6)
    slope, base, lines = slope[good], base[good], lines.take(good)
    return np.column_stack((base + slope * lines.first, lines.first, base + slope * lines.last, lines.last, lines.thick, lines.side))


def _grow(lines, dark, dpi):
    """Move the ends on for as far as the picture has the line there."""
    dx, dy = lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1]
    long = np.maximum(np.hypot(dx, dy), 1e-9)
    ux, uy = dx / long, dy / long
    face = lines[:, 5] != 0
    # Square to the line, towards the ink of a face.
    nx, ny = lines[:, 6], lines[:, 7]
    for x, y, way in ((0, 1, -1), (2, 3, 1)):
        going, far = np.ones(len(lines), dtype=bool), np.zeros(len(lines))
        for step in range(1, int(0.3 * dpi)):
            px, py = lines[:, x] + way * ux * (step - 0.5), lines[:, y] + way * uy * (step - 0.5)
            going &= np.where(face, _at(dark, px + 1.6 * nx, py + 1.6 * ny) & ~_at(dark, px - 1.6 * nx, py - 1.6 * ny), _at(dark, px, py))
            if not going.any():
                break
            far[going] = step
        lines[:, x] += way * ux * far
        lines[:, y] += way * uy * far
    return lines


def _corners(lines, dpi):
    """Put ends that meet another line on the middle of it."""
    n, cell = len(lines), 64.0
    dx, dy = lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1]
    long = np.maximum(np.hypot(dx, dy), 1e-9)
    ux, uy = dx / long, dy / long
    half = np.where(lines[:, 5] == 0, lines[:, 4] / 2, 0.0) + 0.012 * dpi   # (as near as that: it's meant to meet)
    # Which lines pass through which cell of the page.
    cells: dict[tuple, list] = {}
    for i in range(n):
        for k in range(int(long[i] // (cell / 2)) + 2):
            t = min(k * cell / 2, long[i])
            key = (int((lines[i, 0] + ux[i] * t) // cell), int((lines[i, 1] + uy[i] * t) // cell))
            held = cells.setdefault(key, [])
            if not held or held[-1] != i:
                held.append(i)
    out = lines.copy()
    for i in range(n):
        for x, y, way in ((0, 1, -1), (2, 3, 1)):
            px, py = lines[i, x], lines[i, y]
            cx, cy = int(px // cell), int(py // cell)
            near = np.array([j for a in (-1, 0, 1) for b in (-1, 0, 1) for j in cells.get((cx + a, cy + b), ()) if j != i], dtype=int)
            if not len(near):
                continue
            cross = ux[i] * uy[near] - uy[i] * ux[near]
            some = np.abs(cross) > 0.17   # (10 degrees: where flatter lines meet isn't sure)
            near, cross = near[some], cross[some]
            if not len(near):
                continue
            wx, wy = lines[near, 0] - px, lines[near, 1] - py
            t = (wx * uy[near] - wy * ux[near]) / cross          # along this line, from its end
            s = (wx * uy[i] - wy * ux[i]) / cross                # along the other one, from its start
            beyond = np.maximum(np.maximum(-s, s - long[near]), 0.0)
            fits = (np.abs(t) <= half[near] / np.abs(cross)) & (beyond <= half[i] / np.abs(cross))
            if fits.any():
                k = np.flatnonzero(fits)[np.argmin(np.abs(t[fits]) + beyond[fits])]
                out[i, x], out[i, y] = px + ux[i] * t[k], py + uy[i] * t[k]
    return out


def _at(dark, x, y):
    height, width = dark.shape
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    return (i >= 0) & (i < width) & (j >= 0) & (j < height) & dark[np.clip(j, 0, height - 1), np.clip(i, 0, width - 1)]


def _whole(lines, dark, dpi):
    """The lines that are lines, without what isn't theirs: short ones have no
    gap (else it's strokes of letters in a row), dashed ones more dash than gap
    (else it's letters under one another), and a line doesn't go on in a letter
    past its end. Of a line that is no whole one, the solid parts that are long
    enough: an extension line may run on into a dashed one."""
    out = []
    long = np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1])
    for i in range(len(lines)):
        x0, y0, x1, y1 = lines[i, :4]
        steps = max(8, int(long[i]))
        t = (np.arange(steps) + 0.5) / steps
        x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        flat = abs(x1 - x0) > abs(y1 - y0)
        there = np.zeros(steps, dtype=bool)
        for off in (-1.3, 0.0, 1.3):   # (a face has its ink on one side)
            there |= _at(dark, x, y + off) if flat else _at(dark, x + off, y)
        if there.all():
            out.append(lines[i])
            continue
        turns = np.flatnonzero(np.diff(there.astype(np.int8), prepend=0, append=0))
        if not len(turns):
            continue
        first, last = turns[::2], turns[1::2]
        # Small gaps are the noise of the scan.
        real = np.flatnonzero(first[1:] - last[:-1] > 0.02 * dpi)
        first, last = np.append(first[:1], first[1:][real]), np.append(last[:-1][real], last[-1:])
        for end in (0, -1):
            while len(first) > 1:
                beside = 1 if end == 0 else -2
                own, other = last[end] - first[end], last[beside] - first[beside]
                if own > 0.3 * dpi or own * 3 > other:
                    break
                first, last = np.delete(first, end), np.delete(last, end)

        def whole(a, b, first=first, last=last):
            inside = (first >= a) & (last <= b)
            gaps = first[inside][1:] - last[inside][:-1]
            # (Lines of text are further apart than dashes.)
            least = 0.95 if b - a < 0.5 * dpi else DASHED if len(gaps) and np.median(gaps) > 0.045 * dpi else 0.5
            return (last - first)[inside].sum() >= least * (b - a)

        spans = [(first[0], last[-1])]
        if not whole(*spans[0]):
            spans = [(a, b) for a, b in zip(first, last) if b - a >= 0.3 * dpi]
        for a, b in spans:
            if b - a < SHORTEST * dpi:
                continue
            line = lines[i].copy()
            # (Ends that are still there stay where the corner is.)
            if a > 2:
                line[:2] = x0 + (x1 - x0) * a / steps, y0 + (y1 - y0) * a / steps
            if b < steps - 2:
                line[2:4] = x0 + (x1 - x0) * b / steps, y0 + (y1 - y0) * b / steps
            out.append(line)
    return np.array(out).reshape(-1, lines.shape[1])


def _once(lines):
    """Without the lines at 45 degrees that were found both ways."""
    slope = np.abs(np.abs(lines[:, 2] - lines[:, 0]) / np.maximum(np.abs(lines[:, 3] - lines[:, 1]), 1e-9) - 1)
    keep = np.ones(len(lines), dtype=bool)
    seen: dict[tuple, bool] = {}
    for i in np.flatnonzero(slope < 0.06).tolist():
        ends = sorted(((lines[i, 0], lines[i, 1]), (lines[i, 2], lines[i, 3])))
        key = tuple(round(v / 6) for p in ends for v in p) + (round(lines[i, 6]), round(lines[i, 7]))
        keep[i] = key not in seen
        seen[key] = True
    return lines[keep]


def find(grey, dpi):
    """The straight lines in a picture of a page (an array of grey values):
    [x0, y0, x1, y1] in pixels from its top left corner, longest first."""
    ink, dark = _ink(np.asarray(grey, dtype=np.uint8))
    if dark is None:
        return np.zeros((0, 4))
    down = _steep(ink, dark, dpi)
    over = _steep(ink.T.copy(), dark.T.copy(), dpi)
    # (x, y), and which way the ink of a face is; flat lines at 45 degrees are the steep ones' already.
    down = np.column_stack((down, down[:, 5], np.zeros(len(down))))
    over = np.column_stack((over[:, [1, 0, 3, 2, 4, 5]], np.zeros(len(over)), over[:, 5]))
    lines = _once(np.concatenate((down, over)))
    long = np.hypot(lines[:, 2] - lines[:, 0], lines[:, 3] - lines[:, 1])
    lines = lines[np.argsort(-long)[:MAX_LINES]]
    if not len(lines):
        return np.zeros((0, 4))
    return _corners(_whole(_grow(lines, dark, dpi), dark, dpi), dpi)[:, :4]


def _picture(path, number, password):
    """Page ``number`` as grey values, when it's a scan fine enough: (whether
    it's a scan, the picture, its pixels to a point across and down, the left
    and top edge of the page)."""
    import pypdfium2 as pdfium

    with core.PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(str(path), password=password or None)
        try:
            if not 1 <= number <= len(pdf):
                return False, None, 0, 0, 0, 0
            page = pdf[number - 1]
            share, fine = pictures_of(page)
            if share < PICTURE or fine * 72 < LEAST_DPI:
                return share >= PICTURE, None, 0, 0, 0, 0
            turn = page.get_rotation()
            width, height = page.get_size()
            if turn % 180:
                width, height = height, width
            scale = min(fine, MAX_DPI / 72, math.sqrt(MAX_PIXELS / (width * height)))
            # (As it is in the file, not as the page is turned for reading.)
            shown = page.render(scale=scale, rotation=(360 - turn) % 360, grayscale=True, may_draw_forms=False, draw_annots=False).to_numpy()
            grey = np.array(shown).reshape(shown.shape[0], shown.shape[1])
            media, crop = page.get_mediabox(), page.get_cropbox()
            # (Whole pixels: not quite ``scale``.)
            return True, grey, grey.shape[1] / width, grey.shape[0] / height, max(media[0], crop[0]), min(media[3], crop[3])
        finally:
            pdf.close()


def lines_of(path, number, password=None):
    """The lines of page ``number`` (from 1) of a PDF, when it's a scan:
    {"scan": whether it is, "lines": [x0, y0, x1, y1, ...] in the page's own
    coordinates, "off": how far off they may be, in points}."""
    scan, grey, across, down, left, top = _picture(path, number, password)
    if grey is None:
        return {"scan": scan, "lines": [], "off": 0}
    found = find(grey, 72 * across) / [across, down, across, down] * [1, -1, 1, -1] + [left, top, left, top]
    return {"scan": True, "lines": [round(v, 3) for v in found.ravel().tolist()], "off": round(0.25 / across, 4)}
