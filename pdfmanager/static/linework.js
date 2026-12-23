/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// The lines of a drawing that show on the page, and the circle or curve each
// belongs to, read from pdf.js's operator list (its list of a page's drawing
// steps). snap.js finds the points to measure from in them.
//
// Coordinates are PDF user-space points. In the operator list every path is
// a flat array of draw ops (0 moveTo x y, 1 lineTo x y, 2 curveTo x1 y1 x2 y2
// x y, 3 quadTo cx cy x y, 4 closePath), in the user space current at that
// point of the content stream.
//
// What doesn't show is left out: what's outside the frames (clipping paths)
// a line is drawn in, lines under a later solid fill, white on blank paper,
// anything fully see-through, and what is drawn only as a mask.

const CURVE_STEPS = 16;  // a curve is looked up as this many straight pieces (snap.js then goes by the curve itself)
const FRAME_STEPS = 48;  // ... and as this many where it is a frame, or covers what's under it
const CELL = 24;         // cell size of the lookup grids, in points (1/3 in)
const EDGE = 0.02;       // on the edge of a frame or a cover: this near to it, in points
const PT_PER_IN = 72;
const WORK = 40_000_000; // steps to spend on frames of odd shapes, and on covers; then they count by their box, or not at all
export const MAX_SEGMENTS = 2_000_000;  // past this a sheet is read only so far (memory)

// Bits of ``flags`` for each segment.
export const NO_START = 1, NO_END = 2;    // not a line's end: a joint within a curve
export const CUT_START = 4, CUT_END = 8;  // the line goes on from here, out of sight
const PIECE = 4;                          // the bits from here up: which piece of its curve it is

/** m1 then m2, as pdf.js composes transforms (p -> m1(m2(p))). */
function compose(m1, m2) {
  return [
    m1[0] * m2[0] + m1[2] * m2[1], m1[1] * m2[0] + m1[3] * m2[1],
    m1[0] * m2[2] + m1[2] * m2[3], m1[1] * m2[2] + m1[3] * m2[3],
    m1[0] * m2[4] + m1[2] * m2[5] + m1[4], m1[1] * m2[4] + m1[3] * m2[5] + m1[5],
  ];
}
function apply(m, x, y) { return [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]]; }

/** Things by the cells of a grid they pass through. */
export class Grid {
  constructor(size = CELL) { this.size = size; this.cells = new Map(); }

  put(cx, cy, i) {
    const key = cx * 1048576 + cy, list = this.cells.get(key);
    if (list) list.push(i); else this.cells.set(key, [i]);
  }

  point(i, x, y) { this.put(Math.floor(x / this.size), Math.floor(y / this.size), i); }

  /** Put ``i`` in every cell the line passes through (a supercover walk). */
  line(i, x1, y1, x2, y2) {
    const s = this.size;
    let cx = Math.floor(x1 / s), cy = Math.floor(y1 / s);
    const ex = Math.floor(x2 / s), ey = Math.floor(y2 / s), dx = x2 - x1, dy = y2 - y1;
    const stepX = Math.sign(dx), stepY = Math.sign(dy);
    let tMaxX = dx ? ((stepX > 0 ? (cx + 1) * s : cx * s) - x1) / dx : Infinity;
    let tMaxY = dy ? ((stepY > 0 ? (cy + 1) * s : cy * s) - y1) / dy : Infinity;
    const tDeltaX = dx ? Math.abs(s / dx) : Infinity, tDeltaY = dy ? Math.abs(s / dy) : Infinity;
    for (let guard = 0; guard < 100000; guard++) {
      this.put(cx, cy, i);
      if (cx === ex && cy === ey) break;
      if (tMaxX < tMaxY) { cx += stepX; tMaxX += tDeltaX; } else { cy += stepY; tMaxY += tDeltaY; }
      if ((stepX > 0 ? cx > ex : cx < ex) && (stepY > 0 ? cy > ey : cy < ey)) break;
    }
  }

  /** What is in the cells a box touches. */
  within(x0, y0, x1, y1) {
    const found = new Set(), s = this.size;
    for (let cx = Math.floor(x0 / s); cx <= Math.floor(x1 / s); cx++) {
      for (let cy = Math.floor(y0 / s); cy <= Math.floor(y1 / s); cy++) {
        const list = this.cells.get(cx * 1048576 + cy);
        if (list) for (const i of list) found.add(i);
      }
    }
    return found;
  }
}

// ---- frames and covers --------------------------------------------------------
// A region is { box: [x0, y0, x1, y1], shapes: [...] }: what's within the box
// and within every shape. Frames (clips) and covers (solid fills) are both.

/** The outlines a path makes, as rings [x, y, x, y, ...]. */
function rings(path, m) {
  const out = [];
  let ring = null, x = 0, y = 0;
  for (let i = 0; i < path.length;) {
    const op = path[i++];
    if (op === 0) { [x, y] = apply(m, path[i++], path[i++]); ring = [x, y]; out.push(ring); continue; }
    if (op === 4) { if (ring) { x = ring[0]; y = ring[1]; } continue; }
    if (!ring || op > 3) return out;
    if (op === 1) { [x, y] = apply(m, path[i++], path[i++]); ring.push(x, y); continue; }
    const p = [];
    for (let k = 0; k < (op === 2 ? 3 : 2); k++) p.push(apply(m, path[i++], path[i++]));
    if (op === 3) p.splice(0, 1, [x + (p[0][0] - x) * 2 / 3, y + (p[0][1] - y) * 2 / 3], [p[1][0] + (p[0][0] - p[1][0]) * 2 / 3, p[1][1] + (p[0][1] - p[1][1]) * 2 / 3]);
    const c = [x, y, ...p.flat()];
    for (let k = 1; k <= FRAME_STEPS; k++) ring.push(...cubicAt(c, k / FRAME_STEPS));
    [x, y] = p[2];
  }
  return out;
}

