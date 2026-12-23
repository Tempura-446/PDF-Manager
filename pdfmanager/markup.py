# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Comments and markup on pages: sticky notes, underline, strikeout and
shapes (rectangle, ellipse, cloud, line, arrow), and the comments on any
annotation (change, reply, delete).

They are written as standard PDF annotations with their own appearance
streams, so every viewer, printer and pdfium-based tool (flatten, redact)
shows them the same as the reader did. Coordinates are in the page's own
PDF space (points, origin at the bottom left of the media box).

A change is a dict:

    {"op": "add", "page": 1, "kind": "note", "at": [x, y], "text": "..."}
    {"op": "add", "page": 1, "kind": "underline" | "strikeout", "rects": [[x0, y0, x1, y1], ...]}
    {"op": "add", "page": 1, "kind": "rect" | "ellipse" | "cloud", "rect": [x0, y0, x1, y1]}
    {"op": "add", "page": 1, "kind": "line" | "arrow", "points": [[x0, y0], [x1, y1]]}
    {"op": "text", "page": 1, "id": "12R", "text": "..."}     (the comment of an annotation)
    {"op": "reply", "page": 1, "id": "12R", "text": "..."}
    {"op": "delete", "page": 1, "id": "12R"}                  (with its popup and replies)
    {"op": "change", "page": 1, "id": "12R", ...}             (a markup of ZPDF's own, after placing: see change_markup)
    {"op": "add", "page": 1, "kind": "link", "rect": [...], "url": "https://..." | "to_page": 3}
    {"op": "link", "page": 1, "id": "12R", "url": "..." | "to_page": 3}   (where a link goes)
    {"op": "add", "page": 1, "kind": "stamp", "rect": [...], "label": "APPROVED",
     "dated": true}                     (a rubber stamp; dated adds "by NAME, DATE")

``add`` also takes "color" ("#rrggbb"), "width" (points, shapes) and
"text" (the comment). ``id`` is pdf.js's id of an annotation in the file
given: its object number followed by "R" (and the generation, if not 0).
"""

import getpass
import math
import re
import secrets
import time

from pypdf.generic import (ArrayObject, BooleanObject, DecodedStreamObject, DictionaryObject, NullObject,
                           FloatObject, NameObject, NumberObject, TextStringObject)

from pdfmanager import core, viewports

KINDS = ("note", "underline", "strikeout", "rect", "ellipse", "cloud", "line", "arrow", "measure", "link",
         "stamp", "polycloud", "polyline", "callout", "dimension")
DRAWING_KINDS = ("polycloud", "polyline", "callout", "dimension")  # see "construction markups" below
DEFAULT_COLORS = {"note": "#f5c400", "underline": "#1f4fd8", "strikeout": "#d52b1e"}
PRINT = 4  # annotation flag: printed with the page
NOTE_SIZE = 20


def default_author():
    try:
        return getpass.getuser()
    except Exception:  # no user name available (some services, containers)
        return "ZPDF"


def _pdf_date(now=None):
    stamp = time.localtime(now)
    offset = -time.timezone if not stamp.tm_isdst else -time.altzone
    sign = "+" if offset >= 0 else "-"
    hours, minutes = divmod(abs(offset) // 60, 60)
    return time.strftime("D:%Y%m%d%H%M%S", stamp) + f"{sign}{hours:02d}'{minutes:02d}'"


def _color(value, default):
    text = value if isinstance(value, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", value or "") else default
    text = text.lstrip("#")
    return [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise core.PdfManagerError("a position in the change is not a number") from None
    if not math.isfinite(number):
        raise core.PdfManagerError("a position in the change is not a number")
    return number


def _rect(values):
    try:
        x0, y0, x1, y1 = (_num(v) for v in values)
    except (TypeError, ValueError):
        raise core.PdfManagerError("a box needs four numbers") from None
    return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]


def _fmt(value):
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def _rgb(color, stroke=True):
    return " ".join(_fmt(c) for c in color) + (" RG" if stroke else " rg")


def _appearance(writer, bbox, content, resources=None):
    """An appearance stream (/AP /N) drawing ``content``, in page coordinates."""
    stream = DecodedStreamObject()
    stream.set_data(content.encode("latin-1"))
    stream.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                   NameObject("/BBox"): ArrayObject(FloatObject(v) for v in bbox),
                   NameObject("/Resources"): resources if resources is not None else DictionaryObject()})
    return DictionaryObject({NameObject("/N"): writer._add_object(stream)})


def _ellipse_path(x0, y0, x1, y1):
    k = 0.5523
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    f = _fmt
    return (f"{f(cx + rx)} {f(cy)} m "
            f"{f(cx + rx)} {f(cy + k * ry)} {f(cx + k * rx)} {f(cy + ry)} {f(cx)} {f(cy + ry)} c "
            f"{f(cx - k * rx)} {f(cy + ry)} {f(cx - rx)} {f(cy + k * ry)} {f(cx - rx)} {f(cy)} c "
            f"{f(cx - rx)} {f(cy - k * ry)} {f(cx - k * rx)} {f(cy - ry)} {f(cx)} {f(cy - ry)} c "
            f"{f(cx + k * rx)} {f(cy - ry)} {f(cx + rx)} {f(cy - k * ry)} {f(cx + rx)} {f(cy)} c")


def _cloud_path(x0, y0, x1, y1, bump):
    """A cloud's outline around the box: half-circle bumps along each side,
    bulging outwards, each about ``bump`` points across."""
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]  # anticlockwise: outward is to the right
    parts, start = [], True
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        length = math.hypot(bx - ax, by - ay)
        count = max(1, round(length / bump))
        nx, ny = (by - ay) / length, -(bx - ax) / length  # outward normal
        for i in range(count):
            px, py = ax + (bx - ax) * i / count, ay + (by - ay) * i / count
            qx, qy = ax + (bx - ax) * (i + 1) / count, ay + (by - ay) * (i + 1) / count
            h = length / count / 2 * 4 / 3  # a half circle as one Bézier curve
            if start:
                parts.append(f"{_fmt(px)} {_fmt(py)} m")
                start = False
            parts.append(f"{_fmt(px + nx * h)} {_fmt(py + ny * h)} {_fmt(qx + nx * h)} {_fmt(qy + ny * h)} "
                         f"{_fmt(qx)} {_fmt(qy)} c")
    return " ".join(parts) + " h"


def _note_icon(x, y, color):
    """A speech bubble NOTE_SIZE points square with its top left at x, y."""
    s, f = NOTE_SIZE, _fmt
    left, bottom, right, top = x + 1, y - s + 5, x + s - 1, y - 1
    lines = " ".join(f"{f(left + 4)} {f(top - 5 - 4 * i)} m {f(right - 4)} {f(top - 5 - 4 * i)} l"
                     for i in range(3))
    return (f"{_rgb(color, False)} 0.25 0.25 0.25 RG 0.8 w "
            f"{f(left)} {f(bottom)} m {f(left + 4)} {f(bottom)} l {f(left + 2)} {f(y - s + 1)} l "
            f"{f(left + 9)} {f(bottom)} l {f(right)} {f(bottom)} l {f(right)} {f(top)} l "
            f"{f(left)} {f(top)} l h B 0.5 w {lines} S")


def _base(writer, page_ref, subtype, rect, color, author, text):
    now = _pdf_date()
    annot = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject(subtype),
        NameObject("/Rect"): ArrayObject(FloatObject(v) for v in rect),
        NameObject("/C"): ArrayObject(FloatObject(c) for c in color),
        NameObject("/T"): TextStringObject(author), NameObject("/M"): TextStringObject(now),
        NameObject("/CreationDate"): TextStringObject(now),
        NameObject("/NM"): TextStringObject("zpdf-" + secrets.token_hex(8)),
        NameObject("/F"): NumberObject(PRINT), NameObject("/P"): page_ref,
    })
    if text:
        annot[NameObject("/Contents")] = TextStringObject(text)
    return annot


def _add(writer, page, page_ref, change, author):
    """Make the annotation ``change`` asks for and put it on ``page``: a
    reference to it (what goes with it, a note's popup, is put there too)."""
    kind = change.get("kind")
    if kind not in KINDS:
        raise core.PdfManagerError(f"unknown kind of annotation: {kind!r}")
    added = _build(writer, page, page_ref, change, author, kind)
    annots = page.get("/Annots")
    if annots is None:
        page[NameObject("/Annots")] = ArrayObject()
        annots = page["/Annots"]
    annots.get_object().extend(added)
    if kind in CHANGEABLE:
        # What drew it, said in so many words: describe() then needn't work it out from how
        # it looks (a comment written on it later can't make it look like something else).
        added[0].get_object()[NameObject("/ZPDFKind")] = TextStringObject(kind)
    return added[0]


def _build(writer, page, page_ref, change, author, kind):
    """The annotation of ``kind`` that ``change`` asks for, as objects of
    ``writer`` not yet on any page: [a reference to it, and to what goes with it]."""
    if kind == "link":
        annot = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): ArrayObject(FloatObject(v) for v in _rect(change.get("rect") or ())),
            NameObject("/Border"): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(0)]),
            NameObject("/F"): NumberObject(PRINT), NameObject("/P"): page_ref})
        _set_target(writer, annot, change)
        return [writer._add_object(annot)]
    if kind == "stamp":
        return [_stamp(writer, page, page_ref, change, author)]
    if kind == "measure":
        return _measure(writer, page_ref, change, author)
    if kind in DRAWING_KINDS:
        return [writer._add_object(_drawing_markup(writer, page, page_ref, change, author))]
    color = _color(change.get("color"), DEFAULT_COLORS.get(kind, "#d52b1e"))
    text = str(change.get("text") or "")
    width = max(0.25, min(_num(change.get("width", 2)), 50))
    added = []
    if kind == "note":
        x, y = (_num(v) for v in change.get("at", ())[:2])
        rect, popup_rect = _note_rects(x, y)
        annot = _base(writer, page_ref, "/Text", rect, color, author, text)
        annot.update({NameObject("/Name"): NameObject("/Comment"),
                      NameObject("/Open"): BooleanObject(False),
                      NameObject("/AP"): _appearance(writer, rect, _note_icon(x, y, color))})
        ref = writer._add_object(annot)
        popup = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Popup"),
            NameObject("/Rect"): ArrayObject(FloatObject(v) for v in popup_rect),
            NameObject("/Parent"): ref, NameObject("/Open"): BooleanObject(False), NameObject("/F"): NumberObject(0)})
        annot[NameObject("/Popup")] = writer._add_object(popup)
        added = [ref, annot.raw_get("/Popup")]  # (by reference: one popup, not a second copy in the page's list)
    elif kind in ("underline", "strikeout"):
        boxes = [_rect(r) for r in change.get("rects") or []]
        boxes = [b for b in boxes if b[2] > b[0] and b[3] > b[1]]
        if not boxes:
            raise core.PdfManagerError("select some text first")
        quads, strokes = [], []
        for x0, y0, x1, y1 in boxes:
            quads += [x0, y1, x1, y1, x0, y0, x1, y0]
            h = y1 - y0
            thick = max(0.5, h / 14)
            at = y0 + h * (0.42 if kind == "strikeout" else 0.1)
            strokes.append(f"{_fmt(thick)} w {_fmt(x0)} {_fmt(at)} m {_fmt(x1)} {_fmt(at)} l S")
        rect = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                max(b[3] for b in boxes)]
        annot = _base(writer, page_ref, "/Underline" if kind == "underline" else "/StrikeOut", rect,
                      color, author, text)
        annot[NameObject("/QuadPoints")] = ArrayObject(FloatObject(v) for v in quads)
        annot[NameObject("/AP")] = _appearance(writer, rect, f"{_rgb(color)} " + " ".join(strokes))
        added = [writer._add_object(annot)]
    elif kind in ("rect", "ellipse", "cloud"):
        x0, y0, x1, y1 = _rect(change.get("rect") or ())
        if x1 - x0 < 1 or y1 - y0 < 1:
            raise core.PdfManagerError("draw the shape bigger")
        dash_arr, dash_name = _dash_spec(change, width)
        fill_op = _fill_opacity(change)
        border = DictionaryObject({NameObject("/W"): FloatObject(width), NameObject("/S"): NameObject("/S")})
        _apply_border_dash(border, dash_arr)
        if kind == "cloud":
            bump = max(10.0, width * 6)
            pad = bump / 2 * 4 / 3 * 0.75 + width  # how far the bumps reach out
            rect = [x0 - pad, y0 - pad, x1 + pad, y1 + pad]
            annot = _base(writer, page_ref, "/Polygon", rect, color, author, text)
            annot[NameObject("/Vertices")] = ArrayObject(FloatObject(v) for v in [x0, y0, x1, y0, x1, y1, x0, y1])
            annot[NameObject("/BE")] = DictionaryObject({NameObject("/S"): NameObject("/C"),
                                                         NameObject("/I"): NumberObject(1)})
            path = _cloud_path(x0, y0, x1, y1, bump)
        else:
            half = width / 2
            rect = [x0 - half, y0 - half, x1 + half, y1 + half]
            annot = _base(writer, page_ref, "/Square" if kind == "rect" else "/Circle", rect, color, author, text)
            annot[NameObject("/RD")] = ArrayObject(FloatObject(half) for _ in range(4))
            path = (f"{_fmt(x0)} {_fmt(y0)} {_fmt(x1 - x0)} {_fmt(y1 - y0)} re" if kind == "rect"
                    else _ellipse_path(x0, y0, x1, y1))
        annot[NameObject("/BS")] = border
        if dash_name != "solid":
            annot[NameObject("/ZPDFDash")] = TextStringObject(dash_name)
        resources = None
        fill_cmd = ""
        if fill_op > 0:
            annot[NameObject("/IC")] = ArrayObject(FloatObject(c) for c in color)
            annot[NameObject("/ZPDFFillOpacity")] = FloatObject(fill_op)
            resources = DictionaryObject({NameObject("/ExtGState"): DictionaryObject({
                NameObject("/G0"): DictionaryObject({NameObject("/Type"): NameObject("/ExtGState"),
                                                     NameObject("/ca"): FloatObject(fill_op)})})})
            fill_cmd = f"q /G0 gs {_rgb(color, False)} {path} f Q "
        annot[NameObject("/AP")] = _appearance(
            writer, rect, f"{fill_cmd}{_rgb(color)} {_fmt(width)} w 1 j {_dash_cmd(dash_arr)}{path} S", resources)
        added = [writer._add_object(annot)]
    else:  # line, arrow
        try:
            (ax, ay), (bx, by) = [(_num(p[0]), _num(p[1])) for p in change.get("points")[:2]]
        except (TypeError, ValueError, IndexError):
            raise core.PdfManagerError("a line needs two points") from None
        length = math.hypot(bx - ax, by - ay)
        if length < 1:
            raise core.PdfManagerError("draw the line longer")
        dash_arr, dash_name = _dash_spec(change, width)
        head = max(9.0, width * 4) if kind == "arrow" else 0
        pad = head + width
        rect = [min(ax, bx) - pad, min(ay, by) - pad, max(ax, bx) + pad, max(ay, by) + pad]
        annot = _base(writer, page_ref, "/Line", rect, color, author, text)
        annot[NameObject("/L")] = ArrayObject(FloatObject(v) for v in [ax, ay, bx, by])
        border = DictionaryObject({NameObject("/W"): FloatObject(width)})
        _apply_border_dash(border, dash_arr)
        annot[NameObject("/BS")] = border
        if dash_name != "solid":
            annot[NameObject("/ZPDFDash")] = TextStringObject(dash_name)
        content = f"q {_rgb(color)} {_fmt(width)} w 1 J {_dash_cmd(dash_arr)}"
        if kind == "arrow":
            annot[NameObject("/LE")] = ArrayObject([NameObject("/None"), NameObject("/ClosedArrow")])
            annot[NameObject("/IC")] = ArrayObject(FloatObject(c) for c in color)
            ux, uy = (bx - ax) / length, (by - ay) / length
            baseX, baseY = bx - ux * head, by - uy * head  # the shaft ends where the head begins
            wing = head * 0.45
            content += (f"{_fmt(ax)} {_fmt(ay)} m {_fmt(baseX)} {_fmt(baseY)} l S Q {_rgb(color, False)} "
                        f"{_fmt(bx)} {_fmt(by)} m {_fmt(baseX - uy * wing)} {_fmt(baseY + ux * wing)} l "
                        f"{_fmt(baseX + uy * wing)} {_fmt(baseY - ux * wing)} l h f")
        else:
            content += f"{_fmt(ax)} {_fmt(ay)} m {_fmt(bx)} {_fmt(by)} l S Q"
        annot[NameObject("/AP")] = _appearance(writer, rect, content)
        added = [writer._add_object(annot)]
    return added


