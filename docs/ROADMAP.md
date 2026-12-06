# ZPDF Roadmap

Master index of ZPDF's completed, in-progress, and planned feature tracks. Each track links to its detailed plan in [`docs/superpowers/plans/`](superpowers/plans/).

*Last updated: 2026-12-05 (after **ZPDF `v3.0.0`** — Android native printing & modularization, Desktop UI/UX polish, monolith modularization, real-world perf optimizations, and Playwright E2E CI)*

---

## Completed / Shipped

| Track | Status | Plan / Reference |
| --- | --- | --- |
| Built-in OCR engine | Done | [`2026-11-09-builtin-ocr-engine.md`](superpowers/plans/2026-11-09-builtin-ocr-engine.md) |
| Scan compression engine | Done | [`2026-11-10-scan-compression-engine.md`](superpowers/plans/2026-11-10-scan-compression-engine.md) |
| Native (C++) page rendering | Re-introduced via **Turbo Native Render** (PDFium C++ overlay + LRU cache + idle trim) | [`reader-turbo.js`](../pdfmanager/static/reader-turbo.js), [`turborender.py`](../pdfmanager/turborender.py) |
| Interactive form authoring | Shipped in `0.57.0` (Phases 1–4; optional QR barcode field deferred) | [`2026-11-14-form-authoring.md`](superpowers/plans/2026-11-14-form-authoring.md) |
| Drawing tools (CAD-adjacent) | Shipped in `0.57.0` (Phases 1–5; minor Phase 2/2b polish items remain) | [`2026-11-13-drawing-tools.md`](superpowers/plans/2026-11-13-drawing-tools.md) |
| Multi-line paragraph reflow | Shipped in `0.57.0` (Phases 1–5; minor editor-box polish items remain) | [`2026-11-13-paragraph-reflow.md`](superpowers/plans/2026-11-13-paragraph-reflow.md) |
| Markdown & Review Exports | Done (PRs #93, #94) | [`2026-11-18-markdown-and-exports.md`](superpowers/plans/2026-11-18-markdown-and-exports.md) |
| Better OCR (Phases 1–5) | Done (hard pages, Check OCR UI, tables/forms, speed) | [`2026-11-14-ocr-improvements.md`](superpowers/plans/2026-11-14-ocr-improvements.md) |
| Architecture Modularization (Waves 1–3) | Done (split `reader.js` into 4 mixins + `bookshelf-ui.js`; split `reader_routes.py` into 4 route mixins; modularized Android activities into 8 Kotlin files) | `tests/test_v300_milestone.py` |
| Reader Productivity & Print Preflight (Phases 1–3) | Done (split view, visual crop, N-up/poster, print preflight) | [`2026-11-18-reader-productivity.md`](superpowers/plans/2026-11-18-reader-productivity.md) |
| Smart Auto-Rename & Filing Rules (Phases 1–2) | Done (rule-based renaming & routing in Organize & Watch folders) | [`2026-11-18-smart-filing-rules.md`](superpowers/plans/2026-11-18-smart-filing-rules.md) |
| macOS & Linux Builds (Phases 1–3) | Done (`.dmg`/`.zip`, `.deb`/`.zip`, unified 3-OS updater) | [`2026-11-15-macos-linux-builds.md`](superpowers/plans/2026-11-15-macos-linux-builds.md) |
| Hybrid offline translation packs | Shipped in `0.60.3` (bundled `ctranslate2` + `sentencepiece`, hybrid `ZPDF-releases` `langpacks-v1` + Argos catalog) | PR #126, PR #127 |
| Engineering Hardening Phases 1–6 | Shipped in `0.60.4`–`0.61.0` (Redaction security, text editing integrity, compare engine, security/reliability, perf benchmarks, release readiness) | PRs #128–#133, [`RELEASE_READINESS.md`](RELEASE_READINESS.md) |
| Security Phases 5–8 | Shipped in `0.61.0`–`0.61.8` (PAdES/DocMDP/FieldMDP, security profiles & audit log, GPO/ADMX, FIPS, offline updates, process isolation; Authenticode/MSI gated on code-signing) | PR #135, [`2026-11-14-security.md`](superpowers/plans/2026-11-14-security.md) |
| Smart AI + Advanced Offline PDF Translation | Shipped in `0.61.9`–`0.63.0` | PRs #169–#176 |
| Commercial-Safe MADLAD-400 + OPUS-MT Translation Stack | Shipped in `0.63.2`–`0.64.4` | `v0.63.2`–`v0.64.4` |
| Backend Modularization (Wave 2 — P4) | Shipped in `0.65.0` | [`2026-11-24-backend-modularization-wave2.md`](superpowers/plans/2026-11-24-backend-modularization-wave2.md) |
| Reader Diff, Live Bilingual, Attachments GUI & Keyboard Crop | Shipped in `0.66.0` | [`2026-11-24-v066-reader-diff-and-books.md`](superpowers/plans/2026-11-24-v066-reader-diff-and-books.md) |
| Vertical CJK (*Tategaki*) & Manga Studio + Preflight v3 | Shipped in `0.67.0`–`0.71.0` | PRs #186–#192 |
| Reader Comfort, Android App & Local AI RAG (`v0.72.0`–`v2.9.7`) | Shipped across `v0.72.0`–`v2.9.7` (Smart Night / Sepia / E-Ink themes, Workspace Sessions, Check OCR UI, Android standalone reader/scanner + Wi-Fi Companion, Bookshelf RAG & Knowledge Bundles, Fast Print Engine, 31-bug sweep) | `CHANGELOG.md` |
| **ZPDF `v3.0.0` Five-Track Milestone** | **Shipped in `v3.0.0`** (Android native `PrintManager` + Kotlin modularization + JVM/Robolectric tests in CI; Desktop CSS token/focus/menu polish; `reader.js` & `reader_routes.py` modularization; Bookshelf/WAL indexing, memory lifecycle, OCR lock reduction & `zpdf` CLI; Playwright Chromium E2E CI + updated benchmarks) | [`RELEASE_READINESS.md`](RELEASE_READINESS.md), [`PERFORMANCE_REPORT.md`](PERFORMANCE_REPORT.md) |

---

## Deferred / Externally Gated
- **Code-signing-gated Windows & macOS items**: Authenticode signing, MSI enterprise installer, macOS notarization, and Explorer thumbnail COM DLL (`Closer to Windows — Phase 4`, [`2026-11-15-windows-integration.md`](superpowers/plans/2026-11-15-windows-integration.md)) — paused unless a code-signing certificate is adopted.
- **Security Phase 5 owner key setup**: Code complete; release-signing key setup optional.
- **iOS Companion App**: Set aside for now due to distribution/sideloading friction on iOS compared to cross-platform web PWA + native Android.
- **Small Maintenance / Polish Tail**:
  - See [`docs/RELEASE_READINESS.md`](RELEASE_READINESS.md) for the release-readiness classification and competitive matrix.
