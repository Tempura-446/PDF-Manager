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

  _ensureTtsBar() {
    if (this._ttsBar) return;
    this._ttsState = {
      playing: false,
      ebookMode: false,
      sentences: [],
      idx: 0,
      page: 1,
      speed: Number(store.get("pdfm-tts-speed", 1.0)) || 1.0,
      voice: String(store.get("pdfm-tts-voice", "af_heart") || "af_heart"),
      autoTurn: store.get("pdfm-tts-autoturn", true) !== false,
      useKokoro: false,
      sleepMode: 0,
      sleepEndsAt: 0,
      sleepTimer: null,
      audio: null,
      audioUrl: null,
    };
    const playBtn = el("button", { type: "button", class: "rd-btn", onclick: () => {
      if (this._ttsState.playing) this._stopReadAloud();
      else if (this._ttsState.ebookMode && this.ebookStage && !this.ebookStage.hidden && this._ttsState.sentences.length) {
        this._ttsState.playing = true;
        playBtn.textContent = "Pause";
        this._speakCurrent();
      } else this._startReadAloud();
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
    const sleepSel = el("select", { class: "rd-tts-sleep", "aria-label": "Sleep timer" },
      el("option", { value: "0" }, "Sleep: Off"),
      el("option", { value: "15" }, "Sleep: 15 min"),
      el("option", { value: "30" }, "Sleep: 30 min"),
      el("option", { value: "45" }, "Sleep: 45 min"),
      el("option", { value: "-1" }, "Sleep: End of section"),
    );
    const sleepLeftEl = el("span", { class: "rd-tts-sleepleft", "aria-live": "off" }, "");
    sleepSel.addEventListener("change", () => this._applyTtsSleep(Number(sleepSel.value) || 0));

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
      this._clearTtsSleep();
      this._stopReadAloud();
      this._ttsBar.hidden = true;
    } }, "×");
    this._ttsUi = { playBtn, statusEl, voiceSel, sleepSel, sleepLeftEl, captionEl };
    this._ttsBar = el("div", { class: "rd-tts-bar", role: "region", "aria-label": "Read aloud player" },
      playBtn, prevBtn, nextBtn, speedSel, voiceSel, sleepSel, sleepLeftEl, autoLbl, statusEl, closeBtn, captionEl,
    );
    this._ttsBar.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        this._clearTtsSleep();
        this._stopReadAloud();
        this._ttsBar.hidden = true;
      }
    });
    this.root.append(this._ttsBar);
  }

  _clearTtsSleep() {
    if (!this._ttsState) return;
    if (this._ttsState.sleepTimer) {
      clearInterval(this._ttsState.sleepTimer);
      this._ttsState.sleepTimer = null;
    }
    this._ttsState.sleepMode = 0;
    this._ttsState.sleepEndsAt = 0;
    if (this._ttsUi?.sleepSel) this._ttsUi.sleepSel.value = "0";
    if (this._ttsUi?.sleepLeftEl) this._ttsUi.sleepLeftEl.textContent = "";
  }

  _applyTtsSleep(mode) {
    if (!this._ttsState) return;
    this._clearTtsSleep();
    if (!mode) return;
    this._ttsState.sleepMode = mode;
    if (this._ttsUi?.sleepSel) this._ttsUi.sleepSel.value = String(mode);
    if (mode === -1) {
      if (this._ttsUi?.sleepLeftEl) this._ttsUi.sleepLeftEl.textContent = "1 sec.";
      return;
    }
    this._ttsState.sleepEndsAt = Date.now() + mode * 60000;
    const tick = () => {
      if (!this._ttsState || !this._ttsState.sleepEndsAt) return;
      const remSec = Math.max(0, Math.ceil((this._ttsState.sleepEndsAt - Date.now()) / 1000));
      const mm = String(Math.floor(remSec / 60)).padStart(2, "0");
      const ss = String(remSec % 60).padStart(2, "0");
      if (this._ttsUi?.sleepLeftEl) this._ttsUi.sleepLeftEl.textContent = `${mm}:${ss}`;
      if (remSec <= 0) {
        this._clearTtsSleep();
        this._stopReadAloud();
        this.toast?.("Sleep timer paused playback.");
      }
    };
    tick();
    this._ttsState.sleepTimer = setInterval(tick, 1000);
  }

  _applyTtsStatus(st) {
    if (!this._ttsState || !this._ttsUi) return;
    this._ttsState.useKokoro = st.preferred === "kokoro";
    this._ttsState.hasServerTts = Boolean(st.kokoro || st.os_native);
    const rawVoices = Array.isArray(st.voices) ? st.voices : [];
    const normVoices = rawVoices
      .map((v) => (typeof v === "string"
        ? { id: v, label: v }
        : { id: String(v?.id || ""), label: String(v?.label || v?.id || "") }))
      .filter((v) => v.id);
    if (normVoices.length) {
      this._ttsUi.voiceSel.replaceChildren(
        ...normVoices.map((v) => el("option", { value: v.id }, v.label)),
      );
      if (normVoices.some((v) => v.id === this._ttsState.voice)) {
        this._ttsUi.voiceSel.value = this._ttsState.voice;
      } else {
        this._ttsState.voice = normVoices[0].id;
        this._ttsUi.voiceSel.value = normVoices[0].id;
      }
    }
    this._ttsUi.voiceSel.hidden = !(this._ttsState.useKokoro && normVoices.length);
  }

  toggleReadAloud() {
    if (!this.doc) return;
    if (this._ttsBar && !this._ttsBar.hidden) {
      this._clearTtsSleep();
      this._stopReadAloud();
      this._ttsBar.hidden = true;
      return;
    }
    this._ensureTtsBar();
    this._ttsState.ebookMode = !!(this.ebookStage && !this.ebookStage.hidden && this._ebState?.active);
    this._ttsBar.hidden = false;
    this._loadTtsStatus().then((st) => {
      this._applyTtsStatus(st);
    }).finally(() => {
      if (this._ttsBar && !this._ttsBar.hidden) {
        if (this._ttsState.ebookMode && typeof this._ebReadAloudFrom === "function") this._ebReadAloudFrom(0);
        else this._startReadAloud();
      }
    });
  }

  speakEbookText(sentences, startIdx = 0) {
    const clean = (sentences || []).map((s) => String(s || "").trim()).filter(Boolean);
    if (!clean.length) return;
    this._ensureTtsBar();
    this._stopReadAloud();
    this._ttsBar.hidden = false;
    this._ttsState.ebookMode = true;
    this._ttsState.sentences = clean;
    this._ttsState.idx = Math.max(0, Math.min(clean.length - 1, Number(startIdx) || 0));
    this._ttsState.page = (this._ebState?.chapterIdx || 0) + 1;
    this._ttsState.playing = true;
    if (this._ttsUi) this._ttsUi.playBtn.textContent = "Pause";
    this._loadTtsStatus().then((st) => this._applyTtsStatus(st)).finally(() => {
      if (this._ttsState?.playing) this._speakCurrent();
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
    const unit = this._ttsState.ebookMode ? "Ch." : "Page";
    this._ttsUi.statusEl.textContent = n
      ? `${tag}${unit} ${this._ttsState.page} · ${this._ttsState.idx + 1}/${n}`
      : `${unit} ${this._ttsState.page} · No text`;
    if (this._ttsUi.captionEl) {
      const cur = n ? String(this._ttsState.sentences[this._ttsState.idx] || "").trim() : "";
      this._ttsUi.captionEl.textContent = cur;
      this._ttsUi.captionEl.title = cur;
    }
  }

  async _startReadAloud() {
    if (!this.doc || !this._ttsState) return;
    const pageNum = this.currentPage || 1;
    this._ttsState.ebookMode = false;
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
      if (this._ttsState.sleepMode === -1) {
        this._clearTtsSleep();
        this._stopReadAloud();
        this.toast?.("Sleep timer paused at end of section.");
        return;
      }
      if (this._ttsState.ebookMode && this._ebState?.active) {
        const totalCh = this._ebState.book?.chapters?.length || 1;
        if (this._ttsState.autoTurn && this._ebState.chapterIdx + 1 < totalCh && typeof this._ebGoChapter === "function") {
          Promise.resolve(this._ebGoChapter(this._ebState.chapterIdx + 1)).then(() => {
            if (this._ttsState?.playing && typeof this._ebReadAloudFrom === "function") {
              setTimeout(() => this._ebReadAloudFrom(0), 120);
            }
          });
          return;
        }
        this._stopReadAloud();
        return;
      }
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

    const canServer = this._ttsState.useKokoro || this._ttsState.hasServerTts;
    const hasWebSpeech = typeof window.speechSynthesis !== "undefined" && typeof SpeechSynthesisUtterance !== "undefined";
    if (this._ttsState.useKokoro || (!hasWebSpeech && canServer)) {
      speakViaServer().catch(() => {
        if (hasWebSpeech && this._ttsState?.playing) {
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
    } else if (hasWebSpeech) {
      const utt = new SpeechSynthesisUtterance(text);
      utt.rate = this._ttsState.speed || 1.0;
      utt.onend = advance;
      utt.onerror = () => this._stopReadAloud();
      window.speechSynthesis.speak(utt);
    } else {
      this._stopReadAloud();
      if (this._ttsUi?.statusEl) this._ttsUi.statusEl.textContent = "Speech engine unavailable";
      this.toast?.("No offline speech engine installed on this system.");
    }
  }
};
