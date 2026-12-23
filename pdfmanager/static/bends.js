/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Measuring along the curves of a drawing: when two points of a path or an
// area are on the same circle or arc, the line between them goes round it.
//
// The bend of such a line is one number, as in DXF: the tangent of a quarter
// of its turn, above 0 when it goes round counterclockwise (in the page's own
// coordinates, y up), 0 for a straight line. A measurement keeps the bends
// with the two places they're between ([x1, y1, x2, y2, bend]), so its points
// can come, go and move without keeping count of which is which.

const same = (p, x, y) => p[0] === x && p[1] === y;

/** How far a line with ``bend`` turns, in radians (above 0: counterclockwise). */
export const turnOf = (bend) => 4 * Math.atan(bend);

/** The circle a bent line from ``a`` to ``b`` is on. */
export function circleOf(a, b, bend) {
  const dx = b[0] - a[0], dy = b[1] - a[1], k = (1 / bend - bend) / 4;  // how far the center is from the middle, per chord
  return { cx: (a[0] + b[0]) / 2 - dy * k, cy: (a[1] + b[1]) / 2 + dx * k, r: Math.hypot(dx, dy) * (1 + bend * bend) / (4 * Math.abs(bend)) };
}

export function lengthOf(a, b, bend = 0) {
  const chord = Math.hypot(b[0] - a[0], b[1] - a[1]);
  return bend ? chord * (1 + bend * bend) * Math.atan(Math.abs(bend)) / Math.abs(bend) : chord;
}

/** The area between a bent line and the straight one, above 0 where it adds to a counterclockwise shape. */
export function swell(a, b, bend = 0) {
  if (!bend) return 0;
  const { r } = circleOf(a, b, bend), turn = turnOf(bend);
  return r * r * (turn - Math.sin(turn)) / 2;
}

/** The bend kept in ``arcs`` for the line from ``a`` to ``b``; undefined if none is. */
export function bendOf(arcs, a, b) {
  for (let i = (arcs?.length || 0) - 1; i >= 0; i--) {
    const [x1, y1, x2, y2, bend] = arcs[i];
    if (same(a, x1, y1) && same(b, x2, y2)) return bend;
    if (same(a, x2, y2) && same(b, x1, y1)) return -bend;
  }
  return undefined;
}

/** The bends of a run of points (or of a closed one), one for each line; null when all are straight. */
export function bendsOf(arcs, points, closed = false) {
  if (!arcs?.length) return null;
  const n = closed ? points.length : points.length - 1, bends = [];
  for (let i = 0; i < n; i++) bends.push(bendOf(arcs, points[i], points[(i + 1) % points.length]) || 0);
  return bends.some(Boolean) ? bends : null;
}

/** The same shape in short straight lines, ``step`` radians at most to each:
 *  its points, each with the number of the line it's on as a third value. */
export function flatten(points, bends, closed = false, step = Math.PI / 36) {
  const out = [], n = closed ? points.length : points.length - 1;
  for (let i = 0; i < n; i++) {
    const a = points[i], b = points[(i + 1) % points.length], bend = bends?.[i] || 0;
    out.push([a[0], a[1], i]);
    if (!bend) continue;
    const { cx, cy } = circleOf(a, b, bend), turn = turnOf(bend), pieces = Math.max(2, Math.ceil(Math.abs(turn) / step));
    for (let k = 1; k < pieces; k++) {
      const c = Math.cos(turn * k / pieces), s = Math.sin(turn * k / pieces);
      out.push([cx + (a[0] - cx) * c - (a[1] - cy) * s, cy + (a[0] - cx) * s + (a[1] - cy) * c, i]);
    }
  }
  if (!closed && points.length) out.push([...points.at(-1), Math.max(0, n - 1)]);
  return out;
}

/** An SVG path through ``screen`` (the points on screen), bent as the page's
 *  points are; ``mirrored``: the screen's y runs the other way than the page's. */
export function svgPath(screen, bends, closed = false, mirrored = true) {
  if (!screen.length) return "";
  let d = `M${screen[0][0]} ${screen[0][1]}`;
  for (let i = 1; i < screen.length + (closed ? 1 : 0); i++) {
    const a = screen[i - 1], b = screen[i % screen.length], bend = bends?.[i - 1] || 0;
    if (!bend) { if (i < screen.length) d += `L${b[0]} ${b[1]}`; continue; }
    const { r } = circleOf(a, b, bend);
    d += `A${r} ${r} 0 ${Math.abs(bend) > 1 ? 1 : 0} ${(bend > 0) !== mirrored ? 1 : 0} ${b[0]} ${b[1]}`;
  }
  return d + (closed ? "Z" : "");
}

