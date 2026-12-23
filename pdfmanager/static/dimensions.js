/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// The dimensions written on a drawing, the lines they belong to, and the
// scale they agree on (docs/superpowers/specs/2026-12-23-measuring-right-scale-design.md).
// Real length over paper length is the same for every dimension drawn to
// scale, so they vote: what is typed over, or crossed by chance, falls away.
import { Grid } from "./linework.js";
import { findScale, longFractions, nearestScale } from "./measure.js";

const PT_PER_IN = 72, MM_PER_IN = 25.4;

// ---- text ---------------------------------------------------------------------
/** The strings on a page: [{str, at: [x, y] (its middle), dir: [ux, uy], w, h}],
 *  from pdf.js's text content and annotations (AutoCAD puts its SHX
 *  lettering, which is drawn as lines, in hidden notes). Pieces of one line
 *  are put together. */
export function textsOf(content, annotations = []) {
  const items = [];
  for (const it of content?.items || []) {
    if (!it.str?.trim() || !it.transform) continue;
    const [a, b, c, d, x, y] = it.transform, len = Math.hypot(a, b), h = Math.hypot(c, d) || it.height;
    if (!(len > 0) || !(h > 0)) continue;
    items.push({ str: it.str, x, y, u: [a / len, b / len], w: it.width, h });
  }
  const used = new Uint8Array(items.length), out = [], grid = new Grid(48);
  items.forEach((it, i) => grid.point(i, it.x, it.y));
  const next = (it) => {  // the piece that goes on where this one ends
    const ex = it.x + it.u[0] * it.w, ey = it.y + it.u[1] * it.w, r = it.h * 1.2;
    let best = -1, least = Infinity;
    for (const k of grid.within(ex - r, ey - r, ex + r, ey + r)) {
      const q = items[k];
      if (used[k] || q === it || q.u[0] * it.u[0] + q.u[1] * it.u[1] < 0.999) continue;
      const along = (q.x - ex) * it.u[0] + (q.y - ey) * it.u[1], off = Math.abs((q.y - ey) * it.u[0] - (q.x - ex) * it.u[1]);
      if (along > -0.3 * it.h && along < 0.7 * it.h && off < 0.45 * it.h && along < least) { best = k; least = along; }
    }
    return best;
  };
  const starts = items.map((_, i) => i), follows = new Uint8Array(items.length);
  for (const i of starts) { const k = next(items[i]); if (k >= 0) follows[k] = 1; }
  for (const first of [...starts.filter((i) => !follows[i]), ...starts]) {
    if (used[first]) continue;
    used[first] = 1;
    const it = items[first];
    let str = it.str, last = it, h = it.h;
    for (let guard = 0; guard < 40; guard++) {
      const k = next(last);
      if (k < 0) break;
      used[k] = 1;
      const q = items[k], gap = (q.x - last.x) * it.u[0] + (q.y - last.y) * it.u[1] - last.w;
      str += (gap > 0.12 * it.h && !/\s$/.test(str) ? " " : "") + q.str;
      last = q;
      h = Math.max(h, q.h);
    }
    const w = (last.x - it.x) * it.u[0] + (last.y - it.y) * it.u[1] + last.w;
    out.push({ str: str.trim(), dir: it.u, w, h, at: [it.x + it.u[0] * w / 2 - it.u[1] * h * 0.36, it.y + it.u[1] * w / 2 + it.u[0] * h * 0.36] });
  }
  for (const note of annotations || []) {
    if (!/SHX/i.test(note.titleObj?.str || note.title || "")) continue;
    const str = (note.contentsObj?.str || note.contents || "").trim(), r = note.rect;
    if (!str || !r) continue;
    const w = Math.abs(r[2] - r[0]), h = Math.abs(r[3] - r[1]), up = h > w && str.length > 1;
    out.push({ str, dir: up ? [0, 1] : [1, 0], w: up ? h : w, h: up ? w : h, at: [(r[0] + r[2]) / 2, (r[1] + r[3]) / 2] });
  }
  return out;
}

/** The real length a string says: {inches, units ("ft" or "m"), about (how
 *  far off its rounding may leave it, in inches), bare (no unit: ``inches``
 *  is then as if it were millimetres)}; null when it's no length. */
