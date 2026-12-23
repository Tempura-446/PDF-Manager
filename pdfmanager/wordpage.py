# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""PDF → Word that keeps the page: real paragraphs and tables, set where the
page has them.

Each page of the PDF is a page of the same size. Its text is cut into bands
from top to bottom; a band is a paragraph, a row of pieces set with tab stops
(a label and its value, a line to write on), a table where lines are drawn
around cells, or, for text side by side (columns, panels), a table without
borders. Line heights and the space above each paragraph come from the
page's own baselines. Pictures and other drawn things stay at their place
behind the text; page headers and footers and turned text have a place of
their own too. docxwrite.py writes what this module works out."""

import bisect
import io
import logging
import math
import re
import statistics
from pathlib import Path
from typing import NamedTuple

from pdfmanager import docxwrite, drawn, fonts, grids, layout, webpage, workers
from pdfmanager.docxwrite import Cell, Label, Look, Para, Picture, Run, Shape, Sheet, Table

TW = 20               # twips in a point
UP, DOWN = 0.8, 0.2   # of an exact line height, above and below the baseline
NATURAL = 1.17        # line height of a line on its own, in font sizes
MOST_SHAPES = 250     # drawn things on a page kept as shapes; more are a picture
PICTURE_DPI = 200

# Fonts that computers with Word have, with the width of their space (font
# sizes): text in one keeps its font. Other text gets Arial, Times New Roman
# or Courier New, its letters widened or narrowed to the width they had.
KNOWN = {"Arial": 0.278, "Times New Roman": 0.25, "Courier New": 0.6, "Calibri": 0.226, "Cambria": 0.22,
         "Verdana": 0.352, "Georgia": 0.241, "Tahoma": 0.313, "Trebuchet MS": 0.301, "Segoe UI": 0.274,
         "Consolas": 0.55, "Candara": 0.212, "Constantia": 0.25, "Corbel": 0.2, "Century Gothic": 0.277,
         "Comic Sans MS": 0.299, "Garamond": 0.25, "Palatino Linotype": 0.25, "Book Antiqua": 0.25,
         "Segoe UI Symbol": 0.274}
_KNOWN = {name.replace(" ", "").lower(): name for name in KNOWN}
_AFM = {"Arial": ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique"),
        "Times New Roman": ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic"),
        "Courier New": ("Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique")}
_NARROW = re.compile(r"narrow|cond|compress|extend|expand|wide|(?<=[a-z-])(?:Cn|Ex)(?![a-z])", re.I)
# Letters of symbol fonts, which PDFs give as private codes, as the signs
# they show, in a font that has them.
SIGNS = "Segoe UI Symbol"
SIGN = 0.85           # about how wide its boxes and marks are, in font sizes
_SIGNS = {
    "Wingdings": {0x6C: "●", 0x6E: "■", 0x6F: "☐", 0x70: "❐", 0x71: "❑", 0x72: "❒", 0x73: "⬧", 0x74: "⧫", 0x75: "◆",
                  0x76: "❖", 0x77: "⬥", 0x78: "⌧", 0x9F: "•", 0xA1: "○", 0xA4: "◉", 0xA6: "❍", 0xA7: "▪", 0xA8: "☐",
                  0xAB: "★", 0xD8: "➢", 0xDC: "➲", 0xDF: "←", 0xE0: "→", 0xE1: "↑", 0xE2: "↓", 0xE8: "➔", 0xF0: "⇨",
                  0xFB: "✗", 0xFC: "✓", 0xFD: "☒", 0xFE: "☑", 0x28: "☎", 0x2A: "✉", 0x21: "✏", 0x22: "✂", 0x46: "☞"},
    "Webdings": {0x61: "✓", 0x63: "☐", 0x67: "■", 0x6E: "●", 0x72: "✗", 0x3D: "◀", 0x34: "▶", 0x35: "▲", 0x36: "▼"},
    "Symbol": {0xB7: "•", 0xE7: "—", 0xBE: "—", 0xA8: "♦", 0xD0: "∠", 0xA3: "≤", 0xB3: "≥", 0xB1: "±", 0xB4: "×",
               0xB0: "°", 0xAE: "→", 0xAC: "←", 0xAD: "↑", 0xAF: "↓", 0xD7: "⋅", 0xB9: "≠", 0xA5: "∞", 0xD2: "®",
               0xD3: "©", 0xD4: "™", 0xE2: "®", 0xE3: "©", 0xE4: "™"},
}
_BOXES = re.compile("[☐☑☒□❏❐❑❒◻◽]")
_LEADER = re.compile(r"([._…])(?: ?\1){4,}")


class Scanned(Exception):
    """The file is a scan with recognised text: its text is better flowed."""


def _kinds(path, password, indices):
    """{family: "serif" | "mono"} for the fonts the file says are."""
    import pikepdf

    out, seen = {}, set()

    def look(resources, depth=0):
        for font in (resources.get("/Font") or {}).values():
            if font.objgen in seen and font.is_indirect:
                continue
            seen.add(font.objgen)
            inner = font.get("/DescendantFonts")
            descriptor = (inner[0] if inner else font).get("/FontDescriptor")
            if descriptor is None:
                continue
            flags = int(descriptor.get("/Flags", 0))
            family = layout.font_look(str(font.get("/BaseFont", "/")).lstrip("/"), flags)[0]
            if flags & 3 and not re.search("sans|gothic|grotesk", family, re.I):
                out[family] = "mono" if flags & 1 else "serif"
        if depth < 4:
            for form in (resources.get("/XObject") or {}).values():
                if form.get("/Subtype") == "/Form" and form.objgen not in seen and "/Resources" in form:
                    seen.add(form.objgen)
                    look(form.Resources, depth + 1)

    try:
        with pikepdf.open(path, password=password or "") as pdf:
            for index in indices:
                try:
                    look(pdf.pages[index].resources)
                except Exception as exc:  # a damaged font: named by its name
                    logging.getLogger("zpdf").debug("wordpage._kinds: %r", exc)
    except pikepdf.PdfError:
        pass
    return out


def _signs(chars):
    """Letters of symbol fonts as the signs they show."""
    for c in chars:
        code = ord(c.text[0])
        if c.family in ("Wingdings", "Webdings", "Symbol") or 0xF000 <= code <= 0xF8FF:
            table = _SIGNS.get(c.family, _SIGNS["Symbol"])
            sign = table.get(code & 0xFF if code >= 0xF000 or c.family != "Symbol" else -1)
            if sign:
                c.text = sign
        if _BOXES.match(c.text) or (len(c.text) == 1 and "\u2300" <= c.text <= "\u2bff"):
            c.family, c.bold, c.italic = SIGNS, False, False


# -- the width of text --------------------------------------------------------------

class _Type:
    """How each font of the file is written in Word, and how wide its text is."""

    def __init__(self, kinds=None):
        self.kinds = kinds or {}  # {family: "serif" | "mono"}, as the file says
        self.names, self.totals, self.scales = {}, {}, {}

    def name(self, c):
        """(the font to name in Word for ``c``, whether it's a stand-in: another
        font than its own, with letters of another width)"""
        key = c.family, c.font
        if key not in self.names:
            narrow = _NARROW.search((c.font or b"").decode("latin-1")) and "Narrow" not in c.family
            known = _KNOWN.get(c.family.strip("*").replace(" ", "").lower())
            if known and not narrow:
                self.names[key] = known, known in _AFM and not layout.is_family(c.font)
            else:
                kind = fonts.kind_of(c.family)
                kind = self.kinds.get(c.family, kind) if kind == "sans" else kind
                self.names[key] = ("Times New Roman" if kind == "serif" else
                                   "Courier New" if kind == "mono" else "Arial", True)
        return self.names[key]

    def learn(self, chars):
        """Add up how wide letters are, and how wide their stand-ins."""
        before = None
        for c in chars:
            name, stand_in = self.name(c)
            if stand_in and c.text.isalnum() and not _same_box(before, c):
                plain = self._plain(name, c.bold, c.italic, c.text)
                if plain:
                    total = self.totals.setdefault(_font(c), [0.0, 0.0, 0])
                    total[0] += c.advance / c.size
                    total[1] += plain
                    total[2] += 1
            before = c

    def learned(self):
        """All pages are seen: settle the width of each font compared with
        its stand-in's."""
        for key, (pdf, plain, count) in self.totals.items():
            percent = round(100 * pdf / plain)
            self.scales[key] = 100 if count < 5 or abs(percent - 100) <= 1 else max(50, min(180, percent))

    @staticmethod
    def _plain(name, bold, italic, text):
        """The width of ``text`` in one of the three plain fonts, or None."""
        from reportlab.pdfbase import pdfmetrics

        if name not in _AFM or not text.isascii() and not text.encode("cp1252", "ignore"):
            return None
        return pdfmetrics.stringWidth(text, _AFM[name][bold + 2 * italic], 1.0)

    def scale(self, c):
        """The width of letters like ``c``, in percent of the stand-in's."""
        return self.scales.get(_font(c), 100)

    def width(self, chars):
        """The width of ``chars`` (spaces between them too) as Word sets them."""
        total, before = 0.0, None
        for c in chars:
            name, stand_in = self.name(c)
            size = round(c.size * 2) / 2
            scale = self.scale(c) / 100 if stand_in else 1.0
            if before is not None and c.space:
                total += KNOWN[name] * size * scale
            if not _same_box(before, c):
                plain = self._plain(name, c.bold, c.italic, c.text) if stand_in else None
                total += size * (plain * scale if plain is not None else c.advance / c.size)
            before = c
        return total


