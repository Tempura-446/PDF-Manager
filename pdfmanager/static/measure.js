/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Drawing scales and measuring, for to-scale drawings such as house plans.
//
// A scale is { ratio, units, label }: ``ratio`` is real length / length on
// the paper (1/4" = 1'-0" is 48, 1:100 is 100) and ``units`` says how lengths
// are shown: "ft" (feet and inches) or "m" (metres and millimetres).
// Lengths on the page are in PDF points (72 to the inch).

import { lengthOf, swell } from "./bends.js";

const PT_PER_IN = 72;
const MM_PER_IN = 25.4;

const FRACTIONS = { 0.0625: "1/16", 0.09375: "3/32", 0.125: "1/8", 0.1875: "3/16", 0.25: "1/4", 0.375: "3/8",
  0.5: "1/2", 0.75: "3/4", 1: "1", 1.5: "1 1/2", 3: "3" };

/** Architectural scales: so many inches on paper to a foot. */
export const ARCHITECTURAL = Object.keys(FRACTIONS).map(Number).map((inches) =>
  ({ ratio: 12 / inches, units: "ft", label: `${FRACTIONS[inches]}" = 1'-0"` }));
/** Engineering scales: an inch on paper to so many feet. */
export const ENGINEERING = [10, 20, 30, 40, 50, 60, 100].map((feet) =>
  ({ ratio: 12 * feet, units: "ft", label: `1" = ${feet}'` }));
/** Metric scales. */
export const METRIC = [5, 10, 20, 25, 50, 100, 200, 250, 500, 1000].map((n) =>
  ({ ratio: n, units: "m", label: `1:${n}` }));
export const FULL_SIZE = { ratio: 1, units: "ft", label: "Full size (1:1)" };
export const ALL_SCALES = [...ARCHITECTURAL, ...ENGINEERING, ...METRIC];

/** A number written as 3, 0.25, 1/4 or 1 1/2 (also 1-1/2). */
function number(text) {
  const t = text.trim().replace(/\s*-\s*(?=\d+\/)/, " ");
  let m = t.match(/^(\d+)\s+(\d+)\/(\d+)$/);
  if (m) return +m[1] + +m[2] / +m[3];
  m = t.match(/^(\d+)\/(\d+)$/);
  if (m) return +m[2] ? +m[1] / +m[2] : NaN;
  return /^\d*\.?\d+$/.test(t) ? +t : NaN;
}

/** Fractions written as one character (¼) the long way: 1½ is 1 1/2. */
export const longFractions = (text) => text.replace(/(\d?)([¼½¾⅛⅜⅝⅞])/g, (_, before, c) =>
  before + (before ? " " : "") + { "¼": "1/4", "½": "1/2", "¾": "3/4", "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8" }[c]);

const INCH = String.raw`(?:"|''|”|″|\s*in(?:ch(?:es)?)?\.?)`;
const FOOT = String.raw`(?:'|’|′|\s*f(?:ee)?t\.?|\s*foot)`;
const NUM = String.raw`(\d+(?:\s*-?\s*\d+\/\d+|\/\d+|\.\d+)?)`;
const PATTERNS = [
  // 1/4" = 1'-0"  ·  1 1/2" = 1'  ·  1/8 in = 1 ft
  [new RegExp(`${NUM}${INCH}\\s*[=:]\\s*1${FOOT}(?!\\d)(?:\\s*-?\\s*0\\s*${INCH}?)?`, "gi"), (m) => {
    const paper = number(m[1]);
    return paper > 0 && paper <= 12 ? { ratio: 12 / paper, units: "ft", label: `${FRACTIONS[paper] || m[1].trim()}" = 1'-0"` } : null;
  }],
  // 1" = 20'  ·  1" = 20'-0"  ·  1 in = 20 ft
  [new RegExp(`(?<![\\d/])1${INCH}\\s*[=:]\\s*(\\d+(?:\\.\\d+)?)${FOOT}(?:\\s*-?\\s*0+\\s*${INCH})?(?!\\s*-?\\s*\\d)`, "gi"), (m) => {
    const feet = +m[1];
    return feet >= 2 && feet <= 2000 ? { ratio: 12 * feet, units: "ft", label: `1" = ${m[1]}'` } : null;
  }],
  // 1:100  ·  1 : 50  ·  1:2.5 or 1:2,5
  [/(?<![\d:.,])1\s*:\s*(\d{1,4}(?:[.,]\d)?)(?![\d:]|[.,]\d)/g, (m) => {
    const n = +m[1].replace(",", ".");
    return n >= 1 && n <= 5000 ? { ratio: n, units: "m", label: `1:${n}` } : null;
  }],
  // 2:1, larger than life
  [/(?<![\d:.,])(\d{1,3}(?:[.,]\d)?)\s*:\s*1(?![\d:.,])/g, (m) => {
    const n = +m[1].replace(",", ".");
    return n > 1 && n <= 100 ? { ratio: 1 / n, units: "m", label: `${n}:1` } : null;
  }],
];

