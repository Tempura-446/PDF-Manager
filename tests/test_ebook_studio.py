# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""E-Book Studio full-stack tests: EPUB/FB2/MOBI/PDF roundtrips, Bookshelf 3.0, TTS, API, CLI & Playwright E2E."""

import base64
import io
import json
import struct
import threading
import urllib.error
import urllib.request
import wave
import zipfile
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen import canvas as rl_canvas

from pdfmanager import appdata, bookshelf, core, ebooks, epub, gui, library_index, tts
from pdfmanager.cli import parser as cli_parser


def _png_bytes(color=(38, 92, 168), size=(220, 300)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _make_rich_epub(
    path: Path,
    *,
    reverse_spine: bool = False,
    use_nav: bool = True,
    use_ncx: bool = True,
    subject: str = "Astrophysics",
    title: str = "Orbital Horizons",
    author: str = "Dr. Linnea Vance",
) -> Path:
    cov = _png_bytes((26, 74, 140), (240, 340))
    fig = _png_bytes((190, 95, 50), (160, 100))

    ch1_name = "ch_zeta_one.xhtml" if reverse_spine else "ch1.xhtml"
    ch2_name = "ch_alpha_two.xhtml" if reverse_spine else "ch2.xhtml"

    ch1_html = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Chapter One — Observatory</title></head>
<body>
  <h1>Chapter One &mdash; The Observatory</h1>
  <p>Stargazers measured <strong>parallax shift</strong> and <em>spectral lines</em> using <code>zpdf-calc</code>.</p>
  <blockquote><p>Ad astra per aspera through deep space.</p></blockquote>
  <pre><code>orbit_v = 7.66  # km/s low Earth velocity</code></pre>
  <table>
    <tr><th>Star</th><th>Spectral Class</th></tr>
    <tr><td>Sirius</td><td>A1V</td></tr>
  </table>
  <ul><li>Alpha survey mirror</li><li>Beta cryogenic detector</li></ul>
  <hr/>
  <figure>
    <img src="images/fig.png" alt="Orbit Figure"/>
    <figcaption>Detector calibration plot</figcaption>
  </figure>
  <p>Primary distance measurement<a epub:type="noteref" href="#fn1">[1]</a> confirmed orbital drift.</p>
  <aside epub:type="footnote" id="fn1"><p>Measured at 0.379 arcseconds in the 2026 baseline.</p></aside>
</body>
</html>"""

    ch2_html = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><title>Chapter Two — Return Telemetry</title></head>
<body>
  <h1>Chapter Two — Return Telemetry</h1>
  <p>Centauri beacon phrase verified uniquely inside spine chapter two.</p>
  <ol><li>First ignition step</li><li>Second capture burn</li></ol>
</body>
</html>"""

    nav_xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Contents</title></head>
<body>
  <nav epub:type="toc" id="toc">
    <ol>
      <li><a href="{ch1_name}">Chapter One — The Observatory</a></li>
      <li><a href="{ch2_name}">Chapter Two — Return Telemetry</a></li>
    </ol>
  </nav>
</body>
</html>"""

    toc_ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="urn:uuid:11112222-3333-4444-5555-666677778888"/></head>
  <docTitle><text>{title}</text></docTitle>
  <navMap>
    <navPoint id="n1" playOrder="1">
      <navLabel><text>Chapter One — The Observatory</text></navLabel>
      <content src="{ch1_name}"/>
    </navPoint>
    <navPoint id="n2" playOrder="2">
      <navLabel><text>Chapter Two — Return Telemetry</text></navLabel>
      <content src="{ch2_name}"/>
    </navPoint>
  </navMap>
</ncx>"""

    nav_item = '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>' if use_nav else ""
    ncx_item = '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>' if use_ncx else ""
    spine_attr = ' toc="ncx"' if use_ncx else ""

    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="uid">urn:uuid:11112222-3333-4444-5555-666677778888</dc:identifier>
    <dc:title>{title}</dc:title>
    <dc:creator>{author}</dc:creator>
    <dc:language>en</dc:language>
    <dc:subject>{subject}</dc:subject>
    <dc:description>Offline astronomy field notes for long journeys.</dc:description>
    <meta property="belongs-to-collection">Deep Sky Cycle</meta>
    <meta property="group-position">2</meta>
    <meta name="cover" content="cov"/>
  </metadata>
  <manifest>
    {nav_item}
    {ncx_item}
    <item id="cov" href="images/cover.png" media-type="image/png" properties="cover-image"/>
    <item id="fig" href="images/fig.png" media-type="image/png"/>
    <item id="c1" href="{ch1_name}" media-type="application/xhtml+xml"/>
    <item id="c2" href="{ch2_name}" media-type="application/xhtml+xml"/>
  </manifest>
  <spine{spine_attr}>
    <itemref idref="c1"/>
    <itemref idref="c2"/>
  </spine>
</package>"""

    container = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        if use_nav:
            zf.writestr("OEBPS/nav.xhtml", nav_xhtml, compress_type=zipfile.ZIP_DEFLATED)
        if use_ncx:
            zf.writestr("OEBPS/toc.ncx", toc_ncx, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr(f"OEBPS/{ch1_name}", ch1_html, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr(f"OEBPS/{ch2_name}", ch2_html, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/images/cover.png", cov, compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/images/fig.png", fig, compress_type=zipfile.ZIP_DEFLATED)
    return path


def _make_fb2_bytes(*, malicious_xxe: bool = False) -> bytes:
    cov_b64 = base64.b64encode(_png_bytes((90, 45, 130), (180, 260))).decode("ascii")
    doctype = '<!DOCTYPE FictionBook [ <!ENTITY secret SYSTEM "file:///etc/passwd"> ]>\n' if malicious_xxe else ""
    xxe_ref = " Probe &secret; end." if malicious_xxe else ""
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
{doctype}<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
  <description>
    <title-info>
      <genre>sf_space</genre>
      <author><first-name>Elena</first-name><last-name>Rostova</last-name></author>
      <book-title>Starlight Chronicles</book-title>
      <annotation><p>Expedition logs from Europa basin.</p></annotation>
      <coverpage><image l:href="#cover.png"/></coverpage>
      <lang>en</lang>
    </title-info>
  </description>
  <body>
    <section>
      <title><p>Opening Sky</p></title>
      <epigraph><p>Look upward into quiet ice.</p></epigraph>
      <p>Orbit established above Europa manifold.{xxe_ref}</p>
      <poem><stanza><v>Silver light falls softly</v><v>Over frozen oceans</v></stanza></poem>
    </section>
  </body>
  <body name="notes">
    <section>
      <title><p>Note 1</p></title>
      <p>Europa orbital resonance 1:2:4 confirmed.</p>
    </section>
  </body>
  <binary id="cover.png" content-type="image/png">{cov_b64}</binary>
</FictionBook>"""
    return xml.encode("utf-8")


def _make_synthetic_mobi(
    path: Path,
    *,
    title: str = "Kindle Voyager",
    author: str = "Arthur C. Tester",
    body_html: str = "<html><body><h1>Prologue</h1><p>DRM-free PalmDOC chapter payload for MOBI test.</p></body></html>",
    encrypted: bool = False,
) -> Path:
    html_bytes = body_html.encode("utf-8")
    cov_bytes = _png_bytes((40, 110, 70), (180, 250))

    exth_items = []
    for tag_id, val in ((503, title.encode("utf-8")), (100, author.encode("utf-8")), (201, struct.pack(">I", 0))):
        rec = struct.pack(">II", tag_id, 8 + len(val)) + val
        exth_items.append(rec)
    exth_body = b"EXTH" + struct.pack(">II", 12 + sum(len(x) for x in exth_items), len(exth_items)) + b"".join(exth_items)

    mobi_hdr = bytearray(232)
    mobi_hdr[0:4] = b"MOBI"
    struct.pack_into(">I", mobi_hdr, 4, 232)
    struct.pack_into(">I", mobi_hdr, 8, 2)
    struct.pack_into(">I", mobi_hdr, 12, 65001)  # UTF-8
    struct.pack_into(">I", mobi_hdr, 92, 2)       # first_image_idx = rec 2
    struct.pack_into(">I", mobi_hdr, 112, 0x40)   # exth_flags

    palmdoc = struct.pack(">HHIHHHH", 1, 0, len(html_bytes), 1, 4096, 2 if encrypted else 0, 0)
    rec0 = palmdoc + bytes(mobi_hdr) + exth_body

    records = [rec0, html_bytes, cov_bytes]
    num_rec = len(records)
    table_start = 78
    data_off = table_start + num_rec * 8
    header = bytearray(78)
    raw_name = title.encode("ascii", errors="ignore")[:31]
    header[:len(raw_name)] = raw_name
    header[60:68] = b"BOOKMOBI"
    struct.pack_into(">H", header, 76, num_rec)

    rec_table = bytearray()
    cur = data_off
    for idx, r in enumerate(records):
        rec_table.extend(struct.pack(">II", cur, idx))
        cur += len(r)
    path.write_bytes(bytes(header) + bytes(rec_table) + b"".join(records))
    return path


def _make_sample_pdf(path: Path, *, title: str = "PDF Roundtrip Novel") -> Path:
    c = rl_canvas.Canvas(str(path), pagesize=(612, 792))
    c.setTitle(title)
    c.setAuthor("Ada Compiler")
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 720, "Chapter One: Glass Observatory")
    c.setFont("Helvetica", 12)
    c.drawString(72, 690, "Telemetry beams synchronize across offline workstations.")
    c.bookmarkPage("ch1")
    c.addOutlineEntry("Chapter One: Glass Observatory", "ch1", level=0)
    c.showPage()

    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 720, "Chapter Two: Solar Array")
    c.setFont("Helvetica", 12)
    c.drawString(72, 690, "Reflowable EPUB chapters preserve headings and paragraphs.")
    c.bookmarkPage("ch2")
    c.addOutlineEntry("Chapter Two: Solar Array", "ch2", level=0)
    c.showPage()
    c.save()
    return path


