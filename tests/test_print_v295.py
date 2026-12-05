# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression tests for v2.9.5 Print GUI accessibility and print engine bug fixes."""

from __future__ import annotations

import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = REPO_ROOT / "pdfmanager" / "static"


def test_print_button_in_reader_toolbar_and_state_wired():
    reader_js = (STATIC / "reader.js").read_text(encoding="utf-8")
    assert 'this.printBtn = b("print", "Print (Ctrl+P)"' in reader_js
    assert "this.findBtn, this.printBtn, this.annotateBtn" in reader_js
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
    # 3. Canvas clamping, JPEG fallback, GPU release, and page.cleanup()
    assert "const MAX_DIM = 4096;" in save_js
    assert "const MAX_PIXELS = 12_000_000;" in save_js
    assert 'canvas.toBlob(r, "image/jpeg", 0.95)' in save_js
    assert "page.cleanup()" in save_js
    # 4. View rotation applied to print viewport
    assert "this.pdfViewer?.pagesRotation" in save_js
    # 5. Print options dialog with page range parser
    assert "_parsePrintPages(" in save_js
    assert "Include annotations & filled form fields" in save_js


def test_print_css_forces_clean_white_sheet():
    css = (STATIC / "reader.css").read_text(encoding="utf-8")
    assert "background: #fff !important;" in css
    assert "color-scheme: light !important;" in css
    assert ".rd-print-form" in css
