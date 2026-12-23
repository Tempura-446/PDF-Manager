# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What each entity of a DXF drawing looks like, as lines, true curves, fills
and text (dxf.py puts it on paper).

An item is one of

- ("path", [subpath, ...]): lines and cubic curves to draw,
- ("fill", [subpath, ...]): an area to fill, holes left out (even-odd),
- ("text", (x, y), height, turn in degrees, text, how wide compared to usual)

and a subpath is ((x, y) where it starts, [("L", p) or ("C", c1, c2, p), ...],
whether it's closed), all in drawing units.
"""

from __future__ import annotations

import logging
import math
import re

from pdfmanager import curves

MAX_POINTS = 100_000
MAX_HATCH_LINES = 20_000
# How high a capital letter of Helvetica is, and how wide its characters are, for a size of 1.
CAP_HEIGHT = 0.718
_WIDTHS = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 278, 278, 584, 584, 584, 556, 1015,
           667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611,
           278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278,
           556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
CURVED = {"CIRCLE", "ARC", "ELLIPSE", "SPLINE", "HELIX", "LWPOLYLINE", "POLYLINE"}


def text_width(text: str) -> float:
    """How wide ``text`` is in Helvetica, for a size of 1."""
    return sum(_WIDTHS[ord(c) - 32] if 32 <= ord(c) < 127 else 400 if c in "°·" else 556 for c in text) / 1000.0


def decode_text(text: str) -> str:
    """Expand AutoCAD control codes (%%c -> Ø, %%p -> ±, %%d -> °, \\U+XXXX) in DXF TEXT."""
    if not text:
        return ""
    s = re.sub(r"%%[cC]", "\u00d8", text)
    s = re.sub(r"%%[pP]", "\u00b1", s)
    s = re.sub(r"%%[dD]", "\u00b0", s)
    s = re.sub(r"%%[uUoOkK]", "", s)
    return re.sub(r"\\[uU]\+([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), s)


def _finite(*values):
    return all(math.isfinite(v) and abs(v) < 1e12 for v in values)


def _polygon(points, closed=True):
    pts = [(float(p[0]), float(p[1])) for p in points]
    pts = [p for p in pts if _finite(*p)][:MAX_POINTS]
    return (pts[0], [("L", p) for p in pts[1:]], closed) if len(pts) > 1 else None


def _subpaths(path, closed=False):
    """An ezdxf Path as subpaths."""
    out = []
    for part in path.sub_paths() if path.has_sub_paths else [path]:
        if len(part) == 0:
            continue
        at = part.start
        start, steps = (at.x, at.y), []
        for c in part.commands():
            if len(steps) >= MAX_POINTS:
                break
            end = c.end
            name = c.type.name
            if name == "CURVE4_TO":
                steps.append(("C", (c.ctrl1.x, c.ctrl1.y), (c.ctrl2.x, c.ctrl2.y), (end.x, end.y)))
            elif name == "CURVE3_TO":  # the same curve, as a cubic one
                q = c.ctrl
                steps.append(("C", (at.x + (q.x - at.x) * 2 / 3, at.y + (q.y - at.y) * 2 / 3), (end.x + (q.x - end.x) * 2 / 3, end.y + (q.y - end.y) * 2 / 3), (end.x, end.y)))
            elif end != at:
                steps.append(("L", (end.x, end.y)))
            at = end
        shut = closed or (len(steps) > 1 and part.is_closed)
        if shut and steps and steps[-1][0] == "L" and math.dist(steps[-1][1], start) < 1e-9:
            steps.pop()  # (closing it draws that line)
        if steps and all(_finite(*p) for p in [start, *(q for s in steps for q in s[1:])]):
            out.append((start, steps, shut))
    return out


def _hatch(ent):
    from ezdxf import path as ezpath

    if not ent.dxf.get("solid_fill", 1) and not getattr(ent, "gradient", None):
        # A pattern: its lines, not a block of colour over what's under it.
        from ezdxf.render import hatching

        lines = []
        for a, b in hatching.hatch_entity(ent):
            if len(lines) >= MAX_HATCH_LINES:
                return []
            if _finite(a.x, a.y, b.x, b.y):
                lines.append(((a.x, a.y), [("L", (b.x, b.y))], False))
        return [("path", lines)] if lines else []
    subs = [s for p in ezpath.from_hatch(ent) for s in _subpaths(p, closed=True)]
    return [("fill", subs)] if subs else []


def _placed(where, across, down, text, height, turn, wide=1.0):
    """A line of text whose place is given for its left edge and base line plus
    ``across`` (0 to 1 of its width) and ``down`` (from the base line up)."""
    size = height / CAP_HEIGHT
    dx, dy = -across * text_width(text) * size * wide, -down
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return ("text", (where[0] + dx * c - dy * s, where[1] + dx * s + dy * c), height, turn, text, wide)


def _text(ent):
    text = decode_text(str(ent.dxf.get("text", "") or "")).strip("\r\n")
    height = float(ent.dxf.get("height", 2.5) or 2.5)
    turn = float(ent.dxf.get("rotation", 0.0) or 0.0)
    wide = float(ent.dxf.get("width", 1.0) or 1.0)
    ocs = ent.ocs()
    halign, valign = int(ent.dxf.get("halign", 0) or 0), int(ent.dxf.get("valign", 0) or 0)
    at, other = ent.dxf.insert, ent.dxf.get("align_point")
    across = down = 0.0
    if (halign or valign) and other is not None:
        a, b = ocs.to_wcs(at), ocs.to_wcs(other)
        if halign in (3, 5):  # between two points: as wide as that
            length = math.hypot(b.x - a.x, b.y - a.y)
            if length > 0 and text:
                turn = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
                natural = text_width(text) / CAP_HEIGHT
                if halign == 3:
                    height = length / natural
                else:
                    wide = length / (natural * height)
                if _finite(a.x, a.y, height, turn, wide):
                    return [("text", (a.x, a.y), height, turn, text, wide)]
            return []
        at = other
        across = {1: 0.5, 2: 1.0, 4: 0.5}.get(halign, 0.0)
        down = height * (0.5 if halign == 4 or valign == 2 else 1.0 if valign == 3 else -0.25 if valign == 1 else 0.0)
    p = ocs.to_wcs(at)
    if ent.dxf.get("extrusion") is not None and ent.dxf.extrusion.z < 0:  # seen from behind (a mirrored block)
        turn = 180.0 - turn
        across = 1.0 - across
        turn += 180.0
    if not text.strip() or not _finite(p.x, p.y, height, turn, wide) or height <= 0:
        return []
    return [_placed((p.x, p.y), across, down, text, height, turn, max(0.05, abs(wide)))]


def _mtext(ent):
    text = ent.plain_text()
    height = float(ent.dxf.get("char_height", 2.5) or 2.5)
    turn = float(ent.get_rotation() or 0.0)
    p = ent.dxf.insert
    lines = [decode_text(line).rstrip() for line in text.splitlines()]
    if not any(lines) or not _finite(p.x, p.y, height, turn) or height <= 0:
        return []
    spacing = height * 5 / 3 * float(ent.dxf.get("line_spacing_factor", 1.0) or 1.0)
    attached = int(ent.dxf.get("attachment_point", 1) or 1) - 1
    across, row = (attached % 3) / 2.0, attached // 3
    block = height + spacing * (len(lines) - 1)
    top = {0: 0.0, 1: block / 2, 2: block}.get(row, 0.0)  # the top of the text above its place
    out = []
    for i, line in enumerate(lines):
        if line:
            out.append(_placed((p.x, p.y), across, -(top - height - spacing * i), line, height, turn))
    return out


def items(ent) -> list:
    """What ``ent`` draws; empty for what isn't drawn or can't be read."""
    from ezdxf import path as ezpath

    kind = ent.dxftype()
    try:
        if kind == "LINE":
            s, e = ent.dxf.start, ent.dxf.end
            return [("path", [((s.x, s.y), [("L", (e.x, e.y))], False)])] if _finite(s.x, s.y, e.x, e.y) else []
        if kind in CURVED:
            if kind in ("CIRCLE", "ARC") and not (0 < abs(ent.dxf.radius) <= 1e9):
                return []
            if kind == "POLYLINE" and not (ent.is_2d_polyline or ent.is_3d_polyline):
                return [i for face in ent.virtual_entities() for i in items(face)]
            # (Curves of an eighth of a circle at most: off by 4 parts in a million.)
            pieces = 4 if kind in ("LWPOLYLINE", "POLYLINE") else 8
            if kind == "ARC":
                pieces = max(1, math.ceil(((ent.dxf.end_angle - ent.dxf.start_angle) % 360 or 360) / 45 - 1e-6))
            elif kind == "ELLIPSE":
                pieces = max(2, math.ceil(((ent.dxf.end_param - ent.dxf.start_param) % math.tau or math.tau) / (math.pi / 4) - 1e-6))
            subs = _subpaths(ezpath.make_path(ent, segments=pieces), closed=kind == "CIRCLE" or bool(getattr(ent, "is_closed", False) or (kind == "LWPOLYLINE" and ent.closed)))
            return [("path", subs)] if subs else []
        if kind in ("SOLID", "TRACE"):
            poly = _polygon(ent.wcs_vertices())
            return [("fill", [poly])] if poly else []
        if kind == "3DFACE":
            poly = _polygon(ent.wcs_vertices())
            return [("path", [poly])] if poly else []
        if kind in ("HATCH", "MPOLYGON"):
            return _hatch(ent)
        if kind in ("TEXT", "ATTRIB"):
            return [] if kind == "ATTRIB" and ent.is_invisible else _text(ent)
        if kind == "MTEXT":
            return _mtext(ent)
    except Exception as exc:  # one odd entity mustn't cost the rest of the drawing
        logging.getLogger("zpdf").debug("cadread.items(%s): %s", kind, exc)
    return []


def reach(item):
    """The points that say how far an item reaches."""
    if item[0] == "text":
        _, (x, y), height, turn, text, wide = item
        long, c, s = text_width(text) * height / CAP_HEIGHT * wide, math.cos(math.radians(turn)), math.sin(math.radians(turn))
        return [(x + a * c - b * s, y + a * s + b * c) for a in (0, long) for b in (0, height)]
    pts = []
    for start, steps, _ in item[1]:
        at = start
        pts.append(at)
        for step in steps:
            if step[0] == "C":
                pts += [curves.cubic_point((at, *step[1:]), t) for t in (0.25, 0.5, 0.75)]
            at = step[-1]
            pts.append(at)
    return pts