def _dash_spec(change, width):
    """Dash pattern array and canonical name for optional ``dash`` style."""
    name = str(change.get("dash") or "solid").strip().lower()
    if name == "dashed":
        return [max(4.0, width * 3.0), max(3.0, width * 2.0)], "dashed"
    if name == "dotted":
        return [max(1.0, width), max(2.5, width * 2.0)], "dotted"
    return None, "solid"


def _apply_border_dash(border, dash_arr):
    if dash_arr:
        border[NameObject("/S")] = NameObject("/D")
        border[NameObject("/D")] = ArrayObject(FloatObject(v) for v in dash_arr)


def _dash_cmd(dash_arr):
    return f"[{' '.join(_fmt(v) for v in dash_arr)}] 0 d " if dash_arr else ""


def _fill_opacity(change):
    raw = change.get("fill_opacity")
    if raw is None or raw == "":
        return 0.0
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(val) or val <= 0:
        return 0.0
    return min(1.0, val)


# ---- rubber stamps ----------------------------------------------------------------

# Acrobat's names for its standard stamps, so other readers recognise them.
STAMP_NAMES = {"APPROVED": "/Approved", "NOT APPROVED": "/NotApproved", "DRAFT": "/Draft",
               "FINAL": "/Final", "CONFIDENTIAL": "/Confidential", "FOR COMMENT": "/ForComment",
               "EXPERIMENTAL": "/Experimental", "EXPIRED": "/Expired", "AS IS": "/AsIs",
               "SOLD": "/Sold", "TOP SECRET": "/TopSecret", "DEPARTMENTAL": "/Departmental",
               "NOT FOR PUBLIC RELEASE": "/NotForPublicRelease",
               "FOR PUBLIC RELEASE": "/ForPublicRelease"}
