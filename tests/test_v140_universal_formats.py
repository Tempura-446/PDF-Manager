# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Stress tests for v1.4.0 Universal File Format Engine (30+ formats across all ZPDF features)."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

from pdfmanager import bookshelf, core, gui, universal

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "pdfmanager" / "static"


def _pdf_text(pdf_bytes: bytes) -> tuple[int, str]:
    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        parts = []
        for i in range(len(doc)):
            tp = doc[i].get_textpage()
            try:
                parts.append(tp.get_text_range() or "")
            finally:
                tp.close()
        return len(doc), " ".join(" ".join(parts).split())
    finally:
        doc.close()


def _make_docx(path: Path, text: str) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return path


def _make_xlsx(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0"?><sst><si><t>Quarterly Revenue</t></si><si><t>North Region</t></si></sst>',
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?><worksheet><sheetData>'
            '<row><c t="s"><v>0</v></c><c><v>94500</v></c></row>'
            '<row><c t="s"><v>1</v></c><c><v>42000</v></c></row>'
            "</sheetData></worksheet>",
        )
    return path


def _make_pptx(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<?xml version="1.0"?><p:sld xmlns:p="urn:p" xmlns:a="urn:a">'
            "<a:t>Architecture Roadmap 2026</a:t></p:sld>",
        )
    return path


def _make_odt(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "content.xml",
            '<?xml version="1.0"?><office:document-content xmlns:office="urn:o" xmlns:text="urn:t">'
            "<office:body><text:h>OpenDocument Spec</text:h>"
            "<text:p>Offline universal reader test paragraph.</text:p></office:body></office:document-content>",
        )
    return path


def _make_multipage_tiff(path: Path, pages: int = 4) -> Path:
    imgs = [Image.new("RGB", (320, 420), color=(240 - i * 20, 240, 250)) for i in range(pages)]
    imgs[0].save(str(path), format="TIFF", save_all=True, append_images=imgs[1:])
    return path


def _make_fb2(path: Path) -> Path:
    # Include an external-only DOCTYPE declaration to prove safe non-network XML parsing
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<!DOCTYPE FictionBook SYSTEM "file:///etc/passwd">'
        '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        "<description><title-info><book-title>Starlight Chronicles</book-title></title-info></description>"
        "<body><section><title><p>Chapter One</p></title>"
        "<p>The starship crossed the nebula in total silence.</p></section></body>"
        "</FictionBook>",
        encoding="utf-8",
    )
    return path


def _make_eml(path: Path) -> Path:
    path.write_text(
        "From: alice@example.com\r\n"
        "To: bob@example.com\r\n"
        "Date: Sat, 28 Nov 2026 10:00:00 -0800\r\n"
        "Subject: Q4 Budget Approval\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n\r\n"
        "Hi Bob,\r\n\r\nPlease review the final Q4 budget numbers attached.\r\n",
        encoding="utf-8",
    )
    return path


def _start_server():
    server, _ = gui.make_server(port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", server.token


def test_universal_tier1_office_formats_pure_python_and_cache(tmp_path):
    universal.clear_cache()
    docx = _make_docx(tmp_path / "contract.docx", "Master Services Agreement Clause 7")
    xlsx = _make_xlsx(tmp_path / "ledger.xlsx")
    pptx = _make_pptx(tmp_path / "deck.pptx")
    odt = _make_odt(tmp_path / "memo.odt")
    rtf = tmp_path / "note.rtf"
    rtf.write_text(r"{\rtf1\ansi {\b Confidential RTF Memo} Ready for offline review.}", encoding="latin-1")

    for src, needle in (
        (docx, "Master Services Agreement"),
        (xlsx, "Quarterly Revenue"),
        (pptx, "Architecture Roadmap"),
        (odt, "OpenDocument Spec"),
        (rtf, "Confidential RTF Memo"),
    ):
        raw = universal.to_pdf_bytes_cached(src)
        assert isinstance(raw, bytes) and raw.startswith(b"%PDF"), f"Failed {src.name}: {raw}"
        n, txt = _pdf_text(raw)
        assert n >= 1 and needle in txt, f"Missing {needle!r} in {src.name}: {txt!r}"

    # Second call hits LRU cache identically
    raw2 = universal.to_pdf_bytes_cached(docx)
    assert raw2 is universal.to_pdf_bytes_cached(docx)
    assert universal.cache_stats()["entries"] >= 5
    universal.clear_cache()


def test_universal_tier2_tier3_tier4_text_mail_fb2_tiff(tmp_path):
    universal.clear_cache()
    md = tmp_path / "readme.md"
    md.write_text("# Design Doc\n\n## Goals\n\nSupport thirty file formats offline.\n", encoding="utf-8")
    csv_f = tmp_path / "data.csv"
    csv_f.write_text("Item,Price\nWidget,19.99\nGadget,42.50\n", encoding="utf-8")
    json_f = tmp_path / "config.json"
    json_f.write_text(json.dumps({"service": "zpdf-universal", "offline": True}), encoding="utf-8")
    html_f = tmp_path / "page.html"
    html_f.write_text("<html><body><h1>Offline Web Capture</h1><p>Zero cloud calls.</p></body></html>", encoding="utf-8")
    eml_f = _make_eml(tmp_path / "approval.eml")
    fb2_f = _make_fb2(tmp_path / "novel.fb2")
    tiff_f = _make_multipage_tiff(tmp_path / "scan4.tiff", pages=4)

    for src, needle in (
        (md, "Design Doc"),
        (csv_f, "Widget"),
        (json_f, "zpdf-universal"),
        (html_f, "Offline Web Capture"),
        (eml_f, "Q4 Budget Approval"),
        (fb2_f, "Starlight Chronicles"),
    ):
        raw = universal.to_pdf_bytes_cached(src)
        assert isinstance(raw, bytes) and raw.startswith(b"%PDF"), f"Failed {src.name}: {raw}"
        _, txt = _pdf_text(raw)
        assert needle in txt, f"Missing {needle!r} in {src.name}: {txt!r}"

    bad_fb2 = tmp_path / "xxe_entity.fb2"
    bad_fb2.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<!DOCTYPE FictionBook [<!ENTITY test SYSTEM "file:///etc/passwd">]>'
        '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        "<body><section><p>&test;</p></section></body></FictionBook>",
        encoding="utf-8",
    )
    with pytest.raises(core.PdfManagerError, match="undefined entity"):
        universal.fb2_to_pdf(bad_fb2, tmp_path / "bad.pdf")

    # Multi-page TIFF produces exact 4-page PDF
    tiff_pdf = universal.to_pdf_bytes_cached(tiff_f)
    assert isinstance(tiff_pdf, bytes) and tiff_pdf.startswith(b"%PDF")
    pages, _ = _pdf_text(tiff_pdf)
    assert pages == 4

    # Bookshelf FTS5 extraction + cover thumbnail on non-PDF formats
    fts_pages = universal.extract_text_pages(eml_f)
    assert fts_pages and "Q4 Budget Approval" in fts_pages[0][1]
    thumb = bookshelf.cover_thumbnail(md)
    assert thumb and thumb[:2] == b"\xff\xd8"  # valid JPEG thumbnail
    universal.clear_cache()


