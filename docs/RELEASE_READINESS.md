# ZPDF Phase 6 — Competitive Analysis & Release-Readiness Assessment

*Last updated: 2026-12-05 (ZPDF `3.0.0`, after Android native `PrintManager` & Kotlin modularization, Desktop UI/UX polish, JS/Python monolith modularization, Bookshelf FTS5 WAL & memory optimizations, and Playwright Chromium E2E CI)*

This document summarizes ZPDF's verified capabilities against major PDF editors, its packaging and dependency-license posture, honest release-readiness classification, and evidence-backed product differentiators.

---

## 1. Competitive Feature Comparison Matrix (Q-001)

Capability statuses for ZPDF are verified directly against the source tree (`pdfmanager/` and `mobile/android/`). Competitor columns reflect documented, publicly available product capabilities (marked *Not verified* where version-dependent behavior was not directly tested).

| Feature | ZPDF (`3.0.0`) | Adobe Acrobat Pro | Foxit PDF Editor | PDF24 | Stirling PDF | PDFgear | ZPDF Gap | User Impact | Complexity | Priority |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **PDF viewing & navigation** | Fully implemented (tabbed `pdf.js` reader + C++ PDFium Turbo Render, split view w/ sync scroll, live bilingual reading, Light/Night/Sepia/E-Ink themes, Workspace Sessions, fast OffscreenCanvas JPEG print engine) | Fully implemented | Fully implemented | Partially implemented (basic viewer) | Partially implemented (web viewer) | Fully implemented | Minor (no 3D/multimedia playback) | Low | Medium | Low |
| **Text editing & reflow** | Implemented with limitations (line & paragraph reflow, `require_permanent`, `verify_visual`) | Fully implemented | Fully implemented | Missing / limited | Missing | Partially implemented | Complex multi-column / exotic font subsetting still falls back or warns | Medium | High | Medium |
| **Image editing** | Partially implemented (extract, downsample, scan-layer compression, visual + keyboard crop, insert) | Fully implemented | Fully implemented | Partially implemented | Partially implemented | Partially implemented | No in-place raster brush/pixel editor | Low | High | Low |
| **Page organization** | Fully implemented (reorder, extract, delete, insert blank, rotate, reverse, crop, auto-trim, booklet, n-up) | Fully implemented | Fully implemented | Fully implemented | Fully implemented | Fully implemented | None | — | — | — |
| **Merging & splitting** | Fully implemented (merge, interleave, split by range/size/bookmark) | Fully implemented | Fully implemented | Fully implemented | Fully implemented | Fully implemented | None | — | — | — |
| **OCR** | Fully implemented (built-in PP-OCR/ONNX + optional Tesseract/OCRmyPDF, auto-deskew, tables, Check OCR UI, Android on-device ML Kit OCR) | Fully implemented | Fully implemented | Implemented (Tesseract) | Implemented (Tesseract) | Partially implemented | Built-in language packs require 1-time download for non-Latin/CJK scripts | Low | Low | Low |
| **Search & indexing** | Fully implemented (in-reader & C++ PDFium search + SQLite WAL FTS5 Bookshelf full-text & RAG search + lazy cover-art thumbnails) | Fully implemented | Fully implemented | Missing | Missing | Partially implemented | Semantic ranking currently English-focused (Chinese word-matched) | Low | Medium | Low |
| **Permanent redaction** | Fully implemented (content-stream & Form XObject removal, coordinate scrubbing, streaming raster fallback, post-write verification, keyboard-accessible marks) | Fully implemented | Fully implemented | Implemented with limitations (raster) | Implemented with limitations | Partially implemented | Raster fallback required for text inside embedded images | Low | High | Low |
| **Digital signatures** | Fully implemented (`pyhanko` PFX/P12 signing, DocMDP/FieldMDP, TSA timestamps, verification, Windows cert store) | Fully implemented | Fully implemented | Partially implemented | Partially implemented | Partially implemented | Hardware HSM/PKCS#11 tokens not yet integrated | Medium | High | Medium |
| **Encryption & protection** | Fully implemented (AES-256/128, owner permissions, certificate encryption `forpeople.py`, password retention) | Fully implemented | Fully implemented | Fully implemented | Fully implemented | Fully implemented | None | — | — | — |
| **PDF comparison** | Fully implemented (multi-signal digital+scanned alignment, confidence scores, aspect-preserving diff PDF + interactive side-by-side Reader split-view diff highlights & change jumper) | Fully implemented | Fully implemented | Partially implemented | Partially implemented | Missing / limited | None | — | — | — |
| **Interactive forms** | Fully implemented (auto-detect fields, authoring, calculations, FDF/XFDF data import/export, flatten, Android form filling) | Fully implemented | Fully implemented | Partially implemented | Missing | Partially implemented | No XFA dynamic forms or barcode fields | Low | High | Low |
| **Annotations & markups** | Fully implemented (highlights, notes, stamps, CAD-adjacent drawing & measuring tools, comment export, Android ink/stamps) | Fully implemented | Fully implemented | Partially implemented | Partially implemented | Fully implemented | No real-time cloud co-authoring | Low | High | Low |
| **Attachments** | Fully implemented (GUI attach/remove/save in Reader with Undo/Redo, CLI extract with path-traversal/symlink hardening, inspect) | Fully implemented | Fully implemented | Partially implemented | Partially implemented | Partially implemented | None | — | — | — |
| **Batch processing & automation** | Fully implemented (`zpdf`/`pdfm` CLI, multi-file GUI, saved Recipes, Watch folders, Smart filing rules, `core.batch_run` with thread & process-pool modes) | Fully implemented (Action Wizard) | Fully implemented | Partially implemented | Fully implemented (API/pipelines) | Partially implemented | None | — | — | — |
| **Document conversion & translation** | Fully implemented (PDF ↔ Word/Excel/PPTX/HTML/Markdown/CBZ/Images/DXF, PDF/A convert & check, offline Apache-2.0 MADLAD-400 + OPUS-MT + Manga AI Pack + Smart AI translation with `bilingual-pages` book mode & live Reader pane) | Fully implemented | Fully implemented | Fully implemented | Fully implemented | Fully implemented | Office → PDF relies on local Word or LibreOffice | Low | High | Low |
| **PDF Accessibility (PDF/UA)** | Fully implemented (auto-tagging + Acrobat-like accessibility checker in `pdfmanager/accessibility/`) | Fully implemented | Fully implemented | Missing | Missing | Missing | App GUI has ARIA/keyboard/focus-visible support and automated Playwright E2E checks, but has not undergone formal third-party WCAG 2.1 AA audit | Medium | Medium | Medium |
| **Collaboration (cloud)** | Not applicable (local-first / offline by design; multi-PC Wi-Fi QR companion on Android) | Fully implemented | Fully implemented | Missing | Self-hosted web | Limited | Intentional privacy design | — | — | — |
| **Platform compatibility** | Windows (installer + tray + Explorer), Linux (`.deb`/`.zip`), macOS (`.dmg`/`.zip`), Android (`APK` standalone + `PrintManager`), Python 3.10+ | Win / macOS | Win / macOS | Win / Web | Docker / Web | Win / macOS / iOS | Windows & macOS binaries not yet code-signed / notarized; iOS set aside | **High** | Low (ops/cert) | **Release Blocker** |

