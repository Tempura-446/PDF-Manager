/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// The reader's bars, Book View and the Bookshelf in a browser. Run by test_reading_ui.py:
//   node readingui.js <page URL with #token=...> <id of an opened PDF> <a folder for the Bookshelf> <folder for pictures, or "">
// Prints one JSON object with what it found.
const { chromium } = require("playwright");

(async () => {
  const [url, id, shelf, folder] = process.argv.slice(2);
  const out = { errors: [], bars: {}, cards: {}, book: {} };
  const browser = await chromium.launch();
  const open = async (width, height, { file = false, saved = {} } = {}) => {
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion: "reduce" });
    await context.addInitScript((all) => { for (const [k, v] of Object.entries(all)) if (!localStorage.getItem(k)) localStorage.setItem(k, v); }, saved);
    const page = await context.newPage();
    page.on("pageerror", (e) => out.errors.push(`${width}: ${e.message || e}`));
    await page.goto(url + (file ? "&open=" + id : ""));
    if (file) {
      await page.waitForSelector(".textLayer span", { timeout: 60000 });
      await page.waitForFunction(() => reader?.doc && reader.loading.hidden, null, { timeout: 30000 });
    }
    return page;
  };
  const shot = (page, name) => (folder ? page.screenshot({ path: `${folder}/${name}.png` }) : null);

  // The colour and the size the bar shows are the ones used.
  const drawing = async () => {
    const page = await open(1280, 800, { file: true, saved: { "pdfm-annot": JSON.stringify({ color: 3, size: { text: 24, ink: 8, mark: 20 } }) } });
    await page.evaluate(() => reader.useTool("FREETEXT"));
    await page.waitForTimeout(300);
    const box = await page.locator(".pdfViewer .page").first().boundingBox();
    await page.mouse.click(box.x + 120, box.y + 300);
    await page.waitForSelector(".freeTextEditor .internal");
    await page.keyboard.type("Hello");
    out.drawn = await page.evaluate(() => {
      const look = getComputedStyle(document.querySelector(".freeTextEditor .internal"));
      const scale = document.querySelector(".pdfViewer .page").getBoundingClientRect().width / 612;
      return { shown: document.querySelector(".rd-swatch[aria-pressed=true]").title, text: look.color, size: Math.round(parseFloat(look.fontSize) / scale) };
    });
    await page.keyboard.press("Escape");
    await page.evaluate(() => reader.useTool("INK"));
    await page.waitForTimeout(300);
    await page.mouse.move(box.x + 150, box.y + 400);
    await page.mouse.down();
    for (let i = 1; i < 10; i++) await page.mouse.move(box.x + 150 + i * 12, box.y + 400 + (i % 2) * 20);
    await page.mouse.up();
    await page.waitForSelector("svg.draw");
    out.drawn.pen = await page.evaluate(() => document.querySelector("svg.draw").getAttribute("stroke"));
  };

  // The bars, from a small window to a wide one.
  const bars = async (width) => {
    const page = await open(width, 800, { file: true });
    const measure = (name) => page.evaluate((sel) => {
      const bar = document.querySelector(sel), close = bar.lastElementChild.getBoundingClientRect();
      return { over: bar.scrollWidth - bar.clientWidth, close: close.width > 0 && close.right <= innerWidth };
    }, name);
    const seen = out.bars[width] = {};
    await page.evaluate(() => reader.measureTool("area"));
    await page.waitForTimeout(250);
    seen.measuring = await measure(".rd-scalebar");
    const more = page.locator(".rd-scalebar .rd-morebar");
    if (await more.count() && await more.isVisible()) await more.click();
    await shot(page, `measuring_${width}`);
    seen.circle = await page.evaluate(() => {
      const r = document.querySelector("button[data-measure='circle']").getBoundingClientRect();
      const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return r.width > 0 && r.right <= innerWidth && !!top?.closest("button[data-measure='circle']");
    });
    // The magnet's choices can be clicked, wherever its button is.
    const magnet = page.locator("button[aria-haspopup='true']", { hasText: "Snap" });
    if (!await magnet.isVisible()) await more.click();
    await magnet.click();
    seen.magnet = await page.evaluate(() => {
      const box = document.querySelector(".rd-snapmenu .rd-snapmaster input"), r = box.getBoundingClientRect();
      return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === box;
    });
    await page.evaluate(() => { reader.toggleScaleBar(false); reader.useTool("SHAPES"); reader._setEditMode("SQUARE", true); });
    await page.waitForTimeout(250);
    seen.shapes = await measure(".rd-annotbar");
    await shot(page, `shapes_${width}`);
    // With a change to save, and a scale: Save, Undo and Scale beside each other.
    await page.evaluate(() => { reader.closeAnnotate(); return reader.rotatePages ? reader.rotatePages([1], 90) : null; });
    await page.evaluate(() => { reader.undoNowBtn.hidden = reader.saveNowBtn.hidden = false; });
    await page.waitForTimeout(250);
    seen.toolbar = await page.evaluate(() => {
      const bar = document.querySelector(".rd-toolbar");
      const cut = [...bar.querySelectorAll(":scope > .rd-btn")].filter((b) => b.offsetWidth && b.scrollWidth > b.clientWidth + 1).map((b) => b.title);
      const reach = [reader.moreBtn, reader.panelBtn].every((b) => {
        const r = b.getBoundingClientRect();
        return !!document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest("button")?.isSameNode(b);
      });
      return { over: bar.scrollWidth - bar.clientWidth, cut: cut.length, reach };
    });
    await shot(page, `toolbar_${width}`);
  };

  // The Bookshelf: its hint, the covers, how far each book has been read.
  const card = (page, name) => page.locator(".shelf-grid .shelf-card", { hasText: name }).first();
  const label = (page) => page.evaluate(() => reader._ebProgressLabel.textContent);
  const settle = async (page) => { await page.waitForTimeout(900); };  // (the place is saved 0.6 s after the last move)
  const home = async (page) => { await page.goto("about:blank"); await page.goto(url); await page.waitForSelector(".shelf-grid .shelf-card"); };
  const reading = async () => {
    const page = await open(700, 800);
    await page.waitForSelector(".shelf-grid > .start-empty");
    out.hint = await page.evaluate(() => {
      const grid = document.querySelector(".shelf-grid");
      return grid.firstElementChild.getBoundingClientRect().width / grid.getBoundingClientRect().width;
    });
    let go;
    const held = new Promise((r) => { go = r; });
    await page.route("**/api/library/thumb/**", async (route) => { await held; await route.continue().catch(() => {}); });
    const added = await page.evaluate(async (path) => (await api("/api/library/folder", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path }) })).status, shelf);
    if (added !== 200) throw new Error("folder: " + added);
    await home(page);
    out.waiting = await page.evaluate(() => [...document.querySelectorAll(".shelf-grid .shelf-cover")].map((img) => ({ seen: getComputedStyle(img).visibility !== "hidden", alt: img.alt })));
    await shot(page, "covers_waiting");
    await page.locator(".shelf-grid").scrollIntoViewIfNeeded();
    go();
    await page.waitForFunction(() => [...document.querySelectorAll(".shelf-grid .shelf-cover")].filter((i) => i.naturalWidth > 1 && getComputedStyle(i).visibility === "visible").length >= 3, null, { timeout: 30000 }).catch(() => {});
    out.covers = await page.evaluate(() => [...document.querySelectorAll(".shelf-grid .shelf-cover")].filter((i) => i.naturalWidth > 1).length);
    for (const name of ["Six pages", "Single"]) {
      await card(page, name).click();
      await page.waitForFunction((n) => reader?.doc && reader.loading.hidden && reader.activeTab?.name.startsWith(n), name, { timeout: 30000 });
      await settle(page);
      await home(page);
    }
    for (const name of ["Six pages", "Single"]) out.cards[name] = await card(page, name).innerText();
    await shot(page, "cards");

    // A book without a cover, in Book View.
    const book = async () => {
      await card(page, "River").click();
      await page.waitForFunction(() => reader?._ebState.active && /^Ch /.test(reader._ebProgressLabel.textContent), null, { timeout: 60000 });
      await settle(page);
    };
    const to = async (chapter, ratio) => {
      await page.evaluate(([c]) => reader._ebGoChapter(c), [chapter]);
      await page.waitForTimeout(300);
      await page.evaluate(([r]) => { const c = reader._ebCanvas; c.scrollTop = (c.scrollHeight - c.clientHeight) * r; }, [ratio]);
      await settle(page);
    };
    await book();
    out.book.start = await label(page);
    out.book.hero = await page.evaluate(() => document.querySelector(".rd-eb-hero")?.innerText ?? reader._ebCoverHero.innerText);
    out.book.pill = await page.evaluate(() => !!document.querySelector(".rd-mobile-dock")?.offsetWidth);
    out.book.next = await page.evaluate(() => {
      const r = reader._ebNextChBtn.getBoundingClientRect();
      return document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) === reader._ebNextChBtn;
    });
    await shot(page, "book");
    const tools = () => page.evaluate(() => (reader.pageTools || []).map((part) => part.inert));
    out.book.resting = await tools();
    await page.evaluate(() => reader._ebCanvas.focus());
    await page.keyboard.press("r");  // (turns the pages, when they're in view)
    out.book.turned = await page.evaluate(() => reader.pdfViewer.pagesRotation);
    await page.keyboard.press("Control+f");
    out.book.find = await page.evaluate(() => document.activeElement === reader._ebFindInput && reader.findbar.hidden);
    await to(1, 0.5);
    out.book.middle = await label(page);
    // (A highlight doesn't move the page.)
    await page.evaluate(async () => {
      reader._ebState.selectedText = reader._ebArticle.querySelectorAll("p")[7].textContent.slice(0, 40);
      await reader._ebSaveHighlight("yellow", "");
    });
    await settle(page);
    out.book.marked = await label(page);
    // (Nor does another look: columns, bigger letters and back.)
    out.book.looks = [];
    for (const [what, value] of [["layout", "paginated"], ["size", 24], ["layout", "scroll"], ["size", 18]]) {
      await page.evaluate(([k, v]) => reader._ebSetPref(k, v), [what, value]);
      await page.waitForTimeout(250);
      out.book.looks.push(Number(/· (\d+)% ·/.exec(await label(page))[1]));
    }
    await to(1, 0.5);
    await home(page);
    await book();
    out.book.again = await label(page);
    await to(2, 1);
    out.book.end = await label(page);
    // A tool that works on the pages brings them back.
    await page.evaluate(() => reader.useTool("HIGHLIGHT"));
    out.book.back = await tools();
    out.book.open = await page.evaluate(() => reader._ebState.active);
    await home(page);
    out.finished = await card(page, "River").innerText();
  };

  try {
    await Promise.all([drawing(), bars(480), bars(700), bars(1024), bars(1060), bars(1440), reading()]);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e.stack || e); process.exit(1); });
