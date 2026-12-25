/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// The reader's document mutations, undo/redo, saving, redaction-save,
// annotation change tracking and printing. A part of Reader (see ReaderSave).

import * as files from "./files.js";
import { el, pdfjs, store, svg } from "./readerkit.js";
import { saveAction } from "./tabstate.js";
import { bounded, WHOLE_MS } from "./reader-render.js";

/** Reader's saving, editing history and printing, as a class it extends. */
export const ReaderSave = (Base) => class extends Base {
  /** The view (page, zoom, scroll), to come back to after reloading. */
  _view() {
    return { page: this.pdfViewer.currentPageNumber, scale: this.pdfViewer.currentScaleValue,
      top: this.container.scrollTop, left: this.container.scrollLeft };
  }

  _post(url, bytes, tab, fields = {}, files = []) {
    const body = new FormData();
    body.append("file", new Blob([bytes], { type: "application/pdf" }), "file.pdf");
    body.append("password", tab.password || "");
    for (const [k, v] of Object.entries(fields)) body.append(k, v);
    for (const f of files) body.append("insert", f, f.name || "insert.pdf");
    return fetch(url, { method: "POST", body, headers: { "X-Pdfm-Token": this.token } });
  }

  /** Replace the open document with what ``make(bytes, tab)`` gets back from
   *  the server, keeping the old bytes for Undo. In the queue: a save or a tab
   *  switch asked for meanwhile waits for it. */
  _changeDocument(make, { failure = "Could not change the document: ", goto = null, after = null, signing = false, kind = "page", edited = null } = {}) {
    return this._rewrite(async () => {
      const tab = this.activeTab;
      if (!tab || !this.doc) return;
      // Changes are made by rewriting the file, which a signature can't survive.
      if (!signing && tab.signatures?.length && !tab.signedWarned) {
        if (await this.ask("This document is signed", "Changing it makes its signatures show as broken: they no longer cover what the document says.",
          [["cancel", "Cancel"], ["change", "Change it anyway", true]]) !== "change") return;
        tab.signedWarned = true;
      }
      this._busy(true);
      try {
        const bytes = await this._currentBytes();
        const res = await make(bytes, tab);
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || res.statusText);
        const changed = new Uint8Array(await res.arrayBuffer());
        if (!this.tabs.includes(tab)) return;
        if (kind === "redact") tab.redactionsApplied(bytes, changed);
        else if (kind === "text") tab.textEdited(bytes, changed);
        else tab.pageEdited(bytes, changed);
        edited?.(res, tab);   // (before it is shown again: what the answer says about the new document)
        if (tab === this.activeTab) { tab.aim(goto ? goto(this._view()) : this._view()); await this._reloadEditing(tab); }
        after?.(res);
      } catch (e) {
        this.toast(failure + (e.message || e));
      } finally {
        this._busy(false);
      }
    });
  }

  /** What's being typed on the page (a line of text, a note) goes in: its
   *  change joins the chain at once, before what's asked for next. */
  _typedIn() {
    this.textEditor?.finish(true);
    this.noteCommit?.();
  }

  _applyTextEdit(edit) {
    return this._changeDocument((bytes, tab) => this._post("/api/text/edit", bytes, tab, { edits: JSON.stringify([edit]) }), {
      failure: "Could not change the text: ",
      kind: "text",
      after: (res) => {
        // Say when the words couldn't get the document's own font.
        let used = [];
        try { used = JSON.parse(res.headers.get("X-Pdfm-Fonts") || "[]"); } catch (e) {}
        const other = used.find((u) => u.kind !== "same" && !u.asked);
        const notes = this._fontNotes(used);
        if (other) {
          notes.push(other.kind === "installed"
            ? `This PDF's copy of the font lacks some of those letters, so ${other.font} from this computer was used.`
            : `This PDF's copy of the font lacks some of those letters, so a similar font (${other.font}) was used.`);
        }
        if (used.some((u) => u.wider)) notes.push("The line is now longer than its column: to wrap it again, rewrite the whole paragraph (Shift+click it).");
        if (used.some((u) => u.taller)) notes.push("The paragraph now takes more lines than before, so it may run into what's below it. Undo with Ctrl+Z.");
        if (used.some((u) => u.wrapped_picture)) notes.push("Some lines were shortened to wrap around a picture.");
        if (used.some((u) => u.next_page)) notes.push("Overflow lines continued onto the next page.");
        if (used.some((u) => u.added_page)) notes.push("Added a new page for the overflow lines.");
        if (used.some((u) => u.overflow) && !edit.fit) {
          notes.push("The text no longer fits on the page, so the text below it wasn't moved.");
          const actions = [["Shrink to fit", () => this._shrinkToFit(edit)]];
          if (used.some((u) => u.can_next_page)) {
            actions.unshift(["Continue on the next page", () => this._fitOverflow(edit, "next_page")]);
          } else if (used.some((u) => u.add_page)) {
            actions.unshift(["Add a page", () => this._fitOverflow(edit, "add_page")]);
          }
          return this.toast(notes.join(" "), 12000, actions);
        }
        if (used.some((u) => u.overflow)) notes.push("Even a little smaller, the text doesn't fit on the page, so the text below it wasn't moved.");
        let summary = null, visual = [];
        try { summary = JSON.parse(res.headers.get("X-Pdfm-Summary") || "null"); } catch (e) {}
        try { visual = JSON.parse(res.headers.get("X-Pdfm-Visual") || "[]"); } catch (e) {}
        if (summary && summary.covered > 0) {
          notes.push("Note: underlying text could not be permanently removed and was visually covered instead.");
        }
        if (Array.isArray(visual) && visual.some((v) => v && v.ok === false)) {
          notes.push("Visual check flagged possible text clipping or overlap — inspect the page or undo with Ctrl+Z.");
        }
        if (notes.length) this.toast(notes.join(" "), 8000);
      },
    });
  }

  _undoTextEdit() {
    return this._rewrite(async () => {
      const tab = this.activeTab;
      if (!tab?.undoDepth) return;
      // Undoing goes back to the bytes before the change; anything added
      // since (drawings, form entries) would go with it.
      if ((this._changed() || tab.bytes !== tab.afterEdit)
          && await this.ask("Undo the change?", "Undoing it also takes away the annotations and form entries made since it.",
            [["cancel", "Cancel"], ["undo", "Undo the change", true]]) !== "undo") return;
      tab.editUndone(this._view());
      await this._reloadEditing(tab);
      this.toast("Change undone", 1500);
    });
  }

  /** Redo of the last page or text change Undo took back (a note, too). */
  _redoTextEdit() {
    return this._rewrite(async () => {
      const tab = this.activeTab;
      if (!tab?.redoDepth) return;
      if (this._changed()
          && await this.ask("Redo the change?", "Redoing it takes away the annotations and form entries made since it was undone.",
            [["cancel", "Cancel"], ["redo", "Redo the change", true]]) !== "redo") return;
      tab.editRedone(this._view());
      await this._reloadEditing(tab);
      this.toast("Change redone", 1500);
    });
  }

  /** Which Undo (``redo``: Redo) applies now, the same for the buttons and
   *  the keys: "annot" (pdf.js's history of annotations), "page" (the
   *  reader's own page and text changes, notes and shapes included) or null.
   *  In Edit text and the reader's own markup tools its changes come first,
   *  else pdf.js's. */
  _undoKind(redo = false) {
    const page = !!(redo ? this.activeTab?.redoDepth : this.activeTab?.undoDepth);
    const annot = !!this.uiManager && !!(redo ? this.annotRedo : this.annotUndo);
    if (this.textEditMode || this.markupMode || this.formMode) return page ? "page" : annot ? "annot" : null;
    return annot ? "annot" : page ? "page" : null;
  }

  /** Undo (``redo``: Redo) whichever applies; false if there was nothing. */
  _undo(redo = false) {
    const kind = this._undoKind(redo);
    if (kind === "annot") { if (redo) this.uiManager.redo(); else this.uiManager.undo(); }
    else if (kind === "page") { if (redo) this._redoTextEdit(); else this._undoTextEdit(); }
    return !!kind;
  }

  /** Ctrl+Z (``redo``: Ctrl+Y) pressed while a change is still being written
   *  or shown: done once it's there, as what it takes back may be that change. */
  _undoSoon(redo = false) {
    const tab = this.activeTab;
    this.chain.then(() => { if (tab === this.activeTab) this._undo(redo); });
  }

  /** The annotate bar's Undo and Redo: on while there's something for them. */
  _undoButtons() {
    if (!this.undoBtn) return;
    this.undoBtn.disabled = !this._undoKind();
    this.redoBtn.disabled = !this._undoKind(true);
    this._formUndoButtons();
  }

  /** Show the tab's changed bytes, staying in the Edit text tool if it was on. */
  async _reloadEditing(tab) {
    const editing = this.textEditMode ? "EDITTEXT" : this.markupMode, picked = this.pickedImage;
    const wasForm = this.formMode, formTool = this.formTool;
    const wasCheckOcr = this.checkOcrMode;
    const nextOcr = this._ocrNextAfterReload;
    this._ocrNextAfterReload = null;
    const wasSidebar = wasForm && !this.sidebar.hidden;
    const wasFields = wasForm && this.fieldsTab?.getAttribute("aria-selected") === "true";
    await this._load(tab);
    this._refresh();
    if (tab !== this.activeTab) return;
    if (wasCheckOcr) {
      await this.openCheckOcr(null, { autoOpen: false });
      if (this.checkOcrMode) {
        const list = this._allCheckOcrWords();
        const found = nextOcr && list.find((it) => it.page === nextOcr.page && it.word.id === nextOcr.id);
        const target = found || list[0] || null;
        if (target) this._focusCheckOcrWord(target.page, target.word);
      }
    } else if (wasForm) {
      this.openFormMode(formTool);
      if (wasSidebar) this._setSidebar(true);
      if (wasFields) this._showTab("fields");
    } else if (editing) {
      this.openAnnotate();
      this._setEditMode(editing);
      if (editing === "IMAGES" && picked) this.pickedImage = picked;  // the picture just moved stays picked
    }
    this._undoButtons();
  }
  _reloadFormState() { return this.activeTab ? this._reloadEditing(this.activeTab) : Promise.resolve(); }

  // ---- saving, printing, editing ------------------------------------------------
  /** Filled-in form fields or annotations that aren't in the file yet. */
  _changed() { return !!(this.doc && this.doc.annotationStorage.size > 0 && this._annotPrint()); }
  _edited() { return this._changed() || !!this.activeTab?.edited; }

  async _currentBytes() {
    this._finishEditing();
    if (!this._changed()) return await this._fullBytes();
    return await this._savedDocument(this.activeTab);
  }

  /** The shown document's bytes; a file read in pieces is read in full now
   *  (and rejects, saying why, when that can't be done). */
  async _fullBytes() {
    if (!this.bytes && this.doc) {
      const tab = this.activeTab;
      if (tab?.url) await this._readAll(tab);
      else if (tab && !tab.bytes) tab.readInFull(await bounded(this.doc.getData(), WHOLE_MS, "reading the document took too long"));
      if (tab === this.activeTab) this.bytes = tab.bytes;
    }
    return this.bytes;
  }

  _copyName() {
    const stem = this.name.replace(/\.pdf$/i, "");
    return this._edited() ? `${stem} (edited).pdf` : `${stem}.pdf`;
  }

  /** Save the changes into the file itself when it was opened from this
   *  computer (Ctrl+S); otherwise as a copy. */
  async save({ replace = false } = {}) {
    this._typedIn();  // a line or a note still being typed goes in first
    this._markFlush();   // (a markup's arrow presses not written yet go in first)
    await this.chain;  // a text change still on its way is included
    this._finishEditing();  // a stroke or note still being made counts (Ctrl+S straight after drawing)
    const tab = this.activeTab;
    if (!this.doc || !tab) return;
    // What Save does follows from the tab's state (see saveAction): a tab with
    // blacked-out parts saves a redacted copy, not over the original (and
    // not again when one is saved and nothing changed since).
    const action = saveAction(tab, { changed: this._changed(), replace });
    if (action === "already redacted") { this.toast("Already saved as a redacted copy", 2000); return; }
    if (action === "redacted copy") { await this.saveRedacted(); return; }
    if (action === "as") { await this.saveCopy(); return; }
    if (action === "nothing") { this.toast("No changes to save", 1500); return; }
    const version = tab.version;
    let bytes;
    try { bytes = await this._currentBytes(); } catch (e) { this.toast("Could not save: " + (e.message || e), 9000, ["Save as…", () => this.saveCopy()]); return; }
    const put = (force) => fetch("/api/save/" + encodeURIComponent(tab.fileId), { method: "POST", body: bytes,
      headers: { "X-Pdfm-Token": this.token, "Content-Type": "application/pdf", "X-Pdfm-Stamp": tab.stamp || "",
        ...(force ? { "X-Pdfm-Force": "1" } : {}) } });
    try {
      let res = await put(false);
      if (res.status === 409) {
        // Cancel does nothing; the copy is a choice of its own.
        const choice = await this.ask(`“${tab.name}” was changed by another program`,
          "It changed since you opened it. Replace it with your version, or keep both by saving yours as a copy.",
          [["cancel", "Cancel"], ["copy", "Save as a copy"], ["replace", "Replace file", true]]);
        if (choice === "copy") { await this.saveCopy(); return; }
        if (choice !== "replace") return;
        res = await put(true);
      }
      const answer = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(answer.error || res.statusText);
      // The file now holds these bytes (and a file read in pieces is in memory now).
      this._saved(tab, "in place", { version, bytes, stamp: answer.stamp, keep: tab === this.activeTab && !this.bytes });
      // What the file held is kept for a while (not for big files): Undo puts it back.
      if (answer.undo) this.toast(`Saved over ${tab.name}`, 10000, ["Undo", () => this._unsave(tab, answer.undo)]);
      else this.toast(`Saved over ${tab.name}`, 4000);
    } catch (e) {
      this.toast("Could not save: " + (e.message || e), 9000, ["Save as…", () => this.saveCopy()]);
    }
  }

  /** Undo a save over the file: it gets back what it held; the tab keeps
   *  the changes, unsaved again. */
  async _unsave(tab, undo) {
    this.toastHold?.(); this.toastHold = null;
    this.toastEl?.remove();
    try {
      const res = await fetch("/api/unsave", { method: "POST", body: JSON.stringify({ undo }),
        headers: { "X-Pdfm-Token": this.token, "Content-Type": "application/json" } });
      const answer = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(answer.error || res.statusText);
      if (this.tabs.includes(tab)) tab.saveUndone(answer.stamp);
      this.toast(`Undone: ${tab.name} is as it was before. Your changes are still here, not saved.`, 6000);
    } catch (e) {
      this.toast("Could not undo the save: " + (e.message || e), 9000);
    }
  }

  /** A question in the app's own dialog (never the browser's confirm()).
   *  ``buttons``: [value, label, main?]; resolves with the value of the one
   *  pressed. Escape and Cancel give "cancel", and focus goes back to where it was. */
  ask(title, text, buttons) {
    return this._dialog(title, [text].flat().filter(Boolean).map((t) => el("p", {}, t)), buttons);
  }

  /** Show a file the app has open or saved in its folder (the server checks). */
  async reveal(path) {
    try {
      const res = await fetch("/api/reveal", { method: "POST", body: JSON.stringify({ path }),
        headers: { "X-Pdfm-Token": this.token, "Content-Type": "application/json" } });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || res.statusText);
    } catch (e) { this.toast("Could not show it in its folder: " + (e.message || e), 6000); }
  }

  /** Save an open tab (e.g. a tool's result) as a file, the dialog starting
   *  in the folder of the opened file ``near`` (its id). Resolves with the
   *  path when it's known (the desktop window), true when saved elsewhere, null if not saved. */
  /** Ctrl+S, or Shift for Save as. A tab with blacked-out parts saves a
   *  redacted copy (see saveRedacted), never over its original unasked. */
  _saveKey(e) {
    if (e.shiftKey) this.saveCopy();
    else this.save();
  }

  /** "<name> (redacted).pdf" for a tab with blacked-out parts. */
  _redactedName(tab = this.activeTab) {
    return (tab?.name || "document.pdf").replace(/(?: \(redacted\))?(\.pdf)?$/i, "") + " (redacted).pdf";
  }

  /** Save what's shown, blacked-out parts and all, as a copy beside the
   *  original: "<name> (redacted).pdf", the Save dialog starting in the
   *  original's folder (a download in a plain browser). */
  async saveRedacted() {
    this._typedIn();
    this._markFlush();   // (a markup's arrow presses not written yet go in first)
    await this.chain;
    this._finishEditing();
    if (!this.doc) return;
    const tab = this.activeTab, version = tab.version;
    let bytes;
    try { bytes = await this._currentBytes(); } catch (e) { this.toast("Could not save the redacted copy: " + (e.message || e), 9000); return; }
    await this._saveBytes(bytes, this._redactedName(tab), () => this._saved(tab, "redacted", { version }), tab?.fileId);
  }

  /** Write the redacted version over the original file, once asked. */
  async replaceWithRedacted() {
    const tab = this.activeTab;
    if (!tab?.fileId) { await this.saveRedacted(); return; }
    const answer = await this.ask(`Replace ${tab.name} with the redacted version?`, "The original text can’t be recovered from it.",
      [["cancel", "Cancel"], ["replace", "Replace original", true]]);
    if (answer !== "replace" || this.activeTab !== tab) return;
    await this.save({ replace: true });
  }

  async saveTab(tab, near = null) {
    this._markFlush();   // (a markup's arrow presses not written yet go in first)
    await this.chain;
    if (!tab || !this.tabs.includes(tab)) return null;
    const version = tab.version;
    let bytes;
    try { bytes = tab === this.activeTab ? await this._currentBytes() : tab.bytes || tab.original; }
    catch (e) { this.toast("Could not save: " + (e.message || e), 9000); return null; }
    if (!bytes) return null;
    let done = null;
    const name = /\.pdf$/i.test(tab.name) ? tab.name : tab.name + ".pdf";
    await this._saveBytes(bytes, name, (where) => { done = where || true; this._saved(tab, "as", { version, made: true }); }, near);
    return done;
  }

  /** Save as a new file, starting in the document's own folder (Ctrl+Shift+S). */
  async saveCopy() {
    this._markFlush();   // (a markup's arrow presses not written yet go in first)
    await this.chain;  // a text change still on its way is included
    this._finishEditing();
    if (!this.doc) return;
    const tab = this.activeTab, version = tab.version;
    let bytes;
    try { bytes = await this._currentBytes(); } catch (e) { this.toast("Could not save a copy: " + (e.message || e), 9000); return; }
    await this._saveBytes(bytes, this._copyName(), () => this._saved(tab, "as", { version }), tab?.fileId);
  }

  /** Save ``bytes`` as a file the person picks (or download it); the
   *  dialog starts next to the opened file ``near`` (its id). */
  async _saveBytes(bytes, name, saved = () => {}, near = null) {
    const api = this.api();
    if (this.isDesktop() && api && api.save_result) {
      const body = new FormData();
      body.append("file", new Blob([bytes], { type: "application/pdf" }), name);
      try {
        const res = await fetch("/api/keep", { method: "POST", body, headers: { "X-Pdfm-Token": this.token } });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok || !payload.id) throw new Error(payload.error || res.statusText || "save failed");
        const path = await api.save_result(payload.id, name, near);
        if (path) { saved(path); this.toast("Saved to " + path, 5000, ["Show in folder", () => this.reveal(path)]); }
      } catch (e) { this.toast("Could not save: " + (e.message || e)); }
      return;
    }
    const blob = new Blob([bytes], { type: "application/pdf" });
    if (files.canSave) {
      try {
        const where = await files.saveAs(blob, name);
        if (where) { saved(); this.toast("Saved as " + where); }
        return;
      } catch (e) {
        if (e.name !== "SecurityError") { this.toast("Could not save: " + (e.message || e)); return; }
        // not called from a click (e.g. Ctrl+S in some browsers): download instead
      }
    }
    const url = URL.createObjectURL(blob);
    const a = el("a", { href: url, download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    saved();
  }


  /** Commit the annotation being drawn or typed. */
  _finishEditing() {
    try { this.uiManager?.endCurrentEditing?.(); } catch (e) { /* nothing being edited */ }
  }

  /** ``tab``'s changes up to ``version`` are in a file now (see TabState.saved;
   *  ``how``: "in place", "as" or "redacted"). pdf.js's undo history outlives
   *  the save: Save goes quiet until the next change, and Undo back to here
   *  is unchanged again. */
  _saved(tab, how, details) {
    if (!tab || !this.tabs.includes(tab)) return;
    const here = tab === this.activeTab && this.doc;
    const current = tab.saved(how, { ...details, doc: here ? this.doc : null, print: here ? this._annotPrint() : "" });
    try { if (current && here) this.doc.annotationStorage.resetModified(); } catch (e) { /* (so the next change is noticed) */ }
  }

  /** What the annotations and form entries not in the file yet are, as
   *  text: the same text, the same changes. (Each editor as it would be
   *  saved, without its picture's pixels.) */
  _annotPrint(doc = this.doc) {
    const parts = [];
    for (const [key, value] of doc?.annotationStorage || []) {
      let said = value;
      if (typeof value?.serialize === "function") { try { said = value.serialize(false); } catch (e) { said = "?"; } }
      if (said) parts.push(key + ":" + JSON.stringify(said));
    }
    return parts.join("\n");
  }

  /** pdf.js's storage says it was changed. Turning on one of pdf.js's tools
   *  makes it take the page's own text boxes, drawings and highlights into
   *  its storage, as they are, to be able to edit them: that alone is not a
   *  change (nothing of it would be saved), so the document stays as opened
   *  or saved, and the next real change is still noticed. */
  _storageChanged(tab, doc) {
    const clean = tab.clean;
    if (clean && clean.doc === doc && this._annotPrint(doc) === clean.print) {
      try { doc.annotationStorage.resetModified(); } catch (e) { /* (so the next change is noticed) */ }
      return;
    }
    tab.annotationChanged();
  }

  /** pdf.js's Undo and Redo don't say when the document is back as it was
   *  opened or last saved. It is when the shown document is the one it was
   *  then (no page or text change since: those load the document again)
   *  and its annotations and entries are the same: then it isn't changed
   *  (no dot, Save quiet). Anything else than that state is a change
   *  (see TabState.annotationsAre). */
  _compareAnnotations(tab = this.activeTab) {
    if (!tab || tab !== this.activeTab || !this.doc || tab.clean?.doc !== this.doc) return;
    if (tab.annotationsAre(this.doc, this._annotPrint()) === "saved") {
      try { this.doc.annotationStorage.resetModified(); } catch (e) { /* (so the next change is noticed) */ }
    }
  }

  /** Parse a 1-indexed page range string like "1-3, 5" into sorted unique 1-based page numbers. */
  _parsePrintPages(spec, total) {
    const picked = new Set();
    const parts = String(spec || "").split(/[,;\s]+/).map((s) => s.trim()).filter(Boolean);
    for (const part of parts) {
      const m = part.match(/^(\d+)\s*-\s*(\d+)$/);
      if (m) {
        const a = Math.max(1, Math.min(total, parseInt(m[1], 10)));
        const b = Math.max(1, Math.min(total, parseInt(m[2], 10)));
        const lo = Math.min(a, b), hi = Math.max(a, b);
        for (let p = lo; p <= hi; p++) picked.add(p);
      } else if (/^\d+$/.test(part)) {
        const p = parseInt(part, 10);
        if (p >= 1 && p <= total) picked.add(p);
      } else {
        return null;
      }
    }
    return picked.size ? [...picked].sort((a, b) => a - b) : null;
  }

  _normalizePrintDpi(raw, fallback = 300) {
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 72) return fallback;
    return Math.round(Math.min(1200, Math.max(72, n)));
  }

  _computePrintScale(baseWidthPt, baseHeightPt, dpi) {
    const MAX_DIM = 10240;
    const MAX_PIXELS = 50_000_000;
    const scale = dpi / 72;
    const maxScaleByDim = MAX_DIM / Math.max(1, baseWidthPt, baseHeightPt);
    const maxScaleByArea = Math.sqrt(MAX_PIXELS / Math.max(1, baseWidthPt * baseHeightPt));
    return Math.min(scale, maxScaleByDim, maxScaleByArea);
  }

  _resolvePrintMarginCss(margins, fitMode) {
    if (fitMode === "actual" || margins === "none") return "0mm";
    if (margins === "standard") return "12.7mm";
    return "6mm";
  }

  async _encodePrintCanvas(canvas, dpi, useOffscreen, pageCount) {
    const toBlob = (type, quality) => (
      useOffscreen
        ? canvas.convertToBlob(quality !== undefined ? { type, quality } : { type }).catch(() => null)
        : new Promise((r) => canvas.toBlob(r, type, quality))
    );
    if (dpi >= 300) {
      let blob = await toBlob("image/png");
      if (blob && pageCount > 4 && blob.size > 10 * 1024 * 1024) {
        const jpg = await toBlob("image/jpeg", 0.96);
        if (jpg && jpg.size < blob.size) blob = jpg;
      }
      if (!blob) blob = await toBlob("image/jpeg", 0.95);
      return blob;
    }
    let blob = await toBlob("image/jpeg", 0.92);
    if (!blob) blob = await toBlob("image/png");
    return blob;
  }

  /** Clean up any previous print container and revoke its blob URLs. */
  _cleanupPrintDom(box = document.getElementById("rd-print"), orientation = document.getElementById("rd-print-page")) {
    document.documentElement.classList.remove("rd-printing");
    document.body.classList.remove("rd-printing");
    if (box) {
      for (const img of box.querySelectorAll("img")) {
        if (img.src && img.src.startsWith("blob:")) {
          try { URL.revokeObjectURL(img.src); } catch (_) {}
        }
      }
      box.remove();
    }
    orientation?.remove();
  }

  print(opts = null) {
    if (!this.doc) return Promise.resolve();
    if (this._printing) {
      this.toast("Already preparing pages for printing…", 3000);
      return Promise.resolve();
    }
    // (Another tab shown while the pages are prepared: nothing is printed.)
    return this._print(opts).catch((e) => {
      if (!e?.closed) {
        this.toast(`Could not print: ${e?.message || e}`, 6000);
      }
    });
  }

  async _fetchPrintCapabilities() {
    const fallback = { available: false, printers: [], supports_system_dialog: false };
    const ac = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = ac ? setTimeout(() => ac.abort(), 1500) : null;
    try {
      const res = await fetch("/api/print/printers", {
        headers: { "X-Pdfm-Token": this.token || "" },
        signal: ac?.signal,
      });
      if (!res.ok) return fallback;
      const data = await res.json().catch(() => null);
      return data && typeof data === "object" ? data : fallback;
    } catch (_) {
      return fallback;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async _printNative({
    doc,
    tab,
    pageNums,
    printer,
    copies,
    duplex,
    color,
    fitMode,
    marginChoice,
    orientChoice,
    includeAnnots,
  }) {
    this._printing = true;
    if (this.printBtn) this.printBtn.disabled = true;

    const ac = typeof AbortController !== "undefined" ? new AbortController() : null;
    let cancelled = false;
    const destLabel = printer === "__system__" ? "System Print Dialog" : (printer || "printer");
    const progressLabel = el(
      "span",
      {},
      `Sending ${pageNums.length} page${pageNums.length === 1 ? "" : "s"} to ${destLabel} (Native Vector)…`,
    );
    const progressFill = el("div", { class: "rd-print-progress-fill" });
    progressFill.style.width = "65%";
    const cancelBtn = el("button", { type: "button", class: "rd-btn" }, "Cancel");
    const progressBar = el("div", { class: "rd-print-progress", role: "status", "aria-live": "polite" },
      el("div", { class: "rd-print-progress-col" },
        progressLabel,
        el("div", { class: "rd-print-progress-bar" }, progressFill)),
      cancelBtn);

    const abortNative = () => {
      cancelled = true;
      try { ac?.abort(); } catch (_) {}
    };
    const onEscCancel = (e) => {
      if (e.key === "Escape") { e.preventDefault(); abortNative(); }
    };
    cancelBtn.addEventListener("click", abortNative);
    document.addEventListener("keydown", onEscCancel, true);
    document.body.append(progressBar);

    try {
      this._typedIn();
      this._markFlush?.();
      await this.chain;
      this._finishEditing();

      const body = new FormData();
      if (tab?.fileId && !this._edited()) {
        body.append("file_id", tab.fileId);
      } else {
        const bytes = await this._currentBytes();
        if (!bytes) throw new Error("Document bytes are not available");
        body.append("file", new Blob([bytes], { type: "application/pdf" }), "document.pdf");
      }
      body.append("password", tab?.password || "");
      body.append("printer", printer || "");
      body.append("pages", JSON.stringify(pageNums));
      body.append("copies", String(copies));
      body.append("duplex", duplex);
      body.append("color", color);
      body.append("fit_mode", fitMode);
      body.append("margins", marginChoice);
      body.append("orientation", orientChoice);
      body.append("view_rotation", String((((this.pdfViewer?.pagesRotation || 0) % 360) + 360) % 360));
      body.append("annotations", includeAnnots ? "1" : "0");
      body.append("hidden_layers", JSON.stringify(this._hiddenLayers?.() || []));
      body.append("title", this.name || "Document");

      const res = await fetch("/api/print/native", {
        method: "POST",
        body,
        headers: { "X-Pdfm-Token": this.token || "" },
        signal: ac?.signal,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.error || res.statusText || "Native print failed");
      }
      if (doc !== this.doc) return;
      if (data?.cancelled) {
        this.toast("Print cancelled.", 2500);
        return;
      }
      const sentPages = Number(data?.pages) || pageNums.length;
      this.toast(
        `Sent ${sentPages} page${sentPages === 1 ? "" : "s"} to ${data?.printer || destLabel} (Native Vector)`,
        4500,
      );
    } catch (e) {
      if (cancelled || e?.name === "AbortError") {
        this.toast("Print cancelled.", 2500);
        return;
      }
      this.toast(
        `Could not print natively: ${e?.message || e}`,
        8000,
        [["Use Browser Print…", () => this.print({ forceBrowser: true })]],
      );
    } finally {
      document.removeEventListener("keydown", onEscCancel, true);
      progressBar.remove();
      this._printing = false;
      if (this.printBtn) this.printBtn.disabled = !this.doc;
    }
  }

  async _print(opts = null) {
    if (!this.doc) return;
    const doc = this.doc, tab = this.activeTab, total = doc.numPages;
    const curPage = Math.max(1, Math.min(total, this.pdfViewer?.currentPageNumber || 1));

    const rawOrient = opts?.orientation || store.get("pdfm-print-orient", "auto");
    let orientChoice = ["auto", "portrait", "landscape"].includes(rawOrient) ? rawOrient : "auto";
    const dpiMigrated = store.get("pdfm-print-dpi-v2", "") === "1";
    const storedDpi = Number(store.get("pdfm-print-dpi", 300));
    const defaultDpi = (!dpiMigrated && storedDpi === 150) ? 300 : storedDpi;
    let dpi = this._normalizePrintDpi(opts?.dpi ?? defaultDpi, 300);
    const rawFit = opts?.fitMode || opts?.scale || store.get("pdfm-print-scale", "fit");
    let fitMode = ["fit", "shrink", "actual"].includes(rawFit) ? rawFit : "fit";
    const rawMargin = opts?.margins || store.get("pdfm-print-margin", "safe");
    let marginChoice = ["safe", "none", "standard"].includes(rawMargin) ? rawMargin : "safe";
    let includeAnnots = opts?.annotations !== false;
    let pageNums = null;
    let destChoice = "browser";
    let copiesCount = Math.max(1, Math.min(99, parseInt(store.get("pdfm-print-copies", 1), 10) || 1));
    let duplexChoice = ["none", "long", "short"].includes(store.get("pdfm-print-duplex", "none"))
      ? store.get("pdfm-print-duplex", "none")
      : "none";
    let colorChoice = ["color", "gray"].includes(store.get("pdfm-print-color", "color"))
      ? store.get("pdfm-print-color", "color")
      : "color";

    if (opts?.skipDialog) {
      if (Array.isArray(opts.pages) && opts.pages.length) {
        pageNums = opts.pages.filter((n) => Number.isInteger(n) && n >= 1 && n <= total);
      } else if (typeof opts.pages === "string" && opts.pages.trim()) {
        pageNums = this._parsePrintPages(opts.pages, total);
      }
      if (!pageNums || !pageNums.length) {
        pageNums = Array.from({ length: total }, (_, i) => i + 1);
      }
    } else {
      const caps = opts?.forceBrowser
        ? { available: false, printers: [], supports_system_dialog: false }
        : await this._fetchPrintCapabilities();
      if (doc !== this.doc) return;
      const printers = Array.isArray(caps?.printers) ? caps.printers : [];
      const hasNative = !!(caps?.available && (printers.length > 0 || caps?.supports_system_dialog));

      let destSel = null, engineBadge = null, copiesInput = null, duplexSel = null, colorSel = null, nativeRow = null;
      if (hasNative) {
        destSel = el("select", { class: "rd-input" },
          ...printers.map((p) => el("option", { value: p.name }, `${p.name}${p.is_default ? " (Default)" : ""}`)),
          caps.supports_system_dialog
            ? el("option", { value: "__system__" }, "System Print Dialog (Native Vector)")
            : null,
          el("option", { value: "browser" }, "Browser Print Preview / Save as PDF"),
        );
        const savedDest = String(store.get("pdfm-print-dest", "") || "");
        const validDests = new Set([...destSel.options].map((o) => o.value));
        if (savedDest && validDests.has(savedDest)) destSel.value = savedDest;
        else if (caps.default_printer && validDests.has(caps.default_printer)) destSel.value = caps.default_printer;
        else if (printers[0]?.name && validDests.has(printers[0].name)) destSel.value = printers[0].name;
        else if (caps.supports_system_dialog) destSel.value = "__system__";
        else destSel.value = "browser";

        engineBadge = el("div", { class: "rd-print-badge" }, "");
        copiesInput = el("input", { type: "number", class: "rd-input", min: "1", max: "99", value: String(copiesCount) });
        duplexSel = el("select", { class: "rd-input" },
          el("option", { value: "none" }, "One-sided"),
          el("option", { value: "long" }, "Two-sided (long edge)"),
          el("option", { value: "short" }, "Two-sided (short edge)"),
        );
        duplexSel.value = duplexChoice;
        colorSel = el("select", { class: "rd-input" },
          el("option", { value: "color" }, "Color"),
          el("option", { value: "gray" }, "Black & white"),
        );
        colorSel.value = colorChoice;
        nativeRow = el("div", { class: "rd-print-row-3" },
          el("label", { class: "rd-field" }, "Copies", copiesInput),
          el("label", { class: "rd-field" }, "Two-sided", duplexSel),
          el("label", { class: "rd-field" }, "Color", colorSel),
        );
      }

      const scopeSel = el("select", { class: "rd-input" },
        el("option", { value: "all" }, `All pages (1–${total})`),
        el("option", { value: "current" }, `Current page (Page ${curPage})`),
        el("option", { value: "custom" }, "Custom page range…"),
      );
      const rangeInput = el("input", {
        type: "text",
        class: "rd-input",
        placeholder: `e.g. 1-3, ${curPage}`,
        value: `1-${Math.min(total, 5)}`,
        hidden: true,
        "aria-label": "Custom page range",
      });
      const rangeHint = el("div", { class: "rd-print-hint", hidden: true }, "");
      const updateRangeUi = () => {
        const custom = scopeSel.value === "custom";
        rangeInput.hidden = !custom;
        rangeHint.hidden = !custom;
        if (custom) {
          const parsed = this._parsePrintPages(rangeInput.value, total);
          rangeHint.textContent = parsed
            ? `${parsed.length} page${parsed.length === 1 ? "" : "s"} selected`
            : `Enter page numbers between 1 and ${total} (e.g. 1-3, 5)`;
          rangeHint.classList.toggle("err", !parsed);
        }
      };
      scopeSel.addEventListener("change", () => {
        updateRangeUi();
        if (scopeSel.value === "custom") rangeInput.focus();
      });
      rangeInput.addEventListener("input", updateRangeUi);

      const scaleSel = el("select", { class: "rd-input" },
        el("option", { value: "fit" }, "Fit to page (scale to fit)"),
        el("option", { value: "shrink" }, "Shrink oversized pages only"),
        el("option", { value: "actual" }, "Actual size (100%)"),
      );
      scaleSel.value = fitMode;

      const marginSel = el("select", { class: "rd-input" },
        el("option", { value: "safe" }, "Printer safe (6 mm / 0.24 in)"),
        el("option", { value: "none" }, "None (edge-to-edge / Save as PDF)"),
        el("option", { value: "standard" }, "Standard (12.7 mm / 0.5 in)"),
      );
      marginSel.value = marginChoice;

      const scaleHint = el("div", { class: "rd-print-hint", hidden: true }, "");
      const updateScaleUi = () => {
        const isActual = scaleSel.value === "actual";
        marginSel.disabled = isActual;
        scaleHint.hidden = !isActual;
        scaleHint.textContent = isActual
          ? "Prints at true 1:1 physical PDF dimensions (centered, unscaled)."
          : "";
      };
      scaleSel.addEventListener("change", updateScaleUi);
      updateScaleUi();

      const orientSel = el("select", { class: "rd-input" },
        el("option", { value: "auto" }, "Auto (match each page)"),
        el("option", { value: "portrait" }, "Portrait"),
        el("option", { value: "landscape" }, "Landscape"),
      );
      orientSel.value = orientChoice;

      const dpiSel = el("select", { class: "rd-input" },
        el("option", { value: "150" }, "Draft / Fast (150 DPI)"),
        el("option", { value: "300" }, "High quality (300 DPI — recommended)"),
        el("option", { value: "450" }, "Fine detail (450 DPI — small text & forms)"),
        el("option", { value: "600" }, "Ultra sharp (600 DPI — CAD & print shop)"),
      );
      const dpiPresets = [150, 300, 450, 600];
      const closestDpi = dpiPresets.reduce((best, p) => (
        Math.abs(p - dpi) < Math.abs(best - dpi) ? p : best
      ), 300);
      dpiSel.value = String(closestDpi);

      const dpiField = el("label", { class: "rd-field" }, "Print quality", dpiSel);
      const qualityHint = el("div", { class: "rd-print-hint", hidden: true }, "");
      const updateQualityUi = () => {
        const isNative = !!(destSel && destSel.value !== "browser");
        const hi = Number(dpiSel.value) >= 450;
        qualityHint.hidden = isNative || !hi;
        qualityHint.textContent = hi
          ? "High-DPI lossless rendering — crispest text and drawings; large documents may take longer."
          : "";
      };
      dpiSel.addEventListener("change", updateQualityUi);

      if (destSel) {
        const updateDestUi = () => {
          const isNative = destSel.value !== "browser";
          nativeRow.hidden = !isNative;
          dpiField.hidden = isNative;
          engineBadge.textContent = isNative
            ? "Native Vector Engine — full hardware printer DPI"
            : "Browser Print Preview — 300–600 DPI lossless PNG";
          engineBadge.classList.toggle("is-native", isNative);
          updateQualityUi();
        };
        destSel.addEventListener("change", updateDestUi);
        updateDestUi();
      } else {
        updateQualityUi();
      }

      const annotCb = el("input", { type: "checkbox", checked: true });

      const form = el("div", { class: "rd-print-form" },
        destSel ? el("label", { class: "rd-field" }, "Destination", destSel) : null,
        engineBadge,
        el("label", { class: "rd-field" }, "Pages", scopeSel),
        rangeInput,
        rangeHint,
        nativeRow,
        el("div", { class: "rd-print-row" },
          el("label", { class: "rd-field" }, "Page sizing", scaleSel),
          el("label", { class: "rd-field" }, "Margins", marginSel),
        ),
        scaleHint,
        el("label", { class: "rd-field" }, "Orientation", orientSel),
        dpiField,
        qualityHint,
        el("label", { class: "rd-check" }, annotCb, "Include annotations & filled form fields"),
      );

      const choice = await this._dialog(
        `Print “${this.name || "Document"}”`,
        [form],
        [["cancel", "Cancel"], ["print", "Print", true]],
      );
      if (choice !== "print" || doc !== this.doc) return;

      if (scopeSel.value === "current") {
        pageNums = [curPage];
      } else if (scopeSel.value === "custom") {
        pageNums = this._parsePrintPages(rangeInput.value, total);
        if (!pageNums) {
          this.toast(`Invalid page range. Enter pages between 1 and ${total} (e.g. 1-3, 5).`, 5000);
          return;
        }
      } else {
        pageNums = Array.from({ length: total }, (_, i) => i + 1);
      }
      orientChoice = ["auto", "portrait", "landscape"].includes(orientSel.value) ? orientSel.value : "auto";
      dpi = this._normalizePrintDpi(dpiSel.value, 300);
      fitMode = ["fit", "shrink", "actual"].includes(scaleSel.value) ? scaleSel.value : "fit";
      marginChoice = ["safe", "none", "standard"].includes(marginSel.value) ? marginSel.value : "safe";
      includeAnnots = !!annotCb.checked;
      store.set("pdfm-print-orient", orientChoice);
      store.set("pdfm-print-dpi", dpi);
      store.set("pdfm-print-dpi-v2", "1");
      store.set("pdfm-print-scale", fitMode);
      store.set("pdfm-print-margin", marginChoice);

      if (destSel) {
        destChoice = destSel.value || "browser";
        copiesCount = Math.max(1, Math.min(99, parseInt(copiesInput.value, 10) || 1));
        duplexChoice = ["none", "long", "short"].includes(duplexSel.value) ? duplexSel.value : "none";
        colorChoice = ["color", "gray"].includes(colorSel.value) ? colorSel.value : "color";
        store.set("pdfm-print-dest", destChoice);
        store.set("pdfm-print-copies", copiesCount);
        store.set("pdfm-print-duplex", duplexChoice);
        store.set("pdfm-print-color", colorChoice);
        if (destChoice !== "browser") {
          return await this._printNative({
            doc,
            tab,
            pageNums,
            printer: destChoice,
            copies: copiesCount,
            duplex: duplexChoice,
            color: colorChoice,
            fitMode,
            marginChoice,
            orientChoice,
            includeAnnots,
          });
        }
      }
    }

    if (pageNums.length > 300 && await this.ask(`Print all ${pageNums.length} pages?`, "Preparing them can take a while.",
      [["cancel", "Cancel"], ["print", "Prepare to print", true]]) !== "print") return;

    this._printing = true;
    if (this.printBtn) this.printBtn.disabled = true;

    // Free inactive viewer canvases before allocating high-DPI print buffers.
    this._trimAllReaderMemory?.(false);

    // Clean up any leftover print container & blob URLs from an earlier session.
    this._cleanupPrintDom();
    const box = el("div", { id: "rd-print", class: `rd-print-${fitMode}` });
    box.style.setProperty("--rd-print-margin", this._resolvePrintMarginCss(marginChoice, fitMode));
    document.body.append(box);

    // Cancellable progress bar (Esc or Cancel button aborts mid-render cleanly)
    let cancelled = false;
    let activeRenderTask = null;
    const progressLabel = el("span", {}, `Preparing page 1 of ${pageNums.length} (${dpi} DPI)…`);
    const progressFill = el("div", { class: "rd-print-progress-fill" });
    const cancelBtn = el("button", { type: "button", class: "rd-btn" }, "Cancel");
    const progressBar = el("div", { class: "rd-print-progress", role: "status", "aria-live": "polite" },
      el("div", { class: "rd-print-progress-col" },
        progressLabel,
        el("div", { class: "rd-print-progress-bar" }, progressFill)),
      cancelBtn);
    const abortPrint = () => {
      cancelled = true;
      try { activeRenderTask?.cancel(); } catch (_) {}
    };
    const onEscCancel = (e) => {
      if (e.key === "Escape") { e.preventDefault(); abortPrint(); }
    };
    cancelBtn.addEventListener("click", abortPrint);
    document.addEventListener("keydown", onEscCancel, true);
    document.body.append(progressBar);

    const viewRot = this.pdfViewer?.pagesRotation || 0;
    const layers = this._printLayers();  // the layers shown (undefined: the document has none)
    const useOffscreen = typeof OffscreenCanvas !== "undefined" && typeof OffscreenCanvas.prototype?.convertToBlob === "function";
    // Reuse a single opaque canvas across all pages (zero repeated GPU surface allocations)
    const scratchCanvas = useOffscreen ? new OffscreenCanvas(1, 1) : el("canvas", { width: 1, height: 1 });
    const scratchCtx = scratchCanvas.getContext("2d", { alpha: false });
    const frag = document.createDocumentFragment();
    const decodePromises = [];
    const DECODE_PIXEL_BUDGET = 200_000_000;
    let decodedPixels = 0;
    let orientation = null;
    let sawPortrait = false;
    let sawLandscape = false;
    let printInvoked = false;
    let cleaned = false;

    const removeProgress = () => {
      document.removeEventListener("keydown", onEscCancel, true);
      progressBar.remove();
    };
    const cleanup = () => {
      if (cleaned) return;
      cleaned = true;
      removeProgress();
      try { scratchCanvas.width = 0; scratchCanvas.height = 0; } catch (_) {}
      this._cleanupPrintDom(box, orientation);
      this._printing = false;
      if (this.printBtn) this.printBtn.disabled = !this.doc;
    };

    try {
      // Pipeline: prefetch the next pdf.js page while rendering/encoding the current one
      let nextPagePromise = doc.getPage(pageNums[0]);

      for (let i = 0; i < pageNums.length; i++) {
        if (cancelled || doc !== this.doc) return;
        const n = pageNums[i];
        progressLabel.textContent = `Preparing page ${i + 1} of ${pageNums.length} (${dpi} DPI)…`;
        progressFill.style.width = `${Math.round(((i + 0.15) / pageNums.length) * 100)}%`;

        const page = await nextPagePromise;
        nextPagePromise = (i + 1 < pageNums.length) ? doc.getPage(pageNums[i + 1]) : null;
        if (cancelled || doc !== this.doc) {
          try { page.cleanup(); } catch (_) {}
          return;
        }

        try {
          const rot = (((page.rotate || 0) + viewRot) % 360 + 360) % 360;
          const baseVp = page.getViewport({ scale: 1, rotation: rot });
          const isLandscape = baseVp.width > baseVp.height;
          if (isLandscape) sawLandscape = true;
          else sawPortrait = true;

          const scale = this._computePrintScale(baseVp.width, baseVp.height, dpi);
          const renderAndEncode = async (targetScale) => {
            const viewport = page.getViewport({ scale: targetScale, rotation: rot });
            const cw = Math.max(1, Math.round(viewport.width));
            const ch = Math.max(1, Math.round(viewport.height));
            if (scratchCanvas.width !== cw) scratchCanvas.width = cw;
            if (scratchCanvas.height !== ch) scratchCanvas.height = ch;

            // Pre-fill opaque white so raster encoding never gets black transparent margins
            scratchCtx.save();
            scratchCtx.setTransform(1, 0, 0, 1, 0, 0);
            scratchCtx.fillStyle = "#ffffff";
            scratchCtx.fillRect(0, 0, cw, ch);
            scratchCtx.restore();
            scratchCtx.imageSmoothingEnabled = true;
            scratchCtx.imageSmoothingQuality = "high";

            const renderParams = {
              canvas: scratchCanvas,
              canvasContext: scratchCtx,
              viewport,
              intent: "print",
              annotationMode: includeAnnots
                ? pdfjs.AnnotationMode.ENABLE_STORAGE
                : pdfjs.AnnotationMode.DISABLE,
              optionalContentConfigPromise: layers,
            };
            if (includeAnnots && doc.annotationStorage?.print) {
              renderParams.printAnnotationStorage = doc.annotationStorage.print;
            }
            activeRenderTask = page.render(renderParams);
            await activeRenderTask.promise;
            activeRenderTask = null;
            if (cancelled || doc !== this.doc) return { blob: null, cw, ch };
            const blob = await this._encodePrintCanvas(scratchCanvas, dpi, useOffscreen, pageNums.length);
            return { blob, cw, ch };
          };

          let { blob, cw, ch } = await renderAndEncode(scale);
          if (cancelled || doc !== this.doc) return;
          if (!blob) {
            ({ blob, cw, ch } = await renderAndEncode(scale * 0.75));
            if (cancelled || doc !== this.doc) return;
          }
          if (!blob) throw new Error(`Page ${n} could not be rasterized for printing.`);

          const img = el("img", { src: URL.createObjectURL(blob), alt: "" });
          img.style.setProperty("--rd-print-w", `${baseVp.width.toFixed(2)}pt`);
          img.style.setProperty("--rd-print-h", `${baseVp.height.toFixed(2)}pt`);
          const pageWrap = el(
            "div",
            { class: `rd-print-page ${isLandscape ? "rd-print-landscape" : "rd-print-portrait"}` },
            img,
          );
          // Overlap image decoding with the next page's render within pixel budget
          decodedPixels += cw * ch;
          if (decodedPixels <= DECODE_PIXEL_BUDGET && typeof img?.decode === "function") {
            decodePromises.push(img.decode().catch(() => {}));
          } else if (!img.complete) {
            decodePromises.push(new Promise((resolve) => {
              img.addEventListener("load", resolve, { once: true });
              img.addEventListener("error", resolve, { once: true });
            }));
          }
          frag.append(pageWrap);
          progressFill.style.width = `${Math.round(((i + 1) / pageNums.length) * 100)}%`;
        } finally {
          activeRenderTask = null;
          try { page.cleanup(); } catch (_) {}
        }
      }

      if (cancelled || doc !== this.doc) return;

      // Single batched DOM append & release scratch GPU canvas before opening print dialog
      box.append(frag);
      scratchCanvas.width = 0;
      scratchCanvas.height = 0;

      if (orientChoice === "auto" && sawLandscape && sawPortrait) {
        orientation = el(
          "style",
          { id: "rd-print-page" },
          "@media print {\n"
          + "  @page { margin: 0; }\n"
          + "  @page rd-print-portrait { size: portrait; margin: 0; }\n"
          + "  @page rd-print-landscape { size: landscape; margin: 0; }\n"
          + "  #rd-print .rd-print-page.rd-print-portrait { page: rd-print-portrait; }\n"
          + "  #rd-print .rd-print-page.rd-print-landscape { page: rd-print-landscape; }\n"
          + "}",
        );
      } else {
        const pageOrient = orientChoice === "auto" ? (sawLandscape ? "landscape" : "portrait") : orientChoice;
        orientation = el("style", { id: "rd-print-page" }, `@media print { @page { size: ${pageOrient}; margin: 0; } }`);
      }
      document.head.append(orientation);

      await Promise.all(decodePromises);
      if (cancelled || doc !== this.doc) return;

      removeProgress();
      document.documentElement.classList.add("rd-printing");
      document.body.classList.add("rd-printing");
      // Tear down print DOM only AFTER the browser's print dialog closes (not on a 1s timer!).
      const onAfterPrint = () => {
        window.removeEventListener("afterprint", onAfterPrint);
        if (mql) {
          try { mql.removeEventListener("change", onMediaChange); } catch (_) {}
        }
        cleanup();
      };
      const mql = window.matchMedia ? window.matchMedia("print") : null;
      const onMediaChange = (ev) => {
        if (!ev.matches) onAfterPrint();
      };
      window.addEventListener("afterprint", onAfterPrint, { once: true });
      if (mql && mql.addEventListener) mql.addEventListener("change", onMediaChange);

      printInvoked = true;
      window.print();
    } catch (e) {
      if (cancelled || e?.name === "RenderingCancelledException") {
        this.toast("Print cancelled.", 2500);
        return;
      }
      throw e;
    } finally {
      if (!printInvoked) {
        cleanup();
      }
    }
  }

};
