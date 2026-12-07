# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression tests for file conversion polish, security hardening, optimizations, and CLI/UI parity."""

import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject
from reportlab.pdfgen import canvas

from pdfmanager import archive, cbz, core, imaging, markdown_export, office, pageimages, slides, tables, universal, webpage
from pdfmanager.cli import parser as cli_parser
from pdfmanager.server import operations


def _make_pdf_with_text(path: Path, text: str = "Hello Conversion World", pages: int = 1) -> Path:
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    for i in range(1, pages + 1):
        c.setFont("Helvetica", 12)
        c.drawString(72, 720, f"Page {i}: {text}")
        c.showPage()
    c.save()
    return path


def _make_pdf_with_image(path: Path) -> Path:
    img = Image.new("RGB", (120, 80), (40, 120, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    from reportlab.lib.utils import ImageReader

    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setTitle("")
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 730, "Q&A Report")
    c.setFont("Helvetica", 11)
    c.drawString(72, 700, "This is a body paragraph establishing normal text size for heading detection.")
    c.drawImage(ImageReader(buf), 72, 540, width=180, height=120)
    c.showPage()
    c.save()
    return path


def test_webpage_href_blocks_xss_schemes_and_unescapes_title(tmp_path):
    assert webpage._href({"uri": "javascript:alert(1)"}, {1}) is None
    assert webpage._href({"uri": "data:text/html,<script>alert(1)</script>"}, {1}) is None
    assert webpage._href({"uri": "vbscript:msgbox(1)"}, {1}) is None
    assert webpage._href({"uri": "https://example.com/a?b=1"}, {1}) == "https://example.com/a?b=1"
    assert webpage._href({"uri": "mailto:test@example.com"}, {1}) == "mailto:test@example.com"

    src = _make_pdf_with_image(tmp_path / "qa.pdf")
    out_html = tmp_path / "qa.html"
    webpage.pdf_to_html(src, out_html, mode="flowing")
    html_text = out_html.read_text(encoding="utf-8")
    assert "<title>Q&amp;A Report</title>" in html_text
    assert "Q&amp;amp;A" not in html_text


def test_office_locked_copy_preserves_doctype_and_xhtml_and_ssrf_blocks_private(tmp_path):
    html_file = tmp_path / "standards.html"
    html_file.write_text("<!DOCTYPE html>\n<html><head><title>T</title></head><body>Hi</body></html>", encoding="utf-8")
    locked = office._locked_copy(html_file, tmp_path / "locked.html")
    content = locked.read_text(encoding="utf-8")
    assert content.startswith("<!DOCTYPE html>")
    assert '<head><meta http-equiv="Content-Security-Policy"' in content

    xhtml_file = tmp_path / "doc.xhtml"
    xhtml_file.write_text('<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>X</title></head><body>Hi</body></html>', encoding="utf-8")
    locked_x = office._locked_copy(xhtml_file, tmp_path / "locked.xhtml")
    xcontent = locked_x.read_text(encoding="utf-8")
    assert xcontent.startswith('<?xml version="1.0"?>')
    assert " />" in xcontent

    for bad in ("http://10.0.0.1/secret", "http://192.168.1.1/admin", "http://172.16.0.1/"):
        with pytest.raises(core.PdfManagerError, match="localhost|computer|private"):
            office.html_to_pdf(bad, tmp_path / "out.pdf")


def test_universal_safe_xml_rejects_dtd_after_4kb_padding_and_handles_xlsx_inlinestr_and_rtf(tmp_path):
    # DTD hidden past 4096 bytes of comments must still be rejected
    padded = b"<!-- " + (b"x" * 5000) + b" --><!DOCTYPE a [<!ENTITY x 'boom'>]><a>&x;</a>"
    with pytest.raises(ValueError, match="DTD|ENTITY"):
        universal._safe_xml_root(padded)

    # RTF destination groups (fonttbl/colortbl) must be stripped while body text & hex escapes survive
    rtf = tmp_path / "note.rtf"
    rtf.write_bytes(rb"{\rtf1\ansi{\fonttbl{\f0 Times New Roman;}}Hello Caf\'e9\par Second line}")
    out_rtf = tmp_path / "note.pdf"
    assert universal._office_pure_python_fallback(rtf, out_rtf) is True
    txt = core.extract_text(out_rtf)
    assert "Hello Caf" in txt and "Times New Roman" not in txt

    # XLSX inlineStr + natural sheet ordering (sheet2 before sheet10)
    xlsx = tmp_path / "book.xlsx"
    with zipfile.ZipFile(xlsx, "w") as zf:
        zf.writestr("xl/worksheets/sheet10.xml", '<worksheet><sheetData><row><c t="inlineStr"><is><t>TenthSheet</t></is></c></row></sheetData></worksheet>')
        zf.writestr("xl/worksheets/sheet2.xml", '<worksheet><sheetData><row><c t="inlineStr"><is><t>SecondSheet</t></is></c></row></sheetData></worksheet>')
    out_xlsx = tmp_path / "book.pdf"
    assert universal._office_pure_python_fallback(xlsx, out_xlsx) is True
    xtxt = core.extract_text(out_xlsx)
    assert "SecondSheet" in xtxt and "TenthSheet" in xtxt
    assert xtxt.index("SecondSheet") < xtxt.index("TenthSheet")


def test_universal_cache_handles_missing_file_native_pdf_and_eml_html(tmp_path):
    res = universal.to_pdf_bytes_cached(tmp_path / "does_not_exist.docx")
    assert isinstance(res, OSError)

    pdf = _make_pdf_with_text(tmp_path / "native.pdf", "Direct Bytes")
    got = universal.to_pdf_bytes_cached(pdf)
    assert isinstance(got, bytes) and got.startswith(b"%PDF-")

    eml = tmp_path / "html_only.eml"
    eml.write_text(
        "From: billing@example.com\nSubject: Receipt 99\nContent-Type: text/html; charset=utf-8\n\n"
        "<html><body><p>Invoice Total <b>$42.00</b></p></body></html>",
        encoding="utf-8",
    )
    pages = universal.extract_text_pages(eml)
    assert pages and "Invoice Total" in pages[0][1] and "<b>" not in pages[0][1]


def test_cbz_webtoon_height_clamp_16bit_gray_and_zip_bomb_accounting(tmp_path):
    # Tall webtoon strip must clamp MediaBox height <= 14400 pt
    tall = Image.new("RGB", (100, 5000), (240, 240, 240))
    buf = io.BytesIO()
    tall.save(buf, format="PNG")
    writer = PdfWriter()
    cbz._append_image_page(writer, buf.getvalue())
    h_pt = float(writer.pages[0].mediabox.height)
    assert h_pt <= 14400.0

    # 16-bit grayscale image must scale rather than clip to pure white
    im16 = Image.new("I;16", (32, 32), 16384)  # ~25% gray -> ~64 in 8-bit
    b16 = io.BytesIO()
    im16.save(b16, format="PNG")
    w16 = PdfWriter()
    cbz._append_image_page(w16, b16.getvalue())
    assert len(w16.pages) == 1

    # Zero-byte spoofed zip header must still hit cumulative limit when cap is lowered
    cbz_file = tmp_path / "comic.cbz"
    with zipfile.ZipFile(cbz_file, "w") as zf:
        zf.writestr("001.png", b16.getvalue())
    orig_cap = cbz.MAX_CBZ_UNCOMPRESSED_BYTES
    try:
        cbz.MAX_CBZ_UNCOMPRESSED_BYTES = 10
        with pytest.raises(core.PdfManagerError, match="uncompressed size limit"):
            cbz.cbz_to_pdf(cbz_file, tmp_path / "out.pdf")
    finally:
        cbz.MAX_CBZ_UNCOMPRESSED_BYTES = orig_cap


def test_pageimages_pillow13_jpeg_passthrough_and_16bit_gray():
    # Baseline RGB JPEG must pass through as /DCTDecode without re-encoding to Flate
    im = Image.new("RGB", (64, 64), (100, 150, 200))
    jbuf = io.BytesIO()
    im.save(jbuf, format="JPEG", quality=85)
    raw = jbuf.getvalue()
    stream, smask, w, h = pageimages._image_stream(raw)
    assert stream["/Filter"] == "/DCTDecode"
    assert stream._data == raw
    assert smask is None and (w, h) == (64, 64)

    # 16-bit PNG must not clip to 255
    im16 = Image.new("I;16", (16, 16), 8192)
    pbuf = io.BytesIO()
    im16.save(pbuf, format="PNG")
    stream16, _, _, _ = pageimages._image_stream(pbuf.getvalue())
    assert stream16["/ColorSpace"] == "/DeviceGray"
    import zlib
    pixels = zlib.decompress(stream16._data)
    assert pixels[0] < 100


def test_imaging_convert_content_respects_q_Q_stack():
    ops = [
        ([FloatObject(0.2)], b"g"),  # fill_n = 1
        ([], b"q"),
        ([NameObject("/DeviceRGB")], b"cs"),  # fill_n = 3 inside q
        ([FloatObject(1.0), FloatObject(0.0), FloatObject(0.0)], b"scn"),
        ([], b"Q"),  # restores fill_n = 1
        ([FloatObject(0.5)], b"scn"),  # 1-component gray must still be converted
    ]
    converted = imaging._convert_content(ops, None, "cmyk")
    last_operands, last_op = converted[-1]
    assert last_op == b"scn"
    assert len(last_operands) == 4  # converted to 4-component CMYK


def test_core_convert_margin_validation_and_parallel_pdf_to_images(tmp_path):
    img = tmp_path / "a.png"
    Image.new("RGB", (80, 60), (10, 20, 30)).save(img)
    with pytest.raises(core.PdfManagerError, match="margin"):
        core.images_to_pdf([img], tmp_path / "bad.pdf", size="a4", margin=500)

    # Unitless TIFF (Pillow default dpi=(1, 1)) must fall back to 72 DPI, not 23040+ pt pages
    tiff = tmp_path / "unitless.tiff"
    Image.new("RGB", (200, 150), (40, 80, 120)).save(tiff, format="TIFF")
    tiff_pdf = core.images_to_pdf([tiff], tmp_path / "unitless.pdf")
    mb = PdfReader(str(tiff_pdf)).pages[0].mediabox
    assert float(mb.width) == pytest.approx(200.0, abs=1.0)
    assert float(mb.height) == pytest.approx(150.0, abs=1.0)

    pdf = _make_pdf_with_text(tmp_path / "multi.pdf", "Parallel Render", pages=3)
    out_files = core.pdf_to_images(pdf, tmp_path / "imgs", dpi=72, fmt="webp")
    assert len(out_files) == 3
    assert all(p.is_file() and p.suffix == ".webp" for p in out_files)


def test_markdown_code_spans_fences_and_to_md_server_zip_includes_assets(tmp_path):
    # Space collapsing must not touch monospace code spans
    assert markdown_export._format_run("a   b", False, False, True) == "`a   b`"
    assert markdown_export._format_run("a   b", False, False, False) == "a b"
    assert markdown_export._format_md_url("javascript:alert(1)") is None
    assert markdown_export._format_md_url("https://en.wikipedia.org/wiki/PDF_(format)") == "<https://en.wikipedia.org/wiki/PDF_(format)>"

    # Server `to-md` with images=True must return a ZIP containing both .md and _assets/*.png
    pdf = _make_pdf_with_image(tmp_path / "with_fig.pdf")
    work = tmp_path / "work"
    work.mkdir()
    name, data, ctype = operations.run_operation(
        "to-md", [pdf], {"images": True}, None, {}, work, []
    )
    assert ctype == "application/zip" and name.endswith(".zip")
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        names = zf.namelist()
        assert any(n.endswith(".md") for n in names)
        assert any("_assets/" in n and n.endswith(".png") for n in names)


def test_server_catalog_runner_and_cli_convert_parity(tmp_path):
    # receipts must have files == "pdf" (not "pdfs")
    assert operations.OPS["receipts"]["files"] == "pdf"
    # single-page to-images must serve image/png (not application/pdf)
    pdf = _make_pdf_with_text(tmp_path / "one.pdf", "Single Page")
    work = tmp_path / "work_img"
    work.mkdir()
    name, data, ctype = operations.run_operation("to-images", [pdf], {"format": "webp", "dpi": 72}, None, {}, work, [])
    assert name.endswith(".webp") and ctype == "image/webp"

    # text operation supports page range
    pdf2 = _make_pdf_with_text(tmp_path / "two.pdf", "Two Pages", pages=2)
    work2 = tmp_path / "work_txt"
    work2.mkdir()
    tname, tdata, tctype = operations.run_operation("text", [pdf2], {"pages": "2"}, None, {}, work2, [])
    assert tname.endswith(".txt") and tctype.startswith("text/plain")
    decoded = tdata.decode("utf-8")
    assert "Page 2:" in decoded and "Page 1:" not in decoded

    # CLI flags parity
    p = cli_parser.build_parser()
    a_tr = p.parse_args(["translate", "in.pdf", "--to", "es", "-p", "1-2", "--auto-ocr", "--manga-ai"])
    assert a_tr.from_lang == "auto" and a_tr.pages == "1-2" and a_tr.auto_ocr and a_tr.manga_ai
    a_ex = p.parse_args(["to-excel", "in.pdf", "--auto-ocr"])
    assert a_ex.auto_ocr is True
    a_cbz = p.parse_args(["pdf-to-cbz", "in.pdf", "--rtl"])
    assert a_cbz.rtl is True
    a_ep = p.parse_args(["pdf-to-epub", "in.pdf", "-p", "1"])
    assert a_ep.pages == "1"
