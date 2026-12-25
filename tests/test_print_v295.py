# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression tests for v2.9.5 Print GUI accessibility and print engine bug fixes."""

from __future__ import annotations

import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = REPO_ROOT / "pdfmanager" / "static"
ANDROID_SRC = REPO_ROOT / "mobile" / "android" / "app" / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"


def test_print_button_in_reader_toolbar_and_state_wired():
    reader_js = (STATIC / "reader.js").read_text(encoding="utf-8")
    assert 'this.printBtn = b("print", "Print (Ctrl+P)"' in reader_js
    assert "this.findBtn, this.printBtn, this.editBtn, this.annotateBtn" in reader_js
    assert 'this.printBtn.addEventListener("click", () => this.print())' in reader_js
    assert '"Ctrl+P print"' in reader_js

    render_js = (STATIC / "reader-render.js").read_text(encoding="utf-8")
    assert render_js.count("this.printBtn") >= 3


def test_print_engine_bugs_fixed():
    save_js = (STATIC / "reader-save.js").read_text(encoding="utf-8")
    # 1. No premature 1-second teardown timer
    assert "}, 1000);" not in save_js
    assert 'window.addEventListener("afterprint"' in save_js
    assert 'window.matchMedia("print")' in save_js
    # 2. Re-entrancy guard & blob URL cleanup helper
    assert "if (this._printing)" in save_js
    assert "_cleanupPrintDom(" in save_js
    # 3. High-DPI canvas caps, OffscreenCanvas + lossless PNG at >= 300 DPI + JPEG fallback, GPU release, page.cleanup()
    assert "const MAX_DIM = 10240;" in save_js
    assert "const MAX_PIXELS = 50_000_000;" in save_js
    assert "new OffscreenCanvas(1, 1)" in save_js
    assert 'toBlob("image/png")' in save_js
    assert 'toBlob("image/jpeg", 0.92)' in save_js
    assert "page.cleanup()" in save_js
    # 4. Pipelined prefetch, budgeted decode, DocumentFragment batch append, cancellable progress
    assert "let nextPagePromise = doc.getPage(pageNums[0]);" in save_js
    assert "document.createDocumentFragment()" in save_js
    assert "activeRenderTask?.cancel()" in save_js
    assert "rd-print-progress" in save_js
    assert "DECODE_PIXEL_BUDGET" in save_js
    # 5. View rotation applied to print viewport & named @page mixed-orientation support
    assert "this.pdfViewer?.pagesRotation" in save_js
    assert "@page rd-print-portrait" in save_js
    assert "@page rd-print-landscape" in save_js
    # 6. Print options dialog with page range parser, high-DPI presets (up to 600), fit modes, margins & remembered settings
    assert "_parsePrintPages(" in save_js
    assert "Include annotations & filled form fields" in save_js
    assert 'store.set("pdfm-print-dpi"' in save_js
    assert 'store.set("pdfm-print-scale"' in save_js
    assert 'store.set("pdfm-print-margin"' in save_js
    assert 'value: "450"' in save_js
    assert 'value: "600"' in save_js
    assert 'store.get("pdfm-print-dpi", 300)' in save_js


def test_print_css_forces_clean_white_sheet():
    css = (STATIC / "reader.css").read_text(encoding="utf-8")
    assert "background: #fff !important;" in css
    assert "color-scheme: light !important;" in css
    assert ".rd-print-form" in css
    assert ".rd-print-row" in css
    assert ".rd-print-progress" in css
    assert ".rd-print-shrink" in css
    assert ".rd-print-actual" in css
    assert "html.rd-printing" in css
    assert "print-color-adjust: exact;" in css


def test_android_print_adapter_uses_high_dpi_and_margins():
    engine_kt = (ANDROID_SRC / "DocumentEngine.kt").read_text(encoding="utf-8")
    adapter_kt = (ANDROID_SRC / "PdfPrintDocumentAdapter.kt").read_text(encoding="utf-8")
    activity_kt = (ANDROID_SRC / "OfflinePdfActivity.kt").read_text(encoding="utf-8")

    assert "RENDER_MODE_FOR_PRINT" in engine_kt
    assert "renderPageForPrint(" in engine_kt
    assert "copyPrintablePdfPagesTo(" in engine_kt

    assert "FILTER_BITMAP_FLAG" in adapter_kt
    assert "computePrintRenderWidthPx(" in adapter_kt
    assert "computeFitToPageLayout(" in adapter_kt
    assert "copyPrintablePdfPagesTo(" in adapter_kt
    assert "minMargins" in adapter_kt
    assert "renderPageForPrint(" in adapter_kt

    assert "300, 300" in activity_kt

