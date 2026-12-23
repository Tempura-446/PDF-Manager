/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Snapping to the lines of a drawing, so that measurements land exactly on
// the geometry in the file rather than where the mouse happened to be.
//
//   const geometry = fromOperatorList(opList, OPS, view);   // every line and curve that shows on a page
//   const hit = geometry.snap([x, y], tolerance, { from, ortho });
//
// The lines are linework.js's, in PDF user-space points. A curve is looked up
// by the short straight pieces it comes in; the point is then put on the
// curve itself.

import { Grid, NO_START, NO_END, CUT_START, CUT_END, cubicAt, hides, nearestOnSegment, segmentsFromOperatorList } from "./linework.js";
export { MAX_SEGMENTS, segmentsFromOperatorList } from "./linework.js";

const CHUNK = 20000;    // segments indexed between two breathers, when built async
const SAME = 1e-3;      // points this near each other (in PDF points) are the same one

// Which point a click means goes by how near each is, but some are likelier:
// a kind's handicap is how much nearer than a line's end it has to be, in
// twelfths of the tolerance (screen pixels, in the reader).
const HANDICAP = { end: 0, cross: 0.5, cut: 1, center: 1, quad: 1.5, perp: 2, mid: 3, on: 6 };

/** Where segments a-b and c-d cross, or null (parallel, or not within both). */
export function intersection(ax, ay, bx, by, cx, cy, dx, dy) {
  const r = [bx - ax, by - ay], s = [dx - cx, dy - cy];
  const den = r[0] * s[1] - r[1] * s[0];
  if (Math.abs(den) < 1e-12) return null;
  const qp = [cx - ax, cy - ay];
  const t = (qp[0] * s[1] - qp[1] * s[0]) / den, u = (qp[0] * r[1] - qp[1] * r[0]) / den;
  const eps = 1e-9;
  if (t < -eps || t > 1 + eps || u < -eps || u > 1 + eps) return null;
  return [ax + t * r[0], ay + t * r[1]];
}

/** Where two lines, each a point and a direction, cross; null if (almost) parallel. */
function crossing([ax, ay, ux, uy], [bx, by, vx, vy]) {
  const den = ux * vy - uy * vx;
  if (Math.abs(den) < 1e-9) return null;
  const t = ((bx - ax) * vy - (by - ay) * vx) / den;
  return [ax + t * ux, ay + t * uy];
}

/** The point of cubic ``c`` nearest (x, y), from ``t`` on, and the curve's direction there. */
function onCubic(c, x, y, t, lo = 0, hi = 1) {
  for (let step = 0; step < 8; step++) {
    const u = 1 - t, [px, py] = cubicAt(c, t);
    const d = (k) => 3 * (u * u * (c[k + 2] - c[k]) + 2 * u * t * (c[k + 4] - c[k + 2]) + t * t * (c[k + 6] - c[k + 4]));
    const dd = (k) => 6 * (u * (c[k + 4] - 2 * c[k + 2] + c[k]) + t * (c[k + 6] - 2 * c[k + 4] + c[k + 2]));
    const [dx, dy] = [d(0), d(1)], f = (px - x) * dx + (py - y) * dy, g = dx * dx + dy * dy + (px - x) * dd(0) + (py - y) * dd(1);
    const by = g > 0 ? f / g : f / (dx * dx + dy * dy || 1), next = Math.max(lo, Math.min(hi, t - by));
    if (Math.abs(next - t) < 1e-12) return [px, py, dx, dy];
    t = next;
  }
  const u = 1 - t;
  return [...cubicAt(c, t), ...[0, 1].map((k) => 3 * (u * u * (c[k + 2] - c[k]) + 2 * u * t * (c[k + 4] - c[k + 2]) + t * t * (c[k + 6] - c[k + 4])))];
}

