/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// The text in form fields grows and shrinks with the page. Run by
// test_form_zoom.py:
//   node formzoom.js <page URL with #token=...> <file id>
// Prints one JSON object: for each step, what each field looks like.
const { chromium } = require("playwright");

(async () => {
  const [url, id] = process.argv.slice(2);
  const out = { errors: [], steps: {} };
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  page.on("pageerror", (e) => out.errors.push(String(e.message || e)));
  try {
    await page.goto(`${url}&open=${id}`);
    await page.waitForFunction(() => typeof reader !== "undefined" && !!reader?.doc && reader.loading.hidden  // eslint-disable-line no-undef
      && document.querySelectorAll(".annotationLayer input, .annotationLayer textarea").length === 4, null, { timeout: 60000 });
    const look = async (step) => {
      await page.waitForTimeout(400);
      out.steps[step] = await page.evaluate(() => Object.fromEntries(
        [...document.querySelectorAll(".annotationLayer input, .annotationLayer textarea")].map((e) => [e.name, {
          // The text's size as a part of the page's width: the same at any zoom.
          size: (parseFloat(getComputedStyle(e).fontSize) / e.closest(".page").getBoundingClientRect().width) * 612,
          fits: e.tagName === "TEXTAREA" ? e.scrollHeight <= e.clientHeight + 2 : e.scrollWidth <= e.clientWidth + 2,
        }])));
    };
    const zoom = (z) => page.evaluate((v) => { reader.setZoom(v); }, z);  // eslint-disable-line no-undef
    await zoom(1);
    await look("start");
    await zoom(2.5);
    await look("in");
    await page.fill('input[name="Typed"]', "short");
    await look("typed");
    await zoom(0.5);
    await look("out");
    await page.fill('input[name="Typed"]', "typed while the page is small, and too long for the box it is in");
    await look("small");
    await zoom(2);
    await look("back");
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