const meet = (a, b) => [Math.max(a[0], b[0]), Math.max(a[1], b[1]), Math.min(a[2], b[2]), Math.min(a[3], b[3])];
const isEmpty = (b) => !(b[2] > b[0] && b[3] > b[1]);

/** Whether a ring is a box standing square to the page. */
function isBox(r) {
  const n = r.length / 2 - (r.length > 8 && Math.abs(r[0] - r.at(-2)) < 1e-6 && Math.abs(r[1] - r.at(-1)) < 1e-6 ? 1 : 0);
  if (n !== 4) return false;
  for (let k = 0; k < 4; k++) {
    const j = (k + 1) % 4, dx = Math.abs(r[j * 2] - r[k * 2]), dy = Math.abs(r[j * 2 + 1] - r[k * 2 + 1]);
    if (Math.min(dx, dy) > 1e-3) return false;
  }
  return Math.abs(r[0] - r[4]) > 1e-3 || Math.abs(r[1] - r[5]) > 1e-3;
}

/** ``region`` narrowed to a path's inside. */
function narrow(region, path, m, evenOdd) {
  const list = rings(path, m).filter((r) => r.length >= 6);
  let b = [Infinity, Infinity, -Infinity, -Infinity];
  for (const r of list) {
    for (let k = 0; k < r.length; k += 2) {
      if (r[k] < b[0]) b[0] = r[k];
      if (r[k] > b[2]) b[2] = r[k];
      if (r[k + 1] < b[1]) b[1] = r[k + 1];
      if (r[k + 1] > b[3]) b[3] = r[k + 1];
    }
  }
  if (!Number.isFinite(b[0] + b[1] + b[2] + b[3])) b = [0, 0, 0, 0];  // nothing at all
  const box = meet(region.box, b);
  if (isEmpty(box) || (list.length === 1 && isBox(list[0]))) return { box, shapes: region.shapes };
  // The outline's edges, by the bands across the page they pass through.
  const edges = [];
  for (const r of list) for (let k = 0, n = r.length; k < n; k += 2) edges.push(r[k], r[k + 1], r[(k + 2) % n], r[(k + 3) % n]);
  const count = edges.length / 4, bands = Array.from({ length: Math.max(1, Math.min(512, count >> 2)) }, () => []);
  const h = (b[3] - b[1]) / bands.length || 1, band = (y) => Math.max(0, Math.min(bands.length - 1, Math.floor((y - b[1]) / h)));
  for (let k = 0; k < count; k++) {
    const lo = band(Math.min(edges[k * 4 + 1], edges[k * 4 + 3])), hi = band(Math.max(edges[k * 4 + 1], edges[k * 4 + 3]));
    for (let q = lo; q <= hi; q++) bands[q].push(k);
  }
  return { box, shapes: [...region.shapes, { edges, bands, band, evenOdd }] };
}

function isInside(shape, x, y) {
  const e = shape.edges;
  let wind = 0;
  for (const k of shape.bands[shape.band(y)]) {
    const y1 = e[k * 4 + 1], y2 = e[k * 4 + 3];
    if ((y1 > y) === (y2 > y)) continue;
    if (e[k * 4] + (y - y1) / (y2 - y1) * (e[k * 4 + 2] - e[k * 4]) > x) wind += shape.evenOdd ? 1 : y2 > y1 ? 1 : -1;
  }
  return shape.evenOdd ? wind % 2 !== 0 : wind !== 0;
}

function isOnEdge(shape, x, y) {
  const e = shape.edges;
  for (const k of shape.bands[shape.band(y)]) {
    const ax = e[k * 4], ay = e[k * 4 + 1], bx = e[k * 4 + 2], by = e[k * 4 + 3];
    if ((ax < x - EDGE && bx < x - EDGE) || (ax > x + EDGE && bx > x + EDGE) || (ay < y - EDGE && by < y - EDGE) || (ay > y + EDGE && by > y + EDGE)) continue;
    const [nx, ny] = nearestOnSegment(ax, ay, bx, by, x, y);
    if ((nx - x) ** 2 + (ny - y) ** 2 < EDGE * EDGE) return true;
  }
  return false;
}

/** Whether a cover hides a point: it's well inside, not on the edge. */
export function hides(region, x, y) {
  const b = region.box;
  if (!(x > b[0] + EDGE && x < b[2] - EDGE && y > b[1] + EDGE && y < b[3] - EDGE)) return false;
  return region.shapes.every((shape) => isInside(shape, x, y) && !isOnEdge(shape, x, y));
}

/** The parts of a line within a region, as [from, to] along it (0..1). A line
 *  along the edge counts as in (a frame), or as out (``strict``: a cover).
 *  Null once ``work`` (steps left) has run out and the region isn't a box. */
