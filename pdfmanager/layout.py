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
import re
import statistics
import struct
import unicodedata
from pathlib import Path

from pdfmanager import core
from pdfmanager.pageranges import parse_page_ranges

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
BULLETS = "•◦▪▫‣⁃●○■□►▸–-*·"
LIST_ITEM = re.compile(r"^(?:[" + re.escape(BULLETS) + r"]\s+|\(?(\d{1,3}|[a-zA-Z])[.)]\s+)")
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
                 "advance")

    def style(self):
        return (self.family, round(self.size * 2) / 2, self.bold, self.italic, self.color,
                self.hidden, self.link, self.raised)


def right_to_left(text):
    """Whether a letter is of a script read from the right (Hebrew, Arabic)."""
    ch = text[:1]
    return ("\u0590" <= ch <= "\u08ff" or "\ufb1d" <= ch <= "\ufefc" or "\U00010800" <= ch <= "\U00010fff") \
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
    lines = _merge_pieces(lines, rules)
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
        points = [self.point(x, y) for x in (x0, x1) for y in (y0, y1)]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return min(xs), min(ys), max(xs), max(ys)


# --------------------------------------------------------------------------
# Reading pages
# --------------------------------------------------------------------------

TEXT_SHOWING = {"Tj", "TJ", "'", '"'}


class Page:
    """One page, read: ``number`` (1-based), ``width``/``height`` as shown,
    ``chars``, ``lines``, ``blocks``, ``links`` ([{"box", "uri" or "page"}]),
    ``images`` (boxes of the pictures on it), ``geometry``."""

    def __init__(self, number, geometry, chars, links, images, rules=(), shapes=(), dropped=()):
        self.number, self.geometry = number, geometry
        # (text, origin in the PDF's coordinates, size) of what was left out: a
        # second copy of text, or text that is not on the page as shown.
        self.dropped = list(dropped)
        self.unseen = set()  # ids of characters that don't show (covered, white on white)
        self.width, self.height = geometry.width, geometry.height
        self.images = images
        self.shapes = list(shapes)  # boxes of what is drawn with lines and fills
        self.chars, self.links = chars, links
        self.lines = lines_of(chars, rules)
        self.blocks = blocks_of(self.lines)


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


class Document:
    """A PDF opened for reading its pages; use as a context manager (it holds
    pypdfium2's lock). ``indices``: the 0-based pages chosen."""

    def __init__(self, path, password=None, pages=None, without_text=True):
        self.path, self.password, self.without_text = Path(path), password, without_text
        core.open_pdf(path, password)  # the usual messages for damaged files and passwords
        self.pages = pages

    def __enter__(self):
        import pikepdf
        import pypdfium2 as pdfium

        core.PDFIUM_LOCK.acquire()
        self.doc = self.bare = None
        try:
            try:
                self.doc = pdfium.PdfDocument(str(self.path), password=self.password)
            except pdfium.PdfiumError as exc:
                raise core.PdfManagerError(f"{self.path} can't be read ({exc})") from None
            total = len(self.doc)
            self.indices = list(dict.fromkeys(parse_page_ranges(self.pages, total)
                                              if self.pages else range(total)))
            meta = self.doc.get_metadata_dict(skip_empty=True)
            self.title = " ".join((meta.get("Title") or "").split())
            self.lang, self.stripped = "", set()
            try:
                with pikepdf.open(self.path, password=self.password or "") as pdf:
                    lang = pdf.Root.get("/Lang")
                    self.lang = str(lang).strip() if lang is not None else ""
                    if self.without_text:
                        for index in self.indices:
                            try:
                                _strip_text(pdf, pdf.pages[index])
                                self.stripped.add(index)
                            except Exception as _exc:  # a damaged page: drawn as it is
                                logging.getLogger("zpdf").debug("layout.Document.__enter__: %s", _exc)
                        buf = io.BytesIO()
                        pdf.save(buf)
                        self.bare = pdfium.PdfDocument(buf.getvalue())
            except pikepdf.PdfError:
                self.bare = None
            return self
        except BaseException:
            self._close()
            raise

    def _close(self):
        for doc in (self.bare, self.doc):
            if doc is not None:
                doc.close()
        core.PDFIUM_LOCK.release()

    def __exit__(self, *exc):
        self._close()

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
            images = _images(page, geometry)
            rules, shapes = _rules(page, geometry)
        finally:
            page.close()
        chars, dropped, unseen = self._seen(index, geometry, chars)
        for link_index, link in enumerate(links):
            x0, y0, x1, y1 = link["box"]
            for c in chars:
                cx, cy = (c.box[0] + c.box[2]) / 2, (c.box[1] + c.box[3]) / 2
                if x0 - 1 <= cx <= x1 + 1 and y0 - 1 <= cy <= y1 + 1:
                    c.link = link_index
        page = Page(index + 1, geometry, chars, links, images, rules, shapes, dropped)
        page.unseen = unseen
        return page

    def _seen(self, index, geometry, chars):
        """(the characters a reader sees once each, [(text, origin, size)] of the
        others, ids of the characters kept that don't show): a character drawn twice at (nearly) the same place once;
        text wholly off the page left out; and text that doesn't show
        (invisible, white on white, under a picture, cut off by a clipping
        path or in a hidden layer) left out when it is a second copy of
        text that does show. The page drawn with and without its text tells
        what shows."""
        drawn = chars
        chars, dropped = _dedupe(chars)
        if not chars:
            return chars, dropped, set()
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
        return kept, dropped, {id(c) for k, c in enumerate(chars) if not shown[k]}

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
        return self.bare is not None and index in self.stripped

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
        doc = self.bare if without_text and self.has_background(index) else self.doc
        page = doc[index]
        try:
            core.show_whole_page(page)
            return page.render(scale=scale, may_draw_forms=True).to_pil().convert("RGB")
        finally:
            page.close()


