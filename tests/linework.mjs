/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Helpers for test_linework.py and test_snap_points.py: a page's drawing
// steps as pdf.js gives them, written short.
export const OPS = { save: 1, restore: 2, transform: 3, paintFormXObjectBegin: 4, paintFormXObjectEnd: 5,
  beginMarkedContentProps: 6, beginMarkedContent: 7, endMarkedContent: 8, constructPath: 9, stroke: 10, fill: 11, eoFill: 12,
  fillStroke: 13, endPath: 14, clip: 15, eoClip: 16, setGState: 17, setStrokeRGBColor: 18, setFillRGBColor: 19, beginGroup: 20,
  endGroup: 21, setFillColorN: 22, paintImageXObject: 23, setStrokeColorN: 24 };
const K = 0.5522847498307936;
export const rect = (x, y, w, h) => [0, x, y, 1, x + w, y, 1, x + w, y + h, 1, x, y + h, 4];
export const line = (...p) => p.flatMap((v, i) => (i % 2 ? [] : [i ? 1 : 0, v, p[i + 1]]));
/** A circle (or an oval, with ry) as the usual four curves. */
export const oval = (cx, cy, rx, ry = rx) => [0, cx + rx, cy, 2, cx + rx, cy + K * ry, cx + K * rx, cy + ry, cx, cy + ry,
  2, cx - K * rx, cy + ry, cx - rx, cy + K * ry, cx - rx, cy, 2, cx - rx, cy - K * ry, cx - K * rx, cy - ry, cx, cy - ry,
  2, cx + K * rx, cy - ry, cx + rx, cy - K * ry, cx + rx, cy];
/** An arc from a0 to a1 (degrees) as ``n`` curves. */
export function arc(cx, cy, r, a0, a1, n = 1) {
  const out = [], step = (a1 - a0) / n * Math.PI / 180, h = 4 / 3 * Math.tan(step / 4);
  for (let i = 0; i < n; i++) {
    const p = a0 * Math.PI / 180 + i * step, q = p + step;
    if (!i) out.push(0, cx + r * Math.cos(p), cy + r * Math.sin(p));
    out.push(2, cx + r * (Math.cos(p) - h * Math.sin(p)), cy + r * (Math.sin(p) + h * Math.cos(p)),
      cx + r * (Math.cos(q) + h * Math.sin(q)), cy + r * (Math.sin(q) - h * Math.cos(q)), cx + r * Math.cos(q), cy + r * Math.sin(q));
  }
  return out;
}
/** Points on a circle, as a run of straight lines (rounded to ``grid``). */
export function sides(cx, cy, r, n, a0 = 0, a1 = 360, grid = 0) {
  const at = (v) => (grid ? Math.round(v / grid) * grid : v), p = [];
  for (let i = 0; i <= n; i++) {
    const a = (a0 + (a1 - a0) * i / n) * Math.PI / 180;
    p.push(at(cx + r * Math.cos(a)), at(cy + r * Math.sin(a)));
  }
  return line(...p);
}
/** An operator list from [name, ...args] steps; a bare path is stroked. */
export const page = (...steps) => pageOf(steps);
export function pageOf(steps) {
  const fnArray = [], argsArray = [];
  for (const s of steps) {
    if (typeof s[0] === "string") {
      const [name, ...args] = s;
      if (["stroke", "fill", "eoFill", "fillStroke", "endPath"].includes(name)) { fnArray.push(OPS.constructPath); argsArray.push([OPS[name], [args[0]], null]); }
      else { fnArray.push(OPS[name]); argsArray.push(args.length ? args : null); }
    } else { fnArray.push(OPS.constructPath); argsArray.push([OPS.stroke, [s], null]); }
  }
  return { fnArray, argsArray };
}
export const segs = (s) => Array.from({ length: s.length / 4 }, (_, i) => [s[i * 4], s[i * 4 + 1], s[i * 4 + 2], s[i * 4 + 3]].map((v) => +v.toFixed(3)));
