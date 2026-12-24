/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Reflowable E-Book Reading View (EPUB / FB2 / MOBI / AZW3 / Reading-Mode PDF) mixin for Reader.

import { el, store, svg } from "./readerkit.js";

const PREFS_KEY = "zpdf-ebook-prefs";
const DEFAULT_PREFS = {
  theme: "sepia",
  font: "serif",
  size: 18,
  lineHeight: 1.62,
  width: 700,
  align: "justify",
  layout: "scroll",  // "scroll" | "paginated" | "spread"
  bionic: false,
  focusRuler: false,
};

function _loadPrefs() {
  const raw = store.get(PREFS_KEY, null);
  return raw && typeof raw === "object" ? { ...DEFAULT_PREFS, ...raw } : { ...DEFAULT_PREFS };
}

function _applyBionicToElement(rootEl) {
  if (!rootEl) return;
  const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
  const textNodes = [];
  let node;
  while ((node = walker.nextNode())) {
    const pTag = node.parentElement?.tagName;
    if (!pTag || pTag === "SCRIPT" || pTag === "STYLE" || pTag === "CODE" || pTag === "PRE") continue;
    if (node.parentElement.closest(".eb-bionic")) continue;
    if (node.nodeValue && /\S/.test(node.nodeValue)) textNodes.push(node);
  }
  for (const tn of textNodes) {
    const str = tn.nodeValue;
    const frag = document.createDocumentFragment();
    const parts = str.split(/(\s+)/);
    for (const part of parts) {
      if (!part) continue;
      if (/^\s+$/.test(part)) {
        frag.append(document.createTextNode(part));
        continue;
      }
      const m = part.match(/^([^A-Za-zÀ-ÖØ-öø-ÿ0-9]*)([A-Za-zÀ-ÖØ-öø-ÿ0-9]+)(.*)$/);
      if (!m) {
        frag.append(document.createTextNode(part));
        continue;
      }
      const [, lead, word, trail] = m;
      if (lead) frag.append(document.createTextNode(lead));
      const cut = word.length <= 1 ? 1 : word.length <= 3 ? 1 : Math.min(word.length - 1, Math.ceil(word.length * 0.42));
      const span = document.createElement("span");
      span.className = "eb-bionic";
      const boldEl = document.createElement("b");
      boldEl.className = "eb-bionic-lead";
      boldEl.textContent = word.slice(0, cut);
      span.append(boldEl, document.createTextNode(word.slice(cut)));
      frag.append(span);
      if (trail) frag.append(document.createTextNode(trail));
    }
    tn.replaceWith(frag);
  }
}

