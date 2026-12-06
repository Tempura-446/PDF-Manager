/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Reader AI, translation, Manga Lens, redline, study pack, knowledge bundle,
// and folder-chapter navigation tools mixin.

import { MangaLens } from "./manga-lens.js";
import { el, store } from "./readerkit.js";

export const ReaderTools = (Base) => class extends Base {
  async _translateLanguages() {
    if (this._cachedTranslateLangs) return this._cachedTranslateLangs;
    const fallback = [
      ["en", "English"], ["es", "Español (Spanish)"], ["fr", "Français (French)"],
      ["de", "Deutsch (German)"], ["zh-Hans", "简体中文 (Chinese Simplified)"],
      ["zh-Hant", "繁體中文 (Chinese Traditional)"], ["ja", "日本語 (Japanese)"],
      ["ko", "한국어 (Korean)"], ["ar", "العربية (Arabic)"], ["pt", "Português (Portuguese)"],
      ["ru", "Русский (Russian)"], ["it", "Italiano (Italian)"],
    ];
    try {
      const res = await fetch("/api/operations", {
        headers: this.token ? { "X-Pdfm-Token": this.token } : {},
      });
      if (res.ok) {
        const data = await res.json();
        const ops = Array.isArray(data) ? data : data?.operations;
        const tr = Array.isArray(ops) ? ops.find((o) => o.id === "translate") : null;
        const field = tr?.fields?.find((f) => f.key === "target_lang" || f.name === "target_lang");
        if (Array.isArray(field?.choices) && field.choices.length) {
          this._cachedTranslateLangs = field.choices;
          return this._cachedTranslateLangs;
        }
      }
    } catch (_) {}
    return fallback;
  }

  async translateCurrentPage(opts = null) {
    const tab = this.activeTab;
    if (!tab || !this.doc) return;
    let fromCode = opts?.from ?? store.get("pdfm-tr-from", "auto");
    let toCode = opts?.to ?? store.get("pdfm-tr-to", "es");
    if (!opts?.skipPicker) {
      const langs = await this._translateLanguages();
      const mkSel = (list, def) => {
        const sel = el("select");
        for (const [code, label] of list) {
          const opt = el("option", { value: code }, label);
          if (code === def) opt.selected = true;
          sel.append(opt);
        }
        return sel;
      };
      const fromSel = mkSel([["auto", "Auto-detect"], ...langs], fromCode);
      const toSel = mkSel(langs, toCode);
      const swapBtn = el("button", {
        type: "button",
        class: "btn sm",
        title: "Swap source and target languages",
        style: "align-self:flex-end;margin-bottom:2px;",
      }, "⇄ Swap");
      const syncSwap = () => { swapBtn.disabled = fromSel.value === "auto"; };
      syncSwap();
      fromSel.addEventListener("change", syncSwap);
      swapBtn.addEventListener("click", () => {
        if (fromSel.value === "auto") return;
        const tmp = fromSel.value;
        fromSel.value = toSel.value;
        toSel.value = tmp;
        syncSwap();
      });
      const form = el("div", { class: "rd-translate-pick" },
        el("label", { class: "dlg-field" }, el("span", {}, "From language"), fromSel),
        el("label", { class: "dlg-field" }, el("span", {}, "To language"), toSel),
        swapBtn,
      );
      const go = await this._dialog(`Translate page ${this.currentPage}`, [form], [
        ["cancel", "Cancel", false],
        ["go", "Translate", true],
      ]);
      if (go !== "go") return;
      fromCode = fromSel.value;
      toCode = toSel.value;
      store.set("pdfm-tr-from", fromCode);
      store.set("pdfm-tr-to", toCode);
    }

    const pageNum = this.currentPage;
    const runTranslate = async () => {
      const fd = new FormData();
      // Fast path: reference the already-open file by ID when unmodified instead of re-uploading the whole PDF.
      if (tab.fileId && this.isPristine()) {
        fd.append("id", tab.fileId);
      } else {
        const bytes = await this._currentBytes();
        fd.append("file", new Blob([bytes], { type: "application/pdf" }), tab.name || "document.pdf");
      }
      fd.append("page", String(pageNum));
      fd.append("from", fromCode);
      fd.append("to", toCode);
      if (tab.password) fd.append("password", tab.password);
      const res = await fetch("/api/translate/page", {
        method: "POST",
        headers: this.token ? { "X-Pdfm-Token": this.token } : {},
        body: fd,
      });
      const payload = await res.json();
      if (!res.ok) throw new Error(payload.error || res.statusText);
      return payload;
    };

    this.toast(`Translating page ${pageNum}…`);
    let data;
    try {
      data = await runTranslate();
    } catch (e) {
      const msg = e?.message || String(e);
      if (/language pack|madlad|pack not installed/i.test(msg)) {
        const smallPacks = new Set([
          "ar", "az", "bg", "bn", "ca", "cs", "da", "de", "el", "eo", "es", "et", "eu", "fa", "fi",
          "fr", "ga", "gl", "he", "hi", "hu", "id", "it", "ja", "ko", "lt", "lv", "ms", "nb", "nl",
          "no", "pl", "pt", "ro", "ru", "sk", "sl", "sq", "sr", "sv", "th", "tl", "tr", "uk", "ur",
          "vi", "zh", "zh-Hans", "zh-Hant",
        ]);
        const explicit = [...new Set([fromCode, toCode].filter((c) => c && c !== "en" && c !== "auto"))];
        const useMadlad = !explicit.length || explicit.some((c) => !smallPacks.has(c));
        const needed = useMadlad ? ["madlad-400-3b"] : explicit;
        const packLabel = useMadlad ? "MADLAD-400 (400+ languages)" : `pack (${needed.join(", ")})`;
        const dlChoice = await this._dialog("Offline translation", [el("p", {}, msg)], [
          ["cancel", "Close", false],
          ["download", `Download ${packLabel}`, true],
        ]);
        if (dlChoice !== "download") return;
        this.toast(`Downloading ${packLabel}…`);
        try {
          for (const code of needed) {
            const dlRes = await fetch("/api/i18n/pack/download", {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                ...(this.token ? { "X-Pdfm-Token": this.token } : {}),
              },
              body: JSON.stringify({ code }),
            });
            const dlData = await dlRes.json();
            if (!dlRes.ok) throw new Error(dlData.error || dlRes.statusText);
          }
          this.toast(`Translating page ${pageNum}…`);
          data = await runTranslate();
        } catch (dlErr) {
          await this._dialog("Translation", [el("p", {}, dlErr?.message || String(dlErr))], [["ok", "Close", true]]);
          return;
        }
      } else {
        await this._dialog("Translation", [el("p", {}, msg)], [["ok", "Close", true]]);
        return;
      }
    }

    const translatedText = data.translated || "(No extractable text on this page — run OCR first.)";
    const originalText = data.original || "(No extractable text on this page.)";
    let showingOriginal = false;
    const out = el("textarea", {
      readonly: "readonly",
      dir: "auto",
      rows: "14",
      style: "width:100%;font:inherit;line-height:1.55;padding:10px;box-sizing:border-box;",
    });
    out.value = translatedText;

    const btnTrans = el("button", { type: "button", class: "btn sm seal" }, "Translated");
    const btnOrig = el("button", { type: "button", class: "btn sm" }, "Original");
    const setView = (orig) => {
      showingOriginal = orig;
      out.value = orig ? originalText : translatedText;
      btnTrans.classList.toggle("seal", !orig);
      btnOrig.classList.toggle("seal", orig);
    };
    btnTrans.addEventListener("click", () => setView(false));
    btnOrig.addEventListener("click", () => setView(true));
    const bar = el("div", { style: "display:flex;gap:6px;margin-bottom:8px;align-items:center;" }, btnTrans, btnOrig);

    const hasNext = pageNum < (this.doc?.numPages || 1);
    const buttons = [
      ["copy", "Copy text", false],
      ...(hasNext ? [["next", "Next page →", false]] : []),
      ["ok", "Close", true],
    ];
    const choice = await this._dialog(
      `Page ${data.page} (${data.src_lang} → ${data.dst_lang})`,
      [bar, out],
      buttons,
    );
    if (choice === "copy" && navigator.clipboard?.writeText) {
      try { await navigator.clipboard.writeText(out.value); this.toast(showingOriginal ? "Copied original text." : "Copied translation."); } catch (_) {}
    } else if (choice === "next" && hasNext) {
      this.goToPage(pageNum + 1);
      await this.translateCurrentPage({ from: fromCode, to: toCode, skipPicker: true });
    }
  }

  async openMangaLens(opts = {}) {
    if (!this.doc) return;
    if (!this.mangaLens) this.mangaLens = new MangaLens(this);
    if (this.mangaLens.active && opts.toggle) {
      this.mangaLens.close();
      return;
    }
    await this.mangaLens.open(opts);
  }

  async openVlmPageTool() {
    if (!this.doc) return;
    const pageNum = this.currentPage || 1;
    const totalPages = this.pdfViewer?.pagesCount || this.doc.numPages || 1;
    const tab = this.activeTab;

    const modelSel = el("select", { class: "rd-input" },
      el("option", { value: "translategemma:4b" }, "TranslateGemma 4B (Fast visual translate)"),
      el("option", { value: "qwen2.5vl:7b" }, "Qwen2.5-VL 7B (High-accuracy OCR & layout)"),
      el("option", { value: "translategemma:12b" }, "TranslateGemma 12B (High-quality translate)"),
      el("option", { value: "llama3.2-vision:11b" }, "Llama 3.2 Vision 11B"),
    );
    const savedModel = store.get("pdfm-vlm-model", "translategemma:4b");
    if ([...modelSel.options].some((o) => o.value === savedModel)) modelSel.value = savedModel;

    const modeSel = el("select", { class: "rd-input" },
      el("option", { value: "translate" }, "Translate page image"),
      el("option", { value: "ocr" }, "OCR / Extract Markdown text"),
    );
    modeSel.value = store.get("pdfm-vlm-mode", "translate");

    const langSel = el("select", { class: "rd-input" },
      ...["English", "Japanese", "Chinese", "Korean", "Spanish", "French", "German", "Italian", "Portuguese", "Russian", "Arabic", "Vietnamese", "Thai"].map(
        (lang) => el("option", { value: lang }, lang)
      ),
    );
    langSel.value = store.get("pdfm-vlm-lang", "English");
    const syncLangVis = () => { langSel.disabled = modeSel.value !== "translate"; };
    modeSel.addEventListener("change", syncLangVis);
    syncLangVis();

    const promptInput = el("input", {
      type: "text",
      class: "rd-input",
      placeholder: "Optional custom prompt (e.g. extract table as CSV)…",
    });

    const pick = await this._dialog(
      `Vision-LLM — Page ${pageNum} of ${totalPages}`,
      [
        el("p", { style: "margin:0 0 8px;opacity:.85" },
          "Send the rendered page image directly to your local Ollama / OpenAI-compatible Vision-LLM for OCR or direct image translation."),
        el("label", { class: "rd-field" }, "Vision model", modelSel),
        el("label", { class: "rd-field" }, "Action", modeSel),
        el("label", { class: "rd-field" }, "Target language", langSel),
        el("label", { class: "rd-field" }, "Custom prompt (optional)", promptInput),
      ],
      [["cancel", "Cancel"], ["run", "Run Vision-LLM", true]],
    );
    if (pick !== "run") return;

    const model = modelSel.value;
    const mode = modeSel.value;
    const targetLang = mode === "translate" ? langSel.value : "";
    const customPrompt = promptInput.value.trim();
    store.set("pdfm-vlm-model", model);
    store.set("pdfm-vlm-mode", mode);
    store.set("pdfm-vlm-lang", langSel.value);

    this.toast(`Running ${model} on page ${pageNum}…`, 4000);
    this._busy(true);
    let data = null;
    try {
      const form = new FormData();
      if (tab?.fileId && this.isPristine()) {
        form.append("id", tab.fileId);
      } else {
        const bytes = await this._currentBytes();
        form.append("file", new Blob([bytes], { type: "application/pdf" }), tab?.name || "file.pdf");
      }
      form.append("page", String(pageNum));
      form.append("model", model);
      if (targetLang) form.append("translate_to", targetLang);
      if (customPrompt) form.append("prompt", customPrompt);
      if (tab?.password) form.append("password", tab.password);

      const res = await fetch("/api/ai/vlm-ocr", {
        method: "POST",
        headers: this.token ? { "X-Pdfm-Token": this.token } : {},
        body: form,
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json.error || `HTTP ${res.status}`);
      data = json;
    } catch (err) {
      this._busy(false);
      this.toast(`Vision-LLM failed: ${err?.message || err}`, 6000);
      return;
    }
    this._busy(false);

    const out = el("textarea", {
      class: "rd-input",
      rows: 14,
      readOnly: true,
      style: "width:100%;font-family:inherit;line-height:1.5;resize:vertical;",
    });
    out.value = String(data?.text || "(empty response)");
    const choice = await this._dialog(
      `Vision-LLM Result — Page ${pageNum} (${data?.model || model})`,
      [out],
      [["close", "Close"], ["copy", "Copy text", true]],
    );
    if (choice === "copy" && navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(out.value);
        this.toast("Copied Vision-LLM output.");
      } catch (_) {}
    }
  }

  async redlineWithFile() {
    if (!this.doc) return;
    const file = await this._pickPdf();
    if (!file) return;
    this._busy(true);
    try {
      const tab = this.activeTab;
      const form = new FormData();
      if (tab?.fileId && this.isPristine()) {
        form.append("id", tab.fileId);
      } else {
        const bytes = await this._currentBytes();
        form.append("old", new Blob([bytes], { type: "application/pdf" }), tab?.name || "original.pdf");
      }
      if (tab?.password) form.append("password", tab.password);
      form.append("new", file, file.name || "revised.pdf");
      const res = await fetch("/api/redline", {
        method: "POST",
        headers: this.token ? { "X-Pdfm-Token": this.token } : {},
        body: form,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const fname = decodeURIComponent(res.headers.get("X-Pdfm-Filename") || "redline.pdf");
      const note = decodeURIComponent(res.headers.get("X-Pdfm-Note") || "Smart Redline PDF ready.");
      const redlineFile = new File([blob], fname, { type: "application/pdf" });
      await this.openFile(redlineFile);
      this.toast(note, 7000);
    } catch (err) {
      this.toast(`Smart Redline failed: ${err?.message || err}`, 7000);
    } finally {
      this._busy(false);
    }
  }

  async exportStudyPack() {
    if (!this.doc) return;
    const fmtSel = el("select", { class: "rd-input" },
      el("option", { value: "tsv" }, "Anki Flashcards (.tsv)"),
      el("option", { value: "csv" }, "Flashcards CSV (.csv)"),
      el("option", { value: "md" }, "Study Guide Markdown (.md)"),
      el("option", { value: "pdf" }, "Study Guide PDF (.pdf — opens in tab)"),
    );
    const pagesInput = el("input", { type: "text", class: "rd-input", placeholder: "All (up to 40 pages), or e.g. 1-10" });
    const aiCb = el("input", { type: "checkbox" });
    const choice = await this._dialog("Export Study Flashcards / Guide", [
      el("p", {}, "Turn your highlights, notes, definitions, and key facts into Anki flashcards or a clean Study Guide — 100% offline."),
      el("label", { class: "rd-field" }, "Format", fmtSel),
      el("label", { class: "rd-field" }, "Pages (optional)", pagesInput),
      el("label", { class: "rd-check" }, aiCb, "Enhance Q&A with configured local LLM (optional)"),
    ], [["cancel", "Cancel"], ["ok", "Export", true]]);
    if (choice !== "ok") return;
    const fmt = fmtSel.value || "tsv";
    this._busy(true);
    try {
      const tab = this.activeTab;
      let res;
      if (tab?.fileId && this.isPristine()) {
        res = await fetch("/api/study/export", {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
          body: JSON.stringify({
            id: tab.fileId,
            password: tab.password || "",
            format: fmt,
            pages: pagesInput.value.trim(),
            use_ai: !!aiCb.checked,
          }),
        });
      } else {
        const form = new FormData();
        const bytes = await this._currentBytes();
        form.append("file", new Blob([bytes], { type: "application/pdf" }), tab?.name || "document.pdf");
        form.append("format", fmt);
        if (pagesInput.value.trim()) form.append("pages", pagesInput.value.trim());
        if (tab?.password) form.append("password", tab.password);
        if (aiCb.checked) form.append("use_ai", "true");
        res = await fetch("/api/study/export", {
          method: "POST",
          headers: this.token ? { "X-Pdfm-Token": this.token } : {},
          body: form,
        });
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const fname = decodeURIComponent(res.headers.get("X-Pdfm-Filename") || `study.${fmt}`);
      const note = decodeURIComponent(res.headers.get("X-Pdfm-Note") || "Study pack ready.");
      if (fmt === "pdf") {
        await this.openFile(new File([blob], fname, { type: "application/pdf" }));
      } else {
        const url = URL.createObjectURL(blob);
        const a = el("a", { href: url, download: fname });
        document.body.append(a);
        a.click();
        a.remove();
        setTimeout(() => { try { URL.revokeObjectURL(url); } catch (_) {} }, 15000);
      }
      this.toast(note, 7000);
    } catch (err) {
      this.toast(`Study export failed: ${err?.message || err}`, 7000);
    } finally {
      this._busy(false);
    }
  }

  async exportKnowledgeBundle() {
    if (!this.doc) return;
    const styleSel = el("select", { class: "rd-input" },
      el("option", { value: "obsidian" }, "Obsidian (YAML frontmatter + > [!quote] callouts)"),
      el("option", { value: "notion" }, "Notion (YAML frontmatter + headings & blockquotes)"),
    );
    const pagesInput = el("input", { type: "text", class: "rd-input", placeholder: "All pages, or e.g. 1-15" });
    const imgCb = el("input", { type: "checkbox", checked: true });
    const notesCb = el("input", { type: "checkbox", checked: true });
    const choice = await this._dialog("Export Markdown + Figures + Notes", [
      el("p", {}, "Download a portable .zip bundle ready to drop into an Obsidian vault or import into Notion."),
      el("label", { class: "rd-field" }, "Note style", styleSel),
      el("label", { class: "rd-field" }, "Pages (optional)", pagesInput),
      el("label", { class: "rd-check" }, imgCb, "Extract figures into assets folder"),
      el("label", { class: "rd-check" }, notesCb, "Append PDF highlights & sticky notes"),
    ], [["cancel", "Cancel"], ["ok", "Export .zip", true]]);
    if (choice !== "ok") return;
    this._busy(true);
    try {
      const tab = this.activeTab;
      let res;
      if (tab?.fileId && this.isPristine()) {
        res = await fetch("/api/export/kb-bundle", {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
          body: JSON.stringify({
            id: tab.fileId,
            password: tab.password || "",
            style: styleSel.value || "obsidian",
            pages: pagesInput.value.trim(),
            include_images: !!imgCb.checked,
            include_notes: !!notesCb.checked,
          }),
        });
      } else {
        const form = new FormData();
        const bytes = await this._currentBytes();
        form.append("file", new Blob([bytes], { type: "application/pdf" }), tab?.name || "document.pdf");
        form.append("style", styleSel.value || "obsidian");
        if (pagesInput.value.trim()) form.append("pages", pagesInput.value.trim());
        if (tab?.password) form.append("password", tab.password);
        form.append("include_images", imgCb.checked ? "true" : "false");
        form.append("include_notes", notesCb.checked ? "true" : "false");
        res = await fetch("/api/export/kb-bundle", {
          method: "POST",
          headers: this.token ? { "X-Pdfm-Token": this.token } : {},
          body: form,
        });
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const fname = decodeURIComponent(res.headers.get("X-Pdfm-Filename") || "knowledge_bundle.zip");
      const note = decodeURIComponent(res.headers.get("X-Pdfm-Note") || "Knowledge bundle ready.");
      const url = URL.createObjectURL(blob);
      const a = el("a", { href: url, download: fname });
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => { try { URL.revokeObjectURL(url); } catch (_) {} }, 15000);
      this.toast(note, 7000);
    } catch (err) {
      this.toast(`Knowledge bundle export failed: ${err?.message || err}`, 7000);
    } finally {
      this._busy(false);
    }
  }

  async openNeighborChapter(delta = 1) {
    const fileId = this.activeTab?.fileId;
    if (!fileId) {
      this.toast("Chapter navigation works for files opened from a folder on disk.");
      return;
    }
    const want = delta < 0 ? "prev" : "next";
    try {
      const res = await fetch("/api/library/neighbors", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(this.token ? { "X-Pdfm-Token": this.token } : {}),
        },
        body: JSON.stringify({ id: fileId, open: want }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || res.statusText);
      if (!data.opened?.id) {
        this.toast(delta < 0 ? "Already at the first file in this folder." : "Already at the last file in this folder.");
        return;
      }
      await this.openById(data.opened.id);
      this.toast(`${data.opened.name} (${delta < 0 ? Math.max(1, data.index - 1) : Math.min(data.total, data.index + 1)} of ${data.total})`);
    } catch (err) {
      this.toast(err?.message || String(err));
    }
  }
};
