/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Measuring on scans, in a browser. Run by test_measuring_scans.py:
//   node scans.js <page URL with #token=...> <corners of a room, as JSON> <ids: without and with recognised text> [folder for pictures]
// Prints one JSON object with what it found.
const { chromium } = require("playwright");

(async () => {
  const [url, room, plain, read, shots] = process.argv.slice(2), [a, b, c, d] = JSON.parse(room), out = { errors: [] };
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1500, height: 950 } });
  const open = async (id) => {
    const page = await context.newPage();
    page.on("pageerror", (e) => out.errors.push(String(e.message || e)));
    await page.goto(url + "&open=" + id);
    await page.waitForSelector(".page canvas", { timeout: 60000 });
    await page.waitForFunction(() => reader.doc && reader.loading.hidden, null, { timeout: 30000 });
    await page.evaluate(() => { reader.toggleScaleBar(true); reader._toggleMeasPanel(true); reader.pdfViewer.currentScale = 2; reader.measureTool("distance"); });
    await page.waitForFunction(() => reader._geometry(1) && reader.activeTab.checked?.get(1), null, { timeout: 60000 });
    await page.waitForTimeout(400);
    const at = (p) => page.evaluate((p) => {
      const v = reader.pdfViewer.getPageView(0), box = reader.container, q = v.viewport.convertToViewportPoint(...p);
      box.scrollLeft = v.div.offsetLeft + q[0] - box.clientWidth / 2; box.scrollTop = v.div.offsetTop + q[1] - box.clientHeight / 2;
      const r = v.div.getBoundingClientRect();
      return [r.left + v.div.clientLeft + q[0], r.top + v.div.clientTop + q[1]];
    }, p);
    const click = async (...points) => {  // (a little beside each, as a hand would)
      for (const p of points) { await at(p); await page.waitForTimeout(120); const [x, y] = await at(p); await page.mouse.move(x + 3, y - 2); await page.waitForTimeout(80); await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(400); }
    };
    const state = () => page.evaluate(() => ({ button: reader.scaleLabel.textContent, check: reader.scaleCheck.hidden ? null : reader.scaleCheck.textContent.trim(),
      toast: [...document.querySelectorAll(".rd-toast")].filter((t) => !t.hidden).map((t) => t.textContent).join(" "), note: document.querySelector(".rd-mnote")?.textContent || "",
      rows: [...document.querySelectorAll(".rd-mval")].map((e) => e.firstChild.textContent) }));
    const known = async (from, to, length) => {
      await page.evaluate(() => reader.measureTool("calibrate"));
      await click(from, to);
      await page.fill(".rd-dialog input[type=text]", length);
      await page.waitForTimeout(150);
      const said = await page.locator(".rd-dialog").innerText();
      if (shots) await page.screenshot({ path: `${shots}/ask${length.replace(/\W/g, "")}.png` });
      await page.locator(".rd-dialog button", { hasText: "Set the scale" }).click();
      await page.waitForTimeout(300);
      return said;
    };
    return { page, click, state, known };
  };
  try {
    let t = await open(plain);
    out.scan = await t.page.evaluate(() => reader._geometry(1).scan);
    await t.known(a, b, "12'-6\"");
    const toast = (await t.state()).toast;
    await t.click(a, b); await t.click(b, c);
    out.off = await t.page.evaluate((want) => reader.activeTab.measures.flatMap((m) => m.pts).map((p) => Math.min(...want.map((q) => Math.hypot(p[0] - q[0], p[1] - q[1])))), [a, b, c]);
    out.one = { ...(await t.state()), toast };
    out.asks = await t.known(b, c, "12'");
    out.both = await t.state();
    await t.page.evaluate(() => reader.measureTool("area"));
    await t.click(a, b, c, d); await t.page.keyboard.press("Enter"); await t.page.waitForTimeout(300);
    out.both.area = (await t.state()).rows.at(-1);
    if (shots) await t.page.screenshot({ path: `${shots}/both.png` });
    await t.page.close();
    t = await open(plain);
    out.kept = (await t.state()).button;
    const name = await t.page.evaluate(() => reader.doc.fingerprints[0]);
    await t.page.close();

    t = await open(read);
    const first = await t.state();
    out.same = name === await t.page.evaluate(() => reader.doc.fingerprints[0]);
    await t.click(a, b); await t.click(b, c);
    out.read = { ...first, ...(({ rows, note }) => ({ rows, note }))(await t.state()) };
    if (shots) await t.page.screenshot({ path: `${shots}/read.png` });
  } catch (e) {
    out.errors.push(String(e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