STAMP_COLORS = {"APPROVED": "#1f8a3b", "FINAL": "#1f8a3b", "RECEIVED": "#1f4fd8",
                "REVIEWED": "#1f4fd8", "FOR COMMENT": "#1f4fd8", "DRAFT": "#d52b1e",
                "NOT APPROVED": "#d52b1e", "CONFIDENTIAL": "#d52b1e", "VOID": "#d52b1e",
                # the answers to a submittal (shop drawings sent for review)
                "APPROVED AS NOTED": "#1f8a3b", "REVISE AND RESUBMIT": "#d52b1e", "REJECTED": "#d52b1e",
                "FOR INFORMATION": "#1f4fd8", "NOT FOR CONSTRUCTION": "#d52b1e"}


def _stamp(writer, page, page_ref, change, author):
    return writer._add_object(stamp_annotation(writer, page, page_ref, change, author))


def stamp_annotation(writer, page, page_ref, change, author):
    """A rubber stamp: the label in bold capitals in a rounded frame, with
    "by NAME, DATE" under it when ``dated``. Drawn upright as the page is
    shown, whatever the page's /Rotate."""
    label = " ".join(str(change.get("label") or "").split()).upper()[:60]
    if not label:
        raise core.PdfManagerError("a stamp needs words, e.g. APPROVED")
    x0, y0, x1, y1 = _rect(change.get("rect") or ())
    if x1 - x0 < 8 or y1 - y0 < 8:
        raise core.PdfManagerError("draw the stamp bigger")
    color = _color(change.get("color"), STAMP_COLORS.get(label, "#d52b1e"))
    turn = core.quarter_turn(page.get("/Rotate", 0))
    w, h = (y1 - y0, x1 - x0) if turn in (90, 270) else (x1 - x0, y1 - y0)
    # Local drawing space: (0, 0)-(w, h) upright on screen -> the page.
    matrix = {0: (1, 0, 0, 1, x0, y0), 90: (0, 1, -1, 0, x1, y0), 180: (-1, 0, 0, -1, x1, y1),
              270: (0, -1, 1, 0, x0, y1)}[turn]
    sub = ""
    if change.get("dated"):
        when = time.strftime("%d %b %Y, %H:%M")
        sub = f"by {author}, {when}" if author else when
    line = max(1.0, min(w, h) * 0.05)
    inset = line / 2 + 0.5
    r = min(w, h) * 0.18
    f = _fmt
    frame = (f"{f(inset + r)} {f(inset)} m {f(w - inset - r)} {f(inset)} l "
             f"{f(w - inset)} {f(inset)} {f(w - inset)} {f(inset + r)} v "
             f"{f(w - inset)} {f(h - inset - r)} l {f(w - inset)} {f(h - inset)} {f(w - inset - r)} {f(h - inset)} y "
             f"{f(inset + r)} {f(h - inset)} l {f(inset)} {f(h - inset)} {f(inset)} {f(h - inset - r)} v "
             f"{f(inset)} {f(inset + r)} l {f(inset)} {f(inset)} {f(inset + r)} {f(inset)} y h")
    room = w - 2 * (inset + line * 2)
    main_size = min((h * (0.5 if sub else 0.62)), room / max(1.0, _text_width(label, 1, "Helvetica-Bold")))
    sub_size = min(h * 0.17, room / max(1.0, _text_width(sub, 1))) if sub else 0
    block = main_size * 0.72 + (sub_size * 1.25 if sub else 0)
    base = (h - block) / 2 + (sub_size * 1.25 if sub else 0)
    parts = [f"q {' '.join(_fmt(v) for v in matrix)} cm {_rgb(color)} {_rgb(color, False)} {f(line)} w",
             frame + " S",
             f"BT /HelvB {f(main_size)} Tf 1 0 0 1 "
             f"{f((w - _text_width(label, main_size, 'Helvetica-Bold')) / 2)} {f(base)} Tm "
             f"{_pdf_text(label)} Tj ET"]
    if sub:
        parts.append(f"BT /Helv {f(sub_size)} Tf 1 0 0 1 {f((w - _text_width(sub, sub_size)) / 2)} "
                     f"{f(base - sub_size * 1.25)} Tm {_pdf_text(sub)} Tj ET")
    parts.append("Q")
    fonts = DictionaryObject({NameObject("/Font"): DictionaryObject({
        NameObject(name): DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(base_font),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
        for name, base_font in (("/Helv", "/Helvetica"), ("/HelvB", "/Helvetica-Bold"))})})
    rect = [x0, y0, x1, y1]
    annot = _base(writer, page_ref, "/Stamp", rect, color, author, str(change.get("text") or ""))
    annot[NameObject("/Name")] = NameObject(STAMP_NAMES.get(label, "/" + re.sub(r"\W+", "", label.title()) or "/Draft"))
    annot[NameObject("/Subj")] = TextStringObject(label.title())
    annot[NameObject("/AP")] = _appearance(writer, rect, " ".join(parts), fonts)
    return annot


# ---- construction markups: clouds, lines with corners, callouts, dimensions ---------

CALLOUT_SIZE = 10       # points: a callout's words
CALLOUT_WIDTH = 170     # the widest a callout's box gets
DIMENSION_SIZE = 9


def _points(change, least, few):
    try:
        pts = [(_num(p[0]), _num(p[1])) for p in change.get("points") or []]
    except (TypeError, ValueError, IndexError):
        raise core.PdfManagerError("a point is not a pair of numbers") from None
    out = []
    for p in pts:  # a double click gives the same point twice
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 0.01:
            out.append(p)
    if len(out) < least:
        raise core.PdfManagerError(few)
    return out


def _arrowhead(tip, back, size):
    """A filled arrowhead at ``tip``, pointing away from ``back``: (its
    path, where the shaft should stop)."""
    length = math.hypot(tip[0] - back[0], tip[1] - back[1]) or 1
    ux, uy = (tip[0] - back[0]) / length, (tip[1] - back[1]) / length
    size = min(size, length * 0.6)
    bx, by = tip[0] - ux * size, tip[1] - uy * size
    wing = size * 0.45
    f = _fmt
    return (f"{f(tip[0])} {f(tip[1])} m {f(bx - uy * wing)} {f(by + ux * wing)} l "
            f"{f(bx + uy * wing)} {f(by - ux * wing)} l h f"), (bx, by)