def test_rich_epub_to_pdf_ncx_nav_footnotes(tmp_path):
    ep_ncx = _make_rich_epub(tmp_path / "ncx_only.epub", use_nav=False, use_ncx=True)
    ep_nav = _make_rich_epub(tmp_path / "nav_modern.epub", use_nav=True, use_ncx=False)

    parsed_ncx = ebooks.parse_ebook(ep_ncx)
    assert parsed_ncx["metadata"]["series"] == "Deep Sky Cycle"
    assert parsed_ncx["metadata"]["series_index"] == "2"
    assert len(parsed_ncx["toc"]) == 2
    assert parsed_ncx["toc"][0]["title"] == "Chapter One — The Observatory"
    ch0 = parsed_ncx["chapters"][0]
    assert "fn1" in ch0["footnotes"]
    assert "0.379 arcseconds" in ch0["footnotes"]["fn1"]
    assert 'data-asset-src="__ASSET__/OEBPS/images/fig.png"' in ch0["html"]

    parsed_nav = ebooks.parse_ebook(ep_nav)
    assert len(parsed_nav["toc"]) == 2

    out_pdf = tmp_path / "typeset_trade.pdf"
    res = ebooks.ebook_to_pdf(
        ep_ncx,
        out_pdf,
        preset="trade_6x9",
        font_family="serif",
        font_size=11.0,
        justify=True,
        running_headers=True,
        page_numbers=True,
        include_cover=True,
    )
    assert res["pages"] >= 3
    assert out_pdf.is_file()
    reader = PdfReader(str(out_pdf))
    full_txt = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "Sirius" in full_txt
    assert "orbit_v = 7.66" in full_txt
    assert "Alpha survey mirror" in full_txt
    assert len(reader.outline) >= 2