// "Scale" as sheets in several languages have it; German plans often just say M 1:50.
const WORDS = "scale|ma(?:ß|ss)stab|[ée]chelle|escala|scala|schaal|skala";
const SCALE_WORD = new RegExp(WORDS, "i"), SCALE_WORD_LAST = new RegExp(`(?:${WORDS}|\\bM)\\s*[:.\\-]?\\s*$`, "i");

const USUAL = new Set([1, 2, 5, 10, 20, 25, 50, 75, 100, 125, 200, 250, 500, 750, 1000, 1250, 2000, 2500, 5000]);

/** The drawing scale printed on a sheet, from the sheet's text: the one
 *  written most often (a sheet may have details at other scales), preferring
 *  ones after the word "scale". null when there is none. ``alone``: the text
 *  is one string of the sheet, so 1:20 by itself counts too. */
export function findScale(text, alone = false) {
  text = longFractions(text);
  const found = new Map();
  for (const [re, make] of PATTERNS) {
    for (const m of text.matchAll(re)) {
      const scale = make(m);
      if (!scale) continue;
      const before = text.slice(Math.max(0, m.index - 24), m.index);
      let weight = SCALE_WORD_LAST.test(before) ? 3 : SCALE_WORD.test(before) ? 2 : 1;
      if (alone && text.replace(m[0], "").trim() === "" && USUAL.has(scale.ratio >= 1 ? scale.ratio : Math.round(1 / scale.ratio * 10) / 10)) weight = 2;
      if (scale.units === "m" && weight === 1) continue;  // a bare 1:20 is too often a time or a ratio
      const key = scale.label;
      const entry = found.get(key) || { scale, weight: 0, first: m.index };
      entry.weight += weight;
      found.set(key, entry);
    }
  }
  let best = null;
  for (const entry of found.values()) {
    if (!best || entry.weight > best.weight || (entry.weight === best.weight && entry.first < best.first)) best = entry;
  }
  return best ? best.scale : null;
}

function fraction(inches, step = 4) {
  // inches to the nearest 1/step, as 6 1/4
  const whole = Math.floor(inches + 1e-9);
  let n = Math.round((inches - whole) * step), d = step;
  if (n === step) return String(whole + 1);
  if (!n) return String(whole);
  while (n % 2 === 0 && d % 2 === 0) { n /= 2; d /= 2; }
  return whole ? `${whole} ${n}/${d}` : `${n}/${d}`;
}

/** Feet and inches to the nearest sixteenth: 12' 6 1/16". */
export function feetInches(inches, step = 16) {
  const sign = inches < 0 ? "-" : "";
  let parts = Math.round(Math.abs(inches) * step);
  const feet = Math.floor(parts / (12 * step));
  parts -= feet * 12 * step;
  const rest = fraction(parts / step, step);
  if (!feet) return `${sign}${rest}"`;
  return `${sign}${feet}' ${rest}"`;
}

/** How lengths can be shown: [id, label]. "auto" follows the sheet's
 *  scale (feet and inches to 1/16", or metres and millimetres). */
