# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Universal File Format Engine — convert 30+ document, e-book, office, data,
email, CAD, and multi-page image formats into PDF on the fly with bounded LRU caching.

Because every ZPDF feature (Reader, Turbo C++ Render, Kokoro-82M Read-Aloud,
Study/Anki, Obsidian KB Bundle, Smart Redline, OCR, Translation, Annotations,
Redaction, Signing, and Bookshelf FTS5/RAG) operates on PDFs, routing any
supported file through :func:`to_pdf_bytes_cached` unlocks the entire studio
for all 30+ formats 100% offline.
"""
from __future__ import annotations

import collections
import csv
import email
from email import policy as email_policy
import html as html_mod
import io
import json
import logging
import re
import tempfile
import threading
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_LOG = logging.getLogger("zpdf")

NATIVE_PDF_EXTS = frozenset({".pdf"})
EBOOK_COMIC_EXTS = frozenset({".cbz", ".cbr", ".epub", ".fb2", ".fb2.zip", ".mobi", ".prc", ".azw", ".azw3"})
OFFICE_EXTS = frozenset({
    ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt",
    ".odt", ".ods", ".odp", ".rtf",
})
TEXT_DATA_EXTS = frozenset({
    ".txt", ".md", ".markdown", ".csv", ".tsv",
    ".json", ".xml", ".yaml", ".yml", ".log",
})
WEB_MAIL_EXTS = frozenset({".html", ".htm", ".eml"})
IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif"})
MULTIPAGE_IMAGE_EXTS = frozenset({".tif", ".tiff"})
CAD_EXTS = frozenset({".dxf", ".dwg"})

CONVERTIBLE_EXTS = (
    EBOOK_COMIC_EXTS | OFFICE_EXTS | TEXT_DATA_EXTS | WEB_MAIL_EXTS | IMAGE_EXTS | CAD_EXTS
)
ALL_OPEN_EXTS = NATIVE_PDF_EXTS | CONVERTIBLE_EXTS

# Formats shown in Bookshelf folder scans (excludes loose single-frame screenshots like .png/.jpg)
BOOKSHELF_EXTS = (
    NATIVE_PDF_EXTS | EBOOK_COMIC_EXTS | OFFICE_EXTS | TEXT_DATA_EXTS
    | WEB_MAIL_EXTS | MULTIPAGE_IMAGE_EXTS | CAD_EXTS
)

# Static filename map so CodeQL never sees user-controlled path segments in temp files.
SAFE_INPUT_FILENAMES: dict[str, str] = {ext: f"input{ext}" for ext in sorted(ALL_OPEN_EXTS)}

_CACHE_LOCK = threading.Lock()
_CACHE: collections.OrderedDict[tuple, bytes] = collections.OrderedDict()
_INFLIGHT: dict[tuple, threading.Event] = {}
_CACHE_MAX = 12
_CACHE_MAX_BYTES = 150 * 1024 * 1024  # 150 MB cap


def clear_cache() -> None:
    """Drop all cached converted PDFs."""
    with _CACHE_LOCK:
        _CACHE.clear()


def cache_stats() -> dict:
    with _CACHE_LOCK:
        return {
            "entries": len(_CACHE),
            "bytes": sum(len(v) for v in _CACHE.values()),
            "max_entries": _CACHE_MAX,
            "max_bytes": _CACHE_MAX_BYTES,
        }


def file_ext(path) -> str:
    """Return normalized extension handling compound ``.fb2.zip`` archives."""
    name = Path(path).name.lower()
    if name.endswith(".fb2.zip"):
        return ".fb2.zip"
    return Path(name).suffix.lower()


def is_convertible(path) -> bool:
    return file_ext(path) in CONVERTIBLE_EXTS


def pdf_name(path) -> str:
    """The name of the PDF made from ``path``: "My book.fb2.zip" is "My book.pdf"."""
    name, ext = Path(path).name, file_ext(path)
    return (name[:-len(ext)] if ext and name.lower().endswith(ext) else name) + ".pdf"


def is_supported(path) -> bool:
    return file_ext(path) in ALL_OPEN_EXTS


# ---- Pure-Python lightweight PDF renderers (zero LibreOffice/Chromium required) ----

def _render_paragraphs_pdf(
    output_pdf: Path,
    title: str,
    blocks: list[tuple[str, str]],
) -> None:
    """Render ``blocks`` (list of ``(kind, text)`` where kind in
    ``{"h1", "h2", "meta", "body", "code"}``) into a crisp searchable PDF."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer
    import textwrap

    from pdfmanager import fonts

    styles = getSampleStyleSheet()
    style_cache: dict[tuple[str, str], ParagraphStyle] = {}

    def _style_for(kind_key: str, text_val: str) -> ParagraphStyle:
        fam = "mono" if kind_key == "code" else "sans"
        bold = kind_key in ("h1", "h2")
        try:
            fname = fonts.font_for(text_val, family=fam, bold=bold)
        except Exception:
            fname = "Courier" if kind_key == "code" else ("Helvetica-Bold" if bold else "Helvetica")
        ckey = (kind_key, fname)
        st = style_cache.get(ckey)
        if st is None:
            if kind_key == "h1":
                st = ParagraphStyle(f"ZPDFH1_{fname}", parent=styles["Heading1"], fontName=fname, fontSize=15, leading=19, spaceAfter=8)
            elif kind_key == "h2":
                st = ParagraphStyle(f"ZPDFH2_{fname}", parent=styles["Heading2"], fontName=fname, fontSize=12, leading=16, spaceBefore=8, spaceAfter=4)
            elif kind_key == "meta":
                st = ParagraphStyle(f"ZPDFMeta_{fname}", parent=styles["Normal"], fontName=fname, fontSize=9.5, leading=13, textColor="#4b5563", spaceAfter=3)
            elif kind_key == "code":
                st = ParagraphStyle(f"ZPDFCode_{fname}", parent=styles["Code"], fontName=fname, fontSize=8.5, leading=11.5, spaceAfter=6)
            else:
                st = ParagraphStyle(f"ZPDFBody_{fname}", parent=styles["Normal"], fontName=fname, fontSize=10.5, leading=14.5, spaceAfter=6)
            style_cache[ckey] = st
        return st

    story = []
    if title:
        story.append(Paragraph(html_mod.escape(title), _style_for("h1", title)))
        story.append(Spacer(1, 4))

    for kind, raw in blocks:
        if not raw or not raw.strip():
            continue
        if kind == "code":
            # Wrap long lines cleanly instead of silently truncating at 110 chars
            wrapped_lines: list[str] = []
            for ln in raw.splitlines():
                if len(ln) <= 104:
                    wrapped_lines.append(ln)
                else:
                    wrapped_lines.extend(textwrap.wrap(ln, width=104, replace_whitespace=False, drop_whitespace=False) or [""])
            st_code = _style_for("code", raw)
            for i in range(0, len(wrapped_lines), 45):
                chunk = "\n".join(wrapped_lines[i:i + 45])
                story.append(Preformatted(chunk, st_code))
            continue
        escaped = html_mod.escape(raw).replace("\n", "<br/>")
        story.append(Paragraph(escaped, _style_for(kind, raw)))

    if not story:
        story.append(Paragraph("(Empty document)", _style_for("body", "(Empty document)")))

    doc = SimpleDocTemplate(
        str(output_pdf),
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
        title=title or "Document",
    )
    doc.build(story)


