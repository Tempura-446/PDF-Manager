# ZPDF

**A 100% offline document, book, and manga studio for Windows, macOS, Linux, and Android.**

ZPDF replaces bloated, subscription-locked PDF suites with a single fast, local-first toolkit. It runs four ways — as a **desktop app**, a **native Android app & Wi-Fi companion**, a **command-line tool** (`zpdf` / `pdfm`), or a **Python library** — with **zero telemetry, zero cloud uploads, and zero accounts**.

> Looking for ready-to-run installers? Download the latest builds for Windows, macOS, Linux, and Android from [**ZPDF-releases**](https://github.com/Tempura-446/ZPDF-releases/releases/latest).

---

## Quick Install

### Desktop & Mobile Installers (Recommended)

| Platform | Recommended Build | Notes |
| --- | --- | --- |
| **Windows (x64)** | `ZPDF-<ver>-windows-standalone.zip` *(or `windows.zip` source installer)* | Unzip and run `ZPDF.exe`, or run `Install ZPDF.cmd` for Start Menu, "Open with", and File Explorer right-click integration. |
| **macOS** | `ZPDF-<ver>-macos.dmg` | Drag **ZPDF.app** to Applications. Because builds are unsigned, run `xattr -cr /Applications/ZPDF.app` on first launch if Gatekeeper warns. |
| **Linux (x86_64)** | `zpdf_<ver>_amd64.deb` *(or `linux.zip`)* | Install with `sudo apt install ./zpdf_<ver>_amd64.deb`, or unzip and run `./ZPDF`. |
| **Android (8.0+)** | `ZPDF-<ver>-android.apk` | R8-optimized standalone offline studio + Desktop Wi-Fi Companion. |

Every published artifact ships with a matching `.sha256` checksum, and both the Desktop and Android in-app updaters verify SHA-256 hashes over HTTPS before installing.

### From Source (Python 3.10+)

```bash
pip install -e ".[all]"      # Desktop window, built-in OCR, and Tesseract/OCRmyPDF glue
pip install -e ".[app,ocr]"  # Desktop window + built-in RapidOCR
pip install -e ".[app]"      # Desktop window only (smallest install)
pip install -e .             # CLI + library + browser UI
```

On Linux, the native desktop window also uses `pip install "pywebview[qt]"` (or GTK); without it, ZPDF automatically opens in your browser. Launch anytime with **`pdfm-app`** or **`zpdf gui`**.

---

## What ZPDF Does

### 1. Universal Reader & Visual Bookshelf (30+ Formats)
ZPDF opens and processes **PDF**, **EPUB** (with chapter bookmarks), **CBZ / CBR** comics & manga, **Office** (`.docx`, `.xlsx`, `.pptx`, `.odt`, `.rtf`), **Web / Text / Code** (`.md`, `.html`, `.txt`, `.csv`, `.json`), **Images** (`.png`, `.jpg`, `.webp`, `.tiff`, `.bmp`, `.gif`, `.heic`, `.svg`), and **CAD** (`.dxf`, `.dwg`).

- **Built for huge files:** Streams PDFs over 4 MB on demand and pairs `pdf.js` with a fast **PDFium** page view (high-DPI zoom, background prefetch, pooled doc handles, idle RAM trimming) and fast **1-Click Print**.
- **Visual Bookshelf & Instant Search:** Lazy-loaded cover-art grid (`IntersectionObserver` + LRU object-URL cache) with reading progress sync, Favorites, tags, offline auto-tagging, **SQLite WAL FTS5** library search, and an in-memory **trigram index** for instant document search.
- **Tailored reading modes:** Continuous scroll, two-page & true **RTL manga spreads**, Light / Smart Night / Warm Sepia / E-Ink themes, split-screen revision overlay, and saved Workspace Sessions.

### 2. True Editing, Fillable Forms, Signing & Permanent Redaction
Everything you edit stays local and writes standard, interoperable PDF structures:

- **In-place text & image editing:** Rewrite lines or reflow entire paragraphs while preserving document fonts, bold/italic styles, links, and justification. Supports `require_permanent=True` and `verify_visual=True` (with `FPDF_PageToDevice` projection across rotated pages and non-zero MediaBox/CropBox origins).
- **AcroForms & markup:** Auto-detect fields on printed or scanned forms, fill and flatten AcroForms (with JavaScript calculation/formatting support), add highlights, sticky notes, callouts, revision clouds, custom stamps, and XFDF comment import/export.
- **Permanent redaction:** `redact` removes underlying text operators from content streams, Form XObjects, annotations, bookmarks, form fields, and structure trees — then runs a post-write verification audit (`still_in`) so nothing redacted leaks.
- **Cryptography & Digital IDs:** AES-256 encryption, certificate encryption, and **pyHanko** `.pfx`/`.p12` signing with signature verification and tamper-evident audit logs.

### 3. Native Android App & Multi-PC Wi-Fi Companion
The Android app works **100% standalone offline** — no PC required — and doubles as an instant Wi-Fi companion for ZPDF Desktop:

- **Hybrid Neural Document Scanner:** Uses **Google ML Kit On-Device Document Scanner** (AI edge detection, Auto-Snap, shadow & finger removal) with an automatic **CameraX zero-GMS fallback** featuring live edge tracking and a 2.5× corner magnifier loupe.
- **Offline Mobile Studio:** Light and dark like the phone, in English, German, Spanish, French and Chinese. Native Material 3 reader (Light / Sepia / Night / Black pages, Auto-Crop, offline Full-Text Search, nested TOC, native Android **PrintManager** printing), interactive **AcroForm filling & saved signatures**, permanent ink/highlighter/stamps, **on-device ML Kit OCR**, permanent black-box redaction, diagonal watermarking, page organizer, compress/protect/merge/split, and offline Read Out Loud.
- **QR Multi-PC Companion:** In ZPDF on your computer open **Connect Phone** and turn on *Allow phones on this Wi-Fi* (or start it with `zpdf gui --lan`). Scan your computer's QR code in-app (or discover it automatically on Wi-Fi via UDP `48765`) to pair **unlimited computers**, switch active PCs in one tap, sync reading progress two-way, pull open Desktop tabs or Bookshelf books offline, and auto-beam fresh phone scans straight into a live Desktop tab.

### 4. Offline OCR, Translation, Local AI & Neural Audio
Every AI and OCR engine is optional, local-first, and isolated so missing packages or offline environments degrade gracefully instead of crashing:

- **Built-in PP-OCRv6 (50 languages):** Standard OCR runs the PP-OCRv6 Small models built into RapidOCR (nothing to download); Best downloads PP-OCRv6 Medium once, and Russian, Arabic, Korean, Thai, Greek, Hindi and other scripts use their own PP-OCRv5 readers (plus optional Tesseract / OCRmyPDF). It auto-straightens crooked scans, detects multi-column layouts, and includes an in-place **Check OCR** typo editor.
- **Manga & Book Translation Studio:** Offline Apache-2.0 **MADLAD-400**, **OPUS-MT**, or your own local LLM — paired with the pure-ONNX **Manga AI Pack** (RT-DETR v2 bubble detector, Japanese `manga-ocr`, LaMa-Manga inpainting), **Live Manga Lens (`Shift+T`)**, and batch volume translation.
- **Local AI Assistant & Study Tools:** Optional **Ollama / LM Studio / BYOK** integration for *Ask this PDF* & *Ask Your Bookshelf* RAG with clickable `[Book · p. N]` citations, Vision-LLM OCR, **Smart Redline** contract diffs, **Anki** flashcard & Study Guide export, Obsidian/Notion Knowledge Bundles, and Receipt/Invoice → Excel extraction.
- **Neural Read-Aloud & Audiobooks:** Floating in-Reader player with **Kokoro-82M ONNX** voices (automatic fallback to native OS speech synthesis) and offline `.wav` audiobook export.

### 5. Press-Room Preflight, CAD Blueprints & Automation
- **CMYK & Print:** Pure-Python PDF/X-1a & PDF/X-4 preflight, C/M/Y/K plate separation, TAC ink heatmap, booklet imposition, PDF/A, and PDF/UA accessibility checks.
- **CAD & Blueprints:** Native **PDF ↔ DXF**, vector line-snapping measurement (length, area, cut-outs, perimeter, counts, angles), and calibrated drawing scales.
- **Automation:** Multi-step **Recipes**, background **Watch Folders** (with Windows tray mode), Smart Auto-Filing, and Windows File Explorer right-click actions.

---

## Privacy, Security & Reliability

ZPDF is engineered to keep your documents strictly on your hardware:

- **Zero Telemetry:** Nothing about you or your files is ever sent anywhere. Run `pdfm privacy` (or open **Settings → Privacy**) to inspect every network call ZPDF can make and clear local history.
- **Hardened Security Boundaries:** Loopback-only privilege separation on Desktop admin routes in LAN mode, strict `Host` + bound-port binding, rate-limited private-LAN UDP discovery, strict CSP + `X-Frame-Options: DENY` on local WebViews, origin-pinned Android WebView & private-LAN-only QR pairing with confirmation dialogs, and HTTPS + GitHub host-allowlisted, SHA-256-verified auto-updaters. See [**SECURITY.md**](SECURITY.md) for the full threat model.
- **Engine Health Diagnostics:** Query `pdfmanager.doctor.health_report()` (or loopback-only `GET /api/health`) for a zero-network report of every installed PDF, OCR, ONNX, TTS, CAD, and Office backend.

---

## Command Line & Python Library

Every core operation is scriptable from the terminal (`zpdf` or `pdfm`):

```bash
# Desktop app & LAN companion
zpdf gui                         # Launch desktop window (loopback-only)
zpdf gui --lan                   # Enable opt-in Wi-Fi Companion & QR pairing
zpdf view report.pdf             # Open directly in the reader

# Everyday PDF operations
zpdf merge a.pdf b.pdf -o combined.pdf
zpdf split book.pdf -o chapters/ --ranges 1-10 11-
zpdf compress scan.pdf -o small.pdf --level high
zpdf ocr scan.pdf -o searchable.pdf
zpdf redact contract.pdf -o clean.pdf --text "Jane Doe" --find ssn --find emails --clean-hidden
zpdf sign-cert agreement.pdf -o signed.pdf --pfx id.pfx --reason "Approved"
```

And directly from Python:

```python
from pdfmanager import core, doctor, organize

core.merge(["a.pdf", ("b.pdf", "1-3")], "out.pdf")
core.compress("scan.pdf", "small.pdf", level="high")
core.split("book.pdf", "chapters", ranges=["1-10", "11-"])
organize.organize("inbox", by="author", dest="library", move=True, duplicates="skip")
print(doctor.health_report()["core_engines"])
```

---

## Testing & Verification

```bash
pip install -e ".[test]"
pytest                                        # Full unit & integration suite
pytest tests/test_security_audit.py           # Adversarial LAN, WebView & installer checks
pytest tests/test_resilience_and_glue.py      # Messy-document torture & AI/OCR isolation tests
pytest tests/test_privacy.py                  # Enforces zero-telemetry & network-call inventory
pytest --perf                                 # Memory & streaming performance limits
```

CI runs across **Ubuntu (Python 3.10 & 3.13)**, **macOS**, **Windows**, **Playwright Chromium Browser E2E**, **OCR/PDF-A/Office**, **CodeQL**, **Android JVM Unit Tests**, and **signed R8 Android APK/AAB** builds on every pull request.

---

## Releasing

Releases are built and published via GitHub Actions (**Publish release** → `packaging/release.py` → `build-app.yml`) to [**ZPDF-releases**](https://github.com/Tempura-446/ZPDF-releases/releases), producing 14 platform artifacts and `.sha256` checksums from the version in `pdfmanager/__init__.py` and release notes in `CHANGELOG.md`.

## Licence

ZPDF's source code is public so you can inspect and audit it, but it is not open source. It is licensed under the [**PolyForm Internal Use License 1.0.0**](https://polyformproject.org/licenses/internal-use/1.0.0) with an added permission for personal use: you may use and modify it at home or at work for your own use, but not redistribute it, publish your own builds, or sell it. See [LICENSE](LICENSE) for full terms, [TRADEMARKS.md](TRADEMARKS.md) for branding rules, and [SECURITY.md](SECURITY.md) for vulnerability reporting.