/** The geometry of one page, indexed for quick lookups near a point. */
export class Geometry {
  constructor(segments, { index = true } = {}) {
    this.segments = segments;  // flat [x1, y1, x2, y2, ...] (see segmentsFromOperatorList for what comes with it)
    this.count = segments.length / 4;
    this.truncated = !!segments.truncated;
    this.contexts = segments.contexts || null;  // layers
    this.layerOf = segments.layerOf || null;
    this.flags = segments.flags || null;
    this.shapeOf = segments.shapeOf || null;
    this.curves = segments.curves || [];
    this.circles = segments.circles || [];
    this.centers = segments.centers || [];
    this.veils = segments.veils || [];          // covers on layers
    this.order = segments.order || null;
    this.step = segments.step || 0;             // the grid the file's own points are on (0: too fine to matter)
    this.picture = segments.picture || 0;       // how much of the page its pictures cover
    this.scan = !!segments.scan;                // lines found in that picture (see withScan)
    this.tilt = segments.tilt || 0;             // how far a scan is turned, in radians
    this.shown = null;  // per layer chain: shown (null: every line counts)
    this.grid = new Grid();
    this.centerGrid = new Grid();
    this.veilGrid = new Grid(96);
    for (const [k, [{ box: [x0, y0, x1, y1] }]] of this.veils.entries()) for (let x = x0; x < x1 + 96; x += 96) for (let y = y0; y < y1 + 96; y += 96) this.veilGrid.point(k, Math.min(x, x1), Math.min(y, y1));
    this.indexed = 0;
    if (index) this.indexTo(this.count);
  }

  /** Which layers show: ``isVisible(oc)`` says whether content marked with a
   *  pdf.js optional-content object shows (pdf.js's
   *  OptionalContentConfig.isVisible). Lines of hidden layers are then not
   *  snapped to; null: every line counts again. */
  setVisibility(isVisible) {
    this.shown = this.contexts && isVisible ? this.contexts.map((chain) => chain.every((oc) => isVisible(oc))) : null;
  }

  /** Whether segment ``i`` is on a layer that shows. */
  visible(i) { return !this.shown || this.shown[this.layerOf[i]] !== false; }

  /** Whether line ``i`` goes through the point. */
  within(i, [x, y]) {
    const [x1, y1, x2, y2] = this.segment(i), l2 = (x2 - x1) ** 2 + (y2 - y1) ** 2;
    const t = l2 ? Math.max(0, Math.min(1, ((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / l2)) : 0;
    return Math.hypot(x1 + t * (x2 - x1) - x, y1 + t * (y2 - y1) - y) < 0.05;
  }

  /** Whether the point is under a later solid fill, on another layer that shows, on every one of its lines. */
  #veiled(x, y, segs) {
    if (!this.veils.length || !segs.length) return false;
    const over = [...this.veilGrid.within(x, y, x, y)].map((k) => this.veils[k])
      .filter(([region, , layer]) => (!this.shown || this.shown[layer] !== false) && hides(region, x, y));
    return segs.every((i) => over.some(([, before, layer]) => this.order[i] < before && layer !== this.layerOf?.[i]));
  }

  /** Index segments up to ``end``; returns true once all are indexed. */
  indexTo(end) {
    const s = this.segments;
    for (; this.indexed < Math.min(end, this.count); this.indexed++) {
      const i = this.indexed;
      this.grid.line(i, s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3]);
      const center = this.curves[this.shapeOf?.[i]]?.center;  // (of a circle some of which shows)
      if (center >= 0 && !this.centers[center].seen) {
        this.centers[center].seen = true;
        this.centerGrid.point(center, this.centers[center].x, this.centers[center].y);
      }
    }
    return this.indexed >= this.count;
  }

  /** Build the index a chunk at a time, giving the page a chance to draw
   *  between chunks (a dense sheet can have a million lines). */
  static async build(segments, { yieldWith = (fn) => setTimeout(fn, 0) } = {}) {
    const geometry = new Geometry(segments, { index: false });
    while (!geometry.indexTo(geometry.indexed + CHUNK)) await new Promise((r) => yieldWith(r));
    return geometry;
  }

  /** Indices of the segments within ``r`` of (x, y) (by cell, so a few more). */
  near(x, y, r) { return this.grid.within(x - r, y - r, x + r, y + r); }

  /** The best point of the drawing to snap to within ``tol`` of p, or null:
   *  the first of candidates(), as { x, y, kind, dist }. */
  snap(p, tol, options = {}) {
    const best = this.candidates(p, tol, options)[0];
    return best ? { x: best.x, y: best.y, kind: best.kind, dist: best.dist } : null;
  }