def _polygon_cloud(points, bump):
    """A cloud's outline along a closed outline: half-circle bumps bulging
    outwards along each side, each about ``bump`` points across."""
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
    if area < 0:
        points = points[::-1]  # anticlockwise: outward is to the right of each side
    parts = []
    for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
        length = math.hypot(bx - ax, by - ay)
        if length < 0.01:
            continue
        count = max(1, round(length / bump))
        nx, ny = (by - ay) / length, -(bx - ax) / length
        h = length / count / 2 * 4 / 3  # a half circle as one Bézier curve
        for i in range(count):
            px, py = ax + (bx - ax) * i / count, ay + (by - ay) * i / count
            qx, qy = ax + (bx - ax) * (i + 1) / count, ay + (by - ay) * (i + 1) / count
            if not parts:
                parts.append(f"{_fmt(px)} {_fmt(py)} m")
            parts.append(f"{_fmt(px + nx * h)} {_fmt(py + ny * h)} {_fmt(qx + nx * h)} {_fmt(qy + ny * h)} "
                         f"{_fmt(qx)} {_fmt(qy)} c")
    return " ".join(parts) + " h"


def _upright(page):
    """For words that read upright as the page is shown, whatever its
    /Rotate: (into upright space, back to the page, the "cm" numbers)."""
    a, b, c, d = {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 180: (-1, 0, 0, -1),
                  270: (0, -1, 1, 0)}[core.quarter_turn(page.get("/Rotate", 0))]
    return (lambda p: (a * p[0] + b * p[1], c * p[0] + d * p[1]),
            lambda p: (a * p[0] + c * p[1], b * p[0] + d * p[1]),
            f"{a} {b} {c} {d} 0 0")


def _wrap_words(text, size, room):
    """``text`` in lines no wider than ``room`` (its own line breaks kept)."""
    lines = []
    for para in str(text).splitlines() or [""]:
        line = ""
        for word in para.split():
            trial = f"{line} {word}".strip()
            if line and _text_width(trial, size) > room:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines[:40]


_HELV = {"/Type": "/Font", "/Subtype": "/Type1", "/BaseFont": "/Helvetica", "/Encoding": "/WinAnsiEncoding"}


def _helvetica():
    return DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/Helv"): DictionaryObject(
        {NameObject(k): NameObject(v) for k, v in _HELV.items()})})})


def _drawing_markup(writer, page, page_ref, change, author):
    """A revision cloud ("polycloud": points), a line with corners
    ("polyline": points, "arrow" none/end/both), a callout ("tip" it points
    at, "at" where the words go, "text") or a dimension line ("points",
    "value" its words, "scale" as measurements take it)."""
    kind = change["kind"]
    color = _color(change.get("color"), "#d52b1e")
    width = max(0.25, min(_num(change.get("width", 1.5)), 50))
    text = str(change.get("text") or "")
    f = _fmt
    floats = lambda values: ArrayObject(FloatObject(v) for v in values)  # noqa: E731
    path = lambda pts: " ".join(f"{f(x)} {f(y)} {'m' if i == 0 else 'l'}" for i, (x, y) in enumerate(pts))  # noqa: E731

    def bounds(pts, pad):
        return [min(p[0] for p in pts) - pad, min(p[1] for p in pts) - pad,
                max(p[0] for p in pts) + pad, max(p[1] for p in pts) + pad]

    if kind == "polycloud":
        pts = _points(change, 3, "a cloud needs at least three points")
        dash_arr, dash_name = _dash_spec(change, width)
        fill_op = _fill_opacity(change)
        bump = max(10.0, width * 6)
        rect = bounds(pts, bump / 2 * 4 / 3 * 0.75 + width)
        annot = _base(writer, page_ref, "/Polygon", rect, color, author, text)
        annot[NameObject("/Vertices")] = floats(v for p in pts for v in p)
        annot[NameObject("/BE")] = DictionaryObject({NameObject("/S"): NameObject("/C"), NameObject("/I"): NumberObject(1)})
        border = DictionaryObject({NameObject("/W"): FloatObject(width), NameObject("/S"): NameObject("/S")})
        _apply_border_dash(border, dash_arr)
        annot[NameObject("/BS")] = border
        if dash_name != "solid":
            annot[NameObject("/ZPDFDash")] = TextStringObject(dash_name)
        cloud_p = _polygon_cloud(pts, bump)
        resources = None
        fill_cmd = ""
        if fill_op > 0:
            annot[NameObject("/IC")] = floats(color)
            annot[NameObject("/ZPDFFillOpacity")] = FloatObject(fill_op)
            resources = DictionaryObject({NameObject("/ExtGState"): DictionaryObject({
                NameObject("/G0"): DictionaryObject({NameObject("/Type"): NameObject("/ExtGState"),
                                                     NameObject("/ca"): FloatObject(fill_op)})})})
            fill_cmd = f"q /G0 gs {_rgb(color, False)} {cloud_p} f Q "
        annot[NameObject("/AP")] = _appearance(
            writer, rect, f"{fill_cmd}{_rgb(color)} {f(width)} w 1 j {_dash_cmd(dash_arr)}{cloud_p} S", resources)
        return annot

    if kind == "polyline":
        pts = _points(change, 2, "a line needs at least two points")
        arrow = str(change.get("arrow") or "none").lower()
        if arrow not in ("none", "end", "both"):
            raise core.PdfManagerError("an arrow is none, end or both")
        dash_arr, dash_name = _dash_spec(change, width)
        head = max(9.0, width * 4)
        shaft, heads = list(pts), []
        if arrow in ("end", "both"):
            shape, shaft[-1] = _arrowhead(pts[-1], pts[-2], head)
            heads.append(shape)
        if arrow == "both":
            shape, shaft[0] = _arrowhead(pts[0], pts[1], head)
            heads.append(shape)
        rect = bounds(pts, (head if heads else 0) + width)
        annot = _base(writer, page_ref, "/PolyLine", rect, color, author, text)
        annot[NameObject("/Vertices")] = floats(v for p in pts for v in p)
        border = DictionaryObject({NameObject("/W"): FloatObject(width)})
        _apply_border_dash(border, dash_arr)
        annot[NameObject("/BS")] = border
        if dash_name != "solid":
            annot[NameObject("/ZPDFDash")] = TextStringObject(dash_name)
        content = f"q {_rgb(color)} {f(width)} w 1 J 1 j {_dash_cmd(dash_arr)}{path(shaft)} S Q"
        if heads:
            annot[NameObject("/LE")] = ArrayObject([NameObject("/ClosedArrow" if arrow == "both" else "/None"),
                                                    NameObject("/ClosedArrow")])
            annot[NameObject("/IC")] = floats(color)
            content += f" {_rgb(color, False)} " + " ".join(heads)
        annot[NameObject("/AP")] = _appearance(writer, rect, content)
        return annot

    to_up, to_page, turn = _upright(page)
    if kind == "callout":
        words = " ".join(text.split())
        if not words:
            raise core.PdfManagerError("a callout needs words")
        try:
            tip, at = _point(change.get("tip")), _point(change.get("at"))
        except core.PdfManagerError:
            raise core.PdfManagerError("a callout needs the point it's about and where its words go") from None
        size = max(6.0, min(_num(change.get("size", CALLOUT_SIZE)), 36))
        tx, ty = to_up(tip)
        ax, ay = to_up(at)
        pad, lead = size * 0.45, size * 1.2
        lines = _wrap_words(text.strip(), size, CALLOUT_WIDTH * size / CALLOUT_SIZE)
        box_w = max(_text_width(line, size) for line in lines) + 2 * pad
        box_h = len(lines) * lead + 2 * pad - (lead - size) * 0.5
        right = ax >= tx  # the box goes on the far side of the point it was put at
        x0 = ax if right else ax - box_w
        y0 = ay - box_h / 2
        edge = (x0 if right else x0 + box_w, ay)                 # where the leader meets the box
        knee = (edge[0] - (12 if right else -12), ay)
        head, stop = _arrowhead((tx, ty), knee, max(8.0, width * 4))
        parts = [f"q {turn} cm {_rgb(color)} {_rgb(color, False)} {f(width)} w 1 J 1 j",
                 f"{f(stop[0])} {f(stop[1])} m {f(knee[0])} {f(knee[1])} l {f(edge[0])} {f(edge[1])} l S", head,
                 f"q 1 1 1 rg {f(x0)} {f(y0)} {f(box_w)} {f(box_h)} re B Q",
                 f"0.1 0.1 0.1 rg BT /Helv {f(size)} Tf"]
        for i, line in enumerate(lines):
            parts.append(f"1 0 0 1 {f(x0 + pad)} {f(y0 + box_h - pad - size * 0.8 - i * lead)} Tm {_pdf_text(line)} Tj")
        parts.append("ET Q")
        corners = [to_page(p) for p in ((x0, y0), (x0 + box_w, y0 + box_h))]
        box = [min(c[0] for c in corners), min(c[1] for c in corners), max(c[0] for c in corners), max(c[1] for c in corners)]
        grow = max(8.0, width * 4) + width
        rect = [min(box[0], tip[0] - grow), min(box[1], tip[1] - grow), max(box[2], tip[0] + grow), max(box[3], tip[1] + grow)]
        annot = _base(writer, page_ref, "/FreeText", rect, color, author, text.strip())
        hex_rgb = " ".join(f(c) for c in color)
        annot.update({
            NameObject("/IT"): NameObject("/FreeTextCallout"),
            NameObject("/CL"): floats([*tip, *to_page(knee), *to_page(edge)]),
            NameObject("/LE"): NameObject("/ClosedArrow"),
            NameObject("/DA"): TextStringObject(f"{hex_rgb} rg /Helv {f(size)} Tf"),
            NameObject("/RD"): floats([box[0] - rect[0], box[1] - rect[1], rect[2] - box[2], rect[3] - box[3]]),
            NameObject("/BS"): DictionaryObject({NameObject("/W"): FloatObject(width)}),
            NameObject("/AP"): _appearance(writer, rect, " ".join(parts), _helvetica())})
        if core.quarter_turn(page.get("/Rotate", 0)):
            annot[NameObject("/Rotate")] = NumberObject(core.quarter_turn(page.get("/Rotate", 0)))
        return annot

    # dimension
    pts = _points(change, 2, "a dimension needs two points")[:2]
    (ax, ay), (bx, by) = pts
    if math.hypot(bx - ax, by - ay) < 2:
        raise core.PdfManagerError("draw the dimension longer")
    value = " ".join(str(change.get("value") or "").split())[:80]
    head = max(7.0, width * 4)
    first, stop_a = _arrowhead(pts[0], pts[1], head)
    second, stop_b = _arrowhead(pts[1], pts[0], head)
    length = math.hypot(bx - ax, by - ay)
    nx, ny = -(by - ay) / length, (bx - ax) / length
    ticks = " ".join(f"{f(x - nx * 5)} {f(y - ny * 5)} m {f(x + nx * 5)} {f(y + ny * 5)} l" for x, y in pts)
    content = (f"{_rgb(color)} {_rgb(color, False)} {f(width)} w 1 J {f(stop_a[0])} {f(stop_a[1])} m "
               f"{f(stop_b[0])} {f(stop_b[1])} l S 0.6 w {ticks} S {first} {second}")
    reach = head + width + 5
    if value:
        # Along the line, above it and reading left to right as the page is shown.
        ua, ub = to_up(pts[0]), to_up(pts[1])
        # Left to right; a line that goes (nearly) straight up the page reads
        # upwards, whichever way it leans by a hair.
        upright = abs(ub[0] - ua[0]) <= 0.15 * abs(ub[1] - ua[1])
        if (ub[1] < ua[1]) if upright else (ub[0] < ua[0]):
            ua, ub = ub, ua
        ulen = math.hypot(ub[0] - ua[0], ub[1] - ua[1])
        cos, sin = (ub[0] - ua[0]) / ulen, (ub[1] - ua[1]) / ulen
        size = DIMENSION_SIZE
        wide = _text_width(value, size)
        gap = width / 2 + 3
        ox = (ua[0] + ub[0]) / 2 - cos * wide / 2 - sin * gap
        oy = (ua[1] + ub[1]) / 2 - sin * wide / 2 + cos * gap
        content += (f" q {turn} cm 0.1 0.1 0.1 rg BT /Helv {f(size)} Tf {f(cos)} {f(sin)} {f(-sin)} {f(cos)} "
                    f"{f(ox)} {f(oy)} Tm {_pdf_text(value)} Tj ET Q")
        reach = max(reach, gap + size * 1.2)
    rect = bounds(pts, reach)
    annot = _base(writer, page_ref, "/Line", rect, color, author, value)
    annot.update({
        NameObject("/L"): floats([ax, ay, bx, by]),
        NameObject("/LE"): ArrayObject([NameObject("/ClosedArrow"), NameObject("/ClosedArrow")]),
        NameObject("/IC"): floats(color), NameObject("/IT"): NameObject("/LineDimension"),
        NameObject("/Cap"): BooleanObject(True), NameObject("/CP"): NameObject("/Top"),
        NameObject("/ZPDFWords"): TextStringObject(value),
        NameObject("/BS"): DictionaryObject({NameObject("/W"): FloatObject(width)}),
        NameObject("/AP"): _appearance(writer, rect, content, _helvetica())})
    measure = _measure_dict(change.get("scale")) if isinstance(change.get("scale"), dict) else None
    if measure is not None:
        annot[NameObject("/Measure")] = measure
    return annot


