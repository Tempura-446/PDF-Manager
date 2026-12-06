/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Read-aloud audiobook / TTS player mixin for Reader.

import { el, store } from "./readerkit.js";

export const ReaderTts = (Base) => class extends Base {
  async _loadTtsStatus() {
    if (this._ttsStatus) return this._ttsStatus;
    try {
      const res = await fetch("/api/tts/status", {
        headers: this.token ? { "X-Pdfm-Token": this.token } : {},
      });
      if (res.ok) this._ttsStatus = await res.json();
    } catch (_) {}
    return this._ttsStatus || { preferred: "native", kokoro: false, voices: [] };
  }

  toggleReadAloud() {
    if (!this.doc) return;
    if (this._ttsBar && !this._ttsBar.hidden) {
      this._stopReadAloud();
      this._ttsBar.hidden = true;
      return;
    }
    if (!this._ttsBar) {
      this._ttsState = {
        playing: false,
        sentences: [],
        idx: 0,
        page: 1,
        speed: Number(store.get("pdfm-tts-speed", 1.0)) || 1.0,
        voice: String(store.get("pdfm-tts-voice", "af_heart") || "af_heart"),
        autoTurn: store.get("pdfm-tts-autoturn", true) !== false,
        useKokoro: false,
        audio: null,
        audioUrl: null,
      };
      const playBtn = el("button", { type: "button", class: "rd-btn", onclick: () => {
        if (this._ttsState.playing) this._stopReadAloud();
        else this._startReadAloud();
      } }, "Play");
      const prevBtn = el("button", { type: "button", class: "rd-btn", title: "Previous sentence", onclick: () => {
        if (!this._ttsState.sentences.length) return;
        this._ttsState.idx = Math.max(0, this._ttsState.idx - 1);
        if (this._ttsState.playing) { this._stopSpeechOnly(); this._speakCurrent(); }
        else this._syncTtsLabel();
      } }, "‹");
      const nextBtn = el("button", { type: "button", class: "rd-btn", title: "Next sentence", onclick: () => {
        if (!this._ttsState.sentences.length) return;
        this._ttsState.idx = Math.min(this._ttsState.sentences.length - 1, this._ttsState.idx + 1);
        if (this._ttsState.playing) { this._stopSpeechOnly(); this._speakCurrent(); }
        else this._syncTtsLabel();
      } }, "›");
      const speedSel = el("select", { class: "rd-tts-speed", "aria-label": "Reading speed" },
        ...[0.75, 1.0, 1.25, 1.5, 1.75, 2.0].map((v) => el("option", { value: String(v) }, `${v}×`)),
      );
      speedSel.value = String(this._ttsState.speed);
      speedSel.addEventListener("change", () => {
        this._ttsState.speed = Number(speedSel.value) || 1.0;
        store.set("pdfm-tts-speed", this._ttsState.speed);
        if (this._ttsState.playing) { this._stopSpeechOnly(); this._speakCurrent(); }
      });
      const voiceSel = el("select", { class: "rd-tts-voice", "aria-label": "Neural voice", hidden: true });
      voiceSel.addEventListener("change", () => {
        this._ttsState.voice = voiceSel.value || "af_heart";
        store.set("pdfm-tts-voice", this._ttsState.voice);
        if (this._ttsState.playing) { this._stopSpeechOnly(); this._speakCurrent(); }
      });
      const autoCb = el("input", { type: "checkbox", checked: this._ttsState.autoTurn });
      autoCb.addEventListener("change", () => {
        this._ttsState.autoTurn = !!autoCb.checked;
        store.set("pdfm-tts-autoturn", this._ttsState.autoTurn);
      });
      const autoLbl = el("label", { class: "rd-tts-auto", title: "Automatically turn to the next page when finished" },
        autoCb, "Auto-turn",
      );
      const statusEl = el("span", { class: "rd-tts-status" }, "Ready");
      const captionEl = el("div", { class: "rd-tts-caption", "aria-live": "polite" });
      const closeBtn = el("button", { type: "button", class: "rd-btn", onclick: () => {
        this._stopReadAloud();
        this._ttsBar.hidden = true;
      } }, "×");
      this._ttsUi = { playBtn, statusEl, voiceSel, captionEl };
      this._ttsBar = el("div", { class: "rd-tts-bar", role: "region", "aria-label": "Read aloud player" },
        playBtn, prevBtn, nextBtn, speedSel, voiceSel, autoLbl, statusEl, closeBtn, captionEl,
      );
      this._ttsBar.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          this._stopReadAloud();
          this._ttsBar.hidden = true;
        }
      });
      this.root.append(this._ttsBar);
    }
    this._ttsBar.hidden = false;
    this._loadTtsStatus().then((st) => {
      if (!this._ttsState || !this._ttsUi) return;
      this._ttsState.useKokoro = st.preferred === "kokoro";
      const voices = Array.isArray(st.voices) ? st.voices : [];
      if (this._ttsState.useKokoro && voices.length) {
        this._ttsUi.voiceSel.replaceChildren(
          ...voices.map((v) => el("option", { value: v }, v)),
        );
        if (voices.includes(this._ttsState.voice)) this._ttsUi.voiceSel.value = this._ttsState.voice;
        else {
          this._ttsState.voice = voices[0];
          this._ttsUi.voiceSel.value = voices[0];
        }
        this._ttsUi.voiceSel.hidden = false;
      } else {
        this._ttsUi.voiceSel.hidden = true;
      }
    }).finally(() => {
      if (this._ttsBar && !this._ttsBar.hidden) this._startReadAloud();
    });
  }

  _stopSpeechOnly() {
    if (window.speechSynthesis) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }
    if (this._ttsState?.audio) {
      try { this._ttsState.audio.pause(); } catch (_) {}
      this._ttsState.audio = null;
    }
    if (this._ttsState?.audioUrl) {
      try { URL.revokeObjectURL(this._ttsState.audioUrl); } catch (_) {}
      this._ttsState.audioUrl = null;
    }
  }

  _stopReadAloud() {
    if (!this._ttsState) return;
    this._ttsState.playing = false;
    this._stopSpeechOnly();
    if (this._ttsUi) {
      this._ttsUi.playBtn.textContent = "Play";
      if (this._ttsUi.captionEl) this._ttsUi.captionEl.textContent = "";
    }
  }

  _syncTtsLabel() {
    if (!this._ttsUi || !this._ttsState) return;
    const n = this._ttsState.sentences.length;
    const tag = this._ttsState.useKokoro ? "Neural · " : "";
    this._ttsUi.statusEl.textContent = n
      ? `${tag}Page ${this._ttsState.page} · ${this._ttsState.idx + 1}/${n}`
      : `Page ${this._ttsState.page} · No text`;
    if (this._ttsUi.captionEl) {
      const cur = n ? String(this._ttsState.sentences[this._ttsState.idx] || "").trim() : "";
      this._ttsUi.captionEl.textContent = cur;
      this._ttsUi.captionEl.title = cur;
    }
  }

  async _startReadAloud() {
    if (!this.doc || !this._ttsState) return;
    const pageNum = this.currentPage || 1;
    this._ttsState.playing = true;
    this._ttsState.page = pageNum;
    if (this._ttsUi) {
      this._ttsUi.playBtn.textContent = "Pause";
      this._ttsUi.statusEl.textContent = `Loading page ${pageNum}…`;
    }
    try {
      const tab = this.activeTab;
      let res;
      if (tab?.fileId && this.isPristine()) {
        res = await fetch("/api/tts/page-text", {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
          body: JSON.stringify({ id: tab.fileId, page: pageNum, password: tab.password || "" }),
        });
      } else {
        const form = new FormData();
        const bytes = await this._currentBytes();
        form.append("file", new Blob([bytes], { type: "application/pdf" }), tab?.name || "file.pdf");
        form.append("page", String(pageNum));
        if (tab?.password) form.append("password", tab.password);
        res = await fetch("/api/tts/page-text", {
          method: "POST",
          headers: this.token ? { "X-Pdfm-Token": this.token } : {},
          body: form,
        });
      }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      this._ttsState.sentences = data.sentences || [];
      this._ttsState.idx = 0;
      if (!this._ttsState.sentences.length) {
        this._stopReadAloud();
        this._syncTtsLabel();
        this.toast("No selectable text on this page to read aloud.");
        return;
      }
      this._speakCurrent();
    } catch (err) {
      this._stopReadAloud();
      this.toast(`Read aloud failed: ${err?.message || err}`);
    }
  }

  _speakCurrent() {
    if (!this._ttsState?.playing) return;
    const sents = this._ttsState.sentences;
    if (this._ttsState.idx >= sents.length) {
      const total = this.pdfViewer?.pagesCount || this.doc?.numPages || 1;
      if (this._ttsState.autoTurn && this._ttsState.page < total) {
        this.goToPage(this._ttsState.page + 1);
        setTimeout(() => { if (this._ttsState?.playing) this._startReadAloud(); }, 350);
        return;
      }
      this._stopReadAloud();
      return;
    }
    this._syncTtsLabel();
    const text = sents[this._ttsState.idx];
    const advance = () => {
      if (!this._ttsState?.playing) return;
      this._ttsState.idx += 1;
      this._speakCurrent();
    };
    const speakViaServer = () => fetch("/api/tts/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(this.token ? { "X-Pdfm-Token": this.token } : {}) },
      body: JSON.stringify({
        text,
        speed: this._ttsState.speed || 1.0,
        voice: this._ttsState.voice || "af_heart",
      }),
    })
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((blob) => {
        if (!this._ttsState?.playing) return;
        const url = URL.createObjectURL(blob);
        this._ttsState.audioUrl = url;
        const audio = new Audio(url);
        this._ttsState.audio = audio;
        audio.onended = () => { URL.revokeObjectURL(url); this._ttsState.audioUrl = null; advance(); };
        audio.onerror = () => this._stopReadAloud();
        audio.play().catch(() => this._stopReadAloud());
      });

    if (this._ttsState.useKokoro || !window.speechSynthesis) {
      speakViaServer().catch(() => {
        if (window.speechSynthesis && this._ttsState?.playing) {
          this._ttsState.useKokoro = false;
          const utt = new SpeechSynthesisUtterance(text);
          utt.rate = this._ttsState.speed || 1.0;
          utt.onend = advance;
          utt.onerror = () => this._stopReadAloud();
          window.speechSynthesis.speak(utt);
        } else {
          this._stopReadAloud();
        }
      });
    } else {
      const utt = new SpeechSynthesisUtterance(text);
      utt.rate = this._ttsState.speed || 1.0;
      utt.onend = advance;
      utt.onerror = () => this._stopReadAloud();
      window.speechSynthesis.speak(utt);
    }
  }
};
