# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression tests for the v2.9.4 second-pass full-codebase bug sweep."""

from __future__ import annotations

import pathlib
import re

from pdfmanager import crop

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
ANDROID_SRC = (
    REPO_ROOT
    / "mobile"
    / "android"
    / "app"
    / "src"
    / "main"
    / "java"
    / "com"
    / "tempura446"
    / "zpdf"
)


def test_no_nonexistent_core_parse_pages():
    for rel in (
        "pdfmanager/assistant.py",
        "pdfmanager/crop.py",
        "pdfmanager/server/operations/dispatch.py",
        "pdfmanager/cli/commands_convert.py",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "core.parse_pages" not in text, f"core.parse_pages found in {rel}"


def test_crop_resolve_scope_pages_range():
    assert crop.resolve_scope_pages(10, scope="range", pages_spec="1-3, 5") == [1, 2, 3, 5]


def test_dispatch_uses_bool_helper_and_returns_manga_batch_outputs():
    src = (REPO_ROOT / "pdfmanager" / "server" / "operations" / "dispatch.py").read_text(encoding="utf-8")
    assert 'return [Path(p) for p in res["outputs"]]' in src
    assert re.search(r"(?<!_)\bbool\(opts\.get\(", src) is None


def test_sheetsets_link_sheets_uses_pdfium_lock():
    src = (REPO_ROOT / "pdfmanager" / "sheetsets.py").read_text(encoding="utf-8")
    fn = src.split("def link_sheets(")[1].split("\ndef ")[0]
    assert "core.PDFIUM_LOCK" in fn


def test_filing_uses_ocr_run_and_epub_passes_rtl_lang():
    filing_src = (REPO_ROOT / "pdfmanager" / "filing.py").read_text(encoding="utf-8")
    assert "ocr.ocr_pdf(" not in filing_src
    assert "ocr.run(" in filing_src

    epub_src = (REPO_ROOT / "pdfmanager" / "epub.py").read_text(encoding="utf-8")
    ebooks_src = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted((REPO_ROOT / "pdfmanager" / "ebooks").glob("*.py"))
    )
    assert "tr_layout._shape_rtl(safe_text)" not in epub_src
    assert re.search(r"tr_layout\._shape_rtl\([^,)]+\)", ebooks_src) is None
    assert 'tr_layout._shape_rtl(clean, "ar")' in ebooks_src


def test_frontend_imports_and_tab_doc_fixes():
    nav = (REPO_ROOT / "pdfmanager" / "static" / "reader-nav.js").read_text(encoding="utf-8")
    assert re.search(r"import\s*\{[^}]*\bpdfjs\b[^}]*\}\s*from\s*\"./readerkit\.js\"", nav)

    render = (REPO_ROOT / "pdfmanager" / "static" / "reader-render.js").read_text(encoding="utf-8")
    assert re.search(r"import\s*\{[^}]*\bZOOM_PRESETS\b[^}]*\}\s*from\s*\"./readerkit\.js\"", render)

    for rel in (
        "pdfmanager/static/reader.js",
        "pdfmanager/static/reader-preflight.js",
        "pdfmanager/static/reader-tools.js",
        "pdfmanager/static/reader-tts.js",
        "pdfmanager/static/reader-turbo.js",
        "pdfmanager/static/manga-lens.js",
        "pdfmanager/static/splitview.js",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "tab?.doc" not in text, f"tab?.doc found in {rel}"
        assert "tab.doc" not in text, f"tab.doc found in {rel}"

    tabstate = (REPO_ROOT / "pdfmanager" / "static" / "tabstate.js").read_text(encoding="utf-8")
    assert "get closed()" not in tabstate
    assert "get isClosed()" in tabstate

    mobile_drop = (REPO_ROOT / "pdfmanager" / "static" / "mobile-drop.html").read_text(encoding="utf-8")
    assert "decodeURIComponent(hdrName.trim())" in mobile_drop


def test_android_v294_bug_sweep_guards():
    offline = (ANDROID_SRC / "OfflinePdfActivity.kt").read_text(encoding="utf-8") + "\n" + (ANDROID_SRC / "ReaderSheets.kt").read_text(encoding="utf-8")
    assert "if (readingMode != MODE_VERTICAL || annotateMode)" in offline
    assert "password = pw" in offline
    assert "var searchGen = 0" in offline
    assert "if (isFinishing || isDestroyed || renderExecutor.isShutdown) return" in offline

    tools = (ANDROID_SRC / "MobilePdfTools.kt").read_text(encoding="utf-8")
    assert "if (totalPages <= 0) return emptyList()" in tools
    assert 'require(renderer.pageCount > 0) { "PDF has no pages" }' in tools

    cam = (ANDROID_SRC / "CameraScannerActivity.kt").read_text(encoding="utf-8")
    assert "private fun discardCommittedCurrentPage()" in cam

    sync = (ANDROID_SRC / "CompanionSync.kt").read_text(encoding="utf-8")
    assert ".trimStart('.')" in sync