---

## 2. Packaging, Dependencies & Licensing Audit (Q-008)

- **Project license:** PolyForm Internal Use License 1.0.0 with a personal-use permission (`LICENSE`). Source is public for inspection and internal/personal use, not OSI open source. Do not change without explicit owner authorization.
- **Core dependencies (`pyproject.toml` & `requirements.txt`):**
  `pypdf>=7.0`, `reportlab>=4.0`, `Pillow>=9.0`, `numpy>=1.24`, `cryptography>=43`, `pypdfium2>=4.0`, `pikepdf>=8`, `pyhanko>=0.34`, `pdfplumber>=0.11`, `openpyxl>=3.1`, `ezdxf>=1.3`.
- **Optional extras:**
  - `app`: `pywebview>=5`, `pythonnet>=3.0` (Windows)
  - `ocr`: `rapidocr>=3.10`, `onnxruntime>=1.17`
  - `translate`: `ctranslate2>=4.0`, `sentencepiece>=0.2` (commercial-safe Apache-2.0 MADLAD-400 + CC-BY-4.0/Apache-2.0 OPUS-MT)
  - `tesseract`: `ocrmypdf>=15`
- **CLI Entrypoints:** `pdfm`, `zpdf`, and `pdfm-app` (`pyproject.toml`).
- **Third-party notices (`pdfmanager/notices.py`):** Dynamically collects installed package licenses across core + `("app", "ocr", "translate")` extras plus bundled `pdf.js`, fonts, and glyphless OCR font notices.
- **Supported Python & CI Verification:** Python 3.10+ verified via GitHub Actions across `ubuntu-latest` (3.10 & 3.13), `windows-latest`, `macos-latest`, **OCR/PDF-A/Office**, **Android JVM/Robolectric (`android-unit-tests`)**, and headless Chromium **Browser E2E (`browser-e2e`)**, producing **14 release artifacts + `.sha256` checksums** via `release.yml` → `build-app.yml`.