def _chars(textpage, geometry):
    import pypdfium2.raw as raw

    text = core.text_by_char(textpage)
    count = len(text)
    chars, space = [], False
    name = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    rgba, stroke = ([ctypes.c_uint() for _ in range(4)] for _ in range(2))
    matrix = raw.FS_MATRIX()
    loose = raw.FS_RECTF()
    ox, oy, width = ctypes.c_double(), ctypes.c_double(), ctypes.c_float()
    fonts, widths = {}, {}
    for i in range(count):
        ch = text[i]
        if ch.isspace() or ch in "\x00\x03":  # (3: glyph number 3, the space of most fonts)
            space = True if ch not in "\r\n" else space or BREAK
            continue
        obj = raw.FPDFText_GetTextObject(textpage, i)
        if not obj:
            continue
        mode = raw.FPDFTextObj_GetTextRenderMode(obj)
        if mode >= 4:
            continue  # clipping text: part of the drawing
        # pdfium marks a hyphen at the end of a line (\x02, or \ufffe)
        ch = "-" if ch in ("\x02", "\ufffe") else LIGATURES.get(ch, ch)
        ch = _CONTROL.sub("", ch)
        if not ch:
            continue
        x0, x1, y0, y1 = (ctypes.c_double() for _ in range(4))
        raw.FPDFText_GetCharBox(textpage, i, *(ctypes.byref(v) for v in (x0, x1, y0, y1)))
        raw.FPDFText_GetMatrix(textpage, i, ctypes.byref(matrix))
        raw.FPDFText_GetCharOrigin(textpage, i, ctypes.byref(ox), ctypes.byref(oy))
        scale = math.sqrt(abs(matrix.a * matrix.d - matrix.b * matrix.c)) or 1.0
        size_set = raw.FPDFText_GetFontSize(textpage, i)
        size = size_set * scale
        if size <= 0.5:
            continue
        dx, dy = geometry.vector(matrix.a, matrix.b)
        angle = round(math.degrees(math.atan2(dy, dx))) % 360
        for snap in (0, 90, 180, 270, 360):
            if abs(angle - snap) <= 2:
                angle = snap % 360
        raw.FPDFText_GetFontInfo(textpage, i, name, 256, ctypes.byref(flags))
        weight = raw.FPDFText_GetFontWeight(textpage, i)
        key = (name.value, flags.value, weight)
        if key not in fonts:
            called = name.value.decode("latin-1", "replace")
            real = _real_name(raw.FPDFTextObj_GetFont(obj)) if _MEANINGLESS.match(_SUBSET.sub("", called)) else b""
            # (such a font's flags and weight tell as little as its name)
            fonts[key] = (*(font_look(real.decode()) if real else font_look(called, flags.value, weight)),
                          real or key[0])
        if mode == 1:
            raw.FPDFText_GetStrokeColor(textpage, i, *(ctypes.byref(v) for v in rgba))
        else:
            raw.FPDFText_GetFillColor(textpage, i, *(ctypes.byref(v) for v in rgba))
        box = geometry.box(x0.value, y0.value, x1.value, y1.value)
        u, n = direction(angle)
        along = [px * u[0] + py * u[1] for px in (box[0], box[2]) for py in (box[1], box[3])]
        px, py = geometry.point(ox.value, oy.value)
        c = Char()
        c.text, c.box, c.size, c.angle = ch, box, size, angle
        c.origin = (ox.value, oy.value)  # in the PDF's own coordinates
        # From where the glyph starts (its origin) to where the next one
        # would (its advance), not its ink: text set at the same place starts
        # at the same origin, and a line is as wide as when it was set.
        start = px * u[0] + py * u[1]
        c.x0, c.x1 = min(along), max(along)
        advance = 0.0
        if raw.FPDFText_GetLooseCharBox(textpage, i, ctypes.byref(loose)):
            lbox = geometry.box(loose.left, loose.bottom, loose.right, loose.top)
            span = [qx * u[0] + qy * u[1] for qx in (lbox[0], lbox[2]) for qy in (lbox[1], lbox[3])]
            if max(span) - min(span) > 0.05 and abs(min(span) - start) < 0.5 * size:
                c.x0, c.x1 = start, max(span)
                advance = max(span) - min(span)
        if c.x1 - c.x0 < 0.05:  # an empty box (a glyph without outline)
            c.x0, c.x1 = start, start + size * 0.3
        elif abs(start - c.x0) < 0.5 * size:
            c.x0 = min(start, c.x1 - 0.05)
        c.base = px * n[0] + py * n[1]
        c.family, c.bold, c.italic, c.font = fonts[key]  # font: its own name
        if (matrix.a * matrix.c + matrix.b * matrix.d) > 0.12 * scale * scale:
            c.italic = True  # upright letters set at a slant
        if mode == 2 and not c.bold and not "\ue000" <= ch <= "\uf8ff" \
                and raw.FPDFPageObj_GetStrokeWidth(obj, ctypes.byref(width)) and width.value > 0.015 * size:
            raw.FPDFText_GetStrokeColor(textpage, i, *(ctypes.byref(v) for v in stroke))
            c.bold = all(abs(a.value - b.value) < 24 for a, b in zip(stroke[:3], rgba[:3]))  # outlined to look it
        c.advance = advance or c.x1 - c.x0
        if chars and not space and abs(chars[-1].x0 - c.x0) < 0.01 and chars[-1].font == c.font:
            chars[-1].advance = c.advance  # letters of one glyph ("ffi")
        else:
            # The width its font gives it: the box holds what leans out too.
            font = raw.FPDFTextObj_GetFont(obj)
            at = (ctypes.addressof(font.contents), ch) if font and not right_to_left(ch) else None
            if at and at not in widths:
                raw.FPDFFont_GetGlyphWidth(font, ord(ch[0]), 1.0, ctypes.byref(width))
                widths[at] = width.value if len(ch) == 1 else 0.0
            own = widths[at] * size_set * math.hypot(matrix.a, matrix.b) if at else 0.0
            if 0.05 < own < c.advance:
                c.advance = own
        alpha = min(255, rgba[3].value) / 255  # pale (a watermark): its colour on white paper
        c.color = tuple(round(255 - (255 - min(255, v.value)) * (alpha or 1)) for v in rgba[:3])
        c.hidden = mode in (3, 7) or rgba[3].value == 0
        c.link, c.space, c.raised = None, space, 0  # raised: 1 a raised mark, -1 a lowered one
        space = False
        chars.append(c)
    return as_set(chars)