def test_pdf_to_epub_bidirectional_roundtrip(tmp_path):
    pdf_path = _make_sample_pdf(tmp_path / "source.pdf")
    epub_path = tmp_path / "exported.epub"
    res = epub.pdf_to_epub(
        pdf_path,
        epub_path,
        title="Converted Glass Novel",
        author="Ada Compiler",
        language="en",
        include_cover=True,
        extract_images=True,
        split_chapters=True,
    )
    assert epub_path.is_file()
    assert res["chapters"] >= 2

    with zipfile.ZipFile(epub_path, "r") as zf:
        infos = zf.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert zf.read("mimetype") == b"application/epub+zip"
        names = set(zf.namelist())
        assert "META-INF/container.xml" in names
        assert "OEBPS/content.opf" in names
        assert "OEBPS/nav.xhtml" in names
        assert "OEBPS/toc.ncx" in names

    reparsed = ebooks.parse_epub(epub_path)
    assert reparsed["metadata"]["title"] == "Converted Glass Novel"
    assert reparsed["metadata"]["author"] == "Ada Compiler"
    combined = " ".join(b.get("text", "") for c in reparsed["chapters"] for b in c.get("blocks", []))
    assert "Glass Observatory" in combined
    assert "Solar Array" in combined


def test_fb2_and_fb2_zip_plus_xxe_safety(tmp_path):
    fb2_xxe = tmp_path / "xxe_probe.fb2"
    fb2_xxe.write_bytes(_make_fb2_bytes(malicious_xxe=True))
    with pytest.raises(core.PdfManagerError, match="undefined entity"):
        ebooks.parse_fb2(fb2_xxe)

    # Doctype declaration without entity expansion is safely stripped without external resolution
    fb2_raw = tmp_path / "chronicles.fb2"
    raw_with_doctype = _make_fb2_bytes(malicious_xxe=False).replace(
        b"<FictionBook ",
        b'<!DOCTYPE FictionBook SYSTEM "file:///etc/passwd">\n<FictionBook ',
        1,
    )
    fb2_raw.write_bytes(raw_with_doctype)
    doc = ebooks.parse_fb2(fb2_raw)
    assert doc["metadata"]["title"] == "Starlight Chronicles"
    assert "Elena Rostova" in doc["metadata"]["author"]
    assert doc["cover_bytes"] is not None
    joined = " ".join(b.get("text", "") for c in doc["chapters"] for b in c.get("blocks", []))
    assert "Silver light falls softly" in joined

    fb2_zip = tmp_path / "chronicles.fb2.zip"
    with zipfile.ZipFile(fb2_zip, "w") as zf:
        zf.writestr("chronicles.fb2", _make_fb2_bytes(malicious_xxe=False))

    out_pdf = tmp_path / "chronicles.pdf"
    res = ebooks.fb2_to_pdf(fb2_zip, out_pdf, preset="a5")
    assert res["pages"] >= 1
    assert out_pdf.is_file()


