# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""PDFium vector path, rule, dotted-line, and shaded-box extraction."""

import bisect
import re

from pdfmanager import formmarks
from ._pixels import *  # noqa: F403
from ._words import *  # noqa: F403

QUICK_MAX_SIDE = 1500
QUICK_MAX_STROKES = 12000

# --------------------------------------------------------------------------
# A page
# --------------------------------------------------------------------------

def _bar_edges(arr, flat, pt):
    """The upper and lower edges of dark bars (table headings), which close
    the cells beside them but aren't lines to write on."""
    dark = arr < INK
    out = []
    for rows, shift in ((dark[:-1] & ~dark[1:], 0), (dark[1:] & ~dark[:-1], 1)):
        wide = (rows.sum(axis=1) >= MIN_LINE * pt).nonzero()[0]  # (few rows are)
        for y, x0, x1 in _runs_np(rows[wide], MIN_LINE * pt):
            y = int(wide[y]) + shift
            if not any(abs(f[0] - y) <= 1.5 * pt and min(f[2], x1) - max(f[1], x0) > 0.5 * (x1 - x0)
                       for f in flat):
                out.append((y, x0, x1, 1, y, y))
    return out


def _shade_ends(arr, x0, x1, y, pt):
    """Whether the edge of a tinted area shows: the same tint may go on in
    the next one (a word processor tints a cell in pieces)."""
    import numpy as np

    a, b, y, height = max(0, int(x0) + 2), min(arr.shape[1], int(x1) - 2), int(y + 0.5), arr.shape[0]
    if b <= a or y < 2 * pt or y + 2 * pt >= height:
        return True
    return abs(float(np.median(arr[y - 2 * pt, a:b])) - float(np.median(arr[y + 2 * pt, a:b]))) >= 3


def _dotted_rules(arr, flat, pt):
    """Dotted and dashed lines to write on, in a picture of a page."""
    import numpy as np

    # Small dots are pale once drawn at this size, and darker than what is
    # over and under them (a tinted ground isn't).
    reach, grey = 3 * pt, arr.astype(np.int16)
    dark = np.zeros(arr.shape, dtype=bool)
    here = grey[reach:-reach]
    dark[reach:-reach] = (here < 215) & (grey[:-2 * reach] - here >= 30) & (grey[2 * reach:] - here >= 30)
    pieces = []
    for y, x0, x1, thick, top, bottom in _segments(_runs_np(formmarks.dotted(dark, pt), 12 * pt),
                                                   max_thick=round(2.5 * pt)):
        # Nothing sticks out of a rule; out of a row of letters, everything
        # does: "Street......... No. ....." is two rules and two words.
        for a, b in _empty_runs(_sticking_out(arr, x0, x1, top, bottom, pt), 10 * pt):
            if thick <= 1.5 * pt or _is_dotted(dark[top:bottom + 1, x0 + a:x0 + b].any(axis=0), pt):
                pieces.append([y, x0 + a, x0 + b, thick, top, bottom])
    # In a scan a rule comes in pieces, where some of its dots are too pale.
    rules = []
    for piece in sorted(pieces, key=lambda q: q[1]):
        last = next((r for r in rules if abs(r[0] - piece[0]) <= 2 * pt and -pt <= piece[1] - r[2] <= 20 * pt), None)
        if last is not None and sum(_sticking_out(
                arr, last[2], piece[1], min(last[4], piece[4]), max(last[5], piece[5]), pt)) <= 2:
            last[0], last[2], last[3] = piece[0], max(last[2], piece[2]), max(last[3], piece[3])
            last[4], last[5] = min(last[4], piece[4]), max(last[5], piece[5])
        else:
            rules.append(piece)
    return [tuple(r) for r in rules if r[2] - r[1] >= MIN_LINE * pt and _covered(
        [(f[1], f[2]) for f in flat if abs(f[0] - r[0]) <= 2 * pt], r[1], r[2]) <= 0.6 * (r[2] - r[1])]


def _sticking_out(arr, x0, x1, top, bottom, pt):
    """For each column of a line, whether something reaches out of it."""
    if x1 <= x0:
        return []
    over, under = ((arr[max(a, 0):max(b, 0), x0:x1] < LINE).any(axis=0)
                   for a, b in ((top - 2 * pt, top), (bottom + 1, bottom + 1 + 2 * pt)))
    return (over | under).astype(int).tolist()