export function writtenLength(text) {
  const t = longFractions(text).trim().replace(/[’‘′]/g, "'").replace(/[”“″]|''/g, '"').replace(/^[(±~]\s*|\s*(?:\)|\+\/-|±|TYP\.?|CLR\.?)$/gi, "").trim();
  let m = /^(\d{1,4})\s*'(?:\s*[-–]?\s*(\d{1,2}(?!\d*\/))?(?:\s*[-–]?\s*(\d{1,2})\/(\d{1,3}))?\s*"?)?$/.exec(t);
  if (m) {
    const inches = +m[1] * 12 + +(m[2] || 0) + (m[3] ? m[3] / m[4] : 0);
    return inches > 0 && +(m[2] || 0) < 12 && (!m[3] || +m[3] < +m[4]) ? { inches, units: "ft", about: Math.max(0.03, m[4] ? 0.52 / m[4] : 0.26) } : null;
  }
  m = /^(?:(\d{1,3})(?:\s*[-–]?\s*(\d{1,2})\/(\d{1,3}))?|(\d{1,2})\/(\d{1,3}))\s*"$/.exec(t);
  if (m) {
    const inches = m[1] ? +m[1] + (m[2] ? m[2] / m[3] : 0) : m[4] / m[5];
    return inches > 0 && Number.isFinite(inches) ? { inches, units: "ft", about: Math.min(0.26, inches / 50) } : null;
  }
  m = /^(\d{1,4}\.\d{1,3})\s*(['"])$/.exec(t);
  if (m) return { inches: +m[1] * (m[2] === "'" ? 12 : 1), units: "ft", about: (m[2] === "'" ? 6 : 0.5) / 10 ** (m[1].length - m[1].indexOf(".") - 1) };
  m = /^(\d{1,3}(?:[ .,]\d{3})+|\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\.?$/i.exec(t);
  if (!m) return null;
  const unit = m[2]?.toLowerCase(), thousands = /^\d{1,3}(?:[ .,]\d{3})+$/.test(m[1]);
  if (unit === "m" || (!unit && thousands)) {  // (3.500 m and 3 500 mm are the same)
    const metres = thousands ? +m[1].replace(/[ .,]/g, "") / 1000 : +m[1].replace(",", ".");
    return metres > 0 ? { inches: metres * 1000 / MM_PER_IN, units: "m", about: 5.1 / MM_PER_IN, ...(unit ? {} : { bare: true }) } : null;
  }
  const value = +m[1].replace(",", "."), fine = value % 5 ? 0.6 : 2.6;  // (whole millimetres, or rounded to fives)
  if (!(value > 0) || (!unit && value < 10 && !/[.,]/.test(m[1]))) return null;
  if (!unit && /^0\d/.test(m[1])) return null;  // a sheet number
  return { inches: value * (unit === "cm" ? 10 : 1) / MM_PER_IN, units: "m", about: (unit === "cm" ? 5.1 : fine) / MM_PER_IN,
    ...(unit ? {} : { bare: true, places: (m[1].split(/[.,]/)[1] || "").length }) };
}

// ---- the line of a dimension ----------------------------------------------------
/** What a dimension written there can measure: [{len, a, b, sure}], in points
 *  of the page. The line runs along the text, beside it or broken by it; its
 *  ends are where other lines cross it, about as far to either side
 *  (``sure``: how many of its ends are crossed; a line often runs on a little
 *  past the marks). */
export function spansAt(geometry, { at: [cx, cy], dir: [ux, uy], w, h }) {
  const nx = -uy, ny = ux, reach = 2.6 * h, side = w / 2 + 3 * h, S = geometry.segments;
  const loose = geometry.scan ? 2 * geometry.step : 0;  // (what is one line on a scan may be a little off itself)
  const box = (s0, s1, o0, o1) => {  // around a strip along the text
    const xs = [], ys = [];
    for (const s of [s0, s1]) for (const o of [o0, o1]) { xs.push(cx + ux * s + nx * o); ys.push(cy + uy * s + ny * o); }
    return geometry.grid.within(Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys));
  };
  const along = (i) => {  // a line in the text's own directions: [s, offset, s, offset]
    const x1 = S[i * 4] - cx, y1 = S[i * 4 + 1] - cy, x2 = S[i * 4 + 2] - cx, y2 = S[i * 4 + 3] - cy;
    return [x1 * ux + y1 * uy, x1 * nx + y1 * ny, x2 * ux + y2 * uy, x2 * nx + y2 * ny];
  };
  const rows = [];  // lines along the text, by how far beside it
  for (const i of box(-side, side, -reach, reach)) {
    const [s1, o1, s2, o2] = along(i), len = Math.abs(s2 - s1);
    if (len < h * 0.4 || Math.abs(o2 - o1) > 0.006 * len + 0.02 + loose) continue;
    const o = (o1 + o2) / 2;
    if (Math.abs(o) > reach || Math.min(s1, s2) > side || Math.max(s1, s2) < -side) continue;
    let row = rows.find((r) => Math.abs(r.o - o) < 0.15 + loose);
    if (!row) rows.push(row = { o, parts: [] });
    row.parts.push([Math.min(s1, s2), Math.max(s1, s2)]);
  }
  const spans = [];
  for (const { o, parts } of rows.slice(0, 24)) {
    // From the text's middle outwards; the text itself may stand in a gap.
    let lo = Infinity, hi = -Infinity;
    for (const [p, q] of parts) if (p <= 0 && q >= 0) { lo = Math.min(lo, p); hi = Math.max(hi, q); }
    if (lo > hi) {
      const left = parts.filter(([, q]) => q < 0).sort((p, q) => q[1] - p[1])[0], right = parts.filter(([p]) => p > 0).sort((p, q) => p[0] - q[0])[0];
      if (!left || !right || right[0] - left[1] > w + 4 * h) continue;
      lo = left[0]; hi = right[1];
    }
    for (let k = 0; k < 6; k++) {  // pieces that go on
      const more = parts.filter(([p, q]) => (p < lo && q >= lo - 0.5) || (q > hi && p <= hi + 0.5));
      if (!more.length) break;
      for (const [p, q] of more) { lo = Math.min(lo, p); hi = Math.max(hi, q); }
    }
    const marks = [], arrow = 1.5 * h;  // (a line may stop where its solid arrowhead starts)
    for (const i of box(lo - arrow, hi + arrow, o - 1, o + 1)) {
      const [s1, o1, s2, o2] = along(i), len = Math.hypot(s2 - s1, o2 - o1), rise = Math.abs(o2 - o1);
      if (len < 1 || rise < 0.35 * len) continue;
      const t = (o - o1) / (o2 - o1), s = s1 + t * (s2 - s1);
      if (t * len < -1 || (t - 1) * len > 1 || s < lo - arrow || s > hi + arrow) continue;
      marks.push(s);
    }
    const near = (list, end) => {
      const kept = [];
      for (const s of list) if (!kept.some((k) => Math.abs(k - s) < 0.02)) kept.push(s);
      kept.length = Math.min(kept.length, 8);
      if (kept.every((k) => Math.abs(k - end) > 0.02)) kept.push(end);  // where the line itself stops
      return kept;
    };
    const before = near(marks.filter((s) => s < 0).sort((p, q) => q - p), lo), after = near(marks.filter((s) => s > 0).sort((p, q) => p - q), hi);
    const crossed = (s) => (marks.some((k) => Math.abs(k - s) < 0.02) ? 1 : 0);
    for (const p of before) {
      for (const q of after) {
        const len = q - p;
        if (len < w * 0.8 || Math.abs(p + q) / 2 > Math.max(1.5 * h, 0.04 * len)) continue;
        spans.push({ len, sure: crossed(p) + crossed(q), a: [cx + ux * p + nx * o, cy + uy * p + ny * o], b: [cx + ux * q + nx * o, cy + uy * q + ny * o] });
      }
    }
  }
  return spans;
}

/** Every written dimension that has a line: [{str, inches, units, about, bare, at, spans}]. */
export function dimensionsOf(texts, geometry) {
  const out = [], c = Math.cos(geometry.tilt || 0), s = Math.sin(geometry.tilt || 0);
  for (const text of texts) {
    if (text.str.length > 24 || !/\d/.test(text.str)) continue;
    const real = writtenLength(text.str);
    if (!real) continue;
    // (A scan's text is recognised as if the sheet lay straight.)
    const [ux, uy] = text.dir, dir = geometry.scan && Math.min(Math.abs(ux), Math.abs(uy)) < 0.06 ? [Math.round(ux) * c - Math.round(uy) * s, Math.round(ux) * s + Math.round(uy) * c] : text.dir;
    const spans = spansAt(geometry, { ...text, dir });
    if (spans.length) out.push({ ...real, str: text.str, at: text.at, spans });
    if (out.length >= 600) break;
  }
  return out;
}

// ---- the vote -------------------------------------------------------------------
// How much an end that lines cross says, against one where the line just stops.
const MARKED = [0.2, 0.5, 1];

/** The scale most of ``dims`` agree on: {ratio, n (how many agree), of (how
 *  many there are), kinds (different lengths among them), weight, clear (nothing else
 *  comes near), unsure (relative), used, rival (how many the next best scale
 *  has)}, or null. ``step``: how
 *  far apart the file's own points are; ``near``: only ratios up to this
 *  many times off [ratio, times]. */
export function vote(dims, { step = 0, unit = 1, near = null } = {}) {
  const votes = [];
  dims.forEach((d, i) => {
    for (const s of d.spans) {
      const paper = s.len * unit / PT_PER_IN, ratio = d.inches / paper;
      if (!(ratio > 0.05 && ratio < 20000) || (near && Math.abs(Math.log(ratio / near[0])) > Math.log(near[1]))) continue;
      votes.push({ i, s, log: Math.log(ratio), tol: Math.min(0.012, 0.0008 + (step * 1.1 + 0.02) / s.len + d.about / d.inches) });
    }
  });
  if (!votes.length) return null;
  votes.sort((p, q) => p.log - q.log);
  const agree = (log) => {
    const who = new Map();
    // (votes further off than the widest tolerance can't count)
    let lo = 0, hi = votes.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (votes[mid].log < log - 0.013) lo = mid + 1; else hi = mid; }
    for (let k = lo; k < votes.length && votes[k].log <= log + 0.013; k++) {
      const v = votes[k], off = Math.abs(v.log - log);
      if (off <= v.tol && (!who.has(v.i) || off < who.get(v.i).off)) who.set(v.i, { ...v, off });
    }
    return who;
  };
  // Each vote's own place, then the best of them made exact by all that agree with it.
  let best = null;
  const weigh = (who) => { let sum = 0; for (const v of who.values()) sum += MARKED[v.s.sure] * (1 - 0.4 * v.off / 0.012 - 6 * v.tol); return sum; };
  const seen = votes.map((v) => ({ log: v.log, who: agree(v.log) })).map((c) => ({ ...c, sum: weigh(c.who) }));
  for (const c of seen) if (!best || c.sum > best.sum) best = c;
  let { log, who } = best;
  for (let k = 0; k < 4; k++) {
    let real = 0, paper = 0;
    for (const v of who.values()) { real += dims[v.i].inches; paper += v.s.len * unit / PT_PER_IN; }
    log = Math.log(real / paper);
    who = agree(log);
    if (!who.size) return null;
  }
  const used = [...who.values()], lens = used.reduce((sum, v) => sum + v.s.len, 0);
  // Another scale for the same dimensions (one that isn't this one again).
  // The same length over and over always agrees with itself, so different
  // lengths count as well, and each by how closely it fits.
  const kind = (v) => Math.round(Math.log(dims[v.i].inches) * 500);
  const weight = (list) => {
    let all = 0;
    const kinds = new Map();
    for (const v of list) { const w = MARKED[v.s.sure] * (1 - 0.8 * v.off / v.tol); all += w; kinds.set(kind(v), Math.max(kinds.get(kind(v)) || 0, w)); }
    return [all, [...kinds.values()].reduce((sum, w) => sum + w, 0)];
  };
  const mine = weight(used);
  let rival = 0, other = [0, 0];
  for (const c of seen) {
    if (Math.abs(c.log - log) <= 0.03 || (c.who.size <= other[0] && c.who.size <= other[1])) continue;
    const w = weight(c.who.values());
    rival = Math.max(rival, c.who.size);
    other = [Math.max(other[0], w[0]), Math.max(other[1], w[1])];
  }
  return { ratio: Math.exp(log), n: used.length, of: dims.length, kinds: new Set(used.map(kind)).size, weight: mine[0], clear: mine[0] >= 2 * other[0] || mine[1] >= 2 * other[1],
    unsure: 0.0001 + (step + 0.02) * Math.sqrt(used.length) / lens, rival, used: used.map((v) => ({ ...dims[v.i], span: v.s })) };
}

/** ``dims`` as they'd be on a sheet that isn't stretched (measure.js, evened). */
export function evenedDims(dims, tall) {
  return tall ? dims.map((d) => ({ ...d, spans: d.spans.map((s) => ({ ...s, len: Math.hypot(s.b[0] - s.a[0], (s.b[1] - s.a[1]) * tall) })) })) : dims;
}

/** How much a scan is stretched (measure.js: ``tall``), when its dimensions
 *  across and up it agree each among themselves and not with each other;
 *  else 0. ``ratio``: about what its scale is. */
export function stretchOf(dims, ratio, options = {}) {
  const [across, up] = [0, 1].map((k) => vote(dims.map((d) => ({ ...d, spans: d.spans.filter(({ a, b }) => Math.abs(b[1 - k] - a[1 - k]) < 0.1 * Math.abs(b[k] - a[k])) })).filter((d) => d.spans.length), { ...options, near: [ratio, 1.08] }));
  if (![across, up].every((v) => v && v.n >= 3 && v.kinds >= 2 && v.clear && v.n * 2 >= v.of)) return 0;
  const tall = up.ratio / across.ratio;
  return Math.abs(tall - 1) > Math.max(0.0015, 3 * (across.unsure + up.unsure)) ? tall : 0;
}

/** ``dims`` with the bare numbers taken as so many millimetres each. */
export function sizedAt(dims, times) {
  return dims.map((d) => (d.bare ? { ...d, bare: false, inches: d.inches * times, about: d.about * times / 10 ** (d.places || 0) } : d));
}

/** What the dimensions say about ``scale`` (the sheet's, or null when it has
 *  none): {says: "agrees" | "differs" | "found" | "doubts", ratio, units, n, of,
 *  unsure, used, times (how many millimetres a bare number is, when they
 *  settled it)}, or null when there's too little to go by. A wrong
 *  correction is worse than none, so "differs" and "found" need at least
 *  four dimensions of three different lengths, and no other scale near as
 *  good; two or three that agree on another scale only cast doubt ("doubts").
 *  Bare numbers only count when the sheet has a scale, which then
 *  tells millimetres from metres. */
export function judge(dims, scale, { step = 0, unit = 1 } = {}) {
  dims = evenedDims(dims, scale?.tall);
  const sized = dims.filter((d) => !d.bare), options = { step, unit };
  const same = (v, ratio) => Math.abs(v.ratio / ratio - 1) <= Math.max(0.001, 3 * v.unsure);
  const answer = (says, v, units) => ({ says, ratio: v.ratio, units, n: v.n, of: v.of, unsure: v.unsure, used: v.used, times: v.times });
  const free = vote(sized, options), units = sized.filter((d) => d.units === "m").length * 2 > sized.length ? "m" : "ft";
  if (free && free.n >= 4 && free.kinds >= 3 && free.clear && free.n * 5 >= free.of * 2) {
    return answer(!scale ? "found" : same(free, scale.ratio) ? "agrees" : "differs", free, scale?.units || units);
  }
  if (!scale) return null;
  const near = vote(sized, { ...options, near: [scale.ratio, 1.02] }), few = vote(sized, { ...options, near: [scale.ratio, 2.5] });
  // Too few to go by, but they agree with each other and not with the scale.
  if (few && few.n >= 2 && few.clear && few.weight >= 2 * (near?.weight || 0) && few.n * 2 >= sized.length && few.used.every((d) => d.span.sure === 2) && !same(few, scale.ratio)) return answer("doubts", few, scale.units);
  if (near && (near.n >= 3 || near.n === 2 && near.n >= sized.length / 2) && near.weight >= near.n / 2 && same(near, scale.ratio)) return answer("agrees", near, scale.units);
  // Bare numbers: millimetres, centimetres, metres or inches, whichever fits.
  const bare = dims.filter((d) => d.bare);
  let best = null, asMm = 0;
  for (const times of [1, 10, 1000, MM_PER_IN]) {
    const v = vote(sizedAt(bare, times), { ...options, near: [scale.ratio, 2.5] });
    if (times === 1) asMm = v?.kinds || 0;
    if (v) v.times = times;
    if (!v || v.n < 4 || v.kinds < 3 || !v.clear) continue;
    if (same(v, scale.ratio)) return answer("agrees", v, scale.units);
    if (!best || v.n > best.n) best = v;
  }
  // (1:20 details in millimetres look like a 1:200 sheet in centimetres.)
  return best && (best.times === 1 || asMm < 3) && best.n >= 6 && best.kinds >= 5 && best.n >= 3 * best.rival && best.n * 2 >= best.of ? answer("differs", best, scale.units) : null;
}

// ---- several views on a sheet ----------------------------------------------------
const CELL = 10, WIDE = 1048576;

/** The drawing's parts with room around them: [{bbox, lines, cells}], big ones first. */
export function partsOf(geometry, page) {
  const S = geometry.segments, w = page[2] - page[0], h = page[3] - page[1], cells = new Map(), grid = new Grid(CELL);
  for (let i = 0; i < geometry.count; i++) {
    const x1 = S[i * 4], y1 = S[i * 4 + 1], x2 = S[i * 4 + 2], y2 = S[i * 4 + 3];
    if (Math.abs(x2 - x1) > 0.5 * w || Math.abs(y2 - y1) > 0.5 * h) continue;  // the sheet's frame and such
    grid.line(i, x1, y1, x2, y2);
  }
  const parts = [];
  for (const start of grid.cells.keys()) {
    if (cells.has(start)) continue;
    const part = { bbox: [Infinity, Infinity, -Infinity, -Infinity], ids: new Set(), id: parts.length }, todo = [start];
    cells.set(start, part);
    while (todo.length) {
      const key = todo.pop(), cy = ((key % WIDE) + WIDE + WIDE / 2) % WIDE - WIDE / 2, cx = Math.round((key - cy) / WIDE);
      for (const i of grid.cells.get(key)) part.ids.add(i);
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        const next = (cx + dx) * WIDE + cy + dy;
        if (grid.cells.has(next) && !cells.has(next)) { cells.set(next, part); todo.push(next); }
      }
    }
    const b = part.bbox;
    for (const i of part.ids) {
      b[0] = Math.min(b[0], S[i * 4], S[i * 4 + 2]); b[2] = Math.max(b[2], S[i * 4], S[i * 4 + 2]);
      b[1] = Math.min(b[1], S[i * 4 + 1], S[i * 4 + 3]); b[3] = Math.max(b[3], S[i * 4 + 1], S[i * 4 + 3]);
    }
    part.lines = part.ids.size;
    parts.push(part);
  }
  const area = ({ bbox: b }) => (b[2] - b[0]) * (b[3] - b[1]);
  return { parts: parts.filter((p) => p.lines >= 12 && area(p) > 400).sort((p, q) => area(q) - area(p)),
    at: ([x, y]) => cells.get(Math.floor(x / CELL) * WIDE + Math.floor(y / CELL)) || null };
}