def test_pure_python_mobi_and_drm_rejection(tmp_path):
    mobi_ok = _make_synthetic_mobi(tmp_path / "voyager.mobi")
    parsed = ebooks.parse_mobi(mobi_ok)
    assert parsed["metadata"]["title"] == "Kindle Voyager"
    assert "Arthur C. Tester" in parsed["metadata"]["author"]
    assert parsed["cover_bytes"] is not None
    txt = " ".join(b.get("text", "") for c in parsed["chapters"] for b in c.get("blocks", []))
    assert "DRM-free PalmDOC chapter payload" in txt

    out_pdf = tmp_path / "voyager.pdf"
    res = ebooks.mobi_to_pdf(mobi_ok, out_pdf, preset="ereader")
    assert res["pages"] >= 1
    assert out_pdf.is_file()

    mobi_drm = _make_synthetic_mobi(tmp_path / "locked.azw3", encrypted=True)
    with pytest.raises(core.PdfManagerError, match="DRM"):
        ebooks.parse_mobi(mobi_drm)


def test_bookshelf_30_recursive_filter_sort_and_fts5_spine(tmp_path, monkeypatch):
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")

    root = tmp_path / "library"
    nested = root / "scifi" / "deep"
    nested.mkdir(parents=True)

    ep_path = _make_rich_epub(
        nested / "horizons.epub",
        reverse_spine=True,
        title="Orbital Horizons",
        author="Zara Zenith",
        subject="Astrophysics",
    )
    fb2_path = nested / "europan.fb2.zip"
    with zipfile.ZipFile(fb2_path, "w") as zf:
        zf.writestr("europan.fb2", _make_fb2_bytes())
    mobi_path = _make_synthetic_mobi(root / "voyager.mobi", title="Alpha Voyager", author="Aaron Abel")
    pdf_path = _make_sample_pdf(root / "manual.pdf", title="Manual One")

    bookshelf.add_folder(str(root))
    all_scan = bookshelf.scan_library()
    assert all_scan["total_items"] == 4
    assert all_scan["format_counts"]["ebook"] == 3
    assert all_scan["format_counts"]["pdf"] == 1

    # Format filter & sorting
    epubs = bookshelf.scan_library(fmt="epub")
    assert [it["name"] for it in epubs["items"]] == ["horizons.epub"]
    ebooks_sorted = bookshelf.scan_library(fmt="ebook", sort="author")
    assert ebooks_sorted["items"][0]["name"] == "voyager.mobi"

    ep_id = epubs["items"][0]["id"]
    bookshelf.set_status(ep_id, "reading")
    assert len(bookshelf.scan_library(status="reading")["items"]) == 1
    details = bookshelf.get_book_details(ep_id)
    assert details["is_ebook"] is True
    assert details["metadata"]["title"] == "Orbital Horizons"
    assert len(details["toc"]) >= 2

    suggested = bookshelf.suggest_tags_for_book(ep_path)
    assert any("astrophysics" in t.lower() for t in suggested)

    # FTS5 spine-order chapter indexing (Centauri is in spine chapter 2 even though ch_alpha_two comes first alphabetically)
    library_index.sync_index(all_scan["items"])
    hits_ep = library_index.search_fts("Centauri beacon phrase", all_scan["items"]).get("results") or []
    assert hits_ep and hits_ep[0]["ext"] == "EPUB" and hits_ep[0]["page"] == 2
    assert (library_index.search_fts("Silver light falls softly", all_scan["items"]).get("results") or [])
    assert (library_index.search_fts("PalmDOC chapter payload", all_scan["items"]).get("results") or [])


