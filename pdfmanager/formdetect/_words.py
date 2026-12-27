# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Character extraction, word grouping, reading order, and field labeling."""

import bisect
import re

from pdfmanager import core
from ._pixels import *  # noqa: F403

# --------------------------------------------------------------------------
# Words, for names
# --------------------------------------------------------------------------

def _chars(textpage):
    """The page's characters with their boxes in points: [(char, box)].
    Whitespace emits (None, None) as a word-break sentinel without an FFI call."""
    import ctypes
    import pypdfium2.raw as raw

    text = core.text_by_char(textpage)
    n = len(text)
    if n <= 0:
        return []
    tp = textpage.raw
    get_box = raw.FPDFText_GetCharBox
    l_c, r_c, b_c, t_c = ctypes.c_double(), ctypes.c_double(), ctypes.c_double(), ctypes.c_double()
    pl, pr, pb, pt = ctypes.byref(l_c), ctypes.byref(r_c), ctypes.byref(b_c), ctypes.byref(t_c)
    out = []
    append = out.append
    for i in range(n):
        ch = text[i]
        if ch < "!" or ch.isspace():  # (or a control character)
            append((None, None))
            continue
        get_box(tp, i, pl, pr, pb, pt)
        append((ch, (l_c.value, b_c.value, r_c.value, t_c.value)))
    return out


def _words(chars, to_px, cropbox=None, turn=None):
    """Words on the page with their boxes in pixels: [x0, y0, x1, y1, text,
    [box of each character]]."""
    words, cur = [], None
    append_word = words.append
    if turn == 0 and cropbox is not None:
        cx0, _cy0, _cx1, cy1 = cropbox
        s = SCALE
        for ch, cbox in chars:
            if ch is None:
                cur = None
                continue
            x0, y0, x1, y1 = cbox
            if x1 <= x0 and y1 <= y0:
                cur = None
                continue
            bx0 = (x0 - cx0) * s
            bx1 = (x1 - cx0) * s
            by0 = (cy1 - y1) * s
            by1 = (cy1 - y0) * s
            if bx0 > bx1:
                bx0, bx1 = bx1, bx0
            if by0 > by1:
                by0, by1 = by1, by0
            box = (bx0, by0, bx1, by1)
            if cur is not None:
                c1, c2, c3 = cur[1], cur[2], cur[3]
                top_ov = c1 if c1 > by0 else by0
                bot_ov = c3 if c3 < by1 else by1
                if bot_ov > top_ov:
                    h1 = by1 - by0
                    h2 = c3 - c1
                    mh = h1 if h1 > h2 else h2
                    gap = bx0 - c2
                    if -2.0 <= gap < mh * 0.35:
                        if bx0 < cur[0]:
                            cur[0] = bx0
                        if by0 < c1:
                            cur[1] = by0
                        if bx1 > c2:
                            cur[2] = bx1
                        if by1 > c3:
                            cur[3] = by1
                        cur[4] += ch
                        cur[5].append(box)
                        continue
            cur = [bx0, by0, bx1, by1, ch, [box]]
            append_word(cur)
        return words

    for ch, cbox in chars:
        if ch is None:
            cur = None
            continue
        x0, y0, x1, y1 = cbox
        if x1 - x0 <= 0 and y1 - y0 <= 0:
            cur = None
            continue
        ax, ay = to_px(x0, y0)
        bx, by = to_px(x1, y1)
        bx0, bx1 = (ax, bx) if ax <= bx else (bx, ax)
        by0, by1 = (ay, by) if ay <= by else (by, ay)
        box = (bx0, by0, bx1, by1)
        if cur is not None:
            c1, c2, c3 = cur[1], cur[2], cur[3]
            top_ov = c1 if c1 > by0 else by0
            bot_ov = c3 if c3 < by1 else by1
            if bot_ov > top_ov:
                h1 = by1 - by0
                h2 = c3 - c1
                mh = h1 if h1 > h2 else h2
                gap = bx0 - c2
                if -2.0 <= gap < mh * 0.35:
                    if bx0 < cur[0]:
                        cur[0] = bx0
                    if by0 < c1:
                        cur[1] = by0
                    if bx1 > c2:
                        cur[2] = bx1
                    if by1 > c3:
                        cur[3] = by1
                    cur[4] += ch
                    cur[5].append(box)
                    continue
        cur = [bx0, by0, bx1, by1, ch, [box]]
        append_word(cur)
    return words


class _WordIndex:
    """Words sorted by vertical midpoint for O(log N) row/band queries."""

    __slots__ = ("words", "mids")

    def __init__(self, words):
        pairs = sorted((((w[1] + w[3]) * 0.5, i, w) for i, w in enumerate(words)), key=lambda t: (t[0], t[1]))
        self.mids = [p[0] for p in pairs]
        self.words = [p[2] for p in pairs]

    def band(self, top, bottom):
        lo = bisect.bisect_left(self.mids, top)
        hi = bisect.bisect_right(self.mids, bottom)
        return self.words[lo:hi]