export const UNITS = [
  ["auto", "As the sheet's scale"],
  ["ftin16", "Feet and inches, to 1/16\""], ["ftin8", "Feet and inches, to 1/8\""], ["ftin4", "Feet and inches, to 1/4\""],
  ["ftin2", "Feet and inches, to 1/2\""], ["ftin1", "Feet and inches, to the inch"],
  ["ft", "Decimal feet"], ["in", "Inches"], ["m", "Metres"], ["mm", "Millimetres"],
];

// How finely to round, by what lengths are shown in: [id, label]. "" is
// automatic, by the scale (see finest); a choice for one kind doesn't count
// for another.
const ROUND_METRIC = [["", "Automatic"], ["10", "1 cm"], ["5", "5 mm"], ["1", "1 mm"], ["0.1", "0.1 mm"], ["0.01", "0.01 mm"]];
const ROUND_INCHES = [["", "Automatic"], ["1", "1 inch"], ["1/2", "1/2 inch"], ["1/4", "1/4 inch"], ["1/8", "1/8 inch"], ["1/16", "1/16 inch"], ["1/32", "1/32 inch"], ["1/64", "1/64 inch"]];
const ROUND_FEET = [["", "Automatic"], ["0.1", "0.1 ft"], ["0.01", "0.01 ft"], ["0.001", "0.001 ft"], ["0.0001", "0.0001 ft"]];

/** ``units`` as shown on a sheet of kind ``sheet`` ("ft" or "m"). */
function shownIn(units, sheet) {
  return units === "auto" || !UNITS.some(([id]) => id === units) ? (sheet === "m" ? "m-auto" : "ftin") : units;
}

/** The choices there are for rounding lengths shown in ``units``: [id, label]
 *  (none for units that say how finely). */
export function roundings(units = "auto", sheet = "ft") {
  const u = shownIn(units, sheet);
  if (/^ftin\d/.test(u)) return [];  // these say it themselves
  return u === "ft" ? ROUND_FEET : u === "in" || u === "ftin" ? ROUND_INCHES : ROUND_METRIC;
}

/** What choice of rounding goes with ``units``: "m", "in" or "ft". */
export function roundKind(units = "auto", sheet = "ft") {
  const kinds = roundings(units, sheet);
  return kinds === ROUND_FEET ? "ft" : kinds === ROUND_METRIC ? "m" : "in";
}

/** The step to round to: mm, inches or feet, by what ``units`` shows.
 *  Automatic is what a point on paper stands for at the scale: at 1:1 a
 *  hundredth of a millimetre, on a plan a millimetre. */
function stepOf(units, sheet, round, ratio) {
  const u = shownIn(units, sheet), kinds = roundings(units, sheet);
  if (!kinds.length) return 1 / +u.slice(4);
  if (round && kinds.some(([id]) => id === String(round))) { const [n, d] = String(round).split("/"); return +n / (+d || 1); }
  const fine = !(ratio > 0) || ratio > 10 ? 0 : ratio > 2 ? 1 : 2;  // a plan, a detail, (about) full size
  if (kinds === ROUND_FEET) return [0.01, 0.001, 0.0001][fine];
  if (kinds === ROUND_INCHES) return [1 / 16, 1 / 32, 1 / 64][fine];
  return [1, 0.1, 0.01][fine];
}
const places = (step) => Math.max(0, Math.round(-Math.log10(step)));

/** A real length (in inches) shown in ``units`` (see UNITS); ``sheet`` is
 *  the sheet scale's kind ("ft" or "m"), for "auto"; ``round`` one of
 *  roundings(), ``ratio`` the scale's, for the automatic one. */
export function formatInches(inches, units = "auto", sheet = "ft", round = "", ratio = 0) {
  const u = shownIn(units, sheet), step = stepOf(units, sheet, round, ratio), mm = Math.round(inches * MM_PER_IN / step) * step;
  if (u.startsWith("ftin")) return feetInches(inches, Math.round(1 / step));
  if (u === "ft") return `${(inches / 12).toFixed(places(step))} ft`;
  if (u === "in") return `${inches < 0 ? "-" : ""}${fraction(Math.abs(inches), Math.round(1 / step))}"`;
  if (u === "m" || (u === "m-auto" && mm >= 1000)) return `${(mm / 1000).toFixed(3 + (step >= 1 ? -Math.floor(Math.log10(step) + 1e-9) : places(step)))} m`;
  return `${mm.toFixed(places(step))} mm`;
}