def _is_dotted(cols, pt):
    """Whether the dark columns of a rule come in short, even steps."""
    import numpy as np

    starts = np.flatnonzero(cols[1:] & ~cols[:-1])
    if len(starts) < 8:
        return False
    steps = np.diff(starts)
    return bool(np.median(steps) <= 6 * pt and (np.abs(steps - np.median(steps)) <= pt).mean() >= 0.8)


def _transform(page, turn):
    """Point (PDF) <-> pixel (top left origin) for a page shown turned
    ``turn`` degrees clockwise."""
    x0, y0, x1, y1 = page.get_cropbox()
    s = SCALE

    def to_px(x, y):
        if turn == 90:
            return (y - y0) * s, (x - x0) * s
        if turn == 180:
            return (x1 - x) * s, (y - y0) * s
        if turn == 270:
            return (y1 - y) * s, (x1 - x) * s
        return (x - x0) * s, (y1 - y) * s

    def point(px, py):
        px, py = px / s, py / s
        if turn == 90:
            return x0 + py, y0 + px
        if turn == 180:
            return x1 - px, y0 + py
        if turn == 270:
            return x1 - py, y1 - px
        return x0 + px, y1 - py

    def to_pdf(left, top, right, bottom):
        """A box in pixels as a rectangle on the page."""
        (ax, ay), (bx, by) = point(left, top), point(right, bottom)
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    return to_px, to_pdf


def _dot_leaders(chars, pt):
    """Rows of eight or more dots, as lines at the top of the dots."""
    runs, cur = [], None
    for box, ch in chars:
        if ch in ".…·" and cur and abs(box[1] - cur[1]) <= 2 * pt and 0 <= box[0] - cur[2] <= 5 * pt:
            cur[2], cur[1] = box[2], min(cur[1], box[1])
            cur[3] += 1 if ch != "…" else 3
        elif ch in ".…·":
            cur = [box[0], box[1], box[2], 1 if ch != "…" else 3]
            runs.append(cur)
        else:
            cur = None
    return [(y, x0, x1, 0, y, y) for x0, y, x1, n in runs if n >= 8]


def _leads_to_text(rules, words, pt):
    """The dotted lines that lead to something already there, as in a list
    of contents or of prices: what follows them ends at the same place on
    the right, line after line."""
    ends = {}
    for rule in rules:
        y, _x0, x1 = rule[:3]
        after = sorted((w for w in words.band(y - 12 * pt, y + 5 * pt) if w[2] > x1 + pt
                        and any(ch.isalnum() for ch, box in zip(w[4], w[5]) if box[0] >= x1 - pt)),
                       key=lambda w: w[0])
        if after and after[0][0] - x1 <= 30 * pt:
            end = after[0][2]
            for w in after[1:]:
                if w[0] - end > 12 * pt:
                    break
                end = w[2]
            ends[rule] = end
    return {rule for rule, end in ends.items() if sum(abs(end - other) <= 3 * pt for other in ends.values()) >= 3}


def _underscore_lines(chars, pt):
    """Rows of two or more underscores, as horizontal fill lines at their baseline."""
    runs, cur = [], None
    for box, ch in chars:
        if ch == "_" and cur and abs(box[3] - cur[1]) <= 2 * pt and -1 * pt <= box[0] - cur[2] <= 3 * pt:
            cur[2] = max(cur[2], box[2])
            cur[1] = max(cur[1], box[3])
            cur[4] = min(cur[4], box[1])
            cur[3] += 1
        elif ch == "_":
            cur = [box[0], box[3], box[2], 1, box[1]]
            runs.append(cur)
        else:
            cur = None
    return [(y, x0, x1, max(1.0, y - top), top, y) for x0, y, x1, n, top in runs if n >= 2]


def _merge_vector_lines(segs, gap=2.5):
    """Merge collinear overlapping or touching vector segments [(pos, a, b, t, lo, hi)]."""
    if not segs:
        return []
    merged, by_row = [], {}
    for pos, a, b, t, lo, hi in sorted(segs, key=lambda s: (s[1], s[0])):
        match = None
        for r in range(int(pos) - 2, int(pos) + 3):
            for j in by_row.get(r, ()):
                if abs(j[0] - pos) <= 2.0 and a <= j[2] + gap and b >= j[1] - gap:
                    match = j
                    break
            if match is not None:
                break
        if match is None:
            m = [pos, a, b, t, lo, hi]
            merged.append(m)
            by_row.setdefault(int(pos), []).append(m)
        else:
            match[1] = min(match[1], a)
            match[2] = max(match[2], b)
            match[3] = max(match[3], t)
            match[4] = min(match[4], lo)
            match[5] = max(match[5], hi)
    return sorted(tuple(m) for m in merged)