def _safe_xml_root(data: bytes) -> ET.Element:
    """Parse XML bytes safely, unconditionally rejecting DTD/ENTITY declarations."""
    from xml.parsers import expat

    def _forbid(*_args, **_kwargs):
        raise ValueError("XML DTD/ENTITY declarations are not allowed")

    ep = expat.ParserCreate()
    ep.StartDoctypeDeclHandler = _forbid
    ep.EntityDeclHandler = _forbid
    ep.UnparsedEntityDeclHandler = _forbid
    ep.ExternalEntityRefHandler = _forbid
    ep.Parse(data, True)
    return ET.fromstring(data)


def fb2_to_pdf(src: Path, output_pdf: Path) -> None:
    """Convert a FictionBook (.fb2 / .fb2.zip) XML e-book into a searchable PDF."""
    from pdfmanager import ebooks

    ebooks.fb2_to_pdf(src, output_pdf)


def eml_to_pdf(src: Path, output_pdf: Path) -> None:
    """Convert a saved RFC 5322 email (.eml) into a searchable PDF."""
    msg = email.message_from_bytes(Path(src).read_bytes(), policy=email_policy.default)
    subject = str(msg.get("subject") or Path(src).stem)
    blocks: list[tuple[str, str]] = []
    for hdr in ("From", "To", "Cc", "Date"):
        val = msg.get(hdr)
        if val:
            blocks.append(("meta", f"{hdr}: {val}"))

    body_text = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get_content_disposition() or "")
            if disp == "attachment":
                fname = part.get_filename()
                if fname:
                    blocks.append(("meta", f"Attachment: {fname}"))
                continue
            if ctype == "text/plain" and not body_text:
                body_text = part.get_content() or ""
            elif ctype == "text/html" and not body_text:
                raw_html = part.get_content() or ""
                body_text = _strip_html(raw_html)
    else:
        raw = msg.get_content() or ""
        body_text = _strip_html(raw) if msg.get_content_type() == "text/html" else str(raw)

    for para in re.split(r"\r?\n\s*\r?\n", body_text.strip()):
        cleaned = " ".join(para.split())
        if cleaned:
            blocks.append(("body", cleaned))

    _render_paragraphs_pdf(output_pdf, subject, blocks)