/** A real area (in square inches) shown in ``units``: as finely as before
 *  on a plan, in small units for a detail or at (about) full size. */
export function formatSquareInches(sqIn, units = "auto", sheet = "ft", round = "", ratio = 0) {
  const u = shownIn(units, sheet), step = stepOf(units, sheet, round, ratio), mm2 = sqIn * MM_PER_IN * MM_PER_IN;
  if (u.startsWith("m")) {
    if (step < 1 && mm2 < 1e5) return `${mm2.toFixed(step < 0.1 ? 2 : 0)} mm²`;
    return `${(mm2 / 1e6).toFixed(step < 1 ? 3 + places(step) : 3)} m²`;
  }
  if (u === "in" || (ratio > 0 && ratio <= 10 && sqIn < 144)) return `${sqIn.toFixed(ratio > 0 && ratio <= 10 ? 3 : 1)} sq in`;
  return `${(sqIn / 144).toFixed(2)} sq ft`;
}

/** The real length (inches) a length on the page (points) stands for. */
export function realInches(points, scale) { return points / PT_PER_IN * scale.ratio; }

/** A length on the page (PDF points) as the real length it stands for. */
export function formatLength(points, scale, units = "auto", round = "") {
  const paperIn = points / PT_PER_IN;
  if (!scale) return `${paperIn.toFixed(3)} in on paper`;
  return formatInches(paperIn * scale.ratio, units, scale.units, round, scale.ratio);
}

/** An area on the page (square PDF points) as the real area it stands for. */
export function formatArea(points2, scale, units = "auto", round = "") {
  const paperIn2 = points2 / (PT_PER_IN * PT_PER_IN);
  if (!scale) return `${paperIn2.toFixed(3)} sq in on paper`;
  return formatSquareInches(paperIn2 * scale.ratio * scale.ratio, units, scale.units, round, scale.ratio);
}

// Many CAD programs put a PDF's points on a grid, 1/600 inch or so apart: at
// 1/4" = 1' that's 0.08", at 1/8" = 1' 0.16", so a room of 15' comes out as
// 14' 11 15/16". Of the lengths it can have been, the roundest is shown.
const ROUND_IN = [1, 1 / 2, 1 / 4, 1 / 8, 1 / 16, 1 / 32, 1 / 64], ROUND_MM = [10, 5, 1, 0.5, 0.1, 0.05, 0.01];
const SLACK = 1.1;  // (the grid is itself written rounded)

/** What to round to on a sheet, roundest first: [the steps, inches in one].
 *  None on a site plan in feet: those go in hundredths, which aren't rounder one than another. */
function roundest(scale) {
  if (scale.units === "m") return [ROUND_MM.filter((v) => v >= stepOf("mm", "m", "", scale.ratio)), 1 / MM_PER_IN];
  if (scale.ratio > 192.5 || Math.abs(scale.ratio - 120) < 1) return [[], 1];
  return [ROUND_IN.filter((v) => v >= stepOf("in", "ft", "", scale.ratio)), 1];
}

/** A length on the page (PDF points) as the roundest real length it can have
 *  been, in points of the page again; ``grid``: how far apart the file's
 *  points are (0: too fine to matter, the length stays as it is). */
export function fit(points, scale, grid = 0) {
  if (!scale || !(grid > 0)) return points;
  const [steps, unit] = roundest(scale), real = realInches(points, scale) / unit, slack = realInches(grid, scale) / unit * SLACK;
  for (const step of steps) {
    const round = Math.round(real / step) * step;
    if (Math.abs(round - real) <= slack) return round * unit / scale.ratio * PT_PER_IN;
  }
  return points;
}

/** The finest step ``fit`` goes to, as one of roundings() for the sheet; "" if the file doesn't limit it. */
export function finest(scale, grid = 0) {
  if (!scale || !(grid > 0)) return "";
  const [steps, unit] = roundest(scale), slack = realInches(grid, scale) / unit * SLACK, k = steps.findIndex((step) => step / 2 <= slack);
  if (k < 0 || steps[k] === steps.at(-1)) return "";
  return scale.units === "m" ? String(steps[k]) : steps[k] === 1 ? "1" : `1/${1 / steps[k]}`;
}

