# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Circles, arcs and ellipses told from the pieces a PDF draws them with, and
drawn with such pieces (docs/superpowers/specs/2026-12-23-true-curves-design.md).

A PDF only knows straight lines and cubic curves: a circle is four or more of
those, or a row of short lines. ``shapes`` says what a path is; it's the same
way of telling as the reader's (static/linework.js), so what can be snapped to
as a circle there is a circle in the DXF too.
"""

from __future__ import annotations

import math

# How far four curves to a circle bulge out of it, as a part of the radius.
BULGE_OUT = 3.5e-4


def cubic_point(c, t):
    """The point of the cubic curve ``c`` (four points) at ``t``."""
    u = 1.0 - t
    a, b, d, e = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return (a * c[0][0] + b * c[1][0] + d * c[2][0] + e * c[3][0], a * c[0][1] + b * c[1][1] + d * c[2][1] + e * c[3][1])


def arc_cubics(cx, cy, r, start, sweep, step=math.pi / 4):
    """Cubic curves for an arc (angles in radians, ``sweep`` against the clock
    when positive): eighths of a circle, off by 4 parts in a million at most."""
    n = max(1, math.ceil(abs(sweep) / step - 1e-9))
    part = sweep / n
    k = 4.0 / 3.0 * math.tan(part / 4.0) * r
    out = []
    a = start
    p = (cx + r * math.cos(a), cy + r * math.sin(a))
    for i in range(n):
        b = start + sweep * (i + 1) / n
        q = (cx + r * math.cos(b), cy + r * math.sin(b))
        out.append((p, (p[0] - k * math.sin(a), p[1] + k * math.cos(a)), (q[0] + k * math.sin(b), q[1] - k * math.cos(b)), q))
        a, p = b, q
    return out


# ---- fitting --------------------------------------------------------------------
def fit_circle(pts):
    """The circle that fits ``pts`` best (least squares): (cx, cy, r, how far
    the worst point is off it), or None when they are on a line."""
    n = len(pts)
    if n < 3:
        return None
    mx, my = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
    xx = yy = xy = xz = yz = zz = 0.0
    for px, py in pts:
        x, y = px - mx, py - my
        z = x * x + y * y
        xx, yy, xy, xz, yz, zz = xx + x * x, yy + y * y, xy + x * y, xz + x * z, yz + y * z, zz + z
    det = 2.0 * (xx * yy - xy * xy)
    if not abs(det) > 1e-9 * zz * zz:
        return None
    cx, cy = (xz * yy - yz * xy) / det, (yz * xx - xz * xy) / det
    r = math.sqrt(cx * cx + cy * cy + zz / n)
    # That leans a little on short arcs: a few steps towards the least distance.
    for _ in range(4):
        sx = sy = sr = ux = uy = uu = vv = uv = 0.0
        for px, py in pts:
            x, y = px - mx - cx, py - my - cy
            d = math.hypot(x, y) or 1.0
            u, v, off = x / d, y / d, d - r
            sx, sy, sr, ux, uy = sx + u * off, sy + v * off, sr + off, ux + u, uy + v
            uu, vv, uv = uu + u * u, vv + v * v, uv + u * v
        a, b, c = uu - ux * ux / n, uv - ux * uy / n, vv - uy * uy / n
        e, f, d = sx - ux * sr / n, sy - uy * sr / n, a * c - b * b
        if not abs(d) > 1e-12:
            break
        hx, hy = (e * c - f * b) / d, (f * a - e * b) / d
        cx, cy, r = cx + hx, cy + hy, r + (sr - ux * hx - uy * hy) / n
        if abs(hx) + abs(hy) < 1e-10 * (1 + r):
            break
    if not math.isfinite(r) or r <= 0:
        return None
    cx, cy = cx + mx, cy + my
    return cx, cy, r, max(abs(math.hypot(p[0] - cx, p[1] - cy) - r) for p in pts)


def fit_ellipse(pts):
    """The ellipse through ``pts``: (cx, cy, (mx, my) its longer half axis as a
    vector, shorter / longer, how far the worst point is off), or None."""
    import numpy as np

    a = np.asarray(pts, dtype=float)
    if len(a) < 6:
        return None
    middle = a.mean(axis=0)
    size = float(np.abs(a - middle).max())
    if size <= 0:
        return None
    x, y = ((a - middle) / size).T
    m = np.column_stack([x * x, x * y, y * y, x, y, np.ones_like(x)])
    try:
        ca, cb, cc, cd, ce, cf = np.linalg.svd(m)[2][-1]
    except np.linalg.LinAlgError:
        return None
    det = 4 * ca * cc - cb * cb
    if det <= 1e-9:
        return None
    x0, y0 = (cb * ce - 2 * cc * cd) / det, (cb * cd - 2 * ca * ce) / det
    f0 = cf + (cd * x0 + ce * y0) / 2
    values, vectors = np.linalg.eigh(np.array([[ca, cb / 2], [cb / 2, cc]]))
    with np.errstate(all="ignore"):
        half2 = -f0 / values
    if not np.all(np.isfinite(half2)) or np.any(half2 <= 0):
        return None
    half = np.sqrt(half2)
    long = int(np.argmax(half))
    grad = np.hypot(2 * ca * x + cb * y + cd, cb * x + 2 * cc * y + ce)
    off = float(np.max(np.abs(m @ np.array([ca, cb, cc, cd, ce, cf])) / np.maximum(grad, 1e-12))) * size
    axis = vectors[:, long] * half[long] * size
    return (float(x0 * size + middle[0]), float(y0 * size + middle[1]), (float(axis[0]), float(axis[1])), float(half[1 - long] / half[long]), off)


def _sweep(cx, cy, pts):
    """How far round the centre ``pts`` go, in radians (against the clock: +)."""
    total = 0.0
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        ax, ay, bx, by = ax - cx, ay - cy, bx - cx, by - cy
        total += math.atan2(ax * by - ay * bx, ax * bx + ay * by)
    return total


# ---- runs of pieces ---------------------------------------------------------------
def _sure(circle, sweep, off, closed, sides, unit):
    """Whether so much of a circle, that exact, says well enough which one it is."""
    r = circle[2]
    bend = 1 - math.cos(min(abs(sweep), math.pi) / 2)
    err = off / 2 if closed else off / max(bend, 1e-12)
    least = (0.4 if closed else 2) if sides else 0.03
    return (r >= least * unit and r * bend >= 8 * max(off, 0.01 * unit if sides else 0)
            and err <= max(0.5 * unit, r / 100) and not (sides and not closed and abs(sweep) < 0.7))


def _curved(segs, i, unit, grid):
    """The curves from the ``i``th on that go round one circle: (end, circle, sweep) or None."""
    pts, checks, best = [segs[i][1]], [], None
    for j in range(i, min(len(segs), i + 64)):
        if segs[j][0] != "C":
            break
        c = segs[j][1:]
        pts += [cubic_point(c, 0.5), c[3]]
        checks += [cubic_point(c, 0.25), cubic_point(c, 0.75)]
        fit, tol = fit_circle(pts), max(0.01 * unit, 0.75 * grid)
        if not fit or fit[3] > min(tol, 0.1 * fit[2]) + 1e-5 * fit[2] or any(abs(math.hypot(x - fit[0], y - fit[1]) - fit[2]) > tol + BULGE_OUT * fit[2] for x, y in checks):
            break
        best = (j + 1, fit, len(pts))
    if not best:
        return None
    end, fit, n = best
    sweep = _sweep(fit[0], fit[1], pts[:n])
    closed = abs(sweep) > 6.2 and math.dist(pts[0], pts[n - 1]) < 0.02 * unit + grid
    return (end, fit, sweep) if _sure(fit, sweep, max(2e-4 * unit, grid / 2), closed, False, unit) else None


def _sided(segs, i, unit, grid):
    """The straight lines from the ``i``th on that are the sides of one circle:
    short, turning the same way by about as much each time."""
    n = len(segs)
    j = i
    pts = [segs[i][1]]
    way, before = 0, None
    while j < n and segs[j][0] == "L":
        side = (segs[j][2][0] - segs[j][1][0], segs[j][2][1] - segs[j][1][1])
        length = math.hypot(*side)
        if length <= 0:
            break
        if before:
            (ax, ay), al = before
            turn = math.atan2(ax * side[1] - ay * side[0], ax * side[0] + ay * side[1])
            loose = 1.5 * grid / min(al, length)
            if abs(turn) > 0.47 + loose or (abs(turn) < 0.005 and not loose):
                break
            if (turn * way < -loose) if way else (abs(turn) < loose):
                if way:
                    break
            elif not way:
                way = 1 if turn > 0 else -1
            if j > i + 1 and length > 2.2 * al:
                break
            if length * 2.2 < al:
                pts.append(segs[j][2])
                j += 1
                break
        before = (side, length)
        pts.append(segs[j][2])
        j += 1
    if j - i < 5:
        return None

    def fits(k):
        c = fit_circle(pts[:k + 1])
        return c if c and c[3] <= max(0.01 * unit, 0.75 * grid) + 1e-4 * c[2] else None

    end, best = j - i, fits(j - i)
    if not best:
        lo, hi = 5, j - i - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            c = fits(mid)
            if c:
                best, end, lo = c, mid, mid + 1
            else:
                hi = mid - 1
    if not best:
        return None
    pts = pts[:end + 1]
    sweep = _sweep(best[0], best[1], pts)
    closed = abs(sweep) > 6.2 and math.dist(pts[0], pts[-1]) < 0.02 * unit + grid
    return (i + end, best, sweep) if _sure(best, sweep, max(2e-4 * unit, grid / 2, best[3]), closed, True, unit) else None


def _straight(c, tol):
    (ax, ay), (bx, by) = c[0], c[3]
    length = math.hypot(bx - ax, by - ay)
    if length < 1e-12:
        return max(math.dist(c[0], c[1]), math.dist(c[0], c[2])) <= tol
    return all(abs((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / length <= tol and -tol <= ((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / length <= length + tol
               for px, py in c[1:3])


def pieces(segs, unit=1.0, grid=0.0):
    """``segs`` (("L", p, q) and ("C", p0, p1, p2, p3), each going on from the
    last) as ("line", p, q), ("arc", p, q, (cx, cy, r), sweep) and
    ("curve", [cubics])."""
    out = []
    i = 0
    while i < len(segs):
        found = (_curved if segs[i][0] == "C" else _sided)(segs, i, unit, grid)
        if found:
            end, circle, sweep = found
            out.append(("arc", segs[i][1], segs[end - 1][-1], circle[:3], sweep))
            i = end
            continue
        s = segs[i]
        if s[0] == "L":
            out.append(("line", s[1], s[2]))
        elif _straight(s[1:], 0.01 * unit):
            out.append(("line", s[1], s[4]))
        elif out and out[-1][0] == "curve":
            out[-1][1].append(s[1:])
        else:
            out.append(("curve", [s[1:]]))
        i += 1
    # One short arc-like piece in the middle of a free curve belongs to that curve.
    joined = []
    for k, p in enumerate(out):
        beside = [q for q in (out[k - 1] if k else None, out[k + 1] if k + 1 < len(out) else None) if q and q[0] == "curve"]
        if p[0] == "arc" and beside and abs(p[4]) < math.pi / 3:
            p = ("curve", arc_cubics(*p[3], math.atan2(p[1][1] - p[3][1], p[1][0] - p[3][0]), p[4]))
        if p[0] == "curve" and joined and joined[-1][0] == "curve":
            joined[-1][1].extend(p[1])
        else:
            joined.append(p)
    return joined


def _oval(cubics, unit, grid):
    pts = [cubics[0][0]]
    for c in cubics:
        pts += [cubic_point(c, t) for t in (0.25, 0.5, 0.75)] + [c[3]]
    fit = fit_ellipse(pts)
    if not fit:
        return None
    cx, cy, (mx, my), ratio, off = fit
    long = math.hypot(mx, my)
    if ratio < 0.01 or off > max(0.01 * unit, 0.75 * grid) + BULGE_OUT * long or long * ratio < 0.4 * unit:
        return None
    # Where on it the points are, in its own measure (0 at the end of the longer axis).
    at = []
    for x, y in pts:
        u, v = ((x - cx) * mx + (y - cy) * my) / long, ((y - cy) * mx - (x - cx) * my) / long
        at.append((u / long, v / (long * ratio)))
    sweep = _sweep(0.0, 0.0, at)
    if abs(sweep) > 6.2 and math.dist(pts[0], pts[-1]) < 0.02 * unit + grid:
        return ("ellipse", cx, cy, mx, my, ratio, 0.0, 2 * math.pi)
    if abs(sweep) < math.pi / 3 or len(cubics) > 16:
        return None
    a, b = math.atan2(at[0][1], at[0][0]), math.atan2(at[-1][1], at[-1][0])
    return ("ellipse", cx, cy, mx, my, ratio, *((a, b) if sweep > 0 else (b, a)))


def shapes(segs, closed=False, unit=1.0, grid=0.0):
    """What a path is: a list of

    - ("circle", cx, cy, r)
    - ("arc", cx, cy, r, start, end), against the clock, in radians
    - ("ellipse", cx, cy, mx, my, ratio, start, end)
    - ("line", p, q)
    - ("poly", [(x, y, bulge)], closed), lines and arcs in one
    - ("curve", [cubics])

    ``unit``: how long one point is in the path's own measure; ``grid``: how
    far apart its points are, when they were rounded to a printer's dots.
    """
    if len(segs) > 1 and all(s[0] == "C" for s in segs):
        # Curves only: one circle or one ellipse, before looking at parts of it.
        # (A short part of an ellipse looks like a piece of a circle.)
        found = _curved(segs, 0, unit, grid)
        if not found or found[0] < len(segs):
            oval = _oval([s[1:] for s in segs], unit, grid)
            if oval:
                return [oval]
    parts = pieces(segs, unit, grid)
    if not parts:
        return []
    if len(parts) == 1:
        p = parts[0]
        if p[0] == "line" and not closed:
            return [("line", p[1], p[2])]
        if p[0] == "arc":
            _, a, b, (cx, cy, r), sweep = p
            if abs(sweep) > 6.2 and math.dist(a, b) < 0.02 * unit + grid:
                return [("circle", cx, cy, r)]
            s, e = math.atan2(a[1] - cy, a[0] - cx), math.atan2(b[1] - cy, b[0] - cx)
            return [("arc", cx, cy, r, *((s, e) if sweep > 0 else (e, s)))]
        if p[0] == "curve":
            return [_oval(p[1], unit, grid) or p]
    out, run = [], []

    def flush(whole=False):
        if not run:
            return
        if len(run) == 1 and not whole:
            out.extend(shapes([("L", run[0][1], run[0][2])], False, unit, grid) if run[0][0] == "line" else _one_arc(run[0]))
        else:
            points = [(*p[1], math.tan(p[4] / 4) if p[0] == "arc" else 0.0) for p in run]
            if not whole:
                points.append((*run[-1][2], 0.0))
            out.append(("poly", points, whole))
        run.clear()

    for p in parts:
        if p[0] == "curve":
            flush()
            out.append(_oval(p[1], unit, grid) or p)
        else:
            run.append(p)
    flush(whole=closed and len(run) == len(parts))
    return out


def _one_arc(p):
    _, a, b, (cx, cy, r), sweep = p
    s, e = math.atan2(a[1] - cy, a[0] - cx), math.atan2(b[1] - cy, b[0] - cx)
    return [("arc", cx, cy, r, *((s, e) if sweep > 0 else (e, s)))]


def rounded(segs, closed, unit=1.0, grid=0.0, step=math.radians(3)):
    """A path as the points of a polygon with bulges, for filling: its circles
    and arcs exact, other curves in small steps."""
    points = []
    for p in pieces(segs, unit, grid):
        if p[0] == "line":
            points.append((*p[1], 0.0))
        elif p[0] == "arc":
            _, a, b, (cx, cy, r), sweep = p
            n = 1 if abs(sweep) <= math.pi + 1e-6 else 2 if abs(sweep) < 6.2 else 4
            start = math.atan2(a[1] - cy, a[0] - cx)
            for k in range(n):
                at = a if not k else (cx + r * math.cos(start + sweep * k / n), cy + r * math.sin(start + sweep * k / n))
                points.append((*at, math.tan(sweep / n / 4)))
        else:
            for c in p[1]:
                n = 16
                points += [(*cubic_point(c, k / n), 0.0) for k in range(n)]
    if segs and not closed:
        points.append((*segs[-1][-1], 0.0))
    return points