  /** The point of segment ``i`` nearest (x, y), on the curve it's a piece of. */
  #onto(i, x, y) {
    const s = this.segments, [qx, qy] = nearestOnSegment(s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3], x, y);
    const c = this.curves[this.shapeOf?.[i]];
    if (!c) return [qx, qy];
    if (c.r) {  // straight in from the pointer, if the arc is there
      const round = (ax, ay) => { const d = Math.hypot(ax - c.cx, ay - c.cy) || 1; return [c.cx + (ax - c.cx) * c.r / d, c.cy + (ay - c.cy) * c.r / d]; };
      const at = round(x, y), [ax, ay] = nearestOnSegment(s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3], ...at);
      return Math.hypot(ax - at[0], ay - at[1]) <= c.sag ? at : round(qx, qy);
    }
    const k = this.flags[i] >> 4;
    return onCubic(c, x, y, (k + 0.5) / 16, k / 16, (k + 1) / 16).slice(0, 2);
  }

  /** The line that touches segment ``i``'s curve nearest (x, y): a point and a direction. */
  #touching(i, x, y) {
    const s = this.segments, c = this.curves[this.shapeOf?.[i]];
    if (!c) return [s[i * 4], s[i * 4 + 1], s[i * 4 + 2] - s[i * 4], s[i * 4 + 3] - s[i * 4 + 1]];
    if (c.r) { const dx = x - c.cx, dy = y - c.cy, d = Math.hypot(dx, dy) || 1; return [c.cx + dx * c.r / d, c.cy + dy * c.r / d, -dy, dx]; }
    return onCubic(c, x, y, ((this.flags[i] >> 4) + 0.5) / 16);
  }

  /** Where the curves of segments i and j cross, given where the segments do. */
  #crossing(i, j, hit) {
    if (!(this.shapeOf?.[i] >= 0) && !(this.shapeOf?.[j] >= 0)) return hit;
    let at = hit;
    for (let step = 0; step < 6; step++) {
      const next = crossing(this.#touching(i, ...at), this.#touching(j, ...at));
      if (!next || !(Math.hypot(next[0] - hit[0], next[1] - hit[1]) < 1)) return hit;
      const moved = Math.hypot(next[0] - at[0], next[1] - at[1]);
      at = next;
      if (moved < 1e-9) break;
    }
    return at;
  }

  /** Every point snap() could choose within ``tol`` of p, best first, each
   *  once: [{ x, y, kind, dist, segs, err }], with ``segs`` the indices of the
   *  lines it's on (to show which line it is) and ``err`` how far off the
   *  point itself may be. The kinds: a line's end ("end"; "cut": where it goes
   *  on out of sight), where two lines cross, a circle's center or quadrant, a
   *  line's middle, the foot of the perpendicular from ``from``, or a point on
   *  a line. The nearest is best, give or take HANDICAP. With ``ortho`` (an
   *  angle in radians, with ``from``): where the locked line from ``from``
   *  crosses a line of the drawing. */
  candidates([px, py], tol, { from = null, ortho = null, enabled = null } = {}) {
    if (this.indexed < this.count || !Number.isFinite(px) || !Number.isFinite(py) || !(tol > 0)) return [];
    const s = this.segments, flags = this.flags, shapeOf = this.shapeOf;
    let ids = [...this.near(px, py, tol)];
    if (this.shown) ids = ids.filter((i) => this.visible(i));
    const allow = (kind) => !enabled || enabled[kind] !== false;
    const allowQuad = !enabled || (enabled.quad !== undefined ? enabled.quad !== false : enabled.center !== false);
    const found = [];
    const consider = (x, y, kind, segs, err = this.step / 2) => {
      const dist = Math.hypot(x - px, y - py);
      if (dist <= tol) found.push({ x, y, kind, dist, segs, err, rank: dist + HANDICAP[kind] * tol / 12 });
    };
    // The lines the pointer is near, nearest first.
    const close = [];
    for (const i of ids) {
      const [ox, oy] = nearestOnSegment(s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3], px, py), dist = Math.hypot(ox - px, oy - py);
      if (dist <= tol + (this.curves[shapeOf?.[i]]?.sag || 0)) close.push([i, dist]);
    }
    close.sort((a, b) => a[1] - b[1]);
    if (ortho !== null && from) {
      // The locked line through ``from``: where does it cross the drawing?
      const far = 1e6, [ux, uy] = [Math.cos(ortho), Math.sin(ortho)];
      for (const [i] of close) {
        const hit = intersection(from[0] - ux * far, from[1] - uy * far, from[0] + ux * far, from[1] + uy * far, s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3]);
        if (!hit) continue;
        const on = shapeOf?.[i] >= 0 ? crossing([from[0], from[1], ux, uy], this.#touching(i, ...hit)) || hit : hit;
        consider(...on, "cross", [i]);
      }
    } else {
      const rounds = new Map();  // the circles near the pointer: each once, with its pieces
      for (const [i] of close) {
        const x1 = s[i * 4], y1 = s[i * 4 + 1], x2 = s[i * 4 + 2], y2 = s[i * 4 + 3], f = flags?.[i] || 0;
        const shape = shapeOf ? shapeOf[i] : -1, curve = this.curves[shape];
        if (allow("end")) {
          if (!(f & NO_START)) consider(x1, y1, f & CUT_START ? "cut" : "end", [i]);
          if (!(f & NO_END)) consider(x2, y2, f & CUT_END ? "cut" : "end", [i]);
        }
        if (allow("mid") && !curve && !(f & (CUT_START | CUT_END))) consider((x1 + x2) / 2, (y1 + y2) / 2, "mid", [i]);
        if (curve?.r) { const list = rounds.get(curve); if (list) list.push(i); else rounds.set(curve, [i]); }
        else if (allow("perp") && from) {
          if (curve) {
            const k = f >> 4, [fx, fy, dx, dy] = onCubic(curve, from[0], from[1], (k + 0.5) / 16, k / 16, (k + 1) / 16);
            if (Math.abs((from[0] - fx) * dx + (from[1] - fy) * dy) < 1e-6 * (dx * dx + dy * dy)) consider(fx, fy, "perp", [i]);
          } else {
            const [fx, fy, t] = nearestOnSegment(x1, y1, x2, y2, from[0], from[1]);
            if (t > 0 && t < 1) consider(fx, fy, "perp", [i]);
          }
        }
        if (allow("on")) consider(...this.#onto(i, px, py), "on", [i]);
      }
      for (const [c, list] of rounds) {
        // (Only where it's drawn: near one of its pieces.)
        const drawn = (x, y, kind) => {
          const i = list.find((k) => { const [qx, qy] = nearestOnSegment(s[k * 4], s[k * 4 + 1], s[k * 4 + 2], s[k * 4 + 3], x, y); return Math.hypot(qx - x, qy - y) <= c.sag + 1e-3; });
          if (i !== undefined) consider(x, y, kind, [i]);
        };
        if (allowQuad) for (const [ux, uy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) drawn(c.cx + ux * c.r, c.cy + uy * c.r, "quad");
        const d = from && Math.hypot(from[0] - c.cx, from[1] - c.cy);
        if (allow("perp") && d > SAME) for (const way of [1, -1]) drawn(c.cx + way * (from[0] - c.cx) * c.r / d, c.cy + way * (from[1] - c.cy) * c.r / d, "perp");
      }
      if (allow("cross")) {
        const some = close.slice(0, 60);  // on a dense sheet, the nearest lines only
        for (let a = 0; a < some.length; a++) {
          const i = some[a][0];
          for (let b = a + 1; b < some.length; b++) {
            const j = some[b][0];
            if (shapeOf && shapeOf[i] >= 0 && shapeOf[i] === shapeOf[j]) continue;  // the same curve
            const hit = intersection(s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3], s[j * 4], s[j * 4 + 1], s[j * 4 + 2], s[j * 4 + 3]);
            if (hit) consider(...this.#crossing(i, j, hit), "cross", [i, j]);
          }
        }
      }
      if (allow("center")) {
        for (const k of this.centerGrid.within(px - tol, py - tol, px + tol, py + tol)) {
          const c = this.centers[k];
          if (!this.shown || this.shown[c.layer] !== false) consider(c.x, c.y, "center", [], c.err);
        }
      }
    }
    found.sort((a, b) => a.rank - b.rank);
    // The same spot found more than once (two lines ending there): once, with all its lines.
    const out = [];
    for (const { x, y, kind, dist, segs, err } of found) {
      const same = out.find((o) => Math.abs(o.x - x) < SAME && Math.abs(o.y - y) < SAME);
      if (same) { for (const i of segs) if (!same.segs.includes(i)) same.segs.push(i); continue; }
      if (out.length < 40) out.push({ x, y, kind, dist, segs: [...segs], err });
    }
    if (this.veils.length) return out.filter((c) => !this.#veiled(c.x, c.y, c.segs));
    return out;
  }

  /** Segment ``i`` as [x1, y1, x2, y2]. */
  segment(i) { const s = this.segments; return [s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3]]; }
}