def _clean(label):
    label = re.sub(r"[_.…]{2,}", " ", label)
    label = re.sub(r"\s+", " ", label).strip(" :*#()[]-–—_./\t")
    return label[:40].strip()


def _in_reading_order(words):
    """Line by line, each left to right. (By their middles alone, the "Zip"
    of "Zip code" comes last: its p reaches lower.)"""
    lines = []
    for w in sorted(words, key=lambda w: w[3] + w[1]):
        if lines and w[1] < (lines[-1][0][1] + lines[-1][0][3]) / 2 < w[3]:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [w for line in lines for w in sorted(line, key=lambda w: w[0])]


def _row_words(words, top, bottom):
    if isinstance(words, _WordIndex):
        return words.band(top, bottom)
    return [w for w in words if top <= (w[1] + w[3]) * 0.5 <= bottom]


def _join_leftwards(row, edge, max_gap):
    """The words (or the parts of words) that end just left of ``edge``,
    read left to right: "Name:" of "Name:_____" when the field starts at
    the underscores."""
    parts = []
    for w in row:
        if w[0] >= edge - 2:
            continue
        chars = [(ch, box) for ch, box in zip(w[4], w[5]) if box[2] <= edge + 2]
        if chars:
            parts.append((chars[0][1][0], chars[-1][1][2], "".join(ch for ch, _ in chars)))
    picked, x = [], edge
    for x0, x1, text in sorted(parts, key=lambda p: -p[1]):
        if x - x1 > max_gap or len(picked) >= 6:
            break
        picked.append(text)
        x = x0
    return " ".join(reversed(picked))


def _join_rightwards(row, edge, max_gap):
    picked, x = [], edge
    for w in sorted((w for w in row if w[0] >= edge - 2), key=lambda w: w[0]):
        if w[0] - x > max_gap or len(picked) >= 5 or set(w[4]) & (BOX_GLYPHS | CIRCLE_GLYPHS):
            break
        picked.append(w)
        x = w[2]
    return " ".join(w[4] for w in picked)


def _label(words, box, kind, pt):
    """A name for a field from the text around it."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    row = _row_words(words, y0 - 2 * pt, y1 + 6 * pt)
    if kind in ("checkbox", "radio"):
        text = _join_rightwards(row, x1, 24 * pt) or _join_leftwards(row, x0, 24 * pt)
    else:
        text = _join_leftwards(row, x0, 40 * pt)
        if not _clean(text):
            # Above it: a caption over the line or in the top of its box.
            cand = words.band(y0 - 36 * pt, y0 + 2 * pt) if isinstance(words, _WordIndex) else words
            above = [w for w in cand if y0 - 18 * pt <= w[3] <= y0 + 2 * pt
                     and w[2] > x0 - 4 * pt and w[0] < x1]
            if above:
                last = max(w[3] for w in above)
                text = " ".join(w[4] for w in sorted(
                    (w for w in above if w[3] >= last - h), key=lambda w: w[0]))[:80]
        if not _clean(text):
            # Below it: a caption printed under a fill line ("Signature", "Print Name").
            cand = words.band(y1 - 2 * pt, y1 + 32 * pt) if isinstance(words, _WordIndex) else words
            below = [w for w in cand if y1 - 2 * pt <= w[1] <= y1 + 14 * pt
                     and w[2] > x0 - 4 * pt and w[0] < x1]
            if below:
                first = min(w[1] for w in below)
                text = " ".join(w[4] for w in sorted(
                    (w for w in below if w[1] <= first + max(h, 12 * pt)), key=lambda w: w[0]))[:80]
    return _clean(text)


def _date_hint(words, box, pt):
    """The order of a date printed by itself right after a field or under
    it, "(DD/MM/YYYY)"; one in the label of the next field isn't its."""
    x0, y0, x1, y1 = box
    after = [w for w in _row_words(words, y0 - 2 * pt, y1 + 6 * pt) if -2 * pt <= w[0] - x1 <= 24 * pt]
    under = [w for w in _row_words(words, y1, y1 + 14 * pt) if w[2] > x0 and w[0] < x1]
    for text in (after[0][4] if after else "", " ".join(w[4] for w in under)):
        if DATE_ORDER.fullmatch(text.strip("()[]:*., ")):
            return text
    return ""



__all__ = ['_chars', '_words', '_WordIndex', '_clean', '_in_reading_order', '_row_words', '_join_leftwards', '_join_rightwards', '_label', '_date_hint']