/** The length of a run of lines (or round a closed one), each line fitted, so what is shown adds up.
 *  ``bends``: how its lines bend (see bends.js); a bent one is as long as it is. */
export function fitPath(pts, scale, grid = 0, uu = 1, closed = false, bends = null) {
  let sum = 0;
  for (let i = closed ? 0 : 1; i < pts.length; i++) {
    const from = (i + pts.length - 1) % pts.length, a = pts[from], b = pts[i], len = distance(a, b);
    if (bends?.[from]) { sum += lengthOf(a, b, bends[from]) * uu; continue; }
    // Both ways a point can be off count, for a line at an angle.
    sum += len ? fit(len * uu, scale, grid * (Math.abs(b[0] - a[0]) + Math.abs(b[1] - a[1])) / len) : 0;
  }
  return sum;
}

/** An area less its cut-outs, in square points. With square corners it's what its fitted sides make.
 *  ``bends`` and ``holeBends``: how the sides bend. */
export function fitArea(pts, holes, scale, grid = 0, uu = 1, bends = null, holeBends = []) {
  const ring = (points, bent) => {
    if (bent) return bentArea(points, bent) * uu * uu;
    const square = scale && grid > 0 && points.every((p, i) => {
      const q = points[(i + 1) % points.length];
      return Math.min(Math.abs(q[0] - p[0]), Math.abs(q[1] - p[1])) * uu <= grid * SLACK;
    });
    if (!square) return polygonArea(points) * uu * uu;
    let at = [0, 0];
    const corners = points.map((p, i) => {
      const q = points[(i + 1) % points.length], k = Math.abs(q[0] - p[0]) > Math.abs(q[1] - p[1]) ? 0 : 1, by = (q[k] - p[k]) * uu;
      at = k ? [at[0], at[1] + Math.sign(by) * fit(Math.abs(by), scale, grid)] : [at[0] + Math.sign(by) * fit(Math.abs(by), scale, grid), at[1]];
      return at;
    });
    return Math.hypot(...at) < 1e-6 ? polygonArea(corners) : polygonArea(points) * uu * uu;  // (sides that don't meet again: as it is)
  };
  return Math.max(0, ring(pts, bends) - (holes || []).reduce((sum, h, i) => sum + ring(h, holeBends?.[i]), 0));
}

/** How far off a measurement of ``kind`` may be when each of its points may
 *  be ``offs[i]`` points of the page off (null: not known), at worst: in
 *  points, square points (area) or degrees (angle). Null if a point's isn't
 *  known; for an area, ``holes`` and ``holeOffs`` count too. ``bends`` and
 *  ``holeBends``: how the lines bend. */
export function spread(kind, pts, offs, holes = [], holeOffs = [], bends = null, holeBends = []) {
  const known = (list, n) => Array.isArray(list) && list.length === n && list.every((v) => Number.isFinite(v));
  if (kind === "count") return 0;
  if (!known(offs, pts.length) || !holes.every((h, i) => known(holeOffs?.[i], h.length))) return null;
  if (kind === "area") {  // a corner that moves turns the line between its neighbours' ends
    const ring = (r, o, bent) => r.reduce((sum, p, i) => {
      const from = (i + r.length - 1) % r.length, a = r[from], b = r[(i + 1) % r.length];
      return sum + o[i] * (bent?.[from] || bent?.[i] ? lengthOf(a, p, bent[from]) + lengthOf(p, b, bent[i]) : distance(a, b)) / 2;
    }, 0);
    return ring(pts, offs, bends) + holes.reduce((sum, h, i) => sum + ring(h, holeOffs[i], holeBends?.[i]), 0);
  }
  if (kind === "angle") {
    const arm = (i) => (offs[i] + offs[1]) / Math.max(1e-9, distance(pts[i], pts[1]));
    return Math.min(180, (arm(0) + arm(2)) * 180 / Math.PI);
  }
  if (kind === "path" && bends) {  // (a bent line gets longer by more than its ends move)
    return bends.reduce((sum, bend, i) => sum + (offs[i] + offs[i + 1]) * (bend ? lengthOf(pts[i], pts[i + 1], bend) / Math.max(1e-9, distance(pts[i], pts[i + 1])) : 1), 0);
  }
  if (kind === "path") return offs.reduce((sum, o, i) => sum + o * (i && i < offs.length - 1 ? 2 : 1), 0);  // a point between two lines counts in both
  return offs[0] + offs[1];
}