# ---- measurements (the reader's Scale bar), as measurement annotations ----------

LABEL_SIZE = 9  # points
MEASURE_SHAPES = {"distance": "/Line", "path": "/PolyLine", "area": "/Polygon", "circle": "/Circle", "angle": "/PolyLine", "count": "/Circle"}


def _point(value):
    try:
        x, y = value
    except (TypeError, ValueError):
        raise core.PdfManagerError("a measurement point is not a pair of numbers") from None
    return [_num(x), _num(y)]


def _pdf_text(text):
    """``text`` as a PDF string for Helvetica (WinAnsi): (…) with escapes."""
    raw = str(text).encode("cp1252", "replace")
    return "(" + "".join(chr(b) if b not in (0x28, 0x29, 0x5C) else "\\" + chr(b) for b in raw) + ")"


def _text_width(text, size, font="Helvetica"):
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return stringWidth(str(text).encode("cp1252", "replace").decode("cp1252"), font, size)


def _label(x, y, lines, color, size=LABEL_SIZE):
    """A label centred on x, y (on a white backing, so the drawing's lines
    don't run through it): (content, its box)."""
    lines = [line for line in lines if line]
    width = max(_text_width(line, size) for line in lines) + 8
    height = len(lines) * size * 1.2 + 4
    x0, y0 = x - width / 2, y - height / 2
    f = _fmt
    out = [f"q 1 1 1 rg {_rgb(color)} 0.6 w {f(x0)} {f(y0)} {f(width)} {f(height)} re B Q",
           f"q 0.1 0.1 0.1 rg BT /Helv {f(size)} Tf"]
    for i, line in enumerate(lines):
        tx = x - _text_width(line, size) / 2
        ty = y0 + height - 2 - size * 1.2 * (i + 1) + size * 0.25
        out.append(f"1 0 0 1 {f(tx)} {f(ty)} Tm {_pdf_text(line)} Tj")
    out.append("ET Q")
    return " ".join(out), [x0, y0, x0 + width, y0 + height]


def _measure_dict(scale):
    """A /Measure dictionary (rectilinear) for a drawing ``scale`` {ratio,
    units ("ft" or "m"), label}: how much one unit of the page is really."""
    try:
        ratio = float(scale["ratio"])
    except (TypeError, KeyError, ValueError):
        return None
    if not ratio > 0 or not math.isfinite(ratio):
        return None
    metric = scale.get("units") == "m"
    per_point = ratio / 72 * 0.0254 if metric else ratio / 72 / 12  # metres or feet per point

    def fmt(unit, factor, places):
        return DictionaryObject({NameObject("/Type"): NameObject("/NumberFormat"), NameObject("/U"): TextStringObject(unit),
                                 NameObject("/C"): FloatObject(factor), NameObject("/D"): NumberObject(places)})

    # /X turns page units into the largest real unit; /D and /A then say how
    # distances and areas are written, as factors on that unit (ISO 32000
    # 12.9: 1 for the same unit, 12 for the inches left over).
    unit = "m" if metric else "ft"
    x = [fmt(unit, per_point, 1000 if metric else 1)]
    length = [fmt("m", 1, 1000)] if metric else [fmt("ft", 1, 1), fmt("in", 12, 16)]
    area = [fmt("m²" if metric else "sq ft", 1, 100)]
    tall = viewports.stretch(scale.get("tall"))
    return DictionaryObject({
        NameObject("/Type"): NameObject("/Measure"), NameObject("/Subtype"): NameObject("/RL"),
        NameObject("/R"): TextStringObject(str(scale.get("label") or "")[:80]),
        **({NameObject("/Y"): ArrayObject([fmt(unit, per_point * tall, 1000 if metric else 1)]), NameObject("/CYX"): FloatObject(1)} if tall else {}),
        NameObject("/X"): ArrayObject(x), NameObject("/D"): ArrayObject(length), NameObject("/A"): ArrayObject(area),
        NameObject("/O"): ArrayObject([FloatObject(0), FloatObject(0)])})