def _font(c):
    return c.family, c.bold, c.italic, getattr(c, "font", None)


def _same_box(a, b):
    """Letters read from one glyph ("ffi") share its box."""
    return a is not None and abs(a.x0 - b.x0) < 0.05 and abs(a.x1 - b.x1) < 0.05


# -- what stands on a page -----------------------------------------------------------

class _Piece:
    """Part of a line: its characters, or a line to write on or a row of dots
    (``leader``: "underscore" or "dot")."""

    def __init__(self, x0, x1, chars=(), leader=None, line=None):
        self.x0, self.x1, self.chars, self.leader, self.line = x0, x1, list(chars), leader, line


class _Thing:
    """Something with a box to find a place for: lines of text (a list of
    paragraphs, each a list of lines) or a grid."""

    def __init__(self, box, paragraphs=None, align="l", spacing=None, grid=None):
        self.x0, self.y0, self.x1, self.y1 = box
        self.paragraphs, self.align, self.spacing, self.grid = paragraphs, align, spacing, grid

    @property
    def lines(self):
        return [ln for p in self.paragraphs or () for ln in p]


class _Text:
    """A paragraph to be: ``rows`` are lines, each a list of _Pieces.
    ``rtl``: it is read from the right, and its places count from there."""

    def __init__(self, rows, bases, size, left, right, first, align="left", spacing=None, tabs=(), level=0,
                 item=False, breaks=(), rtl=False):
        self.rows, self.bases, self.size, self.spacing = rows, bases, size, spacing
        self.left, self.right, self.first, self.align, self.tabs = left, right, first, align, tabs
        self.level, self.item, self.breaks, self.rtl = level, item, breaks, rtl

    @property
    def top(self):
        return self.bases[0] - 0.75 * self.size


class _Grid:
    def __init__(self, grid, cells):
        self.grid, self.cells, self.top = grid, cells, grid.ys[0]  # cells: [(grids.Cell, [nodes], fill)]


class _Beside:
    """Regions side by side: ``rows`` of cells of nodes, between ``xs``."""

    def __init__(self, xs, rows, tops):
        self.xs, self.rows, self.tops, self.top = xs, rows, tops, tops[0]


def _split(things, axis, gap):
    """Things in groups with a gap between them along ``axis`` ("x" or "y")."""
    lo, hi = axis + "0", axis + "1"
    groups, end = [], None
    for thing in sorted(things, key=lambda t: getattr(t, lo)):
        if end is None or getattr(thing, lo) - end >= gap:
            groups.append([])
        groups[-1].append(thing)
        end = max(end, getattr(thing, hi)) if end is not None else getattr(thing, hi)
    return groups


