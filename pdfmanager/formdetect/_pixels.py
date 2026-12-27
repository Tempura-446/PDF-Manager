# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Find where a flat form should get fillable fields.

A form meant for a pen shows where to write: a line to write on
("Name ________"), an empty box or table cell, a small square to tick.
Each page is drawn as a picture and its lines are traced from the pixels,
so drawn lines, boxes, rows of underscores and scanned paper forms are all
found the same way. The page's text names the fields ("Name:" before a
line gives a field called "Name") and tells signature lines apart.

    found = detect(path)    # {1-based page: [{"rect", "type", "name"}, ...]}

Rectangles are PDF points (origin bottom left, before the page's
rotation), as forms.add_fields takes them; "border" is False because the
form already shows where to write. A field already in the file isn't
found again.
"""

import bisect
import re

from pdfmanager import core, formmarks, forms, progress

SCALE = 2           # pixels per point while tracing (144 dpi)
LINE = 190          # a pixel this dark (0-255) or darker can be part of a line
PALE = 14           # a pale line is at least this much darker than the paper beside it
INK = 160           # ...and this dark counts as something written or printed
MIN_LINE = 36       # points: the shortest line to write on, wherever it is
MIN_BLANK = 12      # ...and the shortest one beside printed text ("__/__/____")
MAX_THICK = 4       # points: thicker than this is a bar, not a line
MAX_PAGES = 300
BOX_GLYPHS = set("☐□▢❏❐❑❒⬜")
CIRCLE_GLYPHS = set("○◯❍⚪")
SIGNATURE = re.compile(r"\b(signature|signed|sign here|unterschrift|firma)\b", re.I)
DATE_SIGNED = re.compile(r"\b(date\s+(of\s+)?(signed|signature)|(signed|signature)\s+date)\b", re.I)
# What stands under a line to write on.
CAPTION = re.compile(r"\b(signature|signed|sign|signatory|initials|name|print(ed)?|date|title|position|capacity|address|place|"
                     r"city|phone|telephone|e-?mail|witness|applicant|guardian|parent|unterschrift|datum|ort|firma|fecha|nombre|"
                     r"nom|prénom|lieu|cargo)\b", re.I)
DATE_ORDER = re.compile(r"\b(mm|dd|yyyy|yy)([/.\-])(mm|dd)\2(yyyy|yy|dd)\b", re.I)
BIRTH_DATE = re.compile(r"\b(dob|date of birth|birth\s*date)\b", re.I)
# (A question or a mix of things to give isn't answered with a date alone.)
NOT_A_DATE = re.compile(r"[/,&]|\b(up|out|to|time|place|and|or)\b", re.I)
# Paper of the USA, where a date is written month first: letter, legal, tabloid.
US_PAPER = ((612, 792), (612, 1008), (792, 1224))


def _is_date(name):
    """Whether a field with this label holds a date and nothing else."""
    if DATE_ORDER.search(name):
        return True
    if NOT_A_DATE.search(name):
        return False
    return bool(BIRTH_DATE.search(name)) or "?" not in name and bool(re.search(r"\bdate\b", name, re.I))


def _is_signature(name):
    """Whether a field with this label is to be signed ("Date signed" isn't)."""
    return bool(SIGNATURE.search(DATE_SIGNED.sub(" ", name)))


def _date_pattern(name, around, page_w, page_h):
    """The order the form asks for a date in: as it says itself, in the
    label or next to the line, or month first on American paper. None when
    it can't be known: a field that insists on the wrong order refuses
    good dates, so it's better left to take any text."""
    for text in (name, around):
        m = DATE_ORDER.search(text)
        if m and len({part.lower()[0] for part in (m[1], m[3], m[4])}) == 3:
            return m[0].lower()
    size = sorted((page_w / SCALE, page_h / SCALE))
    if re.search(r"\bdate\s+d(e|u|')", name, re.I) or not any(
            abs(size[0] - w) <= 6 and abs(size[1] - h) <= 6 for w, h in US_PAPER):
        return None
    return "mm/dd/yyyy"


# --------------------------------------------------------------------------
# Lines from pixels (vectorized NumPy)
# --------------------------------------------------------------------------

def _runs_np(dark, min_len):
    """Horizontal runs of dark pixels from a 2D bool array: [(row, x0, x1)]
    (x1 exclusive). Single-pixel horizontal gaps are bridged. Uses O(log(min_len))
    bitwise-AND doubling to discard non-line rows before run extraction."""
    import numpy as np

    h, w = dark.shape
    if h == 0 or w < min_len:
        return []
    if w >= 3:
        bridged = dark.copy()
        bridged[:, 1:-1] |= dark[:, :-2] & dark[:, 2:]
    else:
        bridged = dark
    # Doubling erosion: a pixel survives iff at least min_len consecutive
    # pixels starting there are True. Erases text strokes in ~4 SIMD passes.
    eroded = bridged
    span = 1
    while span * 2 <= min_len:
        eroded = eroded[:, :-span] & eroded[:, span:]
        span *= 2
    rem = min_len - span
    if rem > 0:
        eroded = eroded[:, :-rem] & eroded[:, rem:]
    active_rows = np.flatnonzero(eroded.any(axis=1))
    if active_rows.size == 0:
        return []
    sub = bridged[active_rows]
    padded = np.empty((sub.shape[0], w + 2), dtype=np.int8)
    padded[:, 0] = 0
    padded[:, -1] = 0
    padded[:, 1:-1] = sub
    diff = np.diff(padded, axis=1)
    s_rows, starts = np.nonzero(diff == 1)
    _, ends = np.nonzero(diff == -1)
    keep = (ends - starts) >= min_len
    if not np.any(keep):
        return []
    orig_rows = active_rows[s_rows[keep]]
    return list(zip(orig_rows.tolist(), starts[keep].tolist(), ends[keep].tolist()))


def _segments(runs, slack=2, max_thick=0):
    """Runs in neighbouring rows joined into lines: [(y, x0, x1, thickness,
    top, bottom)] with y the line's middle row and top/bottom its first and
    last rows. A slightly slanted line (a scan) comes in pieces a row
    apart; they're joined end to end."""
    done, prev, prev_keys, cur, row = [], [], [], [], None
    for y, x0, x1 in runs:  # (runs come row by row, left to right)
        if y != row:
            if row is not None and y != row + 1:
                cur, done = [], done + cur
            done += [seg for seg in prev if seg[4] != row]  # not carried on
            prev = cur if row is not None and y == row + 1 else []
            prev_keys = [seg[1] for seg in prev]
            cur, row = [], y
        carried = None
        for seg in prev[bisect.bisect_left(prev_keys, x0 - slack):]:
            if seg[1] > x0 + slack:
                break
            if seg[4] == y - 1 and abs(seg[2] - x1) <= slack:
                carried = seg
                break
        if carried is None:
            cur.append([y, x0, x1, 0, y])  # first row, x0, x1, (unused), last row
        else:
            carried[1], carried[2], carried[4] = min(carried[1], x0), max(carried[2], x1), y
            cur.append(carried)
    done += [seg for seg in prev if seg[4] != row] + cur
    if max_thick > 0:
        done = [s for s in done if s[4] - s[0] + 1 <= max_thick]
    # Pieces of one slanted line: end to end (or overlapping a little), the
    # next one a row or two up or down from where the last one ended.
    joined, by_row = [], {}
    for top, x0, x1, _, bottom in sorted(done, key=lambda s: (s[1], s[0])):
        y = (top + bottom) * 0.5
        iy = int(y)
        match = None
        seg_len = x1 - x0
        half_len = slack if (seg_len >> 1) < slack else (seg_len >> 1)
        x0_slack = slack * 2
        for r in range(iy - 3, iy + 4):
            bucket = by_row.get(r)
            if not bucket:
                continue
            for j in bucket:
                if abs(j[4] - y) <= 2.5 and x1 > j[2] and j[2] - half_len <= x0 <= j[2] + x0_slack:
                    match = j
                    break
            if match is not None:
                break
        if match is None:
            match = [y, x0, x1, bottom - top + 1, y, top, bottom, seg_len]
            joined.append(match)
        else:
            by_row[int(match[4])].remove(match)
            weight = match[7] + seg_len
            match[0] = (match[0] * match[7] + y * seg_len) / weight
            match[2] = x1
            thick = bottom - top + 1
            if thick > match[3]:
                match[3] = thick
            match[4] = y
            if top < match[5]:
                match[5] = top
            if bottom > match[6]:
                match[6] = bottom
            match[7] = weight
        by_row.setdefault(int(match[4]), []).append(match)
    # A line drawn over two rows of pixels (anti-aliased, or slanted) can
    # come out twice, side by side: keep one.
    kept, near = [], {}
    for line in sorted(((j[0], j[1], j[2], j[3], j[5], j[6]) for j in joined),
                       key=lambda s: -(s[2] - s[1])):
        y, x0, x1 = line[0], line[1], line[2]
        iy = int(y)
        need = 0.8 * (x1 - x0)
        twin = None
        for r in range(iy - 3, iy + 4):
            bucket = near.get(r)
            if not bucket:
                continue
            for k in bucket:
                if abs(k[0] - y) <= 2.5:
                    lo = k[1] if k[1] > x0 else x0
                    hi = k[2] if k[2] < x1 else x1
                    if hi - lo >= need:
                        twin = k
                        break
            if twin is not None:
                break
        if twin is None:
            twin = list(line)
            kept.append(twin)
            near.setdefault(iy, []).append(twin)
        else:
            if line[3] > twin[3]:
                twin[3] = line[3]
            if line[4] < twin[4]:
                twin[4] = line[4]
            if line[5] > twin[5]:
                twin[5] = line[5]
    return sorted(tuple(k) for k in kept)


def _lines(arr, min_len):
    """Horizontal and vertical lines in a page grayscale numpy array (H, W):
    ([(y, x0, x1, t, top, bottom)], [(x, y0, y1, t, left, right)]) in pixels."""
    import numpy as np

    dark = arr < LINE
    limit = MAX_THICK * SCALE
    flat = _segments(_runs_np(dark, min_len), max_thick=limit)
    upright = _segments(_runs_np(np.ascontiguousarray(dark.T), min_len), max_thick=limit)
    return ([s for s in flat if s[3] <= limit], [s for s in upright if s[3] <= limit])


def _pale_lines(arr, known, min_len, cross=False):
    """Lines too pale for :func:`_lines` (hairlines and light grey ones):
    a little darker than the paper on both sides. Across the page, or down
    it with ``cross``; ``known`` are those found already."""
    import numpy as np

    grey = (np.ascontiguousarray(arr.T) if cross else arr).astype(np.int16)
    pale = np.zeros(grey.shape, dtype=bool)
    here = grey[3:-3]
    pale[3:-3] = (here >= LINE) & (grey[:-6] - here >= PALE) & (grey[6:] - here >= PALE)
    out = []
    for line in _segments(_runs_np(pale, min_len), max_thick=2 * SCALE):
        y, a, b = line[:3]
        if not any(abs(k[0] - y) <= 2.5 * SCALE and min(k[2], b) - max(k[1], a) > 0.3 * (b - a) for k in known):
            out.append(line)
    return out


# --------------------------------------------------------------------------
# Boxes from lines
# --------------------------------------------------------------------------

class _Sides:
    """Lines sorted by their position across, to find the ones along a
    stretch quickly."""

    def __init__(self, lines):
        self.lines = sorted(lines, key=lambda s: s[4])
        self.tops = [s[4] for s in self.lines]
        self.reach = max((s[5] - s[4] for s in self.lines), default=0)

    def along(self, at, a, b, tol):
        """Whether a line runs at ``at`` along most of a..b."""
        i = bisect.bisect_left(self.tops, at - tol - self.reach)
        need = 0.75 * (b - a)
        for _y, s, e, _t, ltop, lbottom in self.lines[i:]:
            if ltop > at + tol:
                break
            if lbottom + tol >= at:
                lo = s if s > a else a
                hi = e if e < b else b
                if hi - lo >= need:
                    return True
        return False


def _cells(flat, upright, tol=3):
    """The smallest closed boxes the lines make (like table cells):
    [(x0, y0, x1, y1)] in pixels, each side a line along most of its length
    (so "C" next to "o" isn't a box)."""
    by_x = sorted(range(len(upright)), key=lambda i: upright[i][0])
    xs = [upright[i][0] for i in by_x]
    points = {}
    pad_x = tol + MAX_THICK * SCALE
    for hi, (y, x0, x1, _ht, htop, hbottom) in enumerate(flat):
        lean = (hbottom - htop) * 0.5
        start = bisect.bisect_left(xs, x0 - pad_x)
        x1_lim = x1 + pad_x
        for k in range(start, len(by_x)):
            vi = by_x[k]
            x, y0, y1, _vt, vleft, vright = upright[vi]
            if x > x1_lim:
                break
            vx_pad = tol + (vright - vleft) * 0.5
            if x0 - vx_pad <= x <= x1 + vx_pad and y0 - tol - lean <= y <= y1 + tol + lean:
                pt_key = (round(x), round(y))
                entry = points.get(pt_key)
                if entry is None:
                    points[pt_key] = ({hi}, {vi})
                else:
                    entry[0].add(hi)
                    entry[1].add(vi)
    on_h, on_v, grid = {}, {}, {}
    for p, (hs, vs) in points.items():
        for h in hs:
            on_h.setdefault(h, []).append(p)
        for v in vs:
            on_v.setdefault(v, []).append(p)
        grid.setdefault((p[0] >> 3, p[1] >> 3), []).append(p)

    # Pre-sort points along each horizontal/vertical line once for O(log k) slicing.
    on_h_x = {}
    for h, pts in on_h.items():
        pts.sort(key=lambda q: q[0])
        on_h_x[h] = [q[0] for q in pts]
    on_v_y = {}
    for v, pts in on_v.items():
        pts.sort(key=lambda q: q[1])
        on_v_y[v] = [q[1] for q in pts]

    flat_sides, upright_sides = _Sides(flat), _Sides(upright)
    cells = []
    for (px, py), (hs, vs) in points.items():
        if len(vs) == 1:
            v = next(iter(vs))
            pts_v = on_v[v]
            idx = bisect.bisect_right(on_v_y[v], py + tol)
            below = pts_v[idx:idx + 12]
        else:
            bset = set()
            for v in vs:
                pts_v = on_v[v]
                idx = bisect.bisect_right(on_v_y[v], py + tol)
                bset.update(pts_v[idx:idx + 12])
            below = sorted(bset, key=lambda q: q[1])[:12]
        if not below:
            continue
        if len(hs) == 1:
            h = next(iter(hs))
            pts_h = on_h[h]
            idx = bisect.bisect_right(on_h_x[h], px + tol)
            right = pts_h[idx:idx + 12]
        else:
            rset = set()
            for h in hs:
                pts_h = on_h[h]
                idx = bisect.bisect_right(on_h_x[h], px + tol)
                rset.update(pts_h[idx:idx + 12])
            right = sorted(rset, key=lambda q: q[0])[:12]
        if not right:
            continue
        found = None
        for b in below:
            by = b[1]
            b_hs = points[b][0]
            gy0 = by >> 3
            for r in right:
                rx = r[0]
                r_vs = points[r][1]
                gx0 = rx >> 3
                for gx in (gx0 - 1, gx0, gx0 + 1):
                    for gy in (gy0 - 1, gy0, gy0 + 1):
                        bucket = grid.get((gx, gy))
                        if not bucket:
                            continue
                        for c in bucket:
                            if abs(c[0] - rx) <= tol and abs(c[1] - by) <= tol:
                                c_hs, c_vs = points[c]
                                if (c_hs & b_hs) and (c_vs & r_vs):
                                    found = (px, py, c[0], c[1])
                                    break
                        if found is not None:
                            break
                    if found is not None:
                        break
                if found is not None:
                    break
            if found is not None:
                break
        if found is not None:
            x0, y0, x1, y1 = found
            if x1 > x0 and y1 > y0 and flat_sides.along(y0, x0, x1, tol) \
                    and flat_sides.along(y1, x0, x1, tol) and upright_sides.along(x0, y0, y1, tol) \
                    and upright_sides.along(x1, y0, y1, tol):
                cells.append(found)
    return sorted(set(cells), key=lambda c: (c[1], c[0]))


# --------------------------------------------------------------------------
# Empty space (fast boolean NumPy slices)
# --------------------------------------------------------------------------

class _Ink:
    """How much is written where, in a page grayscale numpy array (H, W).
    ``coord_scale`` maps caller pixel coordinates into ``arr`` coordinates
    (1.0 when ``arr`` was rendered at ``SCALE``, 0.5 when rendered at 72 dpi)."""

    def __init__(self, arr, coord_scale=1.0):
        self._dark = arr < INK
        self.h, self.w = self._dark.shape
        self._s = coord_scale
        self._inv = 1 if coord_scale >= 1.0 else max(1, round(1.0 / coord_scale))

    def _slice(self, x0, y0, x1, y1):
        s = self._s
        x0, y0 = max(0, int(x0 * s)), max(0, int(y0 * s))
        x1, y1 = min(self.w, int(x1 * s + 0.5)), min(self.h, int(y1 * s + 0.5))
        if x1 <= x0 or y1 <= y0:
            return None
        return self._dark[y0:y1, x0:x1]

    def count(self, box):
        import numpy as np

        sub = self._slice(*box)
        return 0 if sub is None else int(np.count_nonzero(sub))

    def empty(self, box, specks=2):
        import numpy as np

        sub = self._slice(*box)
        if sub is None:
            return False
        limit = specks if self._inv == 1 else max(1, specks // self._inv)
        return int(np.count_nonzero(sub)) <= limit

    def rows(self, box):
        """Dark pixels in each row of ``box``."""
        import numpy as np

        sub = self._slice(*box)
        if sub is None:
            return []
        sums = sub.sum(axis=1)
        if self._inv > 1:
            sums = np.repeat(sums, self._inv)
        return sums.tolist()

    def columns(self, box):
        import numpy as np

        sub = self._slice(*box)
        if sub is None:
            return []
        sums = sub.sum(axis=0)
        if self._inv > 1:
            sums = np.repeat(sums, self._inv)
        return sums.tolist()


def _empty_runs(counts, min_len, specks=0, bridge=0):
    """(start, end) of the runs of near-empty entries at least min_len long.
    When ``bridge > 0``, stray specks up to ``bridge`` columns wide between
    empty runs are bridged so scan dust doesn't split a fill line in half."""
    runs, start = [], None
    for i, c in enumerate(counts + [specks + 1]):
        if c <= specks:
            if start is None:
                start = i
        elif start is not None:
            runs.append((start, i))
            start = None
    if bridge > 0 and len(runs) > 1:
        merged = [runs[0]]
        for a, b in runs[1:]:
            pa, pb = merged[-1]
            if a - pb <= bridge:
                merged[-1] = (pa, b)
            else:
                merged.append((a, b))
        runs = merged
    return [(a, b) for a, b in runs if b - a >= min_len]



def _covered(spans, a, b):
    """How much of a..b the spans cover together."""
    total, x = 0, a
    for s0, s1 in sorted(spans):
        s0, s1 = max(s0, x), min(s1, b)
        if s1 > s0:
            total += s1 - s0
            x = s1
    return total


__all__ = ['SCALE', 'LINE', 'PALE', 'INK', 'MIN_LINE', 'MIN_BLANK', 'MAX_THICK', 'MAX_PAGES', 'BOX_GLYPHS', 'CIRCLE_GLYPHS', 'SIGNATURE', 'DATE_SIGNED', 'CAPTION', 'DATE_ORDER', 'BIRTH_DATE', 'NOT_A_DATE', 'US_PAPER', '_is_date', '_is_signature', '_date_pattern', '_runs_np', '_segments', '_lines', '_pale_lines', '_Sides', '_cells', '_Ink', '_empty_runs', '_covered']