def _vector_lines(page, to_px, min_len, page_w, page_h, quick=False, seen=None, max_strokes=None):
    """Extract horizontal and vertical vector lines (plus borderless light-tinted
    input rectangles) directly from PDFium FPDF_PAGEOBJ_PATH objects (including
    nested Form XObjects). Returns ``(flat, upright, shaded, too_many)`` in pixel
    coords, or ``None`` if the page is a scan / image-based form that needs pixel
    line tracing."""
    import ctypes
    import math
    import pypdfium2.raw as raw

    flat_raw, upright_raw, shaded_raw = [], [], []
    has_printed_text = False
    has_any_image = False
    has_scan_image = False
    pictures = []
    curves = []  # boxes of the lines drawn that wind about: the curves of charts
    seg_budget = 0
    stroke_limit = QUICK_MAX_STROKES if max_strokes is None else max_strokes
    max_thick = MAX_THICK * SCALE
    page_area = max(1.0, page_w * page_h)
    solids = []  # dark boxes: a light one on top leaves a frame
    min_shaded_w = MIN_LINE * SCALE
    min_shaded_h = 10 * SCALE
    max_shaded_h = 160 * SCALE

    r_c, g_c, b_c, a_c = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
    fill_mode, stroke_flag = ctypes.c_int(), ctypes.c_int()
    stroke_w = ctypes.c_float()
    px_c, py_c = ctypes.c_float(), ctypes.c_float()
    mat_c = raw.FS_MATRIX()
    bl, bb, br, bt = ctypes.c_float(), ctypes.c_float(), ctypes.c_float(), ctypes.c_float()

    def _is_visible_color(fn, obj_raw):
        if not fn(obj_raw, ctypes.byref(r_c), ctypes.byref(g_c), ctypes.byref(b_c), ctypes.byref(a_c)):
            return True
        if a_c.value < 30:
            return False
        lum = 0.299 * r_c.value + 0.587 * g_c.value + 0.114 * b_c.value
        return lum < 235.0

    def _is_shaded_fill(obj_raw):
        if not raw.FPDFPageObj_GetFillColor(
                obj_raw, ctypes.byref(r_c), ctypes.byref(g_c), ctypes.byref(b_c), ctypes.byref(a_c)):
            return False
        if a_c.value < 40:
            return False
        rv, gv, bv = r_c.value, g_c.value, b_c.value
        if min(rv, gv, bv) >= 252:
            return False
        lum = 0.299 * rv + 0.587 * gv + 0.114 * bv
        if not (180.0 <= lum <= 250.5):
            return False
        return (max(rv, gv, bv) - min(rv, gv, bv)) <= 70

    def _emit_sides(box):
        x0, y0, x1, y1 = box
        flat_raw.extend((y, x0, x1, 1.0, y - 0.5, y + 0.5) for y in (y0, y1))
        upright_raw.extend((x, y0, y1, 1.0, x - 0.5, x + 0.5) for x in (x0, x1))

    def _frames(rects, dark):
        """The boxes left open by filled shapes: holes in a dark one (a frame
        is often drawn as a box in a box), or a light box on a dark one a
        little larger."""
        if dark:
            if len(rects) > 1:
                ox0, oy0, ox1, oy1 = outer = max(rects, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
                for b in rects:
                    if b != outer and b[0] >= ox0 and b[1] >= oy0 and b[2] <= ox1 and b[3] <= oy1:
                        _emit_sides(b)
            solids.extend(rects)
            del solids[:-40]
            return
        for b in rects:
            if any(0 < b[0] - o[0] <= max_thick and 0 < b[1] - o[1] <= max_thick
                   and 0 < o[2] - b[2] <= max_thick and 0 < o[3] - b[3] <= max_thick for o in solids):
                _emit_sides(b)

    def _maybe_add_rect(pts, is_bar_fill, is_shaded, rects):
        if not (4 <= len(pts) <= 5):
            return
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        rx0, rx1, ry0, ry1 = min(xs), max(xs), min(ys), max(ys)
        rw, rh = rx1 - rx0, ry1 - ry0
        if is_bar_fill:
            if rh <= max_thick and rw >= min_len:
                flat_raw.append(((ry0 + ry1) / 2, rx0, rx1, max(1.0, rh), ry0, ry1))
                return
            if rw <= max_thick and rh >= min_len:
                upright_raw.append(((rx0 + rx1) / 2, ry0, ry1, max(1.0, rw), rx0, rx1))
                return
        if rw >= min_len and rh >= min_len and all(
                min(abs(px - rx0), abs(px - rx1)) <= 0.5 and min(abs(py - ry0), abs(py - ry1)) <= 0.5
                for px, py in pts):
            rects.append((rx0, ry0, rx1, ry1))
        if (is_shaded and rw >= min_shaded_w and min_shaded_h <= rh <= max_shaded_h
                and rw >= rh and rw * rh <= 0.35 * page_area):
            # Every vertex must lie on a corner of the bounding box (rejects triangles/diamonds).
            for px, py in pts:
                if (min(abs(px - rx0), abs(px - rx1)) > 1.5
                        or min(abs(py - ry0), abs(py - ry1)) > 1.5):
                    return
            shaded_raw.append((rx0, ry0, rx1, ry1))

    def _compose(p, c):
        pa, pb, pc, pd, pe, pf = p
        ca, cb, cc, cd, ce, cf = c
        return (
            pa * ca + pc * cb,
            pb * ca + pd * cb,
            pa * cc + pc * cd,
            pb * cc + pd * cd,
            pa * ce + pc * cf + pe,
            pb * ce + pd * cf + pf,
        )

    def _emit_seg(x0, y0, x1, y1, thick):
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        if dy <= 1.5 and dx >= min_len:
            a, b = (x0, x1) if x0 <= x1 else (x1, x0)
            y = (y0 + y1) / 2
            half = thick / 2
            flat_raw.append((y, a, b, thick, y - half, y + half))
        elif dx <= 1.5 and dy >= min_len:
            a, b = (y0, y1) if y0 <= y1 else (y1, y0)
            x = (x0 + x1) / 2
            half = thick / 2
            upright_raw.append((x, a, b, thick, x - half, x + half))

    def _walk(count, getter, container, parent_m, depth):
        nonlocal has_printed_text, has_any_image, has_scan_image, seg_budget
        for idx in range(count):
            obj = getter(container, idx)
            if not obj:
                continue
            otype = raw.FPDFPageObj_GetType(obj)
            if otype == raw.FPDF_PAGEOBJ_TEXT:
                if not has_printed_text:
                    if raw.FPDFTextObj_GetTextRenderMode(obj) not in (
                            raw.FPDF_TEXTRENDERMODE_INVISIBLE, raw.FPDF_TEXTRENDERMODE_CLIP):
                        has_printed_text = True
            elif otype == raw.FPDF_PAGEOBJ_IMAGE:
                has_any_image = True
                if raw.FPDFPageObj_GetBounds(
                        obj, ctypes.byref(bl), ctypes.byref(bb), ctypes.byref(br), ctypes.byref(bt)):
                    pa, pb, pc, pd, pe, pf = parent_m
                    xs, ys = zip(*(to_px(pa * x + pc * y + pe, pb * x + pd * y + pf)
                                   for x in (bl.value, br.value) for y in (bb.value, bt.value)))
                    pictures.append((min(xs), min(ys), max(xs), max(ys)))
                    if (max(xs) - min(xs)) * (max(ys) - min(ys)) >= 0.5 * page_area:
                        has_scan_image = True
            elif otype == raw.FPDF_PAGEOBJ_FORM and depth < 4:
                raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(mat_c))
                cm = _compose(parent_m, (mat_c.a, mat_c.b, mat_c.c, mat_c.d, mat_c.e, mat_c.f))
                fc = raw.FPDFFormObj_CountObjects(obj)
                if fc > 0:
                    _walk(fc, raw.FPDFFormObj_GetObject, obj, cm, depth + 1)
                    if quick and seg_budget > stroke_limit:
                        return
            elif otype == raw.FPDF_PAGEOBJ_PATH:
                raw.FPDFPath_GetDrawMode(obj, ctypes.byref(fill_mode), ctypes.byref(stroke_flag))
                if not stroke_flag.value and not fill_mode.value:
                    continue
                n = raw.FPDFPath_CountSegments(obj)
                if n < 2:
                    continue
                seg_budget += n
                if quick and seg_budget > stroke_limit:
                    return
                stroke_ok = bool(stroke_flag.value) and _is_visible_color(raw.FPDFPageObj_GetStrokeColor, obj)
                fill_ok = bool(fill_mode.value) and _is_visible_color(raw.FPDFPageObj_GetFillColor, obj)
                shaded_ok = bool(fill_mode.value) and not stroke_ok and _is_shaded_fill(obj)
                covers = bool(fill_mode.value) and not fill_ok and bool(solids)
                if not stroke_ok and not fill_ok and not shaded_ok and not covers:
                    continue
                raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(mat_c))
                ma, mb, mc, md, me, mf = _compose(
                    parent_m, (mat_c.a, mat_c.b, mat_c.c, mat_c.d, mat_c.e, mat_c.f))
                mscale = math.hypot(ma, mb) or 1.0
                thick = 1.0
                if stroke_ok:
                    if raw.FPDFPageObj_GetStrokeWidth(obj, ctypes.byref(stroke_w)):
                        thick = max(1.0, stroke_w.value * mscale * SCALE)
                    if thick > max_thick:
                        stroke_ok = False
                if not stroke_ok and not fill_ok and not shaded_ok and not covers:
                    continue
                filled, rects = fill_ok or shaded_ok or covers, []
                slanted, bends = [], 0
                sub_pts = []
                sx = sy = cx = cy = 0.0
                has_cur = False
                for si in range(n):
                    seg = raw.FPDFPath_GetPathSegment(obj, si)
                    if not seg:
                        continue
                    stype = raw.FPDFPathSegment_GetType(seg)
                    raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(px_c), ctypes.byref(py_c))
                    gx = ma * px_c.value + mc * py_c.value + me
                    gy = mb * px_c.value + md * py_c.value + mf
                    nx, ny = to_px(gx, gy)
                    closed = bool(raw.FPDFPathSegment_GetClose(seg))
                    if stype == raw.FPDF_SEGMENT_MOVETO:
                        if filled:
                            _maybe_add_rect(sub_pts, fill_ok, shaded_ok, rects)
                        sx = cx = nx
                        sy = cy = ny
                        has_cur = True
                        sub_pts = [(nx, ny)]
                    elif stype == raw.FPDF_SEGMENT_LINETO and has_cur:
                        if stroke_ok:
                            _emit_seg(cx, cy, nx, ny, thick)
                            if abs(nx - cx) > 0.5 and abs(ny - cy) > 0.5:
                                slanted += [(cx, cy), (nx, ny)]
                                bends += 1
                        cx, cy = nx, ny
                        sub_pts.append((nx, ny))
                        if closed:
                            if stroke_ok:
                                _emit_seg(cx, cy, sx, sy, thick)
                            if filled:
                                _maybe_add_rect(sub_pts, fill_ok, shaded_ok, rects)
                            sub_pts = []
                            has_cur = False
                    elif stype == raw.FPDF_SEGMENT_BEZIERTO:
                        if stroke_ok:
                            slanted += [(cx, cy), (nx, ny)]
                            bends += 1
                        cx, cy = nx, ny
                        sub_pts = []  # curved subpath: not a straight bar rule
                if bends:
                    curves.append((min(q[0] for q in slanted), min(q[1] for q in slanted),
                                   max(q[0] for q in slanted), max(q[1] for q in slanted), bends))
                if filled:
                    _maybe_add_rect(sub_pts, fill_ok, shaded_ok, rects)
                    if rects:
                        _frames(rects, fill_ok)

    top_count = raw.FPDFPage_CountObjects(page.raw)
    _walk(top_count, raw.FPDFPage_GetObject, page.raw, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), 0)
    if quick and seg_budget > stroke_limit:
        return [], [], [], True
    lines = _merge_vector_lines(flat_raw), _merge_vector_lines(upright_raw), shaded_raw, False
    if seen is not None:
        seen.update(pictures=pictures, printed=has_printed_text, curves=curves)
    if (not has_printed_text and has_scan_image) or (
            has_any_image and not flat_raw and not upright_raw and not shaded_raw and not has_printed_text):
        return None
    # A scan can have a page number or a stamp printed on it, in a box even.
    # (It fills the page, in one picture or in strips; a screenshot doesn't.)
    if seen is not None and len(flat_raw) + len(upright_raw) <= 5 and not shaded_raw and sum(
            (min(x1, page_w) - max(x0, 0)) * (min(y1, page_h) - max(y0, 0)) for x0, y0, x1, y1 in pictures
            if x1 > 0 and y1 > 0 and x0 < page_w and y0 < page_h) >= 0.8 * page_area:
        seen["lines"] = lines
        return None
    return lines



__all__ = ['QUICK_MAX_SIDE', 'QUICK_MAX_STROKES', '_bar_edges', '_shade_ends', '_dotted_rules', '_sticking_out', '_is_dotted', '_transform', '_dot_leaders', '_leads_to_text', '_underscore_lines', '_merge_vector_lines', '_vector_lines']
