# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What is drawn on a page besides its text, for PDF → Word: level and upright
lines, boxes, pictures, and everything else ("art": curves, slanted lines,
shadings). Coordinates are points from the top left of the page as shown, as
in layout.py. What can't be seen (clipped away, see-through, no size) is left
out; what another thing covers is not."""

import ctypes
from typing import NamedTuple

THIN = 3.0  # points: a filled bar no thicker is a line


class Stroke(NamedTuple):
    """A level (y0 == y1) or upright (x0 == x1) line."""
    x0: float
    y0: float
    x1: float
    y1: float
    width: float
    color: tuple
    dashed: bool = False

    @property
    def level(self):
        return self.y0 == self.y1


class Box(NamedTuple):
    """An upright rectangle; ``fill`` and ``stroke`` are colours or None."""
    x0: float
    y0: float
    x1: float
    y1: float
    fill: tuple
    stroke: tuple
    width: float


class Art(NamedTuple):
    """Anything else, by the box around it. ``picture``: an image."""
    x0: float
    y0: float
    x1: float
    y1: float
    picture: bool = False


def _compose(p, c):
    """The matrix that applies ``c``, then ``p``."""
    pa, pb, pc, pd, pe, pf = p
    ca, cb, cc, cd, ce, cf = c
    return (pa * ca + pc * cb, pb * ca + pd * cb, pa * cc + pc * cd, pb * cc + pd * cd,
            pa * ce + pc * cf + pe, pb * ce + pd * cf + pf)


def _cut(box, clip):
    if clip is None:
        return box
    x0, y0, x1, y1 = max(box[0], clip[0]), max(box[1], clip[1]), min(box[2], clip[2]), min(box[3], clip[3])
    return (x0, y0, x1, y1) if x1 >= x0 and y1 >= y0 else None


def _is_rect(points, tol=0.6):
    """Whether a closed outline of 4 corners is an upright rectangle."""
    if len(points) == 5 and abs(points[0][0] - points[4][0]) < tol and abs(points[0][1] - points[4][1]) < tol:
        points = points[:4]
    if len(points) != 4:
        return False
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    corners = {(abs(x - x0) > abs(x - x1), abs(y - y0) > abs(y - y1)) for x, y in points
               if min(abs(x - x0), abs(x - x1)) < tol and min(abs(y - y0), abs(y - y1)) < tol}
    # A rectangle no thicker than ``tol`` has its corners together two by two.
    return len(corners) == 4 or (min(x1 - x0, y1 - y0) < 2 * tol and all(
        min(abs(x - x0), abs(x - x1)) < tol and min(abs(y - y0), abs(y - y1)) < tol for x, y in points))


class _Reader:
    def __init__(self, geometry):
        import pypdfium2.raw as raw

        self.raw, self.geometry, self.out = raw, geometry, []
        self.matrix = raw.FS_MATRIX()
        self.rgba = [ctypes.c_uint() for _ in range(4)]
        self.f = [ctypes.c_float() for _ in range(4)]

    def _color(self, get, obj):
        """The colour, None for one that doesn't show, or "" for a pattern."""
        if not get(obj, *(ctypes.byref(v) for v in self.rgba)):
            return ""
        r, g, b, a = (min(255, v.value) for v in self.rgba)
        if a < 20:
            return None
        return tuple(round(255 - (255 - v) * a / 255) for v in (r, g, b))  # as on white paper

    def _matrix(self, obj):
        if not self.raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(self.matrix)):
            return (1, 0, 0, 1, 0, 0)
        m = self.matrix
        return (m.a, m.b, m.c, m.d, m.e, m.f)

    def _to_page(self, m, x, y):
        return self.geometry.point(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])

    def _around(self, points):
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return min(xs), min(ys), max(xs), max(ys)

    def _bounds(self, obj, parent):
        if not self.raw.FPDFPageObj_GetBounds(obj, *(ctypes.byref(v) for v in self.f)):
            return None
        x0, y0, x1, y1 = (v.value for v in self.f)
        return self._around([self._to_page(parent, x, y) for x in (x0, x1) for y in (y0, y1)])

    def _clip(self, obj, parent, clip):
        """``clip`` cut by the object's own clipping paths (the box around each)."""
        raw = self.raw
        path = raw.FPDFPageObj_GetClipPath(obj)
        count = raw.FPDFClipPath_CountPaths(path) if path else 0
        for n in range(max(0, min(count, 16))):
            points = []
            for k in range(min(raw.FPDFClipPath_CountPathSegments(path, n), 200)):
                seg = raw.FPDFClipPath_GetPathSegment(path, n, k)
                if seg and raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(self.f[0]), ctypes.byref(self.f[1])):
                    points.append(self._to_page(parent, self.f[0].value, self.f[1].value))
            if points:
                clip = _cut(self._around(points), clip)
                if clip is None:
                    return None
        return clip

    def walk(self, count, get, holder, parent, clip, depth=0):
        raw = self.raw
        for k in range(count):
            obj = get(holder, k)
            kind = raw.FPDFPageObj_GetType(obj) if obj else None
            if kind in (None, raw.FPDF_PAGEOBJ_TEXT):
                continue
            seen = self._clip(obj, parent, clip)
            if seen is None:
                continue
            if kind == raw.FPDF_PAGEOBJ_FORM:
                if depth < 6:
                    self.walk(raw.FPDFFormObj_CountObjects(obj), raw.FPDFFormObj_GetObject, obj,
                              _compose(parent, self._matrix(obj)), seen, depth + 1)
            elif kind == raw.FPDF_PAGEOBJ_PATH:
                self._path(obj, parent, seen)
            else:
                box = self._bounds(obj, parent)
                box = _cut(box, seen) if box else None
                if box and box[2] - box[0] > 0.5 and box[3] - box[1] > 0.5:
                    self.out.append(Art(*box, kind == raw.FPDF_PAGEOBJ_IMAGE))

    def _outlines(self, obj, m):
        """[(points on the page, whether it has a curve)] of a path."""
        raw, out = self.raw, []
        for k in range(raw.FPDFPath_CountSegments(obj)):
            seg = raw.FPDFPath_GetPathSegment(obj, k)
            if not seg or not raw.FPDFPathSegment_GetPoint(seg, ctypes.byref(self.f[0]), ctypes.byref(self.f[1])):
                continue
            kind = raw.FPDFPathSegment_GetType(seg)
            point = self._to_page(m, self.f[0].value, self.f[1].value)
            if kind == raw.FPDF_SEGMENT_MOVETO or not out:
                out.append([[point], False])
            else:
                out[-1][0].append(point)
                out[-1][1] = out[-1][1] or kind == raw.FPDF_SEGMENT_BEZIERTO
            if raw.FPDFPathSegment_GetClose(seg) and len(out[-1][0]) > 2 and out[-1][0][-1] != out[-1][0][0]:
                out[-1][0].append(out[-1][0][0])
        return [(points, curved) for points, curved in out if len(points) > 1]

    def _path(self, obj, parent, clip):
        raw = self.raw
        mode, stroked = ctypes.c_int(), ctypes.c_int()
        raw.FPDFPath_GetDrawMode(obj, ctypes.byref(mode), ctypes.byref(stroked))
        fill = self._color(raw.FPDFPageObj_GetFillColor, obj) if mode.value else None
        line = self._color(raw.FPDFPageObj_GetStrokeColor, obj) if stroked.value else None
        if fill is None and line is None:
            return
        m = _compose(parent, self._matrix(obj))
        width = 0.0
        if line is not None:
            raw.FPDFPageObj_GetStrokeWidth(obj, ctypes.byref(self.f[0]))
            width = max(0.25, self.f[0].value * abs(m[0] * m[3] - m[1] * m[2]) ** 0.5)
        dashed = line is not None and raw.FPDFPageObj_GetDashCount(obj) > 0
        outlines = self._outlines(obj, m)
        if not outlines:
            return
        rects = [self._around(p) for p, curved in outlines if not curved and _is_rect(p)]
        if "" in (fill, line) or (len(rects) < len(outlines) and not self._straight(outlines, fill)):
            box = _cut(self._around([p for points, _ in outlines for p in points]), clip)
            if box:
                self.out.append(Art(*box))
            return
        if fill is not None and line is None and len(rects) == 2 and self._frame(rects, fill, clip):
            return
        for points, _ in outlines:
            if _is_rect(points):
                self._rect(self._around(points), fill, line, width, dashed, clip)
            elif line is not None:
                for (ax, ay), (bx, by) in zip(points, points[1:]):
                    level = abs(ay - by) <= abs(ax - bx)
                    at = (ay + by) / 2 if level else (ax + bx) / 2
                    ends = sorted((ax, bx) if level else (ay, by))
                    self._stroke(level, at, *ends, width, line, dashed, clip)

    def _straight(self, outlines, fill):
        """Only level and upright lines, and nothing filled but rectangles."""
        for points, curved in outlines:
            if curved or (fill is not None and not _is_rect(points)):
                return False
            if any(min(abs(ax - bx), abs(ay - by)) > 0.6 for (ax, ay), (bx, by) in zip(points, points[1:])):
                return False
        return True

    def _frame(self, rects, fill, clip):
        """A frame drawn as a box with a box cut out of it."""
        a, b = sorted(rects, key=lambda r: (r[0] - r[2]) * (r[3] - r[1]))
        sides = (b[0] - a[0], b[1] - a[1], a[2] - b[2], a[3] - b[3])
        if min(sides) < 0.05 or max(sides) > 2 * THIN:
            return False
        width = sum(sides) / 4
        self._rect((a[0] + width / 2, a[1] + width / 2, a[2] - width / 2, a[3] - width / 2), None, fill, width,
                   False, clip)
        return True

    def _rect(self, box, fill, line, width, dashed, clip):
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        if min(w, h) <= THIN and max(w, h) > 2 * min(w, h):
            level = w >= h
            at = (y0 + y1) / 2 if level else (x0 + x1) / 2
            self._stroke(level, at, *((x0, x1) if level else (y0, y1)), max(0.25, min(w, h) + width),
                         fill if line is None else line, dashed, clip)
            return
        shown = _cut(box, clip)
        if not shown:
            return
        if line is not None and shown != box:  # only the sides that aren't clipped away
            for level, at, a, b in ((True, y0, x0, x1), (True, y1, x0, x1), (False, x0, y0, y1), (False, x1, y0, y1)):
                self._stroke(level, at, a, b, width, line, dashed, clip)
            line = None
        if (fill is not None or line is not None) and shown[2] - shown[0] > 0.5 and shown[3] - shown[1] > 0.5:
            self.out.append(Box(*shown, fill, line, width))

    def _stroke(self, level, at, a, b, width, color, dashed, clip):
        if clip:
            lo, hi, low, high = (clip[1], clip[3], clip[0], clip[2]) if level else (clip[0], clip[2], clip[1], clip[3])
            if at + width / 2 < lo - 0.1 or at - width / 2 > hi + 0.1:
                return
            a, b = max(a, low), min(b, high)
        if b - a > 0.5:
            self.out.append(Stroke(a, at, b, at, width, color, dashed) if level else
                            Stroke(at, a, at, b, width, color, dashed))


