# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Unified Offline E-Book Engine (EPUB 2/3, FB2 / FB2.ZIP, DRM-free MOBI/AZW, Typesetting).

Provides structured e-book parsing, XXE/zip-slip-safe asset loading, HTML
sanitization for ZPDF Reading View, pure-Python PalmDB/PalmDOC/MOBI6/EXTH
decoding, rich ReportLab book typesetting with page presets and running
headers, and flowing PDF -> BookDocument extraction for EPUB export and
reflowable Reading View.
"""
from __future__ import annotations

import base64
import html as html_mod
import io
import logging
import posixpath
import re
import struct
import textwrap
import urllib.parse
import xml.etree.ElementTree as ET
import xml.parsers.expat as _expat
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

from pdfmanager import core, fonts, outline, progress

_LOG = logging.getLogger("zpdf")

EBOOK_EXTS = frozenset({".epub", ".fb2", ".fb2.zip", ".mobi", ".prc", ".azw", ".azw3"})

MAX_EBOOK_ENTRIES = 4000
MAX_EBOOK_UNCOMPRESSED_BYTES = 256_000_000
MAX_ENTRY_BYTES = 64_000_000
MAX_ASSET_COUNT = 600
MAX_ASSET_BYTES = 32_000_000

_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

BOOK_PRESETS: dict[str, tuple[float, float]] = {
    "letter": (612.0, 792.0),
    "a4": (595.28, 841.89),
    "trade_6x9": (432.0, 648.0),
    "digest": (396.0, 612.0),
    "a5": (419.53, 595.28),
    "ereader": (340.0, 468.0),
}

PRESET_DEFAULT_MARGIN: dict[str, float] = {
    "letter": 54.0,
    "a4": 54.0,
    "trade_6x9": 44.0,
    "digest": 40.0,
    "a5": 38.0,
    "ereader": 28.0,
}

_RTL_LANGS = frozenset({"ar", "he", "iw", "fa", "ur", "yi", "ps", "sd"})


def ebook_ext(path) -> str:
    """Return normalized lower extension, handling compound ``.fb2.zip``."""
    name = Path(path).name.lower()
    if name.endswith(".fb2.zip"):
        return ".fb2.zip"
    return Path(name).suffix.lower()


def book_stem(path) -> str:
    """Return file stem stripping ``.fb2.zip`` cleanly."""
    name = Path(path).name
    if name.lower().endswith(".fb2.zip"):
        return name[:-8]
    return Path(name).stem


def is_ebook(path) -> bool:
    """Return True if ``path`` is a supported e-book extension."""
    return ebook_ext(path) in EBOOK_EXTS


def _safe_zip_name(name: str) -> str:
    norm = str(name or "").replace("\\", "/")
    if "\x00" in norm or norm.startswith("/") or norm.startswith("~") or re.match(r"^[A-Za-z]:", norm):
        raise core.PdfManagerError(f"Archive contains unsafe path: {name!r}")
    if any(part == ".." for part in norm.split("/")):
        raise core.PdfManagerError(f"Archive contains unsafe path: {name!r}")
    return norm


def _read_zip_member(zf: zipfile.ZipFile, member_or_info, max_bytes: int = MAX_ENTRY_BYTES) -> bytes:
    """Stream-read a ZIP entry enforcing ``max_bytes`` regardless of forged headers."""
    chunks: list[bytes] = []
    got = 0
    with zf.open(member_or_info, "r") as fh:
        while True:
            buf = fh.read(65536)
            if not buf:
                break
            got += len(buf)
            if got > max_bytes:
                raise core.PdfManagerError("Archive entry exceeds safe uncompressed size limit")
            chunks.append(buf)
    return b"".join(chunks)


def _safe_xml_root(data: bytes) -> ET.Element:
    """Parse XML bytes safely, rejecting internal DTD subsets and entity declarations."""
    def _reject_dtd(*_args, **_kwargs):
        raise core.PdfManagerError(
            "XML document contains forbidden DTD/entity declarations (undefined entity blocked)"
        )

    def _on_doctype(_name, _sysid, _pubid, has_internal_subset):
        if has_internal_subset:
            _reject_dtd()

    ep = _expat.ParserCreate()
    ep.StartDoctypeDeclHandler = _on_doctype
    ep.EntityDeclHandler = _reject_dtd
    ep.UnparsedEntityDeclHandler = _reject_dtd
    ep.ExternalEntityRefHandler = _reject_dtd
    try:
        ep.Parse(data, True)
    except _expat.ExpatError:
        pass
    return ET.fromstring(data)


def _local_tag(tag) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1].lower()
    if ":" in tag:
        return tag.rsplit(":", 1)[-1].lower()
    return tag.lower()


def _sniff_image_mime(data: bytes) -> str | None:
    if not data or len(data) < 8:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == b"BM":
        return "image/bmp"
    return None


def _ext_for_mime(mime: str | None) -> str:
    m = (mime or "").split(";", 1)[0].strip().lower()
    return {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/svg+xml": ".svg",
        "image/bmp": ".bmp",
    }.get(m, ".bin")


def _mime_for_path(path: str) -> str:
    ext = Path(path).suffix.lower()
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".bmp": "image/bmp",
    }.get(ext, "application/octet-stream")


def _resolve_rel(base_dir: str, rel_href: str) -> str:
    raw = urllib.parse.unquote(str(rel_href or "").split("#", 1)[0].split("?", 1)[0]).strip().replace("\\", "/")
    if not raw or raw.startswith(("http://", "https://", "data:", "mailto:", "javascript:", "vbscript:")):
        return ""
    raw = raw.lstrip("/") if raw.startswith("/") and not base_dir else raw
    joined = posixpath.normpath(posixpath.join(base_dir, raw)) if base_dir else posixpath.normpath(raw)
    while joined.startswith("./"):
        joined = joined[2:]
    if joined == "." or joined.startswith("..") or "/../" in joined:
        return ""
    return joined


def _natural_key(text: str):
    return [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", str(text))]


def _normalize_meta(raw: dict) -> dict:
    authors = [str(a).strip() for a in (raw.get("authors") or []) if str(a).strip()]
    author = raw.get("author") or ", ".join(authors)
    if author and not authors:
        authors = [a.strip() for a in author.split(",") if a.strip()]
    subjects = []
    seen_s = set()
    for s in raw.get("subjects") or []:
        t = " ".join(str(s or "").split())[:48]
        if t and t.lower() not in seen_s:
            seen_s.add(t.lower())
            subjects.append(t)
    wc = max(0, int(raw.get("word_count") or 0))
    est_min = max(1, round(wc / 230.0)) if wc > 0 else 0
    return {
        "title": str(raw.get("title") or "").strip(),
        "authors": authors,
        "author": author,
        "series": str(raw.get("series") or "").strip(),
        "series_index": str(raw.get("series_index") or "").strip(),
        "publisher": str(raw.get("publisher") or "").strip(),
        "language": str(raw.get("language") or "").strip(),
        "description": str(raw.get("description") or "").strip(),
        "subjects": subjects,
        "isbn": str(raw.get("isbn") or "").strip(),
        "published": str(raw.get("published") or "").strip(),
        "rtl": bool(raw.get("rtl")),
        "format": str(raw.get("format") or "").strip().lower(),
        "word_count": wc,
        "est_read_min": est_min,
    }


def _runs_text(runs: list[tuple[str, set[str], str | None]]) -> str:
    return "".join(t for t, _, _ in runs)


def _runs_to_rl_xml(runs: list[tuple[str, set[str], str | None]], *, rtl: bool = False) -> str:
    """Convert [(text, style_set, href_or_None)] into strictly balanced ReportLab XML."""
    parts: list[str] = []
    for text, styles, href in runs:
        if not text:
            continue
        clean = _XML_CTRL_RE.sub("", text)
        if rtl:
            try:
                from pdfmanager.translate import layout as tr_layout

                clean = tr_layout._shape_rtl(clean, "ar")
            except Exception as _exc:
                _LOG.debug("ebooks.rtl_shape: %s", _exc)
        frag = _xml_escape(clean).replace("\n", "<br/>")
        if not frag:
            continue
        if "code" in styles:
            frag = f'<font name="Courier">{frag}</font>'
        if "b" in styles:
            frag = f"<b>{frag}</b>"
        if "i" in styles:
            frag = f"<i>{frag}</i>"
        if "u" in styles:
            frag = f"<u>{frag}</u>"
        if "strike" in styles:
            frag = f"<strike>{frag}</strike>"
        if "sup" in styles:
            frag = f"<super>{frag}</super>"
        if "sub" in styles:
            frag = f"<sub>{frag}</sub>"
        if href and (href.startswith("http://") or href.startswith("https://")):
            esc_href = html_mod.escape(href, quote=True)
            frag = f'<a href="{esc_href}" color="#1f4fd8">{frag}</a>'
        parts.append(frag)
    return "".join(parts)



__all__ = ['_LOG', 'EBOOK_EXTS', 'MAX_EBOOK_ENTRIES', 'MAX_EBOOK_UNCOMPRESSED_BYTES', 'MAX_ENTRY_BYTES', 'MAX_ASSET_COUNT', 'MAX_ASSET_BYTES', '_XML_CTRL_RE', 'BOOK_PRESETS', 'PRESET_DEFAULT_MARGIN', '_RTL_LANGS', 'ebook_ext', 'book_stem', 'is_ebook', '_safe_zip_name', '_read_zip_member', '_safe_xml_root', '_local_tag', '_sniff_image_mime', '_ext_for_mime', '_mime_for_path', '_resolve_rel', '_natural_key', '_normalize_meta', '_runs_text', '_runs_to_rl_xml']