/** Whether a click that took ``cands[index]`` may have meant another point:
 *  one less than ``slack`` further from the pointer. Points on a line in
 *  between don't count against an end, a crossing or a center (there is
 *  always one). { n, gap, least }: how many there are with it, and how far
 *  the furthest and the nearest are from it; or null. */
export function doubt(cands, index, slack) {
  const taken = cands[index];
  if (!taken) return null;
  const strong = { on: 0, perp: 1, mid: 1 }, rank = (c) => strong[c.kind] ?? 2;
  let n = 1, gap = 0, least = Infinity;
  for (const c of cands) {
    if (c === taken || c.dist > taken.dist + slack || rank(c) < rank(taken)) continue;
    const apart = Math.hypot(c.x - taken.x, c.y - taken.y);
    if (apart < SAME) continue;
    n++;
    gap = Math.max(gap, apart);
    least = Math.min(least, apart);
  }
  return n > 1 ? { n, gap, least } : null;
}

/** The marked-content sequences of a page's operator list, in order: for
 *  each, the chain of pdf.js optional-content objects it's inside. With
 *  ``skipXObjects``, the /OC of an XObject (pdf.js opens one just before
 *  drawing it) isn't a sequence of its own: the text layer, which has a
 *  span for every /BMC and /BDC of the content, has none for those. */
