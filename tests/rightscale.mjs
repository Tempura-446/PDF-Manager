/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// What the written dimensions of each drawing say about its scale, as the
// reader works it out: node rightscale.mjs FILE...  Prints one JSON object.
// Used by test_right_scale.py.
import { readFileSync } from "node:fs";
globalThis.DOMMatrix ??= class {}; globalThis.Path2D ??= class {}; globalThis.ImageData ??= class {};
const here = new URL("../pdfmanager/static/", import.meta.url).href;
const pdfjs = await import(here + "pdfjs/build/pdf.min.mjs");
pdfjs.GlobalWorkerOptions.workerSrc = here + "pdfjs/build/pdf.worker.min.mjs";
const [snap, D, M] = await Promise.all(["snap.js", "dimensions.js", "measure.js"].map((f) => import(here + f)));
const out = {};
for (const file of process.argv.slice(2)) {
  const doc = await pdfjs.getDocument({ data: new Uint8Array(readFileSync(file)), verbosity: 0 }).promise, page = await doc.getPage(1);
  const geometry = snap.fromOperatorList(await page.getOperatorList(), pdfjs.OPS, page.view), content = await page.getTextContent();
  const sheet = M.findScale(content.items.map((i) => i.str + (i.hasEOL ? "\n" : " ")).join("")), options = { step: geometry.step, unit: page.userUnit || 1 };
  const found = D.checkSheet(D.textsOf(content, await page.getAnnotations()), geometry, page.view, sheet, options), said = D.judge(found.dims, found.scale || sheet, options);
  out[file.split(/[\\/]/).pop()] = { sheet: sheet?.label ?? null, dims: found.dims.length, scale: found.scale, used: (found.scale || sheet)?.label ?? null, says: said?.says ?? null, n: said?.n ?? 0,
    views: found.views.map((v) => ({ label: v.label, ratio: v.ratio, from: v.from, n: v.n, bbox: v.bbox, against: v.against })) };
}
console.log(JSON.stringify(out));
process.exit(0);
