/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// The interface of 3.8.0 as people use it. Run by test_upgrades38.py:
//   node upgrades38.js <page URL with #token=...> <JSON: ids of open files, folder for pictures>
// Prints one JSON object with what it found.
const { chromium } = require("playwright");

(async () => {
  const [url, extra] = process.argv.slice(2);
  const cfg = JSON.parse(extra);
  const out = { errors: [] };
  const browser = await chromium.launch();
  const open = async (id, width = 1280) => {
    const page = await browser.newPage({ viewport: { width, height: 800 } });
    page.setDefaultTimeout(15000);
    page.on("pageerror", (e) => out.errors.push(String(e.stack || e)));
    page.on("console", (m) => { if (m.type() === "error") out.errors.push(m.text()); });
    await page.goto(url + (id ? "&open=" + id : ""));
    await page.waitForSelector(id ? ".page .textLayer span" : "#home-host:not([hidden])");
    await page.waitForTimeout(400);
    return page;
  };
  const shot = async (page, name) => { if (cfg.shots) await page.screenshot({ path: `${cfg.shots}/${name}.png` }); };
  const parts = {
    // Edit has its own button and tools, beside Annotate & sign.
    async edit() {
      const page = await open(cfg.report), seen = (out.edit = { fits: {} });
      const bar = () => page.evaluate(() => ({
        shown: !reader.annotbar.hidden, name: reader.annotbar.getAttribute("aria-label"), mode: reader.editMode,
        pressed: [...document.querySelectorAll(".rd-toolbar button[aria-pressed='true'] span")].map((s) => s.textContent),
        tools: [...reader.annotbar.querySelectorAll(".rd-tool:not(.rd-morebar)")].filter((b) => b.offsetWidth).map((b) => b.textContent.trim()),
        lines: [...reader.annotbar.querySelectorAll(".rd-sep")].filter((s) => s.offsetWidth).length }));
      const press = async (name) => { await page.click(`.rd-toolbar button:has-text("${name}")`); await page.waitForTimeout(150); return bar(); };
      seen.edit = await press("Edit");
      // One click on Edit, one on a line: the line can be changed.
      await page.click(".page[data-page-number='1'] .textLayer span:has-text('Page 1 of the report')");
      seen.opened = await page.waitForSelector(".rd-textedit-box").then(() => true, () => false);
      await page.keyboard.press("Escape");
      seen.annotate = await press("Annotate & sign");
      await page.keyboard.press("d");
      seen.draw = await bar();
      seen.back = await press("Edit");
      await page.keyboard.press("Escape");
      seen.escape = await bar();
      await page.keyboard.press("Escape");
      seen.closed = { ...(await bar()), focus: await page.evaluate(() => document.activeElement.textContent.trim()) };
      await page.evaluate(() => reader.useTool("REDACT"));
      seen.redact = await bar();
      // Find opens over it and gives it back with its tool.
      await page.keyboard.press("Control+f");
      await page.keyboard.press("Escape");
      seen.afterFind = await bar();
      // With changes to save and a sheet's scale set, both bars fit in every window.
      await page.evaluate(() => { reader.scaleLabel.textContent = "1/4\" = 1'-0\""; reader.saveNowBtn.hidden = reader.undoNowBtn.hidden = false; });
      for (const width of [1440, 1280, 1245, 1240, 1100, 1024, 900, 820, 761, 760, 600, 500, 480, 390]) {
        await page.setViewportSize({ width, height: 800 });
        await page.waitForTimeout(150);
        seen.fits[width] = await page.evaluate(() => [document.querySelector(".rd-toolbar"), reader.annotbar].map((b) => Math.max(0, b.scrollWidth - b.clientWidth)));
        if (width === 1280 || width === 480) await shot(page, `edit_${width}`);
      }
      await page.close();
    },
  };
  try {
    await Promise.all(Object.entries(parts).filter(([name]) => !cfg.only || cfg.only === name)
      .map(([name, part]) => part().catch((e) => out.errors.push(`${name}: ${e.stack || e}`))));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
