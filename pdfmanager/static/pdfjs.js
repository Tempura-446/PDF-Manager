/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Loads pdf.js (bundled in /static/pdfjs, see packaging/update_pdfjs.py) once
// for the whole app. The reader, the page previews and the page editors all
// share one background worker: pdf.js would otherwise start a new worker, and
// parse its 1.3 MB of code again, for every document it opens.
//
//   const task = await openDocument({ data, ...DOC_OPTIONS });   // a loading task
//   await destroyTask(task);                                      // when done with it
//
// The shared worker refuses to open a document while another is still being
// freed, so freeing is tracked here and opening waits for it.

export const BASE = new URL("/static/pdfjs/", location.href).href;

export const DOC_OPTIONS = {
  cMapUrl: BASE + "cmaps/", cMapPacked: true,
  standardFontDataUrl: BASE + "standard_fonts/", wasmUrl: BASE + "wasm/", iccUrl: BASE + "iccs/",
  isEvalSupported: false,
  enableHWA: false,
  // Never drop high-DPI scanned pages or camera photos: pdf.js's maxImageSize
  // removes oversized images (rendering blank pages) instead of resizing them.
  // canvasMaxAreaInBytes below safely downscales them via ImageResizer.
  maxImageSize: -1,
  canvasMaxAreaInBytes: 32 * 1024 * 1024,
};

export const VIEWER_MEMORY_OPTIONS = {
  maxCanvasPixels: 12 * 1024 * 1024,
  enableDetailCanvas: false,
  enableHWA: false,
};

let loading = null;
let library = null;  // pdf.js once loaded

export function loadPdfjs() {
  loading ||= (async () => {
    // The worker starts (and reads its 1.3 MB of code) while the library loads.
    const src = BASE + "build/pdf.worker.min.mjs";
    let worker = null;
    try { worker = new Worker(src, { type: "module" }); } catch (e) { /* pdf.js starts its own workers */ }
    try {
      const pdfjs = await import(BASE + "build/pdf.min.mjs");
      if (worker) pdfjs.GlobalWorkerOptions.workerPort = worker;
      else pdfjs.GlobalWorkerOptions.workerSrc = src;
      library = pdfjs;
      return pdfjs;
    } catch (e) {
      worker?.terminate();
      throw e;
    }
  })();
  loading.catch(() => { loading = null; });  // try again next time
  return loading;
}

const freeing = new Set();

/** Free a document's loading task. A document that won't let go within
 *  ``wait`` ms (pdf.js waiting for a piece of a file that will never come)
 *  is left behind with the worker it holds up: the documents opened after
 *  it get a new worker, so it can't hold them up too. */
export function destroyTask(task, wait = 10000) {
  if (!task) return Promise.resolve();
  let timer;
  const stuck = new Promise((resolve) => { timer = setTimeout(() => resolve("stuck"), wait); });
  const done = Promise.race([Promise.resolve().then(() => task.destroy()), stuck])
    .then((how) => { if (how === "stuck") freshWorker(); }, () => {})
    .finally(() => { clearTimeout(timer); freeing.delete(done); });
  freeing.add(done);
  return done;
}

function freshWorker() {
  const options = library?.GlobalWorkerOptions;
  if (!options?.workerPort) return;  // (pdf.js starts a worker per document then: nothing shared to hold up)
  const prev = options.workerPort;
  try {
    options.workerPort = new Worker(BASE + "build/pdf.worker.min.mjs", { type: "module" });
    if (prev && prev !== options.workerPort) {
      try { prev.terminate?.(); } catch (_) {}
    }
  } catch (e) { /* the old one stays */ }
}

export function zeroCanvas(canvas) {
  if (!canvas) return;
  try { canvas.width = 0; canvas.height = 0; } catch (_) {}
}

export function trimPdfViewerMemory(pdfViewer, doc, { aggressive = false, keepAdjacent = true } = {}) {
  if (pdfViewer) {
    const keepIds = new Set();
    if (!aggressive) {
      const visibleIds = pdfViewer._getVisiblePages?.()?.ids;
      if (visibleIds && visibleIds.size) {
        for (const id of visibleIds) {
          keepIds.add(id);
          if (keepAdjacent) {
            keepIds.add(id - 1);
            keepIds.add(id + 1);
          }
        }
      } else if (pdfViewer.currentPageNumber) {
        keepIds.add(pdfViewer.currentPageNumber);
        if (keepAdjacent) {
          keepIds.add(pdfViewer.currentPageNumber - 1);
          keepIds.add(pdfViewer.currentPageNumber + 1);
        }
      }
      if (!aggressive && keepIds.size === 0) return;
    }
    const candidates = new Set();
    const cached = pdfViewer.getCachedPageViews?.();
    if (cached) {
      for (const pv of cached) candidates.add(pv);
    }
    if (Array.isArray(pdfViewer._pages)) {
      for (const pv of pdfViewer._pages) {
        if (pv && (pv.renderingState !== 0 || pv.canvas)) candidates.add(pv);
      }
    }
    for (const pv of candidates) {
      if (!pv || keepIds.has(pv.id)) continue;
      if (!aggressive && pv.renderingState === 1) continue;
      const canvases = pv.div ? [...pv.div.querySelectorAll("canvas")] : (pv.canvas ? [pv.canvas] : []);
      try { pv.reset?.(); } catch (_) {}
      for (const c of canvases) {
        if (!c.isConnected || aggressive) zeroCanvas(c);
      }
    }
  }
  if (doc) {
    try { doc.cleanup?.(!aggressive)?.catch?.(() => {}); } catch (_) {}
  }
}

/** pdfjs.getDocument(), once every document being freed is gone. */
export async function openDocument(params) {
  const pdfjs = await loadPdfjs();
  while (freeing.size) await Promise.all([...freeing]);
  return pdfjs.getDocument(params);
}