---

## 3. Accessibility Scope & Honest Limitations (Q-005)

**Implemented in the GUI (`pdfmanager/gui.html`, `pdfmanager/static/app.css`, `pdfmanager/static/reader.css`, `pdfmanager/static/reader.js`):**
- Skip-to-main-content link (`#skip-link`), semantic landmarks (`<nav>`, `<main>`, `<dialog>`), and responsive tablet breakpoints (`761px–980px`).
- ARIA live regions (`role="alert"`, `role="status"`, `aria-live="polite"`), progress bars (`role="progressbar"`), categorized Reader overflow menus, and ARIA arrow-key navigation across Reader menus and tabs.
- Keyboard command palette (`Ctrl+K` / `/`), keyboard shortcuts help dialog (`#keys-dialog`), keyboard nudge/resize for visual crop (`cropmode.js`), redaction marks (`annotate.js`), and `RegionEditor` (`regions.js`), plus high-contrast `:focus-visible` indicators across Home, Preflight, TTS, Manga Lens, and Turbo panels.
- Automatic `prefers-color-scheme: dark` and `prefers-reduced-motion: reduce` support (verified end-to-end in Playwright Chromium).

**Documented limitations:**
- ZPDF has **not** undergone a formal third-party WCAG 2.1 AA audit with NVDA/JAWS/VoiceOver.
- Freehand drawing and interactive form-field placement remain pointer-centric; numeric/CLI equivalents exist for crop, redact, rotate, and text edit.

---

## 4. Release-Readiness Classification (Section 14)

| Severity | Item | Status / Notes |
| --- | --- | --- |
| **Release Blocker** (for public mass distribution) | Windows Authenticode code signing & macOS Developer ID notarization | Unsigned installers trigger SmartScreen / Gatekeeper warnings; documented in `README.md` and `SECURITY.md`. |
| **High Priority** | Owner release-signing key setup for `relsign.py` | Verification code is complete; requires owner Ed25519 key provisioning in GitHub Actions secrets. |
| **Medium Priority** | Formal screen-reader pass (NVDA / VoiceOver) on dialogs and Reader toolbars | ARIA markup, focus rings, and Playwright E2E checks exist; real assistive-tech QA pass still needed before claiming WCAG compliance. |
| **Low Priority** | PKCS#11 / hardware token signing support in `certsign.py` | PFX/P12 and Windows certificate store cover most users; smart-card tokens remain a future enterprise need. |
| **Future Enhancement** | Windows Explorer thumbnail shell extension COM DLL & iOS build | Deferred pending code-signing / App Store provisioning. |

---

## 5. Evidence-Backed Differentiators (Q-009)

1. **Verifiable Offline-First Privacy & Permanent Redaction:** Unlike cloud-backed tools, every core workflow (OCR, SQLite WAL FTS5 Bookshelf search, offline Apache-2.0 MADLAD-400 PDF translation, interactive diff viewer, permanent content-stream redaction with post-write verification) runs 100% locally with zero telemetry.
2. **Technical Drawing, Press Preflight & CAD Workflows (`dxf.py`, `measuring.py`, `preflight.py`, `turborender.py`):** Native PDF ↔ DXF conversion, calibrated measuring/takeoff tools, CMYK PDF/X preflight + plate separations, and PDFium C++ Turbo Native Render differentiate ZPDF strongly from consumer editors at zero subscription cost.
3. **Full-Stack Desktop + Android + CLI Parity:** The same modular engine powers the Desktop app (`pdfm-app`), `zpdf`/`pdfm` CLI, multi-step Recipes, background Watch folders, and standalone Android PDF reader/editor/scanner (`PdfPrintDocumentAdapter`, ML Kit OCR, Multi-PC Wi-Fi Companion).