function partsWithin(region, x1, y1, x2, y2, strict, work) {
  const b = region.box, least = strict ? EDGE : -EDGE;
  let from = 0, to = 1;
  for (let side = 0; side < 4; side++) {
    const d1 = side === 0 ? x1 - b[0] : side === 1 ? b[2] - x1 : side === 2 ? y1 - b[1] : b[3] - y1;
    const d2 = side === 0 ? x2 - b[0] : side === 1 ? b[2] - x2 : side === 2 ? y2 - b[1] : b[3] - y2;
    if (d1 >= least && d2 >= least) continue;
    if (d1 <= Math.max(0, least) && d2 <= Math.max(0, least)) return [];
    if (d1 >= 0 && d2 >= 0) continue;
    if (d1 < 0) from = Math.max(from, d1 / (d1 - d2)); else to = Math.min(to, d1 / (d1 - d2));
  }
  if (to - from < 1e-9) return [];
  let parts = [[from, to]];
  for (const shape of region.shapes) {
    if (work.left < 0) { if (strict) return null; break; }
    const e = shape.edges, dx = x2 - x1, dy = y2 - y1, next = [];
    const lo = shape.band(Math.min(y1, y2)), hi = shape.band(Math.max(y1, y2));
    const cuts = [];
    for (let q = lo; q <= hi; q++) {
      work.left -= shape.bands[q].length;
      for (const k of shape.bands[q]) {
        const ex = e[k * 4 + 2] - e[k * 4], ey = e[k * 4 + 3] - e[k * 4 + 1], den = dx * ey - dy * ex;
        if (Math.abs(den) < 1e-12) continue;
        const px = e[k * 4] - x1, py = e[k * 4 + 1] - y1, t = (px * ey - py * ex) / den, u = (px * dy - py * dx) / den;
        if (u >= -1e-9 && u <= 1 + 1e-9 && t > 0 && t < 1) cuts.push(t);
      }
    }
    cuts.sort((p, q) => p - q);
    for (const [a, z] of parts) {
      const at = [a, ...cuts.filter((t) => t > a + 1e-9 && t < z - 1e-9), z];
      for (let k = 1; k < at.length; k++) {
        if (at[k] - at[k - 1] < 1e-9) continue;
        const t = (at[k] + at[k - 1]) / 2, x = x1 + t * dx, y = y1 + t * dy;
        work.left -= shape.bands[shape.band(y)].length;
        if (strict ? isInside(shape, x, y) && !isOnEdge(shape, x, y) : isInside(shape, x, y) || isOnEdge(shape, x, y)) {
          if (next.length && at[k - 1] - next.at(-1)[1] < 1e-9) next.at(-1)[1] = at[k]; else next.push([at[k - 1], at[k]]);
        }
      }
    }
    parts = next;
    if (!parts.length) break;
  }
  return parts;
}

// ---- curves and circles -------------------------------------------------------
/** The point of a cubic curve [x0, y0, ... x3, y3] at ``t``. */
export function cubicAt(c, t) {
  const u = 1 - t, a = u * u * u, b = 3 * u * u * t, d = 3 * u * t * t, e = t * t * t;
  return [a * c[0] + b * c[2] + d * c[4] + e * c[6], a * c[1] + b * c[3] + d * c[5] + e * c[7]];
}

/** The point on segment a-b nearest p, and where along it (0..1). */
export function nearestOnSegment(ax, ay, bx, by, px, py) {
  const dx = bx - ax, dy = by - ay, len2 = dx * dx + dy * dy;
  if (len2 === 0) return [ax, ay, 0];
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2));
  return [ax + t * dx, ay + t * dy, t];
}

/** The circle that fits points [x, y, ...] best (least squares), with how far
 *  the worst of them is off it; null if they are on a line. */
export function fitCircle(p, from = 0, to = p.length) {
  const n = (to - from) / 2;
  if (n < 3) return null;
  let mx = 0, my = 0;
  for (let i = from; i < to; i += 2) { mx += p[i]; my += p[i + 1]; }
  mx /= n; my /= n;
  let xx = 0, yy = 0, xy = 0, xz = 0, yz = 0, zz = 0;
  for (let i = from; i < to; i += 2) {
    const x = p[i] - mx, y = p[i + 1] - my, z = x * x + y * y;
    xx += x * x; yy += y * y; xy += x * y; xz += x * z; yz += y * z; zz += z;
  }
  const det = 2 * (xx * yy - xy * xy);
  if (!(Math.abs(det) > 1e-9 * zz * zz)) return null;
  let cx = (xz * yy - yz * xy) / det, cy = (yz * xx - xz * xy) / det, r = Math.sqrt(cx * cx + cy * cy + zz / n);
  // That leans a little on short arcs: a few steps towards the least distance.
  for (let step = 0; step < 4; step++) {
    let sx = 0, sy = 0, sr = 0, ux = 0, uy = 0, uu = 0, vv = 0, uv = 0;
    for (let i = from; i < to; i += 2) {
      const x = p[i] - mx - cx, y = p[i + 1] - my - cy, d = Math.hypot(x, y) || 1, u = x / d, v = y / d, off = d - r;
      sx += u * off; sy += v * off; sr += off; ux += u; uy += v; uu += u * u; vv += v * v; uv += u * v;
    }
    const a = uu - ux * ux / n, b = uv - ux * uy / n, c = vv - uy * uy / n, e = sx - ux * sr / n, f = sy - uy * sr / n, d = a * c - b * b;
    if (!(Math.abs(d) > 1e-12)) break;
    const hx = (e * c - f * b) / d, hy = (f * a - e * b) / d;
    cx += hx; cy += hy; r += (sr - ux * hx - uy * hy) / n;
    if (Math.abs(hx) + Math.abs(hy) < 1e-10) break;
  }
  let off = 0;
  for (let i = from; i < to; i += 2) off = Math.max(off, Math.abs(Math.hypot(p[i] - mx - cx, p[i + 1] - my - cy) - r));
  return Number.isFinite(r) && r < 1e5 ? { cx: cx + mx, cy: cy + my, r, off } : null;
}

/** How far round ``c`` the points go, in radians (against the clock: +). */
function sweepOf(c, p, from, to) {
  let sum = 0;
  for (let i = from + 2; i < to; i += 2) {
    const ax = p[i - 2] - c.cx, ay = p[i - 1] - c.cy, bx = p[i] - c.cx, by = p[i + 1] - c.cy;
    sum += Math.atan2(ax * by - ay * bx, ax * bx + ay * by);
  }
  return sum;
}