/** The views of a sheet with scales of their own: {views: [{bbox, ratio,
 *  units, label, share, from ("dimensions" or "label"), n, against
 *  (dimensions there that don't fit its scale, when none does)}], biggest
 *  first and empty when the sheet has one scale; main (the scale of the
 *  biggest titled view, when the titles give several); share (the size the
 *  sheet turned out to be printed at) and n (how many dimensions said so)}.
 *  A view's scale is what its dimensions agree on, else what is written
 *  under it. ``sheet``: the scale of the sheet as a whole. */
function viewsOf(texts, dims, geometry, page, sheet = null, options = {}) {
  const labels = [], times = texts.filter((t) => /(?:^|\s)\d{1,2}:\d\d(?!\d)/.test(t.str) && !findScale(t.str, true)).length > 2;  // (1:20 may be a time there)
  for (const t of texts) {
    if (t.str.length > 60) continue;
    const scale = findScale(t.str, !times);
    if (scale) labels.push({ scale, at: t.at, up: [-t.dir[1], t.dir[0]], h: t.h });
  }
  const several = new Set(labels.map((l) => l.scale.ratio)).size > 1, out = { views: [], main: null, share: 1, n: 0 };
  if (!several && dims.length < 3) return out;
  const { parts, at } = partsOf(geometry, page), far = 0.35 * Math.max(page[2] - page[0], page[3] - page[1]);
  for (const part of parts) {
    part.dims = dims.filter((d) => d.spans.some((s) => at(s.a) === part || at(s.b) === part));
    if (!several) continue;
    // A title stands under its view (or in it): the nearest one below this part.
    const [x0, y0, x1, y1] = part.bbox;
    let least = far;
    for (const { scale, at: [x, y], up: [ux, uy] } of labels) {
      const corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(([px, py]) => [px - x, py - y]);
      const rise = corners.map(([px, py]) => px * ux + py * uy), side = corners.map(([px, py]) => px * uy - py * ux);
      if (Math.max(...rise) < 0) continue;
      const off = Math.hypot(Math.max(0, Math.min(...rise)), Math.max(0, Math.min(...side), -Math.max(...side)));
      if (off < least) { least = off; part.label = scale; }
    }
  }
  if (several) {
    // Every titled view's dimensions together: the size this sheet is printed at.
    const pool = parts.filter((p) => p.label).flatMap((p) => p.dims.map((d) => ({ ...d, inches: d.inches / p.label.ratio, about: d.about / p.label.ratio })));
    let best = null;
    for (const times of pool.some((d) => d.bare) ? [1, 10, 1000, MM_PER_IN] : [1]) {
      const v = vote(sizedAt(pool, times), { ...options, near: [1, 2.5] });
      if (v && v.n >= 4 && v.kinds >= 3 && v.clear && v.n * 5 >= v.of * 2 && (!best || v.n > best.n)) best = { ...v, times };
    }
    if (best) {
      out.n = best.n;
      dims = null;
      for (const p of parts) p.dims = sizedAt(p.dims, best.times);
      if (Math.abs(best.ratio - 1) > Math.max(0.001, 3 * best.unsure)) out.share = usualShare(1 / best.ratio, best.unsure);
    }
    const size = new Map();
    for (const { label, bbox: b } of parts) if (label) size.set(label.ratio, (size.get(label.ratio) || 0) + (b[2] - b[0]) * (b[3] - b[1]));
    const biggest = [...size].sort((p, q) => q[1] - p[1])[0]?.[0];
    out.main = labels.find((l) => l.scale.ratio === biggest)?.scale || null;
  }
  const share = sheet?.share ?? out.share, put = (label) => (Math.abs(share - 1) > 0.001 ? { ratio: label.ratio / share, units: label.units, label: shrunk(label.label, share), share } : { ratio: label.ratio, units: label.units, label: label.label, share: 1 });
  const main = out.main ? put(out.main) : sheet;
  for (const { bbox, label, dims: mine } of parts) {
    const scale = label ? put(label) : main, found = mine.length > 1 ? judge(mine, scale, options) : null, said = found?.says === "doubts" ? null : found;
    if (said?.says === "agrees") out.views.push({ bbox, ...scale, share: scale.share ?? 1, from: "dimensions", n: said.n });
    else if (said) out.views.push({ bbox, ...named(said), from: "dimensions", n: said.n });
    else {
      // Nothing there fits the scale: worth saying.
      const sized = mine.filter((d) => !d.bare), against = scale && sized.length > 2 && !vote(sized, { ...options, near: [scale.ratio, 1.02] }) ? sized.length : 0;
      if (scale && (label || against)) out.views.push({ bbox, ...scale, share: scale.share ?? 1, from: label ? "label" : "sheet", n: 0, ...(against ? { against } : {}) });
    }
  }
  const whole = main?.ratio ?? out.views[0]?.ratio;
  if (!out.views.some((v) => v.against || Math.abs(v.ratio / whole - 1) > 0.002)) out.views = [];
  return out;
}