def _strip_html(raw_html: str) -> str:
    txt = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)
    txt = re.sub(r"(?i)</(p|div|br|li|tr|h[1-6])>", "\n", txt)
    txt = re.sub(r"<[^>]+>", " ", txt)
    return html_mod.unescape(txt)


def _text_or_data_to_pdf(src: Path, output_pdf: Path) -> None:
    """Convert .txt, .md, .csv, .tsv, .json, .xml, .yaml, .log into a clean PDF."""
    ext = src.suffix.lower()
    raw = src.read_text(encoding="utf-8", errors="replace")
    blocks: list[tuple[str, str]] = []

    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        rows = list(csv.reader(io.StringIO(raw), delimiter=delim))
        lines = [" | ".join(cell.strip() for cell in r) for r in rows[:2000]]
        blocks.append(("code", "\n".join(lines)))
    elif ext == ".json":
        try:
            pretty = json.dumps(json.loads(raw), indent=2, ensure_ascii=False)
        except Exception:
            pretty = raw
        blocks.append(("code", pretty))
    elif ext in (".xml", ".yaml", ".yml", ".log"):
        blocks.append(("code", raw))
    elif ext in (".md", ".markdown"):
        for line in raw.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("# "):
                blocks.append(("h1", s[2:].strip()))
            elif s.startswith("## ") or s.startswith("### "):
                blocks.append(("h2", s.lstrip("#").strip()))
            else:
                blocks.append(("body", s))
    else:
        from pdfmanager import office

        office.text_to_pdf(src, output_pdf)
        return

    _render_paragraphs_pdf(output_pdf, src.name, blocks)


def _rtf_to_text(raw: str) -> str:
    """Extract readable text from RTF, skipping header/destination groups and decoding \\'hh escapes."""
    skip_dests = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer",
                  "headerl", "headerr", "headerf", "footerl", "footerr", "footerf", "listtable",
                  "listoverridetable", "revtbl", "rsidtbl", "generator", "datastore", "themedata"}
    out: list[str] = []
    stack: list[bool] = []  # whether current group is skipped
    skip = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "{":
            stack.append(skip)
            i += 1
            if i + 1 < n and raw[i:i + 2] == "\\*":
                skip = True
                i += 2
        elif ch == "}":
            skip = stack.pop() if stack else False
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = raw[i]
            if nxt in ("\\", "{", "}"):
                if not skip:
                    out.append(nxt)
                i += 1
            elif nxt == "'":
                hex_s = raw[i + 1:i + 3]
                if len(hex_s) == 2:
                    try:
                        b = bytes.fromhex(hex_s)
                        if not skip:
                            out.append(b.decode("cp1252", errors="replace"))
                        i += 3
                        continue
                    except ValueError:
                        pass
                i += 1
            elif nxt in ("\r", "\n"):
                if not skip:
                    out.append("\n")
                i += 1
            elif nxt == "~":
                if not skip:
                    out.append(" ")
                i += 1
            elif nxt.isalpha():
                j = i
                while j < n and raw[j].isalpha():
                    j += 1
                word = raw[i:j]
                k = j
                if k < n and raw[k] == "-":
                    k += 1
                while k < n and raw[k].isdigit():
                    k += 1
                if k < n and raw[k] == " ":
                    k += 1
                i = k
                if word in skip_dests:
                    skip = True
                elif not skip:
                    if word in ("par", "line"):
                        out.append("\n")
                    elif word == "tab":
                        out.append("\t")
                    elif word == "u" and j < k:
                        num_str = raw[j:k].strip()
                        try:
                            cp = int(num_str)
                            if cp < 0:
                                cp += 65536
                            if 0 <= cp <= 0x10FFFF:
                                out.append(chr(cp))
                        except ValueError:
                            pass
            else:
                i += 1
        elif ch in ("\r", "\n"):
            i += 1
        else:
            if not skip:
                out.append(ch)
            i += 1
    return "".join(out)


