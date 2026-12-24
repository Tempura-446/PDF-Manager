# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What is on a page and where, for the PowerPoint and HTML exports.

  * The text with its look: each character's font (mapped to a common font:
    Helvetica → Arial, Times → Times New Roman, Courier → Courier New),
    size, bold, italic and colour, and where it is on the page as shown.
  * Characters → lines → blocks (lines that belong together: the same size,
    evenly spaced, one under the other) → paragraphs, with the alignment.
  * The page drawn without its text: the text-showing operators are taken
    out of a copy of the page (pikepdf), which is then drawn (pypdfium2).
    Text that clips (a picture shaped like letters) stays in the drawing.
  * Links: web addresses and links to other pages.

Coordinates are points from the top left of the page as shown (its crop box
and rotation applied), y downwards, like a picture of the page. Angles are
degrees clockwise. Invisible text (the searchable layer of an OCRed scan)
is read, marked ``hidden``. Text is read once as a reader sees it: a
character drawn twice at nearly the same place is read once, text wholly off
the page is left out, and so is a copy of the page's text that doesn't show
(invisible, white on white, under a picture, clipped away, in a hidden
layer); what is left out is in the page's ``dropped``.
"""

import logging
import bisect
import ctypes
import io
import math
import operator
import re
import statistics
import struct
import unicodedata
import warnings
from pathlib import Path

from pdfmanager import core
from pdfmanager.pageranges import parse_page_ranges

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
BULLETS = "•◦▪▫‣⁃●○■□►▸–-*·"
LIST_ITEM = re.compile(r"^(?:[" + re.escape(BULLETS) + r"]\s+|\(?(\d{1,3}|[a-zA-Z]|[ivx]{2,5}|[IVX]{2,5})[.)]\s+)")
LONE_MARK = re.compile(r"[•◦▪▫‣⁃●○■□►▸o\uf0b7\uf0a7]|\(?(\d{1,3}|[a-zA-Z]|[ivx]{2,5})[.)]"
                       r"|\d{1,2}(\.\d{1,2}){1,3}\.?")
GAP = 1.5  # font sizes of white space that split a line into pieces
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f￾￿]")


# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------

# Ascent and descent of the fonts the text is shown in, in font sizes.
METRICS = {"Arial": (0.905, 0.212), "Times New Roman": (0.891, 0.216),
           "Courier New": (0.833, 0.23)}
GENERIC = {"Arial": "sans-serif", "Times New Roman": "serif", "Courier New": "monospace"}

_FAMILIES = {
    "helvetica": "Arial", "arial": "Arial", "helveticaneue": "Arial", "arialnarrow": "Arial Narrow",
    "liberationsans": "Arial", "nimbussans": "Arial", "nimbussansl": "Arial",
    "times": "Times New Roman", "timesnewroman": "Times New Roman", "timesroman": "Times New Roman",
    "liberationserif": "Times New Roman", "nimbusroman": "Times New Roman",
    "nimbusromno9l": "Times New Roman",
    "courier": "Courier New", "couriernew": "Courier New", "liberationmono": "Courier New",
    "nimbusmono": "Courier New", "nimbusmonol": "Courier New",
    "symbol": "Times New Roman", "zapfdingbats": "Segoe UI Symbol", "dingbats": "Segoe UI Symbol",
    "dejavusans": "DejaVu Sans", "dejavuserif": "DejaVu Serif", "dejavusansmono": "DejaVu Sans Mono",
    "segoeui": "Segoe UI", "msgothic": "MS Gothic", "msmincho": "MS Mincho",
}
_SUBSET = re.compile(r"^[A-Z]{6}\+")
_BOLD = re.compile(r"bold|black|heavy|semibold|demi|medi(?!um)|ultra|extrab", re.I)  # (NimbusRomNo9L-Medi)
_ITALIC = re.compile(r"italic|oblique|inclined|slanted|(?:^|[a-z])It(?:al)?$", re.I)
_MEANINGLESS = re.compile(r"^(?:[A-Z]{0,3}\d+(?:_\d+)?|CIDFont.*|Identity.*|Font\d*|)$", re.I)
_TEX = re.compile(r"^(?:CM|LM|SF|EU|MS[AB]M)[A-Z]*\d*$|^LM(?:Roman|Sans|Mono)", re.I)
FIXED_PITCH, SERIF, ITALIC, FORCE_BOLD = 1, 2, 64, 0x40000


def font_look(name, flags=0, weight=0):
    """(family, bold, italic) for a PDF font name like
    "ABCDEF+TimesNewRomanPS-BoldItalicMT": the family as a common font
    (Arial, Times New Roman, Courier New, or the font's own name)."""
    name = _SUBSET.sub("", name or "").strip()
    family, _, style = name.replace(",", "-").partition("-")
    family, style = family.strip(), style.strip()
    if not style:  # "ArialBold", "TimesBoldItalic"
        m = re.match(r"^(.+?)((?:Semi|Demi|Extra|Ultra)?(?:Bold|Black|Heavy)?"
                     r"(?:Italic|Oblique)?)$", family)
        if m and m.group(2):
            family, style = m.group(1), m.group(2)
    key = re.sub(r"(PSMT|PS|MT|Std|LT)$", "", family.replace(" ", "")).lower()
    # ``weight`` is a guess from the font's stems: the name of a common font knows better.
    bold = bool(_BOLD.search(style)) or bool(flags & FORCE_BOLD) or (weight >= 600 and key not in _FAMILIES)
    italic = bool(_ITALIC.search(style)) or bool(flags & ITALIC)
    if _TEX.match(family):
        upper = family.upper()
        bold = bold or "BX" in upper or "BOLD" in upper or upper.startswith("CMB")
        italic = italic or any(k in upper for k in ("TI", "SL", "MI", "ITALIC"))
        common = ("Courier New" if "TT" in upper or "MONO" in upper else
                  "Arial" if "SS" in upper or "SANS" in upper else "Times New Roman")
        return common, bold, italic
    if key in _FAMILIES:
        return _FAMILIES[key], bold, italic
    if _MEANINGLESS.match(family) or len(key) < 3:
        common = ("Courier New" if flags & FIXED_PITCH else
                  "Times New Roman" if flags & SERIF else "Arial")
        return common, bold, italic
    family = re.sub(r"(PSMT|PS|MT)$", "", family)
    family = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", family).strip()
    return family, bold, italic


def is_family(font):
    """Whether the font named ``font`` (bytes) is one of the common ones, or has letters as wide."""
    name = _SUBSET.sub("", (font or b"").decode("latin-1")).replace(",", "-").partition("-")[0].replace(" ", "")
    name = re.sub(r"(PSMT|PS|MT|Std|LT)$", "", re.sub(r"(Bold|Italic|Oblique)+(?=$|MT$)", "", name)).lower()
    return name in _FAMILIES


def _real_name(font):
    """The name (bytes) an embedded TrueType or OpenType font gives itself, or
    b"": some programs call every font of a PDF "CIDFont+F1"."""
    import pypdfium2.raw as raw

    size = ctypes.c_size_t()
    if not font or not raw.FPDFFont_GetIsEmbedded(font) or \
            not raw.FPDFFont_GetFontData(font, None, 0, ctypes.byref(size)) or not 12 < size.value < 1 << 25:
        return b""
    data = (ctypes.c_uint8 * size.value)()
    raw.FPDFFont_GetFontData(font, data, size.value, ctypes.byref(size))
    data = bytes(data)
    if data[:4] not in (b"\0\1\0\0", b"OTTO", b"true"):
        return b""
    try:
        for k in range(struct.unpack_from(">H", data, 4)[0]):
            tag, _, at, _ = struct.unpack_from(">4sIII", data, 12 + 16 * k)
            if tag != b"name":
                continue
            _, count, texts = struct.unpack_from(">HHH", data, at)
            for n in range(count):
                platform, _, _, what, length, start = struct.unpack_from(">6H", data, at + 6 + 12 * n)
                if what == 6:  # its PostScript name: "Arial-BoldMT"
                    text = data[at + texts + start:at + texts + start + length]
                    text = text.decode("latin-1" if platform == 1 else "utf-16-be")
                    if re.fullmatch(r"[!-~]{3,63}", text):
                        return text.encode()
    except (struct.error, UnicodeDecodeError):
        pass
    return b""


def metrics(family):
    return METRICS.get(family, (0.9, 0.22))


# --------------------------------------------------------------------------
# Characters, lines, blocks
# --------------------------------------------------------------------------

class Char:
    __slots__ = ("text", "x0", "x1", "base", "size", "angle", "family", "bold", "italic",
                 "color", "hidden", "link", "space", "box", "raised", "origin", "font",
                 "advance", "unseen", "tall", "low")
    unseen: bool  # covered, white on white, cut away: it doesn't show
    tall: float   # the height of its type, and how much of that is below the baseline
    low: float

    def __reduce__(self):  # (packed and unpacked by the thousand)
        return _char, _all(self)

    def style(self):
        return (self.family, round(self.size * 2) / 2, self.bold, self.italic, self.color,
                self.hidden, self.link, self.raised)


_all = operator.attrgetter(*Char.__slots__)


def _char(*values):
    c = Char()
    (c.text, c.x0, c.x1, c.base, c.size, c.angle, c.family, c.bold, c.italic, c.color, c.hidden, c.link, c.space,
     c.box, c.raised, c.origin, c.font, c.advance, c.unseen, c.tall, c.low) = values
    return c


def right_to_left(text):
    """Whether a letter is of a script read from the right (Hebrew, Arabic)."""
    ch = text[:1]
    return ch >= "\u0590" and ("\u0590" <= ch <= "\u08ff" or "\ufb1d" <= ch <= "\ufefc" or "\U00010800" <= ch <= "\U00010fff") \
        and unicodedata.bidirectional(ch) in ("R", "AL")


def as_set(chars):
    """``chars`` (in reading order, as pdfium gives them) with each line that
    holds right-to-left text put in the order of the page, left to right:
    lines, columns and tables are worked out from places."""
    if not any(right_to_left(c.text) for c in chars):
        return chars
    turned = _ligatures_turned(chars)
    out, k = [], 0
    while k < len(chars):
        first, end = chars[k], k + 1
        while end < len(chars) and chars[end].angle == first.angle and \
                abs(chars[end].base - chars[end - 1].base) <= 0.3 * max(chars[end].size, chars[end - 1].size):
            end += 1
        row = chars[k:end]
        k = end
        if not any(right_to_left(c.text) for c in row):
            out += row
            continue
        order = sorted(range(len(row)), key=lambda i: (round((row[i].x0 + row[i].x1) / 2, 1), i))
        for group in _one_glyph(row, order):
            if turned:  # already in the order they are read in: turned round, as the rest of the line is
                order[group.start:group.stop] = order[group.start:group.stop][::-1]
        spaces = [row[order[0]].space and order[0] == 0]
        for i, j in zip(order, order[1:]):  # neighbours on the page: the space between them
            spaces.append(row[max(i, j)].space if abs(i - j) == 1 else
                          row[j].x0 - row[i].x1 > 0.12 * max(row[i].size, row[j].size))
        row = [row[i] for i in order]
        for c, space in zip(row, spaces):
            c.space = space
        # Some programs store brackets as they look, others as they are meant.
        signs = [c for c, kind in zip(row, directions(row)[0]) if kind == "R" and c.text in _MIRRORED]
        if len(signs) > 1 and signs[-1].text in ")]}\u00bb>" and signs[0].text in "([{\u00ab<":
            for c in signs:
                c.text = _MIRRORED[c.text]
        out += row
    return out


def _one_glyph(row, order):
    """The ranges of ``order`` whose right-to-left letters are one glyph."""
    start = 0
    for n in range(1, len(order) + 1):
        if n == len(order) or abs(row[order[n]].x0 - row[order[start]].x0) > 0.05 or \
                abs(row[order[n]].x1 - row[order[start]].x1) > 0.05:
            if n - start > 1 and all(right_to_left(row[i].text) for i in order[start:n]):
                yield range(start, n)
            start = n


def _ligatures_turned(chars):
    """Whether pdfium gives the letters of one glyph in the order they are
    read in (a font made of whole shapes) or turned round (one that says
    which letters each glyph stands for). The ones with lam tell: it is
    read before what it is joined with."""
    read = other = 0
    for a, b in zip(chars, chars[1:]):
        if abs(a.x0 - b.x0) <= 0.05 and abs(a.x1 - b.x1) <= 0.05 and right_to_left(a.text) and a.text != b.text:
            read, other = read + (a.text == "\u0644"), other + (b.text == "\u0644")
    return read > other


_MIRRORED = dict(zip("()[]{}\u00ab\u00bb<>", ")(][}{\u00bb\u00ab><"))


def directions(chars):
    """(the direction of each character: "R", "L" or "N" (figures), that of
    most of the line)."""
    kinds = []  # "R", "L", "N" (figures) or "" (signs)
    for c in chars:
        kind = unicodedata.bidirectional(c.text[:1])
        kinds.append("R" if kind in ("R", "AL") else kind[0] if kind == "L" else "N" if kind in ("EN", "AN") else "")
    mostly = "R" if kinds.count("R") >= kinds.count("L") else "L"
    for k, kind in enumerate(kinds):  # a sign in a figure or a word ("4,500")
        if not kind and 0 < k < len(kinds) - 1 and not (chars[k].space or chars[k + 1].space) \
                and kinds[k - 1] == kinds[k + 1] in ("N", "L"):
            kinds[k] = kinds[k - 1]
    k = 0
    while k < len(kinds):  # signs between two of a kind are of that kind, others go with the line
        end = k
        while end < len(kinds) and not kinds[end]:
            end += 1
        if end > k:
            sides = {("R" if s == "N" else s) for s in (kinds[k - 1] if k else mostly,
                                                        kinds[end] if end < len(kinds) else mostly)}
            kinds[k:end] = [sides.pop() if len(sides) == 1 else mostly] * (end - k)
        k = max(end, k + 1)
    if mostly == "R":  # "Acme Ltd 12": figures go with Latin words beside them
        for k in range(1, len(kinds)):
            if kinds[k] == "N" and kinds[k - 1] == "L":
                kinds[k] = "L"
    return kinds, mostly


def reading_order(chars):
    """[(character, whether a space goes before it)] of a line with
    right-to-left text: from the order of the page to the order it is read
    in. Figures and words in Latin letters in it keep theirs."""
    kinds, mostly = directions(chars)
    spans = []  # [kind, [index]] of neighbours of a kind
    for k, kind in enumerate(kinds):
        if spans and spans[-1][0] == kind:
            spans[-1][1].append(k)
        else:
            spans.append([kind, [k]])
    order, turned = [], []
    for kind, span in spans:
        if kind == "L" and mostly == "L":
            order += [*reversed(turned), span]
            turned = []
        else:
            turned.append(span[::-1] if kind == "R" else span)
    order += reversed(turned)
    out, before = [], None
    for span in order:
        # The space of a character is the one to its left on the page.
        space = before is not None and chars[max(min(span), min(before))].space
        for n, k in enumerate(span):
            if n:
                space = chars[max(k, span[n - 1])].space
            out.append((chars[k], space))
        before = span
    return out


class Line:
    """Characters on one baseline. x0/x1 and base are along and across the
    line's direction (for upright text: x and the baseline's y). ``chars``
    are in the order of the page, left to right; ``rtl``: some are read
    from the right."""

    rtl = False

    def __init__(self, char):
        self.chars = [char]
        self.angle = char.angle
        self.x0, self.x1, self.base, self.size = char.x0, char.x1, char.base, char.size

    def accepts(self, char):
        size = max(self.size, char.size)
        # A character may overlap the one before (ligatures, kerning); a
        # wide gap starts another piece (the next column, a value after its
        # label), placed on its own.
        if char.angle != self.angle or char.x0 < self.x0 - 0.4 * size:
            return False
        if char.x0 < self.x1 - 0.5 * size and self._covers(char):
            return False  # set over the line's own text: another run (a page number on a footer)
        if abs(char.base - self.base) <= 0.45 * size:
            # Much smaller type on a baseline of its own (a date beside a
            # masthead's title) is no nearer than its own size makes it.
            apart = (abs(char.base - self.base) > 0.1 * size
                     and min(self.size, char.size) < 0.6 * size and not self._shifted(char))
            return char.x0 - self.x1 <= GAP * (min(self.size, char.size) if apart else size)
        return self._shifted(char) == 1 or self._marked(char)

    def _covers(self, char):
        """Whether ``char`` lies over a character of the line other than its
        last (over which an accent or a kerned letter may go): text set on
        top of the line, not after it."""
        if unicodedata.category(char.text[:1] or " ") in ("Mn", "Sk", "Lm"):
            return False
        width = max(char.x1 - char.x0, 0.05)
        # One glyph read as several letters ("ffi" → f, f, i) puts them all
        # in the same box: the letters sharing the last one's box are its own.
        last = self.chars[-1]
        same = [c for c in self.chars if abs(c.x0 - last.x0) < 0.05 and abs(c.x1 - last.x1) < 0.05]
        if abs(char.x0 - last.x0) < 0.05 and abs(char.x1 - last.x1) < 0.05:
            return False
        for c in self.chars[:-1]:
            if any(c is o for o in same):
                continue
            if (abs(c.base - char.base) <= 0.45 * max(c.size, char.size)
                    and min(c.x1, char.x1) - max(c.x0, char.x0) > 0.3 * min(width, max(c.x1 - c.x0, 0.05))):
                return True
        return False

    def _shifted(self, char):
        """1 when ``char`` is a small raised character right after the
        line's own type (a footnote mark, an exponent), -1 when a small
        lowered one (the 2 of CO2), else 0. Small means clearly smaller than
        the type it follows, and that type more than one letter (after a
        drop capital comes the text, not a mark)."""
        last = self.chars[-1]
        gap = char.x0 - self.x1
        if last.raised and abs(char.size - last.size) + abs(char.base - last.base) < 0.1 * last.size:
            return last.raised if gap <= 0.3 * self.size else 0  # the mark's next figure
        if last.raised or char.size > 0.86 * last.size or not -0.1 * last.size <= gap <= 0.3 * last.size:
            return 0
        if len(self.chars) < 2 or abs(self.chars[-2].size - last.size) > 0.05 * last.size:
            return 0
        rise = last.base - char.base
        if 0.2 * last.size <= rise <= 0.75 * last.size and rise < 1.3 * char.size:
            return 1
        if -0.45 * last.size <= rise <= -0.08 * last.size:
            return -1
        return 0

    def _marked(self, char):
        """Whether the line so far is a raised mark that ``char``, in
        larger type and lower, follows closely: a footnote's number before
        its text."""
        if len(self.chars) > 3 or any(c.size > 0.86 * char.size for c in self.chars):
            return False
        rise, gap = char.base - self.base, char.x0 - self.x1
        return (0.2 * char.size <= rise <= 0.75 * char.size and rise < 1.3 * self.size
                and -0.1 * char.size <= gap <= 0.3 * char.size)

    def _apart(self, char):
        """Whether a space goes before ``char``, where pdfium only started a
        new line: it does so at the "st" of 1st, which touches the 1. A small
        number set against the text it is for reads better with one."""
        return abs(char.x0 - self.x1) > 0.05 * self.size or char.size > 1.16 * self.chars[-1].size

    def add(self, char):
        shift = self._shifted(char)
        if shift:
            char.raised = shift
            if char.x0 - self.x1 <= 0.12 * self.size:
                char.space = False  # set against its word, however pdfium read the gap
        elif self._marked(char):
            for c in self.chars:
                c.raised = 1
        elif self.chars[-1].raised and char.x0 - self.x1 <= 0.12 * char.size:
            char.space = False  # right after the mark: no space, as before it
        if not shift and not char.space and char.x0 - self.x1 > 0.25 * max(char.size, self.size):
            char.space = True
        elif char.space is BREAK:
            char.space = self._apart(char)
        self.chars.append(char)
        self.x0, self.x1 = min(self.x0, char.x0), max(self.x1, char.x1)
        if char.size > self.size * 1.05:  # the line's own baseline is its largest text's
            self.size, self.base = char.size, char.base

    def merge(self, other):
        first = other.chars[0]
        if other.x0 - self.x1 > 0.1 * self.size:
            first.space = True
        elif first.space is BREAK:
            first.space = self._apart(first)
        self.chars += other.chars
        self.x1 = max(self.x1, other.x1)
        if other.size > self.size * 1.05:
            self.size, self.base = other.size, other.base

    def first_word_width(self):
        end = self.chars[0].x1
        for c in self.chars[1:]:
            if c.space:
                break
            end = max(end, c.x1)
        return end - self.chars[0].x0

    def read(self, start=0, end=None):
        """[(character, whether a space goes before it)] in the order they are read in."""
        chars = self.chars[start:end]
        if self.rtl:
            return reading_order(chars)
        return [(c, c.space and i > 0) for i, c in enumerate(chars)]

    @property
    def text(self):
        if self.rtl:
            return "".join((" " if space else "") + c.text for c, space in self.read())
        return "".join((" " if c.space and i else "") + c.text for i, c in enumerate(self.chars))

    def runs(self, start=0, end=None):
        """[(text, a Char with the run's look)]: the line (or its characters
        ``start`` to ``end``) in runs of the same look."""
        out = []
        for c, space in self.read(start, end):
            text = (" " if space else "") + c.text
            if out and out[-1][1].style() == c.style():
                out[-1][0] += text
            elif out and text.startswith(" "):
                out[-1][0] += " "  # the space between two looks goes with the first
                out.append([text[1:], c])
            else:
                out.append([text, c])
        return [(t, c) for t, c in out if t]

    def pieces(self, gap=0.8):
        """(start, end) of the parts of the line between white space wider
        than ``gap`` font sizes (more than a space between words)."""
        out, start = [], 0
        for k in range(1, len(self.chars)):
            c = self.chars[k]
            if c.space and c.x0 - self.chars[k - 1].x1 > gap * self.main_size:
                out.append((start, k))
                start = k
        return out + [(start, len(self.chars))]

    def marker(self):
        """When the line starts with a list marker (a bullet, "1.", "a)")
        set apart from its text: (index of the text's first character, its
        x). Otherwise None."""
        if self.rtl or not LIST_ITEM.match(self.text):
            return None
        for k in range(1, len(self.chars)):
            c = self.chars[k]
            if c.space:
                return (k, c.x0) if c.x0 - self.chars[k - 1].x1 > 0.5 * self.main_size else None
        return None

    @property
    def main_size(self):
        """The size of most of the line's characters."""
        counts = {}
        for c in self.chars:
            counts[round(c.size, 1)] = counts.get(round(c.size, 1), 0) + 1
        return max(counts, key=counts.get)

    @property
    def family(self):
        counts = {}
        for c in self.chars:
            counts[c.family] = counts.get(c.family, 0) + 1
        return max(counts, key=counts.get)

    @property
    def top(self):
        return self.base - metrics(self.family)[0] * self.size

    @property
    def bottom(self):
        return self.base + metrics(self.family)[1] * self.size

    @property
    def hidden(self):
        return all(c.hidden for c in self.chars)


class Block:
    """Lines that belong together, one under the other, evenly spaced.
    ``paragraphs`` are lists of lines; ``align`` is "l", "r", "ctr" or
    "just"; ``spacing`` the distance between baselines."""

    def __init__(self, line):
        self.lines = [line]
        self.angle, self.size = line.angle, line.size
        self.x0, self.x1 = line.x0, line.x1
        self.spacing = None
        self.paragraphs, self.align = [[line]], "l"

    def fits(self, line):
        last = self.lines[-1]
        size = max(line.size, self.size)
        gap = line.base - last.base
        if line.angle != self.angle or not 0.6 * size <= gap <= 1.6 * size:
            return None
        if abs(line.size - self.size) > 0.15 * self.size:
            return None
        if min(line.x1, self.x1) - max(line.x0, self.x0) <= 0:
            return None
        if self.spacing and not 0.8 * self.spacing <= gap <= 1.25 * self.spacing:
            return None
        if line.top < last.bottom - 0.6 * size:
            return None
        return gap

    def add(self, line):
        gap = line.base - self.lines[-1].base
        self.spacing = self.spacing or gap
        self.lines.append(line)
        self.x0, self.x1 = min(self.x0, line.x0), max(self.x1, line.x1)

    def finish(self):
        """Split into paragraphs and find the alignment."""
        lines, size = self.lines, self.size
        if len(lines) > 1:
            gaps = [b.base - a.base for a, b in zip(lines, lines[1:])]
            self.spacing = statistics.median(gaps)
        tol = max(1.5, 0.3 * size)
        spread = lambda values: max(values) - min(values) if values else 0  # noqa: E731
        lefts, rights = [ln.x0 for ln in lines], [ln.x1 for ln in lines]
        centres = [(ln.x0 + ln.x1) / 2 for ln in lines]
        centred = len(lines) > 1 and spread(centres) <= tol < min(spread(lefts), spread(rights))
        width = max(ln.x1 - ln.x0 for ln in lines)
        # Centred lines mostly shorter than the widest by a word or more are
        # lines of their own (a programme, an address), each of them.
        short = [ln.x1 - ln.x0 + 0.3 * size + nxt.first_word_width() <= width + 0.1 * size
                 for ln, nxt in zip(lines, lines[1:])]
        apart = centred and sum(short) * 2 >= len(short)
        paragraphs, cur = [], [lines[0]]
        for prev, line in zip(lines, lines[1:]):
            # A line ends its paragraph when the next line's first word would
            # have fit at its end, the next line is a list item or indented
            # (a new paragraph's first line), or the size changes.
            fits = prev.x1 + 0.3 * size + line.first_word_width() <= self.x1 + 0.1 * size
            listed = bool(LIST_ITEM.match(line.text))
            indented = (line.x0 - prev.x0 > 0.8 * size and prev.x0 - self.x0 < 0.5 * size
                        and not LIST_ITEM.match(cur[0].text))
            resized = abs(line.main_size - prev.main_size) > 0.05 * prev.main_size
            if centred:
                # Centred lines: the next line's first word would have fit
                # when the line is that much shorter than the widest; a
                # sentence that goes on (a small letter, a quotation still
                # open) is one paragraph wherever its lines end.
                text = " ".join(ln.text for ln in cur)
                fits = ((apart or prev.x1 - prev.x0 + 0.3 * size + line.first_word_width() <= width + 0.1 * size)
                        and not (line.text[:1].islower() or text.count("“") > text.count("”")))
                indented = False
            if fits or listed or indented or resized:
                paragraphs.append(cur)
                cur = []
            cur.append(line)
        paragraphs.append(cur)
        self.paragraphs = paragraphs
        inner = [ln.x1 for p in paragraphs for ln in p[:-1]]
        if len(lines) == 1:
            self.align = "l"
        elif spread(lefts) <= tol:
            self.align = "just" if len(inner) >= 2 and spread(inner + [self.x1]) <= tol else "l"
        elif spread(rights) <= tol:
            self.align = "r"
        elif spread(centres) <= tol:
            self.align = "ctr"
        else:
            self.align = "just" if len(inner) >= 2 and spread(inner + [self.x1]) <= tol else "l"
        return self

    @property
    def top(self):
        return self.lines[0].top

    @property
    def bottom(self):
        return self.lines[-1].bottom


def _merge_pieces(lines, rules=None):
    """Join pieces of one line that the PDF drew separately (or out of order)."""
    lines.sort(key=lambda ln: (ln.angle, ln.base, ln.x0))
    out = []
    for line in lines:
        for prev in reversed(out[-8:]):
            size = max(prev.size, line.size)
            if (prev.angle == line.angle and abs(prev.base - line.base) <= 0.2 * size
                    and -0.3 * size <= line.x0 - prev.x1 <= 0.6 * size
                    and not _ruled_between(rules, prev, line.chars[0])):
                prev.merge(line)
                break
        else:
            out.append(line)
    return out


def _rejoin_spread(lines):
    """Justified lines of a few long words, whose spaces are as wide as the
    gap between two columns: joined again where a line close by fills the
    same width and all their spaces are alike."""
    def near(a, b, least):
        return abs(a - b) <= least

    def filled(line):  # a line of running text
        return len(line.chars) >= 12 and line.x1 - line.x0 >= 8 * line.size

    rows = []
    for line in lines:
        row = next((r for r in reversed(rows[-3:]) if r[0].angle == line.angle
                    and near(r[0].base, line.base, 0.1 * line.size)), None)
        if row is None:
            rows.append([line])
        else:
            row.append(line)
    gone = set()
    for n, row in enumerate(rows):
        if len(row) < 2:
            continue
        row.sort(key=lambda ln: ln.x0)
        size, base, angle = row[0].size, row[0].base, row[0].angle
        around = [other for step in (-1, 1) for r in rows[n + step:n + 7 * step:step] if r is not row
                  for other in r if other.angle == angle and filled(other) and 0.5 * size < abs(other.base - base) <= 2 * size]
        for k, first in enumerate(row):
            if id(first) in gone:
                continue
            beside = [o for o in around if near(o.size, first.size, 0.05 * first.size) and near(o.x0, first.x0, 0.2 * first.size)]
            for o in beside:
                pieces = [p for p in row[k:] if p.x1 <= o.x1 + 0.2 * first.size]
                if len(pieces) < 2 or not near(pieces[-1].x1, o.x1, 0.2 * first.size) or any(
                        not near(p.size, first.size, 0.05 * first.size) for p in pieces):
                    continue
                chars = [c for p in pieces for c in p.chars]
                starts = {id(p.chars[0]) for p in pieces}
                gaps = [b.x0 - a.x1 for a, b in zip(chars, chars[1:]) if b.space is True or id(b) in starts]
                if min(gaps) < 0.5 * first.size or max(gaps) > (12 if len(gaps) > 1 else 7) * first.size or max(gaps) - min(gaps) > 0.3 * max(gaps):
                    continue
                # With two words there's only one gap: then the lines on both sides have to fit.
                if len(gaps) == 1 and (len({b.base > base for b in beside}) < 2
                                       or any(not c.text.isalpha() for c in chars[:1])):
                    continue
                for piece in pieces[1:]:
                    first.merge(piece)
                    gone.add(id(piece))
                break
    return [line for line in lines if id(line) not in gone] if gone else lines


def _with_marks(lines, rules=None):
    """A bullet or a number ("1.", "2.3") that stands by itself, joined with the
    text of its list's point to its right. Word's bullet of the second
    level, an "o" in Courier, becomes the bullet it stands for."""
    out, taken = [], set()
    for n, line in enumerate(lines):  # (sorted: what is on the same baseline is near)
        if id(line) in taken:
            continue
        out.append(line)
        if len(line.chars) > 8 or not LONE_MARK.fullmatch(line.text):
            continue
        beside = [o for o in lines[max(n - 12, 0):n + 13] if o is not line and o.angle == line.angle and o.x0 >= line.x1
                  and abs(o.base - line.base) <= 0.25 * max(o.size, line.size)]
        after = min(beside, key=lambda o: o.x0, default=None)
        if (after is None or id(after) in taken or after.x0 - line.x1 > 4 * after.size or LONE_MARK.fullmatch(after.text)
                or not any(c.text.isalpha() for c in after.chars) or _ruled_between(rules, line, after.chars[0])):
            continue
        if any(o is after for o in out):
            out = [o for o in out if o is not after]
        taken.add(id(after))
        line.merge(after)
    for line in out:
        first = line.chars[0]
        if first.text == "o" and len(line.chars) > 1 and line.chars[1].space and line.chars[1].font != first.font \
                and b"courier" in (first.font if isinstance(first.font, bytes) else str(first.font).encode()).lower():
            first.text = "◦"
    return out


def _missed_spaces(line):
    """Spaces pdfium took for part of a word (in narrow type, or closed-up
    lines): gaps as wide as the line's other spaces, when its letters have none."""
    gaps = [b.x0 - a.x1 for a, b in zip(line.chars, line.chars[1:])]
    spaces = sorted(g for g, c in zip(gaps, line.chars[1:]) if c.space)
    if len(spaces) < 3 or len(spaces) == len(gaps):
        return
    usual = spaces[len(spaces) // 2]
    if usual < 0.08 * line.size:
        return
    others = sorted(g for g, c in zip(gaps, line.chars[1:]) if not c.space)
    if others[-1] < 0.7 * usual or others[int(0.8 * len(others))] > 0.3 * usual:
        return
    for g, c in zip(gaps, line.chars[1:]):
        if g >= 0.7 * usual and not c.raised:
            c.space = True


def _ruled_between(rules, line, char):
    """Whether a drawn upright line (a table's border) separates ``char``
    from the end of ``line`` (upright text only)."""
    if not rules or line.angle != 0:
        return False
    xs = rules[0]
    lo, hi = sorted((line.x1, char.x0))
    for k in range(bisect.bisect_left(xs, lo - 0.5), bisect.bisect_right(xs, hi + 0.5)):
        _, y0, y1 = rules[1][k]
        if y0 - 1 <= char.base <= y1 + 1:
            return True
    return False


def lines_of(chars, rules=()):
    """Characters (in the order the PDF draws them) → lines. ``rules``:
    upright lines drawn on the page, [(x, top, bottom)]: text on both sides
    of one is in two cells of a table, not one line."""
    rules = sorted(rules)
    rules = ([r[0] for r in rules], rules) if rules else None
    lines, cur = [], None
    for char in chars:
        if cur is not None and cur.accepts(char) and not _ruled_between(rules, cur, char):
            cur.add(char)
        else:
            cur = Line(char)
            lines.append(cur)
    lines = _with_marks(_rejoin_spread(_merge_pieces(lines, rules)), rules)
    for line in lines:
        _missed_spaces(line)
        if any(right_to_left(c.text) for c in line.chars):
            line.rtl = True
    return lines


def blocks_of(lines):
    """Lines → blocks, finished (paragraphs and alignment found)."""
    blocks = []
    for line in sorted(lines, key=lambda ln: (ln.angle, ln.base, ln.x0)):
        best, best_gap = None, None
        for block in blocks[-40:]:
            gap = block.fits(line)
            if gap is not None and (best_gap is None or gap < best_gap):
                best, best_gap = block, gap
        if best is None:
            best = Block(line)
            # Lines taken for a block that were paragraphs of one line each
            # (set further apart than the lines of one paragraph): the last
            # starts a block with the line that follows it closely.
            for block in blocks[-40:]:
                gap = line.base - block.lines[-1].base
                if (len(block.lines) >= 2 and gap < 0.8 * block.spacing
                        and block.lines[-1].base - block.lines[-2].base > 1.15 * gap):
                    start = Block(block.lines[-1])
                    if start.fits(line) is not None:
                        block.lines.pop()
                        block.x0 = min(ln.x0 for ln in block.lines)
                        block.x1 = max(ln.x1 for ln in block.lines)
                        if len(block.lines) == 1:
                            block.spacing = None
                        start.add(line)
                        best = start
                        break
            blocks.append(best)
        else:
            best.add(line)
    return [b.finish() for b in blocks]


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------

def direction(angle):
    """Unit vectors along and across text at ``angle``: (u, n)."""
    a = math.radians(angle)
    u = (math.cos(a), math.sin(a))
    return u, (-u[1], u[0])


def to_page(angle, x, y):
    """A point in a line's own coordinates (along, across) → page coordinates."""
    u, n = direction(angle)
    return x * u[0] + y * n[0], x * u[1] + y * n[1]


def box_on_page(angle, x0, top, x1, bottom):
    """The upright box around a line-coordinates box, on the page."""
    points = [to_page(angle, x, y) for x in (x0, x1) for y in (top, bottom)]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _shown_box(page):
    """The part of the pdfium ``page`` that shows: its crop box within its
    media box, or the media box when the two don't overlap (as pdf.js and
    Acrobat show such a page)."""
    x0, y0, x1, y1 = page.get_bbox()
    if x1 - x0 < 1 or y1 - y0 < 1:
        x0, y0, x1, y1 = page.get_mediabox()
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
    return x0, y0, x1, y1


class Geometry:
    """PDF user space → the page as shown (crop box and rotation applied)."""

    def __init__(self, bbox, rotation):
        self.x0, self.y0, self.x1, self.y1 = bbox
        # A multiple of 90 (anything else shows as 0, see core.quarter_turn)
        rotation = int(rotation or 0) % 360 if isinstance(rotation, (int, float)) else 0
        self.rotation = rotation if rotation % 90 == 0 else 0
        w, h = self.x1 - self.x0, self.y1 - self.y0
        self.width, self.height = (h, w) if self.rotation in (90, 270) else (w, h)

    def point(self, x, y):
        u, v = x - self.x0, self.y1 - y
        w, h = self.x1 - self.x0, self.y1 - self.y0
        r = self.rotation
        return ((u, v) if r == 0 else (h - v, u) if r == 90 else
                (w - u, h - v) if r == 180 else (v, w - u))

    def vector(self, dx, dy):
        du, dv = dx, -dy
        r = self.rotation
        return ((du, dv) if r == 0 else (-dv, du) if r == 90 else
                (-du, -dv) if r == 180 else (dv, -du))

    def box(self, x0, y0, x1, y1):
        ax, ay = self.point(x0, y0)
        bx, by = self.point(x1, y1)  # (turned by quarters: two opposite corners tell)
        return (ax if ax <= bx else bx), (ay if ay <= by else by), (bx if ax <= bx else ax), (by if ay <= by else ay)

    def back(self, box):
        """A box on the page as shown in PDF user space: (x0, y0, x1, y1)."""
        w, h, r = self.x1 - self.x0, self.y1 - self.y0, self.rotation
        points = []
        for a, b in ((box[0], box[1]), (box[2], box[3])):
            u, v = ((a, b) if r == 0 else (b, h - a) if r == 90 else (w - a, h - b) if r == 180 else (w - b, a))
            points.append((u + self.x0, self.y1 - v))
        (ax, ay), (bx, by) = points
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


# --------------------------------------------------------------------------
# Reading pages
# --------------------------------------------------------------------------

TEXT_SHOWING = {"Tj", "TJ", "'", '"'}


class Page:
    """One page, read: ``number`` (1-based), ``width``/``height`` as shown,
    ``chars``, ``lines``, ``blocks``, ``links`` ([{"box", "uri" or "page"}]),
    ``images`` (boxes of the pictures on it), ``geometry``, ``edges`` (see
    _drawn; empty unless asked for)."""

    def __init__(self, number, geometry, chars, links, images, rules=(), shapes=(), dropped=(), edges=()):
        self.number, self.geometry = number, geometry
        # (text, origin in the PDF's coordinates, size) of what was left out: a
        # second copy of text, or text that is not on the page as shown.
        self.dropped = list(dropped)
        self.edges = edges
        self.width, self.height = geometry.width, geometry.height
        self.images = images
        self.shapes = list(shapes)  # boxes of what is drawn with lines and fills
        self.chars, self.links = chars, links
        self.lines = lines_of(chars, rules)
        self.blocks = blocks_of(self.lines)


class Plain:
    """A page's characters and the lines drawn on it, without what takes
    longer to find out (lines and blocks of text, which letters show): all
    that tables.Read needs. From a pdfium page and its text page."""

    def __init__(self, page, textpage):
        self.geometry = Geometry(_shown_box(page), page.get_rotation())
        self.width, self.height = self.geometry.width, self.geometry.height
        self.chars = _chars(textpage, self.geometry)
        _images, _rules, self.shapes, self.edges, spaces = _drawn(page, self.geometry, edges=True)
        _put_spaces(self.chars, spaces)
        self.chars, _dropped = _dedupe(self.chars)


def _strip_text(pdf, page):
    """Take the text-showing operators out of a page and the forms it
    draws. Text that clips (render modes 4-7) is kept."""
    import pikepdf

    done = set()

    def strip(holder, is_page):
        ops = pikepdf.parse_content_stream(holder)
        out, mode, stack = [], 0, []
        for item in ops:
            if isinstance(item, pikepdf.ContentStreamInlineImage):
                out.append(item)
                continue
            operands, op = item.operands, str(item.operator)
            if op == "q":
                stack.append(mode)
            elif op == "Q":
                mode = stack.pop() if stack else 0
            elif op == "Tr" and operands:
                try:
                    mode = int(operands[0])
                except (TypeError, ValueError):
                    pass
            elif op in TEXT_SHOWING and mode < 4:
                if op == "'":
                    out.append(([], pikepdf.Operator("T*")))
                elif op == '"' and len(operands) == 3:
                    out += [([operands[0]], pikepdf.Operator("Tw")),
                            ([operands[1]], pikepdf.Operator("Tc")), ([], pikepdf.Operator("T*"))]
                continue
            out.append(item)
        data = pikepdf.unparse_content_stream(out)
        if is_page:
            holder.obj.Contents = pdf.make_stream(data)
        else:
            holder.write(data)
        resources = (holder.obj if is_page else holder).get("/Resources")
        xobjects = resources.get("/XObject") if resources is not None else None
        if xobjects is None:
            return
        for _, xobj in xobjects.items():
            key = xobj.objgen
            if (isinstance(xobj, pikepdf.Stream) and xobj.get("/Subtype") == "/Form"
                    and key not in done):
                done.add(key)
                strip(xobj, False)

    strip(page, True)


CHUNK = 16  # pages whose text is taken out at a time


def about(path, password=None, pages=None):
    """(the 0-based pages chosen, title, language) of a PDF."""
    with Document(path, password, pages) as doc:
        return doc.indices, doc.title, doc.lang


def _settings(source, pdf):
    """Give ``pdf`` what ``source`` says about how its pages are drawn: which
    layers show, and how fields without a picture of their own look."""
    import pikepdf

    def copy(value):
        return pdf.copy_foreign(value if value.is_indirect else source.make_indirect(value))

    try:
        layers = source.Root.get("/OCProperties")
        if isinstance(layers, pikepdf.Dictionary):
            pdf.Root.OCProperties = copy(layers)
        form = source.Root.get("/AcroForm")
        if isinstance(form, pikepdf.Dictionary):
            pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array())
            for key in ("/NeedAppearances", "/DA"):
                if key in form:
                    pdf.Root.AcroForm[key] = pikepdf.String(bytes(form[key])) if key == "/DA" else bool(form[key])
            if isinstance(form.get("/DR"), pikepdf.Dictionary):
                pdf.Root.AcroForm.DR = copy(form.DR)
    except Exception as _exc:  # a damaged part of the file: the pages are drawn without it
        logging.getLogger("zpdf").debug("layout._settings: %s", _exc)


class Document:
    """A PDF opened for reading its pages; use as a context manager (it holds
    pypdfium2's lock). ``indices``: the 0-based pages chosen. ``edges``: also
    read the lines tables are ruled with."""

    def __init__(self, path, password=None, pages=None, without_text=True, edges=False, checked=False):
        self.path, self.password, self.without_text = Path(path), password, without_text
        self.edges = edges
        if not checked:
            core.open_pdf(path, password)  # the usual messages for damaged files and passwords
        self.pages = pages

    def __enter__(self):
        import pikepdf
        import pypdfium2 as pdfium

        core.PDFIUM_LOCK.acquire()
        self.doc = self.bare = self.source = None
        try:
            try:
                self.doc = pdfium.PdfDocument(str(self.path), password=self.password)
            except pdfium.PdfiumError as exc:
                raise core.PdfManagerError(f"{self.path} can't be read ({exc})") from None
            total = len(self.doc)
            self.indices = (self.pages if isinstance(self.pages, list) else
                            list(dict.fromkeys(parse_page_ranges(self.pages, total) if self.pages else range(total))))
            self.at = {index: k for k, index in enumerate(self.indices)}
            meta = self.doc.get_metadata_dict(skip_empty=True)
            self.title = " ".join((meta.get("Title") or "").split())
            self.lang = ""
            self.chunk, self.stripped, self.damaged = set(), {}, set()  # {index: where it is in ``bare``}, those that can't be
            try:
                self.source = pikepdf.open(self.path, password=self.password or "")
                lang = self.source.Root.get("/Lang")
                self.lang = str(lang).strip() if lang is not None else ""
            except pikepdf.PdfError:
                self._drop_source()
            return self
        except BaseException:
            self._close()
            raise

    def near(self, indices):
        """These pages come next: their text is taken out together."""
        self.chunk = set(indices)

    def _drop_source(self):
        if self.source is not None:
            self.source.close()
        self.source = None

    def _close(self):
        try:
            for doc in (self.bare, self.doc):
                if doc is not None:
                    doc.close()
            self._drop_source()
        finally:
            core.PDFIUM_LOCK.release()

    def __exit__(self, *exc):
        self._close()

    def without(self, indices):
        """Take the text out of a copy of the pages ``indices``, to draw them
        without it (see render): it replaces the copy there was."""
        import pikepdf
        import pypdfium2 as pdfium

        if self.bare is not None:
            self.bare.close()
        self.bare, self.stripped = None, {}
        try:
            with pikepdf.new() as pdf:
                kept = {}
                for index in indices:
                    try:
                        pdf.pages.append(self.source.pages[index])
                    except Exception as _exc:  # a damaged page: drawn as it is
                        logging.getLogger("zpdf").debug("layout.Document.without: %s", _exc)
                        continue
                    kept[index] = len(pdf.pages) - 1
                    try:
                        _strip_text(pdf, pdf.pages[-1])
                    except Exception as _exc:
                        logging.getLogger("zpdf").debug("layout.Document.without: %s", _exc)
                        del kept[index]
                _settings(self.source, pdf)
                buf = io.BytesIO()
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")  # (of form fields without a form: only drawn)
                    pdf.save(buf)
            self.bare = pdfium.PdfDocument(buf.getvalue())
            self.stripped = kept
        except (pikepdf.PdfError, pdfium.PdfiumError) as _exc:
            logging.getLogger("zpdf").debug("layout.Document.without: %s", _exc)
            self._drop_source()  # drawn as they are, all of them

    def page(self, index):
        """Read page ``index`` (0-based)."""
        page = self.doc[index]
        try:
            geometry = Geometry(_shown_box(page), page.get_rotation())
            textpage = page.get_textpage()
            try:
                chars = _chars(textpage, geometry)
                links = _links(self.doc, page, geometry, len(self.doc))
            finally:
                textpage.close()
            images, rules, shapes, edges, spaces = _drawn(page, geometry, self.edges)
        finally:
            page.close()
        _put_spaces(chars, spaces)
        chars, dropped = self._seen(index, geometry, chars)
        if links:
            middles = [((c.box[0] + c.box[2]) / 2, (c.box[1] + c.box[3]) / 2, c) for c in chars]
            for link_index, link in enumerate(links):
                x0, y0, x1, y1 = link["box"]
                x0, y0, x1, y1 = x0 - 1, y0 - 1, x1 + 1, y1 + 1
                for cx, cy, c in middles:
                    if y0 <= cy <= y1 and x0 <= cx <= x1:
                        c.link = link_index
        return Page(index + 1, geometry, chars, links, images, rules, shapes, dropped, edges)

    def _seen(self, index, geometry, chars):
        """(the characters a reader sees once each, marked when they don't show,
        [(text, origin, size)] of the others): a character drawn twice at (nearly) the same place once;
        text wholly off the page left out; and text that doesn't show
        (invisible, white on white, under a picture, cut off by a clipping
        path or in a hidden layer) left out when it is a second copy of
        text that does show. The page drawn with and without its text tells
        what shows."""
        drawn = chars
        chars, dropped = _dedupe(chars)
        if not chars:
            return chars, dropped
        shown = None
        if self.has_background(index):
            try:
                shown = _shown(chars, self.render(index, SEEN_DPI), self.render(index, SEEN_DPI, True),
                               self.scale(index, SEEN_DPI))
            except Exception:  # pdfium couldn't draw the page: go by the text's own marks
                shown = None
        if shown is None:
            shown = [not c.hidden for c in chars]
        gone = _unseen(chars, shown, geometry.width, geometry.height)
        dropped += [(c.text, c.origin, c.size) for k, c in enumerate(chars) if k in gone]
        kept = [c for k, c in enumerate(chars) if k not in gone]
        rest = _rest_of_copies(drawn, kept)
        if rest:
            dropped += [(c.text, c.origin, c.size) for c in drawn if id(c) in rest]
            kept = [c for c in kept if id(c) not in rest]
        for c, shows in zip(chars, shown):
            c.unseen = not shows
        return kept, dropped

    def size(self, index):
        """(width, height) of page ``index`` as shown."""
        page = self.doc[index]
        try:
            geometry = Geometry(_shown_box(page), page.get_rotation())
        finally:
            page.close()
        return geometry.width, geometry.height

    def has_background(self, index):
        """Whether the page can be drawn without its text."""
        if index not in self.stripped and self.without_text and self.source is not None:
            k = self.at.get(index)
            if k is not None and index not in self.damaged:
                near = [i for i in self.indices[k:k + CHUNK]
                        if i not in self.damaged and (index not in self.chunk or i in self.chunk)]
                self.without(near)
                self.damaged.update(i for i in near if i not in self.stripped)
        return index in self.stripped

    def scale(self, index, dpi):
        """Pixels per point a page is drawn with at ``dpi``: fewer for a page
        so large it would need more than core.MAX_RENDER_PIXELS."""
        page = self.doc[index]
        try:
            return core.render_scale(page, dpi / 72)
        finally:
            page.close()

    def render(self, index, dpi, without_text=False):
        """The page as a PIL image (RGB), with or without its text, drawn at
        ``dpi`` (or as self.scale says, for a very large page)."""
        scale = self.scale(index, dpi)
        page = self.bare[self.stripped[index]] if without_text and self.has_background(index) else self.doc[index]
        try:
            core.show_whole_page(page)
            return page.render(scale=scale, may_draw_forms=True).to_pil().convert("RGB")
        finally:
            page.close()


class _Type:
    """What is the same for all characters of one text object of the page
    (its font, size, direction and colour): asked for once."""

    def __init__(self, textpage, i, obj, geometry, fonts):
        import pypdfium2.raw as raw

        self.mode = raw.FPDFTextObj_GetTextRenderMode(obj)
        self.skip = True
        if self.mode >= 4:
            return  # clipping text: part of the drawing
        matrix, number = raw.FS_MATRIX(), ctypes.c_float()
        raw.FPDFText_GetMatrix(textpage, i, ctypes.byref(matrix))
        a, b, c, d = matrix.a, matrix.b, matrix.c, matrix.d
        scale = math.sqrt(abs(a * d - b * c)) or 1.0
        size_set = raw.FPDFText_GetFontSize(textpage, i)
        self.size = size_set * scale
        if self.size <= 0.5:
            return
        self.skip = False
        dx, dy = geometry.vector(a, b)
        angle = round(math.degrees(math.atan2(dy, dx))) % 360
        for snap in (0, 90, 180, 270, 360):
            if abs(angle - snap) <= 2:
                angle = snap % 360
        self.angle, self.along = angle, direction(angle)
        name, flags = ctypes.create_string_buffer(256), ctypes.c_int()
        raw.FPDFText_GetFontInfo(textpage, i, name, 256, ctypes.byref(flags))
        weight = raw.FPDFText_GetFontWeight(textpage, i)
        self.held = raw.FPDFTextObj_GetFont(obj)
        self.at = ctypes.addressof(self.held.contents) if self.held else None
        self.lent = bool(self.held) and raw.FPDFFont_GetIsEmbedded(self.held) == 0  # another font drawn instead
        key = (name.value, flags.value, weight)
        if key not in fonts:
            called = name.value.decode("latin-1", "replace")
            real = _real_name(self.held) if _MEANINGLESS.match(_SUBSET.sub("", called)) else b""
            # (such a font's flags and weight tell as little as its name)
            fonts[key] = (*(font_look(real.decode()) if real else font_look(called, flags.value, weight)),
                          real or key[0])
        self.family, self.bold, self.italic, self.font = fonts[key]  # font: its own name
        if (a * c + b * d) > 0.12 * scale * scale:
            self.italic = True  # upright letters set at a slant
        rgba, stroke = ([ctypes.c_uint() for _ in range(4)] for _ in range(2))
        color = raw.FPDFText_GetStrokeColor if self.mode == 1 else raw.FPDFText_GetFillColor
        color(textpage, i, *(ctypes.byref(v) for v in rgba))
        self.outlined = False
        if self.mode == 2 and not self.bold \
                and raw.FPDFPageObj_GetStrokeWidth(obj, ctypes.byref(number)) and number.value > 0.015 * self.size:
            raw.FPDFText_GetStrokeColor(textpage, i, *(ctypes.byref(v) for v in stroke))
            self.outlined = all(abs(p.value - q.value) < 24 for p, q in zip(stroke[:3], rgba[:3]))
        alpha = min(255, rgba[3].value) / 255  # pale (a watermark): its colour on white paper
        self.color = tuple(round(255 - (255 - min(255, v.value)) * (alpha or 1)) for v in rgba[:3])
        self.hidden = self.mode in (3, 7) or rgba[3].value == 0
        self.wide = size_set * math.hypot(a, b)  # a font size, along and across the line
        self.tall = size_set * math.hypot(c, d)
        self.low = -number.value * self.tall if self.held and raw.FPDFFont_GetDescent(
            self.held, 1.0, ctypes.byref(number)) else 0.21 * self.tall


def _chars(textpage, geometry):
    import pypdfium2.raw as raw

    text = core.text_by_char(textpage)
    chars, space = [], False
    x0, x1, y0, y1, ox, oy = (ctypes.c_double() for _ in range(6))
    corners = [ctypes.byref(v) for v in (x0, x1, y0, y1)]
    origin = ctypes.byref(ox), ctypes.byref(oy)
    loose, width = raw.FS_RECTF(), ctypes.c_float()
    around = ctypes.byref(loose)
    fonts, widths = {}, {}
    last = kind = None
    for i, ch in enumerate(text):
        if ch.isspace() or ch in "\x00\x03":  # (3: glyph number 3, the space of most fonts)
            if ch in "\r\n":
                space = space or BREAK
            elif space is not True:
                space = GUESS if raw.FPDFText_IsGenerated(textpage, i) == 1 else True
            continue
        obj = raw.FPDFText_GetTextObject(textpage, i)
        if not obj:
            continue
        at = ctypes.addressof(obj.contents)
        if at != last:
            last, kind = at, _Type(textpage, i, obj, geometry, fonts)
        if kind.skip:
            continue
        # pdfium marks a hyphen at the end of a line (\x02, or \ufffe)
        ch = "-" if ch in "\x02\ufffe" else LIGATURES.get(ch, ch)
        if ch < " " or ch > "~":
            ch = _CONTROL.sub("", ch)
            if not ch:
                continue
        raw.FPDFText_GetCharBox(textpage, i, *corners)
        raw.FPDFText_GetCharOrigin(textpage, i, *origin)
        size, angle = kind.size, kind.angle
        box = geometry.box(x0.value, y0.value, x1.value, y1.value)
        px, py = geometry.point(ox.value, oy.value)
        c = Char()
        c.text, c.box, c.size, c.angle = ch, box, size, angle
        c.origin = (ox.value, oy.value)  # in the PDF's own coordinates
        # From where the glyph starts (its origin) to where the next one
        # would (its advance), not its ink: text set at the same place starts
        # at the same origin, and a line is as wide as when it was set.
        if angle:
            u, n = kind.along
            along = [qx * u[0] + qy * u[1] for qx in (box[0], box[2]) for qy in (box[1], box[3])]
            start, left, right, c.base = px * u[0] + py * u[1], min(along), max(along), px * n[0] + py * n[1]
        else:
            start, left, right, c.base = px, box[0], box[2], py
        advance = 0.0
        if raw.FPDFText_GetLooseCharBox(textpage, i, around):
            first, top, end, bottom = geometry.box(loose.left, loose.bottom, loose.right, loose.top)
            if angle:
                span = [qx * u[0] + qy * u[1] for qx in (first, end) for qy in (top, bottom)]
                first, end = min(span), max(span)
            if end - first > 0.05 and abs(first - start) < 0.5 * size:
                left, right = start, end
                advance = end - first
        if right - left < 0.05:  # an empty box (a glyph without outline)
            left, right = start, start + size * 0.3
        elif abs(start - left) < 0.5 * size:
            left = min(start, right - 0.05)
        c.x0, c.x1 = left, right
        c.family, c.bold, c.italic, c.font = kind.family, kind.bold, kind.italic, kind.font
        if kind.outlined and not "\ue000" <= ch <= "\uf8ff":
            c.bold = True  # outlined to look it
        c.advance = advance or right - left
        if chars and not space and abs(chars[-1].x0 - left) < 0.01 and chars[-1].font == c.font:
            for one in reversed(chars):  # letters of one glyph ("ffi"): each is as wide as the glyph
                if abs(one.x0 - left) >= 0.01 or one.font != c.font:
                    break
                one.x1, one.advance = c.x1, c.advance
        elif kind.held:
            # The width its font gives it: the box holds what leans out too.
            own = widths.get((kind.at, ch))
            if own is None:
                own = 0.0
                if len(ch) == 1 and not right_to_left(ch):
                    raw.FPDFFont_GetGlyphWidth(kind.held, ord(ch), 1.0, ctypes.byref(width))
                    own = width.value
                widths[(kind.at, ch)] = own
            if own * kind.wide > 0.05:
                c.advance = min(c.advance, own * kind.wide)
                if kind.lent and loose.right - x1.value < 0.02 and abs(left - start) < 0.01:
                    # The ink of a letter lent by another font sticks out: how
                    # far depends on what pdfium drew before.
                    c.x1 = left + own * kind.wide
        c.color, c.hidden, c.tall, c.low = kind.color, kind.hidden, kind.tall, kind.low
        c.link, c.space, c.raised, c.unseen = None, space, 0, False  # raised: 1 a raised mark, -1 a lowered one
        space = False
        chars.append(c)
    return as_set(chars)


SEEN_DPI = 72  # the page drawn to tell which text shows


# A Char's space (True: the file has one)
BREAK = 2  # where pdfium only started a new line
GUESS = 3  # where it saw a gap
LIGATURE = 3  # letters one glyph can stand for ("ffl"): neighbours that close are never a copy


def _dedupe(chars):
    """(the characters without a second one of the same text drawn at
    nearly the same place (bold made by drawing twice, overprinting, a copy
    laid over its original), [(text, origin, size)] of those left out). Of two,
    the one that shows is kept."""
    kept, grid, dropped = [], {}, []
    order = []  # where in the page's text each kept character came
    for index, c in enumerate(chars):
        key = (c.text, c.angle)
        gx, gy = int(c.x0 // 8), int(c.base // 8)
        tol_x = min(0.35 * max(c.x1 - c.x0, 0.3 * c.size), 0.2 * c.size, 7.5) + 0.05
        tol_y = min(0.1 * c.size, 7.5) + 0.05
        twin = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in grid.get((key, gx + dx, gy + dy), ()):
                    o = kept[k]
                    if index - order[k] <= LIGATURE:
                        # One glyph read as several letters at one place ("ff" → f, f), or letters
                        # that follow each other (the i before and in "ifi").
                        if abs(o.x0 - c.x0) < 0.05 and abs(o.x1 - c.x1) < 0.05:
                            if c.text == "\u0644" or not right_to_left(c.text):
                                continue
                        elif abs(o.x0 - c.x0) > 0.6 * min(o.x1 - o.x0, c.x1 - c.x0):
                            continue
                    if (abs(o.x0 - c.x0) <= tol_x and abs(o.base - c.base) <= tol_y
                            and abs(o.size - c.size) <= 0.1 * c.size):
                        twin = k
                        break
        if twin is None:
            grid.setdefault((key, gx, gy), []).append(len(kept))
            kept.append(c)
            order.append(index)
            continue
        o = kept[twin]
        if not (o.hidden or c.hidden) and (o.font, o.color) == (c.font, c.color) and o.size == c.size \
                and 0.008 * c.size < abs(o.x0 - c.x0) + abs(o.base - c.base) < 0.12 * c.size:
            o.bold = True  # drawn again a little beside itself, to look it
        if kept[twin].hidden and not c.hidden:
            kept[twin], c = c, kept[twin]
            c.space, kept[twin].space = kept[twin].space, c.space
        dropped.append((c.text, c.origin, c.size))
    return kept, dropped


def _rest_of_copies(drawn, kept):
    """ids of characters left from a copy whose most part was left out (a
    footer drawn twice, the copy's tail hidden under a panel or meeting the
    original, its first letters "www.p" still showing): a run of text, as
    drawn, of which 60% or more is gone loses the rest too, when that rest
    is found in the text kept elsewhere."""
    left = {id(c) for c in kept}
    rest = set()
    for run in _runs(drawn):
        if len(run) < 6:
            continue
        stays = [drawn[i] for i in run if id(drawn[i]) in left]
        if not stays or len(stays) > 0.4 * len(run):
            continue
        elsewhere = _squeeze("".join(c.text for c in kept if not any(c is s for s in stays)))
        if _squeeze("".join(c.text for c in stays)) in elsewhere:
            rest.update(id(c) for c in stays)
    return rest


def _runs(chars):
    """[[indices]] of the characters as drawn, cut where the text jumps (a
    new line, a gap, going back): the runs the page sets one after another."""
    runs, run = [], []
    for i, c in enumerate(chars):
        if run:
            p = chars[run[-1]]
            if (c.angle != p.angle or abs(c.base - p.base) > 0.3 * max(c.size, p.size)
                    or c.x0 < p.x0 - 0.3 * c.size or c.x0 - p.x1 > 1.5 * max(c.size, p.size)):
                runs.append(run)
                run = []
        run.append(i)
    if run:
        runs.append(run)
    return runs


def _shown(chars, full, bare, scale):
    """[whether each character shows]: whether the page drawn with its text
    (``full``) differs from it drawn without (``bare``) where it is."""
    import numpy as np

    full, bare = np.asarray(full, dtype=np.int16), np.asarray(bare, dtype=np.int16)
    if full.shape != bare.shape:
        raise ValueError("drawn in two sizes")
    marked = np.zeros((full.shape[0] + 1, full.shape[1] + 1), dtype=np.int32)
    marked[1:, 1:] = (np.abs(full - bare) >= 24).any(axis=2).cumsum(axis=0, dtype=np.int32).cumsum(axis=1)
    h, w = full.shape[:2]
    box = np.array([c.box for c in chars], dtype=float)
    wide, high = box[:, 2] - box[:, 0], box[:, 3] - box[:, 1]
    thin = high * scale < 2  # a dash, drawn on the next row of pixels as easily
    x0 = np.maximum(0, np.trunc(box[:, 0] * scale)).astype(int)
    y0 = np.maximum(0, np.trunc(box[:, 1] * scale) - thin).astype(int)
    x1 = np.minimum(w, np.ceil(box[:, 2] * scale)).astype(int)
    y1 = np.minimum(h, np.ceil(box[:, 3] * scale) + thin).astype(int)
    on = (x1 > x0) & (y1 > y0)
    x0, y0, x1, y1 = (np.where(on, v, 0) for v in (x0, y0, x1, y1))
    count = marked[y1, x1] - marked[y0, x1] - marked[y1, x0] + marked[y0, x0]
    # A glyph without an outline: nothing to tell by.
    return ((wide < 0.2) | (high < 0.2) | (on & (count > 0))).tolist()


def _squeeze(text):
    return re.sub(r"[\W_]+", "", text.lower())


def _unseen(chars, shown, width, height):
    """Indices of the characters to leave out: those wholly off the page, and
    runs of characters that don't show (drawn one after the other) that are
    a copy of text that does, when some text on the page shows. Text that
    doesn't show and is not a copy (the recognised text over a scan) stays."""
    gone = set()
    for k, c in enumerate(chars):
        x0, y0, x1, y1 = c.box
        if x1 <= 0 or y1 <= 0 or x0 >= width or y0 >= height:
            gone.add(k)
    visible = [c for k, c in enumerate(chars) if shown[k] and k not in gone]
    if not visible:
        return gone
    seen = _squeeze("".join(c.text for c in visible))
    k, n = 0, len(chars)
    while k < n:
        if shown[k] or k in gone:
            k += 1
            continue
        end = k
        while end < n and not shown[end] and end not in gone:
            end += 1
        pieces, piece = [], [chars[k]]
        for c in chars[k + 1:end]:  # the run in its lines
            last = piece[-1]
            if abs(c.base - last.base) > 0.5 * max(c.size, last.size) or c.x0 < last.x0 - 0.4 * c.size:
                pieces.append(piece)
                piece = []
            piece.append(c)
        pieces.append(piece)
        total = matched = 0
        for piece in pieces:
            text = _squeeze("".join(c.text for c in piece))
            total += len(text)
            if text and text in seen:
                matched += len(text)
        if total >= 4 and matched >= 0.8 * total:
            gone.update(range(k, end))
        k = end
    return gone


def _drawn(page, geometry, edges=False, smallest=24):
    """What is drawn on a page besides its letters:

      * boxes of the pictures at least ``smallest`` points wide and high, cut to the page;
      * the upright lines (table borders, the sides of boxes): [(x, top, bottom)];
      * the boxes of everything drawn with lines and fills;
      * with ``edges``, the level and upright sides of all of it, that tables can be
        ruled with: [(x0, top, x1, bottom)], as long as 1 point or more;
      * the places of spaces drawn by themselves, which pdfium doesn't count as text."""
    import pypdfium2.raw as raw

    images, rules, shapes, sides, spaces = [], [], [], [], []
    f = [ctypes.c_float() for _ in range(4)]
    bounds, matrix = [ctypes.byref(v) for v in f], raw.FS_MATRIX()

    def placed(obj, parent):
        """The matrix of an object of a form placed with ``parent``."""
        if not raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(matrix)):
            return parent
        a, b, c, d, e, g = matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f
        if parent is None:
            return a, b, c, d, e, g
        pa, pb, pc, pd, pe, pf = parent
        return (pa * a + pc * b, pb * a + pd * b, pa * c + pc * d, pb * c + pd * d,
                pa * e + pc * g + pe, pb * e + pd * g + pf)

    def box_of(obj, parent):
        if not raw.FPDFPageObj_GetBounds(obj, *bounds):
            return None
        x0, y0, x1, y1 = (v.value for v in f)
        if parent is not None:
            a, b, c, d, e, g = parent
            xs = [a * x + c * y + e for x in (x0, x1) for y in (y0, y1)]
            ys = [b * x + d * y + g for x in (x0, x1) for y in (y0, y1)]
            x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        return geometry.box(x0, y0, x1, y1)

    def walk(holder, count, get, parent, depth):
        for k in range(count):
            obj = get(holder, k)
            kind = raw.FPDFPageObj_GetType(obj) if obj else None
            if kind == raw.FPDF_PAGEOBJ_FORM:
                if depth < 8:
                    walk(obj, raw.FPDFFormObj_CountObjects(obj), raw.FPDFFormObj_GetObject,
                         placed(obj, parent), depth + 1)
                continue
            if kind == raw.FPDF_PAGEOBJ_TEXT:
                if raw.FPDFPageObj_GetBounds(obj, *bounds) and f[2].value - f[0].value < 0.0001:
                    a, b, c, d, x, y = placed(obj, parent) or (1, 0, 0, 1, 0, 0)
                    spaces.append(geometry.point(x, y))
                continue
            if kind not in (raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_PATH):
                continue
            box = box_of(obj, parent)
            if box is None:
                continue
            x0, y0, x1, y1 = box
            if kind == raw.FPDF_PAGEOBJ_IMAGE:
                x0, y0 = max(x0, 0), max(y0, 0)
                x1, y1 = min(x1, geometry.width), min(y1, geometry.height)
                if x1 - x0 >= smallest and y1 - y0 >= smallest:
                    images.append((x0, y0, x1, y1))
                continue
            shapes.append(box)
            if y1 - y0 >= 4:
                if x1 - x0 <= 3:
                    rules.append(((x0 + x1) / 2, y0, y1))
                elif raw.FPDFPath_CountSegments(obj) in (4, 5) and not any(  # a rectangle: its two sides
                        raw.FPDFPathSegment_GetType(raw.FPDFPath_GetPathSegment(obj, n)) != raw.FPDF_SEGMENT_LINETO
                        for n in (1, 2, 3)):  # (two lines drawn as one path have a second start)
                    rules.extend([(x0, y0, y1), (x1, y0, y1)])
            if edges and (x1 - x0 >= 1 or y1 - y0 >= 1):
                _sides(obj, placed(obj, parent), geometry, sides)

    walk(page, raw.FPDFPage_CountObjects(page), raw.FPDFPage_GetObject, None, 0)
    return images, rules, shapes, sides, spaces


def _put_spaces(chars, spaces):
    """Mark the characters that one of ``spaces`` (its place on the page) goes before."""
    rows = {}
    for x, y in spaces:
        rows.setdefault(round(y / 4), []).append((x, y))
    for last, c in zip(chars, chars[1:]):
        if c.space is True or c.angle or last.angle or not rows or c.x0 - last.x1 < 0.03 * c.size:
            continue
        near = round(c.base / 4)
        if abs(c.base - last.base) < 0.5 * c.size and any(
                last.x0 < x < c.x0 and abs(y - c.base) < 0.3 * c.size
                for row in (near - 1, near, near + 1) for x, y in rows.get(row, ())):
            c.space = True


def _sides(obj, matrix, geometry, sides):
    """Add the level and upright sides of a path to ``sides``. (A slanted line
    by itself counts as upright, as far as it is high: a table's border drawn
    a little askew.)"""
    import pypdfium2.raw as raw

    a, b, c, d, e, g = matrix or (1, 0, 0, 1, 0, 0)
    fx, fy = ctypes.c_float(), ctypes.c_float()
    rx, ry = ctypes.byref(fx), ctypes.byref(fy)

    def add(p, q, alone=False):
        wide, high = abs(p[0] - q[0]), abs(p[1] - q[1])
        if (high <= 0.001 and wide >= 1) or (high >= 1 and (alone or wide <= 0.001)):
            sides.append((min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])))

    def end(points):
        if len(points) == 2 or (len(points) == 3 and points[0] == points[2]):
            add(points[0], points[1], True)
        else:
            for p, q in zip(points, points[1:]):
                add(p, q)

    points, bend = [], 0
    for k in range(raw.FPDFPath_CountSegments(obj)):
        segment = raw.FPDFPath_GetPathSegment(obj, k)
        if not segment or not raw.FPDFPathSegment_GetPoint(segment, rx, ry):
            continue
        x, y = fx.value, fy.value
        point = geometry.point(a * x + c * y + e, b * x + d * y + g)
        kind = raw.FPDFPathSegment_GetType(segment)
        if kind == raw.FPDF_SEGMENT_MOVETO:
            end(points)
            points, bend = [point], 0
        elif kind == raw.FPDF_SEGMENT_BEZIERTO:
            bend = (bend + 1) % 3  # (two points that pull at the curve, and its end)
            if not bend:
                points.append(point)
        else:
            points.append(point)
        if raw.FPDFPathSegment_GetClose(segment) and points and points[-1] != points[0]:
            points.append(points[0])
    end(points)