/** The grid of a printer (300 to 1,200 dots an inch, and such) that the ends
 *  of the lines are on, though written with decimals: how far apart, or 0.
 *  Only a printer's: that every wall stands on a quarter inch says how the
 *  house was drawn, not how exactly the file has it. */
function printerGrid(out) {
  const count = out.length / 4, every = Math.max(1, Math.floor(count / 1500)), axes = [new Set(), new Set()];
  for (let i = 0; i < count; i += every) {
    if (out.shapeOf[i] >= 0) continue;
    for (const [end, q] of [[NO_START | CUT_START, 0], [NO_END | CUT_END, 2]]) {
      if (out.flags[i] & end) continue;
      for (const k of [0, 1]) axes[k].add(Math.round(out[i * 4 + q + k] * 1e4) / 1e4);
    }
  }
  if (Math.min(axes[0].size, axes[1].size) < 10 || axes[0].size + axes[1].size < 40) return 0;
  const fits = (g) => axes.every((values) => {
    let c = 0, s = 0, near = 0;  // where in a step they are, on the whole
    for (const v of values) { const t = v / g * 2 * Math.PI; c += Math.cos(t); s += Math.sin(t); }
    const middle = Math.atan2(s, c) / (2 * Math.PI) * g;
    for (const v of values) if (Math.abs(v - middle - Math.round((v - middle) / g) * g) < 0.0075) near++;
    return near >= values.size * 0.85;
  });
  for (const dots of [150, 200, 300, 360, 400, 600, 720, 1200]) {
    const g = PT_PER_IN / dots;
    if (fits(g) && ![2, 3, 5].some((n) => fits(g * n))) return g;
  }
  return 0;
}

/** How coarse the grid is that a path's coordinates are on, in points of the
 *  page: many CAD programs write whole numbers of 1/600 in. 0: none to see. */
function gridOf(path, m) {
  let places = 0, seen = 0;
  for (let i = 0; i < path.length && seen < 12;) {
    const n = [2, 2, 6, 4, 0][path[i++]];
    if (n === undefined) return 0;
    for (let k = 0; k < n; k++, seen++) {
      const v = path[i++];
      while (places < 3 && Math.abs(v * 10 ** places - Math.round(v * 10 ** places)) > 3e-7 * Math.abs(v) * 10 ** places + 1e-6) places++;
    }
  }
  if (places > 2 || seen < 4) return 0;
  const step = Math.sqrt(Math.abs(m[0] * m[3] - m[1] * m[2])) / 10 ** places;
  return step <= 0.3 ? step : 0;  // (more is a drawing that happens to be on whole numbers)
}

// ---- reading a page -------------------------------------------------------------
const isWhite = (hex) => typeof hex === "string" && /^#f[a-f]f[a-f]f[a-f]$/i.test(hex);

/** The straight segments a drawing's paths make, as a flat array
 *  [x1, y1, x2, y2, ...], from a pdf.js operator list; ``view`` is the page's
 *  own box. Text is left out; filled shapes count, since walls are often
 *  drawn as filled strips. With it:
 *
 *  ``flags[i]``: see NO_START ... above. ``curves`` and ``shapeOf[i]``: the
 *  circle ({ cx, cy, r, ... }) or cubic curve ([x0, y0, ... y3]) segment i is
 *  a piece of (-1: a straight line). ``circles``: those circles, each with
 *  ``full``, ``err`` (how far off its centre may be), ``off`` (how far off it
 *  the drawing's own points are) and ``sag`` (how far its pieces run inside it). ``centers``: [{ x, y, err, layer }], which a curve
 *  names as ``center``. ``step``: the grid the file's points are on (0: too
 *  fine to matter).
 *
 *  Layers: a path drawn inside optional content (pdf.js gives a
 *  ``/OC ... BDC``, and an XObject with /OC, as beginMarkedContentProps
 *  "OC" with the group, up to its endMarkedContent) belongs to it. Then
 *  ``out.contexts`` lists the layer chains the paths are in (each an array
 *  of pdf.js optional-content objects, outermost first; [] for no layer)
 *  and ``out.layerOf[i]`` is segment i's index in it (see
 *  Geometry.setVisibility). Both are null for a page without layers. A cover
 *  on a layer hides lines only while the layer shows: such covers are in
 *  ``veils`` ([region, before, layer]), and hide the segments whose
 *  ``order[i]`` is less than ``before``. */
