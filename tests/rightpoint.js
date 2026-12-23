/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Measuring says when it isn't sure, in a browser: two walls close together,
// a point placed by hand, Check and Keep it, rounding, and what is exported.
// Run by test_right_point_ui.py:
//   node rightpoint.js <page URL with #token=...> <id of an opened drawing>
// Prints one JSON object with what it found.
const { chromium } = require("playwright");

(async () => {
  const [url, id] = process.argv.slice(2);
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
      reader.pdfViewer.currentScale = 1;
      reader.measureTool("distance");
    });
    await page.waitForFunction(() => reader._geometry(1), null, { timeout: 20000 });
    await page.waitForTimeout(500);
    const at = (p) => page.evaluate((p) => {
      const v = reader.pdfViewer.getPageView(0), r = v.div.getBoundingClientRect(), q = v.viewport.convertToViewportPoint(...p);
      return [r.left + v.div.clientLeft + q[0], r.top + v.div.clientTop + q[1]];
    }, p);
    const move = async (p) => { const [x, y] = await at(p); await page.mouse.move(x, y); await page.waitForTimeout(80); };
    const click = async (p) => { await move(p); await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(400); };
    const hint = () => page.evaluate(() => document.querySelector(".rd-snap-hint")?.textContent || "");
    const rows = () => page.$$eval(".rd-mval", (l) => l.map((e) => [...e.childNodes].map((c) => c.textContent)));
    const labels = () => page.$$eval("svg.rd-measures .rd-measure-label:not(.rd-snap-hint)", (l) => l.map((e) => e.textContent));

    // From a lone line's end (exact) to the end of one of two lines 100 mm apart (4 px beside it).
    await click([51, 151]);
    await move([249, 152]);
    out.hint = await hint();
    out.loupe = await page.evaluate(() => !!document.querySelector(".rd-loupe"));
    await page.mouse.down(); await page.mouse.up();
    await page.waitForTimeout(400);
    out.doubt = { rows: await rows(), labels: await labels(), pts: await page.evaluate(() => reader.activeTab.measures[0].pts) };

    // Check goes to the point, close enough to tell them apart; Keep it settles it.
    await page.locator(".rd-mcheck").click();
    await page.waitForTimeout(900);
    out.zoomed = await page.evaluate(() => reader.pdfViewer.currentScale);
    out.shown = await page.evaluate(() => {
      const v = reader.pdfViewer.getPageView(0), r = v.div.getBoundingClientRect(), c = reader.container.getBoundingClientRect();
      const q = v.viewport.convertToViewportPoint(...reader.activeTab.measures[0].pts[1]), x = r.left + q[0], y = r.top + q[1];
      return x > c.left && x < c.right && y > c.top && y < c.bottom;
    });
    await page.locator(".rd-toast button", { hasText: "Keep it" }).click();
    await page.waitForTimeout(200);
    out.kept = await rows();
    await page.keyboard.press("Control+z");
    await page.waitForTimeout(200);
    out.undone = await rows();
    await page.evaluate(() => { reader.clearMeasures(); reader.measureTool(null); reader.pdfViewer.currentScale = 1; reader.measureTool("distance"); });
    await page.waitForTimeout(500);

    // Tab says which one is meant: then there's no doubt left.
    await click([51, 151]);
    await move([249, 152]);
    await page.keyboard.press("Tab");
    await page.waitForTimeout(80);
    out.tabHint = await hint();
    await page.mouse.down(); await page.mouse.up();
    await page.waitForTimeout(400);
    out.tabbed = { rows: await rows(), pts: await page.evaluate(() => reader.activeTab.measures.at(-1).pts) };

    // The same point twice is no measurement.
    await click([51, 151]);
    await click([50.5, 150]);
    out.same = await page.evaluate(() => [reader.activeTab.measures.length, document.querySelector(".rd-toast")?.textContent || ""]);
    await page.keyboard.press("Escape");

    // Placed by hand, on nothing.
    await click([150, 300]);
    await click([250, 330]);
    out.free = (await rows()).at(-1);

    // Moved whole, it's as sure as before; a point nudged by hand is placed by hand.
    const acc = () => page.evaluate(() => { const m = reader.activeTab.measures[0]; return m.pts.map((p) => m.acc.findLast((a) => a[0] === p[0] && a[1] === p[1])?.slice(2)); });
    const before = await acc();
    await page.evaluate(() => { reader.selected = { id: reader.activeTab.measures[0].id, index: null }; });
    await page.keyboard.press("ArrowUp");
    await page.waitForTimeout(100);
    out.movedWhole = JSON.stringify(await acc()) === JSON.stringify(before);
    await page.evaluate(() => { reader.selected = { id: reader.activeTab.measures[0].id, index: 1 }; });
    await page.keyboard.press("ArrowUp");
    await page.waitForTimeout(100);
    out.nudged = (await rows())[0];
    await page.keyboard.press("Control+z");
    await page.keyboard.press("Control+z");
    await page.waitForTimeout(100);

    // One saved by an earlier version says nothing it doesn't know; a broken note is left out.
    out.older = await page.evaluate(async () => {
      const tab = reader.activeTab, kept = tab.measures;
      const saved = kept.slice(0, 1).map(({ acc, ...m }) => m), broken = saved.map((m) => ({ ...m, acc: "?" })), short = saved.map((m) => ({ ...m, acc: [[1, 2], null, ["x", 1, 2, 3]] }));
      const key = Object.keys(localStorage).find((k) => k.startsWith("pdfm-measures:")), was = key && localStorage.getItem(key), said = [];
      for (const measures of [saved, broken, short]) {
        tab.measures = []; tab.measuresLoaded = false;
        if (key) localStorage.setItem(key, JSON.stringify({ measures, groups: [] }));
        reader._loadMeasures(); reader._drawAllMeasures();
        said.push([...document.querySelectorAll(".rd-mval")].map((e) => e.textContent).join("|"));
      }
      tab.measures = kept; reader._drawAllMeasures();
      if (was) localStorage.setItem(key, was);
      return key ? said : null;
    });

    // Finer and coarser.
    const round = page.locator('select[aria-label="Round to"]');
    out.choices = await round.locator("option").allTextContents();
    await round.selectOption("0.01");
    await page.waitForTimeout(150);
    out.fine = (await rows())[0];
    await round.selectOption("10");
    await page.waitForTimeout(150);
    out.coarse = (await rows())[0];
    await round.selectOption("");
  } catch (e) {
    out.errors.push(String(e.stack || e));
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
