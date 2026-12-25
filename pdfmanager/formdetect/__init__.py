# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Find where a flat form should get fillable fields."""

import bisect
import re

from pdfmanager import core, formmarks, forms, progress
from ._pixels import *  # noqa: F403
from ._vectors import *  # noqa: F403
from ._words import *  # noqa: F403

def overlap(a, b):
    """The share of the smaller box that the two boxes have in common."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / smaller if smaller > 0 else 0.0


def _glyph_boxes(words, glyphs):
    """Boxes of the characters in ``glyphs`` (☐, ○...), made square."""
    out = []
    for w in words:
        for ch, box in zip(w[4], w[5]):
            if ch in glyphs:
                bx0, by0, bx1, by1 = box
                side = max(bx1 - bx0, by1 - by0)
                cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
                out.append((cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2))
    return out


def _tick_marks(arr, chars, pt, levels):
    """Empty squares and circles in the page's picture that aren't letters."""
    marks = []
    # (A thick outline fills its own corners in at a light level; a hairline
    # or a grey one is only there at a light one.)
    for level in levels:
        marks += [m for m in formmarks.tick_marks(arr < level, pt)
                  if not any(overlap(m[0], k[0]) > 0.3 for k in marks)]
    if not marks:
        return []
    out = []
    for box, kind in marks:
        # A symbol font's box can be coded as a letter: a square one is still a box.
        if kind == "circle" and any(ch.isalnum() and overlap(box, b) > 0.5 for b, ch in chars
                                    if b[2] > box[0] and b[0] < box[2] and b[3] > box[1] and b[1] < box[3]):
            continue
        out.append((box, kind))
    return out


def _tinted_marks(arr, pt, known):
    """Tick boxes without a dark outline: tinted squares and discs, white
    squares on a tint and squares drawn in a pale line. All of them show in
    where the page's brightness changes."""
    import numpy as np

    grey = arr.astype(np.int16)
    edge = np.zeros(arr.shape, dtype=bool)
    edge[:, 1:] |= np.abs(grey[:, 1:] - grey[:, :-1]) >= 10
    edge[1:] |= np.abs(grey[1:] - grey[:-1]) >= 10
    edge[1:, 1:] |= np.abs(grey[1:, 1:] - grey[:-1, :-1]) >= 14  # (so that blurred corners close)
    height, width = arr.shape
    out = []
    for box, kind in formmarks.tick_marks(edge, pt):
        x0, y0, x1, y1 = box
        inside = int(grey[(y0 + y1) // 2, (x0 + x1) // 2])
        round_it = [int(grey[y, x]) for y, x in (((y0 + y1) // 2, x0 - 2), ((y0 + y1) // 2, x1 + 2),
                                                 (y0 - 2, (x0 + x1) // 2), (y1 + 2, (x0 + x1) // 2))
                    if 0 <= y < height and 0 <= x < width]
        if inside < 170 or not round_it or min(round_it) < 170 or kind == "circle" and inside > max(round_it) - 8:
            continue  # a bullet, a button of a picture, or a letter
        within = grey[y0 + 3:y1 - 3, x0 + 3:x1 - 3]
        if within.size and within.max() - within.min() > 24:
            continue  # ticked
        if not any(overlap(box, k[0]) > 0.3 for k in known):
            out.append((box, kind))
    return out


def _tinted_boxes(arr, ink, pt):
    """Boxes to write in that no line surrounds, in a picture of a page:
    tinted ones on white paper, white ones on a tinted ground. Each side is
    where the brightness changes, the same way on opposite sides, and
    something is printed beside, over or under the box to say what it's for."""
    import numpy as np

    grey = arr.astype(np.int16)
    # (Over two pixels: edges are blurred.)
    down, along = grey[2:] - grey[:-2], np.ascontiguousarray((grey[:, 2:] - grey[:, :-2]).T)
    out = []
    for sign in (1, -1):  # (lighter than its surroundings; darker)
        tops, bottoms = (_segments(_runs_np(k * sign * down >= 12, 24 * pt)) for k in (1, -1))
        lefts, rights = (_segments(_runs_np(k * sign * along >= 12, 8 * pt)) for k in (1, -1))
        for top, a, b, *_rest in tops:
            left = next((v for v in lefts if abs(v[0] - a) <= 1.5 * pt and abs(v[1] - top) <= 1.5 * pt), None)
            right = left and next((v for v in rights if abs(v[0] - b) <= 1.5 * pt and abs(v[1] - top) <= 1.5 * pt
                                   and abs(v[2] - left[2]) <= 1.5 * pt), None)
            if not right or not any(abs(f[0] - left[2]) <= 1.5 * pt and abs(f[1] - a) <= 2 * pt
                                    and abs(f[2] - b) <= 2 * pt for f in bottoms):
                continue
            x0, y0, x1, y1 = box = (a + 1, int(top) + 1, b, int(left[2]))
            inside = grey[y0 + 2:y1 - 2, x0 + 2:x1 - 2]
            if y1 - y0 > 160 * pt or not inside.size or inside.min() < 170 or inside.max() - inside.min() > 24:
                continue
            near = ((x0 - 60 * pt, y0, x0 - 2, y1), (x0, y0 - 14 * pt, x1, y0 - 3), (x0, y1 + 3, x1, y1 + 14 * pt))
            # (In a column of them, the first one's caption is for all.)
            if any(ink.count(n) >= 8 for n in near) or any(
                    abs(o[0] - x0) <= pt and abs(o[2] - x1) <= pt and 0 <= y0 - o[3] <= 30 * pt for o in out):
                out.append(box)
    return out


def _slots(arr, pt):
    """Rows of three or more slots for a letter or digit each, white on a
    tinted ground or tinted on white paper: one box to write in per row."""
    import numpy as np

    grey = np.ascontiguousarray(arr.T).astype(np.int16)
    step = grey[2:] - grey[:-2]  # (over two pixels: edges are blurred)
    lighter, darker = (_segments(_runs_np(k * step >= 12, 8 * pt)) for k in (1, -1))
    slots = []
    for lefts, rights, least in ((lighter, darker, 225), (darker, lighter, 195)):
        for x, y0, y1, *_rest in lefts:
            if y1 - y0 > 30 * pt:
                continue
            end = next((r[0] for r in rights if 5 * pt <= r[0] - x <= 22 * pt
                        and abs(r[1] - y0) <= 1.5 * pt and abs(r[2] - y1) <= 1.5 * pt), None)
            if end is None:
                continue
            inside = arr[y0 + 2:y1 - 2, int(x) + 3:int(end) - 1]
            if inside.size and inside.min() >= least and int(inside.max()) - inside.min() <= 24:
                slots.append((x + 1, y0, end + 1, y1))
    rows = []

    def follows(slot, last, missed):
        gap = slot[0] - last[2]
        if abs(last[1] - slot[1]) > 1.5 * pt or abs(last[3] - slot[3]) > 1.5 * pt or gap <= 0:
            return False
        return gap <= 2.5 * pt or gap <= min(5 * pt, 0.6 * (slot[2] - slot[0])) + missed * (slot[2] - slot[0]) \
            and arr[slot[1] + 2:slot[3] - 2, int(last[2]):int(slot[0])].min() >= 190

    for slot in sorted(slots):
        row = next((r for r in rows if follows(slot, r[-1], len(r) > 1)), None)
        if row is None:
            rows.append([slot])
        else:
            row.append(slot)
    # (A single one at either end can be missing: its outer side is the paper's.)
    return [(r[0][0], r[0][1], r[-1][2], r[0][3]) for r in rows if len(r) >= 3]


def _tables(cells):
    """The cells in groups that hang together, as tables do."""
    corners, parent = {}, list(range(len(cells)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (x0, y0, x1, y1) in enumerate(cells):
        for x in (x0, x1):
            for y in (y0, y1):
                for key in ((round(x / 6) + dx, round(y / 6) + dy) for dx in (0, 1) for dy in (0, 1)):
                    parent[root(i)] = root(corners.setdefault(key, i))
    groups = {}
    for i, cell in enumerate(cells):
        groups.setdefault(root(i), []).append(cell)
    return list(groups.values())


def _not_to_fill_in(cells, curves, ink, pt):
    """The cells that aren't places to write in, empty as they may be: the
    grid of a chart (a curve winds through it), and the gaps in a table's
    column whose other cells are filled in."""
    out = set()
    for table in _tables(cells):
        x0, y0 = min(c[0] for c in table), min(c[1] for c in table)
        x1, y1 = max(c[2] for c in table), max(c[3] for c in table)
        inside = [k for k in curves if k[0] >= x0 - 9 and k[1] >= y0 - 9 and k[2] <= x1 + 9 and k[3] <= y1 + 9]
        if len(table) >= 6 and sum(k[4] for k in inside) >= 12 \
                and max(k[2] for k in inside) - min(k[0] for k in inside) >= 0.3 * (x1 - x0):
            out.update(table)
            continue
        columns, gaps = {}, []
        for c in table:
            if c[2] - c[0] >= 24 * pt and c[3] - c[1] >= 8 * pt:
                columns.setdefault((round(c[0] / (2 * pt)), round(c[2] / (2 * pt))), []).append(c)
        columns = [sorted(column, key=lambda c: c[1]) for column in columns.values() if len(column) >= 6]
        for column in columns:
            empty = [ink.empty((c[0] + 3, c[1] + 3, c[2] - 3, c[3] - 3), specks=3) for c in column]
            last = max((i for i, e in enumerate(empty) if not e), default=-1)
            if last >= 5 and sum(empty[:last]) <= 0.3 * last:  # (what follows the last one is for more)
                gaps.append([c for c, e in zip(column[:last], empty) if e])
        # (In a form it's the column of the questions alone that is filled.)
        if len(gaps) >= max(3, 0.6 * len(columns)):
            out.update(c for column in gaps for c in column)
    return out


def _tall_for_another(cell, cells_by_row, ink, pt):
    """Whether a cell only has free space under its text because the text of
    another cell in its row takes more lines: that one is full."""
    key = round(cell[1] / (4 * pt))
    for other in (c for k in (key - 1, key, key + 1) for c in cells_by_row.get(k, ())):
        if other == cell or abs(other[1] - cell[1]) > 2 * pt or abs(other[3] - cell[3]) > 2 * pt:
            continue
        inner = (other[0] + 3, other[1] + 3, other[2] - 3, other[3] - 3)
        rows = ink.rows(inner)
        written = [i for i, c in enumerate(rows) if c > 1]
        # (Two lines of text or more, down to the foot of the cell.)
        if written and len(rows) - written[-1] <= 7 * pt and written[0] <= 9 * pt and len(rows) >= 18 * pt \
                and len(_empty_runs(rows, 1)) >= 2:
            return True
    return False


def _printed_alike(cells, ink, pt):
    """Cells of a column that all hold the same little thing ("$" and ".00",
    "%", "@"): it's printed there for what will be written beside it. With
    the free place of each: {cell: box}."""
    columns, out = {}, {}
    for c in cells:
        if c[2] - c[0] >= 30 * pt and 9 * pt <= c[3] - c[1] <= 40 * pt:
            columns.setdefault((round(c[0] / (2 * pt)), round(c[2] / (2 * pt))), []).append(c)
    for column in columns.values():
        if len(column) < 3:
            continue
        kinds = {}
        for c in column:
            inner = (c[0] + 3, c[1] + 3, c[2] - 3, c[3] - 3)
            cols = ink.columns(inner)
            marks = [i for i, n in enumerate(cols) if n]
            free = max(_empty_runs(cols, 24 * pt), key=lambda r: r[1] - r[0], default=None)
            if marks and free and len(marks) <= 24 * pt:
                # (Its right end is what counts: only the first row may have the "$".)
                after = sum(cols[free[1]:])
                kinds.setdefault((round((len(cols) - free[1]) / pt), round(after / (2.5 * pt))), []).append((c, free))
        for (width, after), found in kinds.items():
            if len(found) >= max(3, 0.5 * len(column)) and after and width <= 24:
                out.update((c, (c[0] + 3 + a + (pt if a else 0), c[1] + 2, c[0] + 3 + b - pt, c[3] - 2))
                           for c, (a, b) in found)
    return out


def _is_paper(arr, box):
    """Whether the ground of a box is something to write on: light and even,
    not a photo, a heading's bar or the inside of a white letter on it."""
    import numpy as np

    x0, y0, x1, y1 = (max(int(v), 0) for v in box)
    ground = arr[y0:y1, x0:x1]
    if ground.size < 4:
        return True
    low, middle, high = np.percentile(ground, (15, 50, 85))
    return bool(middle >= 195 and high - low <= 40)


def _in_rows(cells, pt):
    """The cells in rows of three or more that touch, as boxes for single
    letters and digits do."""
    after, by_left = {}, {}
    for c in cells:
        by_left.setdefault(int(c[0] // (4 * pt)), []).append(c)
    for a in cells:
        key = int(a[2] // (4 * pt))
        for b in (c for k in (key - 1, key, key + 1) for c in by_left.get(k, ())):
            if abs(a[2] - b[0]) <= 3 * pt and abs(a[1] - b[1]) <= pt and abs(a[3] - b[3]) <= pt:
                after[a] = b
    out = set()
    for a, b in after.items():
        if b in after:
            out |= {a, b, after[b]}
    return out


def _same_box(a, b):
    """Whether two boxes are about the same one, not just one in the other."""
    return overlap(a, b) > 0.6 and all(
        0.6 <= (a[k + 2] - a[k]) / max(b[k + 2] - b[k], 1) <= 1.7 for k in (0, 1))


def _square_corners(dark, cell):
    """Whether lines meet in all four corners of a traced cell."""
    return all(dark[max(y - 2, 0):y + 3, max(x - 2, 0):x + 3].sum() >= 5
               for x in (round(cell[0]), round(cell[2])) for y in (round(cell[1]), round(cell[3])))


def _reading_turn(page, chars):
    """The way to turn the page so its text reads across, plus the words at
    that turn so the caller doesn't recompute them."""
    own = page.get_rotation() % 360
    cropbox = page.get_cropbox()
    own_words = _words(chars, _transform(page, own)[0], cropbox=cropbox, turn=own)
    own_score = sum(len(w[4]) for w in own_words if len(w[4]) >= 3)
    alnum = sum(1 for ch, _ in chars if ch is not None and ch.isalnum())
    if alnum == 0 or own_score >= 0.65 * alnum:
        return own, own_words
    best, best_words, best_score = own, own_words, own_score
    for turn in (0, 90, 180, 270):
        if turn == own:
            continue
        words = _words(chars, _transform(page, turn)[0], cropbox=cropbox, turn=turn)
        score = sum(len(w[4]) for w in words if len(w[4]) >= 3)
        if score > best_score * 1.5 + 10:
            best, best_words, best_score = turn, words, score
    return best, best_words


# The reader's quick look at a file it has just opened (nobody asked): pages
# that can't be a form to fill in aren't traced at all. A drawing sheet is
# far bigger than any form, and a page with this many straight strokes is a
# drawing or a dense table of figures; tracing either takes a minute or more.
QUICK_MAX_SIDE = 1500      # points: just over the long side of A3 and Tabloid
QUICK_MAX_STROKES = 12000


def _without_pictures(arr, pictures, printed, lines_known=False):
    """The page with its photos and screenshots painted white, to look for
    lines and shapes in: the edges in a picture are not boxes to write in
    (found on Windows: a brochure and a software guide were offered "Make it
    fillable" for boxes inside their pictures). A picture filling most of
    a page with no text of its own to read is its scan, and is left alone;
    a cover photo behind printed text is not, unless the page's lines are
    known without looking (``lines_known``): what is drawn over it counts."""
    height, width = arr.shape
    out = arr
    for left, top, right, bottom in pictures:
        x0, y0 = max(int(left), 0), max(int(top), 0)
        x1, y1 = min(int(right + 0.5), width), min(int(bottom + 0.5), height)
        if x1 <= x0 or y1 <= y0:
            continue
        if (lines_known or not printed) and (x1 - x0) * (y1 - y0) >= 0.6 * width * height:
            continue  # the page's own scan, or its background
        if out is arr:
            out = arr.copy()
        out[y0:y1, x0:x1] = 255
    return out


def _visible(line, arr, scale):
    """What shows of a line (as drawn in the file) in a picture of the page,
    ``scale`` times the line's coordinates; None when nothing does."""
    import numpy as np

    height, width = arr.shape
    _at, a, b, _t, lo, hi = line
    x0, x1 = max(int(a * scale), 0), min(int(b * scale + 0.5), width)
    y0, y1 = max(int(lo * scale) - 1, 0), min(int(hi * scale + 0.5) + 1, height)
    if x1 - x0 < 2 or y1 <= y0:
        return None
    here = arr[y0:y1, x0:x1].min(axis=0)
    # (Darker than one side of it is enough: it can be the edge of a shaded box.)
    near = np.maximum(arr[max(y0 - 2, 0), x0:x1], arr[min(y1 + 1, height - 1), x0:x1])
    shown = np.flatnonzero((here < 200) | (here.astype(np.int16) < near.astype(np.int16) - 6))
    if len(shown) < 0.15 * (x1 - x0):
        return None
    first, last = (x0 + int(shown[0])) / scale, (x0 + int(shown[-1]) + 1) / scale
    if first - a <= 3 * SCALE and b - last <= 3 * SCALE:
        return line
    return (line[0], max(a, first), min(b, last), *line[3:])


def _visible_lines(flat, upright, arr, scale, closer):
    """The lines that show on the page: not those clipped away or painted
    over since. A thin one can be missing just because the page is drawn
    small, so ``closer()`` (the page at twice the size, or None) is asked too."""
    big = []

    def look(line, turned):
        seen = _visible(line, arr.T if turned else arr, scale)
        if seen == line:
            return line
        if not big:
            big.append(closer())
        if big[0] is None:
            return line
        again = _visible(line, big[0].T if turned else big[0], 2 * scale)
        return max((x for x in (seen, again) if x), key=lambda x: x[2] - x[1], default=None)

    return [[x for x in (look(line, turned) for line in lines) if x]
            for lines, turned in ((flat, False), (upright, True))]


class _BlankCells:
    """The empty cell beside or under a table's cell that it names, if any."""

    def __init__(self, cells, ink, tol=4):
        self.tol, self.ink, self.by_left, self.seen = tol, ink, {}, {}
        for c in cells:
            self.by_left.setdefault(round(c[0]) // 8, []).append(c)

    def right_of(self, cell):
        for key in range(round(cell[2]) // 8 - 1, round(cell[2]) // 8 + 3):
            for c in self.by_left.get(key, ()):
                if -self.tol <= c[0] - cell[2] <= 6 * SCALE and abs(c[1] - cell[1]) <= self.tol \
                        and abs(c[3] - cell[3]) <= self.tol and c[2] - c[0] > 24 * SCALE:
                    if c not in self.seen:
                        self.seen[c] = self.ink.empty((c[0] + 3, c[1] + 3, c[2] - 3, c[3] - 3), specks=3)
                    if self.seen[c]:
                        return c
        return None

    def under(self, cell, arr):
        """The white box right under a tinted strip with its caption."""
        import numpy as np

        def ground(c):
            return float(np.median(arr[int(c[1]) + 3:int(c[3]) - 2, int(c[0]) + 3:int(c[2]) - 2]))

        for key in range(round(cell[0]) // 8 - 1, round(cell[0]) // 8 + 2):
            for c in self.by_left.get(key, ()):
                if abs(c[0] - cell[0]) <= self.tol and abs(c[2] - cell[2]) <= self.tol \
                        and abs(c[1] - cell[3]) <= self.tol and c[3] - c[1] >= 9 * SCALE \
                        and self.ink.empty((c[0] + 3, c[1] + 3, c[2] - 3, c[3] - 3), specks=3) \
                        and ground(c) >= ground(cell) + 4:
                    return c
        return None


def _table_rules(lines, words, pt):
    """The lines that rule off the rows of a table without upright lines:
    texts in three or more columns stand on them, and hardly any asks for
    something ("Name:"). With one, all others of the same table count."""
    def columns(line):
        groups = []
        for w in sorted((w for w in words.band(line[0] - 13 * pt, line[0] + pt)
                         if w[0] >= line[1] - 4 * pt and w[2] <= line[2] + 4 * pt), key=lambda w: w[0]):
            if set(w[4]) <= set("_.…"):
                return []
            if groups and w[0] - groups[-1][1] < 10 * pt:
                groups[-1] = (groups[-1][0], max(groups[-1][1], w[2]), w[4])
            else:
                groups.append((w[0], w[2], w[4]))
        return groups

    ends = {}
    for line in lines:
        if line[2] - line[1] >= 150 * pt:
            ends.setdefault((round(line[1] / (4 * pt)), round(line[2] / (4 * pt))), []).append(line)
    out = set()
    for family in ends.values():
        if len(family) < 2:
            continue
        rows = [columns(line) for line in family]
        full = [row for row in rows if len(row) >= 3 and sum(g[2].endswith((":", "?")) for g in row) <= len(row) / 3]
        if len(full) >= max(2, 0.4 * len(rows)):  # (empty lines are to be written on)
            out.update(family)
    return out


def _is_note_rule(words, x0, x1, y, page_w, page_h, pt):
    """Whether a short line only sets off the footnotes under it ("1 See...")."""
    if x1 - x0 > 0.45 * page_w or y < 0.5 * page_h:
        return False
    under = [w for w in words.band(y + pt, y + 20 * pt) if w[0] >= x0 - 6 * pt]
    first = min(under, key=lambda w: (round((w[1] - y) / (8 * pt)), w[0]), default=None)
    if first is None or abs(first[0] - x0) > 8 * pt \
            or not re.match(r"(\d{1,3}|[*†‡§]+|[¹²³⁴⁵⁶⁷⁸⁹⁰]+)(?![\d.,/)])", first[4]):
        return False
    # "*Signature of applicant" says what to write on the line: a few words that end where the line does.
    said = [w for w in under if abs((w[1] + w[3]) - (first[1] + first[3])) <= 12 * pt]
    caption = " ".join(w[4] for w in sorted(said, key=lambda w: w[0]))
    return not (max(w[2] for w in said) <= x1 + 6 * pt and len(said) <= 8 and not caption.endswith((".", ";"))
                and CAPTION.search(caption))


def _digit_marks(ink, inner, pt, widest=None):
    """Whether all there is in a box are short upright marks between the
    places for single letters or digits, standing on its lower side.
    ``widest``: with two marks at least, and places no wider than this."""
    cols = ink.columns(inner)
    marks, start = [], None
    for i, c in enumerate(cols + [0]):
        if c > 1 and start is None:
            start = i
        elif c <= 1 and start is not None:
            marks.append((start, i))
            start = None
    marks = [m for m in marks if m[1] > 2 * pt and m[0] < len(cols) - 2 * pt]  # (its ends may be marked as well)
    if not marks or any(b - a > 1.5 * pt for a, b in marks):
        return False
    x0, _y0, _x1, y1 = inner
    if any(ink.count((x0 + a, y1 - 2 * pt, x0 + b, y1)) < pt for a, b in marks):
        return False
    edges = [0] + [(a + b) / 2 for a, b in marks] + [len(cols)]
    steps = [b - a for a, b in zip(edges, edges[1:])]
    if widest is not None and (len(marks) < 2 or max(steps) > widest):
        return False
    return min(steps) >= (6 if len(marks) < 4 else 4.5) * pt and max(steps) <= 1.6 * min(steps)


def _beside_text(ink, x0, x1, top, bottom, pt):
    """Whether something is printed just left or right of a short line and
    stands on it: a blank to fill in ("on ___ day of", "__/__"), not a dash
    (its text hangs below it) or a stroke of a drawing."""
    reach = 10 * pt
    if not ink.empty((x0, bottom + 2, x1, bottom + 3 * pt), specks=2):
        return False  # the top of a letter
    return any(_text_at(ink, a, b, top, bottom, pt)
               for a, b in ((x0 - reach, x0 - 1), (x1 + 1, x1 + reach)))


def _text_at(ink, a, b, top, bottom, pt):
    """Whether something the height of a line of text stands on the level of
    a line (its top and bottom rows given) between columns a and b."""
    filled = [i for i, c in enumerate(ink.rows((a, top - 14 * pt, b, bottom + 6 * pt))) if c]
    return bool(filled) and 4 * pt <= filled[-1] - filled[0] + 1 <= 16 * pt \
        and abs(filled[-1] - 14 * pt) <= 4 * pt


def _free_stretches(ink, band, least, pt):
    """The empty stretches of the band above a line, as (start, end, its
    parts without the specks of dust in it). A mark as tall as a letter
    isn't dust, however thin: the divider between two blanks."""
    x0, y0, _x1, y1 = band
    cols = ink.columns(band)
    out = []
    for a, b in _empty_runs(cols, least, specks=1, bridge=2 * pt):
        free = _empty_runs(cols[a:b], 1, specks=1)
        groups = [[free[0]]]
        for part in free[1:]:
            rows = [i for i, c in enumerate(ink.rows((x0 + a + groups[-1][-1][1], y0, x0 + a + part[0], y1))) if c]
            if rows and rows[-1] - rows[0] + 1 > 3 * pt:
                groups.append([part])
            else:
                groups[-1].append(part)
        out += [(a + g[0][0], a + g[-1][1], [(a + p, a + q) for p, q in g])
                for g in groups if g[-1][1] - g[0][0] >= least]
    return out


def _starts_a_blank(text, mode):
    """Whether the little there is at the left of a cell comes before what is
    to be filled in ("$"), rather than being what the cell holds ("12",
    "No"). A scan has no text to tell by."""
    return mode == "scan" or not any(ch.isalnum() for ch in text)


def _ends_in_colon(ink, x0, x1, y0, y1, pt):
    """Whether what is printed between x0 and x1 ends with a colon: two dots
    over each other. (A scan has no text to tell by.)"""
    cols = ink.columns((x0, y0, x1, y1))
    end = len(cols)
    while end and not cols[end - 1]:
        end -= 1
    start = end
    while start and cols[start - 1]:
        start -= 1
    if not 0 < end - start <= 2.5 * pt or start < 2:
        return False
    rows = ink.rows((x0 + start, y0, x0 + end, y1))
    dots = [(a, b) for a, b in _empty_runs([0 if c else 9 for c in rows], 1)]
    return len(dots) == 2 and all(b - a <= 2.5 * pt for a, b in dots) \
        and pt <= dots[1][0] - dots[0][1] <= 6 * pt


def _free_after_labels(ink, inner, pt, mode, words):
    """The places to write in between the labels of a cell that holds more
    than one: "Address: ______ City: ______", without the lines. As boxes
    from the end of a label to the start of the next one."""
    x0, y0, x1, y1 = inner
    if y1 - y0 > 30 * pt:
        return []
    out = []
    for a, b in _empty_runs(ink.columns(inner), 24 * pt):
        if a < 3 * pt or x0 + b >= x1 - 2:
            continue
        if mode == "scan":
            named = _ends_in_colon(ink, x0, x0 + a, y0, y1, pt)
        else:
            before = [w for w in words.band(y0, y1) if w[0] >= x0 - 2 * pt and w[2] <= x0 + a + 2 * pt]
            named = bool(before) and max(before, key=lambda w: w[2])[4].endswith(":")
        if named:
            out.append((x0 + a + 2 * pt, y0 - 1, x0 + b - 2 * pt, y1 + 1))
    return out


def _form_rows(cells, pt):
    """The cells of form grids: tables whose rows are divided differently
    from one to the next, as the lines of a form are. (A table of values
    has the same columns from top to bottom.)"""
    return set().union(*(_uneven_rows(table, pt) for table in _tables(cells))) if cells else set()


def _uneven_rows(cells, pt):
    rows = {}
    for c in cells:
        if c[2] - c[0] >= 12 * pt and c[3] - c[1] >= 8 * pt:
            rows.setdefault((round(c[1] / (2 * pt)), round(c[3] / (2 * pt))), []).append(c)
    rows = sorted(rows.values(), key=lambda row: row[0][1])
    out = set()

    def inner_sides(row):
        left, right = min(c[0] for c in row), max(c[2] for c in row)
        return {round(x) for c in row for x in (c[0], c[2]) if left + 3 * pt < x < right - 3 * pt}

    def same(a, b):
        return len(a) == len(b) and all(abs(p - q) <= 3 * pt for p, q in zip(sorted(a), sorted(b)))

    run = []
    for row in rows + [None]:
        if row and run and abs(row[0][1] - run[-1][0][3]) <= 3 * pt \
                and abs(min(c[0] for c in row) - min(c[0] for c in run[-1])) <= 6 * pt:
            run.append(row)
            continue
        if len(run) >= 4:
            sides = [inner_sides(r) for r in run]
            kinds = []
            for one in sides:
                if one and not any(same(one, k) for k in kinds):
                    kinds.append(one)
            if len(kinds) >= max(3, 0.3 * len(run)):
                out.update(c for r in run for c in r)
        run = [row] if row else []
    return out


def _on_letters(ink, x0, x1, bottom, pt):
    """Whether a traced line is the tops of large letters run together."""
    cols = ink.columns((x0, bottom + 2, x1, bottom + 1 + 1.5 * pt))
    return sum(1 for c in cols if c) > 0.25 * (x1 - x0)


def _merge_comb_boxes(square_cells, words, pt):
    """Merge horizontal runs of 3+ edge-touching identical-height empty square
    cells (e.g. ZIP code, SSN, Date character boxes) into a single text field;
    keep standalone or spaced-apart square boxes as checkboxes."""
    if len(square_cells) < 3:
        return [((x0 + 1, y0 + 1, x1 - 1, y1 - 1), "checkbox") for x0, y0, x1, y1 in square_cells]
    ordered = sorted(square_cells, key=lambda c: (round(c[1] / (4 * pt)), c[0]))
    runs = []
    for cell in ordered:
        x0, y0, x1, y1 = cell
        cw = x1 - x0
        placed = False
        for run in runs:
            px0, py0, px1, py1 = run[-1]
            pw = px1 - px0
            if (abs(y0 - py0) <= 2 * pt and abs(y1 - py1) <= 2 * pt
                    and -2 * pt <= x0 - px1 <= 3 * pt
                    and abs(cw - pw) <= max(3 * pt, 0.25 * max(cw, pw))):
                # Ensure no text sits between the two boxes
                gap_has_text = any(
                    w[2] > px1 and w[0] < x0 and w[3] > min(y0, py0) and w[1] < max(y1, py1)
                    for w in words
                )
                if not gap_has_text:
                    run.append(cell)
                    placed = True
                    break
        if not placed:
            runs.append([cell])
    # Boxes to tick stand under each other, row after row, below a heading for
    # each column or beside a question; boxes for letters come one row at a
    # time, or without headings (a name over two rows).
    def columns(run):
        return [((c[0] + c[2]) / 2) for c in run]

    def headed(run):
        """Whether there is a word or number over each box, in its width."""
        top, high = min(c[1] for c in run), run[0][3] - run[0][1]
        over = [w for w in words if top - 1.6 * high < w[1] and w[3] <= top + 2 * pt]
        if over and all(w[4].upper() in "DMYJAT" for w in over):  # (a date: DD MM YY)
            return False
        return all(any(c[0] - 2 * pt <= (w[0] + w[2]) / 2 <= c[2] + 2 * pt and w[2] - w[0] <= 1.3 * (c[2] - c[0])
                       for w in over) for c in run)

    def beneath(run, other):
        """Whether two rows have their boxes in the same columns, close by."""
        gap = min(abs(run[0][1] - other[0][3]), abs(other[0][1] - run[0][3]))
        return (run is not other and len(run) == len(other) and gap <= 1.5 * (run[0][3] - run[0][1])
                and all(abs(a - b) <= 2 * pt for a, b in zip(columns(run), columns(other))))

    rows = [run for run in runs if len(run) >= 3]
    ticks = [run for run in rows if headed(run) and any(beneath(run, other) for other in rows)]
    for _ in rows:  # (and the rows below those)
        more = [run for run in rows if run not in ticks and any(beneath(run, other) for other in ticks)]
        if not more:
            break
        ticks += more
    out = []
    for run in runs:
        if len(run) >= 3 and run not in ticks:
            fx0 = min(c[0] for c in run) + 2
            fy0 = min(c[1] for c in run) + 2
            fx1 = max(c[2] for c in run) - 2
            fy1 = max(c[3] for c in run) - 2
            out.append(((fx0, fy0, fx1, fy1), "text"))
        else:
            for x0, y0, x1, y1 in run:
                out.append(((x0 + 1, y0 + 1, x1 - 1, y1 - 1), "checkbox"))
    return out


def _line_field_span(words, fx0, fx1, ltop, lbottom, clear, page_h, pt):
    """Vertical pixel span ``(y0, y1)`` for a single-line text field on a
    horizontal line. Aligns to adjacent same-row label text when present so
    vertically-centered typed text sits on the line and matches the rest of
    the row; otherwise uses a natural single-line height resting on the line
    with descender room below it."""
    top = ltop - 1
    row = _row_words(words, ltop - 16 * pt, lbottom + 4 * pt)
    left_parts = []
    for w in row:
        if w[3] - w[1] > 24 * pt or w[0] >= fx0 - 2:
            continue
        chars = [box for ch, box in zip(w[4], w[5])
                 if box[2] <= fx0 + 2 * pt and ch not in "_.…·"]
        if chars:
            left_parts.append((chars[0][0], chars[-1][2], chars))
    adj_boxes = []
    cursor = fx0
    for wx0, wx1, chars in sorted(left_parts, key=lambda p: -p[1]):
        gap = cursor - wx1
        if gap > (40 * pt if not adj_boxes else 16 * pt):
            break
        adj_boxes.extend(chars)
        cursor = wx0
    if not adj_boxes:
        cursor = fx1
        for w in sorted((w for w in row if w[3] - w[1] <= 24 * pt and w[0] >= fx1 - 2),
                        key=lambda w: w[0]):
            gap = w[0] - cursor
            if gap > (40 * pt if not adj_boxes else 16 * pt):
                break
            chars = [box for ch, box in zip(w[4], w[5]) if ch not in "_.…·"]
            if chars:
                adj_boxes.extend(chars)
                cursor = w[2]
    if adj_boxes:
        ly0 = min(b[1] for b in adj_boxes)
        ly1 = max(b[3] for b in adj_boxes)
        lh = max(ly1 - ly0, 6 * pt)
        pad = max(1.5 * pt, lh * 0.18)
        y0 = max(top - clear + pt, ltop - 22 * pt, ly0 - pad)
        y1 = min(page_h, max(lbottom + 1.5 * pt, ly1 + pad))
        if y1 - y0 < 8 * pt:
            y0 = max(top - clear + pt, y1 - max(lh + 2 * pad, 11 * pt))
        return y0, y1
    y0 = top - min(clear, 13 * pt) + pt
    y1 = min(page_h, lbottom + 1.5 * pt)
    return y0, y1


def _drawn(page, scale, turn):
    """The page as a grayscale numpy array; None when that would be too large."""
    width, height = page.get_size()
    if abs(width * height) * scale * scale > core.MAX_RENDER_PIXELS:
        return None
    bitmap = page.render(scale=scale, grayscale=True, rotation=turn)
    try:
        arr = bitmap.to_numpy()
        return (arr[:, :, 0] if arr.ndim == 3 else arr).copy()
    finally:
        bitmap.close()


def _levelled(arr, words, to_pdf):
    """A scan that lies askew, straightened, with its words and the way back
    to the page: only lines that run level can be told from letters."""
    import math

    import numpy as np
    from PIL import Image

    from pdfmanager import pagephoto

    image = Image.fromarray(arr)
    angle = pagephoto.skew_angle(image)
    if not angle:
        return arr, words, to_pdf
    level = np.asarray(pagephoto.straighten(image, angle))
    cx, cy = arr.shape[1] / 2, arr.shape[0] / 2
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def moved(box, sign):
        """A box around the point where its middle goes."""
        x, y = (box[0] + box[2]) / 2 - cx, (box[1] + box[3]) / 2 - cy
        dx = cx + x * cos + sign * y * sin - (box[0] + box[2]) / 2
        dy = cy + y * cos - sign * x * sin - (box[1] + box[3]) / 2
        return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy

    words = [[*moved(w[:4], 1), w[4], [moved(box, 1) for box in w[5]]] for w in words]
    return level, words, lambda *box: to_pdf(*moved(box, -1))


def _extract_page(page, textpage, quick=False):
    """Extract PDFium page data (text, vector paths, and grayscale numpy array)
    under PDFIUM_LOCK so pure-CPU analysis can run concurrently off-lock."""
    core.show_whole_page(page)
    if quick and max(page.get_size()) > QUICK_MAX_SIDE:
        return None
    width, height = page.get_size()
    if abs(width * height) * SCALE * SCALE > core.MAX_RENDER_PIXELS:
        return None  # a poster or a sheet metres wide: not a form, and too big to trace
    chars_raw = _chars(textpage)
    turn, words = _reading_turn(page, chars_raw)
    to_px, to_pdf = _transform(page, turn)
    pt = SCALE
    extra = (turn - page.get_rotation()) % 360
    cx0, cy0, cx1, cy1 = page.get_cropbox()
    p0x, p0y = to_px(cx0, cy0)
    p1x, p1y = to_px(cx1, cy1)
    page_w = max(1, round(abs(p1x - p0x)))
    page_h = max(1, round(abs(p1y - p0y)))

    seen = {"pictures": (), "printed": False, "lines": None, "curves": ()}
    vec = _vector_lines(page, to_px, 5 * pt, page_w, page_h, quick=quick, seen=seen, max_strokes=QUICK_MAX_STROKES)
    if vec is not None:
        flat, upright, shaded, too_many = vec
        if too_many:
            return None
        chars = [(box, ch) for w in words for ch, box in zip(w[4], w[5])]
        underscores = _underscore_lines(chars, pt)
        if underscores:
            flat = sorted(list(flat) + underscores)
        dotted = _dot_leaders(chars, pt)
        arr = shapes = None
        if flat or upright or dotted or shaded or not quick:
            # (A tick box is 8 points wide: at 72 dpi its shape is gone.)
            scale = 1 if quick else SCALE
            arr = _drawn(page, scale, extra)
            flat, upright = _visible_lines(flat, upright, arr, scale / SCALE, lambda: _drawn(page, 2 * scale, extra))
            # (A cell with a logo in it isn't empty: only shapes are looked for without.)
            shapes = arr if quick else _without_pictures(arr, seen["pictures"], seen["printed"], lines_known=True)
        return ("vector", page_w, page_h, words, chars, flat, upright, dotted, shaded, arr, shapes, to_pdf, quick,
                seen["curves"])

    arr = _drawn(page, SCALE, extra)
    chars = [(box, ch) for w in words for ch, box in zip(w[4], w[5])]
    if seen["lines"] is None:
        if quick:
            arr = _without_pictures(arr, seen["pictures"], seen["printed"])
    elif (arr < 180).mean() > 0.5:  # not paper: a photo behind the page's text
        flat, upright, shaded, _too_many = seen["lines"]
        flat = sorted(list(flat) + _underscore_lines(chars, pt))
        if quick:
            arr = arr[::SCALE, ::SCALE].copy()
        return ("vector", page_w, page_h, words, chars, flat, upright, _dot_leaders(chars, pt), shaded, arr, arr, to_pdf, quick,
                seen["curves"])
    page_h, page_w = arr.shape
    if not quick:
        arr, words, to_pdf = _levelled(arr, words, to_pdf)
        chars = [(box, ch) for w in words for ch, box in zip(w[4], w[5])]
    return ("scan", page_w, page_h, words, chars, None, None, None, (), arr, arr, to_pdf, quick, ())


def _analyze_page(payload):
    """Pure-CPU page analysis (thread-safe, no PDFium calls)."""
    if payload is None:
        return []
    mode, page_w, page_h, words, chars, flat, upright, dotted, shaded, arr, shapes, to_pdf, quick, curves = payload
    pt = SCALE
    widx = _WordIndex(words)
    if mode == "vector":
        ink = _Ink(arr, coord_scale=1.0 / SCALE if quick else 1.0) if arr is not None else None
        slant = 0
    else:
        ink = _Ink(arr)
        flat, upright = _lines(arr, 6 * pt)
        if not quick:
            flat = sorted(flat + _pale_lines(arr, flat, 24 * pt))
            upright = sorted(upright + _pale_lines(arr, upright, 9 * pt, cross=True))
        if quick and len(flat) + len(upright) > QUICK_MAX_STROKES:
            return []
        dotted = _dot_leaders(chars, pt)
        if not quick:
            rules = _dotted_rules(arr, flat, pt)
            # (Dots that have run together aren't lines of their own.)
            flat = [f for f in flat if not any(
                abs(f[0] - r[0]) <= 2 * pt and r[1] - pt <= f[1] and f[2] <= r[2] + pt for r in rules)]
            dotted += rules
        slants = sorted((s[5] - s[4] + 1 - s[3]) / (s[2] - s[1]) for s in flat if s[2] - s[1] > 100 * pt)
        slant = slants[len(slants) // 2] if slants else 0

    found = []  # (box in pixels, kind)
    square_cells = []
    named = {}  # cell to write in -> the text of the cell that names it

    # Closed boxes: checkboxes, comb character boxes, and boxes or table cells to write in.
    marks = _tick_marks(shapes, chars, pt, (LINE, 140, 228) if mode == "scan" else (LINE, 228)) if arr is not None and not quick else []
    slots = _slots(arr, pt) if mode == "scan" and not quick else []
    if arr is not None and not quick:
        marks += [k for k in _tinted_marks(shapes, pt, marks) if not any(overlap(k[0], row) > 0.6 for row in slots)]
    used = {}
    edges = []
    if not quick and arr is not None and upright:
        edges = _bar_edges(shapes, flat, pt) + [
            (y, x0, x1, 1, y, y) for x0, y0, x1, y1 in shaded for y in (y0, y1) if _shade_ends(arr, x0, x1, y, pt)]
    if ink is not None and (flat or edges) and upright:
        cells = _cells(sorted(flat + edges) if edges else flat, upright)
        blank = _BlankCells(cells, ink)
        form_rows = _form_rows(cells, pt) if not quick else ()
        alike = _printed_alike(cells, ink, pt) if not quick else {}
        cells_by_row = {}
        for cell in cells:
            cells_by_row.setdefault(round(cell[1] / (4 * pt)), []).append(cell)
        no_place = _not_to_fill_in(cells, curves, ink, pt) if not quick else ()
        narrow = [c for c in cells if c[2] - c[0] < 12 * pt] if mode == "scan" and not quick else []
        # (A letter's strokes make one too, the inside of an O; a form's come in rows.)
        narrow = set(narrow) - set(_in_rows(narrow, pt))
        for cell in cells:
            x0, y0, x1, y1 = cell
            w, h = (x1 - x0) / pt, (y1 - y0) / pt
            if w < 5 or h < 5 or (w * h) * pt * pt > 0.4 * page_w * page_h:
                continue
            for i, (y, a, b, _t, ltop, lbottom) in enumerate(flat):
                if (ltop - 4 <= y0 <= lbottom + 4 or ltop - 4 <= y1 <= lbottom + 4) and a <= x1 and b >= x0:
                    used.setdefault(i, []).append((x0, x1))
            dx, dy = 3 + slant * (y1 - y0), 3 + slant * (x1 - x0)  # clear of its edges
            inner = (x0 + dx, y0 + dy, x1 - dx, y1 - dy)
            if w <= 24 and h <= 24 and 0.75 <= w / h <= 1.33:
                if w < 6 or h < 6 or cell in no_place:
                    continue
                # A tick box (or comb character box), unless it's a letter shaped like one (口).
                inside = [
                    ch for box, ch in chars
                    if box[2] > x0 and box[0] < x1 and box[3] > y0 and box[1] < y1 and overlap(box, cell) > 0.5
                ]
                if any(ch.isalnum() for ch in inside):
                    continue
                if ink.empty(inner, specks=1):
                    square_cells.append(cell)
                continue
            if h < 9 or (mode == "scan" and not quick and w < 24 and not _square_corners(arr < LINE, cell)):
                continue
            if cell in narrow or cell in no_place:
                continue
            if ink.empty(inner, specks=3):
                kind = "multiline" if h > 40 and w > 60 else "text"
                found.append(((x0 + 2, y0 + 2, x1 - 2, y1 - 2), kind))
                continue
            if not quick and 9 <= h <= 40 and _digit_marks(ink, inner, pt):
                found.append(((x0 + 2, y0 + 2, x1 - 2, y1 - 2), "text"))
                continue
            if cell in alike:
                found.append((alike[cell], "text"))
                continue
            caption = " ".join(
                wd[4] for wd in _in_reading_order(
                    wd for wd in widx.band(inner[1] - 20 * pt, inner[3] + 20 * pt)
                    if wd[2] > inner[0] and wd[0] < inner[2] and wd[3] > inner[1] and wd[1] < inner[3]
                    and overlap(wd[:4], inner) > 0.5)
            ).strip()
            # The cell beside it is the one to write in: this one names it.
            # (Unless it's as wide itself, with a place of its own to write in.)
            beside = blank.right_of(cell)
            if beside is not None and x1 - x0 < 0.8 * (beside[2] - beside[0]):
                named[beside] = _clean(caption)
                continue
            beneath = blank.under(cell, arr) if not quick and h <= 30 else None
            if beneath is not None:
                named[beneath] = _clean(caption)
                continue
            if not quick and any(k[0][2] <= x0 + 2 * pt and x0 - k[0][2] <= 8 * pt
                                 and k[0][1] < y1 and k[0][3] > y0 for k in marks):
                continue  # the text of a tick box in its own cell
            # Writing on part of it: a caption at the top or on the left.
            rows = ink.rows(inner)
            free_below = next((i for i, c in enumerate(reversed(rows)) if c > 1), len(rows))
            cols = ink.columns(inner)
            free_right = next((i for i, c in enumerate(reversed(cols)) if c > 1), len(cols))
            below = (x0 + 2, y1 - dy - free_below + 2 * pt, x1 - 2, y1 - 2)
            right = (x1 - dx - free_right + 3 * pt, y0 + 2, x1 - 2, y1 - 2)
            options = []
            free_above = next((i for i, c in enumerate(rows) if c > 1), len(rows))
            # (Text in the middle of its cell is a table's, not a caption.)
            if free_below >= 11 * pt and free_above <= 0.6 * free_below and (
                    quick or caption.endswith(":") or cell in form_rows
                    or not _tall_for_another(cell, cells_by_row, ink, pt)):
                options.append((below, "multiline" if free_below > 40 * pt and w > 60 else "text"))
            rowed = cell in form_rows and beside is None and not options \
                and len(rows) - free_below - free_above <= 16 * pt and not any(
                k[0][0] > x0 and k[0][2] < x1 and k[0][1] > y0 - 2 and k[0][3] < y1 + 2 for k in marks)
            if free_right >= (24 if rowed else 40) * pt and h >= 9 and (
                    caption.endswith(":") or rowed
                    or (mode == "scan" and not quick and _ends_in_colon(ink, *inner[::2], *inner[1::2], pt)) or (not quick and x1 - x0 - free_right <= 20 * pt
                                              and _starts_a_blank(caption, mode))):
                options.append((right, "multiline" if h > 40 and free_right > 60 * pt else "text"))
            if not quick:
                found += [(box, "text") for box in _free_after_labels(ink, inner, pt, mode, widx)]
            if beside is not None and not options:
                named[beside] = _clean(caption)
            elif options:
                found.append(max(options, key=lambda o: (o[0][2] - o[0][0]) * (o[0][3] - o[0][1])))

    if square_cells and not quick:
        outlines = arr < LINE
        if mode == "scan":  # (a letter's strokes can make a cell: the D of "Debit")
            square_cells = [c for c in square_cells if _square_corners(outlines, c)]
            boxes = [b for b, kind in marks if kind == "square"]
            rowed = _in_rows(square_cells, pt)
            square_cells = [c for c in square_cells if c in rowed or c[2] - c[0] >= 15 * pt
                            or any(_same_box(c, b) for b in boxes)]
    if square_cells:
        found.extend(_merge_comb_boxes(square_cells, words, pt))
    for box, kind in marks:
        if kind == "square" and not any(overlap(box, f[0]) > 0.3 for f in found
                                        if f[0][2] - f[0][0] <= 24 * pt or f[0][3] - f[0][1] <= 24 * pt):
            found.append((box, "checkbox"))

    # Lines to write on: the space above a line that isn't part of a box.
    leaders = _leads_to_text(dotted, widx, pt) if words and dotted else ()
    lines = list(flat) + [rule for rule in dotted if rule not in leaders]
    ruled = _table_rules(lines, widx, pt) if words and not quick else ()
    typed = set(_underscore_lines(chars, pt)) if mode == "vector" else ()
    if ink is not None and lines:
        for i, (y, x0, x1, t, ltop, lbottom) in enumerate(lines):
            if (quick and i in used) or x1 - x0 < (6 if lines[i] in typed else MIN_BLANK) * pt:
                continue
            if mode == "scan" and _on_letters(ink, x0, x1, lbottom, pt):
                continue
            short = x1 - x0 < MIN_LINE * pt
            if short and (quick or not _beside_text(ink, x0, x1, ltop, lbottom, pt)):
                continue
            if lines[i] in ruled or not quick and _is_note_rule(widx, x0, x1, y, page_w, page_h, pt):
                continue
            listed = False
            if x1 - x0 > 0.7 * page_w and not _clean(_join_leftwards(
                    _row_words(widx, y - 10 * pt, y + 4 * pt), x0 + 2 * pt, 40 * pt)) and not (
                    mode == "scan" and not quick and _text_at(ink, x0 - 40 * pt, x0 - 1, ltop, lbottom, pt)):
                # A long line with no "Label:" before it is a divider, unless
                # it's one of several lines to write on (a "Comments" area).
                near = [o for o in lines if 8 * pt <= abs(o[0] - y) <= 40 * pt and abs(o[1] - x0) <= 6 * pt
                        and abs(o[2] - x1) <= 6 * pt]
                if not near:
                    continue
                # With text standing on them they are the rules of a list: what
                # is to fill in is the rest of a row that starts with a label.
                # (A caption hangs right under the line it belongs to instead.)
                listed = not quick and not any(ink.count(
                    (x0 + 4, (o[0] + y) / 2, x1 - 4, max(o[0], y) - 3 * pt)) <= 0.05 * (x1 - x0) for o in near)
            top = ltop - 1
            band = (x0, top - 11 * pt, x1, top)
            if not quick and x1 - x0 >= 18 * pt and _digit_marks(ink, (x0, top - 6 * pt, x1, top), pt, 24 * pt):
                found.append(((x0, top - 12 * pt, x1, lbottom + pt), "text"))
                continue
            least = 0.8 * (x1 - x0) if short else 30 * pt
            for a, b, parts in _free_stretches(ink, band, least, pt):
                fx0, fx1 = x0 + a, x0 + b
                if listed and a < 4 * pt:
                    continue
                if _covered(used.get(i, ()), fx0, fx1) > 0.3 * (fx1 - fx0):
                    continue
                rows = [sum(n) for n in zip(*(ink.rows((x0 + p, top - 22 * pt, x0 + q, top)) for p, q in parts))]
                clear = next((n for n, c in enumerate(reversed(rows)) if c > 1), len(rows))
                if clear < (7.5 if mode == "scan" and not quick else 9) * pt:
                    continue
                fx0 = fx0 + 2 * pt if a else fx0
                box_x1 = fx1 - (2 * pt if b < x1 - x0 else 0)
                box_y0, box_y1 = _line_field_span(widx, fx0, box_x1, ltop, lbottom, clear, page_h, pt)
                found.append(((fx0, box_y0, box_x1, box_y1), "text"))

    # Borderless light-tinted / shaded input boxes (modern government/HR/SaaS PDFs).
    # Strict guards: must be empty of dark ink/text inside AND have a nearby label
    # so shaded headers, callouts, banners and decorative blocks never trigger.
    if ink is not None and shaded:
        for rx0, ry0, rx1, ry1 in sorted(shaded, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])):
            w, h = (rx1 - rx0) / pt, (ry1 - ry0) / pt
            if w < MIN_LINE or h < 10 or h > 160:
                continue
            if not quick and not (_shade_ends(arr, rx0, rx1, ry0, pt) and _shade_ends(arr, rx0, rx1, ry1, pt)):
                continue
            box = (rx0 + 2, ry0 + 2, rx1 - 2, ry1 - 2)
            if any(box[2] > f[0][0] and box[0] < f[0][2] and box[3] > f[0][1] and box[1] < f[0][3]
                   and overlap(box, f[0]) > 0.3 for f in found):
                continue
            inner = (rx0 + 3, ry0 + 3, rx1 - 3, ry1 - 3)
            if not ink.empty(inner, specks=3):
                # A question at the top of a large tinted box, the rest of it free.
                rows = ink.rows(inner)
                free = next((i for i, c in enumerate(reversed(rows)) if c > 1), 0)
                if not quick and w >= 100 and free >= 40 * pt and free >= 0.6 * len(rows):
                    found.append(((rx0 + 2, ry1 - free, rx1 - 2, ry1 - 2), "multiline"))
                continue
            has_text = any(
                wd[2] > inner[0] and wd[0] < inner[2] and wd[3] > inner[1] and wd[1] < inner[3]
                and overlap(wd[:4], inner) > 0.3
                for wd in widx.band(inner[1] - 6 * pt, inner[3] + 6 * pt)
            )
            if has_text:
                continue
            if not _label(widx, box, "text", pt):
                continue
            kind = "multiline" if h > 40 and w > 60 else "text"
            found.append((box, kind))

    if mode == "scan" and not quick:
        for box in slots + _tinted_boxes(arr, ink, pt):
            if not any(overlap(box, f[0]) > 0.3 for f in found):
                found.append((box, "multiline" if box[3] - box[1] > 40 * pt and box[2] - box[0] > 60 * pt else "text"))

    # Tick boxes and round buttons drawn as characters.
    for box in _glyph_boxes(words, BOX_GLYPHS):
        found.append((box, "checkbox"))
    circles = _glyph_boxes(words, CIRCLE_GLYPHS)
    circles += [box for box, kind in marks if kind == "circle"
                and not any(overlap(box, c) > 0.3 for c in circles)]

    if mode == "scan" and not quick:
        def within(box):  # a tick box, without its outline
            w, h = (box[2] - box[0]) / 4, (box[3] - box[1]) / 4
            return box[0] + w, box[1] + h, box[2] - w, box[3] - h

        found = [f for f in found if _is_paper(arr, within(f[0]) if f[1] == "checkbox" else f[0])]
        circles = [c for c in circles if _is_paper(arr, within(c))]

    # Fewest overlaps: smaller ones first (a box inside a frame wins).
    keep = []
    for box, kind in sorted(found, key=lambda f: (f[0][2] - f[0][0]) * (f[0][3] - f[0][1])):
        if (box[2] - box[0]) < 4 * pt or (box[3] - box[1]) < 4 * pt:
            continue
        bx0, by0, bx1, by1 = box
        if any(bx1 > k[0][0] and bx0 < k[0][2] and by1 > k[0][1] and by0 < k[0][3]
               and overlap(box, k[0]) > 0.3 for k in keep):
            continue
        keep.append((box, kind))

    fields = []
    for box, kind in keep:
        name = named.get((box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2)) or _label(widx, box, kind, pt)
        if kind in ("text", "multiline") and _is_signature(name) and box[2] - box[0] >= 60 * pt:
            kind = "signature"
        entry = {"box": box, "type": kind, "name": name}
        # (A shorter one is for the day, the month or the year alone.)
        if kind == "text" and name and box[2] - box[0] >= MIN_LINE * pt and _is_date(name):
            pattern = _date_pattern(name, _date_hint(widx, box, pt), page_w, page_h)
            if pattern:
                entry["format"], entry["date"] = "date", pattern
        fields.append(entry)
    fields += _radio_groups(circles, widx, pt, keep)

    out = []
    for f in sorted(fields, key=lambda f: (round(f["box"][1] / (6 * pt)), f["box"][0])):
        item = {"rect": [round(v, 1) for v in to_pdf(*f["box"])],
                "type": f["type"], "name": f["name"], "border": False}
        for key in ("value", "group", "format", "date"):
            if key in f:
                item[key] = f[key]
        out.append(item)
    return _quick_strict(out) if quick else out


def _detect_page(page, textpage, quick=False):
    return _analyze_page(_extract_page(page, textpage, quick=quick))


def _staircase(fields):
    """Indexes of boxes that are art, not fields: 3+ boxes one under another
    that share one side (within 1pt) while the other side moves by a steady
    step, as stripes drawn on a slant do. Only boxes with no label count: a
    row of fields whose left sides step along with the length of their
    labels ("Name:", "E-mail:", "Address:") is a form."""
    art = set()
    bare = [i for i, f in enumerate(fields) if not f["name"]]
    for same, other in ((2, 0), (0, 2)):
        ordered = sorted(bare, key=lambda i: fields[i]["rect"][same])
        clusters, cur = [], []
        for i in ordered:
            if cur and abs(fields[i]["rect"][same] - fields[cur[0]]["rect"][same]) > 1:
                clusters.append(cur)
                cur = []
            cur.append(i)
        if cur:
            clusters.append(cur)
        for group in clusters:
            group = sorted(group, key=lambda i: fields[i]["rect"][1])
            start = 0
            while start < len(group) - 2:
                end, steps = start + 1, []
                while end < len(group):
                    step = fields[group[end]]["rect"][other] - fields[group[end - 1]]["rect"][other]
                    mean = sum(steps) / len(steps) if steps else step
                    if abs(step) < 1 or step * mean < 0 or abs(step - mean) > max(2, 0.35 * abs(mean)):
                        break
                    steps.append(step)
                    end += 1
                if end - start >= 3:
                    art.update(group[start:end])
                    start = end
                else:
                    start += 1
    return art


def _quick_strict(fields):
    """The quick look (the "looks like a form" offer nobody asked for) is
    stricter than Add form fields: no text field taller than wide (a sliver
    beside a letter's outline), no staircase of boxes (stripe art), and at
    least two of what is left must have a label near them; else nothing."""
    fields = [f for f in fields if f["type"] not in ("text", "multiline")
              or f["rect"][3] - f["rect"][1] <= f["rect"][2] - f["rect"][0]]
    art = _staircase(fields)
    fields = [f for i, f in enumerate(fields) if i not in art]
    if sum(1 for f in fields if f["name"]) < 2:
        return []
    return fields


def _radio_groups(circles, words, pt, taken):
    """Round buttons in a row (or a column) become one group of choices."""
    circles = [c for c in circles if not any(overlap(c, k[0]) > 0.3 for k in taken)]
    groups = []
    for c in sorted(circles, key=lambda c: (c[1], c[0])):
        for g in groups:
            last = g[-1]
            same_row = abs(last[1] - c[1]) <= 4 * pt
            same_col = abs(last[0] - c[0]) <= 4 * pt and c[1] - last[3] <= 30 * pt
            if same_row or same_col:
                g.append(c)
                break
        else:
            groups.append([c])
    out = []
    for gi, g in enumerate(groups):
        first = min(g, key=lambda c: (c[1], c[0]))
        row = _row_words(words, first[1] - 2 * pt, first[3] + 4 * pt)
        question = _clean(_join_leftwards(row, first[0], 60 * pt))
        for n, c in enumerate(g, 1):
            value = _label(words, c, "radio", pt) or f"Choice {n}"
            if len(g) == 1:
                out.append({"box": c, "type": "checkbox", "name": value})
            else:
                out.append({"box": c, "type": "radio", "name": question, "value": value,
                            "group": gi})
    return out


def _named(fields, taken):
    """Give every field a name, distinct from the others (radio buttons of
    one group share theirs)."""
    labels = {"text": "Text", "multiline": "Text", "checkbox": "Checkbox",
              "signature": "Signature", "radio": "Group"}
    groups = {}
    for page in sorted(fields):
        for f in fields[page]:
            if f["type"] == "radio":
                key = (page, f.pop("group", None), f["name"])
                if key not in groups:
                    groups[key] = forms._unique(f["name"], taken, labels["radio"])
                f["name"] = groups[key]
            else:
                f["name"] = forms._unique(f["name"], taken, labels[f["type"]])
    return fields


_CAD_PRODUCERS = re.compile(
    r"\b(autocad|autodesk|revit|bricscad|draftsight|solidworks|microstation|vectorworks|archicad|qcad|librecad|ezdxf)\b",
    re.I,
)


def _is_cad_drawing(reader):
    """True when ``reader`` carries clear CAD drawing markers (CAD producer/creator,
    or PDF measurement viewports /VP), so the automatic ``quick`` form banner
    does not false-trigger on architectural/engineering title blocks."""
    meta = reader.metadata or {}
    for key in ("/Creator", "/Producer"):
        if _CAD_PRODUCERS.search(str(meta.get(key) or "")):
            return True
    for page in reader.pages[:5]:
        if "/VP" in page or "/Measure" in page:
            return True
    return False


def detect(path, password=None, pages=None, quick=False):
    """Fields a flat form should have: {1-based page: [{"rect": [x0, y0, x1, y1],
    "type": text/multiline/checkbox/signature/radio, "name", "value" (radio
    buttons)}]}. ``pages`` limits it to some pages (1-based numbers);
    ``quick`` leaves out pages that would take long and can't be forms."""
    from concurrent.futures import ThreadPoolExecutor
    import os
    import pypdfium2 as pdfium

    reader = core.open_pdf(path, password)
    if not reader.pages:
        return {}
    if quick and _is_cad_drawing(reader):
        return {}
    existing = forms.existing_fields(path, password, _reader=reader)
    taken = {f["name"] for items in existing.values() for f in items}
    found = {}

    def _finish(number, fields):
        old = [f["rect"] for f in existing.get(number, [])]
        if old:
            fields = [f for f in fields if not any(overlap(f["rect"], r) > 0.3 for r in old)]
        if fields:
            found[number] = fields

    with core.PDFIUM_LOCK:
        try:
            doc = pdfium.PdfDocument(str(path), password=password)
        except pdfium.PdfiumError as exc:
            raise core.PdfManagerError(f"{path} can't be read ({exc})") from None
        try:
            todo = [n for n in (pages or range(1, len(doc) + 1)) if 1 <= n <= len(doc)][:MAX_PAGES]
            total = len(todo)
            if total <= 1:
                for done, number in enumerate(todo):
                    progress.report(done, total, "looking for fields on page")
                    page = doc[number - 1]
                    textpage = page.get_textpage()
                    try:
                        payload = _extract_page(page, textpage, quick)
                    finally:
                        textpage.close()
                        page.close()
                    _finish(number, _analyze_page(payload))
            else:
                workers = min(4, total, max(2, os.cpu_count() or 2))
                max_inflight = workers * 2
                pending = []
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    for done, number in enumerate(todo):
                        progress.report(done, total, "looking for fields on page")
                        page = doc[number - 1]
                        textpage = page.get_textpage()
                        try:
                            payload = _extract_page(page, textpage, quick)
                        finally:
                            textpage.close()
                            page.close()
                        pending.append((number, pool.submit(_analyze_page, payload)))
                        if len(pending) >= max_inflight:
                            pno, fut = pending.pop(0)
                            _finish(pno, fut.result())
                    for pno, fut in pending:
                        _finish(pno, fut.result())
        finally:
            doc.close()
    return _named(found, taken)