def _measure(writer, page_ref, change, author):
    """One measurement from the reader as annotation(s); returns their refs."""
    shape = change.get("shape")
    if shape not in MEASURE_SHAPES:
        raise core.PdfManagerError(f"unknown kind of measurement: {shape!r}")
    pts = [_point(p) for p in change.get("points") or []]
    holes = [[_point(p) for p in hole] for hole in change.get("holes") or [] if len(hole) >= 3]
    least = {"area": 3, "angle": 3, "count": 1}.get(shape, 2)
    if len(pts) < least:
        raise core.PdfManagerError("a measurement has too few points")
    color = _color(change.get("color"), "#1f4fd8")
    name, group = str(change.get("label") or "")[:80], str(change.get("group") or "")[:60]
    value, extra = str(change.get("value") or "")[:80], str(change.get("sub") or "")[:120]
    contents = " - ".join(t for t in (group, name, value) if t) + (f" ({extra})" if extra else "")
    fonts = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/Helv"): DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})})})
    measure = _measure_dict(change.get("scale")) if isinstance(change.get("scale"), dict) else None
    f, width = _fmt, 1.5
    lines = [name, value] if name else [value]

    def build(subtype, content, boxes, extra_keys, text=contents, keep_measure=False):
        xs = [b[0] for b in boxes] + [b[2] for b in boxes]
        ys = [b[1] for b in boxes] + [b[3] for b in boxes]
        rect = [min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2]
        annot = _base(writer, page_ref, subtype, rect, color, author, text)
        annot.update(extra_keys)
        annot[NameObject("/BS")] = DictionaryObject({NameObject("/W"): FloatObject(width)})
        if measure is not None and (subtype != "/Circle" or keep_measure):
            annot[NameObject("/Measure")] = measure
        if group:
            annot[NameObject("/Subj")] = TextStringObject(group)
        annot[NameObject("/AP")] = _appearance(writer, rect, content, fonts)
        return writer._add_object(annot)

    def bounds(points):
        return [min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)]

    def path(points, close=False):
        return " ".join(f"{f(x)} {f(y)} {'m' if i == 0 else 'l'}" for i, (x, y) in enumerate(points)) + (" h" if close else "")

    vertices = lambda points: ArrayObject(FloatObject(v) for p in points for v in p)  # noqa: E731
    if shape == "count":
        refs = []
        for i, (x, y) in enumerate(pts):
            r = 7
            num = str(i + 1)
            content = (f"q {_rgb(color, False)} {_ellipse_path(x - r, y - r, x + r, y + r)} f Q "
                       f"q 1 1 1 rg BT /Helv 8 Tf 1 0 0 1 {f(x - _text_width(num, 8) / 2)} {f(y - 2.8)} Tm {_pdf_text(num)} Tj ET Q")
            boxes = [[x - r, y - r, x + r, y + r]]
            if i == 0:  # the count by the first mark
                text, box = _label(x, y + r + 12, lines, color)
                content += " " + text
                boxes.append(box)
            refs.append(build("/Circle", content, boxes, {NameObject("/IC"): ArrayObject(FloatObject(c) for c in color)},
                              text=f"{contents} ({i + 1} of {len(pts)})", keep_measure=(i == 0)))
        return refs
    if shape == "circle":
        (cx, cy), (ex, ey) = pts[0], pts[1]
        r = math.hypot(ex - cx, ey - cy)
        if r < 0.5:
            raise core.PdfManagerError("a circle measurement needs a positive radius")
        circ = _ellipse_path(cx - r, cy - r, cx + r, cy + r)
        text, box = _label(cx, cy + min(r + 12, r * 0.45 + 12), lines + ([extra] if extra else []), color)
        content = (f"q /G0 gs {_rgb(color, False)} {circ} f Q "
                   f"{_rgb(color)} {f(width)} w 1 J {circ} S {f(cx)} {f(cy)} m {f(ex)} {f(ey)} l S {text}")
        fonts[NameObject("/ExtGState")] = DictionaryObject({NameObject("/G0"): DictionaryObject({
            NameObject("/Type"): NameObject("/ExtGState"), NameObject("/ca"): FloatObject(0.15)})})
        keys = {
            NameObject("/ZPDFShape"): TextStringObject("circle"),
            NameObject("/ZPDFPoints"): vertices(pts[:2]),
        }
        return [build("/Circle", content, [[cx - r, cy - r, cx + r, cy + r], box], keys, keep_measure=True)]
    if shape == "angle":
        a, vertex, b = pts[:3]
        a1, a2 = math.atan2(a[1] - vertex[1], a[0] - vertex[0]), math.atan2(b[1] - vertex[1], b[0] - vertex[0])
        span = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        r, steps = 18, 12
        arc = [(vertex[0] + r * math.cos(a1 + span * k / steps), vertex[1] + r * math.sin(a1 + span * k / steps)) for k in range(steps + 1)]
        mid = a1 + span / 2
        text, box = _label(vertex[0] + 34 * math.cos(mid), vertex[1] + 34 * math.sin(mid), lines, color)
        content = f"{_rgb(color)} {f(width)} w 1 J 1 j {path([a, vertex, b])} S 0.8 w {path(arc)} S {text}"
        return [build("/PolyLine", content, [bounds(pts), box], {NameObject("/Vertices"): vertices([a, vertex, b])})]
    if shape == "area":
        cx, cy = _point(change["at"]) if change.get("at") else (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        text, box = _label(cx, cy, lines + ([extra] if extra else []), color)
        rings = " ".join(path(ring, close=True) for ring in [pts] + holes)
        dashed = " ".join(path(h, close=True) for h in holes)
        content = (f"q /G0 gs {_rgb(color, False)} {rings} f* Q {_rgb(color)} {f(width)} w 1 j {path(pts, close=True)} S "
                   + (f"q [3 2] 0 d 0.8 w {dashed} S Q " if holes else "") + text)
        fonts[NameObject("/ExtGState")] = DictionaryObject({NameObject("/G0"): DictionaryObject({
            NameObject("/Type"): NameObject("/ExtGState"), NameObject("/ca"): FloatObject(0.15)})})
        keys = {NameObject("/Vertices"): vertices(pts), NameObject("/IT"): NameObject("/PolygonDimension")}
        if holes:  # (the cut-outs, so the area can be worked out again from the file: quantities.py)
            keys[NameObject("/ZPDFHoles")] = ArrayObject(vertices(h) for h in holes)
        return [build("/Polygon", content, [bounds(pts), box], keys)]
    # distance, path: the line(s), ticks at the ends, the length by the middle (or the end of a path)
    ends = [(pts[0], pts[1]), (pts[-1], pts[-2])]
    ticks = []
    for (x, y), (ox, oy) in ends:
        length = math.hypot(x - ox, y - oy) or 1
        nx, ny = -(y - oy) / length * 4, (x - ox) / length * 4
        ticks.append(f"{f(x - nx)} {f(y - ny)} m {f(x + nx)} {f(y + ny)} l")
    if shape == "distance":
        (ax, ay), (bx, by) = pts[0], pts[1]
        length = math.hypot(bx - ax, by - ay) or 1
        nx, ny = -(by - ay) / length, (bx - ax) / length
        if ny < 0:
            nx, ny = -nx, -ny
        text, box = _label((ax + bx) / 2 + nx * 10, (ay + by) / 2 + ny * 10, lines, color)
        keys = {NameObject("/L"): vertices(pts[:2]), NameObject("/IT"): NameObject("/LineDimension")}
        subtype = "/Line"
    else:
        (ex, ey), (px, py) = pts[-1], pts[-2]
        length = math.hypot(ex - px, ey - py) or 1
        text, box = _label(ex + (ex - px) / length * 26, ey + (ey - py) / length * 14, lines, color)
        keys = {NameObject("/Vertices"): vertices(pts), NameObject("/IT"): NameObject("/PolyLineDimension")}
        subtype = "/PolyLine"
    content = f"{_rgb(color)} {f(width)} w 1 J 1 j {path(pts)} S {' '.join(ticks)} S {text}"
    return [build(subtype, content, [bounds(pts), box], keys)]


def _set_target(writer, annot, change):
    """Where a link goes: a web address (or email) or a page of this document."""
    url, to_page = str(change.get("url") or "").strip(), change.get("to_page")
    for key in ("/A", "/Dest"):
        if key in annot:
            del annot[key]
    if url:
        if re.match(r"(?i)\s*(javascript|vbscript|file|data):", url):
            raise core.PdfManagerError("a link can go to a web address, an email address or a page")
        if re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", url):
            url = "mailto:" + url
        elif not re.match(r"(?i)(https?|mailto|ftp|tel):", url):
            url = "https://" + url  # "example.com" means the web site
        annot[NameObject("/A")] = DictionaryObject({NameObject("/S"): NameObject("/URI"),
                                                    NameObject("/URI"): TextStringObject(url[:2000])})
        return
    try:
        number = int(to_page)
    except (TypeError, ValueError):
        raise core.PdfManagerError("say where the link goes: a web address or a page number") from None
    if not 1 <= number <= len(writer.pages):
        raise core.PdfManagerError(f"there is no page {number} to link to")
    annot[NameObject("/Dest")] = ArrayObject([writer.pages[number - 1].indirect_reference, NameObject("/Fit")])


# ---- changing a markup after it's placed ------------------------------------------------

CHANGEABLE = ("rect", "ellipse", "cloud", "polycloud", "line", "arrow", "polyline", "callout", "dimension",
              "stamp", "note")


def _pairs(values):
    values = [float(v) for v in values]
    return [[values[i], values[i + 1]] for i in range(0, len(values) - 1, 2)]


def _hex(annot):
    rgb = [float(c) for c in annot.get("/C", [])][:3]
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02x}" for c in rgb) if len(rgb) == 3 else None