const round = (angle) => ((angle % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);

/** The straight pieces each circle of the drawing comes in: [segment, ...] by circle, worked out once. */
function piecesOf(geometry) {
  if (!geometry.pieces) {
    geometry.pieces = new Map();
    for (let i = 0; i < geometry.count; i++) {
      const curve = geometry.curves[geometry.shapeOf?.[i]];
      if (!curve?.r) continue;
      const list = geometry.pieces.get(curve);
      if (list) list.push(i); else geometry.pieces.set(curve, [i]);
    }
  }
  return geometry.pieces;
}

const away = ([x1, y1, x2, y2], x, y) => {
  const dx = x2 - x1, dy = y2 - y1, l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / l2)) : 0;
  return Math.hypot(x1 + t * dx - x, y1 + t * dy - y);
};

/** How to go from ``a`` to ``b`` in the drawing (a Geometry of snap.js): the
 *  bend of the circle both are on, where it's drawn between them; 0:
 *  straight. Of two ways round, the shorter one, but never back over
 *  ``beside`` ([{ cx, cy, r, way }]: the bent lines before and after it). */
export function follow(geometry, a, b, beside = []) {
  const chord = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (!geometry?.circles?.length || !(chord > 0.05)) return 0;
  const slack = 0.02 + (geometry.step || 0);
  const alike = (c, d) => { const off = 0.05 + slack + (c.err || 0) + (d.err || 0); return Math.hypot(c.cx - d.cx, c.cy - d.cy) <= off && Math.abs(c.r - d.r) <= off; };
  const offOf = (c, p) => Math.abs(Math.hypot(p[0] - c.cx, p[1] - c.cy) - c.r);
  // (``off``: how far the drawing's own points are off the circle. A point on
  // one of its short lines, such as where a frame cuts it off, is up to ``sag`` inside it.)
  const fits = (c, p) => { const d = Math.hypot(p[0] - c.cx, p[1] - c.cy) - c.r, most = slack + (c.off || 0); return d <= most && -d <= most + (c.sag || 0); };
  const near = geometry.circles.filter((c) => fits(c, a) && fits(c, b));
  if (!near.length) return 0;
  const pieces = piecesOf(geometry), ways = [];
  near.sort((c, d) => offOf(c, a) + offOf(c, b) - offOf(d, a) - offOf(d, b));
  for (const c of near.slice(0, 40)) {
    // All of the drawing that is on this circle: an arc is often in parts.
    const parts = geometry.circles.filter((d) => d === c || alike(c, d))
      .flatMap((d) => (pieces.get(d) || []).filter((i) => geometry.visible(i)).map((i) => ({ line: geometry.segment(i), reach: slack + (d.sag || 0) + (d.off || 0) })));
    const drawn = (x, y) => parts.some(({ line, reach }) => away(line, x, y) <= reach);
    if (!drawn(...a) || !drawn(...b)) continue;  // (both where it's drawn)
    const from = Math.atan2(a[1] - c.cy, a[0] - c.cx), left = round(Math.atan2(b[1] - c.cy, b[0] - c.cx) - from);
    const taken = beside.find((o) => alike(o, c))?.way;
    for (const way of [1, -1]) {
      if (taken && taken !== way) continue;
      const turn = way > 0 ? left : 2 * Math.PI - left;
      if (!(turn > 1e-4) || turn > 6.2) continue;
      const n = Math.max(6, Math.min(48, Math.ceil(turn / (Math.PI / 24))));
      let there = 0;
      for (let k = 0; k < n; k++) {
        const at = from + way * turn * (k + 0.5) / n;
        if (drawn(c.cx + c.r * Math.cos(at), c.cy + c.r * Math.sin(at))) there++;
      }
      // (Half of it is enough: a round wall goes on across its windows.)
      if (there >= n / 2) ways.push({ way, turn, r: c.r });
    }
    if (ways.length) break;  // the circle they're best on
  }
  if (!ways.length) return 0;
  const { way, turn, r } = ways.sort((p, q) => p.turn - q.turn)[0];
  // The straight line is in the drawing too (the foot of a round window): that one, then.
  if (!beside.length && r * (1 - Math.cos(Math.min(turn, Math.PI) / 2)) > 2 * slack) {
    const ux = (b[0] - a[0]) / chord, uy = (b[1] - a[1]) / chord;
    const straight = (x, y) => [...geometry.near(x, y, slack)].some((i) => {
      if (geometry.curves[geometry.shapeOf?.[i]] || !geometry.visible(i)) return false;
      const line = geometry.segment(i), dx = line[2] - line[0], dy = line[3] - line[1];
      return Math.abs(dx * uy - dy * ux) <= 0.02 * Math.hypot(dx, dy) && away(line, x, y) <= slack;
    });
    if ([0.06, 0.2, 0.35, 0.5, 0.65, 0.8, 0.94].every((t) => straight(a[0] + t * chord * ux, a[1] + t * chord * uy))) return 0;
  }
  return way * Math.tan(turn / 4);
}

/** The middle of a bent line. */
export function middle(a, b, bend = 0) {
  return [(a[0] + b[0]) / 2 + (b[1] - a[1]) / 2 * bend, (a[1] + b[1]) / 2 - (b[0] - a[0]) / 2 * bend];
}