// Letter, tabloid and the engineering sizes onto each other, and one A size to the next.
const SHARES = [11 / 17, 17 / 22, Math.SQRT1_2, 0.5];

/** The size a sheet was likely printed at: a usual one (or a whole percent) when
 *  it's as near as ``unsure`` leaves room for, which is then nearer the truth. */
function usualShare(share, unsure) {
  let best = share, least = 1.5 * unsure;
  for (const usual of [Math.round(share * 100) / 100, ...SHARES]) {
    const off = Math.abs(usual / share - 1);
    if (off < least) { best = usual; least = off; }
  }
  return best;
}

/** What a scale is called on a sheet printed at ``share`` of its size. */
export const shrunk = (label, share) => `${label} at ${(share * 100).toFixed(Math.abs(share * 100 - Math.round(share * 100)) < 0.05 ? 0 : 1)}%`;

/** The scale the dimensions gave (see judge), with a name: {ratio, units, label, share}.
 *  ``scale`` is what the sheet itself says; ``share``: the size it's at, 1 being as meant. */
export function named(said, scale = null) {
  // (a detail at a scale of its own is no sheet printed at 240%)
  if (scale && scale.ratio / said.ratio > 0.3 && scale.ratio / said.ratio < 1.6) {
    if (said.says === "agrees") return { ratio: scale.ratio, units: scale.units, label: scale.label, share: 1 };
    const share = usualShare(scale.ratio / said.ratio, said.unsure), other = nearestScale(said.ratio, scale.units);
    if (Math.abs(share - 0.5) > 0.005 && other.off <= Math.max(0.0005, 2 * said.unsure)) return { ratio: other.scale.ratio, units: other.scale.units, label: other.scale.label, share: 1 };
    return { ratio: scale.ratio / share, units: scale.units, label: shrunk(scale.label, share), share };
  }
  const near = nearestScale(said.ratio, said.units), close = Math.max(0.001, 3 * said.unsure);
  if (near.off <= close) return { ratio: near.scale.ratio, units: near.scale.units, label: near.scale.label, share: 1 };
  // A round one that isn't on the list: 1" = 200', 1:750.
  const feet = said.units === "ft" ? 12 : 1, round = Math.round(said.ratio / feet / 10) * 10;
  if (round && Math.abs(said.ratio / feet / round - 1) <= close) return { ratio: round * feet, units: said.units, label: feet === 12 ? `1" = ${round}'` : `1:${round}`, share: 1 };
  return { ratio: said.ratio, units: said.units, label: `1:${+said.ratio.toFixed(said.ratio < 100 ? 2 : 1)}`, share: 1 };
}