_SAFE_URI = re.compile(r"^(https?|mailto|ftp|tel):", re.I)


def _links(doc, page, geometry, total):
    """Link annotations: [{"box", "uri"}] or [{"box", "page" (1-based)}]."""
    import pypdfium2.raw as raw

    links = []
    pos = ctypes.c_int(0)
    link = raw.FPDF_LINK()
    rect = raw.FS_RECTF()
    while raw.FPDFLink_Enumerate(page, ctypes.byref(pos), ctypes.byref(link)):
        if not raw.FPDFLink_GetAnnotRect(link, ctypes.byref(rect)):
            continue
        box = geometry.box(rect.left, rect.bottom, rect.right, rect.top)
        dest = raw.FPDFLink_GetDest(doc, link)
        action = raw.FPDFLink_GetAction(link)
        uri = None
        if action:
            kind = raw.FPDFAction_GetType(action)
            if kind == raw.PDFACTION_URI:
                size = raw.FPDFAction_GetURIPath(doc, action, None, 0)
                buf = ctypes.create_string_buffer(size)
                raw.FPDFAction_GetURIPath(doc, action, buf, size)
                uri = buf.value.decode("utf-8", "replace").strip()
            elif kind == raw.PDFACTION_GOTO:
                dest = raw.FPDFAction_GetDest(doc, action)
        if uri:
            if _SAFE_URI.match(uri):
                links.append({"box": box, "uri": uri})
        elif dest:
            target = raw.FPDFDest_GetDestPageIndex(doc, dest)
            if 0 <= target < total:
                links.append({"box": box, "page": target + 1})
    return links


# --------------------------------------------------------------------------
# Pictures
# --------------------------------------------------------------------------

def saved(image, kind, **options):
    """A picture as the bytes of a file."""
    buf = io.BytesIO()
    image.save(buf, kind, **options)
    return buf.getvalue()


def encode(image, quality=85):
    """(bytes, "png" or "jpeg"): whichever is smaller."""
    jpeg = saved(image.convert("RGB"), "JPEG", quality=quality, optimize=True)
    quick = len(saved(image, "PNG", compress_level=1))
    # Packing it as well as can be is slow and makes a PNG half as large at best; but how
    # well the quick way packs flat colours differs between systems.
    if quick > 3 * len(jpeg) and quick > 0.05 * image.width * image.height * len(image.getbands()):
        return jpeg, "jpeg"
    png = saved(image, "PNG", optimize=True)
    return (jpeg, "jpeg") if len(jpeg) < len(png) else (png, "png")


def hex_color(rgb):
    return "%02X%02X%02X" % tuple(rgb)
