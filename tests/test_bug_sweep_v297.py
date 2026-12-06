# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression tests for the v2.9.7 deep full-stack bug sweep (31 fixes)."""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
from unittest import mock

import pytest
from pypdf import PdfWriter

from pdfmanager import core, preflight, receipts, study
from pdfmanager.forms import data as forms_data
from pdfmanager.server import tool_routes

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "pdfmanager" / "static"
ANDROID = ROOT / "mobile" / "android" / "app" / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"


def test_receipts_refine_with_ai_calls_chat_with_str_args():
    calls = []

    def fake_chat(system, prompt, model=None):
        calls.append((system, prompt, model))
        assert isinstance(system, str)
        assert isinstance(prompt, str)
        return ('{"vendor": "Acme Corp", "total": "42.50", "currency": "USD"}', "mock-model")

    with mock.patch("pdfmanager.assistant._chat", side_effect=fake_chat):
        out = receipts._refine_with_ai("Receipt text", {"vendor": "", "total": None}, "llama3")

    assert len(calls) == 1
    assert calls[0][2] == "llama3"
    assert out["vendor"] == "Acme Corp"
    assert out["total"] == 42.5
    assert out["currency"] == "USD"


def test_study_cards_from_ai_calls_chat_with_str_args():
    calls = []

    def fake_chat(system, prompt, model=None):
        calls.append((system, prompt, model))
        assert isinstance(system, str)
        assert isinstance(prompt, str)
        return ("Q: What is mitosis?\nA: Cell division producing two identical daughter cells.", "mock")

    with mock.patch("pdfmanager.assistant._chat", side_effect=fake_chat):
        cards = study._cards_from_ai([(1, "Mitosis is cell division.")], 5, "llama3")

    assert len(calls) == 1
    assert len(cards) == 1
    assert cards[0]["front"] == "What is mitosis?"
    assert cards[0]["page"] == 1


def test_study_generate_flashcards_uses_one_based_page_indices(tmp_path):
    pdf = tmp_path / "sample.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    with pdf.open("wb") as f:
        writer.write(f)

    res = study.generate_flashcards(pdf, pages="1-2")
    assert res["scanned_pages"] == 2
    assert isinstance(res["cards"], list)


def test_parse_fdf_terminates_on_malformed_delimiters():
    # Previously an unexpected delimiter like `>` or `]` inside an array/dict caused an infinite loop.
    malformed_samples = [
        b"%FDF-1.2\n1 0 obj << /FDF << /Fields [ > ] >> >> endobj",
        b"%FDF-1.2\n1 0 obj << /FDF << /Fields [ << /T (a) /V > >> ] >> >> endobj",
        b"%FDF-1.2\n1 0 obj << /FDF << /Fields [ ) ] >> >> endobj",
    ]
    for payload in malformed_samples:
        result = forms_data._parse_fdf(payload)
        assert isinstance(result, dict)


def test_preflight_zero_page_pdf_raises_clean_error(tmp_path):
    empty_pdf = tmp_path / "empty.pdf"
    writer = PdfWriter()
    with empty_pdf.open("wb") as f:
        writer.write(f)

    with pytest.raises(core.PdfManagerError, match="no pages"):
        preflight.compute_ink_grid(empty_pdf, page=1)

    with pytest.raises(core.PdfManagerError, match="no pages"):
        preflight.render_plate_preview(empty_pdf, page=1)


def test_tool_routes_blocks_host_ops_for_non_loopback_clients():
    boundary = b"----zpdfboundary"
    for blocked_op in ("web", "sign-cert", "from-office", "from-drawing"):
        body = (
            b"--" + boundary + b"\r\n"
            b'Content-Disposition: form-data; name="op"\r\n\r\n'
            + blocked_op.encode() + b"\r\n"
            b"--" + boundary + b"--\r\n"
        )
        errors = []

        class DummyHandler(tool_routes.ToolRoutesMixin):
            headers = {"Content-Type": f"multipart/form-data; boundary={boundary.decode()}"}
            opened = {}

            def _is_loopback_client(self):
                return False

            def _error(self, status, msg):
                errors.append((status, msg))
                return status

        res = DummyHandler()._run(body)
        assert res == HTTPStatus.FORBIDDEN
        assert errors and errors[0][0] == HTTPStatus.FORBIDDEN


def test_operation_runner_mime_types_include_new_formats():
    src = (ROOT / "pdfmanager" / "server" / "operations" / "runner.py").read_text(encoding="utf-8")
    for expected in (
        '".tsv": "text/tab-separated-values; charset=utf-8"',
        '".md": "text/markdown; charset=utf-8"',
        '".xml": "application/xml; charset=utf-8"',
        '".wav": "audio/wav"',
        '".cbz": "application/vnd.comicbook+zip"',
        '".zip": "application/zip"',
        "path.suffix.lower()",
    ):
        assert expected in src


def test_ocr_runner_closes_pdfium_document_in_worker():
    src = (ROOT / "pdfmanager" / "ocr" / "runner.py").read_text(encoding="utf-8")
    assert "doc = pdfium.PdfDocument(source_str)" in src
    assert "doc.close()" in src


def test_frontend_bug_fixes_v297():
    checkocr = (STATIC / "checkocr.js").read_text(encoding="utf-8")
    assert "return res;" in checkocr
    assert "after: async () => {" in checkocr

    tabs = (STATIC / "tabs.js").read_text(encoding="utf-8")
    assert "gif|" in tabs or "|gif" in tabs

    reader = (STATIC / "reader.js").read_text(encoding="utf-8") + "\n" + (STATIC / "reader-turbo.js").read_text(encoding="utf-8")
    assert "t.zoom = 1;" in reader
    assert "t.zoom = Number((s / Math.max(0.01, baseScale)).toFixed(2));" in reader

    sign = (STATIC / "sign.js").read_text(encoding="utf-8")
    assert sign.count("picked = null;") >= 2

    textedit_ui = (STATIC / "textedit-ui.js").read_text(encoding="utf-8")
    assert 'password: this.activeTab?.password || ""' in textedit_ui


def test_android_bug_fixes_v297():
    offline = (ANDROID / "OfflinePdfActivity.kt").read_text(encoding="utf-8") + "\n" + (ANDROID / "ZoomPdfImageView.kt").read_text(encoding="utf-8")
    assert "resetZoom: Boolean = true" in offline
    assert "val isVert = (readingMode == MODE_VERTICAL) && !annotateMode" in offline
    assert "MotionEvent.ACTION_POINTER_UP" in offline

    tools = (ANDROID / "MobilePdfTools.kt").read_text(encoding="utf-8")
    assert "!xobj.isStencil && xobj.softMask == null && xobj.mask == null" in tools

    recent = (ANDROID / "RecentDocsStore.kt").read_text(encoding="utf-8")
    assert 'File(context.applicationContext.filesDir, "zpdf_thumbs").deleteRecursively()' in recent

    sync = (ANDROID / "CompanionSync.kt").read_text(encoding="utf-8")
    assert ".part" in sync
    assert "byTitle.putIfAbsent" in sync

    paired = (ANDROID / "PairedComputersStore.kt").read_text(encoding="utf-8")
    assert paired.count("@Synchronized") >= 6

    engine = (ANDROID / "DocumentEngine.kt").read_text(encoding="utf-8")
    assert "try { zip?.close() }" in engine