/** The viewports stored in a PDF ([{bbox, ratio, units, label}]), each put
 *  right by the dimensions inside it; as viewsOf. ``name``: how a stored
 *  scale is called. */
export function storedViews(viewports, dims, options, name) {
  return viewports.filter((vp) => vp.bbox?.length === 4).map((vp) => {
    const scale = name(vp), [x0, y0, x1, y1] = vp.bbox, inside = ([x, y]) => x >= Math.min(x0, x1) && x <= Math.max(x0, x1) && y >= Math.min(y0, y1) && y <= Math.max(y0, y1);
    const said = judge(dims.filter((d) => inside(d.at)), scale, options);
    return { bbox: vp.bbox, ...(said && said.says !== "doubts" ? named(said, scale) : { ...scale, share: 1 }), from: said?.says === "agrees" || said?.says === "differs" ? "dimensions" : "stored", n: said?.n || 0 };
  });
}

/** A sheet's scale checked against its dimensions. ``sheet``: the scale read
 *  from it or stored in the PDF, or null; ``stored``: its viewports, when it
 *  has several, and ``name`` how one of those is called.
 *  {scale (instead of ``sheet``: {ratio, units, label, share, from (how many
 *  dimensions gave it; 0: it's the biggest view's title), sheet (what the
 *  sheet says)}; null: as it was), views, dims, options}. */