class _Reader:
    """Works out one page. ``writer`` (webpage._Writer) says what is a heading."""

    def __init__(self, page, type_, writer, things, links):
        self.page, self.type, self.writer, self.links = page, type_, writer, links
        self.things = things or []
        self.used = set()       # things drawn that are part of the text or a table
        self.under = set()      # ids of underlined characters
        self.blanks = {}        # id(line): [_Piece], the lines to write on beside it
        self.squeeze = {}       # id(line): twips to add to each letter to end it where it did
        self.labels = []        # (Line): text with a place of its own
        self.valued = set()     # ids of lines with a value on their row
        self.rights = []        # where figures of different widths end
        self.item = False       # whether the last paragraph was a list item

    # -- lines ------------------------------------------------------------------------

    def _reach(self, line):
        pieces = self.blanks.get(id(line), ())
        return min([line.x0, *(p.x0 for p in pieces)]), max([line.x1, *(p.x1 for p in pieces)])

    def rules(self, lines):
        """Level lines that belong to text: under words, or to write on."""
        rows = sorted(lines, key=lambda ln: ln.base)
        ends = {(round(s.x0 / 2), round(y / 2)) for s in self.things if isinstance(s, drawn.Stroke) and not s.level
                and s.y1 - s.y0 > 4 for y in (s.y0, s.y1)}
        for k, s in enumerate(self.things):
            if k in self.used or not isinstance(s, drawn.Stroke) or not s.level or s.width > 2.5:
                continue
            if any((round(x / 2) + dx, round(s.y0 / 2) + dy) in ends for x in (s.x0, s.x1)
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                continue  # the edge of a box
            near = [ln for ln in rows if -0.12 * ln.size <= s.y0 - ln.base <= 0.42 * ln.size]
            over = [c for ln in near for c in ln.chars if s.x0 - 0.5 <= (c.x0 + c.x1) / 2 <= s.x1 + 0.5]
            if over:
                size = max(c.size for c in over)
                level = [c for c in over if c.size > 0.86 * size or s.y0 - c.base < 0.3 * c.size]  # (not the st of 1st)
                if (min(c.x0 for c in over) - s.x0 < 0.7 * size and s.x1 - max(c.x1 for c in over) < 0.7 * size
                        and all(s.y0 - c.base < 0.3 * c.size for c in level) and len({c.base for c in level}) <= 2):
                    self.under.update(id(c) for c in over)
                    self.used.add(k)
                continue
            if s.x1 - s.x0 < 12 or not near:
                continue
            before = [ln for ln in near if ln.x1 <= s.x0 + 2]
            after = [ln for ln in near if ln.x0 >= s.x1 - 2]
            line = max(before, key=lambda ln: ln.x1) if before else min(after, key=lambda ln: ln.x0, default=None)
            if line is None or (before and s.x0 - line.x1 > 12 * line.size) or \
                    (not before and line.x0 - s.x1 > 3 * line.size):
                continue
            self.used.add(k)
            if not any(abs(p.x0 - s.x0) < 2 and abs(p.x1 - s.x1) < 2 for p in self.blanks.get(id(line), ())):
                self.blanks.setdefault(id(line), []).append(_Piece(s.x0, s.x1, leader="underscore", line=line))

    def pieces(self, line):
        """The _Pieces of a line, its rows of dots and lines to write on too."""
        out = []
        marker = line.marker()
        starts = {start for start, _ in line.pieces()} | ({marker[0]} if marker else set())
        starts |= {k for k in range(1, len(line.chars)) if line.chars[k].space and line.chars[k].text == "_"
                   and line.chars[k - 1].text == "_" and line.chars[k].x0 - line.chars[k - 1].x1 > 0.15 * line.size}
        cuts = sorted(starts | {len(line.chars)})
        for a, b in zip(cuts, cuts[1:]):
            chars = line.chars[a:b]
            text = "".join(c.text if len(c.text) == 1 else "~" for c in chars)
            at = 0
            for m in re.finditer(r"([._…])\1{4,}", text):
                if m.start() > at:
                    out.append(_Piece(chars[at].x0, chars[m.start() - 1].x1, chars[at:m.start()], line=line))
                out.append(_Piece(chars[m.start()].x0, chars[m.end() - 1].x1, line=line,
                                  leader="underscore" if m.group(1) == "_" else "dot"))
                at = m.end()
            if at < len(chars):
                out.append(_Piece(chars[at].x0, max(c.x1 for c in chars[at:]), chars[at:], line=line))
        out += self.blanks.get(id(line), [])
        return sorted(out, key=lambda p: p.x0)

    def figures(self, lines):
        """Find where figures end at one place, one under the other."""
        found = sorted((p.x1, p.x0) for ln in lines for p in self.pieces(ln) if _figure(p))
        for (a, left), (b, right) in zip(found, found[1:]):
            if b - a <= 0.5 and abs(left - right) > 1.5:
                self.rights += [a, b]

    def _has_leader(self, line):
        return id(line) in self.blanks or bool(_LEADER.search(line.text))

    def thing(self, block):
        """A layout.Block as a _Thing. A line with a leader ends its
        paragraph, a box to tick starts one; and where most lines are
        paragraphs of their own (a list, a column of a table), a longer line
        doesn't go on in the next that starts with a capital or a figure."""
        paragraphs = []
        single = sum(1 for p in block.paragraphs if len(p) == 1)
        listed = len(block.lines) >= 4 and single >= 0.6 * len(block.paragraphs) and single >= 2
        for para in block.paragraphs:
            paragraphs.append([])
            for line in para:
                if paragraphs[-1] and (self._has_leader(paragraphs[-1][-1]) or _BOXES.match(line.text)
                                       or (listed and not line.text[0].islower())
                                       or (id(line) in self.valued and id(paragraphs[-1][-1]) in self.valued)):
                    paragraphs.append([])
                paragraphs[-1].append(line)
        return self._boxed(paragraphs, block.align, block.spacing)

    def _boxed(self, paragraphs, align="l", spacing=None):
        lines = [ln for p in paragraphs for ln in p]
        reach = [self._reach(ln) for ln in lines]
        return _Thing((min(r[0] for r in reach), min(ln.base - 0.72 * ln.size for ln in lines),
                       max(r[1] for r in reach), max(ln.base + 0.12 * ln.size for ln in lines)),
                      paragraphs, align, spacing)

    # -- from things to nodes -------------------------------------------------------------

    def _valued(self, lines):
        """ids of the lines with a figure or a mark on their row, to the right:
        the names of the rows of a table without lines."""
        short = [ln for ln in lines if len(ln.text) <= 24 and len(ln.text.split()) <= 2
                 and (len(ln.text) <= 3 or any(c.isdigit() for c in ln.text))]
        short.sort(key=lambda ln: ln.base)
        bases, out = [ln.base for ln in short], set()
        for line in lines:
            tol = 0.2 * line.size
            for k in range(bisect.bisect_left(bases, line.base - tol), len(short)):
                if bases[k] > line.base + tol:
                    break
                if short[k].x0 >= line.x1 and short[k].x0 - line.x1 < 30 * line.size:
                    out.add(id(line))
                    break
        return out

    def nodes(self, lines, found, x0, x1, depth=0):
        """The nodes, one under the other, of lines and grids between x0 and x1."""
        self.valued |= self._valued(lines)
        things = [self.thing(b) for b in layout.blocks_of(lines)] if lines else []
        things += [_Thing(g.box, grid=g) for g in found]
        return self.arrange(things, x0, x1, depth)

    def arrange(self, things, x0, x1, depth=0):
        bands, out, k = _split(things, "y", -0.5), [], 0
        kinds = [self._kind(band) for band in bands]
        while k < len(bands):
            loose = self._loosened(bands[k], kinds[k], depth)
            if loose:
                out += self.arrange(loose, x0, x1, depth + 1)
                k += 1
                continue
            if kinds[k][0] != "columns" or depth > 6:
                out += self._band(bands[k], kinds[k], x0, x1, depth)
                k += 1
                continue
            last, gutters = self._stretch(bands, kinds, k)
            out.append(self._beside(bands[k:last + 1], gutters, x0, x1, depth))
            k = last + 1
        return out

    def _kind(self, band):
        """("one" | "rows" | "hang" | "columns" | "tangle", its groups side by side)"""
        if len(band) == 1:
            return "one", [band]
        groups = _split(band, "x", 3)
        if len(groups) < 2:
            return "tangle", groups
        if any(t.grid for t in band):
            return "columns", groups
        return self._rows_or_columns(groups), groups

    @staticmethod
    def _prose(group):
        """Whether a column holds running text."""
        return any(len(p) >= 2 and sum(len(ln.text.split()) for ln in p) >= 4 * len(p)
                   for t in group for p in t.paragraphs or ())

    def _loosened(self, band, kind, depth):
        """The paragraphs of a band of columns that is no running text side by
        side, as things of their own, when that gives rows one under the
        other: the rows of a table without lines."""
        kind, groups = kind
        if kind != "columns" or depth > 5 or any(t.grid for t in band) or \
                sum(self._prose(group) for group in groups) >= 2:
            return None
        lines = [[ln for t in g for ln in t.lines] for g in groups]
        out = []
        for k, group in enumerate(groups):
            others = [ln.base for j, g in enumerate(lines) if j != k for ln in g]
            for thing in group:
                for para in thing.paragraphs:
                    # Lines that each have something on their row aren't one paragraph.
                    each = len(para) > 1 and all(any(abs(b - ln.base) <= 0.2 * ln.size for b in others)
                                                 for ln in para)
                    out += [self._boxed([p], thing.align, thing.spacing) for p in ([[ln] for ln in para] if each
                                                                                   else [para])]
        return out if len(out) > len(band) and len(_split(out, "y", -0.5)) > 1 else None

    def _rows_or_columns(self, groups):
        bases = [sorted(ln.base for t in g for ln in t.lines) for g in groups]

        def lined_up(line, k):
            tol = 0.2 * line.size
            return any(abs(b - line.base) <= tol for j, other in enumerate(bases) if j != k for b in other)

        wraps = []
        for k, group in enumerate(groups):
            for para in (p for t in group for p in t.paragraphs if len(p) > 1):
                words = sum(len(ln.text.split()) for ln in para) / len(para)
                if words >= 4 or not all(lined_up(ln, k) for ln in para[1:]):
                    wraps.append((k, para))
        if not wraps:
            loose = [ln for k, g in enumerate(groups) for t in g for ln in t.lines if not lined_up(ln, k)]
            rows = len({round(b / 3) for g in bases for b in g})
            return "rows" if len(loose) <= max(1, 0.34 * rows) and self._clear_rows(groups) else "columns"
        last = len(groups) - 1
        if {k for k, _ in wraps} == {last}:
            starts = [p[0] for t in groups[last] for p in t.paragraphs]
            others = [ln for g in groups[:last] for t in g for ln in t.lines]
            if all(any(abs(ln.base - s.base) <= 0.2 * ln.size for s in starts) for ln in others):
                return "hang"
        return "columns"

    @staticmethod
    def _clear_rows(groups):
        """Whether the lines make rows far enough apart to be set one by one."""
        lines = sorted((ln for g in groups for t in g for ln in t.lines), key=lambda ln: ln.base)
        return all(b.base - a.base <= 0.2 * max(a.size, b.size) or b.base - a.base >= 0.75 * min(a.size, b.size)
                   for a, b in zip(lines, lines[1:]))

    @staticmethod
    def _gutters(groups):
        return [(max(t.x1 for t in a), min(t.x0 for t in b)) for a, b in zip(groups, groups[1:])]

    @staticmethod
    def _keep(gutters, band):
        """The gutters that ``band`` leaves open, as narrow as it makes them."""
        out = []
        for lo, hi in gutters:
            for t in band:
                if t.x0 <= lo + 0.1 and t.x1 >= hi - 0.1:
                    lo, hi = 1, 0
                elif t.x1 > lo and t.x0 <= lo:
                    lo = t.x1
                elif t.x0 < hi and t.x1 >= hi:
                    hi = t.x0
                elif t.x0 > lo and t.x1 < hi:  # stands in it: the wider side stays
                    lo, hi = (lo, t.x0) if t.x0 - lo >= hi - t.x1 else (t.x1, hi)
                if hi - lo < 3:
                    break
            else:
                out.append((lo, hi))
        return out

    def _stretch(self, bands, kinds, k):
        """How far down the columns of band ``k`` go on: (last band, gutters)."""
        gutters, last, j = self._gutters(kinds[k][1]), k, k + 1
        prose = sum(self._prose(group) for group in kinds[k][1]) >= 2 or any(t.grid for t in bands[k])
        size = statistics.median([ln.size for t in bands[k] for ln in t.lines] or [10])
        while j < len(bands):
            kept = self._keep(gutters, bands[j])
            gap = min(t.y0 for t in bands[j]) - max(t.y1 for b in bands[last:j] for t in b)
            if not kept or gap > 6 * size:
                break
            if kinds[j][0] == "columns" or (prose and len(kinds[j][1]) > 1 and len(kept) == len(gutters)):
                last, gutters = j, kept
            elif not prose or len(kept) < len(gutters) or gap > 1.6 * size or any(
                    ln.size > 1.15 * size for t in bands[j] for ln in t.lines):
                break
            elif all(t.x0 >= kept[0][1] - 0.1 or t.x1 <= kept[-1][0] + 0.1 for t in bands[j]):
                last, gutters = j, kept
            j += 1
        return last, gutters

    def _beside(self, bands, gutters, x0, x1, depth):
        cuts = [(lo + hi) / 2 for lo, hi in gutters]
        things = [t for b in bands for t in b]
        xs = [min(x0, min(t.x0 for t in things)), *cuts, max(x1, max(t.x1 for t in things))]

        def cells(group):
            return [self.arrange([t for t in group if a <= (t.x0 + t.x1) / 2 < b], a, b, depth + 1)
                    for a, b in zip(xs, xs[1:])]

        def prose(a, b):
            return self._prose([t for t in things if a <= (t.x0 + t.x1) / 2 < b])

        # Columns of running text are read one after the other; anything else
        # (the rows of a table without lines) row by row.
        rows = [things] if sum(prose(a, b) for a, b in zip(xs, xs[1:])) >= 2 or any(
            t.grid for t in things) else bands
        return _Beside(xs, [cells(row) for row in rows], [min(t.y0 for t in row) for row in rows])

    def _band(self, band, kind, x0, x1, depth):
        kind, groups = kind
        if kind == "one":
            thing = band[0]
            if thing.grid:
                return [self._grid(thing.grid, depth)]
            return [self._paragraph(thing, p, k, x0, x1) for k, p in enumerate(thing.paragraphs)]
        if kind == "hang":
            return self._hanging(groups, x0, x1)
        lines = [ln for t in band if not t.grid for ln in t.lines]
        out = []
        if kind == "tangle":
            solid = [t for t in band if t.grid]
            loose = [self._boxed([p]) for t in band if not t.grid for p in t.paragraphs]
            if len(loose) + len(solid) == len(band):
                loose = [self._boxed([[ln]]) for ln in lines]
            if len(loose) + len(solid) > len(band) and depth < 6:
                return self.arrange(loose + solid, x0, x1, depth + 1)
            for thing in solid:  # lines set across a table: at places of their own
                self.labels += lines
                return [self._grid(t.grid, depth) for t in sorted(solid, key=lambda t: t.y0)[:1]]
        for row in self._rows_of(lines):
            out.append(self._row(row, x0, x1))
        return out

    @staticmethod
    def _rows_of(lines):
        rows = []
        for line in sorted(lines, key=lambda ln: ln.base):
            if rows and abs(line.base - rows[-1][0].base) <= 0.45 * max(line.size, rows[-1][0].size):
                rows[-1].append(line)
            else:
                rows.append([line])
        return [sorted(row, key=lambda ln: ln.x0) for row in rows]

    # -- paragraphs ------------------------------------------------------------------------

    def _level(self, lines, after=None):
        self.writer.list_kind = "ul" if self.item else None
        if any(id(ln) in self.writer.running for ln in lines):
            return 0
        return self.writer._level(lines, after)

    def _row(self, lines, x0, x1):
        """Lines on one row (or one line) as a paragraph with tab stops."""
        rtl = _from_right(lines)
        pieces = [p for ln in lines for p in self.pieces(ln)]
        if rtl:
            pieces = [_Piece(x0 + x1 - p.x1, x0 + x1 - p.x0, p.chars, p.leader, p.line) for p in pieces]
        pieces.sort(key=lambda p: p.x0)
        kept, end = [], None
        for piece in pieces:  # set over the one before: it gets a place of its own
            if end is not None and piece.x0 < end - 0.35 * lines[0].size and piece.chars:
                self.labels.append(_line_of(piece))
                continue
            kept.append(piece)
            end = max(end or piece.x1, piece.x1)
        main = max(lines, key=lambda ln: ln.x1 - ln.x0)
        base, size = main.base, max(ln.size for ln in lines)
        level = self._level(lines) if len(lines) == 1 else 0
        self.item = item = bool(layout.LIST_ITEM.match(lines[0].text)) and not level
        first = kept[0]
        if len(kept) == 1 and not first.leader:
            middle, wide = (first.x0 + first.x1) / 2, first.x1 - first.x0
            if abs(middle - (x0 + x1) / 2) <= 1.0 and first.x0 - x0 > size:
                return _Text([kept], [base], size, 0, 0, 0, "center", level=level, rtl=rtl)
            if x1 - first.x1 <= 1.0 and first.x0 - x0 > max(size, 0.35 * (x1 - x0)) and wide < 0.6 * (x1 - x0):
                return _Text([kept], [base], size, 0, x1 - first.x1, 0, "right", level=level, rtl=rtl)
        tabs = []
        for before, piece in zip(kept, kept[1:]):
            if piece.leader:
                if piece.x0 - before.x1 > 0.4 * size:
                    tabs.append((piece.x0 - x0, "left", None))
                tabs.append((piece.x1 - x0, "left", piece.leader))
            elif not _close(before, piece, size):
                right = _figure(piece) and any(abs(piece.x1 - at) < 0.1 for at in self.rights)
                tabs.append((piece.x1 - x0, "right", None) if right else (piece.x0 - x0, "left", None))
        if first.leader:
            tabs.insert(0, (first.x1 - x0, "left", first.leader))
        # Room to spare: a line that turns out wider mustn't wrap.
        spare = 0.2 if any(webpage._CJK.match(c.text) for c in kept[-1].chars) else 0.06
        right = min(0.0, x1 - max(p.x1 for p in kept) - max(0.5 * size, spare * (kept[-1].x1 - kept[-1].x0)))
        return _Text([kept], [base], size, first.x0 - x0, right, 0, tabs=tabs, level=level, item=item, rtl=rtl)

    def _paragraph(self, thing, lines, k, x0, x1, lead=()):
        """Lines of running text as a paragraph. ``lead``: pieces before the
        first line on its row (the paragraph hangs from them)."""
        if len(lines) == 1 and not lead:
            node = self._row(lines, x0, x1)
            if thing.align == "ctr" and node.align == "left" and len(thing.lines) > 1 and not node.tabs:
                node = self._centred([lines[0]], thing, x0, x1, node.level)
            elif node.align != "left" and not node.rtl and thing.align in ("l", "just") and len(thing.lines) > 1:
                node.align, node.left, node.right = "left", lines[0].x0 - x0, min(0, x1 - lines[0].x1 - 2)
            return node
        after = thing.paragraphs[k + 1] if k + 1 < len(thing.paragraphs) else None
        level = 0 if lead else self._level(lines, after)
        self.item = item = bool(layout.LIST_ITEM.match(lines[0].text)) and not level
        if thing.align == "ctr" and not lead:
            return self._centred(lines, thing, x0, x1, level)
        size = max(ln.main_size for ln in lines)
        gaps = [b.base - a.base for a, b in zip(lines, lines[1:])]
        spacing = statistics.fmean(gaps) if gaps else thing.spacing
        if not lead and _from_right(lines):
            start = max(ln.x1 for ln in lines[1:]) if lines[1:] else lines[0].x1
            just = self._justified(thing, lines, x0, True)
            end = min(ln.x0 for ln in lines[:-1]) if just else None
            rows, room, breaks = self._fit(lines, None, start - end if just else None,
                                           lines[0].x0 + lines[0].x1 - start)
            return _Text(rows, [ln.base for ln in lines], size, x1 - start, start - room - x0, start - lines[0].x1,
                         "both" if just else "left", spacing if len(lines) > 1 else None, level=level, item=item,
                         breaks=breaks, rtl=True)
        level_left = len(lines) > 2 and max(ln.x0 for ln in lines[1:]) - min(ln.x0 for ln in lines[1:]) <= 1.0
        if thing.align == "r" and not lead and not item and not level_left:
            left = min(ln.x0 for ln in lines)
            rows, room, breaks = self._fit(lines, None, thing.x1 - left)
            return _Text(rows, [ln.base for ln in lines], size, thing.x1 - room - x0, x1 - thing.x1, 0, "right",
                         spacing, level=level, breaks=breaks)
        pieces = [p for p in lead] + self.pieces(lines[0]) if lead or item else None
        left = min((ln.x0 for ln in lines[1:]), default=lines[0].x0)
        tabs = []
        if pieces and len(pieces) > 1:
            tabs = [(p.x0 - x0, "left", None) for p in pieces[1:]]
            if not lines[1:]:
                left = pieces[-1].x0
        start = pieces[0].x0 if pieces else lines[0].x0
        just = self._justified(thing, lines, x1)
        edge = max(ln.x1 for ln in lines[:-1]) if just else None
        rows, room, breaks = self._fit(lines, pieces, edge - left if just else None, left)
        return _Text(rows, [ln.base for ln in lines], size, left - x0, x1 - left - room, start - left,
                     "both" if just else "left", spacing if len(lines) > 1 else None, tabs, level, item, breaks)

    def _justified(self, thing, lines, edge, rtl=False):
        """Whether all lines but the last end at one edge (``edge`` is their
        region's), their words set apart to get there."""
        side = (lambda box: -box.x0) if rtl else (lambda box: box.x1)
        ends = [side(ln) for ln in lines[:-1]]
        if not ends or max(ends) - min(ends) > 1.0 or side(lines[-1]) > max(ends) + 1.0:
            return False
        if thing.align == "just" and len(ends) > 1:
            return True
        near = min(abs(max(ends) - (-edge if rtl else edge)),
                   abs(max(ends) - side(thing)) if len(thing.lines) > len(lines) else 99)
        apart = [ln.x1 - ln.x0 - self.type.width(ln.chars) for ln in lines[:-1]]
        return near <= 1.5 and all(a > -0.01 * (ln.x1 - ln.x0) for a, ln in zip(apart, lines)) and \
            max(apart) > 0.004 * (lines[0].x1 - lines[0].x0)

    def _centred(self, lines, thing, x0, x1, level):
        middle = statistics.fmean((ln.x0 + ln.x1) / 2 for ln in thing.lines)
        rows, room, breaks = self._fit(lines, None, None)
        if len(lines) == 1:  # nothing to break it for
            room = max(room, 2 * min(middle - x0, x1 - middle))
        gaps = [b.base - a.base for a, b in zip(lines, lines[1:])]
        return _Text(rows, [ln.base for ln in lines], max(ln.main_size for ln in lines), middle - room / 2 - x0,
                     x1 - middle - room / 2, 0, "center", statistics.fmean(gaps) if gaps else None, level=level,
                     breaks=breaks, rtl=_from_right(lines))

    def _fit(self, lines, first=None, room=None, left=None):
        """(rows of pieces, the width to set them in, the lines after which a
        new line is forced) so that Word ends each line where the page does.
        ``room``: the width when it is given (justified text)."""
        rows = [first if first and k == 0 else [_Piece(ln.x0, ln.x1, ln.chars, line=ln)]
                for k, ln in enumerate(lines)]
        width = []
        for line in lines:
            wide, goal = self.type.width(line.chars), line.chars[-1].x0 + line.chars[-1].advance - line.x0
            count = len(line.chars) - 1 + sum(c.space for c in line.chars[1:])
            if room is None and count > 3 and abs(goal - wide) > 0.01 * goal:
                # Letters set apart, or another font's: each line gets the width it had.
                twips = max(-round(0.08 * line.size * TW), min(round(0.1 * line.size * TW),
                                                               math.floor((goal - wide) / count * TW)))
                self.squeeze[id(line)] = twips
                wide += twips * count / TW
            width.append(wide)
        if left is not None:  # the first line may start before or after the others
            if first and len(first) > 1:
                width[0] = first[-1].x0 - left + self.type.width(first[-1].chars)
                self.squeeze.pop(id(lines[0]), None)
            else:
                width[0] += lines[0].x0 - left
        longer = []           # the width a line would have with the next one's first word
        for k, (a, b) in enumerate(zip(lines, lines[1:])):
            word = []
            for c, space in b.read():
                if space and word:
                    break
                word.append(c)
                if c.text in "-‐–—":
                    break  # a line can end here too
            hyphen = a.chars[-1].text in "-‐­"
            more = width[k] + self.type.width(word) + (0 if hyphen else 0.2 * b.size)
            if room is not None:  # Word closes up the spaces of justified text to fit a word more
                more -= 0.34 * sum(c.space for c in a.chars[1:]) * 0.26 * a.size
            longer.append(more)
        if room is None:
            room = max(width)
            most = min(longer, default=room * 1.02 + 2)
            room += max(0.4, min(0.5 * (most - room), lines[0].size)) if most > room else 0.4
        breaks, slack = set(), 0.003 * room + 0.15
        for k, line in enumerate(lines):
            count = max(1, len(line.chars) - 1 + sum(c.space for c in line.chars[1:]))
            now = self.squeeze.get(id(line), 0)
            if width[k] > room - slack:
                self.squeeze[id(line)] = now + math.floor((room - slack - width[k]) / count * TW)
            elif k < len(longer) and longer[k] <= room + slack:
                wider = math.ceil((room + slack - longer[k]) / count * TW)
                if width[k] + wider * count / TW <= room - slack and wider * count / TW <= 0.05 * room:
                    self.squeeze[id(line)] = now + wider
                else:
                    breaks.add(k)
        return rows, room, breaks

    def _hanging(self, groups, x0, x1):
        """Labels before paragraphs that start on their rows."""
        out = []
        left = [ln for g in groups[:-1] for t in g for ln in t.lines]
        for thing in sorted(groups[-1], key=lambda t: t.y0):
            for k, para in enumerate(thing.paragraphs):
                here = [ln for ln in left if abs(ln.base - para[0].base) <= 0.2 * ln.size]
                lead = [p for ln in sorted(here, key=lambda ln: ln.x0) for p in self.pieces(ln)]
                if lead and any(p.leader for p in lead):
                    out.append(self._row(here + [para[0]], x0, x1))
                    if para[1:]:
                        out.append(self._paragraph(thing, para[1:], k, x0, x1))
                else:
                    out.append(self._paragraph(thing, para, k, x0, x1, lead))
        return out

    # -- tables ---------------------------------------------------------------------------------

    def _grid(self, grid, depth):
        cells = []
        for cell in grid.cells:
            x0, _, x1, _ = grid.cell_box(cell)
            lines, inner = grid.inside.get(id(cell), ((), ()))
            cells.append((cell, self.nodes(lines, inner, x0, x1, depth + 1) if lines or inner else []))
        return _Grid(grid, cells)

    # -- runs --------------------------------------------------------------------------------------

    def look(self, c, main, spacing=0, base=None):
        name, stand_in = self.type.name(c)
        size = main if c.raised else c.size
        if c.family == SIGNS:  # what follows a sign stays where it was
            spacing += max(-round(0.4 * size * TW), min(round((c.advance - SIGN * size) * TW), 0))
        shift = 0
        if base is not None and not c.raised and abs(base - c.base) > (0.08 if c.size < 0.9 * main else 0.3) * main:
            shift = max(-60, min(60, round(2 * (base - c.base))))
        return Look(name, max(2, round(size * 2)), c.bold, c.italic, layout.hex_color(c.color), id(c) in self.under,
                    c.raised, spacing, self.type.scale(c) if stand_in else 100,
                    self.links(c.link) if c.link is not None else None, shift=shift)

    def runs(self, node):
        out, tail = [], None

        def add(text, look):
            if out and out[-1].look == look:
                out[-1] = Run(out[-1].text + text, look)
            elif text:
                out.append(Run(text, look))

        if all(piece.leader for row in node.rows for piece in row):
            # LibreOffice gives a line of nothing but tabs a height of its own.
            tail = self.look(node.rows[0][0].line.chars[0], node.size)._replace(under=False, raised=0, href=None)
        for k, row in enumerate(node.rows):
            for n, piece in enumerate(row):
                line = piece.line
                main = line.main_size
                if piece.leader:
                    look = self.look(line.chars[0], main)._replace(under=False, raised=0, href=None, spacing=0)
                    gap = piece.x0 - row[n - 1].x1 if n else 0
                    add("\t\t" if gap > 0.4 * node.size else " \t" if gap > 0.15 * node.size else "\t", look)
                    continue
                spacing = self._spacing(piece, node)
                order, kinds = [(c, c.space) for c in piece.chars], {}
                if line.rtl:
                    order = layout.reading_order(piece.chars)
                    kinds = {id(c): kind != "L" for c, kind in zip(piece.chars, layout.directions(piece.chars)[0])}
                for i, (c, space) in enumerate(order):
                    look = self.look(c, main, spacing, line.base)
                    if kinds.get(id(c)):
                        look = look._replace(rtl=True)
                    if i == 0 and n:
                        close = _close(row[n - 1], piece, node.size)
                        add(" " if close else "\t", (out[-1].look if out else look)._replace(under=False, href=None))
                    elif space and i:
                        before = out[-1].look if out else look
                        add(" ", before if before.raised == 0 else look._replace(raised=0))
                    add(c.text, look)
            if k + 1 < len(node.rows):
                self._join(out, node, k)
        if tail:
            add("\xa0", tail)
        return out

    def _join(self, out, node, k):
        """The end of line ``k`` of a paragraph and the start of the next."""
        text, look = out[-1]
        following = node.rows[k + 1][0].chars[0].text
        if k in node.breaks:
            out[-1] = Run(text + "\n", look)
        elif text[-1:] in "-‐­" and len(text) > 1 and text[-2].isalpha() and following[:1].islower():
            words = (("".join(r.text for r in out[-3:])).split() or [""])[-1]
            if not webpage._compound(words):
                out[-1] = Run(text[:-1] + "\xad", look)
        elif not (webpage._CJK.match(text[-1:]) and webpage._CJK.match(following[:1])) and text[-1:] not in "-/":
            out[-1] = Run(text + " ", look)

    def _spacing(self, piece, node):
        """Twips to add to each letter: in a paragraph what _fit worked out, on a
        row of its own what it takes to be about as wide as it was (letters
        set apart, or closer) and to end before the next piece."""
        twips = self.squeeze.get(id(piece.line))
        count = len(piece.chars) - 1 + sum(c.space for c in piece.chars[1:])
        if twips is None:
            if len(node.rows) > 1 or count < 1:
                return 0
            wide = self.type.width(piece.chars)
            goal = piece.chars[-1].x0 + piece.chars[-1].advance - piece.chars[0].x0
            row = node.rows[0]
            after = row[row.index(piece) + 1:row.index(piece) + 2]
            most = max(goal, after[0].x0 - piece.x0 - 0.2 * node.size) if after else goal + 0.5 * node.size
            twips = round((goal - wide) / count * TW) if count > 2 else 0
            if wide + twips * count / TW > most - 0.004 * wide:
                twips = math.floor((most - 0.006 * wide - wide) / count * TW)
        size = piece.line.size * TW
        return max(-round(0.12 * size), min(round(size), twips))


def _close(before, piece, size):
    """Whether only a space goes between two pieces, not a tab."""
    return piece.x0 - before.x1 < (0.6 if before.leader else 0.45) * size


def _figure(piece):
    text = "".join(c.text for c in piece.chars)
    return any(c.isdigit() for c in text) and not any(c.isalpha() for c in text)


def _from_right(lines):
    """Whether most of the text is read from the right."""
    if not any(ln.rtl for ln in lines):
        return False
    letters = [layout.right_to_left(c.text) for ln in lines for c in ln.chars if c.text[:1].isalpha()]
    return sum(letters) >= 0.5 * len(letters)


def _line_of(piece):
    line = layout.Line(piece.chars[0])
    line.chars, line.x1, line.angle = list(piece.chars), max(c.x1 for c in piece.chars), piece.line.angle
    line.rtl = piece.line.rtl
    line.size, line.base = piece.line.size, piece.line.base
    return line


# -- from nodes to paragraphs and tables with their measures -------------------------------------

def _tw(points):
    return round(points * TW)


def _low(node):
    """Where a node starts when it has all the room it wants."""
    if not isinstance(node, _Text):
        return node.top
    return node.bases[0] - UP * (node.spacing if node.spacing and len(node.rows) > 1 else NATURAL * node.size)


def _settle(reader, nodes, top, x0, x1, bottom=None, fills=None, page=False):
    """[Para | Table] for the nodes of a region that starts at ``top``, and
    where they end; ``bottom``: where the region does. ``page``: the region
    is a page. Word drops the space above the first paragraph of a page, so
    a line of a point starts it."""
    out, y = [], _tw(top)
    if page and nodes:
        out.append(Para(line=TW))
        y += TW
    for k, node in enumerate(nodes):
        follows = _low(nodes[k + 1]) if k + 1 < len(nodes) else bottom
        if isinstance(node, _Text):
            y = _settle_text(reader, out, node, y, follows)
            continue
        gap = _tw(node.top) - y
        if gap >= TW or not out or isinstance(out[-1], Table):
            if out or gap >= TW:
                # Space above a line, not a tall line: that would have to stand clear of page headers.
                out.append(Para(line=TW, before=max(0, gap - TW)))
                y += max(TW, gap)
        table, height = (_grid_table if isinstance(node, _Grid) else _beside_table)(reader, node, y, x0, fills)
        out.append(table)
        y += height
    return out, y


def _within(body, over):
    """Take ``over`` twips from the space above the last paragraphs, so that
    text at the very foot of a page doesn't go on to the next."""
    for item in reversed(body):
        if over <= 0:
            return
        if isinstance(item, Para):
            less = min(over, item.before)
            item.before -= less
            over -= less


def _settle_text(reader, out, node, y, follows):
    size, count, first, last = _tw(node.size), len(node.rows), _tw(node.bases[0]), _tw(node.bases[-1])
    line = _tw(node.spacing) if node.spacing and count > 1 else round(NATURAL * size)
    if count == 1 and follows is not None:
        line = max(round(0.98 * size), min(line, round((_tw(follows) - last) / DOWN)))
    before = first - round(UP * line) - y
    if before < 0:  # no room for it: lines a little closer together
        line = max(round(0.92 * size), min(line, round((last + DOWN * line - y) / count)
                                           if count > 1 else round((first - y) / UP)))
        before = max(0, first - round(UP * line) - y)
        late = (y + before + round(UP * line) - first) / TW
        if late > 2 and count == 1 and not any(p.leader for p in node.rows[0]):
            # Set beside or over what is before it: a place of its own.
            reader.labels += [_line_of(p) for p in node.rows[0]]
            return y
    before = min(before, 31000)
    out.append(Para(reader.runs(node), line, before, _tw(node.left), _tw(node.right), _tw(node.first), node.align,
                    [(_tw(at), kind, leader) for at, kind, leader in node.tabs], node.level, node.item,
                    rtl=node.rtl))
    return y + before + line * count


def _grid_table(reader, node, y, x0, fills):
    grid = node.grid
    xs, ys = [_tw(x) for x in grid.xs], [_tw(v) for v in grid.ys]
    owner = {}
    for cell, content in node.cells:
        for r in range(cell.row, cell.row + cell.rows):
            owner[r, cell.col] = (cell, content)
    rows, start = [], ys[0]
    for r in range(len(ys) - 1):
        cells, c, end = [], 0, ys[r + 1]
        while c < len(xs) - 1:
            cell, content = owner[r, c]
            left, _, right, bottom = grid.cell_box(cell)
            fill = fills(grid.cell_box(cell)) if fills else None
            borders = {side: (width, layout.hex_color(color)) for side, (width, color) in cell.borders.items()
                       if fill or min(color) < 250}  # white on white is no line
            merge = None if cell.rows == 1 else "restart" if r == cell.row else "continue"
            made = []
            above, below = (cell.borders.get(side, (0,))[0] for side in ("top", "bottom"))
            if r == cell.row:  # what is in it starts under the line above it
                made, low = _settle(reader, content, start / TW + above, left, right, bottom - below - 0.3, fills)
                if cell.rows == 1:
                    end = max(end, low + _tw(below) + (TW if made and isinstance(made[-1], Table) else 0))
            if not made:
                made = [Para(line=max(TW, min(_tw(12), ys[r + 1] - start - _tw(above + below + 0.5))), left=60)]
            cells.append(Cell(made, cell.cols, merge, borders, fill))
            c += cell.cols
        rows.append((max(TW, end - start), cells))
        start = max(start + TW, end)  # a row that grew takes from the next
    below = max((cell.borders.get("bottom", (0,))[0] for cell, _ in node.cells
                 if cell.row + cell.rows == len(ys) - 1), default=0)  # stands under the last row
    return Table(xs[0] - _tw(x0), [b - a for a, b in zip(xs, xs[1:])], rows), start - ys[0] + _tw(below)


def _beside_table(reader, node, y, x0, fills):
    xs, rows, start, tops = [_tw(x) for x in node.xs], [], y, [*node.tops[1:], None]
    for row, following in zip(node.rows, tops):
        cells, end = [], y
        for nodes, left, right in zip(row, node.xs, node.xs[1:]):
            made, low = _settle(reader, nodes, y / TW, left, right, following, fills)
            end = max(end, low + (TW if made and isinstance(made[-1], Table) else 0))
            cells.append(Cell(made or [Para(line=TW)]))
        end = max(end, y + TW)
        rows.append((end - y, cells))
        y = end
    return Table(xs[0] - _tw(x0), [b - a for a, b in zip(xs, xs[1:])], rows, whole=False), y - start


# -- what is placed behind the text -----------------------------------------------------------------

def _pack(image):
    small = image.resize((max(1, image.width // 4), max(1, image.height // 4)), 0)
    flat = small.getcolors(400) is not None
    buf = io.BytesIO()
    if flat:
        image.save(buf, "PNG", compress_level=6)
    else:
        image.save(buf, "JPEG", quality=88)
    return buf.getvalue(), "png" if flat else "jpeg"


def _placed(doc, index, page, things, used):
    """The drawn things not taken into the text or a table: shapes, and
    pictures of what isn't lines and boxes."""
    rest = [t for k, t in enumerate(things) if k not in used] if things is not None else None
    if not doc.has_background(index):
        rest = [t for t in rest or [] if not isinstance(t, drawn.Art)]
        return [_shape(t) for t in rest][:MOST_SHAPES]
    if rest is None:
        art, rest = [(0, 0, page.width, page.height)], []
    else:
        art = [(t.x0 - 0.5, t.y0 - 0.5, t.x1 + 0.5, t.y1 + 0.5) for t in rest if isinstance(t, drawn.Art)]
        rest = [t for t in rest if not isinstance(t, drawn.Art)]
        if len(rest) > MOST_SHAPES:  # a map, a drawing: a picture of it
            art += [(t.x0 - 1, t.y0 - 1, t.x1 + 1, t.y1 + 1) for t in rest]
            rest = []
    art = webpage._merge_boxes([(max(0, a[0]), max(0, a[1]), min(page.width, a[2]), min(page.height, a[3]))
                                for a in art])
    reach = 4
    while len(art) > 40:
        art = webpage._merge_boxes([(min(b[0] for b in g), min(b[1] for b in g), max(b[2] for b in g),
                                     max(b[3] for b in g)) for g in webpage._clusters(art, reach)])
        reach *= 2
    out = [_shape(t) for t in rest if not any(a[0] <= t.x0 and a[1] <= t.y0 and t.x1 <= a[2] and t.y1 <= a[3]
                                              for a in art)]
    if art:
        image = doc.render(index, PICTURE_DPI, without_text=True)
        sx, sy = image.width / page.width, image.height / page.height
        for x0, y0, x1, y1 in art:
            box = (int(x0 * sx), int(y0 * sy), min(image.width, int(x1 * sx) + 1), min(image.height, int(y1 * sy) + 1))
            if box[2] - box[0] < 2 or box[3] - box[1] < 2:
                continue
            crop = image.crop(box)
            if min(low for low, _ in crop.getextrema()) >= 250:
                continue  # nothing to see
            out.append(Picture(box[0] / sx, box[1] / sy, box[2] / sx, box[3] / sy, *_pack(crop)))
    return out


def _shape(t):
    if isinstance(t, drawn.Stroke):
        color, half = layout.hex_color(t.color), max(t.width, 0.5) / 2
        if t.dashed:
            return Shape(t.x0, t.y0, t.x1, t.y1, None, color, t.width, True)
        # A thin bar: LibreOffice turns some lines without a width on their side.
        return (Shape(t.x0, t.y0 - half, t.x1, t.y0 + half, color) if t.level else
                Shape(t.x0 - half, t.y0, t.x0 + half, t.y1, color))
    return Shape(t.x0, t.y0, t.x1, t.y1, layout.hex_color(t.fill) if t.fill else None,
                 layout.hex_color(t.stroke) if t.stroke else None, t.width)


def _tints(doc, index, page):
    """fills(box): the colour of a cell on the page, or None when white."""
    if not doc.has_background(index):
        return None
    import numpy as np

    image = np.asarray(doc.render(index, 72, without_text=True))
    sy, sx = image.shape[0] / page.height, image.shape[1] / page.width

    def fill(box):
        x0, y0, x1, y1 = box
        inset = min(2.0, (x1 - x0) / 4, (y1 - y0) / 4)
        part = image[int((y0 + inset) * sy):max(int((y0 + inset) * sy) + 1, int((y1 - inset) * sy)),
                     int((x0 + inset) * sx):max(int((x0 + inset) * sx) + 1, int((x1 - inset) * sx))]
        if not part.size:
            return None
        flat = part.reshape(-1, 3)
        color = np.median(flat, axis=0)
        if color.min() >= 250 or (np.abs(flat - color).max(axis=1) <= 6).mean() < 0.6:
            return None  # white, or a picture
        return layout.hex_color(tuple(int(v) for v in color))

    return fill


# -- a page ------------------------------------------------------------------------------------------

def _into_cells(found, lines):
    """Lines and smaller grids into the cells they are in: (the grids not in
    another, the lines in none)."""
    found = sorted(found, key=lambda g: (g.box[2] - g.box[0]) * (g.box[3] - g.box[1]))
    outer = []

    def cell_at(grid, x, y):
        x0, y0, x1, y1 = grid.box
        if x0 - 1 <= x <= x1 + 1 and y0 - 1 <= y <= y1 + 1:
            for cell in grid.cells:
                a, b, c, d = grid.cell_box(cell)
                if a - 1 <= x <= c + 1 and b - 1 <= y <= d + 1:
                    return cell
        return None

    for grid in found:
        grid.inside = {}
    for k, grid in enumerate(found):
        x0, y0, x1, y1 = grid.box
        for other in found[k + 1:]:
            a, b, c, d = other.box
            if a - 1 <= x0 and b - 1 <= y0 and x1 <= c + 1 and y1 <= d + 1:
                cell = cell_at(other, (x0 + x1) / 2, (y0 + y1) / 2)
                box = other.cell_box(cell) if cell else (0, 0, 0, 0)
                if cell and box[0] - 1 <= x0 and x1 <= box[2] + 1 and box[1] - 1 <= y0 and y1 <= box[3] + 1:
                    other.inside.setdefault(id(cell), ([], []))[1].append(grid)
                    break
        else:
            outer.append(grid)
    loose = []
    for line in lines:
        rest = line
        for grid in found:
            x0, y0, x1, y1 = grid.box
            y = line.base - 0.3 * line.size
            if not y0 - 1 <= y <= y1 + 1 or rest.x1 <= x0 or rest.x0 >= x1:
                continue
            here = {}
            for c in rest.chars:
                cell = cell_at(grid, (c.x0 + c.x1) / 2, y)
                here.setdefault(id(cell) if cell else None, []).append(c)
            if set(here) == {None}:
                continue
            for key, chars in here.items():
                part = rest
                if len(here) > 1:
                    part = layout.Line(chars[0])
                    part.chars, part.x1 = chars, max(c.x1 for c in chars)
                    part.base, part.size = line.base, line.size
                if key is None:
                    loose.append(part)
                else:
                    grid.inside.setdefault(key, ([], []))[0].append(part)
            break
        else:
            loose.append(rest)
    return outer, loose


def _with_labels(grid, loose, others):
    """Whether lines right beside a grid name its rows: then it gets a column
    without borders for them."""
    x0, y0, x1, y1 = grid.box
    for side in (0, 1):
        near = [ln for ln in loose if y0 <= ln.base - 0.3 * ln.size <= y1 and (ln.x1 <= x0 + 1 if side == 0 else
                                                                               ln.x0 >= x1 - 1)]
        if not near or len(near) < 0.5 * (len(grid.ys) - 1) or len(grid.ys) < 4:
            continue
        a, b = min(ln.x0 for ln in near), max(ln.x1 for ln in near)
        if b - a > 0.35 * (x1 - x0) or any(g.box[1] < y1 and g.box[3] > y0 and g.box[0] < b and g.box[2] > a
                                           for g in others):
            continue
        rows = [bisect.bisect_right(grid.ys, ln.base - 0.3 * ln.size) - 1 for ln in near]
        if any(not (grid.ys[max(0, r)] - 1 <= ln.base - 0.8 * ln.size
                    and ln.base + 0.15 * ln.size <= grid.ys[min(r + 1, len(grid.ys) - 1)] + 1)
               for ln, r in zip(near, rows)):
            continue  # not set row by row
        for cell in grid.cells:
            cell.col += side == 0
        extra = 0 if side == 0 else len(grid.xs) - 1
        grid.xs = [a - 2, *grid.xs] if side == 0 else [*grid.xs, b + 2]
        grid.cells += [grids.Cell(r, extra, 1, 1, {}) for r in range(len(grid.ys) - 1)]
        grid.cells.sort(key=lambda cell: (cell.row, cell.col))
        grid.box = (grid.xs[0], y0, grid.xs[-1], y1)
        return True
    return False


def _apart(heads, lines, found):
    """The lines of ``heads`` with nothing of the page's own text or tables at
    their height (which would have to go around them)."""
    heads = list(heads)
    while True:
        others = [(ln.base - 0.96 * ln.size, ln.base + 0.24 * ln.size) for ln in lines if ln not in heads]
        others += [(g.box[1], g.box[3]) for g in found]
        clear = [ln for ln in heads if not any(a < ln.base + 0.24 * ln.size and b > ln.base - 0.96 * ln.size
                                               for a, b in others)]
        if len(clear) == len(heads):
            return heads
        heads = clear


def _near(rows):
    """Rows of a header or footer in groups of rows close to each other."""
    groups = []
    for row in rows:
        if groups and row[0].base - groups[-1][-1][0].base <= 2.5 * row[0].size:
            groups[-1].append(row)
        else:
            groups.append([row])
    return groups


def _frame(reader, rows):
    """A running header or footer: paragraphs in one place of their own."""
    reach = [reader._reach(ln) for row in rows for ln in row]
    x0, x1 = min(r[0] for r in reach) - 1, max(r[1] for r in reach) + 1
    nodes = [reader._row(row, x0, x1) for row in rows]
    top = _low(nodes[0])
    paras, end = _settle(reader, nodes, top, x0, x1)
    spare = max(0, min(max(6, 0.25 * (x1 - x0)), reader.page.width - x1 - 1))  # so that a line that turns out wider doesn't wrap
    for para in paras:
        para.frame = (_tw(x0), _tw(top), _tw(x1 - x0 + spare), end - _tw(top))
        para.right = max(0, para.right) + _tw(spare) if para.align in ("right", "center") and not para.rtl else 0
        para.left += _tw(spare) * para.rtl
    return paras


def _label(reader, line):
    """A line at a place of its own (turned text, letters on a drawing)."""
    piece = _Piece(line.x0, line.x1, line.chars, line=line)
    rtl = _from_right([line])
    node = _Text([[piece]], [line.base], line.size, 0, 0, 0, rtl=rtl)
    height, w = NATURAL * line.size, line.x1 - line.x0 + 4
    top = line.base - UP * height
    if line.angle % 90:  # it fills its box: as high as its letters
        low = 0.2 if re.search("[gjpqyQ,;()]", line.text) else 0
        top, height, w = line.base - 0.72 * line.size, (0.72 + low) * line.size, w - 4
    x, y = layout.to_page(line.angle, line.x0 + w / 2, top + height / 2)
    pale = line.size > 30 and min(line.chars[0].color) > 150  # a watermark
    return Label(x - w / 2, y - height / 2, x + w / 2, y + height / 2, line.angle,
                 Para(reader.runs(node), round(_tw(NATURAL * line.size)), rtl=rtl), pale)


def read(doc, page, type_, writer, running, numbers, margins):
    """The docxwrite.Sheet of a page. ``running``: ids of the lines of its
    header and footer; ``numbers``: {page number: its number in the result}."""
    index = page.number - 1
    raw = doc.doc[index]
    try:
        things = drawn.read(raw, page.geometry)
    finally:
        raw.close()

    def links(k):
        link = page.links[k]
        if "uri" in link:
            return webpage._safe_uri(link["uri"])
        return f"#page-{numbers[link['page']]}" if link["page"] in numbers else None

    reader = _Reader(page, type_, writer, things, links)
    lines = [ln for ln in page.lines if ln.angle == 0]
    turned = [ln for ln in page.lines if ln.angle != 0]
    boxes = [(ln.x0, ln.base - 0.7 * ln.size, ln.x1, ln.base) for ln in lines]
    found, reader.used = grids.find(things or [], boxes)
    heads = _apart([ln for ln in lines if id(ln) in running], lines, found)
    lines = [ln for ln in lines if ln not in heads]
    reader.rules(lines + heads)
    reader.figures(lines + heads)
    outer, loose = _into_cells(found, lines)
    if any(_with_labels(grid, loose, [g for g in outer if g is not grid]) for grid in outer):
        outer, loose = _into_cells(found, lines)
    left, top, right, _ = margins
    x0, x1 = left, page.width - right
    nodes = reader.nodes(loose, outer, x0, x1) if loose or outer else []
    edges = [_low(n) - 1 if isinstance(n, _Text) else n.top - 2 for n in nodes[:1]]
    edges += [ln.base - 1.2 * ln.size - 1 for ln in heads]
    top = max(0.0, min([top, *edges]))
    body, end = _settle(reader, nodes, top, x0, x1, page.height, _tints(doc, index, page) if found else None, True)
    _within(body, end + (TW if body and isinstance(body[-1], Table) else 0) - _tw(page.height) + 2 * TW)
    if page.covered:
        if not body or isinstance(body[-1], Table):
            body.append(Para(line=TW))
        body[-1].runs.append(Run(" ".join(["", *page.covered]), Look(size=2, vanish=True)))
    frames = [para for group in _near(reader._rows_of(heads)) for para in _frame(reader, group)]
    placed = _placed(doc, index, page, things, reader.used)
    placed += [_label(reader, ln) for ln in turned + reader.labels]
    return Sheet(page.width, page.height, body, frames, placed), top


# -- the file ------------------------------------------------------------------------------------------

class Pages:
    """Pages read and then set for Word, a few at a time (see workers.over)."""

    def __init__(self, path, password, indices, kinds):
        self.doc = layout.Document(path, password, indices, checked=True).__enter__()
        self.pages, self.type, self.whole = workers.Shelf(len(indices)), _Type(kinds), None

    def close(self):
        self.doc.__exit__()

    def read(self, indices):
        self.doc.near(indices)
        return [self._read(index) for index in indices]

    def _read(self, index):
        page = self.doc.page(index)
        _signs(page.chars)
        _shown(page)
        self.pages.put(index, page)
        return _facts(page, self.type)

    def settle(self, whole):
        self.whole, self.type.scales = whole, whole.scales

    def write(self, indices):
        return [self._write(self.pages.take(index)) for index in indices]

    def _write(self, page):
        """(the docxwrite.Sheet of a page, where its text starts)"""
        whole = self.whole
        heads, kept = ({id(page.lines[k]) for k in which.get(page.number, ())} for which in (whole.heads, whole.kept))
        writer = webpage._Writer(whole.body, whole.bold, whole.numbers, page, kept)
        return read(self.doc, page, self.type, writer, heads, whole.numbers, (*whole.margins[_size(page)], 0))


class _Facts(NamedTuple):
    """What the whole document needs to know of a page."""

    number: int
    size: tuple    # of the page, in whole points
    width: float
    type: dict     # how wide its letters are, see _Type.learn
    looks: dict    # {(font in Word, half points): letters}
    sizes: dict    # {points: letters}, by the main size of lines
    hidden: int    # letters that don't show, that do, that are bold
    shown: int
    bold: int
    edges: list    # see webpage.edge_lines
    outer: list    # level lines in the outer 16%: [(place in page.lines, key, height / 4, x0, x1, top)]
    inner: tuple   # (left, right, top) of its other level lines, or None


class _Whole(NamedTuple):
    """What only the whole document tells."""

    scales: dict   # see _Type.scale
    body: int      # the size of most text, its look, whether it is bold
    plain: Look
    bold: bool
    heads: dict    # {page number: places in page.lines of its header and footer}
    kept: dict     # ... of running lines that stay in the text, see webpage.running_lines
    margins: dict  # {size of page: (left, top, right)}
    numbers: dict  # {page number: its number in the result}


def _size(page):
    return round(page.width), round(page.height)


def _facts(page, type_):
    type_.totals = {}
    type_.learn(page.chars)
    looks, sizes, outer, inner = {}, {}, [], []
    for c in page.chars:
        key = (type_.name(c)[0], round(c.size * 2))
        looks[key] = looks.get(key, 0) + 1
    edge = 0.16 * page.height
    for k, line in enumerate(page.lines):
        sizes[round(line.main_size)] = sizes.get(round(line.main_size), 0) + len(line.chars)
        if line.angle:
            continue
        if edge < line.base < page.height - edge:
            inner.append((line.x0, line.x1, line.base - line.size))
        else:
            outer.append((k, webpage._running_key(line), round(line.base / 4), line.x0, line.x1, line.base - line.size))
    hidden = sum(1 for c in page.chars if c.hidden)
    return _Facts(page.number, _size(page), page.width, type_.totals, looks, sizes, hidden, len(page.chars) - hidden,
                  sum(c.bold for c in page.chars), webpage.edge_lines(page), outer,
                  (min(i[0] for i in inner), max(i[1] for i in inner), min(i[2] for i in inner)) if inner else None)


def _add(counts):
    """{key: number} of all of ``counts``, keys in the order they come up."""
    out = {}
    for some in counts:
        for key, n in some.items():
            out[key] = out.get(key, 0) + n
    return out


def _whole(facts, kinds):
    if sum(f.hidden for f in facts) > sum(f.shown for f in facts):
        raise Scanned
    type_ = _Type(kinds)
    for f in facts:
        for key, some in f.type.items():
            total = type_.totals.setdefault(key, [0.0, 0.0, 0])
            for n, value in enumerate(some):
                total[n] += value
    type_.learned()
    looks, sizes = _add(f.looks for f in facts), _add(f.sizes for f in facts)
    body = max(sizes, key=sizes.get) if sizes else 12
    running, kept = webpage.running_lines({f.number: f.edges for f in facts}, body)
    heads = _heads(facts, running, kept)
    return _Whole(type_.scales, body, Look(*max(looks, key=looks.get)) if looks else Look(),
                  sum(f.bold for f in facts) > 0.6 * sum(f.hidden + f.shown for f in facts), heads, kept,
                  {size: _margins([f for f in facts if f.size == size], heads) for size in {f.size for f in facts}},
                  {f.number: n + 1 for n, f in enumerate(facts)})


def _margins(facts, heads):
    """(left, top, right) for pages of one size, in points: where most of
    their text starts and ends."""
    lefts, rights, tops = [], [], []
    for f in facts:
        lines = [line[3:] for line in f.outer if line[0] not in heads.get(f.number, ())]
        lines += [(f.inner[0], f.inner[1], f.inner[2])] if f.inner else []
        if lines:
            lefts.append(min(x0 for x0, _, _ in lines))
            rights.append(f.width - max(x1 for _, x1, _ in lines))
            tops.append(min(top for _, _, top in lines))
    if not lefts:
        return 36.0, 36.0, 36.0
    side = lambda values: max(0.0, min(statistics.median(values), 144.0, facts[0].width / 4))  # noqa: E731
    return side(lefts), max(0.0, min(min(tops) - 4, 144.0)), side(rights)


def _heads(facts, running, kept):
    """{page number: places of the lines of its header and footer}: the
    running lines, and what else is at the same place in the outer 16% of
    most of three or more pages."""
    counts = {}
    for f in facts:
        for _, key, at, *_ in f.outer:
            for near in (at - 1, at, at + 1):
                counts.setdefault((key, near), set()).add(f.number)
    found = {}
    for f in facts:
        some = {*running.get(f.number, ()), *kept.get(f.number, ())}
        if len(facts) >= 3:
            some.update(k for k, key, at, *_ in f.outer if len(counts[key, at]) >= 0.6 * len(facts))
        if some:
            found[f.number] = some
    return found


def convert(path, output, password=None, pages=None):
    """Convert ``path`` to a Word document that keeps its pages. Raises
    Scanned when most of the file is a scan with recognised text."""
    indices, title, lang = layout.about(path, password, pages)
    kinds = _kinds(path, password, indices)

    def job(crew):
        runs = workers.runs(indices, crew.size)
        facts = [f for some in crew.map("read", runs, part=(0, 0.6)) for f in some]
        whole = _whole(facts, kinds)
        crew.tell("settle", whole)
        return facts, whole, [w for some in crew.map("write", runs, same=True, part=(0.6, 1)) for w in some]

    facts, whole, written = workers.over(workers.how_many(len(indices), 0.15), "pdfmanager.wordpage:Pages",
                                         (str(path), password, indices, kinds), job)
    highest = {}
    for f, (_, start) in zip(facts, written):
        highest[f.size] = min(start, highest.get(f.size, start))
    for f, (sheet, start) in zip(facts, written):
        # Pages of a size share a margin: the rest is an empty line.
        (left, _, right), top = whole.margins[f.size], highest[f.size]
        sheet.margins = (_tw(left), _tw(top), _tw(right), 0)
        room = _tw(start) - _tw(top)
        if room and sheet.body:
            if len(sheet.body) < 2 or not isinstance(sheet.body[1], Para):
                sheet.body.insert(1, Para(line=TW))
                room = max(0, room - TW)
            sheet.body[1].before += room
        docxwrite.fit(sheet)
    return docxwrite.write([sheet for sheet, _ in written], output, whole.plain, title or Path(path).stem, lang)


def _shown(page):
    """Take text that doesn't show (invisible, covered, white on white) out of
    a page whose text does; whole lines of it are kept for Word's hidden text."""
    page.covered = []
    gone = {id(c) for c in page.chars if c.hidden or c.unseen}
    if not gone or len(gone) > 0.5 * len(page.chars):
        return
    for line in page.lines:  # a word is covered as a whole: thin letters drawn twice can seem to be
        for word in _words(line.chars):
            if any(id(c) not in gone for c in word):
                gone.difference_update(id(c) for c in word)
    lines = []
    for line in page.lines:
        seen = [c for c in line.chars if id(c) not in gone]
        if len(seen) < len(line.chars):
            if not seen:
                page.covered.append(line.text)
                continue
            line.chars, line.x0, line.x1 = seen, seen[0].x0, max(c.x1 for c in seen)
        lines.append(line)
    page.lines = lines


def _words(chars):
    words = []
    for c in chars:
        if words and not c.space:
            words[-1].append(c)
        else:
            words.append([c])
    return words
