# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""EPUB 2/3 converter & bidirectional PDF <-> EPUB 3.3 generator for ZPDF.

Maintains backward-compatible ``_ChapterParser`` and ``epub_to_pdf()`` entry
points while delegating parsing/typesetting to :mod:`pdfmanager.ebooks` and
adding full offline ``pdf_to_epub()`` EPUB 3.3 export with cover rendering,
extracted figures, stylesheet, EPUB 3 ``nav.xhtml``, and EPUB 2 ``toc.ncx``.
"""
from __future__ import annotations

import datetime
import html as html_mod
import io
import logging
import re
import uuid
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

from pdfmanager import core, ebooks, progress

_LOG = logging.getLogger("zpdf")

MAX_EPUB_ENTRIES = ebooks.MAX_EBOOK_ENTRIES
MAX_EPUB_UNCOMPRESSED_BYTES = 500_000_000


class _ChapterParser(HTMLParser):
    """Extract ordered ``(tag, text)`` blocks from EPUB XHTML for lightweight indexing."""

    BLOCK_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre", "div", "td", "th", "figcaption"}
    SKIP_TAGS = {"script", "style", "head", "nav"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self._skip_depth = 0
        self._cur_tag = None
        self._buf = []
        self.title = ""
        self._in_title = False

    def _flush(self):
        if not self._buf:
            self._cur_tag = None
            return
        text = " ".join("".join(self._buf).split())
        if text:
            tag = self._cur_tag or "p"
            self.blocks.append((tag, text))
        self._buf = []
        self._cur_tag = None

    def handle_starttag(self, tag, attrs):
        t = tag.lower().rsplit(":", 1)[-1]
        if t == "title":
            self._in_title = True
            return
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if t in ("img", "image"):
            self._flush()
            attr_map = {k.lower(): v for k, v in attrs}
            src = (
                attr_map.get("src")
                or attr_map.get("xlink:href")
                or attr_map.get("href")
                or ""
            )
            if src:
                self.blocks.append(("img", src))
            return
        if t == "br":
            self._buf.append("\n")
            return
        if t in self.BLOCK_TAGS:
            self._flush()
            self._cur_tag = t

    def handle_endtag(self, tag):
        t = tag.lower().rsplit(":", 1)[-1]
        if t == "title":
            self._in_title = False
            return
        if t in self.SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth:
            return
        if t in self.BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip_depth:
            return
        self._buf.append(data)


def epub_to_pdf(
    epub_path,
    output_pdf,
    *,
    preset="letter",
    font_family="serif",
    font_size=11.0,
    line_height=1.42,
    margin_pt=None,
    justify=False,
    running_headers=False,
    page_numbers=False,
    include_cover=True,
):
    """Convert an ``.epub`` e-book into a cleanly typeset PDF with nested chapter bookmarks."""
    book = ebooks.parse_epub(epub_path)
    return ebooks.render_book_to_pdf(
        book,
        output_pdf,
        preset=preset,
        font_family=font_family,
        font_size=font_size,
        line_height=line_height,
        margin_pt=margin_pt,
        justify=justify,
        running_headers=running_headers,
        page_numbers=page_numbers,
        include_cover=include_cover,
    )


_EPUB_CSS = """\
@charset "utf-8";
body {
  font-family: Georgia, "Liberation Serif", serif;
  line-height: 1.55;
  margin: 1.2em auto;
  max-width: 40em;
  padding: 0 0.8em;
  color: #1a1a1a;
}
h1, h2, h3, h4 {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.25;
  margin: 1.4em 0 0.6em;
  page-break-after: avoid;
}
p { margin: 0 0 0.85em; }
figure { margin: 1.2em 0; text-align: center; }
figure img { max-width: 100%; height: auto; }
table { border-collapse: collapse; width: 100%; margin: 1em 0; font-size: 0.9em; }
th, td { border: 1px solid #cbd5e1; padding: 0.35em 0.55em; text-align: left; }
th { background: #f1f5f9; font-weight: bold; }
pre, code { font-family: monospace; font-size: 0.9em; background: #f3f4f6; }
blockquote { border-left: 3px solid #94a3b8; margin: 1em 0; padding-left: 1em; color: #334155; }
"""


def _render_cover_jpeg(pdf_path: Path, password: str | None) -> bytes | None:
    try:
        import pypdfium2 as pdfium

        with core.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(pdf_path), password=password)
            try:
                if len(doc) <= 0:
                    return None
                page = doc[0]
                try:
                    pw, _ = page.get_size()
                    scale = max(1.0, min(2.2, 840.0 / max(pw, 1.0)))
                    bm = page.render(scale=scale)
                    try:
                        pil = bm.to_pil().convert("RGB")
                    finally:
                        bm.close()
                finally:
                    page.close()
            finally:
                doc.close()
        buf = io.BytesIO()
        pil.save(buf, format="JPEG", quality=86, optimize=True)
        return buf.getvalue()
    except Exception as exc:
        _LOG.debug("epub.pdf_to_epub.cover %s: %s", pdf_path, exc)
        return None


def _rewrite_chapter_html_for_epub(raw_html: str) -> str:
    """Convert Reading-View asset placeholders into standard relative EPUB XHTML paths."""
    # Replace placeholder data-asset-src="__ASSET__/images/fig.jpg" + dummy data src -> real src="images/fig.jpg"
    cleaned = re.sub(
        r'<img\b([^>]*?)data-asset-src="__ASSET__/([^"]+)"([^>]*?)>',
        lambda m: (
            "<img "
            + re.sub(r'\s*src="data:image/gif;base64,[^"]*"', "", m.group(1) + m.group(3)).strip()
            + f' src="{html_mod.unescape(m.group(2))}"/>'
        ),
        raw_html,
        flags=re.I,
    )
    # Close void HTML tags cleanly for XML/XHTML parsers
    cleaned = re.sub(r"<(br|hr)\s*>", r"<\1/>", cleaned, flags=re.I)
    return cleaned


def pdf_to_epub(
    pdf_path,
    output_epub,
    *,
    password=None,
    title=None,
    author=None,
    language="en",
    extract_images=True,
    include_cover=True,
    split_chapters=True,
    pages=None,
):
    """Convert a PDF document into a standards-compliant EPUB 3.3 + EPUB 2 NCX e-book."""
    src = Path(pdf_path)
    dst = Path(output_epub)
    if not src.is_file():
        raise core.PdfManagerError(f"PDF file not found: {src}")

    reader = core.open_pdf(src, password)
    total_pages = len(reader.pages)
    if total_pages <= 0:
        raise core.PdfManagerError(f"{src.name} has no pages")

    progress.report(0, 4, "extracting flowing PDF structure")
    book = ebooks.pdf_to_book_document(src, password=password, pages=pages, max_pages=400)
    meta = book["metadata"]

    book_title = (str(title or "").strip() or meta.get("title") or src.stem)[:200]
    book_author = (str(author or "").strip() or meta.get("author") or "ZPDF User")[:200]
    lang = re.sub(r"[^A-Za-z-]", "", str(language or meta.get("language") or "en")) or "en"

    chapters = list(book.get("chapters") or [])
    if not split_chapters and len(chapters) > 1:
        merged_html = "\n".join(ch["html"] for ch in chapters if ch.get("html"))
        merged_words = sum(ch.get("word_count", 0) for ch in chapters)
        chapters = [{
            "index": 0,
            "id": "pdf_0",
            "title": book_title,
            "href": "chapter_001.xhtml",
            "html": merged_html,
            "word_count": merged_words,
        }]

    assets = dict(book.get("assets") or {}) if extract_images else {}
    cover_bytes = _render_cover_jpeg(src, password) if include_cover else None

    book_uuid = f"urn:uuid:{uuid.uuid4()}"
    modified_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    manifest_entries = [
        '<item id="css" href="style.css" media-type="text/css"/>',
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
    ]
    spine_entries = []
    nav_lis = []
    ncx_points = []
    chap_files: list[tuple[str, str]] = []

    if cover_bytes:
        manifest_entries.append('<item id="cover-image" href="images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>')

    img_count = 0
    for idx_a, (akey, (abuf, amime)) in enumerate(assets.items(), 1):
        img_count += 1
        manifest_entries.append(
            f'<item id="img_{idx_a}" href="{_xml_escape(akey)}" media-type="{_xml_escape(amime)}"/>'
        )

    for idx, ch in enumerate(chapters, 1):
        fname = f"chapter_{idx:03d}.xhtml"
        cid = f"ch_{idx}"
        ctitle = (ch.get("title") or f"Chapter {idx}").strip()[:120]
        body_html = _rewrite_chapter_html_for_epub(ch.get("html") or "")
        if not extract_images:
            body_html = re.sub(r"<figure\b[^>]*>.*?</figure>", "", body_html, flags=re.I | re.S)
            body_html = re.sub(r"<img\b[^>]*>", "", body_html, flags=re.I)

        xhtml = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{_xml_escape(lang)}" lang="{_xml_escape(lang)}">\n'
            f'<head><meta charset="utf-8"/><title>{_xml_escape(ctitle)}</title>'
            '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
            f'<body>\n{body_html}\n</body>\n</html>\n'
        )
        chap_files.append((f"OEBPS/{fname}", xhtml))
        manifest_entries.append(f'<item id="{cid}" href="{fname}" media-type="application/xhtml+xml"/>')
        spine_entries.append(f'<itemref idref="{cid}"/>')
        nav_lis.append(f'      <li><a href="{fname}">{_xml_escape(ctitle)}</a></li>')
        ncx_points.append(
            f'    <navPoint id="np-{idx}" playOrder="{idx}">\n'
            f'      <navLabel><text>{_xml_escape(ctitle)}</text></navLabel>\n'
            f'      <content src="{fname}"/>\n'
            '    </navPoint>'
        )

    nav_xhtml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{_xml_escape(lang)}">\n'
        f'<head><meta charset="utf-8"/><title>Table of Contents</title>'
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        '<body>\n'
        '  <nav epub:type="toc" id="toc">\n'
        '    <h1>Table of Contents</h1>\n'
        '    <ol>\n'
        + "\n".join(nav_lis)
        + '\n    </ol>\n'
        '  </nav>\n'
        '</body>\n</html>\n'
    )

    toc_ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        '  <head>\n'
        f'    <meta name="dtb:uid" content="{_xml_escape(book_uuid)}"/>\n'
        '    <meta name="dtb:depth" content="1"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        '  </head>\n'
        f'  <docTitle><text>{_xml_escape(book_title)}</text></docTitle>\n'
        '  <navMap>\n'
        + "\n".join(ncx_points)
        + '\n  </navMap>\n'
        '</ncx>\n'
    )

    cover_meta = '<meta name="cover" content="cover-image"/>\n    ' if cover_bytes else ""
    content_opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="pub-id">{_xml_escape(book_uuid)}</dc:identifier>\n'
        f'    <dc:title>{_xml_escape(book_title)}</dc:title>\n'
        f'    <dc:creator>{_xml_escape(book_author)}</dc:creator>\n'
        f'    <dc:language>{_xml_escape(lang)}</dc:language>\n'
        f'    {cover_meta}<meta property="dcterms:modified">{modified_iso}</meta>\n'
        '  </metadata>\n'
        '  <manifest>\n    '
        + "\n    ".join(manifest_entries)
        + '\n  </manifest>\n'
        '  <spine toc="ncx">\n    '
        + "\n    ".join(spine_entries)
        + '\n  </spine>\n'
        '</package>\n'
    )

    container_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        '  <rootfiles>\n'
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        '  </rootfiles>\n'
        '</container>\n'
    )

    progress.report(3, 4, "writing EPUB 3.3 archive")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dst, "w") as zf:
        # OCF specification requires `mimetype` as first uncompressed entry without extra fields
        zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", toc_ncx.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/style.css", _EPUB_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        if cover_bytes:
            zf.writestr("OEBPS/images/cover.jpg", cover_bytes, compress_type=zipfile.ZIP_DEFLATED)
        for akey, (abuf, _) in assets.items():
            zf.writestr(f"OEBPS/{akey}", abuf, compress_type=zipfile.ZIP_DEFLATED)
        for arc_name, xhtml_str in chap_files:
            zf.writestr(arc_name, xhtml_str.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

    return {
        "output": str(dst),
        "chapters": len(chapters),
        "pages": total_pages,
        "images": img_count,
        "title": book_title,
        "author": book_author,
    }