def test_universal_http_upload_and_turbo_render_on_non_pdf(tmp_path):
    universal.clear_cache()
    tiff_f = _make_multipage_tiff(tmp_path / "bundle.tiff", pages=4)
    md_f = tmp_path / "notes.md"
    md_f.write_text("# Universal Turbo Test\n\nSearchable markdown rendered via C++ PDFium.\n", encoding="utf-8")

    server, base, tok = _start_server()
    try:
        # 1. POST /api/convert/universal converts uploaded Markdown to PDF
        req_up = urllib.request.Request(
            f"{base}/api/convert/universal",
            data=md_f.read_bytes(),
            headers={"X-Pdfm-Token": tok, "X-Pdfm-Filename": "notes.md"},
            method="POST",
        )
        with urllib.request.urlopen(req_up, timeout=15) as resp:
            pdf_raw = resp.read()
            assert resp.headers.get("Content-Type") == "application/pdf"
        assert pdf_raw.startswith(b"%PDF")
        _, txt = _pdf_text(pdf_raw)
        assert "Universal Turbo Test" in txt

        # 2. Unsupported extension rejected cleanly (HTTP 400)
        req_bad = urllib.request.Request(
            f"{base}/api/convert/universal",
            data=b"MZ...",
            headers={"X-Pdfm-Token": tok, "X-Pdfm-Filename": "evil.exe"},
            method="POST",
        )
        rejected = False
        try:
            urllib.request.urlopen(req_bad, timeout=10)
        except urllib.error.HTTPError as exc:
            rejected = exc.code == 400
        assert rejected

        # 3. Multi-page TIFF opened by ID works directly with Turbo C++ Render (/api/render/page)
        fid = server.RequestHandlerClass.opened.add(tiff_f)
        req_turbo = urllib.request.Request(
            f"{base}/api/render/page?id={fid}&page=3&dpi=100&fmt=webp",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req_turbo, timeout=15) as resp:
            webp = resp.read()
            pcount = resp.headers.get("X-Pdfm-Page-Count")
        assert webp[:4] == b"RIFF" and pcount == "4"

        # 4. Markdown opened by ID works directly with C++ Find-in-Page (/api/render/text?q=...)
        fid_md = server.RequestHandlerClass.opened.add(md_f)
        req_find = urllib.request.Request(
            f"{base}/api/render/text?id={fid_md}&page=1&q=PDFium",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req_find, timeout=15) as resp:
            found = json.loads(resp.read().decode("utf-8"))
        assert found["count"] >= 1
    finally:
        server.shutdown()
        server.server_close()
        universal.clear_cache()


def test_v140_frontend_universal_wiring():
    tabs_js = (STATIC / "tabs.js").read_text(encoding="utf-8")
    reader_js = (STATIC / "reader.js").read_text(encoding="utf-8")
    tools_js = (STATIC / "tools.js").read_text(encoding="utf-8")

    assert "/api/convert/universal" in tabs_js
    assert ".docx" in reader_js and ".eml" in reader_js and ".fb2" in reader_js
    assert ".docx" in tools_js and ".eml" in tools_js and ".fb2" in tools_js