def _office_pure_python_fallback(src: Path, output_pdf: Path) -> bool:
    """Pure-Python offline fallback for .docx/.xlsx/.pptx/.odt/.rtf when LibreOffice is absent."""
    ext = src.suffix.lower()
    blocks: list[tuple[str, str]] = []
    if ext == ".rtf":
        raw = src.read_text(encoding="latin-1", errors="replace")
        plain = _rtf_to_text(raw)
        for para in re.split(r"\r?\n+", plain):
            s = " ".join(para.split())
            if s:
                blocks.append(("body", s))
        _render_paragraphs_pdf(output_pdf, src.stem, blocks)
        return True

    if not zipfile.is_zipfile(src):
        return False

    from pdfmanager.errors import PdfManagerError

    max_member_bytes = 32 * 1024 * 1024
    max_total_bytes = 64 * 1024 * 1024
    total_read = 0

    def _read_capped(zf: zipfile.ZipFile, member: str) -> bytes:
        nonlocal total_read
        chunks = []
        got = 0
        with zf.open(member, "r") as fh:
            while True:
                buf = fh.read(65536)
                if not buf:
                    break
                got += len(buf)
                total_read += len(buf)
                if got > max_member_bytes or total_read > max_total_bytes:
                    raise PdfManagerError("Office archive exceeds safe uncompressed size limit")
                chunks.append(buf)
        return b"".join(chunks)

    with zipfile.ZipFile(src, "r") as zf:
        all_names = zf.namelist()
        if len(all_names) > 4000:
            raise PdfManagerError("Office archive contains too many entries")
        names = set(all_names)
        if ext == ".docx" and "word/document.xml" in names:
            root = _safe_xml_root(_read_capped(zf, "word/document.xml"))
            for p in root.iter():
                if p.tag.endswith("}p") or p.tag == "p":
                    txt = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t") or t.tag == "t").strip()
                    if txt:
                        blocks.append(("body", txt))
        elif ext == ".odt" and "content.xml" in names:
            root = _safe_xml_root(_read_capped(zf, "content.xml"))
            for p in root.iter():
                if p.tag.endswith("}p") or p.tag.endswith("}h"):
                    txt = " ".join("".join(p.itertext()).split())
                    if txt:
                        blocks.append(("h2" if p.tag.endswith("}h") else "body", txt))
        elif ext == ".pptx":
            slides = sorted(
                (n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")),
                key=lambda s: int(re.search(r"(\d+)", Path(s).stem).group(1)) if re.search(r"(\d+)", Path(s).stem) else 0,
            )
            for idx, sname in enumerate(slides, 1):
                root = _safe_xml_root(_read_capped(zf, sname))
                texts = [t.text.strip() for t in root.iter() if (t.tag.endswith("}t") or t.tag == "t") and t.text and t.text.strip()]
                if texts:
                    blocks.append(("h2", f"Slide {idx}"))
                    blocks.append(("body", " ".join(texts)))
        elif ext == ".xlsx":
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                sroot = _safe_xml_root(_read_capped(zf, "xl/sharedStrings.xml"))
                for si in sroot.iter():
                    if si.tag.endswith("}si") or si.tag == "si":
                        shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
            sheets = sorted(
                (n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")),
                key=lambda s: int(re.search(r"(\d+)", Path(s).stem).group(1)) if re.search(r"(\d+)", Path(s).stem) else 0,
            )
            for idx, sname in enumerate(sheets, 1):
                root = _safe_xml_root(_read_capped(zf, sname))
                lines = []
                for row in root.iter():
                    if not (row.tag.endswith("}row") or row.tag == "row"):
                        continue
                    vals = []
                    for c in row:
                        t_attr = c.attrib.get("t", "")
                        if t_attr == "inlineStr":
                            is_el = next((ch for ch in c if ch.tag.endswith("}is") or ch.tag == "is"), None)
                            if is_el is not None:
                                inline_txt = "".join(
                                    t.text or "" for t in is_el.iter() if t.tag.endswith("}t") or t.tag == "t"
                                )
                                if inline_txt:
                                    vals.append(inline_txt)
                            continue
                        v_el = next((ch for ch in c if ch.tag.endswith("}v") or ch.tag == "v"), None)
                        if v_el is None or v_el.text is None:
                            continue
                        val = v_el.text
                        if t_attr == "s" and val.isdigit() and int(val) < len(shared):
                            val = shared[int(val)]
                        vals.append(val)
                    if vals:
                        lines.append(" | ".join(vals))
                if lines:
                    blocks.append(("h2", f"Sheet {idx}"))
                    blocks.append(("code", "\n".join(lines[:1500])))
        else:
            return False

    _render_paragraphs_pdf(output_pdf, src.stem, blocks)
    return True


def image_file_to_pdf(src: Path, output_pdf: Path) -> None:
    """Convert any image (including multi-page TIFFs & multi-frame GIFs) into a PDF
    streaming per frame with EXIF orientation, white-composited alpha, and 16-bit scaling."""
    from pdfmanager import core

    core.images_to_pdf([Path(src)], Path(output_pdf))


def to_pdf(src_path, output_pdf) -> Path:
    """Convert any supported non-PDF file into ``output_pdf``."""
    src = Path(src_path)
    out = Path(output_pdf)
    ext = file_ext(src)

    if ext == ".pdf":
        out.write_bytes(src.read_bytes())
        return out
    if ext == ".epub":
        from pdfmanager import epub

        epub.epub_to_pdf(src, out)
        return out
    if ext == ".cbz":
        from pdfmanager import cbz

        cbz.cbz_to_pdf(src, out)
        return out
    if ext == ".cbr":
        from pdfmanager import cbz

        cbz.cbr_to_pdf(src, out)
        return out
    if ext in (".fb2", ".fb2.zip"):
        fb2_to_pdf(src, out)
        return out
    if ext in (".mobi", ".prc", ".azw", ".azw3"):
        from pdfmanager import ebooks

        ebooks.mobi_to_pdf(src, out)
        return out
    if ext == ".eml":
        eml_to_pdf(src, out)
        return out
    if ext in TEXT_DATA_EXTS:
        _text_or_data_to_pdf(src, out)
        return out
    if ext in (".html", ".htm"):
        try:
            from pdfmanager import office

            office.html_to_pdf(src, out)
            return out
        except Exception as exc:
            _LOG.debug("universal html_to_pdf fallback for %s: %s", src.name, exc)
            plain = _strip_html(src.read_text(encoding="utf-8", errors="replace"))
            blocks = [("body", " ".join(p.split())) for p in re.split(r"\r?\n\s*\r?\n", plain) if p.strip()]
            _render_paragraphs_pdf(out, src.stem, blocks)
            return out
    if ext in OFFICE_EXTS:
        try:
            from pdfmanager import office

            office.office_to_pdf(src, out)
            return out
        except Exception as exc:
            _LOG.debug("universal office_to_pdf fallback for %s: %s", src.name, exc)
            if _office_pure_python_fallback(src, out):
                return out
            raise
    if ext in IMAGE_EXTS:
        image_file_to_pdf(src, out)
        return out
    if ext in CAD_EXTS:
        from pdfmanager import dxf

        dxf.drawing_to_pdf(src, out)
        return out
    raise ValueError(f"unsupported file type: {ext or '(none)'}")


def to_pdf_bytes_cached(path) -> bytes | Exception:
    """Convert ``path`` to PDF bytes with a bounded 150 MB thread-safe LRU cache
    and singleflight deduplication so concurrent callers share one conversion.

    Returns PDF ``bytes`` on success or the caught ``Exception`` on failure
    (preserving compatibility with ``reader_routes._get_cbz_open_cached``).
    """
    p = Path(path)
    try:
        st = p.stat()
    except OSError as exc:
        return exc

    if file_ext(p) == ".pdf":
        try:
            return p.read_bytes()
        except OSError as exc:
            return exc

    cache_key = (str(p.resolve()), st.st_mtime_ns, st.st_size)
    while True:
        with _CACHE_LOCK:
            hit = _CACHE.get(cache_key)
            if hit is not None:
                _CACHE.move_to_end(cache_key)
                return hit
            waiter = _INFLIGHT.get(cache_key)
            if waiter is None:
                my_event = threading.Event()
                _INFLIGHT[cache_key] = my_event
                break
        waiter.wait(timeout=120.0)

    try:
        with tempfile.TemporaryDirectory(prefix="pdfm-univ-") as tmp:
            out_path = Path(tmp) / "doc.pdf"
            try:
                to_pdf(p, out_path)
            except Exception as exc:  # noqa: BLE001 - report conversion failure cleanly
                return exc
            pdf_bytes = out_path.read_bytes()

        if len(pdf_bytes) <= _CACHE_MAX_BYTES:
            with _CACHE_LOCK:
                _CACHE[cache_key] = pdf_bytes
                _CACHE.move_to_end(cache_key)
                while len(_CACHE) > _CACHE_MAX or (
                    len(_CACHE) > 1 and sum(len(v) for v in _CACHE.values()) > _CACHE_MAX_BYTES
                ):
                    _CACHE.popitem(last=False)
        return pdf_bytes
    finally:
        with _CACHE_LOCK:
            ev = _INFLIGHT.pop(cache_key, None)
        if ev is not None:
            ev.set()


def extract_text_pages(path) -> list[tuple[int, str]]:
    """Extract ``[(page_num, text), ...]`` for Bookshelf FTS5 search & RAG indexing."""
    from pdfmanager import ebooks

    p = Path(path)
    ext = file_ext(p)
    if ext in (".cbz", ".cbr") or ext in IMAGE_EXTS:
        return []
    if ext in ebooks.EBOOK_EXTS:
        try:
            book = ebooks.parse_ebook(p, load_assets=False, parse_chapters=True)
            pages_out: list[tuple[int, str]] = []
            for idx, ch in enumerate(book.get("chapters") or (), 1):
                txt = " ".join(b.get("text") or "" for b in (ch.get("blocks") or ()) if b.get("text")).strip()
                if txt:
                    pages_out.append((idx, txt))
            return pages_out
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("universal.extract_text_pages ebook %s: %s", p, exc)
            return []
    if ext in TEXT_DATA_EXTS:
        raw = p.read_text(encoding="utf-8", errors="replace")
        # Split long text files into ~3500-char virtual pages for clean FTS5 snippets
        chunks = [raw[i:i + 3500] for i in range(0, len(raw), 3500)] or [""]
        return [(idx, ch) for idx, ch in enumerate(chunks, 1) if ch.strip()]
    if ext in (".html", ".htm"):
        plain = _strip_html(p.read_text(encoding="utf-8", errors="replace"))
        return [(1, plain)] if plain.strip() else []
    if ext == ".eml":
        msg = email.message_from_bytes(p.read_bytes(), policy=email_policy.default)
        parts = [str(msg.get("subject") or ""), str(msg.get("from") or "")]
        plain_parts: list[str] = []
        html_parts: list[str] = []
        if msg.is_multipart():
            for part in msg.walk():
                if str(part.get_content_disposition() or "") == "attachment":
                    continue
                ctype = part.get_content_type()
                if ctype == "text/plain":
                    plain_parts.append(str(part.get_content() or ""))
                elif ctype == "text/html":
                    html_parts.append(_strip_html(str(part.get_content() or "")))
        else:
            ctype = msg.get_content_type()
            content = str(msg.get_content() or "")
            if ctype == "text/html":
                html_parts.append(_strip_html(content))
            else:
                plain_parts.append(content)
        body_parts = plain_parts if any(s.strip() for s in plain_parts) else html_parts
        txt = "\n".join(x for x in [*parts, *body_parts] if x).strip()
        return [(1, txt)] if txt else []
    # For Office, CAD, etc., convert & read via PDFium
    pdf_bytes = to_pdf_bytes_cached(p)
    if isinstance(pdf_bytes, Exception):
        return []
    import pypdfium2 as pdfium
    from pdfmanager import core as _core

    out: list[tuple[int, str]] = []
    with _core.PDFIUM_LOCK:
        doc = pdfium.PdfDocument(pdf_bytes)
        try:
            for i in range(len(doc)):
                page = doc[i]
                try:
                    tp = page.get_textpage()
                    try:
                        t = (tp.get_text_range() or "").strip()
                        if t:
                            out.append((i + 1, t))
                    finally:
                        tp.close()
                finally:
                    page.close()
        finally:
            doc.close()
    return out