export function checkSheet(texts, geometry, page, sheet = null, { stored = null, name = null, ...options } = {}) {
  let dims = dimensionsOf(texts, geometry);
  const as = (scale, n) => ({ ...scale, from: n, sheet: sheet?.label ?? null }), out = { scale: null, views: [], dims, options };
  if (stored) {
    out.views = storedViews(stored, dims, options, name);
    return out;
  }
  // Titles with scales of their own: every view is checked against its own.
  const titled = sheet?.stored ? null : viewsOf(texts, dims, geometry, page, sheet, options);
  if (titled?.main) {
    const { main, share, n } = titled;
    if (share !== 1) out.scale = { ...as({ units: main.units, ratio: main.ratio / share, label: shrunk(main.label, share), share }, n), sheet: main.label };
    else if (main.ratio !== sheet?.ratio) out.scale = main;
    out.views = titled.views;
    return out;
  }
  let said = judge(dims, sheet, options);
  // A copy or a scan is often longer one way than the other.
  const about = said?.ratio || sheet?.ratio, tall = geometry.scan && !sheet?.tall && about ? stretchOf(sizedAt(dims, said?.times || 1), about, options) : 0;
  if (tall) {
    said = judge(evenedDims(dims, tall), sheet, options);
    const scale = !said || said.says === "agrees" || said.says === "doubts" ? sheet && { ...sheet, share: 1 } : named(said, sheet), more = Math.abs(tall - 1) * 100;
    if (scale) {
      out.tall = tall;
      out.scale = { ...as(scale, said?.n || 0), tall, label: `${scale.label}, stretched ${more.toFixed(more < 1 ? 2 : 1)}%` };
    }
  } else if (said?.says === "differs" || said?.says === "found") out.scale = as(named(said, sheet), said.n);
  if (said?.times) dims = sizedAt(dims, said.times);  // (bare numbers, once their unit is settled)
  const main = out.scale || sheet;
  out.views = viewsOf(texts, evenedDims(dims, main?.tall), geometry, page, main && { ...main, tall: undefined }, options).views;
  return out;
}