/** "±12 mm" for a length that may be ``points`` of the page off; "" when
 *  that's less than what is shown anyway. */
export function formatOff(points, scale, units = "auto", round = "") {
  if (!(points > 0) || !Number.isFinite(points)) return "";
  if (!scale) return points / PT_PER_IN < 0.001 ? "" : `±${(points / PT_PER_IN).toFixed(3)} in`;
  const inches = realInches(points, scale), u = shownIn(units, scale.units), step = stepOf(units, scale.units, round, scale.ratio);
  if (inches * (u === "ft" ? 1 / 12 : u === "in" || u.startsWith("ftin") ? 1 : MM_PER_IN) < step * 0.6) return "";
  return `±${formatInches(inches, u === "m" ? "auto" : units, scale.units, round, scale.ratio)}`;
}

/** The same for an area, in square points. */
export function formatOffArea(points2, scale, units = "auto", round = "") {
  if (!(points2 > 0) || !Number.isFinite(points2)) return "";
  const text = formatArea(points2, scale, units, round);
  return /[1-9]/.test(text.replace(/ .*/, "")) ? `±${text}` : "";
}

/** The standard scale nearest to ``ratio``, of the same kind (feet or
 *  metres): { scale, off }, ``off`` how far apart they are (0.004 = 0.4%). */
export function nearestScale(ratio, units = "ft") {
  const list = units === "m" ? METRIC : [...ARCHITECTURAL, ...ENGINEERING, FULL_SIZE];
  let best = null;
  for (const scale of list) {
    const off = Math.abs(ratio / scale.ratio - 1);
    if (!best || off < best.off) best = { scale, off };
  }
  return best;
}

/** A real length as typed: 12'-6", 12' 6 1/2", 150", 12.5' (feet), 3.5 m,
 *  3500 mm, 45 cm; a bare number counts in ``bare`` units ("ft" or "m").
 *  Returns { inches, units } or null. */