def test_tts_direct_ebook_and_voice_schema(tmp_path):
    ep = _make_rich_epub(tmp_path / "audio_book.epub")
    fb2 = tmp_path / "audio_story.fb2"
    fb2.write_bytes(_make_fb2_bytes())

    ep_sents = tts.extract_readable_sentences(ep)
    assert any(s["page"] == 1 for s in ep_sents)
    assert any(s["page"] == 2 and "Centauri beacon" in s["text"] for s in ep_sents)

    ch1_only = tts.extract_readable_sentences(ep, pages="1")
    assert all(s["page"] == 1 for s in ch1_only)

    fb_sents = tts.extract_readable_sentences(fb2)
    assert any("Orbit established above Europa" in s["text"] for s in fb_sents)

    def _dummy_wav(_txt, out_wav, **_kw):
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(22050)
            wf.writeframes(b"\x00\x00" * 1102)
        return "mock_tts"

    out_wav = tmp_path / "book.wav"
    with mock.patch("pdfmanager.tts.synthesize_wav", side_effect=_dummy_wav):
        res = tts.export_audiobook(ep, out_wav)
    assert res["pages"] == 2
    assert out_wav.is_file()

    voices = tts.available_backends()["voices"]
    assert voices and all(isinstance(v, dict) and "id" in v and "label" in v for v in voices)


