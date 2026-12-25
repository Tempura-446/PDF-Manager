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
  const open = async (id, width = 1280, more = {}) => {
    const page = await browser.newPage({ viewport: { width, height: 800 }, ...more });
    page.setDefaultTimeout(15000);
    page.on("filechooser", () => {});  // (listening from the start: asked for with the key press, it can come too late)
    page.on("pageerror", (e) => out.errors.push(String(e.stack || e)));
    // (pdf.js says so when a document is switched away from while it still fetches a page.)
    page.on("console", (m) => { if (m.type() === "error" && !/Transport destroyed|pdfPage is not loaded/.test(m.text())) out.errors.push(m.text()); });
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
    // The More menu: what's done with a file, the rest in groups in its place.
    async menu() {
      const page = await open(cfg.menu), seen = (out.menu = { parts: {}, small: {} });
      const state = () => page.evaluate(() => {
        const m = reader.menu, part = [...m.children].find((p) => !p.hidden);
        return { open: !m.hidden, part: part?.getAttribute("aria-label") || "", focus: document.activeElement.querySelector("span")?.textContent || document.activeElement.title,
          scrolls: m.scrollHeight - m.clientHeight, rows: part ? [...part.querySelectorAll("button")].map((b) => b.querySelector("span").textContent) : [],
          expanded: [...m.querySelectorAll("[aria-expanded=true]")].map((b) => b.textContent.trim()) };
      });
      await page.click(".rd-toolbar button[aria-label='More']");
      seen.top = await state();
      seen.icons = await page.evaluate(() => !(reader.menu.innerHTML + reader.commands().map((c) => c.svg).join("")).includes("undefined"));
      await shot(page, "menu");
      for (const name of ["View", "Pages and forms", "Check and compare", "Read and translate", "Export"]) {
        await page.click(`.rd-menu:not([hidden]) button:has-text("${name}")`);
        seen.parts[name] = await state();
        if (name === "View") await shot(page, "menu_view");
        await page.click(".rd-menu .rd-menupart:not([hidden]) .rd-menuback");
      }
      seen.back = await state();
      // By keys alone: down to View, in, one down, back out, closed.
      await page.keyboard.press("Home");
      for (let i = 0; i < 20 && (await state()).focus !== "View"; i++) await page.keyboard.press("ArrowDown");
      await page.keyboard.press("ArrowRight");
      await page.keyboard.press("ArrowDown");
      seen.into = await state();
      await page.keyboard.press("Escape");
      seen.out = await state();
      await page.keyboard.press("Escape");
      seen.closed = await state();
      // A choice in a group does its work and shows as on next time.
      await page.click(".rd-toolbar button[aria-label='More']");
      await page.click(".rd-menu button:has-text('View')");
      await page.click(".rd-menu button:has-text('Dark pages')");
      seen.dark = await page.evaluate(() => reader.pageTheme());
      await page.click(".rd-toolbar button[aria-label='More']");
      await page.click(".rd-menu button:has-text('View')");
      seen.darkOn = await page.getAttribute(".rd-menu button:has-text('Dark pages')", "aria-checked");
      await page.keyboard.press("Escape");
      await page.keyboard.press("Escape");
      // A phone and a low window.
      for (const [w, h] of [[390, 700], [1280, 600]]) {
        await page.setViewportSize({ width: w, height: h });
        await page.waitForTimeout(150);
        await page.click(".rd-toolbar button[aria-label='More']");
        seen.small[w] = await page.evaluate(() => { const r = reader.menu.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; });
        await page.keyboard.press("Escape");
      }
      await page.close();
    },
    // Keys: Ctrl+O on the start screen and a tool's page, Ctrl+Tab and Ctrl+W for documents.
    async keys() {
      const seen = (out.keys = {});
      const page = await open("");
      const chooser = async () => { const [f] = await Promise.all([page.waitForEvent("filechooser", { timeout: 4000 }).catch(() => null), page.keyboard.press("Control+o")]); return !!f; };
      seen.start = await chooser();
      await page.evaluate(() => select("compress"));
      await page.waitForTimeout(200);
      seen.tool = await chooser();
      await page.evaluate(() => select("home"));
      await page.close();
      const read = await open(cfg.three[0]);
      await read.evaluate((ids) => openInReaderById(ids), cfg.three.slice(1));
      await read.waitForFunction(() => reader.tabs.length === 3 && reader.tabs.every((t) => t.shown) && reader.loading.hidden);
      const now = () => read.evaluate(() => reader.activeTab?.name);
      const settled = () => read.waitForFunction(() => !reader.switching && reader.loading.hidden);
      const press = async (...keys) => { for (const k of keys) await read.keyboard.press(k); await settled(); return now(); };
      seen.at = await now();
      seen.next = await press("Control+Tab");                       // round to the first
      seen.twice = await press("Control+Tab", "Control+Tab");       // quickly: two further
      seen.before = await press("Control+Shift+Tab");
      seen.page = [await press("Control+PageDown"), await press("Control+PageUp")];
      // A line being changed isn't lost: it's asked about.
      await read.waitForSelector(".page[data-page-number='1'] .textLayer span");
      await read.keyboard.press("e");
      await read.click(".page[data-page-number='1'] .textLayer span:has-text('Page 1 of the report')");
      await read.waitForSelector(".rd-textedit-box");
      await read.keyboard.type("Changed ");
      seen.saved = await read.evaluate(() => new Promise((done) => {  // Ctrl+S with the box still open saves the words too
        const save = reader.save; reader.save = function () { reader.save = save; return save.call(this).then(() => done({ dirty: reader.activeTab.dirty, saved: reader.activeTab.undoDepth })); };
        document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true, cancelable: true }));
      }));
      await read.waitForFunction(() => reader.loading.hidden && [...document.querySelectorAll(".textLayer span")].some((s) => /Changed/.test(s.textContent)));
      await read.click(".page[data-page-number='1'] .textLayer span:has-text('Changed')");
      await read.waitForSelector(".rd-textedit-box");
      await read.keyboard.type("Again ");
      await read.keyboard.press("Control+w");
      seen.asked = await read.waitForSelector("dialog[open]").then((d) => d.innerText(), () => "");
      await read.click("dialog[open] button:has-text('Close without saving')");
      await read.waitForFunction(() => reader.tabs.length === 2);
      await settled();
      await press("Control+w");
      await read.waitForFunction(() => reader.tabs.length === 1);
      await settled();
      await press("Control+w");
      await read.waitForFunction(() => !reader.tabs.length);
      seen.empty = true;
      await read.close();
    },
    // With room for both, opening Edit, Annotate or Find moves nothing; where the page is narrow the panel steps aside.
    async calm() {
      const seen = (out.calm = {});
      for (const width of [1280, 1130]) {
        const page = await open(cfg.calm, width);
        const at = () => page.evaluate(() => ({ side: !reader.side.hidden, zoom: reader.zoomInput.value,
          left: Math.round(document.querySelector(".page").getBoundingClientRect().left) }));
        const steps = (seen[width] = { start: await at() });
        const step = async (name, run) => { await run(); await page.waitForTimeout(350); steps[name] = await at(); };
        await step("edit", () => page.click(".rd-toolbar button:has-text('Edit')"));
        await step("annotate", () => page.click(".rd-toolbar button:has-text('Annotate & sign')"));
        await step("find", () => page.keyboard.press("Control+f"));
        await step("closed", async () => { await page.keyboard.press("Escape"); await page.keyboard.press("Escape"); });
        await page.close();
      }
    },
    // Blacked out on the page, but still said in hidden places or on other pages: one button for each.
    async clean() {
      const seen = (out.clean = {});
      const blackOut = async (page, words) => {
        await page.evaluate(() => { reader.useTool("REDACT"); });
        const at = await page.evaluate((t) => {
          const node = [...document.querySelectorAll(".page[data-page-number='1'] .textLayer span")].find((s) => s.textContent.includes(t)).firstChild;
          const range = document.createRange(), from = node.data.indexOf(t);
          range.setStart(node, from); range.setEnd(node, from + t.length);
          const b = range.getBoundingClientRect();
          return [b.left, b.top, b.right, b.bottom];
        }, words);
        await page.mouse.move(at[0] - 1, at[1] - 3);
        await page.mouse.down();
        await page.mouse.move(at[2] + 1, at[3] + 3, { steps: 4 });
        await page.mouse.up();
        await page.click(".rd-redact-apply");
        await page.click("dialog[open] button.primary");
        await page.waitForFunction(() => reader.loading.hidden && reader.activeTab.dirty);
      };
      const page = await open(cfg.clean);
      await blackOut(page, "Jane Doe");
      await page.waitForSelector("dialog[open] .rd-places");
      seen.asked = await page.evaluate(() => ({ title: document.querySelector("dialog[open] h3").textContent,
        places: [...document.querySelectorAll("dialog[open] li")].map((li) => li.textContent),
        buttons: [...document.querySelectorAll("dialog[open] .actions button")].map((b) => b.textContent) }));
      await shot(page, "clean_asked");
      await page.click("dialog[open] button.primary");
      await page.waitForFunction(() => /Also taken out/.test(reader.toastEl?.textContent || ""));
      seen.done = await page.evaluate(() => reader.toastEl.textContent);
      seen.title = await page.evaluate(async () => (await reader.doc.getMetadata()).info.Title);
      await page.close();
      const twice = await open(cfg.twice);
      await blackOut(twice, "of the report");
      await twice.waitForFunction(() => /can still be read/.test(reader.toastEl?.textContent || ""));
      seen.others = await twice.evaluate(() => reader.toastEl.textContent);
      await twice.click(".rd-toast button:has-text('Mark it there too')");
      await twice.waitForFunction(() => /^Black out \d+ areas/.test(document.querySelector(".rd-redact-apply").textContent));
      seen.marked = await twice.textContent(".rd-redact-apply");
      await shot(twice, "clean_marked");
      await twice.close();
      // The Redact page does the same with its result.
      const home = await open(null);
      await home.evaluate(() => document.querySelector('#tools button[data-op="redact"], #tools button[data-id="redact"]').click());
      await home.setInputFiles("#file-input", cfg.cleanPath);
      await home.fill("#f-terms", "Jane Doe");
      await home.click("#run");
      await home.click("#result .result-note button:has-text('Clean those too')");
      await home.waitForFunction(() => /Also taken out/.test(document.querySelector("#result .result-note")?.textContent || ""));
      seen.tool = await home.innerText("#result .result-note");
      seen.offered = await home.locator("#result .result-note button").count();
      await shot(home, "clean_tool");
      await home.close();
    },
    // Settings: every choice counts at once, nothing waits for a Save button.
    async settings() {
      const seen = (out.settings = {}), page = await open(null);
      const stored = () => page.evaluate(async () => (await fetch("/api/settings", { headers: { "X-Pdfm-Token": token } })).json());
      const said = (text) => page.waitForFunction((t) => document.getElementById("set-status").textContent.includes(t), text);
      const start = async () => { await page.click("#settings-btn"); await page.waitForSelector("#settings-dialog[open]"); };
      await start();
      seen.buttons = await page.evaluate(() => [...document.querySelectorAll("#settings-dialog .dlg-buttons button")].map((b) => b.textContent));
      seen.hint = await page.innerText("#set-hint");
      await page.selectOption("#set-ocr-quality", "fast");
      await said("Saved");
      seen.quality = (await stored()).ocr_quality;
      await shot(page, "settings_general");
      await page.click('[data-tab="language"]');
      await page.selectOption("#set-translate-engine", "llm");
      await said("Saved");
      // A wrong address is said, not kept; a right one is, by Enter or by leaving the field.
      await page.fill("#set-translate-url", "ftp://nowhere");
      await page.keyboard.press("Enter");
      await said("https://");
      seen.refused = await page.evaluate(() => [document.getElementById("set-status").classList.contains("err"), document.getElementById("settings-dialog").open]);
      seen.keptUrl = (await stored()).translate_api_url;
      out.errors = out.errors.filter((e) => !/status of 400/.test(e));
      await page.fill("#set-translate-url", "http://localhost:9999/v1");
      await page.keyboard.press("Enter");
      await said("Saved");
      await page.fill("#set-translate-key", "secret");
      await page.keyboard.press("Tab");
      await page.waitForFunction(() => /saved/.test(document.getElementById("set-translate-key-state").textContent));
      // Typed, and then the window closed by Escape or its button: kept too.
      await page.fill("#set-translate-model", "my-model");
      await page.keyboard.press("Escape");
      await page.waitForSelector("#settings-dialog:not([open])", { state: "attached" });
      await start();
      await page.click('[data-tab="language"]');
      await page.fill("#set-translate-glossary", "Haus = home");
      await page.click("#set-cancel");
      await page.waitForTimeout(300);
      const kept = await stored();
      seen.kept = [kept.translate_engine, kept.translate_api_url, kept.translate_model, kept.translate_key_set, kept.translate_glossary];
      // The update check has its place, its name and its own answer.
      await page.route("**/api/update/check", (route) => route.fulfill({ json: { latest: "9.9.9", available: false, current: "9.9.9" } }));
      await start();
      await page.click('[data-tab="about"]');
      seen.check = await page.evaluate(() => { const b = document.getElementById("set-check-now"); return [b.textContent, b.closest(".set-card").querySelector("h3").textContent]; });
      await page.click("#set-check-now");
      await page.waitForFunction(() => /newest version/.test(document.getElementById("update-status").textContent));
      seen.answer = await page.textContent("#update-status");
      const before = (await stored()).check;
      await page.click("#set-check");
      // ("Saved" may still stand there from the last change.)
      for (let i = 0; i < 40 && !(seen.atStart = (await stored()).check === !before); i++) await page.waitForTimeout(100);
      await shot(page, "settings_about");
      await page.close();
    },
    // Large screens are used: the page in the middle, a tool's options beside its files.
    async wide() {
      const seen = (out.wide = {});
      const boxes = (page) => page.evaluate(() => {
        const box = (q) => { const e = document.querySelector(q); if (!e || !e.getClientRects().length) return null; const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom].map(Math.round); };
        const live = document.querySelector("#live:not([hidden])")?.getBoundingClientRect();
        return { files: box("#files-card"), options: box("#options-card"), run: box("#run"), find: box("#find"), name: box(".topbar-name"), start: box("#home-host"), panel: box("#panel-card"),
          under: live ? [...document.querySelectorAll("#form input, #form output, #form select")].filter((f) => f.getClientRects().length && f.getBoundingClientRect().right > live.left).length : null,
          over: document.documentElement.scrollWidth - innerWidth };
      });
      const tool = (page, id) => page.evaluate((i) => document.querySelector(`#tools button[data-op="${i}"]`).click(), id);
      for (const width of [2560, 1920, 1366, 1280]) {
        const page = await open(null, width), at = (seen[width] = {});
        at.start = await boxes(page);
        await tool(page, "watermark");
        await page.setInputFiles("#file-input", cfg.cleanPath);
        await page.waitForSelector("#options-card.has-live #live-img[src]");
        at.watermark = await boxes(page);
        if (width === 1366) await shot(page, "wide_1366");
        await tool(page, "redact");
        await page.waitForSelector("#panel-card:not([hidden]) canvas, #panel-card:not([hidden]) img");
        at.redact = await boxes(page);
        await tool(page, "organize-folder").catch(() => tool(page, "organize"));
        await page.waitForTimeout(150);
        at.folder = await boxes(page);
        await page.close();
      }
    },
    // The Bookshelf by keyboard and for screen readers: titles, plain placeholders, a button for each thing.
    async shelf() {
      const seen = (out.shelf = {}), page = await open(null);
      let go;
      const held = new Promise((r) => { go = r; });
      await page.route("**/api/library/thumb/**", async (route) => { await held; await route.continue().catch(() => {}); });
      await page.evaluate((path) => jsonApi("/api/library/folder", { path }), cfg.shelf);
      const home = async () => { await page.goto("about:blank"); await page.goto(url); await page.waitForSelector(".shelf-grid .shelf-card"); };
      await home();
      seen.cards = await page.evaluate(() => Object.fromEntries([...document.querySelectorAll(".shelf-grid .shelf-card")].map((c) => [c.querySelector(".shelf-name").textContent, c.querySelector(".shelf-author")?.textContent || ""])));
      seen.inside = await page.evaluate(() => document.querySelectorAll("button button, button [tabindex], button [role=button]").length);
      seen.blank = await page.evaluate(() => { const b = document.querySelector(".shelf-grid .shelf-blank svg"); return b.getBoundingClientRect().width; });
      await page.locator(".shelf-grid").scrollIntoViewIfNeeded();
      await shot(page, "shelf_waiting");
      go();
      const moby = page.locator(".shelf-grid .shelf-card", { hasText: "Moby Dick" });
      await moby.locator("img[src]").waitFor();
      seen.names = await moby.getByRole("button").evaluateAll((bs) => bs.map((b) => b.getAttribute("aria-label") || b.textContent));
      // By keyboard: favorite it, and the same button still has the focus.
      await moby.locator(".shelf-open").focus();
      const stops = [];
      for (let i = 0; i < 3; i++) { await page.keyboard.press("Tab"); stops.push(await page.evaluate(() => document.activeElement.className)); }
      seen.stops = stops;
      await moby.locator(".shelf-fav-btn").focus();
      await page.keyboard.press("Enter");
      await page.waitForFunction(() => document.querySelector(".shelf-fav-btn[aria-pressed='true']") && document.activeElement.classList.contains("shelf-fav-btn"));
      seen.favorite = await page.evaluate(() => [document.activeElement.getAttribute("aria-label"), document.activeElement.getAttribute("aria-pressed")]);
      await page.waitForFunction(() => [...document.querySelectorAll(".shelf-grid .shelf-cover")].every((i) => i.naturalWidth > 1));
      await shot(page, "shelf_covers");
      // A filter says that it's chosen, and the keyboard stays on it.
      const chosen = () => page.evaluate(() => [document.activeElement.textContent, document.activeElement.getAttribute("aria-pressed"), document.querySelectorAll(".shelf-grid .shelf-card").length]);
      await page.getByRole("button", { name: "Finished", exact: true }).focus();
      await page.keyboard.press("Enter");
      await page.waitForFunction(() => !document.querySelector(".shelf-grid .shelf-card"));
      seen.filter = [await chosen()];
      await page.keyboard.press("Enter");
      await moby.waitFor();
      seen.filter.push(await chosen());
      await moby.locator(".shelf-info-btn").click();
      seen.details = await page.textContent("dialog.book-detail-modal h3");
      await page.keyboard.press("Escape");
      // Anywhere on the card opens the book; the reader has a heading, and Continue reading the title.
      await moby.click();
      await page.waitForFunction(() => reader?.doc && reader.loading.hidden);
      seen.heading = await page.evaluate(() => [...document.querySelectorAll("h1")].filter((h) => h.getClientRects().length).map((h) => h.textContent));
      await page.keyboard.press("PageDown");
      await page.waitForTimeout(1200);
      await home();
      // (The other parts read their files meanwhile, so the book needn't be the first one.)
      const card = page.locator(".continue-card", { hasText: /mdick|Moby/ });
      seen.goingOn = await card.locator(".shelf-name").textContent();
      await card.locator(".continue-dismiss").focus();
      await page.keyboard.press("Enter");
      await page.waitForFunction(() => ![...document.querySelectorAll(".continue-card .shelf-name")].some((n) => /Moby/.test(n.textContent)));
      // Words found inside a book name it by its title.
      await page.click("button:has-text('Inside text')");
      await page.fill(".shelf-filter", "whale");
      seen.found = await page.locator(".shelf-search-title").first().textContent();
      await page.close();
      const read = await open(cfg.report);
      seen.muted = await read.evaluate(() => {
        const px = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
        const rgb = (c) => { px.fillStyle = c; px.fillRect(0, 0, 1, 1); return [...px.getImageData(0, 0, 1, 1).data].slice(0, 3); };
        const stage = document.querySelector(".rd-eb-stage"), was = stage.dataset.ebTheme;
        const all = {};
        for (const theme of ["light", "sepia", "cream", "dark"]) {
          stage.dataset.ebTheme = theme;
          const cs = getComputedStyle(stage);
          all[theme] = ["--eb-bg", "--eb-surface"].map((n) => [rgb(cs.getPropertyValue("--eb-muted")), rgb(cs.getPropertyValue(n))]);
        }
        stage.dataset.ebTheme = was || "";
        return all;
      });
      await read.close();
    },
    // The button that does the work is the same red everywhere; teal shows what's chosen.
    async colour() {
      const seen = (out.colour = {});
      for (const colorScheme of ["light", "dark"]) {
        const at = (seen[colorScheme] = {});
        const filled = (page) => page.evaluate(() => {
          const rgb = (c) => (c.match(/[\d.]+/g) || []).map(Number);
          const top = document.querySelector("dialog[open]") || document;
          const look = (b) => { const s = getComputedStyle(b), c = rgb(s.backgroundColor); return { b, c, ink: rgb(s.color) }; };
          return [...top.querySelectorAll("button, a.btn")].filter((b) => b.offsetWidth && getComputedStyle(b).visibility !== "hidden").map(look)
            .filter(({ c }) => (c.length < 4 || c[3] > 0.5) && Math.max(...c.slice(0, 3)) - Math.min(...c.slice(0, 3)) > 60)
            .map(({ b, c, ink }) => ({ name: b.textContent.trim(), fill: c.slice(0, 3), ink: ink.slice(0, 3), on: b.getAttribute("aria-pressed") === "true" }));
        });
        const home = await open(null, 1280, { colorScheme });
        at.start = (await filled(home)).filter((b) => !b.on);  // (a chosen Bookshelf filter is filled too)
        await home.click('#nav-settings, [aria-label="Settings"], button:has-text("Settings")');
        await home.waitForSelector("dialog[open]");
        at.settings = await filled(home);
        await home.keyboard.press("Escape");
        await home.evaluate(() => document.querySelector('#tools button[data-op="compress"], #tools button[data-id="compress"]').click());
        await home.waitForSelector("#run", { state: "visible" });
        at.tool = await filled(home);
        await home.close();
        const read = await open(cfg.report, 1280, { colorScheme });
        const ask = (buttons) => read.evaluate((b) => { reader._dialog("A window", [], b); }, buttons);
        await ask([["cancel", "Cancel"], ["ok", "Save", true]]);
        at.window = await filled(read);
        await read.keyboard.press("Escape");
        await ask([["ok", "Close", true]]);
        at.onlyClose = await filled(read);
        await read.keyboard.press("Escape");
        await read.click(".rd-toolbar button:has-text('Annotate & sign')");
        await read.evaluate(() => { reader.emptyOpenBtn.closest(".rd-empty").hidden = false; });
        at.reader = (await filled(read)).filter((b) => !b.on);
        await shot(read, `colour_${colorScheme}`);
        await read.close();
      }
    },
    // Manga Lens: one line where there's room, and Close in its corner where there isn't.
    async lens() {
      const page = await open(cfg.calm), seen = (out.lens = {});
      await page.keyboard.press("Shift+T");
      await page.waitForSelector(".rd-lens-bar");
      for (const width of [1280, 700, 380]) {
        await page.setViewportSize({ width, height: 800 });
        await page.waitForTimeout(150);
        seen[width] = await page.evaluate(() => {
          const box = (e) => { const r = e.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; };
          const bar = document.querySelector(".rd-lens-bar"), close = bar.querySelector(".rd-lens-close");
          const c = box(close), hit = [...bar.children].filter((e) => e !== close).map(box).some((r) => r.left < c.right && c.left < r.right && r.top < c.bottom && c.top < r.bottom);
          const dock = document.querySelector(".rd-mobile-dock");
          return { bar: box(bar), close: c, hit, dock: dock.offsetWidth ? box(dock).top : null };
        });
      }
      await shot(page, "lens");
      await page.click(".rd-lens-close");
      seen.closed = !(await page.isVisible(".rd-lens-bar"));
      await page.close();
    },
    // The page a phone gets when it scans the code of Connect Phone.
    async phone() {
      const page = await browser.newPage({ viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true }), seen = (out.phone = {});
      page.on("pageerror", (e) => out.errors.push(String(e.stack || e)));
      await page.goto(url.replace("/#token", "/mobile-drop#token"));
      await page.waitForSelector(".desk-row");
      seen.before = await page.isVisible("#scan-send");
      const photo = await page.screenshot({ type: "jpeg" });
      const take = (n) => page.setInputFiles("#cam-input", Array.from({ length: n }, (_, i) => ({ name: `p${i}.jpg`, mimeType: "image/jpeg", buffer: photo })));
      await take(1);
      seen.one = [await page.innerText("#cam-btn"), await page.innerText("#scan-send")];
      await take(2);
      seen.three = await page.innerText("#scan-send");
      seen.small = await page.evaluate(() => [...document.querySelectorAll("button")].filter((b) => b.offsetWidth && Math.min(b.offsetWidth, b.offsetHeight) < 30).map((b) => b.title || b.textContent));
      seen.wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      await shot(page, "phone");
      await page.click("#scan-send");
      await page.waitForSelector("#status.ok");
      seen.sent = [await page.innerText("#status"), await page.isVisible("#scan-send"), await page.innerText("#cam-btn")];
      await page.route("**/api/companion/**", (r) => r.abort());
      await page.click("#desk-refresh");
      await page.waitForSelector(".desk-empty");
      seen.away = await page.innerText(".desk-empty");
      await page.goto("about:blank");
      await page.goto(url.replace(/\/#token.*/, "/mobile-drop"));
      seen.noKey = await page.innerText("#status");
      await page.close();
    },
  };
  try {
    const left = Object.entries(parts).filter(([name]) => !cfg.only || cfg.only === name);
    const run = ([name, part]) => part().catch((e) => out.errors.push(`${name}: ${e.stack || e}`));
    // What a phone sends opens in every window, so its part waits until the others are done.
    const last = left.splice(0).filter((one) => one[0] === "phone" || !left.push(one));
    const worker = async () => { for (let next; (next = left.shift()); ) await run(next); };
    await Promise.all([1, 2, 3, 4].map(worker));  // (all at once is too much for a small machine)
    for (const one of last) await run(one);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
