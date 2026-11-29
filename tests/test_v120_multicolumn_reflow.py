# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for v1.2.0 Complex Multi-Column Reflow & Broken-Encoding Rescue."""
from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from reportlab.pdfgen import canvas

from pdfmanager.textedit import edit_text
from pdfmanager.textedit.extract import _repair_broken_text
from pdfmanager.textflow import Flow

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "pdfmanager" / "static"


def _make_magazine_2col_with_banner(path: Path) -> Path:
    """2-column magazine page with a full-width headline AND a full-width footer."""
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    # Full-width spanning headline across both columns
    c.setFont("Helvetica-Bold", 18)
    c.drawString(54, 730, "THE QUARTERLY ARCHITECTURE AND DESIGN MAGAZINE")
    # Column 1 (x=54..280) near the bottom margin so adding lines overflows
    c.setFont("Helvetica", 11)
    y = 140
    for ln in [
        "Column one opening paragraph",
        "discusses urban timber towers",
        "and passive solar facades in",
        "modern northern cities today.",
    ]:
        c.drawString(54, y, ln)
        y -= 14
    # Column 2 (x=324..550) starting near the top under the banner
    y2 = 670
    for ln in [
        "Column two continues with a",
        "detailed structural analysis",
        "of cross laminated beams.",
    ]:
        c.drawString(324, y2, ln)
        y2 -= 14
    # Full-width spanning footer
    c.setFont("Helvetica", 9)
    c.drawString(54, 42, "Quarterly Magazine — Issue 42 — Copyright 2026 — All Rights Reserved Worldwide")
    c.save()
    return path


def _make_magazine_cascade_2col(path: Path) -> Path:
    """2-column magazine page where Column 1 has TWO paragraphs (top + bottom near limit)."""
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    # Full-width headline
    c.setFont("Helvetica-Bold", 16)
    c.drawString(54, 735, "GLOBAL ENGINEERING REVIEW — SPECIAL REPORT")
    c.setFont("Helvetica", 11)
    # Column 1, Paragraph A (y=176..162)
    y = 176
    for ln in [
        "First paragraph in column one",
        "introduces the bridge design.",
    ]:
        c.drawString(54, y, ln)
        y -= 14
    # Column 1, Paragraph B (normal paragraph gap below A, sitting right above bottom margin y=72)
    y = 136
    for ln in [
        "Second paragraph sits near",
        "the bottom of column one",
        "and must cascade to col two",
        "when paragraph one expands.",
    ]:
        c.drawString(54, y, ln)
        y -= 14
    # Column 2 (x=324..550) with plenty of room below
    y2 = 670
    for ln in [
        "Column two starts cleanly here",
        "and shifts down for cascades.",
    ]:
        c.drawString(324, y2, ln)
        y2 -= 14
    c.save()
    return path


def _make_3col_newsletter(path: Path) -> Path:
    """3-column newsletter with full-width masthead."""
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setFont("Helvetica-Bold", 16)
    c.drawString(40, 740, "THREE COLUMN WEEKLY TECHNICAL NEWSLETTER EDITION")
    c.setFont("Helvetica", 10)
    for col_x, label in ((40, "ColOne"), (225, "ColTwo"), (410, "ColThree")):
        y = 690
        for i in range(4):
            c.drawString(col_x, y, f"{label} line {i + 1} text")
            y -= 13
    c.save()
    return path


def _page_text(path: Path) -> str:
    doc = pdfium.PdfDocument(str(path))
    try:
        tp = doc[0].get_textpage()
        try:
            return tp.get_text_range()
        finally:
            tp.close()
    finally:
        doc.close()


def test_banner_resilient_column_overflow_to_next_column(tmp_path):
    src = _make_magazine_2col_with_banner(tmp_path / "mag.pdf")
    out = tmp_path / "mag_out.pdf"
    report = []
    # Expand the paragraph at the bottom of Column 1 so it must flow to Column 2
    # despite the full-width spanning headline and footer!
    edit_text(
        src,
        out,
        [{
            "page": 1,
            "paragraph": True,
            "rect": (50, 90, 290, 155),
            "text": (
                "Column one opening paragraph discusses urban timber towers and passive "
                "solar facades in modern northern cities today, adding several extra "
                "sentences of architectural commentary so the text overflows smoothly "
                "into the top of column two without being blocked by the banner headline."
            ),
        }],
        report=report,
    )
    assert report and report[0].get("linked", 0) >= 1, f"Expected column-2 link, got {report}"
    assert not report[0].get("overflow")
    txt = " ".join(_page_text(out).split())
    assert "QUARTERLY ARCHITECTURE" in txt
    assert "banner headline" in txt
    assert "Column two continues" in txt