def test_ebook_studio_http_endpoints_and_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    lib_dir = tmp_path / "shelf"
    lib_dir.mkdir()
    ep_path = _make_rich_epub(lib_dir / "Orbital.epub")
    pdf_path = _make_sample_pdf(lib_dir / "Source.pdf")

    srv, _url = gui.make_server(port=0, open_paths=(ep_path, pdf_path))
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    tok = srv.token
    hdr = {"X-Pdfm-Token": tok}
    jhdr = {**hdr, "Content-Type": "application/json"}

    try:
        # Library filter/book/status endpoints
        req_add = urllib.request.Request(
            f"{base}/api/library/folder",
            data=json.dumps({"action": "add", "path": str(lib_dir)}).encode(),
            headers=jhdr,
            method="POST",
        )
        with urllib.request.urlopen(req_add, timeout=10) as r:
            lib = json.loads(r.read())
        ep_book = next(it for it in lib["items"] if it["name"] == "Orbital.epub")

        with urllib.request.urlopen(urllib.request.Request(f"{base}/api/library?fmt=epub&sort=title", headers=hdr), timeout=10) as r:
            assert len(json.loads(r.read())["items"]) == 1
        with urllib.request.urlopen(urllib.request.Request(f"{base}/api/library/book/{ep_book['id']}", headers=hdr), timeout=10) as r:
            assert json.loads(r.read())["metadata"]["title"] == "Orbital Horizons"
        with urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/library/status",
            data=json.dumps({"id": ep_book["id"], "status": "finished"}).encode(),
            headers=jhdr,
            method="POST",
        ), timeout=10) as r:
            assert json.loads(r.read())["progress"]["status"] == "finished"

        # Open EPUB & test Reading View structure + asset auth + export + annotations
        ep_fid, pdf_fid = list(srv.RequestHandlerClass.opened.items.keys())[:2]
        with urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/ebook/structure",
            data=json.dumps({"file_id": ep_fid}).encode(),
            headers=jhdr,
            method="POST",
        ), timeout=15) as r:
            struct_data = json.loads(r.read())
        assert struct_data["ok"] and struct_data["has_cover"]
        eb_token = struct_data["token"]

        # Asset request without token must return 403; with X-Pdfm-Token returns 200 PNG
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base}/api/ebook/asset/{eb_token}/__cover__", timeout=5)
        assert exc_info.value.code == 403
        with urllib.request.urlopen(urllib.request.Request(f"{base}/api/ebook/asset/{eb_token}/__cover__", headers=hdr), timeout=10) as r:
            assert r.status == 200
            assert r.read().startswith(b"\x89PNG")

        # Export typeset PDF & PDF->EPUB
        with urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/ebook/export-pdf",
            data=json.dumps({"file_id": ep_fid, "preset": "trade_6x9"}).encode(),
            headers=jhdr,
            method="POST",
        ), timeout=20) as r:
            assert r.read().startswith(b"%PDF-")

        with urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/ebook/to-epub",
            data=json.dumps({"file_id": pdf_fid, "title": "HTTP EPUB"}).encode(),
            headers=jhdr,
            method="POST",
        ), timeout=20) as r:
            assert r.read().startswith(b"PK")

        # Annotations POST & GET roundtrip
        ann_payload = {
            "book_id": struct_data["book_id"],
            "highlights": [{"id": "h1", "chapter": 0, "text": "parallax shift", "color": "mint", "note": "check"}],
            "bookmarks": [{"id": "b1", "chapter": 1, "ratio": 0.25, "label": "Ch 2"}],
        }
        with urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/ebook/annotations",
            data=json.dumps(ann_payload).encode(),
            headers=jhdr,
            method="POST",
        ), timeout=10) as r:
            assert json.loads(r.read())["ok"]
        with urllib.request.urlopen(urllib.request.Request(
            f"{base}/api/ebook/annotations?book_id={struct_data['book_id']}",
            headers=hdr,
        ), timeout=10) as r:
            got_ann = json.loads(r.read())
        assert got_ann["highlights"][0]["text"] == "parallax shift"
        assert got_ann["bookmarks"][0]["label"] == "Ch 2"

        # /api/run multipart smoke tests for pdf-to-epub & ebook-to-pdf
        for op_name, fname, data_bytes, magic in (
            ("pdf-to-epub", "Source.pdf", pdf_path.read_bytes(), b"PK"),
            ("ebook-to-pdf", "Orbital.epub", ep_path.read_bytes(), b"%PDF-"),
        ):
            boundary = b"----ZpdfTestBoundary"
            body = (
                b"--" + boundary + b'\r\nContent-Disposition: form-data; name="op"\r\n\r\n' + op_name.encode() + b"\r\n"
                + b"--" + boundary + b'\r\nContent-Disposition: form-data; name="files"; filename="' + fname.encode() + b'"\r\nContent-Type: application/octet-stream\r\n\r\n'
                + data_bytes + b"\r\n--" + boundary + b"--\r\n"
            )
            req_run = urllib.request.Request(
                f"{base}/api/run",
                data=body,
                headers={**hdr, "Content-Type": f"multipart/form-data; boundary={boundary.decode()}"},
                method="POST",
            )
            with urllib.request.urlopen(req_run, timeout=30) as r:
                assert r.read().startswith(magic)

        # CLI smoke tests
        parser = cli_parser.build_parser()
        cli_epub = tmp_path / "cli_out.epub"
        cli_pdf = tmp_path / "cli_out.pdf"
        args1 = parser.parse_args(["pdf-to-epub", str(pdf_path), "-o", str(cli_epub), "--json"])
        assert args1.func(args1) == 0 and cli_epub.is_file()
        args2 = parser.parse_args(["epub-to-pdf", str(ep_path), "-o", str(cli_pdf), "--preset", "a5", "--json"])
        assert args2.func(args2) == 0 and cli_pdf.is_file()
        args3 = parser.parse_args(["ebook-info", str(ep_path), "--json"])
        assert args3.func(args3) == 0
    finally:
        srv.shutdown()
        srv.server_close()


