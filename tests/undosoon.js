/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Ctrl+Z pressed while the change it belongs to is still being written or
// shown again, in a browser (it was ignored).
// Run by test_undo_soon_ui.py: node undosoon.js <page URL with #token=...> <2-page blank PDF>
const { chromium } = require("playwright");

(async () => {
  const [url, id] = process.argv.slice(2);
  const out = {};
  const browser = await chromium.launch();
  try {
    const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
    let wait = 0;  // how long the app takes to answer
    const started = [];
    await page.route("**/api/form/add", async (route) => { started.push(1); await new Promise((r) => setTimeout(r, wait)); await route.continue(); });
    await page.goto(url + "&open=" + id);
    await page.waitForSelector('.page[data-page-number="1"] canvas', { timeout: 60000 });
    await page.waitForFunction(() => reader.doc && reader.loading.hidden, null, { timeout: 30000 });
    await page.keyboard.press("Control+k");
    await page.waitForSelector("#palette-input");
    await page.fill("#palette-input", "Prepare form");
    await page.keyboard.press("Enter");
    await page.waitForSelector(".rd-formmodebar:not([hidden])");
    const at = await page.locator('.page[data-page-number="1"]').boundingBox();
    const fields = () => page.evaluate(() => document.querySelectorAll(".rd-formfield").length);
    // When nothing is written or shown any more: how many fields there are.
    const settled = async () => {
      let same = 0, last = -1;
      for (let i = 0; i < 100 && same < 8; i++) {
        await page.waitForTimeout(100);
        const now = await page.evaluate(() => (reader.doc && reader.loading.hidden && document.querySelector('.page[data-page-number="1"] canvas')
          ? document.querySelectorAll(".rd-formfield").length : -2));
        same = now === last && now >= 0 ? same + 1 : 0;
        last = now;
      }
      return last;
    };
    const add = async (n) => {
      const before = started.length;
      await page.click('.rd-formmodebar [data-form-tool="checkbox"]');
      await page.mouse.click(at.x + 80 + 60 * n, at.y + 160);
      while (started.length === before) await page.waitForTimeout(5);
    };

    // The very first change, taken back while it is still being written.
    wait = 500;
    await add(0);
    await page.keyboard.press("Control+z");
    out.whileWritten = await settled();
    await page.keyboard.press("Control+y");
    out.redone = await settled();

    // Three more, then Ctrl+Z three times in a row: each lands while the one before is shown again.
    wait = 0;
    for (const n of [1, 2, 3]) { await add(n); out.added = await settled(); }
    for (let i = 0; i < 3; i++) await page.keyboard.press("Control+z");
    out.threeBack = await settled();
    for (let i = 0; i < 2; i++) await page.keyboard.press("Control+Shift+z");
    out.twoAgain = await settled();
    out.fields = await fields();
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