def _scale_of(measure):
    """The reader's scale ({ratio, units, label}) from a /Measure dictionary."""
    try:
        first = measure["/X"][0].get_object()
        per, unit = float(first["/C"]), str(first.get("/U", ""))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return None
    metric = unit == "m"
    return {"ratio": per * 72 / 0.0254 if metric else per * 72 * 12, "units": "m" if metric else "ft",
            "label": str(measure.get("/R", "")), **viewports.taller(measure)}


def describe(annot):
    """A markup of ZPDF's own as the change that would add it again: {"kind",
    "color", "width", "text", and its shape: "rect", "points", "tip"/"at",
    "value"/"scale", "arrow"}. None for anything else (another program's
    annotation, a measurement, a highlight, a link)."""
    annot = annot.get_object()
    if not str(annot.get("/NM", "")).startswith("zpdf-") or annot.get("/ZPDFImported"):
        return None  # (comments brought in from a file carry ZPDF's kind of name too)
    subtype, intent = annot.get("/Subtype"), annot.get("/IT")
    # Since 0.51.0 a markup says what drew it (/ZPDFKind); files from before are told from
    # the measurements ZPDF also puts in a PDF by how they look (their words, /Cap).
    unmarked = "/ZPDFKind" not in annot
    text = str(annot.get("/Contents", ""))
    rect = [float(v) for v in annot.get("/Rect", [0, 0, 0, 0])]
    style = annot.get("/BS")
    style_obj = style.get_object() if style is not None else None
    width = float(style_obj.get("/W", 1.5)) if style_obj is not None else 1.5
    out = {"color": _hex(annot), "width": width, "text": text, "name": str(annot["/NM"])}
    dash = str(annot.get("/ZPDFDash") or "").strip().lower()
    if not dash and style_obj is not None and style_obj.get("/S") == "/D":
        d_arr = style_obj.get("/D")
        dash = "dotted" if d_arr and len(d_arr) >= 1 and float(d_arr[0]) <= width * 1.5 else "dashed"
    if dash in ("dashed", "dotted"):
        out["dash"] = dash
    if "/ZPDFFillOpacity" in annot:
        try:
            fo = float(annot["/ZPDFFillOpacity"])
            if fo > 0:
                out["fill_opacity"] = fo
        except (TypeError, ValueError):
            pass
    if subtype in ("/Square", "/Circle"):
        if annot.get("/ZPDFShape") == "circle":
            return None  # a circle measurement put in the PDF
        if unmarked and subtype == "/Circle" and re.search(r"\(\d+ of \d+\)$", text):
            return None  # one mark of a count (a measurement)
        inset = [float(v) for v in annot.get("/RD", [width / 2] * 4)]
        return {**out, "kind": "rect" if subtype == "/Square" else "ellipse",
                "rect": [rect[0] + inset[0], rect[1] + inset[1], rect[2] - inset[2], rect[3] - inset[3]]}
    if subtype == "/Polygon" and intent is None and "/BE" in annot:
        pts = _pairs(annot.get("/Vertices", []))
        xs, ys = sorted({p[0] for p in pts}), sorted({p[1] for p in pts})
        if len(pts) == 4 and len(xs) == 2 and len(ys) == 2:  # the cloud dragged out as a box
            return {**out, "kind": "cloud", "rect": [xs[0], ys[0], xs[1], ys[1]], "points": pts}
        return {**out, "kind": "polycloud", "points": pts}
    if subtype == "/Line":
        pts = _pairs(annot.get("/L", []))
        if intent == "/LineDimension":
            if unmarked and "/Cap" not in annot:
                return None  # a measurement put in the PDF, not a dimension markup
            measure = annot.get("/Measure")
            # Its words: as drawn (kept apart since 0.47.0: the comments panel can
            # put a comment in /Contents, which mustn't become the measurement).
            words = annot.get("/ZPDFWords")
            return {**out, "kind": "dimension", "points": pts, "value": str(words) if words is not None else text, "text": "",
                    "scale": _scale_of(measure.get_object()) if measure is not None else None}
        ends = [str(e) for e in annot.get("/LE", [])]
        return {**out, "kind": "arrow" if "/ClosedArrow" in ends else "line", "points": pts}
    if subtype == "/PolyLine" and intent is None and "/Measure" not in annot and not (unmarked and "°" in text):
        ends = [str(e) for e in annot.get("/LE", [])]
        arrow = "both" if ends[:1] == ["/ClosedArrow"] else "end" if "/ClosedArrow" in ends else "none"
        return {**out, "kind": "polyline", "points": _pairs(annot.get("/Vertices", [])), "arrow": arrow}
    if subtype == "/FreeText" and intent == "/FreeTextCallout":
        leader = _pairs(annot.get("/CL", []))
        if len(leader) < 3:
            return None
        size = re.search(r"/Helv ([\d.]+) Tf", str(annot.get("/DA", "")))
        return {**out, "kind": "callout", "tip": leader[0], "at": leader[2],
                "size": float(size.group(1)) if size else CALLOUT_SIZE}
    if subtype == "/Stamp":
        return {**out, "kind": "stamp", "rect": rect}
    if subtype == "/Text" and "/IRT" not in annot:
        return {**out, "kind": "note", "at": [rect[0], rect[3]]}
    return None


def describe_all(path, password=None):
    """Every markup in the PDF that can be changed after placing, by page:
    {page number: [describe(...) with "id", the name pdf.js knows it by]},
    in the order they are on the page. Pages with none are left out."""
    reader = core.open_pdf(path, password)
    found = {}
    for number, page in enumerate(reader.pages, 1):
        annots = page.get("/Annots")
        annots = annots.get_object() if annots is not None else []
        shapes = []
        for ref in annots if isinstance(annots, list) else []:
            if not hasattr(ref, "idnum"):
                continue  # (written inside the list: nothing pdf.js could name)
            try:
                shape = describe(ref)
            except Exception:  # noqa: BLE001 - a damaged annotation is simply not offered
                shape = None
            if shape:
                bounds = [float(v) for v in ref.get_object().get("/Rect", [0, 0, 0, 0])]
                shapes.append({**shape, "bounds": bounds, "id": _ident(ref)})
        if shapes:
            found[number] = shapes
    return found


def _note_rects(x, y):
    """Where a note placed at (x, y) and its popup go: (its icon's rectangle, the popup's)."""
    return [x, y - NOTE_SIZE, x + NOTE_SIZE, y], [x + NOTE_SIZE, y - 120, x + NOTE_SIZE + 200, y]


def _ident(ref):
    """pdf.js's name for the annotation at ``ref`` (what _find reads)."""
    return f"{ref.idnum}R" + (str(ref.generation) if ref.generation else "")