def test_ebook_studio_playwright_e2e(tmp_path, monkeypatch):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")

    lib_dir = tmp_path / "e2e-shelf"
    lib_dir.mkdir()
    _make_rich_epub(lib_dir / "Orbital_E2E.epub", title="Orbital E2E Edition")
    _make_sample_pdf(lib_dir / "Manual_E2E.pdf", title="Manual E2E")

    srv, url = gui.make_server(port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    tok = srv.token
    req = urllib.request.Request(
        f"{base}/api/library/folder",
        data=json.dumps({"action": "add", "path": str(lib_dir)}).encode(),
        headers={"Content-Type": "application/json", "X-Pdfm-Token": tok},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.status == 200

    try:
        with sync_playwright() as pw:
            browser = None
            launch_errors = []
            for kwargs in (
                {"args": ["--no-sandbox"]},
                {"args": ["--no-sandbox", "--disable-dev-shm-usage"]},
            ):
                try:
                    browser = pw.chromium.launch(**kwargs)
                    break
                except Exception as exc:
                    launch_errors.append(str(exc))
            if browser is None:
                raise RuntimeError("Could not launch Chromium:\n" + "\n".join(launch_errors))

            try:
                ctx = browser.new_context(viewport={"width": 1360, "height": 860})
                page = ctx.new_page()
                console_errors = []
                page_errors = []
                external_requests = []
                http_failures = []

                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on(
                    "response",
                    lambda resp: http_failures.append((resp.status, resp.url))
                    if resp.status >= 400
                    else None,
                )

                def _route(route):
                    if route.request.url.startswith((base, "blob:", "data:", "about:")):
                        route.continue_()
                    else:
                        external_requests.append(route.request.url)
                        route.abort()

                page.route("**/*", _route)
                page.goto(url, wait_until="domcontentloaded")

                # Verify Bookshelf 3.0 controls & open Book Details modal
                page.locator(".shelf-controls:not([hidden])").wait_for(state="visible", timeout=15000)
                page.locator(".shelf-sort-select").select_option("title")
                ep_card = page.locator(".shelf-card", has_text="Orbital").first
                ep_card.wait_for(state="visible", timeout=10000)
                ep_card.locator(".shelf-info-btn").click()
                modal = page.locator("dialog.book-detail-modal[open]")
                modal.wait_for(state="visible", timeout=5000)
                assert "Orbital" in modal.inner_text()
                modal.locator('button:has-text("Close")').click()
                modal.wait_for(state="detached", timeout=5000)

                # Click the EPUB shelf card -> auto-enters Reflowable E-Book Reading View
                ep_card.click()
                stage = page.locator(".rd-eb-stage:not([hidden])")
                stage.wait_for(state="visible", timeout=20000)
                page.wait_for_function(
                    """() => {
                        const img = document.querySelector('.rd-eb-hero-img');
                        return !!(img && img.src.startsWith('blob:') && img.complete && img.naturalWidth > 0);
                    }""",
                    timeout=15000,
                )

                # Aa popover: Slate theme, Bionic Reading, 2-Col spread -> Scroll
                page.locator(".rd-eb-aabtn").click()
                aa_pop = page.locator(".rd-eb-aa-pop:not([hidden])")
                aa_pop.wait_for(state="visible", timeout=5000)
                aa_pop.locator('.rd-eb-themechip[data-theme="slate"]').click()
                assert stage.get_attribute("data-eb-theme") == "slate"

                bionic_cb = aa_pop.locator('label:has-text("Bionic Reading") input[type="checkbox"]')
                if not bionic_cb.is_checked():
                    bionic_cb.click()
                page.locator(".rd-eb-article .eb-bionic-lead").first.wait_for(state="attached", timeout=5000)

                aa_pop.locator('.rd-eb-optbtn[data-layout="spread"]').click()
                assert stage.get_attribute("data-eb-layout") == "spread"
                aa_pop.locator('.rd-eb-optbtn[data-layout="scroll"]').click()
                page.locator(".rd-eb-aabtn").click()

                # Inline footnote popover
                page.locator('.rd-eb-article a[data-epub-type="noteref"]').first.click()
                fn_pop = page.locator(".rd-eb-fn-pop:not([hidden])")
                fn_pop.wait_for(state="visible", timeout=5000)
                assert "0.379 arcseconds" in fn_pop.inner_text()

                # Read-Aloud bar: sleep timer & voice options contain human-readable labels (zero [object Object])
                page.locator(".rd-eb-listenbtn").click()
                tts_bar = page.locator(".rd-tts-bar:not([hidden])")
                tts_bar.wait_for(state="visible", timeout=5000)
                tts_bar.locator(".rd-tts-sleep").wait_for(state="visible", timeout=5000)
                page.wait_for_function(
                    "() => document.querySelectorAll('.rd-tts-voice option').length >= 4",
                    timeout=8000,
                )
                voice_labels = tts_bar.locator(".rd-tts-voice option").evaluate_all(
                    "els => els.map(e => (e.textContent || '').trim())"
                )
                assert len(voice_labels) >= 4
                assert all(lbl and "[object" not in lbl for lbl in voice_labels), voice_labels

                assert not external_requests, f"External requests: {external_requests}"
                assert not http_failures, f"HTTP failures: {http_failures}"
                assert not page_errors, f"Uncaught page errors: {page_errors}"
                assert not console_errors, f"Console errors: {console_errors}"
            finally:
                ctx_list = browser.contexts if hasattr(browser, "contexts") else []
                for c in list(ctx_list):
                    c.close()
                browser.close()
    finally:
        srv.shutdown()
        srv.server_close()