export function segmentsFromOperatorList({ fnArray, argsArray }, OPS, view = null) {
  const out = Object.assign([], { truncated: false, contexts: null, layerOf: null, flags: [], shapeOf: [], curves: [], circles: [], centers: [], step: 0, veils: [], order: null, picture: 0 });
  if (!fnArray || !argsArray || typeof OPS?.constructPath !== "number") return out;  // not the pdf.js we know
  const reader = new Reader(out, view);
  // Marked content: the layer chain open at each level (an index into contexts).
  const marks = [], contexts = [[]];
  const ops = new Map();
  const on = (name, fn) => { if (typeof OPS[name] === "number") ops.set(OPS[name], fn); };
  on("save", () => reader.save());
  on("restore", () => reader.restore());
  on("transform", (args) => reader.set({ m: compose(reader.gs.m, args) }));
  on("paintFormXObjectBegin", (args) => { reader.save(); if (args?.[0]) reader.set({ m: compose(reader.gs.m, args[0]) }); if (args?.[1]) reader.frame(args[1]); });
  on("paintFormXObjectEnd", () => reader.restore());
  on("beginGroup", (args) => reader.group(args?.[0] || {}));
  on("endGroup", () => reader.groupEnd());
  on("beginMarkedContentProps", (args) => {
    marks.push(reader.layer);
    if (args?.[0] === "OC") { contexts.push([...contexts[reader.layer], args[1]]); reader.layer = contexts.length - 1; out.layerOf ||= new Array(out.length / 4).fill(0); }
  });
  on("beginMarkedContent", () => marks.push(reader.layer));
  on("endMarkedContent", () => { if (marks.length) reader.layer = marks.pop(); });
  on("clip", () => { reader.clipping = "nonzero"; });
  on("eoClip", () => { reader.clipping = "evenodd"; });
  on("setGState", (args) => { for (const [k, v] of args?.[0] || []) reader.look(k, v); });
  on("setStrokeRGBColor", (args) => reader.set({ strokeWhite: isWhite(args?.[0]), strokeClear: false }));
  on("setFillRGBColor", (args) => reader.set({ fillWhite: isWhite(args?.[0]), fillClear: false, solid: true }));
  on("setStrokeColorN", () => reader.set({ strokeWhite: false, strokeClear: false }));
  on("setFillColorN", () => reader.set({ fillWhite: false, fillClear: false, solid: false }));
  on("setStrokeTransparent", () => reader.set({ strokeClear: true }));
  on("setFillTransparent", () => reader.set({ fillClear: true, solid: false }));
  for (const name of ["paintImageXObject", "paintInlineImageXObject", "paintImageMaskXObject", "paintSolidColorImageMask"]) on(name, () => { reader.ink([0, 0, 1, 1]); reader.picture(); });
  on("shadingFill", () => reader.ink(null));
  const paints = new Map();
  for (const [name, stroke, fill] of [["stroke", 1], ["closeStroke", 1], ["fill", 0, "nonzero"], ["eoFill", 0, "evenodd"], ["fillStroke", 1, "nonzero"],
    ["eoFillStroke", 1, "evenodd"], ["closeFillStroke", 1, "nonzero"], ["closeEOFillStroke", 1, "evenodd"]]) if (typeof OPS[name] === "number") paints.set(OPS[name], [!!stroke, fill]);
  on("constructPath", (args) => { const path = args?.[1]?.[0], how = paints.get(args?.[0]); reader.path(path?.length ? path : null, how?.[0], how?.[1]); });
  for (let i = 0; i < fnArray.length && !out.truncated; i++) ops.get(fnArray[i])?.(argsArray[i]);
  reader.finish();
  if (out.layerOf) out.contexts = contexts;
  return out;
}

class Reader {
  constructor(out, view) {
    this.out = out;
    this.layer = 0;
    this.gs = { m: [1, 0, 0, 1, 0, 0], clip: { box: view ? [Math.min(view[0], view[2]), Math.min(view[1], view[3]), Math.max(view[0], view[2]), Math.max(view[1], view[3])] : [-1e7, -1e7, 1e7, 1e7], shapes: [] },
      strokeWhite: false, strokeClear: false, fillWhite: false, fillClear: false, solid: true, strokeAlpha: 1, fillAlpha: 1, normal: true, veiled: false };
    this.sheet = view ? this.gs.clip.box : null;
    this.stack = [];
    this.masks = 0;         // groups deep in something drawn only as a mask
    this.clipping = null;   // the next path is a frame
    this.inked = new Set(); // cells of the page with something other than white on them
    this.covers = [];       // solid fills: [region, segments before it, layer]
    this.grids = [];        // the grids the paths are on
    this.work = { left: WORK };
    this.chain = null;
  }

  save() { this.stack.push(this.gs); }
  restore() { if (this.stack.length) this.gs = this.stack.pop(); }
  set(changes) { this.gs = { ...this.gs, ...changes }; }

  look(key, value) {
    if (key === "CA") this.set({ strokeAlpha: value });
    else if (key === "ca") this.set({ fillAlpha: value });
    else if (key === "BM") this.set({ normal: !value || /^(normal|source-over|compatible)$/i.test(value) });
    else if (key === "SMask") this.set({ veiled: !!value });
  }

  frame(b) { this.set({ clip: narrow(this.gs.clip, [0, b[0], b[1], 1, b[2], b[1], 1, b[2], b[3], 1, b[0], b[3], 4], this.gs.m, false) }); }

  group({ matrix, bbox, smask }) {
    this.save();
    if (smask || this.masks) this.masks++;
    const { m } = this.gs, seen = this.gs;
    if (bbox) { if (matrix) this.set({ m: compose(m, matrix) }); this.frame(bbox); }
    this.set({ m, strokeAlpha: 1, fillAlpha: 1, normal: true, veiled: seen.veiled || seen.fillAlpha < 1 || !seen.normal });
  }

  groupEnd() { if (this.masks) this.masks--; this.restore(); }

  /** How much of the page its pictures cover (most of it: a scan, which may be
   *  in strips or layers). */
  picture() {
    const [a, b, c, d, e, f] = this.gs.m, page = this.sheet, box = [0, 0, 0, 0];
    if (!page) return;
    for (const [k, p, q, o] of [[0, a, c, e], [1, b, d, f]]) {
      const all = [o, o + p, o + q, o + p + q];
      box[k] = Math.max(page[k], Math.min(...all)); box[k + 2] = Math.min(page[k + 2], Math.max(...all));
    }
    const share = Math.max(0, box[2] - box[0]) * Math.max(0, box[3] - box[1]) / ((page[2] - page[0]) * (page[3] - page[1]) || 1);
    this.out.picture += share;
  }

