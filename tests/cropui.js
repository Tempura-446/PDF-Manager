/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Crop in a browser, on a page that was cropped before and in a view that is
// turned: the frame is put around a word as it is on the screen, and that
// word has to be what is left. Run by test_crop_ui.py:
//   node cropui.js <page URL with #token=...> <id of an opened PDF> <folder for pictures, or "">
// Prints one JSON object with what it found.
const { chromium } = require("playwright");

(async () => {
  const [url, id, folder] = process.argv.slice(2);
  const out = { errors: [], runs: [] };
  const browser = await chromium.launch();
  try {
    const page = await (await browser.newContext({ viewport: { width: 1300, height: 900 } })).newPage();
    page.on("pageerror", (e) => out.errors.push(String(e.message || e)));
    await page.goto(url + "&open=" + id);
    await page.waitForSelector(".textLayer span", { timeout: 60000 });
    await page.waitForFunction(() => reader.doc && reader.loading.hidden, null, { timeout: 30000 });
    const words = () => page.evaluate(async () => {
      const text = await (await reader.doc.getPage(1)).getTextContent();
      return text.items.map((i) => i.str.trim()).filter(Boolean);
    });
    out.before = await words();
    for (const remove of [false, true]) {
      if (!remove) await page.evaluate(() => reader.rotate(90));  // (Undo keeps the view)
      await page.waitForFunction(() => {
        const span = [...document.querySelectorAll(".textLayer span")].find((s) => s.textContent.includes("Here"));
        const r = span?.getBoundingClientRect();
        return r && r.height > r.width;
      }, null, { timeout: 15000 });
      await page.evaluate(() => reader.openCropMode());
      await page.waitForSelector(".rd-crop-box", { timeout: 15000 });
      await page.evaluate((take) => {
        const r = [...document.querySelectorAll(".textLayer span")].find((s) => s.textContent.includes("Here")).getBoundingClientRect();
        const o = document.querySelector(".rd-crop-overlay").getBoundingClientRect();
        const [w, h] = reader._cropPageSize, x = (v) => ((v - o.left) / o.width) * w, y = (v) => ((o.bottom - v) / o.height) * h;
        reader._cropRect = [x(r.left) - 4, y(r.bottom) - 4, x(r.right) + 4, y(r.top) + 4];
        reader._renderCropBox();
        reader.cropPermanent.checked = take;
      }, remove);
      if (folder) await page.screenshot({ path: `${folder}/crop-${remove}.png` });
      await page.evaluate(() => { for (const t of document.querySelectorAll(".rd-toast, .toast")) t.textContent = ""; });
      await page.evaluate(() => reader.applyCrop());
      await page.waitForFunction(() => reader.doc && reader.loading.hidden, null, { timeout: 30000 });
      out.runs.push({ remove, words: await words(), said: await page.evaluate(() => document.body.innerText.match(/Cropped[^\n]*/)?.[0] || ""),
        size: await page.evaluate(async () => { const v = (await reader.doc.getPage(1)).view; return [v[2] - v[0], v[3] - v[1]].map(Math.round); }),
        chapters: await page.evaluate(async () => ((await reader.doc.getOutline()) || []).map((i) => i.title)) });
      if (folder) await page.screenshot({ path: `${folder}/cropped-${remove}.png` });
      if (!remove) {
        await page.keyboard.press("Control+z");
        await page.waitForFunction(async () => {
          if (!reader.doc || !reader.loading.hidden) return false;
          const view = (await reader.doc.getPage(1)).view;
          return view[2] - view[0] === 200;
        }, null, { timeout: 15000 });
      }
    }
  } catch (e) {
    out.errors.push(String(e.stack || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