def test_non_last_paragraph_cascades_lower_lines_to_next_column(tmp_path):
    src = _make_magazine_cascade_2col(tmp_path / "cascade.pdf")
    out = tmp_path / "cascade_out.pdf"
    report = []
    # Edit Paragraph A (the TOP paragraph in Column 1, NOT the last one!)
    # Expanding it pushes Paragraph B past the bottom margin, cascading B's lines to Column 2!
    edit_text(
        src,
        out,
        [{
            "page": 1,
            "paragraph": True,
            "rect": (50, 155, 290, 190),
            "text": (
                "First paragraph in column one introduces the bridge design and now "
                "expands substantially with structural load calculations, wind tunnel "
                "testing results, cable tension tolerances, and seismic damping notes "
                "that push the second paragraph cleanly across into column two."
            ),
        }],
        report=report,
    )
    assert report and report[0].get("cascaded", 0) >= 1, f"Expected cascade to col 2, got {report}"
    assert not report[0].get("overflow")
    txt = " ".join(_page_text(out).split())
    assert "seismic damping notes" in txt
    assert "Second paragraph sits near" in txt
    assert "Column two starts cleanly here" in txt


def test_three_column_banner_strip_detection(tmp_path):
    from pypdf import PdfReader

    src = _make_3col_newsletter(tmp_path / "3col.pdf")
    reader = PdfReader(str(src))
    doc = pdfium.PdfDocument(str(src))
    try:
        tp = doc[0].get_textpage()
        try:
            from pdfmanager.textedit.extract import _Covers
            from pdfmanager.textflow import _shown_letters

            letters = _shown_letters(tp, _Covers(reader.pages[0]))
            level = [L for L in letters if L[4]]
            strips, spanning = Flow._detect_column_strips(level, 10.0)
            assert len(strips) == 3, f"Expected 3 column strips, got {strips}"
            assert len(spanning) > 0, "Expected full-width masthead to be flagged as spanning"
        finally:
            tp.close()
    finally:
        doc.close()


def test_broken_encoding_ligatures_and_garbage_repair(tmp_path):
    fixed, changed = _repair_broken_text("ef\uFB01cient\u00A0work\uFB02ow\u200B\uFFFD")
    assert changed is True
    assert fixed == "efficient workflow"

    # End-to-end edit with ligatures & broken replacement chars
    src = _make_magazine_2col_with_banner(tmp_path / "enc.pdf")
    out = tmp_path / "enc_out.pdf"
    report = []
    edit_text(
        src,
        out,
        [{
            "page": 1,
            "paragraph": True,
            "rect": (320, 635, 560, 685),
            "text": "Column two uses ef\uFB01cient\u00A0work\uFB02ow\uFFFD beams.",
        }],
        report=report,
    )
    assert report and report[0].get("encoding_repaired") is True
    txt = " ".join(_page_text(out).split())
    assert "efficient workflow beams." in txt


def test_v120_frontend_multicolumn_and_encoding_wiring():
    ui_js = (STATIC / "textedit-ui.js").read_text(encoding="utf-8")
    assert "baseW * 1.55" in ui_js
    assert "u.cascaded" in ui_js
    assert "u.encoding_repaired" in ui_js