export function parseLength(text, bare = "ft") {
  text = longFractions(String(text));
  const t = text.trim().toLowerCase().replace(/[’′]/g, "'").replace(/[”″]|''/g, '"');
  let m = t.match(/^(\d+(?:\.\d+)?)\s*(mm|cm|m)$/);
  if (m) {
    const mm = +m[1] * { mm: 1, cm: 10, m: 1000 }[m[2]];
    return mm > 0 ? { inches: mm / MM_PER_IN, units: "m" } : null;
  }
  m = t.match(/^(?:(\d+(?:\.\d+)?)\s*(?:'|ft|feet|foot))?\s*-?\s*(?:([\d\s/.-]+?)\s*(?:"|in|inch|inches))?$/);
  if (m && (m[1] || m[2])) {
    const feet = m[1] ? +m[1] : 0;
    const inches = m[2] ? number(m[2]) : 0;
    if (Number.isNaN(inches)) return null;
    const total = feet * 12 + inches;
    return total > 0 ? { inches: total, units: "ft" } : null;
  }
  const n = number(t);
  if (!(n > 0)) return null;
  return bare === "m" ? { inches: n * 1000 / MM_PER_IN, units: "m" } : { inches: n * 12, units: "ft" };
}

/** The scale that makes a line of ``points`` on the page stand for ``real``
 *  (from parseLength). */
export function scaleFrom(points, real) {
  const ratio = real.inches / (points / PT_PER_IN);
  const label = real.units === "m" ? `1:${+ratio.toFixed(ratio < 10 ? 2 : 0)}` : `${feetInches(12 / ratio)} = 1'-0"`;
  return { ratio, units: real.units, label: `Set from a dimension (${label})`, custom: true };
}

/** ``points`` as they'd be on a sheet that isn't stretched: a scale's
 *  ``tall`` is how many times as much a length up the page is worth as one
 *  across it (a copy or a scan is often a little longer one way). */
export const evened = (points, scale) => (scale?.tall ? points.map(([x, y]) => [x, y * scale.tall]) : points);

/** The scale two lines of known length give together, each [dx, dy, inches]
 *  in points of the page: {ratio (across the page), tall}, or null when they
 *  run too much the same way to tell the two directions apart. */
export function scaleOfTwo([ax, ay, a], [bx, by, b]) {
  if (Math.abs(ax * bx + ay * by) > 0.6 * Math.hypot(ax, ay) * Math.hypot(bx, by)) return null;
  // (across · dx)² + (up · dy)² = length², for both: linear in the squares.
  const den = ax * ax * by * by - bx * bx * ay * ay, across = (a * a * by * by - b * b * ay * ay) / den, up = (ax * ax * b * b - bx * bx * a * a) / den;
  if (!(across > 0 && up > 0)) return null;
  return { ratio: Math.sqrt(across) * PT_PER_IN, tall: Math.sqrt(up / across) };
}

/** Length of a polyline and area of a polygon, both in PDF points. */
export function distance(a, b) { return Math.hypot(b[0] - a[0], b[1] - a[1]); }
export function polygonArea(points) {
  let s = 0;
  for (let i = 0; i < points.length; i++) {
    const [x1, y1] = points[i], [x2, y2] = points[(i + 1) % points.length];
    s += x1 * y2 - x2 * y1;
  }
  return Math.abs(s) / 2;
}
/** Area of a polygon whose sides bend (see bends.js). */
export function bentArea(points, bends) {
  let s = 0;
  for (let i = 0; i < points.length; i++) {
    const a = points[i], b = points[(i + 1) % points.length];
    s += (a[0] * b[1] - b[0] * a[1]) / 2 + swell(a, b, bends?.[i]);
  }
  return Math.abs(s);
}
/** Length of an open polyline (a run of walls), in PDF points. */
export function pathLength(points) {
  let s = 0;
  for (let i = 1; i < points.length; i++) s += distance(points[i - 1], points[i]);
  return s;
}
export function perimeter(points) {
  let s = 0;
  for (let i = 0; i < points.length; i++) s += distance(points[i], points[(i + 1) % points.length]);
  return s;
}

/** The angle at ``vertex`` between the arms to ``a`` and ``b``, in degrees (0-180). */
export function angle(a, vertex, b) {
  const a1 = Math.atan2(a[1] - vertex[1], a[0] - vertex[0]), a2 = Math.atan2(b[1] - vertex[1], b[0] - vertex[0]);
  let d = Math.abs(a1 - a2) * 180 / Math.PI;
  if (d > 180) d = 360 - d;
  return d;
}

/** Whether ``p`` is inside the polygon ``points``. */
export function inside(p, points) {
  let into = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const [xi, yi] = points[i], [xj, yj] = points[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < (xj - xi) * (p[1] - yi) / (yj - yi) + xi) into = !into;
  }
  return into;
}

/** The middle (average) of some points. */
export function centre(points) {
  return [points.reduce((s, p) => s + p[0], 0) / points.length, points.reduce((s, p) => s + p[1], 0) / points.length];
}

/** Distance from point p to segment a-b. */
function pointToSegmentDist(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], len2 = dx * dx + dy * dy;
  if (len2 === 0) return Math.hypot(p[0] - a[0], p[1] - a[1]);
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2));
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

/** A visual interior point for placing a polygon's label — handles concave
 *  (L/U-shaped) polygons and cut-out holes where centre() falls outside. */