def _moved(shape, dx, dy):
    """A described markup, moved by (dx, dy)."""
    out = dict(shape)
    if "points" in out:
        out["points"] = [[x + dx, y + dy] for x, y in out["points"]]
    for key in ("tip", "at"):
        if key in out:
            out[key] = [out[key][0] + dx, out[key][1] + dy]
    if "rect" in out:
        x0, y0, x1, y1 = out["rect"]
        out["rect"] = [x0 + dx, y0 + dy, x1 + dx, y1 + dy]
    return out


def change_markup(writer, page, ref, change, author):
    """Change a markup of ZPDF's own in place: move it ("move": [dx, dy]),
    reshape it ("rect", "points", "tip", "at"), or give it another "color",
    "width" or "text" (a dimension: "value", its words, which the reader
    works out again from the new ends). It is drawn again by what drew it,
    and stays the same annotation: its place in the page's order, its name,
    who made it and when, and its replies are kept."""
    annot = ref.get_object()
    shape = describe(annot)
    if shape is None:
        raise core.PdfManagerError("only markups made with ZPDF's own tools (shapes, lines, clouds, callouts, "
                                   "dimensions, stamps, notes) can be changed after placing")
    kind, drawn_words = shape["kind"], shape.get("value")
    if "move" in change:
        try:
            dx, dy = (_num(v) for v in change["move"][:2])
        except (TypeError, ValueError, KeyError, IndexError):
            raise core.PdfManagerError("a move is two numbers") from None
        shape = _moved(shape, dx, dy)
    if "points" in change and kind == "cloud":
        kind = shape["kind"] = "polycloud"   # a box-shaped cloud given corners of its own
    if kind == "cloud":
        shape.pop("points", None)
    for key in ("rect", "points", "tip", "at", "color", "width", "text", "value", "arrow", "scale", "dash", "fill_opacity"):
        if key in change and change[key] is not None:
            shape[key] = change[key]
    if kind == "dimension" and "points" in change and "value" not in change:
        raise core.PdfManagerError("a dimension with new ends needs its new words")
    now = TextStringObject(_pdf_date())
    if kind in ("stamp", "note"):
        # Drawn once, for where it was: a viewer fits the same drawing to the
        # new rectangle, so only the rectangle (and the words) change.
        if kind == "stamp":
            x0, y0, x1, y1 = _rect(shape["rect"])
            if x1 - x0 < 8 or y1 - y0 < 8:
                raise core.PdfManagerError("draw the stamp bigger")
            new = [x0, y0, x1, y1]
        else:
            try:
                x, y = (_num(v) for v in shape["at"][:2])
            except (TypeError, ValueError, KeyError, IndexError):
                raise core.PdfManagerError("a note's place is two numbers") from None
            new, popup_rect = _note_rects(x, y)
            # Its popup goes with it: the one it names, and (files from before
            # 0.47.0) the copy of it written into the page's list.
            popups = [annot["/Popup"]] if "/Popup" in annot else []
            for other in page["/Annots"].get_object():
                other = other.get_object()
                if other.get("/Subtype") == "/Popup" and "/Parent" in other and other["/Parent"] is annot:
                    popups.append(other)
            for popup in popups:
                popup[NameObject("/Rect")] = ArrayObject(FloatObject(v) for v in popup_rect)
        annot[NameObject("/Rect")] = ArrayObject(FloatObject(v) for v in new)
        if "text" in change:
            if shape["text"]:
                annot[NameObject("/Contents")] = TextStringObject(str(shape["text"]))
            elif "/Contents" in annot:
                del annot["/Contents"]
        annot[NameObject("/M")] = now
        return
    # Drawn again by the tool that drew it (never put on the page: only made),
    # and what it is then takes the old one's place.
    made = _build(writer, page, page.indirect_reference, {**shape, "op": "add", "kind": kind}, author, kind)[0]
    kept = {key: annot.raw_get(key) for key in ("/NM", "/T", "/CreationDate", "/Popup", "/Subj") if key in annot}
    if kind == "dimension" and str(annot.get("/Contents", "")) != drawn_words:
        kept["/Contents"] = annot.raw_get("/Contents")   # a comment written on it stays its comment
    for key in list(annot.keys()):
        del annot[key]
    annot.update(made.get_object())
    annot.update(kept)
    annot[NameObject("/ZPDFKind")] = TextStringObject(kind)
    annot[NameObject("/M")] = now
    writer._objects[made.idnum - 1] = NullObject()   # (the spare copy isn't written)


def _find(reader, writer, number, ident):
    """The annotation pdf.js calls ``ident`` on page ``number``: its index
    in the page's /Annots, the same in the reader's and the copy's pages."""
    match = re.fullmatch(r"(\d+)R(\d*)", str(ident or ""))
    if not match:
        raise core.PdfManagerError("that annotation can't be found; reopen the document")
    num, gen = int(match.group(1)), int(match.group(2) or 0)
    refs = reader.pages[number - 1].get("/Annots")
    refs = refs.get_object() if refs is not None else []
    for index, ref in enumerate(refs):
        if getattr(ref, "idnum", None) == num and getattr(ref, "generation", 0) == gen:
            copy_refs = writer.pages[number - 1]["/Annots"].get_object()
            return index, copy_refs[index]
    raise core.PdfManagerError("that annotation can't be found; reopen the document")


def _key(ref):
    """The same for an annotation however it's reached (a reference to it or itself)."""
    return ("ref", ref.idnum) if hasattr(ref, "idnum") else ("obj", id(ref.get_object()))


def apply(path, output, changes, password=None, author=None):
    """Make ``changes`` (see above) to the PDF at ``path``, writing ``output``.
    Returns the pdf.js-style ids of what was added, in the copy written."""
    reader = core.open_pdf(path, password)
    writer = core.clone_document(reader)
    author = (author or "").strip() or default_author()
    added, doomed = [], {}
    for change in changes:
        try:
            number = int(change.get("page"))
        except (TypeError, ValueError):
            raise core.PdfManagerError("a change has no page") from None
        if not 1 <= number <= len(writer.pages):
            raise core.PdfManagerError(f"there is no page {number}")
        page = writer.pages[number - 1]
        op = change.get("op")
        if op == "add":
            added.append(_add(writer, page, page.indirect_reference, change, author))
            continue
        index, ref = _find(reader, writer, number, change.get("id"))
        annot = ref.get_object()
        if op == "text":
            text = str(change.get("text") or "")
            if text:
                annot[NameObject("/Contents")] = TextStringObject(text)
            elif "/Contents" in annot:
                del annot["/Contents"]
            annot[NameObject("/M")] = TextStringObject(_pdf_date())
        elif op == "reply":
            reply = _base(writer, page.indirect_reference, "/Text",
                          [float(v) for v in annot.get("/Rect", [0, 0, 0, 0])],
                          [float(c) for c in annot.get("/C", [1, 0.8, 0])][:3] or [1, 0.8, 0],
                          author, str(change.get("text") or ""))
            rect = reply["/Rect"]
            # Shown in comment lists, not as a second icon over the first.
            reply.update({NameObject("/IRT"): ref, NameObject("/RT"): NameObject("/R"),
                          NameObject("/Name"): NameObject("/Comment"),
                          NameObject("/AP"): _appearance(writer, [float(v) for v in rect], "")})
            new = writer._add_object(reply)
            page["/Annots"].get_object().append(new)
            added.append(new)
        elif op == "link":
            if annot.get("/Subtype") != "/Link":
                raise core.PdfManagerError("that isn't a link")
            _set_target(writer, annot, change)
        elif op == "change":
            change_markup(writer, page, ref, change, author)
        elif op == "delete":
            doomed.setdefault(number, set()).add(_key(ref))
        else:
            raise core.PdfManagerError(f"unknown change {op!r}")
    for number, ids in doomed.items():
        page = writer.pages[number - 1]
        refs = list(page["/Annots"].get_object())
        gone, grew = set(ids), True
        while grew:  # popups and replies (and their replies) go too
            grew = False
            for ref in refs:
                obj = ref.get_object()
                key = "/Parent" if obj.get("/Subtype") == "/Popup" else "/IRT"
                link = obj.raw_get(key) if key in obj else None
                if _key(ref) not in gone and link is not None and _key(link) in gone:
                    gone.add(_key(ref))
                    grew = True
        page[NameObject("/Annots")] = ArrayObject(ref for ref in refs if _key(ref) not in gone)
    core._write(writer, output)
    return [_ident(ref) for ref in added]