SEEN_DPI = 72  # the page drawn to tell which text shows


BREAK = 2  # a Char's space where pdfium only started a new line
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
    from PIL import ImageChops

    diff = ImageChops.difference(full, bare)
    red, green, blue = diff.split()
    diff = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    w, h = diff.size
    out = []
    for c in chars:
        x0, y0, x1, y1 = c.box
        if x1 - x0 < 0.2 or y1 - y0 < 0.2:
            out.append(True)  # a glyph without an outline: nothing to tell by
            continue
        thin = (y1 - y0) * scale < 2  # a dash, drawn on the next row of pixels as easily
        box = (max(0, int(x0 * scale)), max(0, int(y0 * scale) - thin),
               min(w, math.ceil(x1 * scale)), min(h, math.ceil(y1 * scale) + thin))
        out.append(box[2] > box[0] and box[3] > box[1] and diff.crop(box).getextrema()[1] >= 24)
    return out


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


def _images(page, geometry, smallest=24):
    """Boxes of the pictures on a page, at least ``smallest`` points wide and
    high, cut to the page."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    boxes = []
    for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
        try:
            x0, y0, x1, y1 = geometry.box(*obj.get_bounds())
        except pdfium.PdfiumError:
            continue
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, geometry.width), min(y1, geometry.height)
        if x1 - x0 >= smallest and y1 - y0 >= smallest:
            boxes.append((x0, y0, x1, y1))
    return boxes


def _rules(page, geometry):
    """(upright lines drawn on a page (table borders, the sides of boxes):
    [(x, top, bottom)], the boxes of everything drawn with lines and fills)."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    rules, shapes = [], []
    for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=3):
        try:
            x0, y0, x1, y1 = geometry.box(*obj.get_bounds())
        except pdfium.PdfiumError:
            continue
        shapes.append((x0, y0, x1, y1))
        if y1 - y0 < 4:
            continue
        if x1 - x0 <= 3:
            rules.append(((x0 + x1) / 2, y0, y1))
        elif raw.FPDFPath_CountSegments(obj) in (4, 5):  # a rectangle: its two sides
            rules += [(x0, y0, y1), (x1, y0, y1)]
    return rules, shapes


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

def encode(image, quality=85):
    """(bytes, "png" or "jpeg"): whichever is smaller."""
    png = io.BytesIO()
    image.save(png, "PNG", optimize=True)
    jpeg = io.BytesIO()
    image.convert("RGB").save(jpeg, "JPEG", quality=quality, optimize=True)
    if jpeg.tell() < png.tell():
        return jpeg.getvalue(), "jpeg"
    return png.getvalue(), "png"


def hex_color(rgb):
    return "%02X%02X%02X" % tuple(rgb)