export function markedContent({ fnArray, argsArray }, OPS, skipXObjects) {
  const drawsXObject = new Set([OPS.paintFormXObjectBegin, OPS.beginGroup, OPS.paintImageXObject, OPS.paintInlineImageXObject,
    OPS.paintImageMaskXObject, OPS.paintImageXObjectRepeat, OPS.paintImageMaskXObjectRepeat, OPS.paintSolidColorImageMask,
    OPS.paintInlineImageXObjectGroup, OPS.paintImageMaskXObjectGroup].filter((n) => typeof n === "number"));
  const seq = [], stack = [];
  let chain = [];
  for (let i = 0; i < (fnArray?.length || 0); i++) {
    const fn = fnArray[i];
    if (fn === OPS.beginMarkedContentProps || fn === OPS.beginMarkedContent) {
      stack.push(chain);
      const oc = fn === OPS.beginMarkedContentProps && argsArray[i]?.[0] === "OC";
      if (oc) chain = [...chain, argsArray[i][1]];
      if (!(skipXObjects && oc && drawsXObject.has(fnArray[i + 1]))) seq.push(chain);
    } else if (fn === OPS.endMarkedContent) chain = stack.pop() || [];
  }
  return seq;
}

/** The lines of a page, ready to snap to; ``view`` is the page's own box. */
export function fromOperatorList(opList, OPS, view = null) {
  return new Geometry(segmentsFromOperatorList(opList, OPS, view));
}

/** The same page with the lines found in its picture as well (``lines``: flat
 *  [x1, y1, x2, y2, ...]; ``off``: how far off they may be; scanlines.py). */
export function withScan(geometry, { lines, off }) {
  const out = geometry.segments, n = lines.length / 4;
  out.flags ||= []; out.shapeOf ||= [];
  for (let i = 0; i < n; i++) {
    out.push(lines[i * 4], lines[i * 4 + 1], lines[i * 4 + 2], lines[i * 4 + 3]);
    out.flags.push(0); out.shapeOf.push(-1);
    out.layerOf?.push(0); out.order?.push(Infinity);
  }
  // How far the sheet was turned on the scanner: what most of its flat and
  // upright lines say, by length.
  const turns = [];
  for (let i = 0; i < n; i++) {
    const dx = lines[i * 4 + 2] - lines[i * 4], dy = lines[i * 4 + 3] - lines[i * 4 + 1], a = Math.atan2(dy, dx), t = a - Math.round(a / (Math.PI / 2)) * Math.PI / 2;
    if (Math.abs(t) < 0.06) turns.push([t, Math.hypot(dx, dy)]);
  }
  turns.sort((p, q) => p[0] - q[0]);
  let left = turns.reduce((sum, [, w]) => sum + w, 0) / 2;
  out.tilt = turns.find(([, w]) => (left -= w) <= 0)?.[0] || 0;
  out.scan = true;
  out.step = Math.max(out.step || 0, 2 * off);  // (each end may be ``off`` off)
  for (const c of out.centers || []) c.seen = false;
  return Geometry.build(out);
}

/** Like fromOperatorList, but without freezing the page while it works. */
export function buildFromOperatorList(opList, OPS, view = null) {
  return Geometry.build(segmentsFromOperatorList(opList, OPS, view));
}