export const ReaderEbook = (Base) => class extends Base {
  _buildEbookView() {
    this._ebPrefs = _loadPrefs();
    this._ebBlobUrls = [];
    this._ebState = {
      active: false,
      book: null,
      chapterIdx: 0,
      annotations: { book_id: "", highlights: [], bookmarks: [] },
      drawerTab: "toc",
      searchHits: [],
      searchHitIdx: -1,
      selRange: null,
      tabId: null,
    };

    const mkBtn = (label, cls, fn, attrs = {}) => el("button", { type: "button", class: `rd-btn ${cls}`, onclick: fn, ...attrs }, label);
    this._ebTocBtn = mkBtn("Chapters", "rd-eb-tocbtn", () => {
      const open = this._ebDrawer.hidden;
      this._ebDrawer.hidden = !open;
      this._ebTocBtn.setAttribute("aria-pressed", String(open));
    }, { "aria-pressed": "false", title: "Toggle Table of Contents & Notes" });

    this._ebBarTitle = el("span", { class: "rd-eb-bartitle" }, "Reading View");
    this._ebFindInput = el("input", {
      type: "search",
      class: "rd-eb-find",
      placeholder: "Search book…",
      "aria-label": "Search inside book",
    });
    this._ebFindCount = el("span", { class: "rd-eb-findcount" }, "");
    this._ebFindPrev = mkBtn("‹", "rd-eb-iconbtn", () => this._ebStepSearch(-1), { title: "Previous match" });
    this._ebFindNext = mkBtn("›", "rd-eb-iconbtn", () => this._ebStepSearch(1), { title: "Next match" });

    this._ebNotesBtn = mkBtn("Notes", "rd-eb-notesbtn", () => {
      this._ebState.drawerTab = "notes";
      this._ebDrawer.hidden = false;
      this._ebRenderDrawer();
    }, { title: "Highlights & Bookmarks" });

    this._ebBookmarkBtn = mkBtn("Bookmark", "rd-eb-bmbtn", () => this._ebAddBookmark(), { title: "Bookmark this chapter spot" });
    this._ebAaBtn = mkBtn("Aa", "rd-eb-aabtn", () => this._ebToggleAa(), { "aria-expanded": "false", title: "Typography, themes & layout (Aa)" });
    this._ebListenBtn = mkBtn("Listen", "rd-eb-listenbtn", () => this._ebReadAloudFrom(0), { title: "Read this chapter aloud" });
    this._ebExportBtn = mkBtn("Typeset PDF…", "rd-eb-exportbtn", () => this._ebHandleExport(), { title: "Export Typeset PDF or EPUB" });
    this._ebExitBtn = mkBtn("Page View", "rd-eb-exitbtn", () => this.closeEbookView(), { title: "Return to PDF Page View" });

    const topbar = el("div", { class: "rd-eb-bar", role: "toolbar", "aria-label": "Book reading controls" },
      this._ebTocBtn,
      this._ebBarTitle,
      el("div", { class: "rd-eb-findgrp" }, this._ebFindInput, this._ebFindCount, this._ebFindPrev, this._ebFindNext),
      el("span", { style: "flex:1" }),
      this._ebNotesBtn,
      this._ebBookmarkBtn,
      this._ebAaBtn,
      this._ebListenBtn,
      this._ebExportBtn,
      this._ebExitBtn,
    );

    // Drawer (TOC + Highlights/Notes)
    this._ebTabToc = mkBtn("Contents", "rd-eb-dtab active", () => { this._ebState.drawerTab = "toc"; this._ebRenderDrawer(); });
    this._ebTabNotes = mkBtn("Highlights & Notes", "rd-eb-dtab", () => { this._ebState.drawerTab = "notes"; this._ebRenderDrawer(); });
    this._ebDrawerBody = el("div", { class: "rd-eb-drawer-body" });
    this._ebDrawer = el("aside", { class: "rd-eb-drawer", hidden: true, "aria-label": "Book contents and highlights" },
      el("div", { class: "rd-eb-dtabs" }, this._ebTabToc, this._ebTabNotes),
      this._ebDrawerBody,
    );

    // Aa Typography Popover
    this._ebAaPop = this._ebBuildAaPopover();

    // Footnote & Selection Popovers
    this._ebFootnotePop = el("div", { class: "rd-eb-fn-pop", hidden: true, role: "dialog", "aria-label": "Footnote" });
    this._ebSelPop = this._ebBuildSelectionPopover();
    this._ebFocusRuler = el("div", { class: "rd-eb-focus-ruler", hidden: true });

    // Article Stage
    this._ebCoverHero = el("div", { class: "rd-eb-hero", hidden: true });
    this._ebArticle = el("article", { class: "rd-eb-article" });
    this._ebCanvas = el("div", { class: "rd-eb-canvas", tabindex: "0" },
      this._ebCoverHero,
      this._ebArticle,
    );

    // Paginated column navigation arrows (active in paginated/spread layout)
    this._ebColPrev = mkBtn("‹", "rd-eb-colnav prev", () => this._ebStepColumn(-1), { hidden: true, "aria-label": "Previous spread" });
    this._ebColNext = mkBtn("›", "rd-eb-colnav next", () => this._ebStepColumn(1), { hidden: true, "aria-label": "Next spread" });

    const stageWrap = el("div", { class: "rd-eb-stagewrap" },
      this._ebDrawer,
      el("div", { class: "rd-eb-readercol" },
        this._ebCanvas,
        this._ebColPrev,
        this._ebColNext,
        this._ebFocusRuler,
        this._ebFootnotePop,
        this._ebSelPop,
        this._ebAaPop,
      ),
    );

    // Footer Progress HUD
    this._ebPrevChBtn = mkBtn("‹ Prev Chapter", "rd-eb-footbtn", () => this._ebGoChapter(this._ebState.chapterIdx - 1));
    this._ebNextChBtn = mkBtn("Next Chapter ›", "rd-eb-footbtn", () => this._ebGoChapter(this._ebState.chapterIdx + 1));
    this._ebScrubber = el("input", { type: "range", class: "rd-eb-scrub", min: "0", max: "0", value: "0", "aria-label": "Chapter progress" });
    this._ebScrubber.addEventListener("input", () => this._ebGoChapter(Number(this._ebScrubber.value) || 0));
    this._ebProgressLabel = el("span", { class: "rd-eb-proglbl" }, "");

    const footer = el("div", { class: "rd-eb-foot" },
      this._ebPrevChBtn,
      this._ebScrubber,
      this._ebProgressLabel,
      this._ebNextChBtn,
    );

    this.ebookStage = el("div", { class: "rd-eb-stage", hidden: true }, topbar, stageWrap, footer);

    // Wire events cleanly
    let findTimer = null;
    this._ebFindInput.addEventListener("input", () => {
      clearTimeout(findTimer);
      findTimer = setTimeout(() => this._ebRunSearch(this._ebFindInput.value), 160);
    });
    this._ebFindInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        if (e.shiftKey) this._ebStepSearch(-1);
        else this._ebStepSearch(1);
      }
    });

    this._ebArticle.addEventListener("click", (e) => this._ebHandleArticleClick(e));
    this._ebArticle.addEventListener("mouseup", () => setTimeout(() => this._ebHandleSelection(), 10));
    this._ebCanvas.addEventListener("mousemove", (e) => {
      if (!this._ebPrefs.focusRuler || !this._ebState.active) return;
      const rect = this._ebCanvas.getBoundingClientRect();
      this._ebFocusRuler.style.top = `${Math.max(12, e.clientY - rect.top - 22)}px`;
    });
    this._ebCanvas.addEventListener("scroll", () => { this._ebShowPlace(); this._ebSyncProgressDebounced(); }, { passive: true });
    this.ebookStage.addEventListener("keydown", (e) => {
      if (!this._ebState.active) return;
      const tag = document.activeElement?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
      if (e.key === "[") { e.preventDefault(); this._ebGoChapter(this._ebState.chapterIdx - 1); }
      else if (e.key === "]") { e.preventDefault(); this._ebGoChapter(this._ebState.chapterIdx + 1); }
      else if (e.key === "ArrowLeft" && (this._ebPrefs.layout === "paginated" || this._ebPrefs.layout === "spread")) {
        e.preventDefault();
        this._ebStepColumn(-1);
      } else if (e.key === "ArrowRight" && (this._ebPrefs.layout === "paginated" || this._ebPrefs.layout === "spread")) {
        e.preventDefault();
        this._ebStepColumn(1);
      } else if (e.key === "Escape") {
        if (!this._ebAaPop.hidden) { this._ebToggleAa(false); e.preventDefault(); }
        else if (!this._ebFootnotePop.hidden) { this._ebFootnotePop.hidden = true; e.preventDefault(); }
        else if (!this._ebSelPop.hidden) { this._ebSelPop.hidden = true; e.preventDefault(); }
      }
    });
    this._ebApplyPrefs();
  }

  _ebBuildAaPopover() {
    const pop = el("div", { class: "rd-eb-aa-pop", hidden: true, role: "dialog", "aria-label": "Reading appearance" });
    const themes = [
      ["light", "Paper", "#ffffff", "#1e2329"],
      ["sepia", "Sepia", "#f5ecd8", "#3b2d1b"],
      ["cream", "Cream", "#fbfaf5", "#272522"],
      ["slate", "Slate", "#1d222b", "#dde3ec"],
      ["night", "OLED", "#090a0d", "#c8cdd6"],
      ["eink", "E-Ink", "#ffffff", "#000000"],
    ];
    const themeBtns = themes.map(([id, label, bg, fg]) => {
      const btn = el("button", {
        type: "button",
        class: "rd-eb-themechip",
        "data-theme": id,
        style: `background:${bg};color:${fg}`,
        onclick: () => { this._ebSetPref("theme", id); },
      }, label);
      return btn;
    });

    const fonts = [
      ["serif", "Serif"],
      ["sans", "Sans"],
      ["classic", "Classic"],
      ["mono", "Mono"],
      ["dyslexia", "Open"],
    ];
    const fontBtns = fonts.map(([id, label]) => el("button", {
      type: "button",
      class: "rd-eb-optbtn",
      "data-font": id,
      onclick: () => this._ebSetPref("font", id),
    }, label));

    const sizeReadout = el("span", { class: "rd-eb-val" }, `${this._ebPrefs.size}px`);
    const sizeRange = el("input", {
      type: "range", min: "13", max: "30", step: "1", value: String(this._ebPrefs.size), "aria-label": "Font size",
      oninput: (e) => { const v = Number(e.target.value); sizeReadout.textContent = `${v}px`; this._ebSetPref("size", v); },
    });

    const lhReadout = el("span", { class: "rd-eb-val" }, String(this._ebPrefs.lineHeight));
    const lhRange = el("input", {
      type: "range", min: "1.2", max: "2.2", step: "0.05", value: String(this._ebPrefs.lineHeight), "aria-label": "Line spacing",
      oninput: (e) => { const v = Number(e.target.value); lhReadout.textContent = v.toFixed(2); this._ebSetPref("lineHeight", v); },
    });

    const widthBtns = [[560, "Narrow"], [700, "Book"], [860, "Wide"]].map(([w, lbl]) => el("button", {
      type: "button",
      class: "rd-eb-optbtn",
      "data-width": String(w),
      onclick: () => this._ebSetPref("width", w),
    }, lbl));

    const alignBtns = [["left", "Left"], ["justify", "Justify"]].map(([a, lbl]) => el("button", {
      type: "button",
      class: "rd-eb-optbtn",
      "data-align": a,
      onclick: () => this._ebSetPref("align", a),
    }, lbl));

    const layoutBtns = [["scroll", "Scroll"], ["paginated", "Pages"], ["spread", "2-Col"]].map(([l, lbl]) => el("button", {
      type: "button",
      class: "rd-eb-optbtn",
      "data-layout": l,
      onclick: () => this._ebSetPref("layout", l),
    }, lbl));

    const bionicCb = el("input", {
      type: "checkbox",
      checked: !!this._ebPrefs.bionic,
      onchange: (e) => {
        this._ebSetPref("bionic", !!e.target.checked);
        this._ebRenderChapter(this._ebPlace().ratio);
      },
    });
    const rulerCb = el("input", {
      type: "checkbox",
      checked: !!this._ebPrefs.focusRuler,
      onchange: (e) => this._ebSetPref("focusRuler", !!e.target.checked),
    });

    this._ebAaSync = () => {
      for (const b of themeBtns) b.setAttribute("aria-pressed", String(b.dataset.theme === this._ebPrefs.theme));
      for (const b of fontBtns) b.setAttribute("aria-pressed", String(b.dataset.font === this._ebPrefs.font));
      for (const b of widthBtns) b.setAttribute("aria-pressed", String(Number(b.dataset.width) === this._ebPrefs.width));
      for (const b of alignBtns) b.setAttribute("aria-pressed", String(b.dataset.align === this._ebPrefs.align));
      for (const b of layoutBtns) b.setAttribute("aria-pressed", String(b.dataset.layout === this._ebPrefs.layout));
      sizeRange.value = String(this._ebPrefs.size);
      sizeReadout.textContent = `${this._ebPrefs.size}px`;
      lhRange.value = String(this._ebPrefs.lineHeight);
      lhReadout.textContent = Number(this._ebPrefs.lineHeight).toFixed(2);
      bionicCb.checked = !!this._ebPrefs.bionic;
      rulerCb.checked = !!this._ebPrefs.focusRuler;
    };

    pop.append(
      el("div", { class: "rd-eb-aa-row" }, el("span", { class: "rd-eb-aa-lbl" }, "Theme"), el("div", { class: "rd-eb-aa-grid" }, ...themeBtns)),
      el("div", { class: "rd-eb-aa-row" }, el("span", { class: "rd-eb-aa-lbl" }, "Font"), el("div", { class: "rd-eb-aa-btns" }, ...fontBtns)),
      el("div", { class: "rd-eb-aa-row" }, el("span", { class: "rd-eb-aa-lbl" }, "Size", sizeReadout), sizeRange),
      el("div", { class: "rd-eb-aa-row" }, el("span", { class: "rd-eb-aa-lbl" }, "Spacing", lhReadout), lhRange),
      el("div", { class: "rd-eb-aa-row" }, el("span", { class: "rd-eb-aa-lbl" }, "Width"), el("div", { class: "rd-eb-aa-btns" }, ...widthBtns)),
      el("div", { class: "rd-eb-aa-row" }, el("span", { class: "rd-eb-aa-lbl" }, "Align"), el("div", { class: "rd-eb-aa-btns" }, ...alignBtns)),
      el("div", { class: "rd-eb-aa-row" }, el("span", { class: "rd-eb-aa-lbl" }, "Layout"), el("div", { class: "rd-eb-aa-btns" }, ...layoutBtns)),
      el("div", { class: "rd-eb-aa-toggles" },
        el("label", { class: "rd-check" }, bionicCb, "Bionic Reading"),
        el("label", { class: "rd-check" }, rulerCb, "Focus Ruler"),
      ),
    );
    return pop;
  }

  _ebBuildSelectionPopover() {
    const colorBtn = (c, hex) => el("button", {
      type: "button",
      class: "rd-eb-hlswatch",
      title: `Highlight (${c})`,
      "aria-label": `Highlight ${c}`,
      style: `background:${hex}`,
      onclick: () => this._ebSaveHighlight(c, ""),
    });
    return el("div", { class: "rd-eb-sel-pop", hidden: true },
      colorBtn("yellow", "#fef08a"),
      colorBtn("mint", "#bbf7d0"),
      colorBtn("sky", "#bae6fd"),
      colorBtn("rose", "#fecdd3"),
      el("button", { type: "button", class: "rd-eb-selbtn", onclick: async () => {
        const savedText = this._ebState.selectedText;
        this._ebSelPop.hidden = true;
        const noteIn = el("textarea", { class: "rd-eb-noteinput", rows: "3", placeholder: "Write a note…" });
        const choice = await this._dialog(
          "Add Highlight Note",
          [el("div", { class: "rd-field" }, el("label", {}, "Note"), noteIn)],
          [["cancel", "Cancel"], ["ok", "Save Highlight", "seal"]],
        );
        if (choice === "ok") {
          this._ebState.selectedText = savedText;
          this._ebSaveHighlight("yellow", noteIn.value.trim());
        }
      } }, "Note"),
      el("button", { type: "button", class: "rd-eb-selbtn", onclick: () => this._ebCopySelectionQuote() }, "Copy quote"),
      el("button", { type: "button", class: "rd-eb-selbtn", onclick: () => this._ebReadFromSelection() }, "Read"),
    );
  }

  _ebToggleAa(force = null) {
    const next = force !== null ? !!force : this._ebAaPop.hidden;
    this._ebAaPop.hidden = !next;
    this._ebAaBtn.setAttribute("aria-expanded", String(next));
    if (next && this._ebAaSync) this._ebAaSync();
  }

  _ebSetPref(key, val) {
    const { ratio } = this._ebPlace();
    this._ebPrefs[key] = val;
    store.set(PREFS_KEY, this._ebPrefs);
    this._ebApplyPrefs();
    if (ratio > 0) this._ebGoWithin(ratio);  // (the same place, in the new look)
    if (this._ebAaSync) this._ebAaSync();
  }

  _ebApplyPrefs() {
    if (!this.ebookStage) return;
    const p = this._ebPrefs;
    this.ebookStage.dataset.ebTheme = p.theme;
    this.ebookStage.dataset.ebFont = p.font;
    this.ebookStage.dataset.ebLayout = p.layout;
    this.ebookStage.style.setProperty("--eb-size", `${p.size}px`);
    this.ebookStage.style.setProperty("--eb-lh", String(p.lineHeight));
    this.ebookStage.style.setProperty("--eb-width", `${p.width}px`);
    this.ebookStage.style.setProperty("--eb-align", p.align);
    const colMode = p.layout === "paginated" || p.layout === "spread";
    if (this._ebColPrev) this._ebColPrev.hidden = !colMode;
    if (this._ebColNext) this._ebColNext.hidden = !colMode;
    if (this._ebFocusRuler) this._ebFocusRuler.hidden = !p.focusRuler;
    if (this._ebCanvas) this._ebCanvas.scrollLeft = 0;
  }

  _ebRevokeBlobs() {
    for (const u of this._ebBlobUrls || []) {
      try { URL.revokeObjectURL(u); } catch {}
    }
    this._ebBlobUrls = [];
  }

  async openEbookView(opts = {}) {
    if (!this.doc && !this.activeTab) return;
    const tab = this.activeTab;
    this._ebToggleAa(false);
    this._ebFootnotePop.hidden = true;
    this._ebSelPop.hidden = true;
    this._trimAllReaderMemory?.(true);
    this.ebookStage.hidden = false;
    this.container.setAttribute("aria-hidden", "true");
    this.container.inert = true;
    if (this.ebookModeBtn) this.ebookModeBtn.setAttribute("aria-pressed", "true");
    this._ebState.active = true;
    this._ebPageTools();

    const sameTabBook = this._ebState.book && this._ebState.tabId === tab?.id;
    if (!sameTabBook) {
      this._ebArticle.replaceChildren(el("p", { class: "rd-eb-loading" }, "Preparing reflowable book view…"));
      this._ebCoverHero.hidden = true;
      try {
        let res;
        if (tab?.fileId) {
          res = await fetch("/api/ebook/structure", {
            method: "POST",
            headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
            body: JSON.stringify({ file_id: tab.fileId, password: tab.password || "" }),
          });
        } else {
          const fd = new FormData();
          if (tab?.sourceFile instanceof File) {
            fd.append("file", tab.sourceFile, tab.sourceName || tab.sourceFile.name);
            fd.append("filename", tab.sourceName || tab.sourceFile.name);
          } else {
            const bytes = await this._currentBytes();
            fd.append("file", new Blob([bytes], { type: "application/pdf" }), tab?.name || "document.pdf");
            fd.append("filename", tab?.name || "document.pdf");
          }
          if (tab?.password) fd.append("password", tab.password);
          res = await fetch("/api/ebook/structure", {
            method: "POST",
            headers: this.token ? { "X-Pdfm-Token": this.token } : {},
            body: fd,
          });
        }
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
        this._ebState.book = data;
        this._ebState.tabId = tab?.id || null;
        this._ebState.chapterIdx = 0;

        if (data.book_id) {
          try {
            const aRes = await fetch(`/api/ebook/annotations?book_id=${encodeURIComponent(data.book_id)}`, {
              headers: this.token ? { "X-Pdfm-Token": this.token } : {},
            });
            if (aRes.ok) this._ebState.annotations = await aRes.json();
          } catch {}
        }
      } catch (err) {
        this.closeEbookView();
        this.toast(`Reading View failed: ${err?.message || err}`);
        return;
      }
    }

    const book = this._ebState.book;
    const chaps = book?.chapters || [];
    let ratio = 0;
    if (typeof opts?.ebookPos?.chapter === "number") {
      this._ebState.chapterIdx = Math.max(0, Math.min(chaps.length - 1, opts.ebookPos.chapter));
      ratio = Math.min(1, Math.max(0, Number(opts.ebookPos.ratio) || 0));
    } else if (typeof opts?.chapter === "number") {
      this._ebState.chapterIdx = Math.max(0, Math.min(chaps.length - 1, opts.chapter));
    }

    this._ebBarTitle.textContent = book?.metadata?.title || tab?.name || "Reading View";
    this._ebExportBtn.textContent = book?.is_ebook ? "Typeset PDF…" : "Export EPUB…";
    this._ebScrubber.max = String(Math.max(0, chaps.length - 1));
    this._ebRenderDrawer();
    await this._ebRenderChapter(ratio);
    if (opts?.find) {
      this._ebFindInput.value = opts.find;
      this._ebRunSearch(opts.find);
    }
    this._ebCanvas.focus({ preventScroll: true });
  }

  /** The controls that work on the pages rest while Book View covers them. */
  _ebPageTools() {
    const on = !!this._ebState.active;
    clearTimeout(this._progressTimer);  // (the page's place would replace the book's)
    for (const part of this.pageTools) part.inert = on;
    if (on) {
      this.gaveWay = null;
      this.closeFind();
      this.closeAnnotate();
      this.toggleScaleBar(false);
    }
    this._syncMobileDock?.();
  }

  /** A tool that works on the pages was asked for: they come back. */
  _ebGiveWay() { if (this._ebState?.active) this.closeEbookView(); }

  closeEbookView() {
    if (!this._ebState?.active && this.ebookStage?.hidden) return;
    this._ebState.active = false;
    this._ebPageTools();
    this.ebookStage.hidden = true;
    this.container.removeAttribute("aria-hidden");
    this.container.inert = false;
    if (this.doc && this.pdfViewer?.pdfDocument) this.pdfViewer.update?.();
    if (this.ebookModeBtn) this.ebookModeBtn.setAttribute("aria-pressed", "false");
    this._ebToggleAa(false);
    this._ebFootnotePop.hidden = true;
    this._ebSelPop.hidden = true;
    this._ebRevokeBlobs();
  }

  toggleEbookView() {
    if (!this.doc) return;
    if (this._ebState?.active) this.closeEbookView();
    else this.openEbookView();
  }

  _syncEbookOnTabChange() {
    if (!this.ebookStage) return;
    if (this._ebState.tabId && this.activeTab?.id !== this._ebState.tabId) {
      this.closeEbookView();
      this._ebState.book = null;
      this._ebState.tabId = null;
    }
    if (!this.doc) {
      this.closeEbookView();
      this._ebState.book = null;
      this._ebState.tabId = null;
    }
    if (this.ebookModeBtn) this.ebookModeBtn.disabled = !this.doc;
  }

  async _ebHydrateAssets() {
    this._ebRevokeBlobs();
    const imgs = [...this._ebArticle.querySelectorAll("img[data-asset-src]"), ...this._ebCoverHero.querySelectorAll("img[data-asset-src]")];
    for (const img of imgs) {
      const url = img.getAttribute("data-asset-src");
      if (!url) continue;
      try {
        const res = await fetch(url, { headers: this.token ? { "X-Pdfm-Token": this.token } : {} });
        if (!res.ok) continue;
        const blob = await res.blob();
        const obj = URL.createObjectURL(blob);
        this._ebBlobUrls.push(obj);
        img.src = obj;
      } catch {}
    }
  }

  /** Show the chapter the reader is in, ``ratio`` of the way through it. */
  async _ebRenderChapter(ratio = 0) {
    const book = this._ebState.book;
    if (!book) return;
    const chaps = book.chapters || [];
    if (!chaps.length) {
      this._ebArticle.replaceChildren(el("p", {}, "Empty book."));
      return;
    }
    const idx = Math.max(0, Math.min(chaps.length - 1, this._ebState.chapterIdx));
    this._ebState.chapterIdx = idx;
    const ch = chaps[idx];

    this._ebFootnotePop.hidden = true;
    this._ebSelPop.hidden = true;
    this._ebPrevChBtn.disabled = idx <= 0;
    this._ebNextChBtn.disabled = idx >= chaps.length - 1;
    this._ebScrubber.value = String(idx);

    const meta = book.metadata || {};
    if (idx === 0 && (book.has_cover || meta.author || meta.description)) {
      this._ebCoverHero.hidden = false;
      const covEl = book.has_cover
        ? el("img", {
            class: "rd-eb-hero-img",
            "data-asset-src": `/api/ebook/asset/${encodeURIComponent(book.token)}/__cover__`,
            src: "data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==",
            alt: meta.title || "",
          })
        : null;
      this._ebCoverHero.replaceChildren(
        ...(covEl ? [covEl] : []),
        el("div", { class: "rd-eb-hero-meta" },
          el("h1", { class: "rd-eb-hero-title" }, meta.title || ch.title),
          meta.author ? el("div", { class: "rd-eb-hero-author" }, `by ${meta.author}`) : null,
          meta.series ? el("div", { class: "rd-eb-hero-series" }, `${meta.series}${meta.series_index ? ` #${meta.series_index}` : ""}`) : null,
          meta.description ? el("p", { class: "rd-eb-hero-desc" }, meta.description) : null,
        ),
      );
    } else {
      this._ebCoverHero.hidden = true;
      this._ebCoverHero.replaceChildren();
    }

    this._ebArticle.innerHTML = ch.html || "<p><em>(Empty section)</em></p>";
    this._ebApplyHighlightsToDom(idx);
    if (this._ebPrefs.bionic) _applyBionicToElement(this._ebArticle);

    this._ebCanvas.scrollTop = 0;
    this._ebCanvas.scrollLeft = 0;
    this._ebShowPlace();
    this._ebRenderDrawer();
    await this._ebHydrateAssets();
    if (ratio > 0 && this._ebState.chapterIdx === idx) this._ebGoWithin(ratio);  // (pictures are in: the length is right)
    this._ebShowPlace();
    this._ebSyncProgress();
  }

  /** How far the chapter can be scrolled, down or (in columns) across. */
  _ebScrollRoom() {
    const c = this._ebCanvas, across = this._ebPrefs.layout !== "scroll";
    return { across, room: across ? c.scrollWidth - c.clientWidth : c.scrollHeight - c.clientHeight };
  }

  _ebGoWithin(ratio) {
    const { across, room } = this._ebScrollRoom();
    this._ebCanvas[across ? "scrollLeft" : "scrollTop"] = Math.round(room * ratio);
  }

  /** Where the reader is: ``ratio`` through the chapter and ``done`` through
   *  the book (by its words), both 0 at the start and 1 at the end. */
  _ebPlace() {
    const chaps = this._ebState.book?.chapters || [], idx = this._ebState.chapterIdx || 0;
    const { across, room } = this._ebScrollRoom();
    const last = idx > 0 && idx === chaps.length - 1;
    // (A last chapter that's all in view is read to its end.)
    const ratio = room > 4 ? Math.min(1, Math.max(0, this._ebCanvas[across ? "scrollLeft" : "scrollTop"] / (room - 2))) : last ? 1 : 0;
    const words = chaps.map((c) => Math.max(1, Number(c.word_count) || 0));
    const all = words.reduce((sum, n) => sum + n, 0) || 1;
    const before = words.slice(0, idx).reduce((sum, n) => sum + n, 0);
    return { ratio, all, chapter: words[idx] || 0, done: Math.min(1, (before + ratio * (words[idx] || 0)) / all) };
  }

  _ebShowPlace() {
    const chaps = this._ebState.book?.chapters || [];
    if (!chaps.length) return;
    const { ratio, all, chapter, done } = this._ebPlace();
    const minutes = (words) => { const m = Math.max(words > 0 ? 1 : 0, Math.round(words / 230)); return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m} min`; };
    this._ebProgressLabel.textContent = `Ch ${this._ebState.chapterIdx + 1}/${chaps.length} · ${Math.round(done * 100)}% · ~${minutes(chapter * (1 - ratio))} in ch · ~${minutes(all * (1 - done))} left`;
  }

  _ebApplyHighlightsToDom(chapIdx) {
    const hls = (this._ebState.annotations?.highlights || []).filter((h) => Number(h.chapter) === chapIdx);
    if (!hls.length) return;
    const walker = document.createTreeWalker(this._ebArticle, NodeFilter.SHOW_TEXT);
    const nodes = [];
    let n;
    while ((n = walker.nextNode())) nodes.push(n);
    for (const hl of hls) {
      const needle = (hl.text || "").trim();
      if (!needle || needle.length < 3) continue;
      for (const tn of nodes) {
        const val = tn.nodeValue || "";
        const pos = val.indexOf(needle.slice(0, 60));
        if (pos >= 0) {
          const matchLen = Math.min(needle.length, val.length - pos);
          const before = val.slice(0, pos);
          const mid = val.slice(pos, pos + matchLen);
          const after = val.slice(pos + matchLen);
          const mark = el("mark", { class: `rd-eb-hl rd-eb-hl-${hl.color || "yellow"}`, title: hl.note || "Highlight" }, mid);
          const parent = tn.parentNode;
          if (parent) {
            const frag = document.createDocumentFragment();
            if (before) frag.append(document.createTextNode(before));
            frag.append(mark);
            if (after) frag.append(document.createTextNode(after));
            parent.replaceChild(frag, tn);
          }
          break;
        }
      }
    }
  }

  _ebGoChapter(idx, ratio) {
    const chaps = this._ebState.book?.chapters || [];
    if (!chaps.length) return;
    const target = Math.max(0, Math.min(chaps.length - 1, idx));
    if (target === this._ebState.chapterIdx) {
      if (ratio !== undefined) this._ebGoWithin(Number(ratio) || 0);
      return;
    }
    this._ebState.chapterIdx = target;
    this._ebRenderChapter(Number(ratio) || 0);
  }

  _ebStepColumn(dir) {
    const step = Math.max(260, this._ebCanvas.clientWidth - 32);
    const maxScroll = this._ebCanvas.scrollWidth - this._ebCanvas.clientWidth;
    const next = this._ebCanvas.scrollLeft + dir * step;
    if (dir < 0 && this._ebCanvas.scrollLeft <= 4 && this._ebState.chapterIdx > 0) {
      this._ebGoChapter(this._ebState.chapterIdx - 1);
      return;
    }
    if (dir > 0 && this._ebCanvas.scrollLeft >= maxScroll - 4 && this._ebState.chapterIdx < (this._ebState.book?.chapters?.length || 1) - 1) {
      this._ebGoChapter(this._ebState.chapterIdx + 1);
      return;
    }
    this._ebCanvas.scrollLeft = Math.max(0, Math.min(maxScroll, next));
  }

  _ebRenderDrawer() {
    if (!this._ebDrawerBody) return;
    const isToc = this._ebState.drawerTab === "toc";
    this._ebTabToc.classList.toggle("active", isToc);
    this._ebTabNotes.classList.toggle("active", !isToc);

    if (isToc) {
      const toc = this._ebState.book?.toc || [];
      const cur = this._ebState.chapterIdx;
      const list = toc.length ? toc : (this._ebState.book?.chapters || []).map((c) => ({ title: c.title, chapter_index: c.index, level: 0 }));
      this._ebDrawerBody.replaceChildren(
        ...list.map((t) => el("button", {
          type: "button",
          class: t.chapter_index === cur ? "rd-eb-tocitem active" : "rd-eb-tocitem",
          style: `padding-left:${10 + (Number(t.level) || 0) * 14}px`,
          onclick: () => this._ebGoChapter(t.chapter_index),
        }, t.title || `Chapter ${t.chapter_index + 1}`)),
      );
      return;
    }

    const ann = this._ebState.annotations || { highlights: [], bookmarks: [] };
    const blocks = [];
    if ((ann.bookmarks || []).length) {
      blocks.push(el("div", { class: "rd-eb-notegrp" }, "Bookmarks"));
      for (const bm of ann.bookmarks) {
        blocks.push(el("div", { class: "rd-eb-noteitem" },
          el("button", { type: "button", class: "rd-eb-notejump", onclick: () => this._ebGoChapter(bm.chapter, bm.ratio) },
            `🔖 ${bm.label || `Chapter ${bm.chapter + 1}`}`),
          el("button", { type: "button", class: "rd-eb-notedel", title: "Remove bookmark", onclick: () => this._ebDeleteNote("bookmark", bm.id) }, "×"),
        ));
      }
    }
    if ((ann.highlights || []).length) {
      blocks.push(el("div", { class: "rd-eb-notegrp" }, "Highlights & Notes"));
      for (const hl of ann.highlights) {
        blocks.push(el("div", { class: "rd-eb-noteitem" },
          el("button", { type: "button", class: "rd-eb-notejump", onclick: () => this._ebGoChapter(hl.chapter) },
            el("span", { class: `rd-eb-hldot rd-eb-hl-${hl.color || "yellow"}` }),
            el("div", {},
              el("div", { class: "rd-eb-hltxt" }, `“${hl.text.slice(0, 120)}${hl.text.length > 120 ? "…" : ""}”`),
              hl.note ? el("div", { class: "rd-eb-hlcomment" }, hl.note) : null,
            ),
          ),
          el("button", { type: "button", class: "rd-eb-notedel", title: "Delete highlight", onclick: () => this._ebDeleteNote("highlight", hl.id) }, "×"),
        ));
      }
    }
    if (!blocks.length) {
      blocks.push(el("p", { class: "rd-eb-empty" }, "Select any passage to highlight or add a note, or click Bookmark."));
    }
    this._ebDrawerBody.replaceChildren(...blocks);
  }

  _ebHandleArticleClick(e) {
    this._ebSelPop.hidden = true;
    const link = e.target.closest("a");
    if (!link) {
      this._ebFootnotePop.hidden = true;
      return;
    }
    const href = link.getAttribute("href") || "";
    const ch = this._ebState.book?.chapters?.[this._ebState.chapterIdx];
    const chapHref = link.getAttribute("data-chapter-href");

    // 1) Footnote popover check
    if (href.startsWith("#")) {
      const fid = href.slice(1);
      const fnText = ch?.footnotes?.[fid];
      if (fnText) {
        e.preventDefault();
        this._ebShowFootnote(link, fnText);
        return;
      }
      const targetEl = fid ? this._ebArticle.querySelector(`[id="${CSS.escape(fid)}"]`) : null;
      if (targetEl) {
        e.preventDefault();
        if (link.getAttribute("data-epub-type") === "noteref" || /fn|note|ftn/i.test(fid)) {
          this._ebShowFootnote(link, targetEl.textContent.trim());
        } else {
          targetEl.scrollIntoView({ behavior: "smooth", block: "start" });
        }
        return;
      }
    }

    // 2) Internal chapter link navigation
    if (chapHref) {
      e.preventDefault();
      const clean = chapHref.split("#", 1)[0].split("?")[0].split("/").pop().toLowerCase();
      const targetCh = (this._ebState.book?.chapters || []).find((c) => (c.href || "").toLowerCase().endsWith(clean));
      if (targetCh) this._ebGoChapter(targetCh.index);
      return;
    }
  }

  _ebShowFootnote(anchorEl, text) {
    this._ebFootnotePop.replaceChildren(
      el("div", { class: "rd-eb-fn-head" },
        el("strong", {}, "Footnote"),
        el("button", { type: "button", class: "rd-btn", onclick: () => { this._ebFootnotePop.hidden = true; } }, "×"),
      ),
      el("div", { class: "rd-eb-fn-body" }, text),
    );
    const colRect = this._ebCanvas.getBoundingClientRect();
    const aRect = anchorEl.getBoundingClientRect();
    this._ebFootnotePop.style.left = `${Math.max(12, Math.min(colRect.width - 330, aRect.left - colRect.left))}px`;
    this._ebFootnotePop.style.top = `${Math.max(12, Math.min(colRect.height - 140, aRect.bottom - colRect.top + 8))}px`;
    this._ebFootnotePop.hidden = false;
  }

  _ebHandleSelection() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) {
      this._ebSelPop.hidden = true;
      return;
    }
    const text = sel.toString().trim();
    if (text.length < 2 || !this._ebArticle.contains(sel.anchorNode)) {
      this._ebSelPop.hidden = true;
      return;
    }
    const range = sel.getRangeAt(0);
    const rRect = range.getBoundingClientRect();
    const colRect = this._ebCanvas.getBoundingClientRect();
    this._ebState.selectedText = text;
    this._ebSelPop.style.left = `${Math.max(10, Math.min(colRect.width - 280, rRect.left - colRect.left))}px`;
    this._ebSelPop.style.top = `${Math.max(8, rRect.top - colRect.top - 42)}px`;
    this._ebSelPop.hidden = false;
  }

  async _ebSaveAnnotationsToServer() {
    const ann = this._ebState.annotations;
    if (!ann?.book_id) return;
    try {
      await fetch("/api/ebook/annotations", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
        body: JSON.stringify(ann),
      });
    } catch {}
  }

  async _ebSaveHighlight(color, note) {
    const text = (this._ebState.selectedText || "").trim();
    this._ebSelPop.hidden = true;
    if (!text) return;
    const ch = this._ebState.book?.chapters?.[this._ebState.chapterIdx];
    const entry = {
      id: Math.random().toString(36).slice(2, 10),
      chapter: this._ebState.chapterIdx,
      chapter_title: ch?.title || "",
      text,
      note: note || "",
      color,
      created_at: new Date().toISOString(),
    };
    this._ebState.annotations.book_id ||= this._ebState.book?.book_id || "";
    this._ebState.annotations.highlights = [entry, ...(this._ebState.annotations.highlights || [])];
    window.getSelection()?.removeAllRanges();
    await this._ebSaveAnnotationsToServer();
    await this._ebRenderChapter(this._ebPlace().ratio);
    this.toast("Highlight saved.");
  }

  async _ebAddBookmark() {
    const ch = this._ebState.book?.chapters?.[this._ebState.chapterIdx];
    const { ratio } = this._ebPlace();
    const entry = {
      id: Math.random().toString(36).slice(2, 10),
      chapter: this._ebState.chapterIdx,
      ratio: Number(ratio.toFixed(3)),
      label: ch?.title || `Chapter ${this._ebState.chapterIdx + 1}`,
      created_at: new Date().toISOString(),
    };
    this._ebState.annotations.book_id ||= this._ebState.book?.book_id || "";
    this._ebState.annotations.bookmarks = [entry, ...(this._ebState.annotations.bookmarks || [])];
    await this._ebSaveAnnotationsToServer();
    this._ebRenderDrawer();
    this.toast(`Bookmarked “${entry.label}”.`);
  }

  async _ebDeleteNote(kind, id) {
    if (kind === "bookmark") {
      this._ebState.annotations.bookmarks = (this._ebState.annotations.bookmarks || []).filter((b) => b.id !== id);
    } else {
      this._ebState.annotations.highlights = (this._ebState.annotations.highlights || []).filter((h) => h.id !== id);
      this._ebRenderChapter(this._ebPlace().ratio);
    }
    await this._ebSaveAnnotationsToServer();
    this._ebRenderDrawer();
  }

  async _ebCopySelectionQuote() {
    const text = (this._ebState.selectedText || "").trim();
    this._ebSelPop.hidden = true;
    if (!text) return;
    const book = this._ebState.book;
    const title = book?.metadata?.title || this.activeTab?.name || "Book";
    const ch = book?.chapters?.[this._ebState.chapterIdx]?.title || "";
    const quote = `“${text}” — ${title}${ch ? `, ${ch}` : ""}`;
    try {
      await navigator.clipboard.writeText(quote);
      this.toast("Copied quote with citation.");
    } catch {}
  }

  _ebReadFromSelection() {
    const selText = (this._ebState.selectedText || "").trim();
    this._ebSelPop.hidden = true;
    const full = (this._ebArticle.innerText || "").replace(/\s+/g, " ").trim();
    const pos = selText ? full.indexOf(selText.slice(0, 40)) : 0;
    const tail = pos >= 0 ? full.slice(pos) : full;
    const sents = tail.split(/(?<=[.!?])\s+/).map((s) => s.trim()).filter(Boolean);
    if (typeof this.speakEbookText === "function" && sents.length) this.speakEbookText(sents, 0);
  }

  _ebReadAloudFrom(startIdx = 0) {
    const full = (this._ebArticle.innerText || "").replace(/\s+/g, " ").trim();
    const sents = full.split(/(?<=[.!?])\s+/).map((s) => s.trim()).filter(Boolean);
    if (!sents.length) { this.toast("No text in this chapter."); return; }
    if (typeof this.speakEbookText === "function") this.speakEbookText(sents, startIdx);
  }

  _ebRunSearch(query) {
    const q = String(query || "").trim().toLowerCase();
    const chaps = this._ebState.book?.chapters || [];
    const hits = [];
    if (q.length >= 2) {
      for (const ch of chaps) {
        const div = document.createElement("div");
        div.innerHTML = ch.html || "";
        const txt = (div.textContent || "").toLowerCase();
        if (txt.includes(q)) hits.push({ chapter: ch.index, title: ch.title });
      }
    }
    this._ebState.searchHits = hits;
    this._ebState.searchHitIdx = hits.length ? 0 : -1;
    this._ebFindCount.textContent = q.length >= 2 ? `${hits.length} ch.` : "";
    if (hits.length) this._ebJumpToSearchHit(hits[0].chapter, q);
  }

  _ebStepSearch(dir) {
    const hits = this._ebState.searchHits || [];
    if (!hits.length) return;
    const n = hits.length;
    this._ebState.searchHitIdx = (this._ebState.searchHitIdx + dir + n) % n;
    this._ebFindCount.textContent = `${this._ebState.searchHitIdx + 1}/${n} ch.`;
    this._ebJumpToSearchHit(hits[this._ebState.searchHitIdx].chapter, this._ebFindInput.value.trim());
  }

  async _ebJumpToSearchHit(chapIdx, q) {
    if (chapIdx !== this._ebState.chapterIdx) {
      this._ebState.chapterIdx = chapIdx;
      await this._ebRenderChapter();
    }
    if (!q) return;
    const walker = document.createTreeWalker(this._ebArticle, NodeFilter.SHOW_TEXT);
    let node;
    const ql = q.toLowerCase();
    while ((node = walker.nextNode())) {
      const idx = (node.nodeValue || "").toLowerCase().indexOf(ql);
      if (idx >= 0) {
        const range = document.createRange();
        range.setStart(node, idx);
        range.setEnd(node, idx + q.length);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        node.parentElement?.scrollIntoView({ behavior: "smooth", block: "center" });
        break;
      }
    }
  }

  _ebSyncProgressDebounced() {
    clearTimeout(this._ebProgTimer);
    this._ebProgTimer = setTimeout(() => this._ebSyncProgress(), 600);
  }

  _ebSyncProgress() {
    const tab = this.activeTab;
    const book = this._ebState.book;
    if (!tab?.fileId || !book) return;
    const chaps = book.chapters || [];
    const chIdx = this._ebState.chapterIdx || 0;
    const { ratio, done } = this._ebPlace();
    const total = this.doc?.numPages || Math.max(1, chaps.length);
    const pageApprox = 1 + Math.round(done * (total - 1));
    fetch("/api/library/progress", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
      body: JSON.stringify({
        file_id: tab.fileId,
        page: pageApprox,
        total,
        percent: Math.round(done * 100),
        chapter: chIdx,
        ebook_pos: { chapter: chIdx, ratio: Number(ratio.toFixed(3)) },
      }),
    }).catch(() => {});
  }

  async _ebHandleExport() {
    if (this._ebState.book?.is_ebook) await this.openTypesetPdfDialog();
    else await this.exportCurrentAsEpub();
  }

  async openTypesetPdfDialog() {
    if (!this.doc) return;
    const presetSel = el("select", {},
      el("option", { value: "trade_6x9" }, "6×9 in — Trade Paperback"),
      el("option", { value: "digest" }, "5.5×8.5 in — Digest Novel"),
      el("option", { value: "a5" }, "A5 — Pocket Edition"),
      el("option", { value: "ereader" }, "6 in E-Reader"),
      el("option", { value: "letter" }, "US Letter"),
      el("option", { value: "a4" }, "A4"),
    );
    const fontSel = el("select", {},
      el("option", { value: "serif" }, "Serif (Book Roman)"),
      el("option", { value: "sans" }, "Sans-Serif (Clean)"),
      el("option", { value: "mono" }, "Monospace"),
    );
    const sizeIn = el("input", { type: "number", value: "11", min: "8", max: "20", step: "0.5" });
    const justifyCb = el("input", { type: "checkbox", checked: true });
    const hdrCb = el("input", { type: "checkbox", checked: true });
    const numCb = el("input", { type: "checkbox", checked: true });

    const body = [
      el("div", { class: "rd-field" }, el("label", {}, "Trim / Page Size"), presetSel),
      el("div", { class: "rd-field" }, el("label", {}, "Font Family"), fontSel),
      el("div", { class: "rd-field" }, el("label", {}, "Font Size (pt)"), sizeIn),
      el("label", { class: "rd-check", style: "margin:4px 0" }, justifyCb, "Full-justify paragraphs"),
      el("label", { class: "rd-check", style: "margin:4px 0" }, hdrCb, "Running book headers"),
      el("label", { class: "rd-check", style: "margin:4px 0" }, numCb, "Page numbers"),
    ];
    const choice = await this._dialog("Re-Typeset E-Book to PDF", body, [["cancel", "Cancel"], ["export", "Typeset & Download", "seal"]]);
    if (choice !== "export") return;

    const tab = this.activeTab;
    this.toast("Typesetting book PDF…", 3500);
    try {
      let res;
      const opts = {
        preset: presetSel.value,
        font_family: fontSel.value,
        font_size: Number(sizeIn.value) || 11,
        justify: justifyCb.checked,
        running_headers: hdrCb.checked,
        page_numbers: numCb.checked,
        include_cover: true,
      };
      if (tab?.fileId) {
        res = await fetch("/api/ebook/export-pdf", {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
          body: JSON.stringify({ file_id: tab.fileId, ...opts }),
        });
      } else if (tab?.sourceFile instanceof File) {
        const fd = new FormData();
        fd.append("file", tab.sourceFile, tab.sourceName || tab.sourceFile.name);
        for (const [k, v] of Object.entries(opts)) fd.append(k, String(v));
        res = await fetch("/api/ebook/export-pdf", {
          method: "POST",
          headers: this.token ? { "X-Pdfm-Token": this.token } : {},
          body: fd,
        });
      } else {
        throw new Error("Typesetting requires an EPUB, FB2, or MOBI source file.");
      }
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `HTTP ${res.status}`);
      const blob = await res.blob();
      const baseName = (tab?.name || "book").replace(/\.[^.]+$/, "");
      const url = URL.createObjectURL(blob);
      const a = el("a", { href: url, download: `${baseName}_${opts.preset}.pdf`, hidden: true });
      document.body.append(a);
      a.click();
      setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 1500);
      this.toast("Typeset PDF downloaded.");
    } catch (err) {
      this.toast(`Typeset failed: ${err?.message || err}`);
    }
  }

  async exportCurrentAsEpub() {
    if (!this.doc) return;
    const tab = this.activeTab;
    const titleIn = el("input", { type: "text", value: (tab?.name || "document").replace(/\.[^.]+$/, "") });
    const authorIn = el("input", { type: "text", placeholder: "Author name (optional)" });
    const coverCb = el("input", { type: "checkbox", checked: true });
    const imgCb = el("input", { type: "checkbox", checked: true });
    const splitCb = el("input", { type: "checkbox", checked: true });

    const body = [
      el("div", { class: "rd-field" }, el("label", {}, "Book Title"), titleIn),
      el("div", { class: "rd-field" }, el("label", {}, "Author"), authorIn),
      el("label", { class: "rd-check", style: "margin:4px 0" }, coverCb, "Render page 1 as cover image"),
      el("label", { class: "rd-check", style: "margin:4px 0" }, imgCb, "Extract embedded figures"),
      el("label", { class: "rd-check", style: "margin:4px 0" }, splitCb, "Split chapters by outline/headings"),
    ];
    const choice = await this._dialog("Export PDF as EPUB 3.3 E-Book", body, [["cancel", "Cancel"], ["export", "Create EPUB", "seal"]]);
    if (choice !== "export") return;

    this.toast("Building EPUB 3.3 archive…", 3500);
    try {
      const opts = {
        title: titleIn.value.trim(),
        author: authorIn.value.trim(),
        include_cover: coverCb.checked,
        extract_images: imgCb.checked,
        split_chapters: splitCb.checked,
      };
      let res;
      if (tab?.fileId && this.isPristine()) {
        res = await fetch("/api/ebook/to-epub", {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
          body: JSON.stringify({ file_id: tab.fileId, password: tab.password || "", ...opts }),
        });
      } else {
        const fd = new FormData();
        const bytes = await this._currentBytes();
        fd.append("file", new Blob([bytes], { type: "application/pdf" }), tab?.name || "document.pdf");
        if (tab?.password) fd.append("password", tab.password);
        for (const [k, v] of Object.entries(opts)) fd.append(k, String(v));
        res = await fetch("/api/ebook/to-epub", {
          method: "POST",
          headers: this.token ? { "X-Pdfm-Token": this.token } : {},
          body: fd,
        });
      }
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || `HTTP ${res.status}`);
      const blob = await res.blob();
      const baseName = (titleIn.value.trim() || tab?.name || "book").replace(/\.[^.]+$/, "");
      const url = URL.createObjectURL(blob);
      const a = el("a", { href: url, download: `${baseName}.epub`, hidden: true });
      document.body.append(a);
      a.click();
      setTimeout(() => { a.remove(); URL.revokeObjectURL(url); }, 1500);
      this.toast("EPUB 3.3 downloaded.");
    } catch (err) {
      this.toast(`EPUB export failed: ${err?.message || err}`);
    }
  }
};
