# Engine Refresh — Track 3 Research Report: Translation, Manga AI & Neural TTS

*2026-12-22 · Prepared per [2026-12-19-engine-refresh-design.md](../specs/2026-12-19-engine-refresh-design.md)*

## Decision Gate Criteria (from Design Spec)

Every candidate is evaluated against ZPDF's non-negotiable constraints:
1. **Permissive license only**: Apache-2.0, MIT, BSD, or equivalent (no CC-BY-NC, no Gemma Terms of Use, no OpenRAIL-M, no revenue-capped licenses).
2. **100% offline & CPU-viable**: Must run acceptably on a standard laptop CPU without a discrete GPU or cloud API.
3. **Measurable win**: Do not swap unless quality, speed, or footprint is clearly better than the current engine.

---

## 1. Offline Translation

### Current Stack (`pdfmanager/i18n.py`, `pdfmanager/translate/engines.py`)
- **Primary universal**: **MADLAD-400** (3B / 7B / 10.7B, CTranslate2 int8, **Apache-2.0**, 400+ languages).
- **Lightweight pair packs**: **Helsinki-NLP OPUS-MT** (`ct2fast-opus-mt-*`, CTranslate2 int8, **CC-BY-4.0 / Apache-2.0**, ~45–80 MB per direction).
- **Optional BYOK / local LLM**: Any OpenAI-compatible loopback endpoint (Ollama / LM Studio).

### Candidates Compared

| Candidate | License | Size (Quantized) | CPU Speed | Quality / Notes | Verdict |
|---|---|---|---|---|---|
| **MADLAD-400 3B (current)** | Apache-2.0 | ~1.9 GB (CT2 int8) | Fast (CTranslate2) | 400+ languages, deterministic, zero hallucination | **Keep as default** |
| **OPUS-MT pairs (current)** | CC-BY-4.0 / Apache-2.0 | ~50–80 MB / pair | Very fast (CT2) | Best footprint for common EN↔ES/FR/DE/etc. | **Keep** |
| **Meta NLLB-200 (600M–3.3B)** | CC-BY-NC 4.0 | ~600 MB–3.3 GB | Fast (CT2) | Good 200-lang coverage, **non-commercial license** | **Reject (license)** |
| **Google TranslateGemma** | Gemma Terms of Use | ~2.5–6 GB | Moderate (GGUF) | Strong fluency, **custom non-OSI license** | **Reject (license)** |
| **Tencent Hy-MT2** | Apache-2.0 | ~1.2–4 GB (GGUF) | Moderate (llama.cpp) | Strong CJK↔EN & natural phrasing; requires GGUF runtime | **Optional Ollama/LLM preset** |
| **Qwen3.5-2B / Qwen3-1.7B** | Apache-2.0 | ~1.1–1.5 GB (Q4 GGUF) | Moderate (llama.cpp) | Great context-aware manga/dialogue translation | **Optional Ollama/LLM preset** |

### Recommendation
**No engine swap.** No permissive-licensed CTranslate2 model has superseded MADLAD-400 for 400-language offline CPU document translation. Keep MADLAD-400 + OPUS-MT as the built-in offline engines, and document **Hy-MT2** / **Qwen3.5-2B** (both Apache-2.0) as recommended local Ollama models for dialogue-heavy or manga translation.

---

## 2. Manga AI Pipeline

### Current Stack (`pdfmanager/translate/manga_ai.py`)
- **Bubble & text detector**: `ogkalu/comic-text-and-bubble-detector` `detector-v4-s_int8.onnx` (RT-DETR v2, **11 MB**, **Apache-2.0**).
- **Text recognizer (OCR)**: `genshiai-daichi/baberu-ocr` v1.2 (`vision_int4.onnx` + `decoder_*_int8.onnx`, **122 MB**, **Apache-2.0**, multilingual ja/zh/en).
- **Neural inpainter**: `Liiesl/lama-manga-onnx-quant` `lama-manga_int8.onnx` (**60 MB**, **Apache-2.0**).
- **Total pack**: ~193 MB ONNX, zero PyTorch dependency, runs on ZPDF's existing ONNX Runtime.

### Candidates Compared