  /** The cells of a box, in turn (every one of them, up to a big page's). */
  * #cells(b) {
    if (isEmpty(b)) return;
    for (let x = Math.floor(b[0] / CELL); x <= Math.floor(b[2] / CELL); x++) {
      for (let y = Math.floor(b[1] / CELL); y <= Math.floor(b[3] / CELL); y++) yield x * 1048576 + y;
    }
  }

  #boxOf(path, m) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < path.length;) {
      const n = [2, 2, 6, 4, 0][path[i++]];
      if (n === undefined) break;
      for (let k = 0; k < n; k += 2) {
        const [x, y] = apply(m, path[i++], path[i++]);
        x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      }
    }
    return meet(this.gs.clip.box, [x0 - 0.1, y0 - 0.1, x1 + 0.1, y1 + 0.1]);
  }

  /** Something other than white is painted in ``unit`` (null: all of the frame). */
  ink(unit) {
    if (this.masks || !(this.gs.fillAlpha > 0)) return;
    const b = unit ? this.#boxOf([0, 0, 0, 1, 1, 0, 1, 1, 1, 1, 0, 1], this.gs.m) : this.gs.clip.box;
    if (b[2] - b[0] < 1e5) for (const c of this.#cells(b)) this.inked.add(c);
  }

  /** A path is painted (``stroke``, ``fill``: its rule), or is a frame, or both. */
  path(path, stroke, fill) {
    const gs = this.gs, rule = this.clipping;
    this.clipping = null;
    if (path && (stroke || fill) && !this.masks) {
      let line = stroke && gs.strokeAlpha > 0 && !gs.strokeClear, area = fill && gs.fillAlpha > 0 && !gs.fillClear;
      const covers = area && gs.solid && gs.fillAlpha >= 1 && gs.normal && !gs.veiled, white = area && gs.fillWhite;
      const box = (line && gs.strokeWhite) || area ? this.#boxOf(path, gs.m) : null;
      if ((line && gs.strokeWhite) || white) {  // white shows only on something else
        let on = false;
        for (const c of this.#cells(box)) if (this.inked.has(c)) { on = true; break; }
        if (!on) { if (gs.strokeWhite) line = false; if (white) area = false; }
      }
      if (fill && gs.fillAlpha > 0 && !white && !gs.fillClear) for (const c of this.#cells(box)) this.inked.add(c);
      if (covers && box[2] - box[0] > 0.5 && box[3] - box[1] > 0.5 && this.out.length) this.covers.push([narrow(gs.clip, path, gs.m, fill === "evenodd"), this.out.length / 4, this.layer]);
      if ((line || area) && !isEmpty(box || gs.clip.box)) this.#lines(path);
    }
    if (rule) this.set({ clip: path ? narrow(gs.clip, path, gs.m, rule === "evenodd") : { box: [0, 0, 0, 0], shapes: [] } });
  }

  #lines(path) {
    const m = this.gs.m;
    const grid = gridOf(path, m);
    if (this.grids.length < 20000) this.grids.push(grid);
    let x = 0, y = 0, sx = 0, sy = 0;
    const line = (nx, ny) => {
      if (Number.isFinite(nx) && Number.isFinite(ny)) this.#piece(x, y, nx, ny, null, grid);
      x = nx; y = ny;
    };
    for (let i = 0; i < path.length;) {
      const op = path[i++];
      if (op === 0) { [x, y] = apply(m, path[i++], path[i++]); sx = x; sy = y; }
      else if (op === 1) line(...apply(m, path[i++], path[i++]));
      else if (op === 2 || op === 3) {
        let a = apply(m, path[i++], path[i++]), b = op === 2 ? apply(m, path[i++], path[i++]) : null;
        const [nx, ny] = apply(m, path[i++], path[i++]);
        if (!b) { b = [nx + (a[0] - nx) * 2 / 3, ny + (a[1] - ny) * 2 / 3]; a = [x + (a[0] - x) * 2 / 3, y + (a[1] - y) * 2 / 3]; }
        const c = [x, y, ...a, ...b, nx, ny], len = Math.hypot(nx - x, ny - y);
        const off = ([px, py]) => { const [qx, qy] = nearestOnSegment(x, y, nx, ny, px, py); return Math.hypot(px - qx, py - qy); };
        if (!c.every(Number.isFinite)) { x = nx; y = ny; }
        else if (len > 0 && off(a) < 1e-3 && off(b) < 1e-3) line(nx, ny);  // straight after all
        else { this.#piece(x, y, nx, ny, c, grid); x = nx; y = ny; }
      } else if (op === 4) { if (x !== sx || y !== sy) line(sx, sy); }
      else return;  // not a path we understand: keep what we have
      if (this.out.truncated) return;
    }
  }

  /** The next line or curve (``c``) of a run; the segments of it that show. */
  #piece(x1, y1, x2, y2, c, grid) {
    let run = this.chain;
    if (!c && x1 === x2 && y1 === y2) return;
    if (!run || run.layer !== this.layer || Math.abs(run.pts.at(-2) - x1) > 2e-3 || Math.abs(run.pts.at(-1) - y1) > 2e-3) {
      this.#closeRun();
      run = this.chain = { layer: this.layer, grid: 0, pts: [x1, y1], first: [], curve: [], curves: 0 };
    }
    run.grid = Math.max(run.grid, Math.min(grid, 0.15));
    run.first.push(this.out.length / 4);
    if (c) {
      const shape = this.out.curves.push(c) - 1;
      run.curve.push(shape);
      run.curves++;
      let px = x1, py = y1;
      for (let k = 1; k <= CURVE_STEPS; k++) {
        const [qx, qy] = k === CURVE_STEPS ? [x2, y2] : cubicAt(c, k / CURVE_STEPS);
        this.#emit(px, py, qx, qy, (k > 1 ? NO_START : 0) | (k < CURVE_STEPS ? NO_END : 0) | ((k - 1) << PIECE), shape);
        px = qx; py = qy;
      }
    } else {
      run.curve.push(-1);
      this.#emit(x1, y1, x2, y2, 0, -1);
    }
    run.pts.push(x2, y2);
  }

  #emit(x1, y1, x2, y2, flags, shape) {
    const parts = partsWithin(this.gs.clip, x1, y1, x2, y2, false, this.work);
    for (const [a, z] of parts) this.#keep(x1, y1, x2, y2, a, z, flags, shape, this.layer);
  }

  /** Keep the part from ``a`` to ``z`` of a line. */
  #keep(x1, y1, x2, y2, a, z, flags, shape, layer) {
    const out = this.out, dx = x2 - x1, dy = y2 - y1;
    if (out.length >= MAX_SEGMENTS * 4) { out.truncated = true; return; }
    out.push(a > 0 ? x1 + a * dx : x1, a > 0 ? y1 + a * dy : y1, z < 1 ? x1 + z * dx : x2, z < 1 ? y1 + z * dy : y2);
    out.flags.push((a > 0 ? (flags & ~NO_START) | CUT_START : flags) & (z < 1 ? ~NO_END : ~0) | (z < 1 ? CUT_END : 0));
    out.shapeOf.push(shape);
    if (out.layerOf) out.layerOf.push(layer);
  }

  // ---- circles in a run of lines and curves
  #closeRun() {
    const run = this.chain;
    this.chain = null;
    if (!run || (!run.curves && run.first.length < 5)) return;
    run.first.push(this.out.length / 4);
    const n = run.curve.length, p = run.pts;
    let round = 0;
    for (let i = 0; i < n;) {
      const end = run.curve[i] >= 0 ? this.#arcFrom(run, i) : this.#sidesFrom(run, i);
      if (end > i) { round++; i = end; } else i++;
    }
    // An oval: four curves that make a closed shape, the same turned half round.
    if (round || run.curves !== 4 || n !== 4 || Math.hypot(p[8] - p[0], p[9] - p[1]) > 2e-3) return;
    const x = (p[0] + p[4]) / 2, y = (p[1] + p[5]) / 2, tol = 0.01 + run.grid, c = run.curve.map((k) => this.out.curves[k]);
    for (let k = 0; k < 2; k++) for (let q = 0; q < 8; q += 2) if (Math.hypot(c[k][q] + c[k + 2][q] - 2 * x, c[k][q + 1] + c[k + 2][q + 1] - 2 * y) > 2 * tol) return;
    const id = this.out.centers.push({ x, y, err: run.grid / 2, layer: run.layer }) - 1;
    for (const k of c) k.center = id;
  }

  /** The curves from the ``i``th on that go round one circle. */
  #arcFrom(run, i) {
    const pts = [], check = [], n = run.curve.length;
    let best = null, end = i, len = 0;
    for (let j = i; j < n && j - i < 400 && run.curve[j] >= 0; j++) {
      const c = this.out.curves[run.curve[j]];
      if (j === i) pts.push(c[0], c[1]);
      const at = pts.length;
      pts.push(...cubicAt(c, 0.5), c[6], c[7]);
      check.push(...cubicAt(c, 0.25), ...cubicAt(c, 0.75));
      const fit = fitCircle(pts), tol = Math.max(0.01, 0.75 * run.grid);
      // (Four curves to a circle bulge out of it by up to 0.03% in between.)
      if (!fit || fit.off > tol + 1e-5 * fit.r || !within(fit, check, tol + 3.5e-4 * fit.r)) { pts.length = at; break; }
      best = fit; end = j + 1; len = pts.length;
    }
    if (!best) return i;
    const piece = Math.abs(sweepOf(best, pts, 0, len)) / (end - i) / CURVE_STEPS;
    return this.#circle(run, i, end, best, pts, len, 0.01 + best.r * (3.5e-4 + 1.2 * (1 - Math.cos(piece / 2)))) ? end : i;
  }

  /** The straight lines from the ``i``th on that are the sides of one circle:
   *  short, turning the same way by about as much each time. */
  #sidesFrom(run, i) {
    const p = run.pts, n = run.curve.length;
    const side = (k) => { const dx = p[k * 2 + 2] - p[k * 2], dy = p[k * 2 + 3] - p[k * 2 + 1]; return [dx, dy, Math.hypot(dx, dy)]; };
    let [ax, ay, al] = side(i), j = i + 1, way = 0;
    for (; j < n && run.curve[j] < 0; j++) {
      const [bx, by, bl] = side(j), turn = Math.atan2(ax * by - ay * bx, ax * bx + ay * by), loose = 1.5 * run.grid / Math.min(al, bl);
      if (Math.abs(turn) > 0.47 + loose || (Math.abs(turn) < 0.005 && !loose)) break;
      if (way ? turn * way < -loose : Math.abs(turn) < loose) { if (way) break; } else way ||= Math.sign(turn);
      if (j > i + 1 && bl > 2.2 * al) break;
      const last = bl * 2.2 < al;
      [ax, ay, al] = [bx, by, bl];
      if (last) { j++; break; }
    }
    const fits = (c) => c && c.off <= Math.max(0.01, 0.75 * run.grid) + 1e-4 * c.r;
    const ok = (k) => { const c = k - i >= 5 ? fitCircle(p, i * 2, k * 2 + 2) : null; return fits(c) ? c : null; };
    // (Going half round or more, all of it may be a little rougher: points rounded more than their digits show.)
    const all = j - i >= 5 ? fitCircle(p, i * 2, j * 2 + 2) : null;
    let end = j, best = fits(all) || (all && all.off < Math.min(0.1, 0.004 * all.r) && Math.abs(sweepOf(all, p, i * 2, j * 2 + 2)) > 3) ? all : null;
    if (!best) {  // the longest part of it that does
      let lo = i + 5, hi = j - 1;
      while (lo <= hi) { const mid = (lo + hi) >> 1, c = ok(mid); if (c) { best = c; end = mid; lo = mid + 1; } else hi = mid - 1; }
    }
    if (!best) return i;
    const pts = p.slice(i * 2, end * 2 + 2);
    let longest = 0;
    for (let k = i; k < end; k++) longest = Math.max(longest, side(k)[2]);
    return this.#circle(run, i, end, best, pts, pts.length, best.r - Math.sqrt(Math.max(0, best.r * best.r - longest * longest / 4)) + 0.01) ? end : i;
  }

  /** Note that pieces ``i`` up to ``end`` of a run go round a circle, if it
   *  can be told well enough. */
  #circle(run, i, end, fit, pts, len, sag) {
    const { out } = this, { cx, cy, r } = fit, sweep = Math.abs(sweepOf(fit, pts, 0, len));
    const closed = sweep > 6.2 && Math.hypot(pts[0] - pts[len - 2], pts[1] - pts[len - 1]) < 0.02 + run.grid;
    const sides = run.curve[i] < 0, off = Math.max(2e-4, run.grid / 2, sides ? fit.off : 0), bend = 1 - Math.cos(Math.min(sweep, Math.PI) / 2);
    const err = closed ? off / 2 : off / bend;  // how far a point off by ``off`` puts the centre off
    if (r < (closed ? 0.4 : 2) || r * bend < 8 * Math.max(off, sides ? 0.01 : 0) || err > Math.max(0.5, r / 100) || (sides && !closed && sweep < 0.7)) return false;
    const center = out.centers.push({ x: cx, y: cy, err, layer: run.layer }) - 1;
    const circle = { cx, cy, r, full: closed, err, off: Math.max(off, fit.off || 0), sag, layer: run.layer, center };
    out.circles.push(circle);
    const id = out.curves.push(circle) - 1;
    for (let k = i; k < end; k++) {
      const a = run.first[k], z = run.first[k + 1];
      for (let q = a; q < z; q++) out.shapeOf[q] = id;
      if (z > a) {
        if ((k > i || closed) && !(out.flags[a] & CUT_START)) out.flags[a] |= NO_START;
        if ((k < end - 1 || closed) && !(out.flags[z - 1] & CUT_END)) out.flags[z - 1] |= NO_END;
      }
    }
    return true;
  }

  // ---- what covers what
  finish() {
    this.#closeRun();
    const { out } = this, grids = this.grids.sort((a, b) => a - b);
    out.step = grids.length >= 50 ? grids[Math.floor(grids.length / 10)] : 0;
    if (out.step < 0.03) out.step = printerGrid(out) || out.step;
    const count = out.length / 4, covers = this.covers.filter(([region]) => !isEmpty(region.box));
    if (!covers.length || out.truncated) return;
    const own = (layer, i) => !layer || layer === (out.layerOf?.[i] || 0);
    out.veils = covers.filter(([, , layer]) => layer);
    const grid = new Grid(), order = [], gone = new Uint8Array(count);  // (``order``: for the pieces made here, which line each was)
    for (let i = 0; i < count; i++) grid.line(i, out[i * 4], out[i * 4 + 1], out[i * 4 + 2], out[i * 4 + 3]);
    const dropped = new Set();
    this.work.left = WORK;
    for (const [region, before, layer] of covers) {
      if (this.work.left < 0) break;
      const ids = grid.within(...region.box);
      this.work.left -= ids.size;
      for (const i of ids) {
        const was = i < count ? i : order[i - count];
        if (was >= before || (i < count ? gone[i] : dropped.has(i)) || !own(layer, i)) continue;
        const [x1, y1, x2, y2] = [out[i * 4], out[i * 4 + 1], out[i * 4 + 2], out[i * 4 + 3]];
        const under = partsWithin(region, x1, y1, x2, y2, true, this.work);
        if (!under?.length) continue;
        if (i < count) gone[i] = 1; else dropped.add(i);
        const least = 0.05 / (Math.hypot(x2 - x1, y2 - y1) || 1);
        let from = 0;
        for (const [a, z] of [...under, [1, 1]]) {
          if (a - from > least) {
            const k = out.length / 4;
            this.#keep(x1, y1, x2, y2, from, a, out.flags[i], out.shapeOf[i], out.layerOf?.[i]);
            if (out.truncated) return;
            order.push(was);
            grid.line(k, out[k * 4], out[k * 4 + 1], out[k * 4 + 2], out[k * 4 + 3]);
          }
          from = z;
        }
      }
    }
    // Close the gaps.
    let to = 0;
    if (out.veils.length) out.order = [];
    for (let i = 0; i < out.length / 4; i++) {
      if (i < count ? gone[i] : dropped.has(i)) continue;
      out.order?.push(i < count ? i : order[i - count]);
      if (to !== i) {
        for (let k = 0; k < 4; k++) out[to * 4 + k] = out[i * 4 + k];
        out.flags[to] = out.flags[i];
        out.shapeOf[to] = out.shapeOf[i];
        if (out.layerOf) out.layerOf[to] = out.layerOf[i];
      }
      to++;
    }
    out.length = to * 4;
    for (const list of [out.flags, out.shapeOf, out.layerOf]) if (list) list.length = to;
  }
}

/** Whether every one of the points is within ``tol`` of the circle. */
function within(c, p, tol) {
  for (let i = 0; i < p.length; i += 2) if (Math.abs(Math.hypot(p[i] - c.cx, p[i + 1] - c.cy) - c.r) > tol) return false;
  return true;
}