def test_three_column_chained_cascade_and_punct_downgrade(tmp_path):
    from pdfmanager.textedit.extract import _downgrade_punctuation

    # Smart punctuation downgrade when target font lacks Unicode codepoint (e.g. minus sign U+2212 in Base14)
    down, changed = _downgrade_punctuation("5 \u2212 3 = 2", (None, "Helvetica", "similar", "Helvetica"))
    assert changed is True
    assert down == "5 - 3 = 2"

    # 3-column chained cascade: Col 1 overflows into full Col 2 -> Col 2 cascades into Col 3!
    src = tmp_path / "chain3.pdf"
    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.setFont("Helvetica-Bold", 15)
    c.drawString(40, 740, "THREE COLUMN CHAINED CASCADE MAGAZINE EDITION")
    c.setFont("Helvetica", 10)
    # Col 1 (x=40..190): Para A (top) + Para B (near bottom y=72)
    y = 166
    for ln in ["Col1 ParaA line one", "Col1 ParaA line two"]:
        c.drawString(40, y, ln)
        y -= 13
    y = 128
    for ln in ["Col1 ParaB line 1", "Col1 ParaB line 2", "Col1 ParaB line 3", "Col1 ParaB line 4"]:
        c.drawString(40, y, ln)
        y -= 13
    # Col 2 (x=225..375): almost full down to bottom margin y=72 so Col 1 cascade forces Col 2 -> Col 3!
    y = 148
    for ln in ["Col2 line 1", "Col2 line 2", "Col2 line 3", "Col2 line 4", "Col2 line 5", "Col2 line 6"]:
        c.drawString(225, y, ln)
        y -= 13
    # Col 3 (x=410..560): plenty of room at top
    y = 670
    for ln in ["Col3 top line 1", "Col3 top line 2"]:
        c.drawString(410, y, ln)
        y -= 13
    c.save()

    out = tmp_path / "chain3_out.pdf"
    report = []
    edit_text(
        src,
        out,
        [{
            "page": 1,
            "paragraph": True,
            "rect": (35, 148, 195, 180),
            "text": (
                "Col1 ParaA expands significantly with multiple extra sentences "
                "pushing Col1 ParaB into Col2 and cascading Col2 into Col3 cleanly."
            ),
        }],
        report=report,
    )
    assert report and report[0].get("cascaded", 0) >= 2, f"Expected chained cascade, got {report}"
    assert not report[0].get("overflow")
    txt = " ".join(_page_text(out).split())
    assert "Col1 ParaB line 1" in txt
    assert "Col2 line 6" in txt
    assert "Col3 top line 1" in txt


def test_asymmetric_wide_to_narrow_cascade_never_bleeds(tmp_path):
    """Wide 320pt main column beside a narrow 160pt sidebar must NEVER cascade verbatim off-page."""
    src = tmp_path / "asym.pdf"
    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.setFont("Helvetica", 11)
    y = 155
    for ln in [
        "Wide column one paragraph A spans three hundred twenty points",
        "across the left side of this asymmetric editorial magazine.",
    ]:
        c.drawString(40, y, ln)
        y -= 14
    y = 115
    for ln in [
        "Wide column one paragraph B is also three hundred twenty points",
        "wide and sits right at the bottom margin of column one here",
        "so if it cascades verbatim into a narrow sidebar it might bleed.",
    ]:
        c.drawString(40, y, ln)
        y -= 14
    y = 680
    for ln in ["Narrow sidebar col", "is only 160pt wide."]:
        c.drawString(400, y, ln)
        y -= 14
    c.save()

    out = tmp_path / "asym_out.pdf"
    report = []
    edit_text(
        src,
        out,
        [{
            "page": 1,
            "paragraph": True,
            "rect": (35, 135, 365, 170),
            "text": (
                "Wide column one paragraph A now grows by several extra lines of dense editorial "
                "text so that paragraph B below it is forced past the bottom margin and must not "
                "bleed past the 612pt page edge into the narrow 160pt sidebar."
            ),
        }],
        report=report,
    )
    doc = pdfium.PdfDocument(str(out))
    try:
        tp = doc[0].get_textpage()
        try:
            max_x = max(tp.get_charbox(i, loose=True)[2] for i in range(tp.count_chars()))
        finally:
            tp.close()
    finally:
        doc.close()
    assert max_x <= 600.0, f"Asymmetric cascade bled off 612pt page: max_x={max_x:.1f}"

    ui_js = (STATIC / "textedit-ui.js").read_text(encoding="utf-8")
    assert "/api/text/rescue-ocr" in ui_js
    assert "updateLiveReflow" in ui_js
