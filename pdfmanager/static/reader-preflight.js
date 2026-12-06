/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Print-production CMYK preflight & Output Preview mixin for Reader.

import { el } from "./readerkit.js";

export const ReaderPreflight = (Base) => class extends Base {
  /** Print-production CMYK preflight & Output Preview: inspect DPI, TAC ink limits,
   *  overprint/knockout, PDF/X-1a & PDF/X-4 compliance, C/M/Y/K plate separations,
   *  TAC heatmap, click-to-jump, and one-click press fixes. */
  async checkPreflight() {
    const tab = this.activeTab;
    if (!tab || !this.doc) return;

    const useFastId = Boolean(tab.fileId && !tab.dirty && !(this.doc?.annotationStorage?.size > 0));
    let cachedBytes = null;
    const ensureBytes = async () => {
      if (!cachedBytes) cachedBytes = await this._currentBytes();
      return cachedBytes;
    };

    const appendDoc = async (form) => {
      if (useFastId) {
        form.append("id", tab.fileId);
      } else {
        const bytes = await ensureBytes();
        form.append("file", new Blob([bytes], { type: "application/pdf" }), tab.name);
      }
      if (this.password) form.append("password", this.password);
    };

    let curProfile = "standard";
    let curMaxTac = "300";
    let curPlate = "all";
    let curPage = Math.max(1, Math.min(this.doc.numPages || 1, this.pdfViewer?.currentPageNumber || 1));
    const blobUrls = [];

    const runCheck = async () => {
      const form = new FormData();
      await appendDoc(form);
      form.append("profile", curProfile);
      form.append("max_tac", curMaxTac);
      const res = await fetch("/api/preflight/check", {
        method: "POST", headers: { "X-Pdfm-Token": this.token }, body: form,
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.error || res.statusText);
      return json;
    };

    this._busy(true);
    let data;
    try {
      data = await runCheck();
    } catch (e) {
      this._busy(false);
      this.toast("Print preflight failed: " + (e?.message || e));
      return;
    }
    this._busy(false);

    const profileSel = el("select", { class: "rd-zoom", "aria-label": "Compliance profile" },
      el("option", { value: "standard" }, "Standard Press"),
      el("option", { value: "pdfx-1a" }, "PDF/X-1a (CMYK, flat)"),
      el("option", { value: "pdfx-4" }, "PDF/X-4 (CMYK + alpha)"));
    const tacSel = el("select", { class: "rd-zoom", "aria-label": "Maximum ink limit (TAC)" },
      el("option", { value: "300" }, "300% (Coated)"),
      el("option", { value: "280" }, "280% (Uncoated)"),
      el("option", { value: "320" }, "320% (Sheetfed)"));
    tacSel.value = curMaxTac;

    const controlsBar = el("div", { class: "rd-pf-controls" },
      el("label", {}, "Profile ", profileSel),
      el("label", {}, "Max ink (TAC) ", tacSel));

    const head = el("p", { class: "rd-preflight-summary" });
    const list = el("ul", { class: "rd-preflight-list" });

    // Output Preview: C / M / Y / K plate separation & TAC heatmap
    const plateDefs = [
      ["all", "Composite"],
      ["c", "Cyan"],
      ["m", "Magenta"],
      ["y", "Yellow"],
      ["k", "Black (K)"],
      ["tac", "TAC Heatmap"],
    ];
    const plateBtns = new Map();
    const plateBar = el("div", { class: "rd-pf-plates", role: "group", "aria-label": "CMYK plates and TAC preview" });
    for (const [pid, plabel] of plateDefs) {
      const b = el("button", {
        type: "button",
        class: `rd-btn rd-pf-plate rd-pf-plate-${pid}${pid === curPlate ? " on" : ""}`,
      }, plabel);
      b.addEventListener("click", () => {
        curPlate = pid;
        for (const [id, btn] of plateBtns) btn.classList.toggle("on", id === curPlate);
        refreshPreview();
      });
      plateBtns.set(pid, b);
      plateBar.append(b);
    }

    const prevPageBtn = el("button", { type: "button", class: "rd-btn" }, "‹");
    const pageLabel = el("span", { class: "rd-pf-page-status" }, `${curPage} / ${this.doc.numPages}`);
    const nextPageBtn = el("button", { type: "button", class: "rd-btn" }, "›");
    const previewMeta = el("span", { class: "rd-pf-preview-meta" });
    const previewNav = el("div", { class: "rd-pf-preview-nav" },
      prevPageBtn, pageLabel, nextPageBtn, el("span", { style: "flex:1" }), previewMeta);

    const previewImg = el("img", { class: "rd-pf-preview-img", alt: "CMYK plate & TAC output preview" });
    const inkReadout = el("div", { class: "rd-pf-ink-readout" }, "Hover preview for live C / M / Y / K & TAC%");
    const previewBox = el("div", { class: "rd-pf-preview-box" }, plateBar, previewNav, previewImg, inkReadout);

    const inkCache = new Map();
    const ensureInkGrid = async (pageNum) => {
      if (inkCache.has(pageNum)) return inkCache.get(pageNum);
      try {
        const form = new FormData();
        await appendDoc(form);
        form.append("page", String(pageNum));
        form.append("dpi", "72");
        const res = await fetch("/api/preflight/inkmap", {
          method: "POST", headers: { "X-Pdfm-Token": this.token }, body: form,
        });
        if (!res.ok) return null;
        const g = await res.json();
        const bin = atob(g.cmyk_b64 || "");
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const entry = { width: g.width, height: g.height, data: bytes };
        inkCache.set(pageNum, entry);
        return entry;
      } catch {
        return null;
      }
    };

    previewImg.addEventListener("mousemove", (ev) => {
      const grid = inkCache.get(curPage);
      if (!grid || !previewImg.naturalWidth || !previewImg.naturalHeight) return;
      const rect = previewImg.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      // Account for object-fit: contain letterboxing inside previewImg
      const imgRatio = previewImg.naturalWidth / previewImg.naturalHeight;
      const boxRatio = rect.width / rect.height;
      let drawW = rect.width, drawH = rect.height, offX = 0, offY = 0;
      if (boxRatio > imgRatio) {
        drawW = rect.height * imgRatio;
        offX = (rect.width - drawW) / 2;
      } else {
        drawH = rect.width / imgRatio;
        offY = (rect.height - drawH) / 2;
      }
      const nx = (ev.clientX - rect.left - offX) / drawW;
      const ny = (ev.clientY - rect.top - offY) / drawH;
      if (nx < 0 || nx > 1 || ny < 0 || ny > 1) return;
      const gx = Math.min(grid.width - 1, Math.max(0, Math.floor(nx * grid.width)));
      const gy = Math.min(grid.height - 1, Math.max(0, Math.floor(ny * grid.height)));
      const idx = (gy * grid.width + gx) * 4;
      const c = grid.data[idx], m = grid.data[idx + 1], y = grid.data[idx + 2], k = grid.data[idx + 3];
      const tac = c + m + y + k;
      const over = tac > Number(curMaxTac);
      inkReadout.textContent = `C ${c}% · M ${m}% · Y ${y}% · K ${k}%  —  TAC ${tac}%${over ? " (OVER LIMIT)" : ""}`;
      inkReadout.classList.toggle("over", over);
    });
    previewImg.addEventListener("mouseleave", () => {
      inkReadout.textContent = "Hover preview for live C / M / Y / K & TAC%";
      inkReadout.classList.remove("over");
    });

    let previewSeq = 0;
    const refreshPreview = async () => {
      const seq = ++previewSeq;
      pageLabel.textContent = `Page ${curPage} / ${this.doc.numPages}`;
      previewMeta.textContent = "Rendering plate…";
      ensureInkGrid(curPage);
      try {
        const form = new FormData();
        await appendDoc(form);
        form.append("page", String(curPage));
        form.append("plate", curPlate);
        form.append("max_tac", curMaxTac);
        form.append("dpi", "96");
        const res = await fetch("/api/preflight/preview", {
          method: "POST", headers: { "X-Pdfm-Token": this.token }, body: form,
        });
        if (!res.ok || seq !== previewSeq) return;
        const maxTacHdr = res.headers.get("X-ZPDF-Max-TAC");
        const overPctHdr = res.headers.get("X-ZPDF-Over-TAC-Pct");
        const blob = await res.blob();
        if (seq !== previewSeq) return;
        const url = URL.createObjectURL(blob);
        blobUrls.push(url);
        previewImg.src = url;
        if (curPlate === "tac" && maxTacHdr) {
          previewMeta.textContent = `Peak TAC: ${maxTacHdr}% · Over ${curMaxTac}%: ${overPctHdr || "0"}%`;
        } else {
          previewMeta.textContent = curPlate === "all" ? "Composite preview" : `Plate: ${curPlate.toUpperCase()}`;
        }
      } catch {
        if (seq === previewSeq) previewMeta.textContent = "Preview unavailable";
      }
    };

    const renderReport = (rep) => {
      const s = rep.summary || { errors: 0, warnings: 0 };
      const tacStr = rep.max_tac_pct ? ` · Peak TAC: ${rep.max_tac_pct}%` : "";
      const spotStr = rep.spot_colors?.length ? ` · Spot inks: ${rep.spot_colors.join(", ")}` : "";
      head.textContent = (rep.passed ? "Ready to print" : `${s.errors} print error${s.errors === 1 ? "" : "s"} found`)
        + (s.warnings ? ` · ${s.warnings} warning${s.warnings === 1 ? "" : "s"}` : "")
        + tacStr + spotStr
        + (rep.color_spaces?.length ? ` · Colour spaces: ${rep.color_spaces.join(", ")}` : "");
      list.replaceChildren();
      if (!rep.issues?.length) {
        list.append(el("li", {}, "No print issues detected."));
      } else {
        for (const issue of rep.issues) {
          const badge = el("span", { class: `rd-pf-sev rd-pf-${issue.severity}` }, issue.severity.toUpperCase());
          const li = el("li", {}, badge, " ", issue.message);
          if (issue.page) {
            li.classList.add("rd-pf-jump");
            li.title = "Jump to page " + issue.page;
            li.addEventListener("click", () => {
              curPage = issue.page;
              this.goToPage(issue.page);
              refreshPreview();
            });
          }
          list.append(li);
        }
      }
    };

    prevPageBtn.addEventListener("click", () => {
      if (curPage > 1) { curPage--; refreshPreview(); }
    });
    nextPageBtn.addEventListener("click", () => {
      if (curPage < this.doc.numPages) { curPage++; refreshPreview(); }
    });
    const onControlChange = async () => {
      curProfile = profileSel.value;
      curMaxTac = tacSel.value;
      try {
        data = await runCheck();
        renderReport(data);
        if (curPlate === "tac") refreshPreview();
      } catch (e) {
        this.toast("Preflight update failed: " + (e?.message || e));
      }
    };
    profileSel.addEventListener("change", onControlChange);
    tacSel.addEventListener("change", onControlChange);

    renderReport(data);
    refreshPreview();

    const buttons = [["ok", "Close", true]];
    const codes = new Set((data.issues || []).map((i) => i.code));
    const hasBleed = codes.has("missing_bleed") || !data.page_sizes?.every((p) => p.has_bleed);
    if (codes.has("mixed_page_size")) buttons.unshift(["normalize", "Normalize page sizes", false]);
    if (hasBleed) buttons.unshift(["bleed", "Add 3 mm bleed + crop marks", false]);
    if (codes.has("white_overprint")) buttons.unshift(["white_op", "Fix white overprint", false]);
    const hasAutoFixable = ["white_overprint", "rich_black_text", "hairline_stroke", "high_tac", "rgb_color", "missing_output_intent", "missing_trapped_key"]
      .some((c) => codes.has(c));
    if (hasAutoFixable) buttons.unshift(["fix_all", "Fix all CMYK press issues", false]);

    const layoutWrap = el("div", { class: "rd-pf-grid" },
      el("div", { class: "rd-pf-col-issues" }, controlsBar, head, list),
      previewBox);

    const choice = await this._dialog("Print preflight & CMYK Output Preview", [layoutWrap], buttons);
    for (const u of blobUrls) URL.revokeObjectURL(u);

    if (choice === "normalize" || choice === "bleed" || choice === "white_op" || choice === "fix_all") {
      const fixAll = choice === "fix_all";
      const msgMap = {
        normalize: "Normalized page sizes.",
        bleed: "Added 3 mm bleed and crop marks.",
        white_op: "Cleared overprint on white objects and text.",
        fix_all: `Applied CMYK press fixes (RGB→CMYK, TAC ≤ ${curMaxTac}%, hairlines, rich-black text, overprint, PDF/X OutputIntent).`,
      };
      await this._changeDocument(
        (bytes, t) => this._post("/api/preflight/fix", bytes, t, {
          normalize_size: choice === "normalize" ? "true" : "false",
          add_bleed_mm: choice === "bleed" ? "3" : "0",
          add_crop_marks: choice === "bleed" ? "true" : "false",
          fix_white_overprint: (choice === "white_op" || fixAll) ? "true" : "false",
          fix_rich_black_text: fixAll ? "true" : "false",
          clamp_tac: fixAll ? curMaxTac : "0",
          fix_hairlines: fixAll ? "0.25" : "0",
          convert_rgb_to_cmyk: fixAll ? "true" : "false",
          add_pdfx_intent: fixAll ? "true" : "false",
        }),
        {
          failure: "Could not apply print fix: ",
          after: () => this.toast(msgMap[choice]),
        },
      );
    }
  }
};