export function labelPoint(points, holes = []) {
  if (!points || !points.length) return [0, 0];
  const c = centre(points);
  if (points.length < 3) return c;
  const inPoly = (p) => inside(p, points) && !holes.some((h) => h.length >= 3 && inside(p, h));
  const minEdgeDist = (p) => {
    let best = Infinity;
    const checkRing = (ring) => {
      for (let i = 0; i < ring.length; i++) {
        const d = pointToSegmentDist(p, ring[i], ring[(i + 1) % ring.length]);
        if (d < best) best = d;
      }
    };
    checkRing(points);
    for (const h of holes) if (h.length >= 2) checkRing(h);
    return best;
  };
  let bestPt = inPoly(c) ? c : null;
  let bestDist = bestPt ? minEdgeDist(bestPt) : -1;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const [x, y] of points) {
    if (x < minX) minX = x; if (x > maxX) maxX = x;
    if (y < minY) minY = y; if (y > maxY) maxY = y;
  }
  const w = maxX - minX, h = maxY - minY;
  if (w > 1e-6 && h > 1e-6) {
    const N = 10;
    for (let ix = 1; ix < N; ix++) {
      for (let iy = 1; iy < N; iy++) {
        const p = [minX + (w * ix) / N, minY + (h * iy) / N];
        if (!inPoly(p)) continue;
        const d = minEdgeDist(p);
        if (d > bestDist) { bestDist = d; bestPt = p; }
      }
    }
  }
  return bestPt || c;
}

/** Horizontal/vertical delta, angle (deg), grade (%), and roof pitch (X:12)
 *  between two PDF points. */
export function slopeInfo(a, b) {
  const dx = Math.abs(b[0] - a[0]), dy = Math.abs(b[1] - a[1]);
  const dist = Math.hypot(dx, dy);
  const angleDeg = dist > 1e-9 ? Math.atan2(dy, dx) * 180 / Math.PI : 0;
  const gradePct = dx > 1e-6 ? (dy / dx) * 100 : null;
  const pitch12 = dx > 1e-6 ? (dy / dx) * 12 : null;
  return { dx, dy, dist, angleDeg, gradePct, pitch12 };
}

/** Radius, diameter, circumference, and area (in PDF points / sq points) of
 *  a circle defined by its centre and a point on its rim. */
export function circleMetrics(center, edgePt) {
  const radius = distance(center, edgePt);
  return {
    radius,
    diameter: radius * 2,
    circumference: 2 * Math.PI * radius,
    area: Math.PI * radius * radius,
  };
}

/** Pick the most specific (smallest bbox) stored viewport containing ``pt``
 *  from a page's ``/VP`` list, or null if none contains ``pt``. */
export function scaleAtPoint(viewports, pt) {
  if (!viewports?.length || !pt) return null;
  let best = null, bestArea = Infinity;
  for (const vp of viewports) {
    const b = vp?.bbox;
    if (!b || b.length < 4) continue;
    const x0 = Math.min(b[0], b[2]), x1 = Math.max(b[0], b[2]);
    const y0 = Math.min(b[1], b[3]), y1 = Math.max(b[1], b[3]);
    if (pt[0] >= x0 && pt[0] <= x1 && pt[1] >= y0 && pt[1] <= y1) {
      const area = (x1 - x0) * (y1 - y0);
      if (area < bestArea) { bestArea = area; best = vp; }
    }
  }
  return best;
}

/** An area's own size less its cut-outs (``holes``), in square PDF points. */
export function netArea(points, holes = []) {
  return Math.max(0, polygonArea(points) - holes.reduce((s, h) => s + polygonArea(h), 0));
}

/** The four corners of the rectangle with opposite corners ``a`` and ``b``. */
export function rectangle(a, b) {
  return [[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]];
}

/** A real length (inches) or area (square inches) as a plain number in the
 *  sheet's units, for a spreadsheet: [number, unit]. */
export function plainNumber(real, isArea, sheet = "ft", ratio = 0) {
  const more = ratio > 0 && ratio <= 10 ? 2 : 0;  // a detail, or full size
  if (sheet === "m") return isArea ? [+(real * MM_PER_IN * MM_PER_IN / 1e6).toFixed(4 + 2 * more), "m²"] : [+(real * MM_PER_IN / 1000).toFixed(4 + more), "m"];
  return isArea ? [+(real / 144).toFixed(3 + 2 * more), "sq ft"] : [+(real / 12).toFixed(4 + more), "ft"];
}
