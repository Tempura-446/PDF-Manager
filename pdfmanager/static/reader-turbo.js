/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Turbo Native Render (C++ PDFium) viewer overlay mixin for Reader.

import { el, store } from "./readerkit.js";

export const ReaderTurbo = (Base) => class extends Base {
  toggleTurboMode() {
    if (!this.doc) return;
    if (this._turbo?.active) {
      this.closeTurboMode();
      return;
    }
    const fileId = this.activeTab?.fileId;
    if (!fileId) {
      this.toast("Fast view works for files opened from this computer (Open, Recent or the Bookshelf).");
      return;
    }
    const total = this.pdfViewer?.pagesCount || this.doc?.numPages || 1;
    const startPage = this.currentPage || 1;
    const savedDpi = Number(store.get("pdfm-turbo-dpi", 144)) || 144;
    const savedNight = !!store.get("pdfm-turbo-night", false);

    const dpiSel = el("select", { class: "rd-tts-speed", "aria-label": "Base Render DPI" },
      ...[100, 144, 200, 260, 300].map((d) => el("option", { value: String(d) }, `${d} DPI`)),
    );
    dpiSel.value = String([100, 144, 200, 260, 300].includes(savedDpi) ? savedDpi : 144);

    const pageInput = el("input", {
      type: "number",
      class: "rd-turbo-page-input",
      min: "1",
      max: String(total),
      value: String(startPage),
      "aria-label": "Jump to page",
    });
    const totalLbl = el("span", { class: "rd-tts-status" }, `/ ${total}`);
    const prevBtn = el("button", { type: "button", class: "rd-btn", title: "Previous page (←)", onclick: () => this._renderTurboPage((this._turbo?.page || 1) - 1) }, "‹");
    const nextBtn = el("button", { type: "button", class: "rd-btn", title: "Next page (→)", onclick: () => this._renderTurboPage((this._turbo?.page || 1) + 1) }, "›");

    const zoomOutBtn = el("button", { type: "button", class: "rd-btn", title: "Zoom out (−)", onclick: () => this._setTurboZoom((this._turbo?.zoom || 1) - 0.25) }, "−");
    const zoomLbl = el("button", { type: "button", class: "rd-btn", title: "Fit page (0)", onclick: () => this._setTurboFit("page") }, "Fit");
    const zoomInBtn = el("button", { type: "button", class: "rd-btn", title: "Zoom in (+)", onclick: () => this._setTurboZoom((this._turbo?.zoom || 1) + 0.25) }, "+");
    const fitWBtn = el("button", { type: "button", class: "rd-btn", title: "Fit width (W)", onclick: () => this._setTurboFit("width") }, "Width");
    const rotBtn = el("button", { type: "button", class: "rd-btn", title: "Rotate 90° clockwise (R)", onclick: () => this._rotateTurbo(90) }, "↻");
    const nightBtn = el("button", { type: "button", class: "rd-btn", title: "Toggle Night Mode (N)", onclick: () => this._toggleTurboNight() }, savedNight ? "☀" : "☾");

    const findInput = el("input", {
      type: "search",
      class: "rd-turbo-find-input",
      placeholder: "Find in PDF (Ctrl+F)",
      "aria-label": "Find text in PDF",
    });
    const findPrevBtn = el("button", { type: "button", class: "rd-btn", title: "Previous matching page (Shift+Enter)", onclick: () => this._findTurboNextPage(-1) }, "‹");
    const findNextBtn = el("button", { type: "button", class: "rd-btn", title: "Next matching page (Enter)", onclick: () => this._findTurboNextPage(1) }, "›");
    const findCount = el("span", { class: "rd-tts-status" }, "");
    const copyBtn = el("button", { type: "button", class: "rd-btn", title: "Copy the page's text", onclick: () => this._copyTurboPageText() }, "Copy Text");
    const metricPill = el("span", { class: "rd-turbo-pill", title: "How long the page took to draw" }, "");
    const exitBtn = el("button", { type: "button", class: "rd-btn", title: "Close the fast view (Esc)", onclick: () => this.closeTurboMode() }, "Exit");

    const img = el("img", { alt: "The page", draggable: false });
    const hlLayer = el("div", { class: "rd-turbo-hl-layer" });
    const pageWrap = el("div", { class: "rd-turbo-page-wrap" }, img, hlLayer);
    const stage = el("div", { class: "rd-turbo-stage" }, pageWrap);
    const overlay = el("div", {
      class: `rd-turbo-overlay${savedNight ? " is-night" : ""}`,
      role: "dialog",
      "aria-label": "Fast view",
      tabIndex: -1,
    },
      el("div", { class: "rd-turbo-bar" },
        el("span", { class: "rd-turbo-title", title: this.activeTab?.name || "PDF" }, `Fast view · ${this.activeTab?.name || "PDF"}`),
        prevBtn,
        pageInput,
        totalLbl,
        nextBtn,
        el("span", { class: "rd-turbo-sep" }),
        zoomOutBtn,
        zoomLbl,
        zoomInBtn,
        fitWBtn,
        rotBtn,
        nightBtn,
        dpiSel,
        el("span", { class: "rd-turbo-sep" }),
        findInput,
        findPrevBtn,
        findNextBtn,
        findCount,
        copyBtn,
        metricPill,
        exitBtn,
      ),
      stage,
    );
    // Buttons that show only a sign say what they do.
    for (const b of overlay.querySelectorAll("button[title]")) if (b.textContent.length === 1) b.setAttribute("aria-label", b.title);

    pageInput.addEventListener("change", () => {
      const target = Number(pageInput.value);
      if (Number.isFinite(target) && this._turbo?.active) this._renderTurboPage(target);
    });
    dpiSel.addEventListener("change", () => {
      const d = Number(dpiSel.value) || 144;
      store.set("pdfm-turbo-dpi", d);
      if (this._turbo?.active) {
        this._turbo.dpi = d;
        this._renderTurboPage(this._turbo.page);
      }
    });
    let findTimer = null;
    findInput.addEventListener("input", () => {
      clearTimeout(findTimer);
      findTimer = setTimeout(() => {
        if (this._turbo?.active) this._searchTurboPage(findInput.value);
      }, 140);
    });
    findInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        clearTimeout(findTimer);
        if (this._turbo?.active) this._findTurboNextPage(e.shiftKey ? -1 : 1);
      } else if (e.key === "Escape") {
        e.stopPropagation();
        findInput.value = "";
        this._searchTurboPage("");
        overlay.focus();
      }
    });

    // Ctrl+Wheel zoom + edge-scroll page turning when at top/bottom of page
    let lastEdgeTurn = 0;
    const onWheel = (e) => {
      if (!this._turbo?.active) return;
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const delta = e.deltaY < 0 ? 0.2 : -0.2;
        this._setTurboZoom((this._turbo.zoom || 1) + delta);
        return;
      }
      const now = performance.now();
      if (now - lastEdgeTurn < 260) return;
      const atBottom = stage.scrollTop + stage.clientHeight >= stage.scrollHeight - 2;
      const atTop = stage.scrollTop <= 2;
      if (e.deltaY > 18 && atBottom && this._turbo.page < this._turbo.total) {
        e.preventDefault();
        lastEdgeTurn = now;
        this._renderTurboPage(this._turbo.page + 1).then(() => { stage.scrollTop = 0; });
      } else if (e.deltaY < -18 && atTop && this._turbo.page > 1) {
        e.preventDefault();
        lastEdgeTurn = now;
        this._renderTurboPage(this._turbo.page - 1).then(() => { stage.scrollTop = stage.scrollHeight; });
      }
    };
    stage.addEventListener("wheel", onWheel, { passive: false });

    let pan = null;
    stage.addEventListener("mousedown", (e) => {
      if (e.button !== 0 || !this._turbo?.active) return;
      if (stage.scrollWidth <= stage.clientWidth && stage.scrollHeight <= stage.clientHeight) return;
      pan = { x: e.clientX, y: e.clientY, sx: stage.scrollLeft, sy: stage.scrollTop };
      stage.classList.add("is-panning");
    });
    const onMouseMove = (e) => {
      if (!pan) return;
      stage.scrollLeft = pan.sx - (e.clientX - pan.x);
      stage.scrollTop = pan.sy - (e.clientY - pan.y);
    };
    const onMouseUp = () => {
      if (!pan) return;
      pan = null;
      stage.classList.remove("is-panning");
    };
    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);

    const onKey = (e) => {
      if (!this._turbo?.active) return;
      const inInput = document.activeElement === pageInput || document.activeElement === findInput;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
        e.preventDefault();
        findInput.focus();
        findInput.select();
        return;
      }
      if (e.key === "Escape") { e.preventDefault(); this.closeTurboMode(); return; }
      if (inInput) return;
      if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); this._renderTurboPage(this._turbo.page + 1); }
      else if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); this._renderTurboPage(this._turbo.page - 1); }
      else if (e.key === "Home") { e.preventDefault(); this._renderTurboPage(1); }
      else if (e.key === "End") { e.preventDefault(); this._renderTurboPage(this._turbo.total); }
      else if (e.key === "+" || e.key === "=") { e.preventDefault(); this._setTurboZoom((this._turbo.zoom || 1) + 0.25); }
      else if (e.key === "-") { e.preventDefault(); this._setTurboZoom((this._turbo.zoom || 1) - 0.25); }
      else if (e.key === "0") { e.preventDefault(); this._setTurboFit("page"); }
      else if (e.key.toLowerCase() === "w") { e.preventDefault(); this._setTurboFit("width"); }
      else if (e.key.toLowerCase() === "r") { e.preventDefault(); this._rotateTurbo(90); }
      else if (e.key.toLowerCase() === "n") { e.preventDefault(); this._toggleTurboNight(); }
    };
    window.addEventListener("keydown", onKey);
    const onResize = () => { if (this._turbo?.active) this._applyTurboLayout(); };
    window.addEventListener("resize", onResize);

    this._turbo = {
      active: true,
      fileId,
      page: startPage,
      total,
      dpi: Number(dpiSel.value) || 144,
      rotation: 0,
      fitMode: "page",
      zoom: 1,
      night: savedNight,
      natW: 0,
      natH: 0,
      seq: 0,
      abort: null,
      cache: new Map(), // key -> { url, w, h, total }
      overlay,
      stage,
      pageWrap,
      img,
      hlLayer,
      pageInput,
      totalLbl,
      prevBtn,
      nextBtn,
      zoomLbl,
      nightBtn,
      findInput,
      findCount,
      metricPill,
      onKey,
      onResize,
      onMouseMove,
      onMouseUp,
    };
    this._trimAllReaderMemory?.(true);
    this.root.append(overlay);
    overlay.focus();
    this._renderTurboPage(startPage);
  }

  closeTurboMode() {
    const t = this._turbo;
    if (!t) return;
    t.active = false;
    if (t.abort) { try { t.abort.abort(); } catch (_) {} }
    window.removeEventListener("keydown", t.onKey);
    window.removeEventListener("resize", t.onResize);
    window.removeEventListener("mousemove", t.onMouseMove);
    window.removeEventListener("mouseup", t.onMouseUp);
    if (t.img) {
      t.img.removeAttribute?.("src");
    }
    if (t._evictedSrcUrls) {
      for (const u of t._evictedSrcUrls) {
        try { URL.revokeObjectURL(u); } catch (_) {}
      }
      t._evictedSrcUrls.clear();
    }
    if (t.cache) {
      for (const entry of t.cache.values()) {
        try { URL.revokeObjectURL(entry.url); } catch (_) {}
      }
      t.cache.clear();
    }
    t.overlay?.remove();
    if (this.doc && this.pdfViewer?.pdfDocument) this.pdfViewer.update?.();
    const syncPage = t.page;
    this._turbo = null;
    if (this.doc && syncPage && syncPage !== this.currentPage) {
      this.goToPage(syncPage);
    }
  }

  _effectiveTurboDpi() {
    const t = this._turbo;
    if (!t) return 144;
    if (t.fitMode === "custom" && t.zoom > 1.35) {
      const boosted = Math.min(300, Math.round((t.dpi * Math.min(t.zoom, 2.2)) / 20) * 20);
      return Math.max(t.dpi, boosted);
    }
    return t.dpi;
  }

  _applyTurboLayout() {
    const t = this._turbo;
    if (!t?.active || !t.natW || !t.natH) return;
    const availW = Math.max(240, t.stage.clientWidth - 36);
    const availH = Math.max(240, t.stage.clientHeight - 36);
    const baseScale = Math.min(availW / t.natW, availH / t.natH);
    let targetW;
    if (t.fitMode === "page") {
      targetW = Math.round(t.natW * baseScale);
      t.zoom = 1;
      t.zoomLbl.textContent = "Fit";
    } else if (t.fitMode === "width") {
      const s = availW / t.natW;
      targetW = Math.round(availW);
      t.zoom = Number((s / Math.max(0.01, baseScale)).toFixed(2));
      t.zoomLbl.textContent = "Width";
    } else {
      targetW = Math.round(t.natW * baseScale * t.zoom);
      t.zoomLbl.textContent = `${Math.round(t.zoom * 100)}%`;
    }
    t.img.style.width = `${Math.max(120, targetW)}px`;
    const pannable = targetW > availW || (targetW * (t.natH / t.natW)) > availH;
    t.stage.classList.toggle("is-pannable", pannable);
  }

  _setTurboFit(mode) {
    const t = this._turbo;
    if (!t?.active) return;
    t.fitMode = mode;
    t.zoom = 1;
    this._applyTurboLayout();
  }

  _setTurboZoom(nextZoom) {
    const t = this._turbo;
    if (!t?.active) return;
    const prevDpi = this._effectiveTurboDpi();
    t.fitMode = "custom";
    t.zoom = Math.max(0.4, Math.min(4.0, Number(nextZoom) || 1));
    this._applyTurboLayout();
    // Auto-sharpen in C++ PDFium when zoomed in past 135%
    if (this._effectiveTurboDpi() !== prevDpi) {
      this._renderTurboPage(t.page);
    }
  }

  _rotateTurbo(deltaDeg) {
    const t = this._turbo;
    if (!t?.active) return;
    t.rotation = ((t.rotation || 0) + deltaDeg + 360) % 360;
    this._renderTurboPage(t.page);
  }

  _toggleTurboNight() {
    const t = this._turbo;
    if (!t?.active) return;
    t.night = !t.night;
    store.set("pdfm-turbo-night", t.night);
    t.overlay.classList.toggle("is-night", t.night);
    t.nightBtn.textContent = t.night ? "☀" : "☾";
  }

  _turboCachePut(key, entry) {
    const t = this._turbo;
    if (!t?.cache) return;
    if (t.cache.has(key)) {
      const old = t.cache.get(key);
      if (old.url !== entry.url) { try { URL.revokeObjectURL(old.url); } catch (_) {} }
      t.cache.delete(key);
    }
    t.cache.set(key, entry);
    t._evictedSrcUrls = t._evictedSrcUrls || new Set();
    while (t.cache.size > 10) {
      const oldestKey = t.cache.keys().next().value;
      const oldest = t.cache.get(oldestKey);
      t.cache.delete(oldestKey);
      if (oldest) {
        if (t.img?.src === oldest.url) {
          t._evictedSrcUrls.add(oldest.url);
        } else {
          try { URL.revokeObjectURL(oldest.url); } catch (_) {}
        }
      }
    }
    for (const u of t._evictedSrcUrls) {
      if (t.img?.src !== u) {
        try { URL.revokeObjectURL(u); } catch (_) {}
        t._evictedSrcUrls.delete(u);
      }
    }
  }

  async _renderTurboPage(targetPage) {
    const t = this._turbo;
    if (!t?.active) return;
    const pg = Math.max(1, Math.min(t.total, Number(targetPage) || 1));
    t.page = pg;
    const seq = ++t.seq;
    const dpi = this._effectiveTurboDpi();
    const rot = t.rotation || 0;
    t.prevBtn.disabled = pg <= 1;
    t.nextBtn.disabled = pg >= t.total;
    t.pageInput.value = String(pg);
    t.hlLayer.replaceChildren();

    const cacheKey = `${pg}@${dpi}@${rot}`;
    const cached = t.cache.get(cacheKey);
    if (cached) {
      // Zero-lag client RAM hit
      t.cache.delete(cacheKey);
      t.cache.set(cacheKey, cached);
      t.natW = cached.w;
      t.natH = cached.h;
      t.img.src = cached.url;
      this._applyTurboLayout();
      t.metricPill.textContent = "0.2 ms";
      t.metricPill.classList.add("is-hit");
      if (t.findInput.value.trim()) this._searchTurboPage(t.findInput.value);
      return;
    }

    if (t.abort) { try { t.abort.abort(); } catch (_) {} }
    const ctrl = new AbortController();
    t.abort = ctrl;
    t.metricPill.textContent = "Rendering…";
    t.metricPill.classList.remove("is-hit");

    const headers = this.token ? { "X-Pdfm-Token": this.token } : {};
    const t0 = performance.now();
    try {
      const url = `/api/render/page?id=${encodeURIComponent(t.fileId)}&page=${pg}&dpi=${dpi}&fmt=webp&rotation=${rot}`;
      const res = await fetch(url, { headers, signal: ctrl.signal });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const countHdr = Number(res.headers.get("X-Pdfm-Page-Count"));
      if (countHdr > 0) {
        t.total = countHdr;
        t.totalLbl.textContent = `/ ${countHdr}`;
        t.pageInput.max = String(countHdr);
      }
      const wHdr = Number(res.headers.get("X-Pdfm-Width")) || 0;
      const hHdr = Number(res.headers.get("X-Pdfm-Height")) || 0;
      const srvMs = res.headers.get("X-Pdfm-Render-Ms");
      const cacheHdr = res.headers.get("X-Pdfm-Cache");
      const blob = await res.blob();
      if (!t.active || seq !== t.seq) return;
      const objUrl = URL.createObjectURL(blob);
      this._turboCachePut(cacheKey, { url: objUrl, w: wHdr || 800, h: hHdr || 1000, total: t.total });
      t.natW = wHdr || 800;
      t.natH = hHdr || 1000;
      t.img.src = objUrl;
      this._applyTurboLayout();
      t.nextBtn.disabled = pg >= t.total;
      const msLabel = srvMs ? `${srvMs} ms` : `${(performance.now() - t0).toFixed(1)} ms`;
      const isHit = cacheHdr === "HIT";
      t.metricPill.textContent = msLabel;
      t.metricPill.classList.toggle("is-hit", isHit);
      if (t.findInput.value.trim()) this._searchTurboPage(t.findInput.value);
    } catch (err) {
      if (err?.name === "AbortError") return;
      if (t.active && seq === t.seq) {
        t.metricPill.textContent = "Error";
        this.toast(`The page could not be drawn: ${err?.message || err}`);
      }
    }
  }

  async _searchTurboPage(rawQuery) {
    const t = this._turbo;
    if (!t?.active) return;
    const q = String(rawQuery || "").trim();
    t.hlLayer.replaceChildren();
    if (!q) {
      t.findCount.textContent = "";
      return;
    }
    const headers = this.token ? { "X-Pdfm-Token": this.token } : {};
    const pg = t.page;
    const rot = t.rotation || 0;
    try {
      const url = `/api/render/text?id=${encodeURIComponent(t.fileId)}&page=${pg}&rotation=${rot}&q=${encodeURIComponent(q)}`;
      const res = await fetch(url, { headers });
      if (!res.ok) return;
      const data = await res.json();
      if (!t.active || t.page !== pg || t.findInput.value.trim() !== q) return;
      const matches = Array.isArray(data.matches) ? data.matches : [];
      t.findCount.textContent = matches.length ? `${matches.length} hit${matches.length === 1 ? "" : "s"}` : "0 hits";
      for (const m of matches) {
        t.hlLayer.append(el("div", {
          class: "rd-turbo-hl-box",
          style: `left:${(m.x * 100).toFixed(2)}%;top:${(m.y * 100).toFixed(2)}%;width:${(m.w * 100).toFixed(2)}%;height:${(m.h * 100).toFixed(2)}%;`,
        }));
      }
    } catch (_) {}
  }

  async _findTurboNextPage(dir = 1) {
    const t = this._turbo;
    if (!t?.active) return;
    const q = String(t.findInput.value || "").trim();
    if (!q) return;
    const headers = this.token ? { "X-Pdfm-Token": this.token } : {};
    t.findCount.textContent = "Searching…";
    try {
      const url = `/api/render/find?id=${encodeURIComponent(t.fileId)}&page=${t.page}&q=${encodeURIComponent(q)}&dir=${dir < 0 ? -1 : 1}`;
      const res = await fetch(url, { headers });
      if (!res.ok) return;
      const data = await res.json();
      if (!t.active || t.findInput.value.trim() !== q) return;
      if (data.found && data.page) {
        if (data.page !== t.page) {
          await this._renderTurboPage(data.page);
        } else {
          await this._searchTurboPage(q);
        }
      } else {
        t.findCount.textContent = "Not found";
      }
    } catch (_) {}
  }

  async _copyTurboPageText() {
    const t = this._turbo;
    if (!t?.active) return;
    const headers = this.token ? { "X-Pdfm-Token": this.token } : {};
    try {
      const url = `/api/render/text?id=${encodeURIComponent(t.fileId)}&page=${t.page}`;
      const res = await fetch(url, { headers });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const text = (data.text || "").trim();
      if (!text) {
        this.toast("No selectable text on this page (scanned image — run OCR first).");
        return;
      }
      await navigator.clipboard.writeText(text);
      this.toast(`Copied ${text.length.toLocaleString()} characters from page ${t.page}.`);
    } catch (err) {
      this.toast(`Copy text failed: ${err?.message || err}`);
    }
  }
};
