# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Small marks on a printed form, found by their shape in the page's picture:
empty squares and circles to tick, and dotted lines to write on.

Shape is all a scan has, and all that can be trusted in many digital forms
too: a tick box is often a character of a symbol font (Wingdings, Webdings,
ZapfDingbats) whose code says nothing, or something wrong, about its look.
"""

MIN_SIDE = 3.5      # points: the smallest tick box, measured inside its outline
MIN_CIRCLE = 4.5    # ...and the smallest circle: a smaller one is a letter
MAX_SIDE = 20       # ...and the largest
MAX_OUTLINE = 2.5   # points: a thicker outline is a picture or white lettering


def _reach(dark, ys, xs, step, limit):
    """How many light pixels lie between each (y, x) and the first dark one
    above (step -1) or below (step 1); ``limit`` when there is none."""
    import numpy as np

    h = dark.shape[0]
    out = np.full(ys.size, limit, dtype=np.int32)
    open_ = np.arange(ys.size)
    for k in range(1, limit):
        rows = ys[open_] + step * k
        inside = (rows >= 0) & (rows < h)
        hit = np.zeros(open_.size, dtype=bool)
        hit[inside] = dark[rows[inside], xs[open_][inside]]
        out[open_[hit]] = k - 1
        open_ = open_[~hit & inside]
        if open_.size == 0:
            break
    return out


def _outline(dark, x0, y0, x1, y1, limit):
    """Outline thickness on the left, top, right and bottom of the empty box
    x0..x1, y0..y1 (exclusive ends), measured at the middle of each side;
    None when one is missing or too thick (a drop shadow may add to the right
    and the bottom)."""
    h, w = dark.shape
    mx, my = (x0 + x1) // 2, (y0 + y1) // 2
    out = []
    for x, y, dx, dy, most in ((x0 - 1, my, -1, 0, limit), (mx, y0 - 1, 0, -1, limit),
                               (x1, my, 1, 0, 1.8 * limit), (mx, y1, 0, 1, 1.8 * limit)):
        n = 0
        while 0 <= x < w and 0 <= y < h and dark[y, x]:
            n += 1
            if n > most:
                return None
            x, y = x + dx, y + dy
        if n == 0:
            return None
        out.append(n)
    return out


def _is_square(dark, x0, y0, x1, y1):
    """Whether straight sides that meet in corners close in the empty box."""
    h, w = dark.shape
    if x0 < 2 or y0 < 2 or x1 + 2 > w or y1 + 2 > h:
        return False
    sides = (dark[y0 - 2:y0, x0:x1].any(axis=0), dark[y1:y1 + 2, x0:x1].any(axis=0),
             dark[y0:y1, x0 - 2:x0].any(axis=1), dark[y0:y1, x1:x1 + 2].any(axis=1))
    if any(s.mean() < 0.9 for s in sides):
        return False
    # The empty space reaches into its corners (a letter's is rounded off)...
    c = max(2, (x1 - x0) // 6)
    inner = (dark[y0:y0 + c, x0:x0 + c], dark[y0:y0 + c, x1 - c:x1],
             dark[y1 - c:y1, x0:x0 + c], dark[y1 - c:y1, x1 - c:x1])
    if sum(int(i.sum()) for i in inner) > c:
        return False
    # ...and so does the outline.
    return all(p.any() for p in (dark[y0 - 2:y0, x0 - 2:x0], dark[y0 - 2:y0, x1:x1 + 2],
                                 dark[y1:y1 + 2, x0 - 2:x0], dark[y1:y1 + 2, x1:x1 + 2]))


def _is_circle(dark, x0, y0, x1, y1):
    import numpy as np

    h, w = dark.shape
    side = (x1 - x0 + y1 - y0) / 2
    if abs((x1 - x0) - (y1 - y0)) > max(1, 0.1 * side):
        return False
    angles = np.linspace(0, 2 * np.pi, 32, endpoint=False)
    cx, cy = (x0 + x1 - 1) / 2, (y0 + y1 - 1) / 2
    hit = np.zeros(32, dtype=bool)
    for r in (side / 2 - 0.5, side / 2 + 0.5, side / 2 + 1.5):
        xs = np.clip(np.rint(cx + r * np.cos(angles)).astype(int), 0, w - 1)
        ys = np.clip(np.rint(cy + r * np.sin(angles)).astype(int), 0, h - 1)
        hit |= dark[ys, xs]
    if hit.sum() < 30:
        return False
    r = 0.8 * side / 2
    yy, xx = np.ogrid[y0:y1, x0:x1]
    disc = (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    return int((dark[y0:y1, x0:x1] & disc).sum()) <= 1


def _runs_past(dark, x0, y0, x1, y1, box):
    """Whether a side of a square goes on beyond its corners, as the stems
    of letters (P, R, h) do."""
    h, w = dark.shape
    a, b, c, d = box[0] - 2, box[1] - 2, box[2] + 1, box[3] + 1  # just outside
    ends = [(y, x) for x in (x0 - 1, x1) for y in (b, d)] + [(y, x) for y in (y0 - 1, y1) for x in (a, c)]
    return sum(1 for y, x in ends if 0 <= y < h and 0 <= x < w and dark[y, x]) >= 2


def _straight_side(dark, x0, y0, x1, y1):
    """Whether a "circle" is closed by a straight stem: the C and h of "Check"."""
    return max(dark[y0:y1, x0 - 1].mean(), dark[y0:y1, x1].mean()) > 0.75


def _stands_free(dark, x0, y0, x1, y1):
    """Whether paper shows around the outer box on three sides or more (not
    so for the space inside or between white letters on a dark ground)."""
    h, w = dark.shape
    m = 2
    sides = (dark[y0:y1, max(x0 - m, 0):x0], dark[y0:y1, x1:min(x1 + m, w)],
             dark[max(y0 - m, 0):y0, x0:x1], dark[y1:min(y1 + m, h), x0:x1])
    return sum(1 for s in sides if s.size == 0 or s.mean() < 0.3) >= 3


def _in_a_word(dark, x0, y0, x1, y1):
    """Whether letters as tall as the outer box run on right beside it: the
    O of "FORM", not a circle to tick (that one is taller than its text, or
    stands apart from it)."""
    w = dark.shape[1]
    side = y1 - y0
    near, far = max(3, round(0.3 * side)), round(0.9 * side)
    beside = 0
    for close, wide in (((x0 - near, x0 - 1), (x0 - far, x0 - 1)), ((x1 + 1, x1 + near), (x1 + 1, x1 + far))):
        (a, b), (c, d) = ((max(p, 0), min(q, w)) for p, q in (close, wide))
        if b <= a or not dark[y0:y1, c:d].any():
            continue
        rows = dark[max(y0 - 2, 0):y1 + 2, c:d].any(axis=1).nonzero()[0]
        if rows[-1] - rows[0] + 1 >= 0.8 * side:
            if dark[y0:y1, a:b].any():
                return True
            beside += 1  # spaced capitals
    return beside == 2


def tick_marks(dark, pt):
    """The empty squares and circles in ``dark`` (a page as booleans, ``pt``
    pixels per point): [((x0, y0, x1, y1), "square" or "circle")], outlines
    included."""
    import numpy as np

    h, w = dark.shape
    small, large = round(MIN_SIDE * pt), round(MAX_SIDE * pt)
    if h < small or w < small:
        return []
    # Every light stretch between two dark pixels of a row, of a fitting length.
    edges = np.flatnonzero(dark[:, 1:] != dark[:, :-1])
    rows, cols = np.divmod(edges, w - 1)
    same = rows[1:] == rows[:-1]
    starts, ends = cols[:-1] + 1, cols[1:] + 1
    size = ends - starts
    pick = same & (size >= small) & (size <= large) & ~dark[rows[:-1], starts]
    ys, xs, xe = rows[:-1][pick], starts[pick], ends[pick]
    if ys.size == 0:
        return []
    mids = (xs + xe) // 2
    # Most stretches lie inside letters: too low for a box, which is quick to see.
    room = small // 2 - 1
    ok = (ys >= room) & (ys < h - room)
    ok[ok] = ~(dark[ys[ok] - room, mids[ok]] | dark[ys[ok] + room, mids[ok]])
    ys, xs, xe, mids = ys[ok], xs[ok], xe[ok], mids[ok]
    up = _reach(dark, ys, mids, -1, large + 2)
    # Only the row through the middle of a shape counts.
    ok = up <= large // 2 + 1
    ys, xs, xe, mids, up = ys[ok], xs[ok], xe[ok], mids[ok], up[ok]
    down = _reach(dark, ys, mids, 1, large + 2)
    tall = up + down + 1
    ok = (np.abs(up - down) <= 1) & (tall >= small) & (tall <= large) \
        & (tall <= 1.4 * (xe - xs)) & (xe - xs <= 1.4 * tall)
    out = []
    limit = round(MAX_OUTLINE * pt)
    for y, x0, x1, u, d in zip(ys[ok].tolist(), xs[ok].tolist(), xe[ok].tolist(),
                               up[ok].tolist(), down[ok].tolist()):
        y0, y1 = y - u, y + d + 1
        if any(b[0] <= x0 and x1 <= b[2] and b[1] <= y0 and y1 <= b[3] for b, _ in out):
            continue
        thick = _outline(dark, x0, y0, x1, y1, limit)
        if thick is None:
            continue
        if _is_square(dark, x0, y0, x1, y1) and int(dark[y0 + 1:y1 - 1, x0 + 1:x1 - 1].sum()) <= 2:
            kind = "square"
        elif min(x1 - x0, y1 - y0) >= round(MIN_CIRCLE * pt) and _is_circle(dark, x0, y0, x1, y1):
            kind = "circle"
        else:
            continue
        box = (x0 - thick[0], y0 - thick[1], x1 + thick[2], y1 + thick[3])
        if not _stands_free(dark, *box):
            continue
        if kind == "square" and _runs_past(dark, x0, y0, x1, y1, box):
            continue
        if kind == "circle" and (_straight_side(dark, x0, y0, x1, y1) or _in_a_word(dark, *box)):
            continue
        out.append((box, kind))
    return out


def dotted(dark, pt):
    """``dark`` with the gaps of dotted and dashed rules closed, for tracing
    them as lines (text closes up as well, but far too thick for a line)."""
    out = dark.copy()
    for k in range(1, round(1.5 * pt) + 1):
        out[:, k:] |= dark[:, :-k]
        out[:, :-k] |= dark[:, k:]
    return out