| Stage | Candidate | License | Size | CPU Viability | Notes | Verdict |
|---|---|---|---|---|---|---|
| Detector | **RT-DETR v2 v4-s int8 (current)** | Apache-2.0 | 11 MB | Fast on CPU | Separates `bubble`, `text_bubble`, `text_free` | **Keep** |
| OCR | **Baberu OCR v1.2 (current)** | Apache-2.0 | 122 MB | Fast (int4/int8 ONNX) | Covers Japanese, Chinese, and English in one pack | **Keep** |
| OCR | **Manga-OCR (2025 fine-tune ONNX)** | Apache-2.0 | ~140 MB | Moderate on CPU | Japanese-only specialist (strong on dense furigana) | **Optional JP-only fallback** |
| OCR | **Qwen2-VL / Qwen3-VL GGUF** | Apache-2.0 | 1.5–4 GB+ | Slow on CPU | High accuracy on stylized SFX, too heavy for default | **Reject for default** |
| Inpaint | **LaMa-Manga int8 (current)** | Apache-2.0 | 60 MB | Fast on CPU | Rebuilds screentones/art cleanly at page resolution | **Keep** |
| Inpaint | **FLUX / Qwen-Image / Diffusion** | Apache-2.0 / various | 4–12 GB+ | GPU-only | Violates CPU-first anti-goal | **Reject (GPU-only)** |

### Recommendation
**Keep the current Manga AI ONNX stack.** ZPDF is already running the best-in-class 2026 permissive CPU-ONNX combination (~193 MB total). Only consider adding `manga-ocr` ONNX as an opt-in Japanese specialist if users report furigana edge cases on vertical JP manga.

---

## 3. Offline Neural TTS

### Current Stack (`pdfmanager/tts.py`)
- **Primary neural**: **Kokoro-82M ONNX** (`kokoro-v1.0.onnx` ~310 MB fp32 + `voices-v1.0.bin`, **Apache-2.0**, `kokoro_onnx`).
- **Fallbacks**: Piper CLI (archived upstream in 2025 under MIT; forks vary) and native OS speech (`SAPI` / `say` / `espeak-ng`).

### Candidates Compared

| Candidate | License | Size | CPU Speed | Quality / Coverage | Verdict |
|---|---|---|---|---|---|
| **Kokoro-82M fp32 ONNX (current)** | Apache-2.0 | ~310 MB + voices | Fast on CPU | Top-tier English narration (MOS ~4.2); thin non-English | **Baseline** |
| **Kokoro-82M int8 ONNX** | Apache-2.0 | ~88–92 MB + voices | Fast on CPU | Same `kokoro_onnx` runtime, **~3.4× smaller** download & RAM | **Recommended quick win** |
| **Phonon 31M (Gradium, Oct 2026)** | Apache-2.0 (EN only) | 64.5 MB (int8) | Streaming (80 ms frames) | Strong English numbers/dates/codes; multilingual 40M models are **CC-BY-NC 4.0** | **Reject for multilingual** |
| **Kitten TTS 2 Mini 82M (Nov 2026)** | Apache-2.0 | 82.7 MB (int8 ONNX) | CPU ONNX (no PyTorch) | 16 languages, 118 voices; very new, limited independent benchmarks | **Watchlist (re-evaluate Q1 2027)** |
| **Kitten TTS 2 (1.7B)** | Revenue-capped ($1M) | >1 GB | Slow on CPU | Non-permissive commercial cap | **Reject (license)** |
| **Supertonic 3 (99M)** | OpenRAIL-M | ~100 MB ONNX | 4.2× RT on CPU | Use restrictions + **archived Sept 2026** | **Reject (license/EOL)** |
| **Qwen3-TTS / Orpheus 3B / Chatterbox** | Apache-2.0 / MIT | 1–6 GB | 0.1–0.2× RT on CPU | High quality & cloning, but **slower than real-time on CPU** | **Reject (GPU-bound)** |

### Recommendation
1. **Keep Kokoro-82M ONNX** as the default neural TTS engine.
2. **Best near-term upgrade (owner approval needed)**: Offer/switch to **Kokoro-82M int8 ONNX** (`kokoro-v1.0.int8.onnx`, ~90 MB vs ~310 MB, Apache-2.0) after a quick listening check on English narration and numbers.
3. **Watchlist for multilingual TTS**: Re-benchmark **Kitten TTS 2 Mini (82M int8 ONNX, Apache-2.0, 16 languages)** once independent WER/MOS evaluations settle.

---

## Summary of Track 3 Decisions for Owner Sign-Off

- **Translation**: Keep MADLAD-400 + OPUS-MT. *(No swap needed.)*
- **Manga AI**: Keep RT-DETR v2 (`detector-v4-s_int8`) + Baberu OCR v1.2 + LaMa-Manga int8. *(No swap needed.)*
- **Neural TTS**: Keep Kokoro-82M ONNX; optionally approve moving from fp32 (~310 MB) to **Kokoro-82M int8 ONNX** (~90 MB) in a dedicated follow-up PR.