def _joined(things):
    """Things with the pieces of one line, drawn end to end or twice, as one."""
    out, lines = [], {}
    for t in things:
        if not isinstance(t, Stroke) or t.dashed:
            out.append(t)
            continue
        at, a, b = (t.y0, t.x0, t.x1) if t.level else (t.x0, t.y0, t.y1)
        for near in (round(at * 2) - 1, round(at * 2), round(at * 2) + 1):
            for k in lines.get((t.level, near, t.color), ()):
                o = out[k]
                oa, ob = (o.x0, o.x1) if o.level else (o.y0, o.y1)
                if abs((o.y0 if o.level else o.x0) - at) <= 0.35 and a <= ob + 0.6 and b >= oa - 0.6:
                    a, b, wide = min(a, oa), max(b, ob), max(o.width, t.width)
                    out[k] = (o._replace(x0=a, x1=b, width=wide) if o.level else o._replace(y0=a, y1=b, width=wide))
                    break
            else:
                continue
            break
        else:
            lines.setdefault((t.level, round(at * 2), t.color), []).append(len(out))
            out.append(t)
    return out


def read(page, geometry, most=20000):
    """What is drawn on the pdfium ``page``, in the order it is drawn, or
    None when there are more than ``most`` things (a map: it is a picture)."""
    import pypdfium2.raw as raw

    reader = _Reader(geometry)
    count = raw.FPDFPage_CountObjects(page)
    if count > 4 * most:
        return None
    reader.walk(count, raw.FPDFPage_GetObject, page, (1, 0, 0, 1, 0, 0), (0, 0, geometry.width, geometry.height))
    return _joined(reader.out) if len(reader.out) <= most else None
