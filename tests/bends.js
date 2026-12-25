/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Path and Area along a drawing's curves, in a browser. Run by test_bends.py:
//   node bends.js <page URL with #token=...> <id of an opened drawing> [folder for pictures]
// Prints one JSON object with what it found.
const { chromium } = require("playwright");

(async () => {
  const [url, id, shots] = process.argv.slice(2);
  const out = { errors: [] };
  const browser = await chromium.launch();
  try {
    const page = await (await browser.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
    page.on("pageerror", (e) => out.errors.push(String(e.message || e)));
    await page.goto(url + "&open=" + id);
    await page.waitForSelector(".page canvas", { timeout: 60000 });
    await page.waitForFunction(() => reader.doc && reader.loading.hidden, null, { timeout: 30000 });
    await page.evaluate(() => {
      reader.toggleScaleBar(true);
      reader.activeTab.scales = { 1: { ratio: 100, units: "m", label: "1:100" } };
      reader._toggleMeasPanel(true);
      reader.pdfViewer.currentScale = 1.2;
      reader.measureTool("path");
    });
    await page.waitForFunction(() => reader._geometry(1), null, { timeout: 20000 });
    await page.waitForTimeout(500);
    const at = (p) => page.evaluate((p) => {
      const v = reader.pdfViewer.getPageView(0), r = v.div.getBoundingClientRect(), q = v.viewport.convertToViewportPoint(...p);
      return [r.left + v.div.clientLeft + q[0], r.top + v.div.clientTop + q[1]];
    }, p);
    const move = async (p, steps = 1) => { const [x, y] = await at(p); await page.mouse.move(x, y, { steps }); await page.waitForTimeout(80); };
    const click = async (p) => { await move(p); await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(400); };
    const last = () => page.evaluate(() => { const m = reader.activeTab.measures.at(-1); return { pts: m.pts, arcs: (m.arcs || []).map((a) => a[4]), holes: m.holes }; });
    const real = async () => (await page.$$eval(".rd-mval", (l) => l.map((e) => e.firstChild.textContent))).at(-1);
    const labels = () => page.$$eval("svg.rd-measures .rd-measure-label:not(.rd-snap-hint)", (l) => l.map((e) => [...e.children].map((c) => c.textContent)));
    const shot = async (name) => { if (shots) await page.screenshot({ path: `${shots}/${name}.png` }); };

    // A wall, its round corner and the wall after it.
    await click([100, 100]);
    await click([300, 100]);
    await move([350, 150]);
    out.hover = (await labels()).at(-1);
    await shot("hover");
    await click([350, 150]);
    await click([350, 300]);
    await page.keyboard.press("Enter");
    out.path = { ...(await last()), value: await real(), drawn: await page.$$eval("svg.rd-measures path.rd-measure-path", (l) => l.length) };

    // C: straight from point to point.
    await page.keyboard.press("c");
    out.button = await page.locator(".rd-scalebar button, .rd-morepanel button", { hasText: "Curves" }).getAttribute("aria-pressed");
    await click([100, 100]); await click([300, 100]); await click([350, 150]); await page.keyboard.press("Enter");
    out.straight = { ...(await last()), value: await real() };
    await page.keyboard.press("c");

    // The room: its area, less a round column.
    await page.evaluate(() => reader.measureTool("area"));
    for (const p of [[100, 100], [300, 100], [350, 150], [350, 300], [100, 300]]) await click(p);
    await page.keyboard.press("Enter");
    out.room = { ...(await last()), value: await real() };
    await page.evaluate(() => reader.measureTool("cutout"));
    for (const p of [[240, 200], [200, 240], [160, 200], [200, 160]]) await click(p);
    await page.keyboard.press("Enter");
    out.less = { ...(await last()), value: await real() };
    await shot("room");

    // A corner dragged off the curve makes it straight there; undo brings it back.
    await page.evaluate(() => reader.measureTool("area"));
    await move([350, 150]);
    await page.mouse.down(); await move([330, 170], 6); await page.mouse.up(); await page.waitForTimeout(200);
    out.dragged = await last();
    await page.keyboard.press("Control+z"); await page.waitForTimeout(200);
    out.undone = await last();
    // Moved whole, its curves go with it.
    await page.evaluate(() => { reader.selected = { id: reader.activeTab.measures.at(-1).id, index: null }; });
    await page.keyboard.press("ArrowRight"); await page.waitForTimeout(100);
    out.moved = { ...(await last()), value: await real() };
    await page.keyboard.press("Control+z");
    // A point put on the curve: two curves that make the same area.
    const mid = [300 + 50 * Math.SQRT1_2, 150 - 50 * Math.SQRT1_2];
    await move(mid);
    await page.keyboard.down("Shift"); await page.mouse.down(); await page.mouse.up(); await page.keyboard.up("Shift"); await page.waitForTimeout(200);
    out.split = { ...(await last()), value: await real() };
    // ... and taken away again: one.
    await page.keyboard.press("Delete"); await page.waitForTimeout(200);
    out.joined = { ...(await last()), value: await real() };

    // Kept with the file.
    out.back = await page.evaluate(async () => {
      const tab = reader.activeTab;
      reader._drawAllMeasures();
      await new Promise((r) => setTimeout(r, 600));
      const n = tab.measures.length, was = JSON.stringify(tab.measures.map((m) => m.arcs || []));
      tab.measures = []; tab.measuresLoaded = false;
      reader._loadMeasures(); reader._drawAllMeasures();
      return tab.measures.length === n && JSON.stringify(tab.measures.map((m) => m.arcs || [])) === was;
    });

    // Into the PDF.
    await page.evaluate(() => { reader._measuresIntoPdf(); });
    await page.locator("dialog button, .rd-dialog button", { hasText: "Put them in the PDF" }).click();
    await page.waitForFunction(() => !reader.activeTab.measures.length, null, { timeout: 20000 });
    out.pdf = await page.evaluate(async () => {
      const list = await (await reader.doc.getPage(1)).getAnnotations();
      return list.filter((a) => a.vertices || a.lineCoordinates).map((a) => [a.subtype, [...(a.vertices || [])], a.contentsObj?.str]);
    });
  } catch (e) {
    out.errors.push(String(e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
