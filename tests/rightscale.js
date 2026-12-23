/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Measuring at the scale a sheet's dimensions give, in a browser. Run by test_right_scale.py:
//   node rightscale.js <page URL with #token=...> <ids of the opened drawings: right, small, views, hand>
// Prints one JSON object with what it found.
const { chromium } = require("playwright");

(async () => {
  const [url, ...ids] = process.argv.slice(2), out = { errors: [] };
  const browser = await chromium.launch();
  const open = async (id, before) => {
    const page = await (await browser.newContext({ viewport: { width: 1500, height: 950 } })).newPage();
    page.on("pageerror", (e) => out.errors.push(String(e.message || e)));
    await page.goto(url + "&open=" + id);
    await page.waitForSelector(".page canvas", { timeout: 60000 });
    await page.waitForFunction(() => reader.doc && reader.loading.hidden, null, { timeout: 30000 });
    if (before) await page.evaluate(before);
    await page.evaluate(() => { reader.toggleScaleBar(true); reader._toggleMeasPanel(true); reader.pdfViewer.currentScale = 2; reader.measureTool("distance"); });
    await page.waitForFunction(() => reader.activeTab.checked?.get(1), null, { timeout: 30000 });
    await page.waitForTimeout(400);
    const at = (p) => page.evaluate((p) => {
      const v = reader.pdfViewer.getPageView(0), c = reader.container, q = v.viewport.convertToViewportPoint(...p);
      c.scrollLeft = v.div.offsetLeft + q[0] - c.clientWidth / 2; c.scrollTop = v.div.offsetTop + q[1] - c.clientHeight / 2;
      const r = v.div.getBoundingClientRect();
      return [r.left + v.div.clientLeft + q[0], r.top + v.div.clientTop + q[1]];
    }, p);
    const measure = async (a, b) => {
      for (const p of [a, b]) { await at(p); await page.waitForTimeout(120); const [x, y] = await at(p); await page.mouse.move(x, y); await page.waitForTimeout(80); await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(400); }
    };
    const state = () => page.evaluate(() => ({ button: reader.scaleLabel.textContent, check: reader.scaleCheck.hidden ? null : reader.scaleCheck.textContent.trim(),
      kind: reader.scaleCheck.className.replace("rd-scalecheck", "").trim(), use: reader.scaleCheckUse.hidden ? "" : reader.scaleCheckUse.textContent,
      toast: [...document.querySelectorAll(".rd-toast")].filter((t) => !t.hidden).map((t) => t.textContent).join(" "),
      rows: [...document.querySelectorAll(".rd-mval")].map((e) => [...e.childNodes].map((c) => c.textContent)) }));
    return { page, measure, state };
  };
  try {
    const [right, small, views, hand] = ids;
    let t = await open(right);
    const first = await t.state();
    await t.measure([100, 300], [325, 300]);
    out.right = { ...first, rows: (await t.state()).rows };

    t = await open(small);
    const told = await t.state();
    await t.measure([97, 291], [97 + 225 * 0.97, 291]);
    out.small = { ...told, rows: (await t.state()).rows, picked: await t.page.evaluate(() => reader.sheetScaleSelect.selectedOptions[0].textContent) };

    t = await open(views);
    const parts = await t.state(), mm = 72 / 25.4;
    await t.measure([80, 480], [80 + 42 * mm, 480]);
    await t.measure([560, 120], [560 + 30 * mm, 120]);
    out.views = { ...parts, rows: (await t.state()).rows };

    t = await open(hand, () => { reader.activeTab.scales = { 1: { ratio: 48, units: "ft", label: "1/4\" = 1'-0\"" } }; });
    out.hand = await t.state();
    await t.page.evaluate(() => reader.scaleCheckUse.click());
    await t.measure([50, 150], [50 + 112.5, 150]);
    out.used = await t.state();
  } catch (e) {
    out.errors.push(String(e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
