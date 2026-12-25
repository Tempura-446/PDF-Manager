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


# ---------------------------------------------------------------------------
# Rich XHTML -> Sanitized Reading View HTML + Structured ReportLab Blocks
# ---------------------------------------------------------------------------

_ALLOWED_HTML_TAGS = frozenset({
    "h1", "h2", "h3", "h4", "h5", "h6",
    "p", "div", "section", "article", "header", "footer", "aside", "main",
    "blockquote", "pre", "code", "tt", "kbd", "samp",
    "ul", "ol", "li", "dl", "dt", "dd",
    "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption",
    "figure", "figcaption", "hr", "br",
    "span", "a", "b", "strong", "i", "em", "u", "s", "del", "ins",
    "sup", "sub", "small", "mark", "cite", "q", "abbr",
    "img", "image",
})
_VOID_TAGS = frozenset({"hr", "br", "img"})
_DROP_SUBTREE_TAGS = frozenset({"script", "style", "iframe", "object", "embed", "applet", "form", "noscript", "head"})
_INLINE_STYLE_ALLOW = frozenset({"text-align", "font-style", "font-weight", "text-indent"})
_SAFE_ALIGN = frozenset({"left", "right", "center", "justify"})


def _sanitize_style(raw_style: str) -> str:
    kept: list[str] = []
    for decl in str(raw_style or "").split(";"):
        if ":" not in decl:
            continue
        k, v = decl.split(":", 1)
        prop = k.strip().lower()
        val = v.strip()
        if prop not in _INLINE_STYLE_ALLOW:
            continue
        if re.search(r"(url\s*\(|expression|javascript|vbscript|[<>])", val, re.I):
            continue
        if len(val) <= 32:
            kept.append(f"{prop}:{val}")
    return ";".join(kept)


def _extract_align(attr_map: dict[str, str]) -> str:
    align = (attr_map.get("align") or "").strip().lower()
    if align in _SAFE_ALIGN:
        return align
    style = attr_map.get("style") or ""
    m = re.search(r"text-align\s*:\s*(left|right|center|justify)", style, re.I)
    return m.group(1).lower() if m else ""


class _RichXhtmlExtractor(HTMLParser):
    """Dual-purpose HTML parser:
    1) Produces sanitized, self-contained HTML for ZPDF Reflowable Reading View
       (rewriting images cleanly to ``data-asset-src`` + extracting footnotes).
    2) Produces structured rich blocks (with balanced inline style runs, tables,
       preformatted blocks, ordered/unordered nested lists, figures, and hrs)
       for ReportLab book typesetting.
    """

    _INLINE_MAP = {
        "b": "b", "strong": "b",
        "i": "i", "em": "i", "cite": "i",
        "u": "u", "ins": "u",
        "s": "strike", "del": "strike", "strike": "strike",
        "sup": "sup",
        "sub": "sub",
        "code": "code", "tt": "code", "kbd": "code", "samp": "code",
    }

    def __init__(self, *, base_dir: str = "", asset_map: dict[str, str] | None = None,
                 asset_url_prefix: str = "__ASSET__/"):
        super().__init__(convert_charrefs=True)
        self.base_dir = base_dir
        self.asset_map = asset_map if asset_map is not None else {}
        self.asset_url_prefix = asset_url_prefix

        self.title = ""
        self.blocks: list[dict] = []
        self.footnotes: dict[str, str] = {}
        self.html_parts: list[str] = []

        self._in_title = False
        self._drop_depth = 0
        self._head_depth = 0
        self._nav_depth = 0
        self._sanitize_stack: list[str] = []

        # Inline run extraction state
        self._style_stack: list[tuple[str, str | None]] = []
        self._link_stack: list[str | None] = []
        self._cur_block: dict | None = None
        self._cur_runs: list[tuple[str, set[str], str | None]] = []
        self._quote_depth = 0
        self._pre_depth = 0
        self._list_stack: list[tuple[str, int]] = []  # ("ul"|"ol", counter)

        # Table extraction state
        self._in_table = False
        self._table_rows: list[list[str]] = []
        self._table_has_header = False
        self._in_row = False
        self._cur_row: list[str] = []
        self._in_cell = False
        self._cell_buf: list[str] = []

        # Figure caption
        self._in_figcaption = False
        self._figcaption_buf: list[str] = []

        # Footnote capture
        self._fn_capture_id: str | None = None
        self._fn_capture_depth = 0
        self._fn_buf: list[str] = []

    def _active_styles(self) -> set[str]:
        return {st for _, st in self._style_stack if st}

    def _active_href(self) -> str | None:
        for h in reversed(self._link_stack):
            if h:
                return h
        return None

    def _append_run(self, text: str):
        if not text:
            return
        if self._cur_block is None:
            self._cur_block = {"kind": "quote" if self._quote_depth > 0 else "para", "align": ""}
            self._cur_runs = []
        styles = self._active_styles()
        href = self._active_href()
        if self._cur_runs and self._cur_runs[-1][1] == styles and self._cur_runs[-1][2] == href:
            self._cur_runs[-1] = (self._cur_runs[-1][0] + text, styles, href)
        else:
            self._cur_runs.append((text, styles, href))

    def _flush_block(self):
        if self._cur_block is None:
            self._cur_runs = []
            return
        kind = self._cur_block["kind"]
        if kind == "pre":
            raw_text = "".join(t for t, _, _ in self._cur_runs)
            if raw_text.strip():
                self.blocks.append({"kind": "pre", "text": raw_text.rstrip()})
        else:
            # Normalize whitespace across runs carefully keeping spaces at boundaries
            norm_runs: list[tuple[str, set[str], str | None]] = []
            for t, st, href in self._cur_runs:
                s = t.replace("\r", "").replace("\t", " ")
                # Collapse multiple spaces/newlines unless explicit br markers
                parts = s.split("\n")
                cleaned = "\n".join(re.sub(r" {2,}", " ", p) for p in parts)
                if cleaned:
                    norm_runs.append((cleaned, set(st), href))
            # Strip leading/trailing whitespace on outer runs
            while norm_runs:
                t0, st0, h0 = norm_runs[0]
                t0s = t0.lstrip(" \n")
                if not t0s:
                    norm_runs.pop(0)
                else:
                    norm_runs[0] = (t0s, st0, h0)
                    break
            while norm_runs:
                t1, st1, h1 = norm_runs[-1]
                t1s = t1.rstrip(" \n")
                if not t1s:
                    norm_runs.pop()
                else:
                    norm_runs[-1] = (t1s, st1, h1)
                    break
            plain = " ".join(_runs_text(norm_runs).split())
            if plain:
                item = {**self._cur_block, "runs": norm_runs, "text": plain}
                self.blocks.append(item)
        self._cur_block = None
        self._cur_runs = []

    def _resolve_asset(self, raw_src: str) -> str | None:
        if not raw_src:
            return None
        resolved = _resolve_rel(self.base_dir, raw_src)
        if resolved and resolved in self.asset_map:
            return self.asset_map[resolved]
        # Fallback by basename if chapter relative path slightly differs
        base = posixpath.basename(urllib.parse.unquote(raw_src.split("#", 1)[0].split("?", 1)[0])).lower()
        for k, canon in self.asset_map.items():
            if posixpath.basename(k).lower() == base:
                return canon
        return None

    def _emit_sanitized_attrs(self, attr_map: dict[str, str], tag: str) -> str:
        attrs: list[str] = []
        el_id = (attr_map.get("id") or "").strip()
        if el_id and re.match(r"^[A-Za-z_][A-Za-z0-9_.:-]*$", el_id):
            attrs.append(f'id="{html_mod.escape(el_id, quote=True)}"')
        cls = re.sub(r"[^A-Za-z0-9 _-]", "", attr_map.get("class") or "").strip()
        if cls:
            attrs.append(f'class="{html_mod.escape(cls[:80], quote=True)}"')
        epub_type = (attr_map.get("epub:type") or attr_map.get("role") or "").strip().lower()
        if epub_type:
            clean_et = re.sub(r"[^a-z0-9_-]", "", epub_type)
            if clean_et:
                attrs.append(f'data-epub-type="{clean_et}"')
        if "style" in attr_map:
            st = _sanitize_style(attr_map["style"])
            if st:
                attrs.append(f'style="{html_mod.escape(st, quote=True)}"')
        elif "align" in attr_map and (attr_map["align"] or "").strip().lower() in _SAFE_ALIGN:
            attrs.append(f'style="text-align:{attr_map["align"].strip().lower()}"')

        if tag in ("img", "image"):
            raw_src = (attr_map.get("src") or attr_map.get("xlink:href") or attr_map.get("href") or "").strip()
            norm_src = re.sub(r"[\x00-\x20]+", "", raw_src).lower()
            asset_key = self._resolve_asset(raw_src)
            if asset_key:
                quoted = urllib.parse.quote(asset_key, safe="/")
                attrs.append(f'data-asset-src="{self.asset_url_prefix}{quoted}"')
                attrs.append('src="data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw=="')
            elif norm_src.startswith("data:image/"):
                # Allow safe inline raster image data URIs (strip svg+xml in data URIs)
                if not norm_src.startswith("data:image/svg"):
                    attrs.append(f'src="{html_mod.escape(raw_src, quote=True)}"')
            alt = attr_map.get("alt") or ""
            attrs.append(f'alt="{html_mod.escape(alt[:200], quote=True)}"')
        elif tag == "a":
            raw_href = (attr_map.get("href") or "").strip()
            low_h = re.sub(r"[\x00-\x20]+", "", raw_href).lower()
            if raw_href.startswith("#"):
                attrs.append(f'href="{html_mod.escape(raw_href, quote=True)}"')
            elif low_h.startswith(("http://", "https://", "mailto:")):
                attrs.append(f'href="{html_mod.escape(raw_href, quote=True)}" target="_blank" rel="noopener noreferrer"')
            elif raw_href and not low_h.startswith(("javascript:", "vbscript:", "data:")):
                attrs.append(f'href="#internal" data-chapter-href="{html_mod.escape(raw_href, quote=True)}"')
        elif tag in ("td", "th"):
            for span_attr in ("colspan", "rowspan"):
                val = (attr_map.get(span_attr) or "").strip()
                if val.isdigit() and 1 <= int(val) <= 32:
                    attrs.append(f'{span_attr}="{val}"')
        elif tag in ("blockquote", "div", "p", "section"):
            d = (attr_map.get("dir") or "").strip().lower()
            if d in ("ltr", "rtl", "auto"):
                attrs.append(f'dir="{d}"')
        return (" " + " ".join(attrs)) if attrs else ""

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower().rsplit(":", 1)[-1]
        attr_map = {str(k or "").lower(): str(v or "") for k, v in attrs}
        if t == "head":
            self._head_depth += 1
            self._drop_depth += 1
            return
        if t == "title" and self._drop_depth == self._head_depth and (self._head_depth > 0 or not self.title):
            self._in_title = True
            return
        if t in _DROP_SUBTREE_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth:
            return
        if t == "nav":
            self._nav_depth += 1

        # Footnote body tracking
        el_id = (attr_map.get("id") or "").strip()
        et = (attr_map.get("epub:type") or attr_map.get("role") or "").lower()
        if self._fn_capture_id is None and el_id and (
            any(k in et for k in ("footnote", "endnote", "rearnote", "note"))
            or (t == "aside" and el_id)
        ):
            self._fn_capture_id = el_id
            self._fn_capture_depth = 1
            self._fn_buf = []
        elif self._fn_capture_id is not None:
            self._fn_capture_depth += 1

        # Sanitized HTML output (skip <nav> in body or keep? keep semantic reading nav hidden unless in body, actually let's render nav only if short or skip empty)
        out_tag = "img" if t == "image" else t
        if out_tag in _ALLOWED_HTML_TAGS:
            attr_str = self._emit_sanitized_attrs(attr_map, t)
            if out_tag in _VOID_TAGS:
                self.html_parts.append(f"<{out_tag}{attr_str}>")
            else:
                self.html_parts.append(f"<{out_tag}{attr_str}>")
                self._sanitize_stack.append(out_tag)

        # ReportLab structured blocks extraction (skip nav landmarks inside chapters)
        if self._nav_depth:
            return

        if t == "hr":
            self._flush_block()
            self.blocks.append({"kind": "hr"})
            return

        if t in ("img", "image"):
            self._flush_block()
            raw_src = attr_map.get("src") or attr_map.get("xlink:href") or attr_map.get("href") or ""
            resolved = self._resolve_asset(raw_src)
            if resolved:
                self.blocks.append({"kind": "img", "asset": resolved, "alt": attr_map.get("alt") or ""})
            return

        if t == "figcaption":
            self._flush_block()
            self._in_figcaption = True
            self._figcaption_buf = []
            return

        if t == "table":
            self._flush_block()
            self._in_table = True
            self._table_rows = []
            self._table_has_header = False
            return
        if self._in_table:
            if t == "tr":
                self._in_row = True
                self._cur_row = []
            elif t in ("th", "td"):
                self._in_cell = True
                self._cell_buf = []
                if t == "th":
                    self._table_has_header = True
            return

        if t == "ul":
            self._flush_block()
            self._list_stack.append(("ul", 0))
            return
        if t == "ol":
            self._flush_block()
            try:
                start = int(attr_map.get("start") or 1) - 1
            except ValueError:
                start = 0
            self._list_stack.append(("ol", start))
            return
        if t == "li":
            self._flush_block()
            if self._list_stack:
                ltype, cnt = self._list_stack[-1]
                cnt += 1
                self._list_stack[-1] = (ltype, cnt)
                level = max(0, len(self._list_stack) - 1)
            else:
                ltype, cnt, level = "ul", 1, 0
            self._cur_block = {"kind": "list", "ordered": ltype == "ol", "index": cnt, "level": level, "align": _extract_align(attr_map)}
            self._cur_runs = []
            return

        if t == "pre":
            self._flush_block()
            self._pre_depth += 1
            self._cur_block = {"kind": "pre", "align": "left"}
            self._cur_runs = []
            return

        if t == "blockquote":
            self._flush_block()
            self._quote_depth += 1
            return

        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._flush_block()
            lvl = min(4, int(t[1]))
            self._cur_block = {"kind": "heading", "level": lvl, "align": _extract_align(attr_map)}
            self._cur_runs = []
            return

        if t in ("p", "dt", "dd"):
            self._flush_block()
            kind = "quote" if self._quote_depth > 0 else "para"
            self._cur_block = {"kind": kind, "align": _extract_align(attr_map)}
            self._cur_runs = []
            return

        if t == "div":
            self._flush_block()
            kind = "quote" if self._quote_depth > 0 else "para"
            self._cur_block = {"kind": kind, "align": _extract_align(attr_map)}
            self._cur_runs = []
            return

        if t == "br":
            if self._in_cell:
                self._cell_buf.append(" ")
            elif self._pre_depth:
                self._append_run("\n")
            else:
                self._append_run("\n")
            return

        if t in self._INLINE_MAP:
            self._style_stack.append((t, self._INLINE_MAP[t]))
        elif t == "a":
            href = (attr_map.get("href") or "").strip()
            norm_href = re.sub(r"[\x00-\x20]+", "", href).lower()
            self._link_stack.append(href if norm_href.startswith(("http://", "https://")) else None)

    def handle_endtag(self, tag: str):
        t = tag.lower().rsplit(":", 1)[-1]
        if t == "title" and self._in_title:
            self._in_title = False
            return
        if t == "head":
            self._head_depth = max(0, self._head_depth - 1)
            self._drop_depth = max(0, self._drop_depth - 1)
            self._in_title = False
            return
        if t in _DROP_SUBTREE_TAGS:
            self._drop_depth = max(0, self._drop_depth - 1)
            return
        if self._drop_depth:
            return

        # Footnote closing
        if self._fn_capture_id is not None:
            self._fn_capture_depth -= 1
            if self._fn_capture_depth <= 0:
                txt = " ".join("".join(self._fn_buf).split())
                if txt:
                    self.footnotes[self._fn_capture_id] = txt[:1600]
                self._fn_capture_id = None
                self._fn_buf = []

        # Pop matching sanitized open tag safely
        out_tag = "img" if t == "image" else t
        if out_tag in _ALLOWED_HTML_TAGS and out_tag not in _VOID_TAGS and out_tag in self._sanitize_stack:
            while self._sanitize_stack:
                top = self._sanitize_stack.pop()
                self.html_parts.append(f"</{top}>")
                if top == out_tag:
                    break

        if t == "nav":
            self._nav_depth = max(0, self._nav_depth - 1)
            return
        if self._nav_depth:
            return

        if t == "figcaption":
            if self._in_figcaption:
                cap = " ".join("".join(self._figcaption_buf).split())
                if cap:
                    if self.blocks and self.blocks[-1]["kind"] == "img" and not self.blocks[-1].get("caption"):
                        self.blocks[-1]["caption"] = cap
                    else:
                        self.blocks.append({"kind": "caption", "text": cap})
                self._in_figcaption = False
                self._figcaption_buf = []
            return

        if self._in_table:
            if t in ("th", "td") and self._in_cell:
                self._cur_row.append(" ".join("".join(self._cell_buf).split()))
                self._in_cell = False
                self._cell_buf = []
            elif t == "tr" and self._in_row:
                if any(c for c in self._cur_row):
                    self._table_rows.append(self._cur_row)
                self._in_row = False
                self._cur_row = []
            elif t == "table":
                if self._table_rows:
                    self.blocks.append({
                        "kind": "table",
                        "rows": self._table_rows,
                        "has_header": self._table_has_header,
                    })
                self._in_table = False
                self._table_rows = []
            return

        if t in ("ul", "ol"):
            self._flush_block()
            if self._list_stack:
                self._list_stack.pop()
            return
        if t == "li":
            self._flush_block()
            return
        if t == "pre":
            self._flush_block()
            self._pre_depth = max(0, self._pre_depth - 1)
            return
        if t == "blockquote":
            self._flush_block()
            self._quote_depth = max(0, self._quote_depth - 1)
            return
        if t in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "dt", "dd", "div"):
            self._flush_block()
            return
        if t in self._INLINE_MAP:
            for i in range(len(self._style_stack) - 1, -1, -1):
                if self._style_stack[i][0] == t:
                    self._style_stack.pop(i)
                    break
        elif t == "a":
            if self._link_stack:
                self._link_stack.pop()

    def handle_data(self, data: str):
        if self._in_title:
            self.title += data
            return
        if self._drop_depth:
            return
        if self._fn_capture_id is not None:
            self._fn_buf.append(data)
        self.html_parts.append(html_mod.escape(data, quote=False))
        if self._nav_depth:
            return
        if self._in_figcaption:
            self._figcaption_buf.append(data)
            return
        if self._in_table:
            if self._in_cell:
                self._cell_buf.append(data)
            return
        if self._pre_depth:
            self._append_run(data)
        else:
            if data.strip() or (self._cur_block is not None and self._cur_runs):
                self._append_run(data)

    def finish(self) -> str:
        self._flush_block()
        while self._sanitize_stack:
            self.html_parts.append(f"</{self._sanitize_stack.pop()}>")
        return "".join(self.html_parts)


def sanitize_chapter_html(raw_html: str, *, asset_map: dict[str, str] | None = None,
                          base_dir: str = "", asset_url_prefix: str = "__ASSET__/") -> tuple[str, dict[str, str]]:
    """Sanitize untrusted chapter HTML for Reading View and extract footnotes."""
    ex = _RichXhtmlExtractor(base_dir=base_dir, asset_map=asset_map, asset_url_prefix=asset_url_prefix)
    ex.feed(raw_html)
    ex.close()
    clean_html = ex.finish()
    return clean_html, ex.footnotes


# ---------------------------------------------------------------------------
# EPUB 2 / 3 Parser
# ---------------------------------------------------------------------------

def _find_opf_path_in_zip(zf: zipfile.ZipFile, name_set: set[str]) -> str | None:
    for cand in ("META-INF/container.xml", "meta-inf/container.xml"):
        if cand in name_set:
            try:
                root = _safe_xml_root(_read_zip_member(zf, cand, MAX_ENTRY_BYTES))
                for elem in root.iter():
                    if _local_tag(elem.tag) == "rootfile":
                        fp = elem.attrib.get("full-path") or ""
                        if fp and fp in name_set:
                            return fp
            except Exception as exc:
                _LOG.debug("ebooks.container.xml: %s", exc)
    for name in sorted(name_set):
        if name.lower().endswith(".opf"):
            return name
    return None


def _parse_epub_nav_toc(nav_bytes: bytes, nav_dir: str, href_to_chap: dict[str, int]) -> list[dict]:
    """Extract nested TOC entries from EPUB 3 Navigation Document (nav.xhtml)."""
    toc: list[dict] = []
    try:
        root = _safe_xml_root(nav_bytes)
    except Exception:
        return toc

    toc_nav = None
    for elem in root.iter():
        if _local_tag(elem.tag) == "nav":
            etype = ""
            for ak, av in elem.attrib.items():
                if ak.lower().endswith("type") or ak.lower() == "role":
                    etype = av.lower()
            if "toc" in etype or toc_nav is None:
                toc_nav = elem
                if "toc" in etype:
                    break
    if toc_nav is None:
        return toc

    def _walk_ol(ol_elem, level: int):
        for li in ol_elem:
            if _local_tag(li.tag) != "li":
                continue
            a_el = next((c for c in li if _local_tag(c.tag) == "a"), None)
            sub_ol = next((c for c in li if _local_tag(c.tag) == "ol"), None)
            if a_el is not None:
                label = " ".join("".join(a_el.itertext()).split())
                raw_href = (a_el.attrib.get("href") or "").strip()
                anchor = raw_href.split("#", 1)[1] if "#" in raw_href else ""
                resolved = _resolve_rel(nav_dir, raw_href)
                cidx = href_to_chap.get(resolved, -1)
                if label and cidx >= 0:
                    toc.append({"title": label[:120], "chapter_index": cidx, "anchor": anchor, "level": level})
            if sub_ol is not None:
                _walk_ol(sub_ol, min(level + 1, 4))

    for child in toc_nav:
        if _local_tag(child.tag) == "ol":
            _walk_ol(child, 0)
            break
    return toc


def _parse_epub_ncx_toc(ncx_bytes: bytes, ncx_dir: str, href_to_chap: dict[str, int]) -> list[dict]:
    """Extract nested TOC entries from EPUB 2 toc.ncx."""
    toc: list[dict] = []
    try:
        root = _safe_xml_root(ncx_bytes)
    except Exception:
        return toc

    nav_map = next((e for e in root.iter() if _local_tag(e.tag) == "navmap"), None)
    if nav_map is None:
        return toc

    def _walk_point(np_elem, level: int):
        label = ""
        src = ""
        children = []
        for child in np_elem:
            lt = _local_tag(child.tag)
            if lt == "navlabel":
                label = " ".join("".join(child.itertext()).split())
            elif lt == "content":
                src = (child.attrib.get("src") or "").strip()
            elif lt == "navpoint":
                children.append(child)
        anchor = src.split("#", 1)[1] if "#" in src else ""
        resolved = _resolve_rel(ncx_dir, src)
        cidx = href_to_chap.get(resolved, -1)
        if label and cidx >= 0:
            toc.append({"title": label[:120], "chapter_index": cidx, "anchor": anchor, "level": level})
        for sub in children:
            _walk_point(sub, min(level + 1, 4))

    for child in nav_map:
        if _local_tag(child.tag) == "navpoint":
            _walk_point(child, 0)
    return toc


def parse_epub(path, *, load_assets: bool = True, parse_chapters: bool = True) -> dict:
    """Parse an EPUB 2/3 archive into a normalized BookDocument dict."""
    src = Path(path)
    if not src.is_file():
        raise core.PdfManagerError(f"EPUB file not found: {src}")
    try:
        zf = zipfile.ZipFile(src, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise core.PdfManagerError(f"could not open EPUB archive: {exc}") from None

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_EBOOK_ENTRIES:
            raise core.PdfManagerError(f"EPUB archive has too many entries ({len(infos)})")
        total_bytes = 0
        for info in infos:
            _safe_zip_name(info.filename)
            total_bytes += int(info.file_size or 0)
            if total_bytes > MAX_EBOOK_UNCOMPRESSED_BYTES:
                raise core.PdfManagerError("EPUB archive exceeds safe uncompressed size limit")

        name_set = {info.filename for info in infos if not info.is_dir()}
        opf_path = _find_opf_path_in_zip(zf, name_set)

        title = book_stem(src)
        authors: list[str] = []
        publisher = ""
        language = ""
        description = ""
        subjects: list[str] = []
        isbn = ""
        published = ""
        series = ""
        series_index = ""
        rtl = False
        cover_id = ""
        nav_href = ""
        ncx_href = ""
        cover_href = ""
        spine_paths: list[str] = []
        manifest_items: dict[str, dict] = {}
        refines_map: dict[str, dict[str, str]] = {}

        if opf_path:
            opf_dir = posixpath.dirname(opf_path)
            try:
                opf_root = _safe_xml_root(_read_zip_member(zf, opf_path, MAX_ENTRY_BYTES))
                # Pass 1: metadata & manifest & spine
                meta_el = next((e for e in opf_root.iter() if _local_tag(e.tag) == "metadata"), None)
                if meta_el is not None:
                    for elem in meta_el:
                        lt = _local_tag(elem.tag)
                        txt = " ".join("".join(elem.itertext()).split())
                        if lt == "title" and txt and title == book_stem(src):
                            title = txt
                        elif lt == "creator" and txt:
                            authors.append(txt)
                        elif lt == "publisher" and txt and not publisher:
                            publisher = txt
                        elif lt == "language" and txt and not language:
                            language = txt
                            if txt.lower().split("-")[0] in _RTL_LANGS:
                                rtl = True
                        elif lt == "description" and txt and not description:
                            description = txt[:4000]
                        elif lt == "subject" and txt:
                            subjects.append(txt)
                        elif lt == "date" and txt and not published:
                            published = txt[:32]
                        elif lt == "identifier" and txt:
                            low_scheme = (elem.attrib.get("scheme") or elem.attrib.get("id") or "").lower()
                            clean_id = re.sub(r"[^0-9Xx-]", "", txt)
                            if "isbn" in low_scheme or (len(clean_id.replace("-", "")) in (10, 13) and clean_id.replace("-", "")[:-1].isdigit()):
                                isbn = txt[:32]
                        elif lt == "meta":
                            name_attr = (elem.attrib.get("name") or "").strip().lower()
                            prop_attr = (elem.attrib.get("property") or "").strip().lower()
                            refines = (elem.attrib.get("refines") or "").strip().lstrip("#")
                            content_attr = (elem.attrib.get("content") or "").strip()
                            if name_attr == "cover" and content_attr:
                                cover_id = content_attr
                            elif name_attr == "calibre:series" and content_attr:
                                series = content_attr
                            elif name_attr == "calibre:series_index" and content_attr:
                                series_index = content_attr
                            elif prop_attr == "belongs-to-collection" and txt and not series:
                                series = txt
                                cid = elem.attrib.get("id")
                                if cid:
                                    refines_map.setdefault(cid, {})["collection"] = txt
                            elif prop_attr == "group-position" and refines:
                                refines_map.setdefault(refines, {})["group-position"] = txt
                            elif prop_attr == "group-position" and txt and not series_index:
                                series_index = txt
                    if not series_index:
                        for rdict in refines_map.values():
                            if rdict.get("group-position"):
                                series_index = rdict["group-position"]
                                break

                man_el = next((e for e in opf_root.iter() if _local_tag(e.tag) == "manifest"), None)
                if man_el is not None:
                    for item in man_el:
                        if _local_tag(item.tag) != "item":
                            continue
                        iid = item.attrib.get("id") or ""
                        href = item.attrib.get("href") or ""
                        mtype = (item.attrib.get("media-type") or "").lower()
                        props = set((item.attrib.get("properties") or "").lower().split())
                        if not href:
                            continue
                        resolved = _resolve_rel(opf_dir, href)
                        if not resolved:
                            continue
                        manifest_items[iid] = {"href": resolved, "type": mtype, "props": props}
                        if "nav" in props and not nav_href:
                            nav_href = resolved
                        if "cover-image" in props and not cover_href:
                            cover_href = resolved
                        if mtype == "application/x-dtbncx+xml" and not ncx_href:
                            ncx_href = resolved
                        if iid == cover_id and not cover_href:
                            cover_href = resolved

                if not cover_href and cover_id:
                    for info_dict in manifest_items.values():
                        if posixpath.basename(info_dict["href"]).lower() == cover_id.lower():
                            cover_href = info_dict["href"]
                            break

                spine_el = next((e for e in opf_root.iter() if _local_tag(e.tag) == "spine"), None)
                if spine_el is not None:
                    if (spine_el.attrib.get("page-progression-direction") or "").lower() == "rtl":
                        rtl = True
                    toc_id = spine_el.attrib.get("toc") or ""
                    if toc_id and toc_id in manifest_items and not ncx_href:
                        ncx_href = manifest_items[toc_id]["href"]
                    for child in spine_el:
                        if _local_tag(child.tag) == "itemref":
                            idref = child.attrib.get("idref") or ""
                            ent = manifest_items.get(idref)
                            if ent and ent["href"] in name_set:
                                spine_paths.append(ent["href"])
            except Exception as exc:
                _LOG.debug("ebooks.parse_epub.opf %s: %s", src.name, exc)

        if not spine_paths:
            spine_paths = sorted(
                (n for n in name_set if n.lower().endswith((".xhtml", ".html", ".htm")) and "__MACOSX" not in n.split("/")),
                key=_natural_key,
            )

        # Cover image bytes (strictly from explicit OPF cover declaration or manifest)
        cover_bytes = None
        cover_mime = None
        if cover_href and cover_href in name_set:
            try:
                raw_cov = _read_zip_member(zf, cover_href, MAX_ASSET_BYTES)
                mime_cov = _sniff_image_mime(raw_cov)
                if mime_cov:
                    cover_bytes = raw_cov
                    cover_mime = mime_cov
            except Exception as exc:
                _LOG.debug("ebooks.parse_epub.cover %s: %s", cover_href, exc)

        # Register image assets
        assets: dict[str, tuple[bytes, str]] = {}
        asset_map: dict[str, str] = {}
        image_exts = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
        if load_assets or parse_chapters:
            for n in name_set:
                if len(assets) >= MAX_ASSET_COUNT:
                    break
                ext = Path(n).suffix.lower()
                if ext in image_exts and "__MACOSX" not in n.split("/"):
                    try:
                        data = _read_zip_member(zf, n, MAX_ASSET_BYTES)
                        mime = _sniff_image_mime(data) or _mime_for_path(n)
                        assets[n] = (data, mime)
                        asset_map[n] = n
                    except Exception:
                        continue

        chapters: list[dict] = []
        href_to_chap: dict[str, int] = {}
        total_words = 0

        if parse_chapters:
            for ch_path in spine_paths:
                try:
                    raw_html = _read_zip_member(zf, ch_path, MAX_ENTRY_BYTES).decode("utf-8", errors="replace")
                except Exception:
                    continue
                ch_dir = posixpath.dirname(ch_path)
                ex = _RichXhtmlExtractor(base_dir=ch_dir, asset_map=asset_map)
                ex.feed(raw_html)
                ex.close()
                clean_html = ex.finish()
                if not ex.blocks and not clean_html.strip():
                    continue
                idx = len(chapters)
                href_to_chap[ch_path] = idx
                heading_title = ""
                for blk in ex.blocks:
                    if blk["kind"] == "heading" and blk.get("text"):
                        heading_title = blk["text"][:100]
                        break
                head_title = " ".join(_XML_CTRL_RE.sub("", ex.title or "").split())
                ch_title = heading_title or head_title or f"Chapter {idx + 1}"
                ch_words = sum(len((b.get("text") or "").split()) for b in ex.blocks)
                total_words += ch_words
                chapters.append({
                    "index": idx,
                    "id": f"ch_{idx}",
                    "title": ch_title,
                    "href": ch_path,
                    "html": clean_html,
                    "blocks": ex.blocks,
                    "footnotes": ex.footnotes,
                    "word_count": ch_words,
                })

        # Extract nested TOC (EPUB 3 nav -> EPUB 2 NCX -> fallback to chapters)
        toc: list[dict] = []
        if parse_chapters:
            if nav_href and nav_href in name_set:
                try:
                    toc = _parse_epub_nav_toc(
                        _read_zip_member(zf, nav_href, MAX_ENTRY_BYTES),
                        posixpath.dirname(nav_href),
                        href_to_chap,
                    )
                except Exception:
                    toc = []
            if not toc and ncx_href and ncx_href in name_set:
                try:
                    toc = _parse_epub_ncx_toc(
                        _read_zip_member(zf, ncx_href, MAX_ENTRY_BYTES),
                        posixpath.dirname(ncx_href),
                        href_to_chap,
                    )
                except Exception:
                    toc = []
            if not toc:
                toc = [{"title": ch["title"], "chapter_index": ch["index"], "anchor": "", "level": 0} for ch in chapters]

        meta = _normalize_meta({
            "title": title,
            "authors": authors,
            "series": series,
            "series_index": series_index,
            "publisher": publisher,
            "language": language,
            "description": description,
            "subjects": subjects,
            "isbn": isbn,
            "published": published,
            "rtl": rtl,
            "format": "epub",
            "word_count": total_words,
        })
        return {
            "metadata": meta,
            "chapters": chapters,
            "toc": toc,
            "cover_bytes": cover_bytes,
            "cover_mime": cover_mime,
            "assets": assets,
        }


# ---------------------------------------------------------------------------
# FictionBook 2 (.fb2 and .fb2.zip) Parser
# ---------------------------------------------------------------------------

def _read_fb2_xml_bytes(path: Path) -> bytes:
    if path.name.lower().endswith(".fb2.zip") or zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path, "r") as zf:
                infos = zf.infolist()
                if len(infos) > MAX_EBOOK_ENTRIES:
                    raise core.PdfManagerError("FB2 archive has too many entries")
                for info in infos:
                    _safe_zip_name(info.filename)
                fb2_members = [
                    inf for inf in infos
                    if not inf.is_dir() and inf.filename.lower().endswith((".fb2", ".xml"))
                ]
                if not fb2_members:
                    fb2_members = [inf for inf in infos if not inf.is_dir()]
                if not fb2_members:
                    raise core.PdfManagerError("FB2 ZIP archive is empty")
                return _read_zip_member(zf, fb2_members[0], MAX_ENTRY_BYTES)
        except zipfile.BadZipFile as exc:
            raise core.PdfManagerError(f"could not open FB2 archive: {exc}") from None
    return path.read_bytes()


def _fb2_href(elem) -> str:
    for ak, av in elem.attrib.items():
        if ak.lower().endswith("href"):
            return str(av or "").strip()
    return ""


def _fb2_inline_runs(elem, active_styles: set[str] | None = None,
                     href: str | None = None) -> tuple[list[tuple[str, set[str], str | None]], str]:
    """Recursively collect balanced ReportLab runs AND sanitized HTML string from an FB2 inline element."""
    styles = set(active_styles or ())
    runs: list[tuple[str, set[str], str | None]] = []
    html_parts: list[str] = []

    def _add_run(txt: str, st: set[str], link: str | None):
        if not txt:
            return
        if runs and runs[-1][1] == st and runs[-1][2] == link:
            runs[-1] = (runs[-1][0] + txt, st, link)
        else:
            runs.append((txt, set(st), link))

    if elem.text:
        t = re.sub(r"\s+", " ", elem.text)
        _add_run(t, styles, href)
        html_parts.append(html_mod.escape(t))

    for child in elem:
        lt = _local_tag(child.tag)
        sub_st = set(styles)
        sub_href = href
        tag_open = ""
        tag_close = ""
        if lt in ("strong", "b"):
            sub_st.add("b")
            tag_open, tag_close = "<strong>", "</strong>"
        elif lt in ("emphasis", "i"):
            sub_st.add("i")
            tag_open, tag_close = "<em>", "</em>"
        elif lt == "strikethrough":
            sub_st.add("strike")
            tag_open, tag_close = "<s>", "</s>"
        elif lt == "code":
            sub_st.add("code")
            tag_open, tag_close = "<code>", "</code>"
        elif lt == "sup":
            sub_st.add("sup")
            tag_open, tag_close = "<sup>", "</sup>"
        elif lt == "sub":
            sub_st.add("sub")
            tag_open, tag_close = "<sub>", "</sub>"
        elif lt == "a":
            target = _fb2_href(child)
            atype = (child.attrib.get("type") or "").lower()
            if target.startswith("#"):
                extra_attr = ' data-epub-type="noteref"' if "note" in atype else ""
                tag_open = f'<a href="{html_mod.escape(target, quote=True)}"{extra_attr}>'
                tag_close = "</a>"
            elif target.lower().startswith(("http://", "https://")):
                sub_href = target
                tag_open = f'<a href="{html_mod.escape(target, quote=True)}" target="_blank" rel="noopener noreferrer">'
                tag_close = "</a>"

        c_runs, c_html = _fb2_inline_runs(child, sub_st, sub_href)
        for rt, rst, rh in c_runs:
            _add_run(rt, rst, rh)
        html_parts.append(f"{tag_open}{c_html}{tag_close}")

        if child.tail:
            tail = re.sub(r"\s+", " ", child.tail)
            _add_run(tail, styles, href)
            html_parts.append(html_mod.escape(tail))

    return runs, "".join(html_parts)


def parse_fb2(path, *, load_assets: bool = True, parse_chapters: bool = True) -> dict:
    """Parse an FB2 or `.fb2.zip` FictionBook archive into a BookDocument dict."""
    src = Path(path)
    if not src.is_file():
        raise core.PdfManagerError(f"FB2 file not found: {src}")
    raw_xml = _read_fb2_xml_bytes(src)
    try:
        root = _safe_xml_root(raw_xml)
    except ET.ParseError as exc:
        raise core.PdfManagerError(f"invalid FB2 XML: {exc}") from None

    title = book_stem(src)
    authors: list[str] = []
    description = ""
    subjects: list[str] = []
    language = ""
    series = ""
    series_index = ""
    publisher = ""
    isbn = ""
    published = ""
    cover_id = ""
    rtl = False

    desc = next((c for c in root if _local_tag(c.tag) == "description"), None)
    if desc is not None:
        tinfo = next((c for c in desc if _local_tag(c.tag) == "title-info"), None)
        if tinfo is not None:
            for elem in tinfo:
                lt = _local_tag(elem.tag)
                if lt == "book-title":
                    txt = " ".join("".join(elem.itertext()).split())
                    if txt:
                        title = txt
                elif lt == "author":
                    name_parts = []
                    for sub_name in ("first-name", "middle-name", "last-name"):
                        sub = next((c for c in elem if _local_tag(c.tag) == sub_name), None)
                        if sub is not None and (sub.text or "").strip():
                            name_parts.append(sub.text.strip())
                    if name_parts:
                        authors.append(" ".join(name_parts))
                    else:
                        nick = next((c for c in elem if _local_tag(c.tag) == "nickname"), None)
                        if nick is not None and (nick.text or "").strip():
                            authors.append(nick.text.strip())
                elif lt == "annotation":
                    txt = " ".join("".join(elem.itertext()).split())
                    if txt:
                        description = txt[:4000]
                elif lt == "genre":
                    txt = " ".join("".join(elem.itertext()).split())
                    if txt:
                        subjects.append(txt.replace("_", " ").title())
                elif lt == "lang":
                    txt = (elem.text or "").strip()
                    if txt:
                        language = txt
                        if txt.lower().split("-")[0] in _RTL_LANGS:
                            rtl = True
                elif lt == "sequence":
                    sname = (elem.attrib.get("name") or "").strip()
                    snum = (elem.attrib.get("number") or "").strip()
                    if sname and not series:
                        series = sname
                        series_index = snum
                elif lt == "date":
                    txt = " ".join("".join(elem.itertext()).split())
                    if txt and not published:
                        published = txt[:32]
                elif lt == "coverpage":
                    img_el = next((c for c in elem if _local_tag(c.tag) == "image"), None)
                    if img_el is not None:
                        cover_id = _fb2_href(img_el).lstrip("#")

        pinfo = next((c for c in desc if _local_tag(c.tag) == "publish-info"), None)
        if pinfo is not None:
            for elem in pinfo:
                lt = _local_tag(elem.tag)
                if lt == "publisher" and (elem.text or "").strip():
                    publisher = elem.text.strip()
                elif lt == "isbn" and (elem.text or "").strip():
                    isbn = elem.text.strip()[:32]
                elif lt == "year" and (elem.text or "").strip() and not published:
                    published = elem.text.strip()[:32]

    # Decode <binary id="..." content-type="..."> base64 images
    assets: dict[str, tuple[bytes, str]] = {}
    cover_bytes = None
    cover_mime = None
    for child in root:
        if _local_tag(child.tag) != "binary":
            continue
        bid = (child.attrib.get("id") or "").strip()
        if not bid:
            continue
        need = load_assets or parse_chapters or (cover_id and bid == cover_id)
        if not need or len(assets) >= MAX_ASSET_COUNT:
            continue
        try:
            raw_b = base64.b64decode("".join((child.text or "").split()), validate=False)
            if len(raw_b) > MAX_ASSET_BYTES:
                continue
            mime = child.attrib.get("content-type") or _sniff_image_mime(raw_b) or "image/jpeg"
            if bid == cover_id:
                cover_bytes = raw_b
                cover_mime = mime
            if load_assets or parse_chapters:
                assets[bid] = (raw_b, mime)
        except Exception as exc:
            _LOG.debug("ebooks.parse_fb2.binary %s: %s", bid, exc)

    # Extract notes body (<body name="notes">)
    notes_map: dict[str, str] = {}
    main_bodies: list[ET.Element] = []
    for child in root:
        if _local_tag(child.tag) != "body":
            continue
        bname = (child.attrib.get("name") or "").strip().lower()
        if bname == "notes" and parse_chapters:
            for sec in child.iter():
                if _local_tag(sec.tag) == "section":
                    sid = (sec.attrib.get("id") or "").strip()
                    if sid:
                        notes_map[sid] = " ".join("".join(sec.itertext()).split())[:1600]
        else:
            main_bodies.append(child)

    chapters: list[dict] = []
    toc: list[dict] = []
    total_words = 0

    def _emit_container(elem, ch_blocks: list[dict], ch_html: list[str], ch_footnotes: dict[str, str], *, is_epigraph: bool = False):
        for child in elem:
            lt = _local_tag(child.tag)
            if lt == "title":
                txt = " ".join("".join(child.itertext()).split())
                if txt:
                    ch_blocks.append({"kind": "heading", "level": 2, "runs": [(txt, {"b"}, None)], "text": txt, "align": ""})
                    ch_html.append(f"<h2>{html_mod.escape(txt)}</h2>")
            elif lt == "subtitle":
                txt = " ".join("".join(child.itertext()).split())
                if txt:
                    ch_blocks.append({"kind": "heading", "level": 3, "runs": [(txt, {"b"}, None)], "text": txt, "align": ""})
                    ch_html.append(f"<h3>{html_mod.escape(txt)}</h3>")
            elif lt == "epigraph":
                sub_h: list[str] = []
                _emit_container(child, ch_blocks, sub_h, ch_footnotes, is_epigraph=True)
                ch_html.append(f'<blockquote class="eb-epigraph">{"".join(sub_h)}</blockquote>')
            elif lt == "cite":
                sub_h = []
                _emit_container(child, ch_blocks, sub_h, ch_footnotes, is_epigraph=is_epigraph)
                ch_html.append(f'<blockquote>{"".join(sub_h)}</blockquote>')
            elif lt == "poem":
                v_lines: list[str] = []
                p_html: list[str] = []
                for sub in child.iter():
                    slt = _local_tag(sub.tag)
                    if slt == "v":
                        vt = " ".join("".join(sub.itertext()).split())
                        v_lines.append(vt)
                        p_html.append(f"{html_mod.escape(vt)}<br>")
                    elif slt == "text-author":
                        at = " ".join("".join(sub.itertext()).split())
                        if at:
                            v_lines.append(f"— {at}")
                            p_html.append(f'<div class="eb-poem-author">— {html_mod.escape(at)}</div>')
                if v_lines:
                    txt = "\n".join(v_lines)
                    ch_blocks.append({"kind": "poem", "text": txt, "runs": [(txt, {"i"}, None)], "align": ""})
                    ch_html.append(f'<blockquote class="eb-poem"><p>{"".join(p_html)}</p></blockquote>')
            elif lt in ("p", "text-author"):
                runs, ihtml = _fb2_inline_runs(child)
                plain = " ".join(_runs_text(runs).split())
                if plain:
                    if is_epigraph or lt == "text-author":
                        ch_blocks.append({"kind": "epigraph", "runs": runs, "text": plain, "align": "right"})
                        ch_html.append(f'<p style="text-align:right"><em>{ihtml}</em></p>')
                    else:
                        ch_blocks.append({"kind": "para", "runs": runs, "text": plain, "align": ""})
                        ch_html.append(f"<p>{ihtml}</p>")
                    # Attach any footnote references from inside paragraph
                    for a_el in child.iter():
                        if _local_tag(a_el.tag) == "a":
                            fid = _fb2_href(a_el).lstrip("#")
                            if fid and fid in notes_map:
                                ch_footnotes[fid] = notes_map[fid]
            elif lt == "empty-line":
                ch_blocks.append({"kind": "hr"})
                ch_html.append("<hr>")
            elif lt == "image":
                iid = _fb2_href(child).lstrip("#")
                if iid and iid in assets:
                    ch_blocks.append({"kind": "img", "asset": iid, "alt": child.attrib.get("alt") or ""})
                    q = urllib.parse.quote(iid, safe="/")
                    ch_html.append(
                        f'<figure><img data-asset-src="__ASSET__/{q}" '
                        'src="data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==" alt=""></figure>'
                    )
            elif lt == "table":
                trows = []
                t_html = ["<table>"]
                for tr in child:
                    if _local_tag(tr.tag) != "tr":
                        continue
                    r_cells = []
                    r_html = ["<tr>"]
                    for cell in tr:
                        ctag = _local_tag(cell.tag)
                        if ctag in ("th", "td"):
                            ctxt = " ".join("".join(cell.itertext()).split())
                            r_cells.append(ctxt)
                            r_html.append(f"<{ctag}>{html_mod.escape(ctxt)}</{ctag}>")
                    r_html.append("</tr>")
                    if r_cells:
                        trows.append(r_cells)
                        t_html.append("".join(r_html))
                t_html.append("</table>")
                if trows:
                    ch_blocks.append({"kind": "table", "rows": trows, "has_header": False})
                    ch_html.append("".join(t_html))

    def _walk_section(sec, level: int):
        nonlocal total_words
        sec_title_el = next((c for c in sec if _local_tag(c.tag) == "title"), None)
        sec_title = " ".join("".join(sec_title_el.itertext()).split()) if sec_title_el is not None else ""
        ch_blocks: list[dict] = []
        ch_html: list[str] = []
        ch_footnotes: dict[str, str] = {}

        if sec_title:
            h_lvl = min(4, level + 1)
            ch_blocks.append({"kind": "heading", "level": h_lvl, "runs": [(sec_title, {"b"}, None)], "text": sec_title, "align": ""})
            ch_html.append(f"<h{h_lvl}>{html_mod.escape(sec_title)}</h{h_lvl}>")

        # Content inside section excluding nested <section> and already-handled <title>
        non_sec_children = [c for c in sec if _local_tag(c.tag) not in ("section", "title")]
        # Create lightweight wrapper for _emit_container
        for child in non_sec_children:
            dummy = ET.Element("_w")
            dummy.append(child)
            _emit_container(dummy, ch_blocks, ch_html, ch_footnotes)

        sub_sections = [c for c in sec if _local_tag(c.tag) == "section"]
        if ch_blocks or not sub_sections:
            idx = len(chapters)
            label = sec_title or (f"Chapter {idx + 1}" if not sub_sections else "Introduction")
            wc = sum(len((b.get("text") or "").split()) for b in ch_blocks)
            total_words += wc
            if ch_blocks:
                chapters.append({
                    "index": idx,
                    "id": f"fb2_{idx}",
                    "title": label[:120],
                    "href": f"fb2_{idx}",
                    "html": "\n".join(ch_html),
                    "blocks": ch_blocks,
                    "footnotes": ch_footnotes,
                    "word_count": wc,
                })
                toc.append({"title": label[:120], "chapter_index": idx, "anchor": "", "level": min(level, 4)})
            elif sec_title and sub_sections:
                # Section wrapper holding only sub-sections -> point TOC to first child chapter index
                next_idx = len(chapters)
                toc.append({"title": sec_title[:120], "chapter_index": next_idx, "anchor": "", "level": min(level, 4)})

        for sub in sub_sections:
            _walk_section(sub, level + 1)

    if parse_chapters:
        for body in main_bodies:
            sections = [c for c in body if _local_tag(c.tag) == "section"]
            if sections:
                for sec in sections:
                    _walk_section(sec, 0)
            else:
                ch_blocks = []
                ch_html = []
                ch_footnotes = {}
                _emit_container(body, ch_blocks, ch_html, ch_footnotes)
                if ch_blocks:
                    idx = len(chapters)
                    wc = sum(len((b.get("text") or "").split()) for b in ch_blocks)
                    total_words += wc
                    chapters.append({
                        "index": idx,
                        "id": f"fb2_{idx}",
                        "title": title,
                        "href": f"fb2_{idx}",
                        "html": "\n".join(ch_html),
                        "blocks": ch_blocks,
                        "footnotes": ch_footnotes,
                        "word_count": wc,
                    })
                    toc.append({"title": title, "chapter_index": idx, "anchor": "", "level": 0})
        # Clamp TOC chapter indices safely
        if chapters:
            toc = [t for t in toc if 0 <= t["chapter_index"] < len(chapters)]
        else:
            toc = []

    meta = _normalize_meta({
        "title": title,
        "authors": authors,
        "series": series,
        "series_index": series_index,
        "publisher": publisher,
        "language": language,
        "description": description,
        "subjects": subjects,
        "isbn": isbn,
        "published": published,
        "rtl": rtl,
        "format": "fb2",
        "word_count": total_words,
    })
    return {
        "metadata": meta,
        "chapters": chapters,
        "toc": toc,
        "cover_bytes": cover_bytes,
        "cover_mime": cover_mime,
        "assets": assets,
    }


# ---------------------------------------------------------------------------
# Pure-Python DRM-Free MOBI / PRC / AZW / AZW3 Parser (PalmDB + PalmDOC LZ77 + EXTH)
# ---------------------------------------------------------------------------

def _decompress_palmdoc(data: bytes) -> bytes:
    """Decompress PalmDOC LZ77 record bytes."""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        c = data[i]
        i += 1
        if 1 <= c <= 8:
            end = min(n, i + c)
            out.extend(data[i:end])
            i = end
        elif c <= 0x7F:
            out.append(c)
        elif c >= 0xC0:
            out.append(0x20)
            out.append(c ^ 0x80)
        else:
            # 0x80..0xBF: 2-byte back-reference
            if i >= n:
                break
            b2 = data[i]
            i += 1
            pair = (c << 8) | b2
            dist = (pair >> 3) & 0x07FF
            length = (pair & 0x0007) + 3
            if dist == 0:
                continue
            for _ in range(length):
                if dist <= len(out):
                    out.append(out[-dist])
                else:
                    out.append(0x20)
    return bytes(out)


def _strip_mobi_trailing(rec: bytes, flags: int) -> bytes:
    if not flags:
        return rec
    pos = len(rec)
    # Process higher trailing entry bits down to bit 1, then bit 0 (multibyte overlap)
    mask = flags & ~1
    bit = 1 << 1
    while mask and pos > 0:
        if mask & bit:
            end_pos = pos
            size = 0
            shift = 0
            # Read backward varint: final byte (closest to end) has bit 7 set; preceding bytes have bit 7 clear
            first = rec[pos - 1]
            pos -= 1
            size = first & 0x7F
            shift = 7
            if first & 0x80:
                while pos > 0 and shift < 28:
                    b = rec[pos - 1]
                    if b & 0x80:
                        break
                    pos -= 1
                    size |= (b & 0x7F) << shift
                    shift += 7
            if 0 < size <= end_pos:
                pos = end_pos - size
            mask &= ~bit
        bit <<= 1
    if (flags & 1) and pos > 0:
        overlap = rec[pos - 1] & 0x03
        pos = max(0, pos - 1 - overlap)
    return rec[:pos]


def _parse_exth(rec0: bytes, exth_offset: int) -> dict[int, list[bytes]]:
    fields: dict[int, list[bytes]] = {}
    if exth_offset + 12 > len(rec0) or rec0[exth_offset:exth_offset + 4] != b"EXTH":
        return fields
    count = struct.unpack(">I", rec0[exth_offset + 8:exth_offset + 12])[0]
    pos = exth_offset + 12
    for _ in range(min(count, 256)):
        if pos + 8 > len(rec0):
            break
        rtype, rlen = struct.unpack(">II", rec0[pos:pos + 8])
        if rlen < 8 or pos + rlen > len(rec0):
            break
        val = rec0[pos + 8:pos + rlen]
        fields.setdefault(rtype, []).append(val)
        pos += rlen
    return fields


def _read_mobi_container(src: Path) -> dict:
    raw = src.read_bytes()
    if len(raw) < 78:
        raise core.PdfManagerError(f"not a valid MOBI/AZW file: {src.name}")
    pdb_name = raw[:32].split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip()
    num_records = struct.unpack(">H", raw[76:78])[0]
    if num_records < 2 or 78 + num_records * 8 > len(raw):
        raise core.PdfManagerError(f"corrupt PalmDB record table in {src.name}")

    offsets = [struct.unpack(">I", raw[78 + i * 8:82 + i * 8])[0] for i in range(num_records)]
    records: list[bytes] = []
    for i in range(num_records):
        start = offsets[i]
        end = offsets[i + 1] if i + 1 < num_records else len(raw)
        if start > len(raw) or end < start:
            raise core.PdfManagerError(f"invalid record offset in {src.name}")
        records.append(raw[start:end])

    rec0 = records[0]
    if len(rec0) < 16:
        raise core.PdfManagerError(f"truncated PalmDOC header in {src.name}")

    compression = struct.unpack(">H", rec0[0:2])[0]
    text_length = struct.unpack(">I", rec0[4:8])[0]
    text_record_count = struct.unpack(">H", rec0[8:10])[0]
    encryption_type = struct.unpack(">H", rec0[12:14])[0]

    if encryption_type != 0:
        raise core.PdfManagerError(
            "This Kindle/MOBI e-book is DRM-protected and cannot be opened offline."
        )
    if compression not in (1, 2):
        raise core.PdfManagerError(
            "Unsupported MOBI compression (HUFF/CDIC); convert to DRM-free EPUB or PalmDOC MOBI first."
        )

    encoding = "cp1252"
    title = pdb_name or book_stem(src)
    authors: list[str] = []
    publisher = ""
    description = ""
    isbn = ""
    subjects: list[str] = []
    published = ""
    language = ""
    cover_idx: int | None = None
    first_image_idx: int | None = None
    extra_data_flags = 0

    if len(rec0) >= 132 and rec0[16:20] == b"MOBI":
        mobi_len = struct.unpack(">I", rec0[20:24])[0]
        text_enc = struct.unpack(">I", rec0[28:32])[0]
        encoding = "utf-8" if text_enc == 65001 else "cp1252"
        if len(rec0) >= 92:
            fn_off, fn_len = struct.unpack(">II", rec0[84:92])
            if 0 < fn_off < len(rec0) and fn_len > 0:
                fn_raw = rec0[fn_off:min(len(rec0), fn_off + fn_len)]
                fn_str = fn_raw.decode(encoding, errors="replace").strip("\x00 \t\r\n")
                if fn_str:
                    title = fn_str
        if len(rec0) >= 112:
            fii = struct.unpack(">I", rec0[108:112])[0]
            if fii < len(records):
                first_image_idx = fii
        if len(rec0) >= 132:
            exth_flags = struct.unpack(">I", rec0[128:132])[0]
            if exth_flags & 0x40:
                exth = _parse_exth(rec0, 16 + mobi_len)
                if 503 in exth:
                    t503 = exth[503][0].decode(encoding, errors="replace").strip("\x00 ")
                    if t503:
                        title = t503
                for val in exth.get(100, ()):
                    a = val.decode(encoding, errors="replace").strip("\x00 ")
                    if a:
                        authors.append(a)
                if 101 in exth:
                    publisher = exth[101][0].decode(encoding, errors="replace").strip("\x00 ")
                if 103 in exth:
                    raw_desc = exth[103][0].decode(encoding, errors="replace").strip("\x00 ")
                    description = " ".join(re.sub(r"<[^>]+>", " ", html_mod.unescape(raw_desc)).split())[:4000]
                if 104 in exth:
                    isbn = exth[104][0].decode(encoding, errors="replace").strip("\x00 ")[:32]
                for val in exth.get(105, ()):
                    s = val.decode(encoding, errors="replace").strip("\x00 ")
                    if s:
                        subjects.append(s)
                if 106 in exth:
                    published = exth[106][0].decode(encoding, errors="replace").strip("\x00 ")[:32]
                if 524 in exth:
                    language = exth[524][0].decode(encoding, errors="replace").strip("\x00 ")[:24]
                if 201 in exth and len(exth[201][0]) >= 4:
                    cov_rel = struct.unpack(">I", exth[201][0][:4])[0]
                    if cov_rel != 0xFFFFFFFF and first_image_idx is not None:
                        cand_idx = first_image_idx + cov_rel
                        if cand_idx < len(records):
                            cover_idx = cand_idx
        if mobi_len >= 228 and 16 + 228 <= len(rec0):
            extra_data_flags = struct.unpack(">H", rec0[16 + 226:16 + 228])[0]

    return {
        "records": records,
        "compression": compression,
        "text_length": text_length,
        "text_record_count": text_record_count,
        "encoding": encoding,
        "extra_data_flags": extra_data_flags,
        "first_image_idx": first_image_idx,
        "cover_idx": cover_idx,
        "title": title,
        "authors": authors,
        "publisher": publisher,
        "description": description,
        "isbn": isbn,
        "subjects": subjects,
        "published": published,
        "language": language,
    }


def parse_mobi(path, *, load_assets: bool = True, parse_chapters: bool = True) -> dict:
    """Parse a DRM-free ``.mobi``/``.prc``/``.azw``/``.azw3`` e-book into a BookDocument dict."""
    src = Path(path)
    if not src.is_file():
        raise core.PdfManagerError(f"MOBI file not found: {src}")
    info = _read_mobi_container(src)
    records = info["records"]

    # Extract embedded image records
    assets: dict[str, tuple[bytes, str]] = {}
    asset_map: dict[str, str] = {}
    recindex_to_asset: dict[int, str] = {}
    cover_bytes = None
    cover_mime = None

    cov_idx = info["cover_idx"]
    if cov_idx is not None and cov_idx < len(records):
        mime_c = _sniff_image_mime(records[cov_idx])
        if mime_c:
            cover_bytes = records[cov_idx]
            cover_mime = mime_c

    fii = info["first_image_idx"]
    if (load_assets or parse_chapters) and fii is not None:
        img_num = 0
        for rec_i in range(fii, len(records)):
            if len(assets) >= MAX_ASSET_COUNT:
                break
            data = records[rec_i]
            mime = _sniff_image_mime(data)
            img_num += 1
            if mime and len(data) <= MAX_ASSET_BYTES:
                ext = _ext_for_mime(mime)
                key = f"img_{img_num:04d}{ext}"
                assets[key] = (data, mime)
                asset_map[key] = key
                recindex_to_asset[img_num] = key

    chapters: list[dict] = []
    toc: list[dict] = []
    total_words = 0

    if parse_chapters:
        max_rec = min(1 + info["text_record_count"], len(records))
        text_chunks: list[bytes] = []
        total_raw = 0
        for rec in records[1:max_rec]:
            stripped = _strip_mobi_trailing(rec, info["extra_data_flags"])
            decomp = _decompress_palmdoc(stripped) if info["compression"] == 2 else stripped
            total_raw += len(decomp)
            if total_raw > MAX_EBOOK_UNCOMPRESSED_BYTES:
                raise core.PdfManagerError("MOBI text stream exceeds safe uncompressed size limit")
            text_chunks.append(decomp)
        raw_bytes = b"".join(text_chunks)
        if info["text_length"] > 0 and len(raw_bytes) > info["text_length"]:
            raw_bytes = raw_bytes[:info["text_length"]]
        html_str = raw_bytes.decode(info["encoding"], errors="replace")

        # Resolve MOBI's <img recindex="N"> into standard <img src="img_NNNN.ext">
        def _sub_recindex(match: re.Match) -> str:
            idx_val = int(match.group(1))
            key = recindex_to_asset.get(idx_val)
            return f'src="{key}"' if key else match.group(0)

        html_str = re.sub(r'\brecindex\s*=\s*["\']?(\d+)["\']?', _sub_recindex, html_str, flags=re.I)

        # Split on explicit Kindle pagebreaks (<mbp:pagebreak/>)
        parts = re.split(r"<mbp:pagebreak\b[^>]*/?>", html_str, flags=re.I)
        if len(parts) <= 1:
            # Also split gently before major <h1> chapter headings when present
            h1_splits = re.split(r"(?=<h1\b[^>]*>)", html_str, flags=re.I)
            parts = [p for p in h1_splits if p.strip()] or [html_str]

        for part in parts:
            if not part.strip():
                continue
            ex = _RichXhtmlExtractor(base_dir="", asset_map=asset_map)
            ex.feed(part)
            ex.close()
            clean_html = ex.finish()
            if not ex.blocks and not clean_html.strip():
                continue
            idx = len(chapters)
            heading_title = ""
            for blk in ex.blocks:
                if blk["kind"] == "heading" and blk.get("text"):
                    heading_title = blk["text"][:100]
                    break
            ch_title = heading_title or (info["title"] if idx == 0 else f"Section {idx + 1}")
            wc = sum(len((b.get("text") or "").split()) for b in ex.blocks)
            total_words += wc
            chapters.append({
                "index": idx,
                "id": f"mobi_{idx}",
                "title": ch_title,
                "href": f"mobi_{idx}",
                "html": clean_html,
                "blocks": ex.blocks,
                "footnotes": ex.footnotes,
                "word_count": wc,
            })
            toc.append({"title": ch_title, "chapter_index": idx, "anchor": "", "level": 0})

    rtl = (info["language"] or "").lower().split("-")[0] in _RTL_LANGS
    meta = _normalize_meta({
        "title": info["title"],
        "authors": info["authors"],
        "publisher": info["publisher"],
        "language": info["language"],
        "description": info["description"],
        "subjects": info["subjects"],
        "isbn": info["isbn"],
        "published": info["published"],
        "rtl": rtl,
        "format": "mobi",
        "word_count": total_words,
    })
    return {
        "metadata": meta,
        "chapters": chapters,
        "toc": toc,
        "cover_bytes": cover_bytes,
        "cover_mime": cover_mime,
        "assets": assets,
    }


# ---------------------------------------------------------------------------
# PDF -> BookDocument Extractor (for Reflowable Reading View & EPUB Export)
# ---------------------------------------------------------------------------

def _segments_to_html_and_text(segments, links=None) -> tuple[str, list[tuple[str, set[str], str | None]]]:
    from pdfmanager import webpage

    links = links or ()
    html_parts: list[str] = []
    runs: list[tuple[str, set[str], str | None]] = []

    for text, ch in segments:
        if not text:
            continue
        styles: set[str] = set()
        fam = (getattr(ch, "family", None) or "").lower()
        if getattr(ch, "bold", False):
            styles.add("b")
        if getattr(ch, "italic", False):
            styles.add("i")
        if any(h in fam for h in ("courier", "mono", "consolas", "menlo", "code", "fixed")):
            styles.add("code")
        idx = getattr(ch, "link", None)
        uri = links[idx].get("uri") if idx is not None and 0 <= idx < len(links) else None

        if runs and runs[-1][1] == styles and runs[-1][2] == uri:
            runs[-1] = (runs[-1][0] + text, styles, uri)
        else:
            runs.append((text, styles, uri))

        frag = html_mod.escape(text)
        if "code" in styles:
            frag = f"<code>{frag}</code>"
        if "b" in styles:
            frag = f"<strong>{frag}</strong>"
        if "i" in styles:
            frag = f"<em>{frag}</em>"
        if uri and uri.lower().startswith(("http://", "https://", "mailto:")):
            frag = f'<a href="{html_mod.escape(uri, quote=True)}" target="_blank" rel="noopener noreferrer">{frag}</a>'
        html_parts.append(frag)

    del webpage
    return "".join(html_parts), runs


def pdf_to_book_document(path, *, password=None, pages=None, max_pages: int = 120) -> dict:
    """Extract structured flowing chapters & figures from any PDF for Reading View or EPUB export."""
    from pdfmanager import core as _core, layout, webpage

    src = Path(path)
    reader = _core.open_pdf(src, password)
    total_pages = len(reader.pages)
    if pages is None and total_pages > max_pages:
        pages = list(range(1, max_pages + 1))

    pdf_meta = reader.metadata or {}
    meta_title = str(pdf_meta.get("/Title") or "").strip()
    meta_author = str(pdf_meta.get("/Author") or "").strip()
    meta_subject = str(pdf_meta.get("/Subject") or "").strip()

    try:
        pdf_outline = outline.get_outline(src, password=password)
    except Exception:
        pdf_outline = []

    flow_title, pages_items = webpage.flow(src, password=password, pages=pages)
    chosen_pages = pages if pages is not None else list(range(1, total_pages + 1))

    # Map outline level-0 bookmarks -> starting 1-based page numbers
    outline_breaks: dict[int, str] = {}
    for ent in pdf_outline:
        if ent.get("level", 0) == 0 and ent.get("page"):
            pno = int(ent["page"])
            if pno not in outline_breaks:
                outline_breaks[pno] = str(ent.get("title") or f"Section {len(outline_breaks) + 1}")[:120]

    assets: dict[str, tuple[bytes, str]] = {}
    chapter_buckets: list[dict] = []  # [{"title": str, "html": [], "blocks": [], "words": int}]
    img_counter = 0

    def _new_bucket(ctitle: str) -> dict:
        b = {"title": ctitle, "html": [], "blocks": [], "words": 0}
        chapter_buckets.append(b)
        return b

    use_outline_split = len(outline_breaks) >= 2
    cur = _new_bucket(meta_title or flow_title or book_stem(src))

    for p_idx, page_items in enumerate(pages_items):
        pno = chosen_pages[p_idx] if p_idx < len(chosen_pages) else (p_idx + 1)
        if use_outline_split and pno in outline_breaks:
            if cur["blocks"] or len(chapter_buckets) == 0:
                if not cur["blocks"] and chapter_buckets:
                    cur["title"] = outline_breaks[pno]
                else:
                    cur = _new_bucket(outline_breaks[pno])

        links = []
        list_buf: list[tuple[str, str]] = []

        def _flush_list():
            nonlocal list_buf
            if not list_buf:
                return
            tag = list_buf[0][0]
            cur["html"].append(f"<{tag}>" + "".join(f"<li>{ih}</li>" for _, ih in list_buf) + f"</{tag}>")
            list_buf = []

        for item in page_items:
            kind = item.get("kind")
            if kind == "links":
                links = item.get("links") or []
                continue
            if kind != "item":
                _flush_list()
            if kind == "heading":
                lvl = max(1, min(4, int(item.get("level") or 2)))
                ihtml, runs = _segments_to_html_and_text(item.get("segments") or (), links)
                plain = " ".join(_runs_text(runs).split())
                if not plain:
                    continue
                if not use_outline_split and lvl == 1 and cur["words"] > 80:
                    cur = _new_bucket(plain[:100])
                elif len(cur["blocks"]) == 0 and (cur["title"] == (meta_title or flow_title or book_stem(src))):
                    cur["title"] = plain[:100]
                cur["blocks"].append({"kind": "heading", "level": lvl, "runs": runs, "text": plain, "align": ""})
                cur["html"].append(f"<h{lvl}>{ihtml}</h{lvl}>")
                cur["words"] += len(plain.split())
            elif kind == "paragraph":
                ihtml, runs = _segments_to_html_and_text(item.get("segments") or (), links)
                plain = " ".join(_runs_text(runs).split())
                if not plain:
                    continue
                cur["blocks"].append({"kind": "para", "runs": runs, "text": plain, "align": ""})
                cur["html"].append(f"<p>{ihtml}</p>")
                cur["words"] += len(plain.split())
            elif kind == "item":
                ihtml, runs = _segments_to_html_and_text(item.get("segments") or (), links)
                plain = " ".join(_runs_text(runs).split())
                if not plain:
                    continue
                ltype = "ol" if re.match(r"^\s*\d+[.)]\s+", plain) else "ul"
                cleaned_plain = re.sub(r"^\s*(?:[•\-\*]|\d+[.)])\s+", "", plain)
                cur["blocks"].append({"kind": "list", "ordered": ltype == "ol", "index": len(list_buf) + 1, "level": 0, "runs": [(cleaned_plain, set(), None)], "text": cleaned_plain, "align": ""})
                list_buf.append((ltype, re.sub(r"^\s*(?:[•\-\*]|\d+[.)])\s+", "", ihtml)))
                cur["words"] += len(cleaned_plain.split())
            elif kind == "table":
                rows = item.get("rows") or []
                if not rows:
                    continue
                cur["blocks"].append({"kind": "table", "rows": rows, "has_header": len(rows) > 1})
                t_html = ["<table>"]
                for r_i, r in enumerate(rows):
                    ctag = "th" if r_i == 0 and len(rows) > 1 else "td"
                    t_html.append("<tr>" + "".join(f"<{ctag}>{html_mod.escape(str(c or ''))}</{ctag}>" for c in r) + "</tr>")
                t_html.append("</table>")
                cur["html"].append("".join(t_html))
                cur["words"] += sum(len(str(c).split()) for r in rows for c in r)
            elif kind == "image" and len(assets) < MAX_ASSET_COUNT:
                if item.get("data"):
                    try:
                        img_bytes, img_kind = item["data"], item["type"]
                        img_counter += 1
                        key = f"images/fig_{img_counter:04d}.{img_kind}"
                        mime = "image/jpeg" if img_kind in ("jpg", "jpeg") else f"image/{img_kind}"
                        assets[key] = (img_bytes, mime)
                        cur["blocks"].append({"kind": "img", "asset": key, "alt": f"Figure {img_counter}"})
                        q = urllib.parse.quote(key, safe="/")
                        cur["html"].append(
                            f'<figure><img data-asset-src="__ASSET__/{q}" '
                            f'src="data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==" alt="Figure {img_counter}"></figure>'
                        )
                    except Exception as exc:
                        _LOG.debug("ebooks.pdf_to_book_document.img: %s", exc)
        _flush_list()

    chapters: list[dict] = []
    toc: list[dict] = []
    total_words = 0
    for b in chapter_buckets:
        if not b["blocks"]:
            continue
        idx = len(chapters)
        total_words += b["words"]
        chapters.append({
            "index": idx,
            "id": f"pdf_{idx}",
            "title": b["title"],
            "href": f"pdf_{idx}",
            "html": "\n".join(b["html"]),
            "blocks": b["blocks"],
            "footnotes": {},
            "word_count": b["words"],
        })
        toc.append({"title": b["title"], "chapter_index": idx, "anchor": "", "level": 0})

    if not chapters:
        chapters.append({
            "index": 0,
            "id": "pdf_0",
            "title": meta_title or flow_title or book_stem(src),
            "href": "pdf_0",
            "html": "<p><em>No extractable text found in this document (run OCR first for scanned PDFs).</em></p>",
            "blocks": [{"kind": "para", "runs": [("No extractable text found.", set(), None)], "text": "No extractable text found.", "align": ""}],
            "footnotes": {},
            "word_count": 4,
        })
        toc.append({"title": chapters[0]["title"], "chapter_index": 0, "anchor": "", "level": 0})

    meta = _normalize_meta({
        "title": meta_title or flow_title or book_stem(src),
        "authors": [meta_author] if meta_author else [],
        "description": meta_subject,
        "format": "pdf",
        "word_count": total_words,
    })
    return {
        "metadata": meta,
        "chapters": chapters,
        "toc": toc,
        "cover_bytes": None,
        "cover_mime": None,
        "assets": assets,
    }


# ---------------------------------------------------------------------------
# Fast Metadata & Cover Readers (for Bookshelf & CLI without full typesetting)
# ---------------------------------------------------------------------------

def parse_ebook(path, *, load_assets: bool = True, parse_chapters: bool = True) -> dict:
    """Parse any supported e-book (.epub, .fb2, .fb2.zip, .mobi, .prc, .azw, .azw3, or .pdf)."""
    p = Path(path)
    ext = ebook_ext(p)
    if ext == ".epub":
        return parse_epub(p, load_assets=load_assets, parse_chapters=parse_chapters)
    if ext in (".fb2", ".fb2.zip"):
        return parse_fb2(p, load_assets=load_assets, parse_chapters=parse_chapters)
    if ext in (".mobi", ".prc", ".azw", ".azw3"):
        return parse_mobi(p, load_assets=load_assets, parse_chapters=parse_chapters)
    if ext == ".pdf":
        return pdf_to_book_document(p)
    raise core.PdfManagerError(f"Unsupported e-book format: {ext or p.suffix}")


# What programs write where nobody gave a title or an author, and titles that are only the name of the file it was made from.
_NOBODYS = re.compile(r"\W*(?:untitled|unknown|unspecified|anonymous|no title|none|null|document|presentation)\W*(?:document|author)?[\W\d_]*", re.I)
_FILE_NAMED = re.compile(r"microsoft (?:word|excel|powerpoint|publisher|visio) ?- .*"
                         r"|.*\.(?:docx?|xlsx?|pptx?|pdf|indd|qx[dp]|tex|dvi|ps|rtf|odt|txt|pages|pub|wpd|cdr|ai|eps|html?)", re.I | re.S)


def real_title(title, fallback):
    """``title`` if somebody gave the book one, else ``fallback`` (its file name)."""
    title = " ".join(str(title or "").split())
    return fallback if not title or _NOBODYS.fullmatch(title) or _FILE_NAMED.fullmatch(title) else title


def real_author(author):
    author = " ".join(str(author or "").split())
    return "" if _NOBODYS.fullmatch(author) else author


def read_metadata(path) -> dict:
    """Fast unified book metadata reader for EPUB, FB2, MOBI/AZW, CBZ (ComicInfo.xml), and PDF."""
    p = Path(path)
    ext = ebook_ext(p)
    if ext in (".epub", ".fb2", ".fb2.zip", ".mobi", ".prc", ".azw", ".azw3"):
        doc = parse_ebook(p, load_assets=False, parse_chapters=False)
        return doc["metadata"]
    if ext == ".cbz" and zipfile.is_zipfile(p):
        with zipfile.ZipFile(p, "r") as zf:
            for inf in zf.infolist():
                if not inf.is_dir() and inf.filename.lower().endswith("comicinfo.xml"):
                    try:
                        root = _safe_xml_root(_read_zip_member(zf, inf, 2_000_000))
                        vals = {_local_tag(el.tag): " ".join("".join(el.itertext()).split()) for el in root}
                        subjects = [g.strip() for g in (vals.get("genre") or "").split(",") if g.strip()]
                        return _normalize_meta({
                            "title": vals.get("title") or vals.get("series") or p.stem,
                            "authors": [a for a in (vals.get("writer") or "", vals.get("penciller") or "") if a],
                            "series": vals.get("series") or "",
                            "series_index": vals.get("number") or "",
                            "publisher": vals.get("publisher") or "",
                            "language": vals.get("languageiso") or "",
                            "description": vals.get("summary") or "",
                            "subjects": subjects,
                            "rtl": (vals.get("manga") or "").lower() == "yesandrighttoleft",
                            "format": "cbz",
                        })
                    except Exception:
                        break
        return _normalize_meta({"title": p.stem, "format": "cbz"})
    if ext == ".pdf":
        try:
            reader = core.open_pdf(p)
            info = reader.metadata or {}
            title = real_title(info.get("/Title"), p.stem)
            author = real_author(info.get("/Author"))
            subj = str(info.get("/Subject") or "").strip()
            return _normalize_meta({
                "title": title,
                "authors": [author] if author else [],
                "description": subj,
                "format": "pdf",
            })
        except Exception:
            return _normalize_meta({"title": p.stem, "format": "pdf"})
    return _normalize_meta({"title": book_stem(p), "format": ext.lstrip(".")})


def extract_cover_bytes(path) -> tuple[bytes, str] | None:
    """Fast cover extraction for EPUB, FB2, FB2.ZIP, MOBI/AZW without rendering all chapters."""
    p = Path(path)
    ext = ebook_ext(p)
    if ext in (".epub", ".fb2", ".fb2.zip", ".mobi", ".prc", ".azw", ".azw3"):
        doc = parse_ebook(p, load_assets=False, parse_chapters=False)
        if doc.get("cover_bytes"):
            return doc["cover_bytes"], doc.get("cover_mime") or "image/jpeg"
        # Fallback for EPUBs without OPF cover declaration: prefer image matching "cover"
        if ext == ".epub" and zipfile.is_zipfile(p):
            with zipfile.ZipFile(p, "r") as zf:
                imgs = [
                    inf for inf in zf.infolist()
                    if not inf.is_dir()
                    and inf.file_size <= MAX_ASSET_BYTES
                    and "__MACOSX" not in inf.filename.split("/")
                    and Path(inf.filename).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif")
                ]
                if imgs:
                    imgs.sort(key=lambda inf: (0 if "cover" in inf.filename.lower() else 1, _natural_key(inf.filename)))
                    raw = _read_zip_member(zf, imgs[0], MAX_ASSET_BYTES)
                    mime = _sniff_image_mime(raw)
                    if mime:
                        return raw, mime
        # Fallback for MOBI without EXTH 201 cover offset: first image record
        if ext in (".mobi", ".prc", ".azw", ".azw3"):
            doc2 = parse_mobi(p, load_assets=True, parse_chapters=False)
            for data, mime in doc2.get("assets", {}).values():
                return data, mime
    return None


# ---------------------------------------------------------------------------
# Publication-Grade ReportLab Book Typesetter
# ---------------------------------------------------------------------------

def _pick_font(sample_text: str, family: str, bold: bool = False, italic: bool = False) -> str:
    fam = family if family in ("serif", "sans", "mono") else "serif"
    # Use core ZPDF CJK/Unicode-aware font lookup for non-ASCII or standard Base-14 Latin styles
    if sample_text and any(ord(ch) > 255 for ch in sample_text):
        try:
            return fonts.font_for(sample_text, family=fam, bold=bold)
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("ebooks._pick_font: %s", exc)
    table = {
        "serif": {
            (False, False): "Times-Roman",
            (True, False): "Times-Bold",
            (False, True): "Times-Italic",
            (True, True): "Times-BoldItalic",
        },
        "sans": {
            (False, False): "Helvetica",
            (True, False): "Helvetica-Bold",
            (False, True): "Helvetica-Oblique",
            (True, True): "Helvetica-BoldOblique",
        },
        "mono": {
            (False, False): "Courier",
            (True, False): "Courier-Bold",
            (False, True): "Courier-Oblique",
            (True, True): "Courier-BoldOblique",
        },
    }[fam]
    return table[(bold, italic)]


def render_book_to_pdf(
    book: dict,
    output_pdf,
    *,
    preset: str = "letter",
    font_family: str = "serif",
    font_size: float = 11.0,
    line_height: float = 1.42,
    margin_pt: float | None = None,
    justify: bool = False,
    running_headers: bool = False,
    page_numbers: bool = False,
    include_cover: bool = True,
) -> dict:
    """Typeset a parsed BookDocument dict into a publication-grade PDF with TOC bookmarks."""
    from PIL import Image as PilImage, ImageOps
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DictionaryObject, NameObject
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (
        HRFlowable, Image as RlImage, PageBreak, Paragraph,
        Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    dst = Path(output_pdf)
    meta = book.get("metadata") or {}
    chapters = book.get("chapters") or []
    assets = book.get("assets") or {}
    toc = book.get("toc") or []
    book_title = meta.get("title") or "E-Book"
    rtl = bool(meta.get("rtl"))

    preset_key = preset if preset in BOOK_PRESETS else "letter"
    pagesize = BOOK_PRESETS[preset_key]
    page_w, page_h = pagesize
    margin = float(margin_pt) if margin_pt is not None else PRESET_DEFAULT_MARGIN[preset_key]
    margin = max(18.0, min(margin, min(page_w, page_h) * 0.25))
    body_size = max(8.0, min(float(font_size or 11.0), 22.0))
    leading_ratio = max(1.15, min(float(line_height or 1.42), 2.2))

    max_img_w = max(72.0, page_w - 2 * margin)
    max_img_h = max(96.0, page_h - 2 * margin - 44.0)

    story: list = []
    page_marks: dict[int, int] = {}
    chapter_titles: list[tuple[int, str]] = []
    has_cover_page = False

    def _pil_to_rl_image(img_raw: bytes, max_w: float, max_h: float) -> RlImage | None:
        with PilImage.open(io.BytesIO(img_raw)) as pil:
            pil = ImageOps.exif_transpose(pil)
            iw, ih = pil.size
            if iw <= 0 or ih <= 0:
                return None
            out_buf = io.BytesIO()
            if pil.mode in ("RGBA", "LA", "PA"):
                rgba = pil.convert("RGBA")
                bg = PilImage.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                bg.save(out_buf, format="JPEG", quality=88)
            else:
                pil.convert("RGB").save(out_buf, format="JPEG", quality=88)
            out_buf.seek(0)
        scale = min(1.0, max_w / float(iw), max_h / float(ih))
        return RlImage(out_buf, width=iw * scale, height=ih * scale)

    if include_cover and book.get("cover_bytes"):
        try:
            cov_img = _pil_to_rl_image(book["cover_bytes"], page_w - 24.0, page_h - 24.0)
            if cov_img is not None:
                story.append(cov_img)
                has_cover_page = True
        except Exception as exc:
            _LOG.debug("ebooks.render_cover: %s", exc)

    def _safe_para(xml_markup: str, plain_text: str, style: ParagraphStyle) -> Paragraph:
        try:
            return Paragraph(xml_markup, style)
        except Exception:
            safe = _xml_escape(_XML_CTRL_RE.sub("", plain_text))
            return Paragraph(safe or " ", style)

    def _align_enum(block_align: str):
        if block_align == "center":
            return TA_CENTER
        if block_align == "right":
            return TA_RIGHT
        if block_align == "left":
            return TA_LEFT
        if rtl:
            return TA_RIGHT
        return TA_JUSTIFY if justify else TA_LEFT

    heading_fam = "sans" if font_family != "mono" else "mono"
    body_fam = font_family if font_family in ("serif", "sans", "mono") else "serif"

    total_ch = max(1, len(chapters))
    rendered_chapters = 0
    for chap in chapters:
        idx = int(chap.get("index", rendered_chapters))
        blocks = chap.get("blocks") or []
        if not blocks:
            continue
        progress.check()
        progress.report(rendered_chapters, total_ch, "typesetting e-book chapter")

        if story:
            story.append(PageBreak())
        elif has_cover_page:
            story.append(PageBreak())

        ch_title = (chap.get("title") or f"Chapter {rendered_chapters + 1}").strip()
        marked_chapter = False

        def _mark(flowable):
            nonlocal marked_chapter
            if not marked_chapter:
                flowable._ebook_chap_idx = idx
                chapter_titles.append((idx, ch_title))
                marked_chapter = True

        if rendered_chapters == 0 and meta.get("format") in ("fb2", "mobi") and book_title:
            first_txt = (blocks[0].get("text") or "").strip().lower() if blocks else ""
            if book_title.strip().lower() not in first_txt:
                ht_style = ParagraphStyle(
                    f"eb_booktitle_{idx}",
                    fontName=_pick_font(book_title, heading_fam, bold=True),
                    fontSize=body_size * 1.75,
                    leading=body_size * 2.15,
                    alignment=TA_RIGHT if rtl else TA_LEFT,
                    spaceBefore=2,
                    spaceAfter=4,
                    keepWithNext=True,
                )
                p_bt = _safe_para(f"<b>{_xml_escape(book_title)}</b>", book_title, ht_style)
                _mark(p_bt)
                story.append(p_bt)
                if meta.get("author"):
                    au_txt = str(meta["author"])
                    au_style = ParagraphStyle(
                        f"eb_bookauthor_{idx}",
                        fontName=_pick_font(au_txt, body_fam, italic=True),
                        fontSize=body_size * 1.05,
                        leading=body_size * 1.35,
                        alignment=TA_RIGHT if rtl else TA_LEFT,
                        textColor=colors.HexColor("#475569"),
                        spaceAfter=10,
                    )
                    story.append(_safe_para(f"<i>{_xml_escape(au_txt)}</i>", au_txt, au_style))
                story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cbd5e1"),
                                        spaceBefore=2, spaceAfter=12))

        for blk_idx, blk in enumerate(blocks):
            kind = blk.get("kind")
            if kind == "hr":
                hr = HRFlowable(width="45%", thickness=0.6, color=colors.HexColor("#9ca3af"),
                                spaceBefore=8, spaceAfter=8, hAlign="CENTER")
                _mark(hr)
                story.append(hr)
                continue

            if kind == "img":
                akey = blk.get("asset") or ""
                asset_entry = assets.get(akey)
                if not asset_entry:
                    continue
                try:
                    rl_img = _pil_to_rl_image(asset_entry[0], max_img_w, max_img_h)
                    if rl_img is not None:
                        _mark(rl_img)
                        story.append(rl_img)
                        cap = (blk.get("caption") or "").strip()
                        if cap:
                            cap_st = ParagraphStyle(
                                f"eb_cap_{idx}_{blk_idx}",
                                fontName=_pick_font(cap, body_fam, italic=True),
                                fontSize=max(8.0, body_size * 0.85),
                                leading=body_size * 1.2,
                                alignment=TA_CENTER,
                                textColor=colors.HexColor("#4b5563"),
                                spaceBefore=4,
                                spaceAfter=8,
                            )
                            story.append(_safe_para(f"<i>{_xml_escape(cap)}</i>", cap, cap_st))
                        else:
                            story.append(Spacer(1, 8))
                except Exception as exc:
                    _LOG.debug("ebooks.render_img %s: %s", akey, exc)
                continue

            if kind == "caption":
                cap = (blk.get("text") or "").strip()
                if cap:
                    cap_st = ParagraphStyle(
                        f"eb_cap_{idx}_{blk_idx}",
                        fontName=_pick_font(cap, body_fam, italic=True),
                        fontSize=max(8.0, body_size * 0.85),
                        leading=body_size * 1.2,
                        alignment=TA_CENTER,
                        textColor=colors.HexColor("#4b5563"),
                        spaceAfter=8,
                    )
                    p_cap = _safe_para(f"<i>{_xml_escape(cap)}</i>", cap, cap_st)
                    _mark(p_cap)
                    story.append(p_cap)
                continue

            if kind == "table":
                rows = blk.get("rows") or []
                if not rows:
                    continue
                ncols = max(len(r) for r in rows)
                if ncols <= 0:
                    continue
                cell_style = ParagraphStyle(
                    f"eb_cell_{idx}_{blk_idx}",
                    fontName=_pick_font(str(rows[0]), body_fam),
                    fontSize=max(7.5, body_size * 0.86),
                    leading=max(10.0, body_size * 1.15),
                    alignment=TA_LEFT,
                )
                tbl_data = []
                for r_i, row in enumerate(rows):
                    padded = [str(row[c] if c < len(row) else "") for c in range(ncols)]
                    row_cells = []
                    for cell_txt in padded:
                        esc = _xml_escape(_XML_CTRL_RE.sub("", cell_txt))
                        if r_i == 0 and blk.get("has_header"):
                            esc = f"<b>{esc}</b>"
                        row_cells.append(_safe_para(esc, cell_txt, cell_style))
                    tbl_data.append(row_cells)
                col_w = max_img_w / ncols
                tbl = Table(tbl_data, colWidths=[col_w] * ncols, repeatRows=1 if blk.get("has_header") else 0)
                t_cmds = [
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
                if blk.get("has_header"):
                    t_cmds.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")))
                tbl.setStyle(TableStyle(t_cmds))
                _mark(tbl)
                story.append(tbl)
                story.append(Spacer(1, 8))
                continue

            if kind == "pre":
                raw_code = _XML_CTRL_RE.sub("", blk.get("text") or "")
                wrapped: list[str] = []
                max_cols = max(44, int(max_img_w / (body_size * 0.52)))
                for ln in raw_code.splitlines():
                    if len(ln) <= max_cols:
                        wrapped.append(ln)
                    else:
                        wrapped.extend(textwrap.wrap(ln, width=max_cols, replace_whitespace=False, drop_whitespace=False) or [""])
                pre_style = ParagraphStyle(
                    f"eb_pre_{idx}_{blk_idx}",
                    fontName=_pick_font(raw_code, "mono"),
                    fontSize=max(7.5, body_size * 0.82),
                    leading=max(9.5, body_size * 1.12),
                    leftIndent=10,
                    rightIndent=10,
                    backColor=colors.HexColor("#f3f4f6"),
                    spaceBefore=4,
                    spaceAfter=8,
                )
                pre_flow = Preformatted("\n".join(wrapped[:200]), pre_style)
                _mark(pre_flow)
                story.append(pre_flow)
                continue

            runs = blk.get("runs") or [(blk.get("text") or "", set(), None)]
            plain = blk.get("text") or _runs_text(runs)
            if not plain:
                continue

            if kind == "heading":
                lvl = int(blk.get("level") or 2)
                if not marked_chapter and lvl <= 2:
                    ch_title = plain[:100]
                sz = body_size * (1.64 if lvl == 1 else (1.36 if lvl == 2 else (1.18 if lvl == 3 else 1.06)))
                st = ParagraphStyle(
                    f"eb_h{lvl}_{idx}_{blk_idx}",
                    fontName=_pick_font(plain, heading_fam, bold=True),
                    fontSize=sz,
                    leading=sz * 1.32,
                    alignment=_align_enum(blk.get("align") or ""),
                    spaceBefore=14 if lvl == 1 else 10,
                    spaceAfter=8 if lvl <= 2 else 5,
                    keepWithNext=True,
                )
                xml_m = _runs_to_rl_xml(runs, rtl=rtl)
                para = _safe_para(f"<b>{xml_m}</b>" if "<b>" not in xml_m else xml_m, plain, st)
                _mark(para)
                story.append(para)
            elif kind == "list":
                lvl = int(blk.get("level") or 0)
                indent = 18.0 * (lvl + 1)
                prefix = f"{blk.get('index', 1)}. " if blk.get("ordered") else "• "
                st = ParagraphStyle(
                    f"eb_li_{idx}_{blk_idx}",
                    fontName=_pick_font(plain, body_fam),
                    fontSize=body_size,
                    leading=body_size * leading_ratio,
                    alignment=TA_RIGHT if rtl else TA_LEFT,
                    leftIndent=0 if rtl else indent,
                    rightIndent=indent if rtl else 0,
                    spaceAfter=4,
                )
                xml_m = _xml_escape(prefix) + _runs_to_rl_xml(runs, rtl=rtl)
                para = _safe_para(xml_m, prefix + plain, st)
                _mark(para)
                story.append(para)
            elif kind in ("quote", "epigraph", "poem"):
                st = ParagraphStyle(
                    f"eb_{kind}_{idx}_{blk_idx}",
                    fontName=_pick_font(plain, body_fam, italic=(kind in ("epigraph", "poem"))),
                    fontSize=body_size * (0.95 if kind != "para" else 1.0),
                    leading=body_size * leading_ratio,
                    alignment=_align_enum("right" if kind == "epigraph" else (blk.get("align") or "")),
                    leftIndent=0 if rtl else (24 if kind == "epigraph" else 18),
                    rightIndent=18 if rtl else (6 if kind == "epigraph" else 10),
                    textColor=colors.HexColor("#334155") if kind in ("quote", "epigraph") else colors.black,
                    spaceBefore=4,
                    spaceAfter=7,
                )
                xml_m = _runs_to_rl_xml(runs, rtl=rtl)
                para = _safe_para(xml_m, plain, st)
                _mark(para)
                story.append(para)
            else:
                st = ParagraphStyle(
                    f"eb_p_{idx}_{blk_idx}",
                    fontName=_pick_font(plain, body_fam),
                    fontSize=body_size,
                    leading=body_size * leading_ratio,
                    alignment=_align_enum(blk.get("align") or ""),
                    spaceBefore=1,
                    spaceAfter=6,
                )
                xml_m = _runs_to_rl_xml(runs, rtl=rtl)
                para = _safe_para(xml_m, plain, st)
                _mark(para)
                story.append(para)

        rendered_chapters += 1

    if not story:
        raise core.PdfManagerError("E-Book contains no extractable text or images")

    buf = io.BytesIO()

    class _BookmarkDoc(SimpleDocTemplate):
        def afterFlowable(self, flowable):
            key = getattr(flowable, "_ebook_chap_idx", None)
            if key is not None:
                page_marks.setdefault(key, self.page)

    def _draw_running_chrome(canvas, doc_obj):
        pno = doc_obj.page
        if has_cover_page and pno == 1:
            return
        canvas.saveState()
        hdr_font = "Helvetica"
        canvas.setFont(hdr_font, 8.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        if running_headers and book_title:
            hdr_y = page_h - margin + 10.0
            canvas.drawCentredString(page_w / 2.0, hdr_y, book_title[:72])
            canvas.setStrokeColor(colors.HexColor("#e2e8f0"))
            canvas.setLineWidth(0.4)
            canvas.line(margin, hdr_y - 4.0, page_w - margin, hdr_y - 4.0)
        if page_numbers:
            display_no = pno - 1 if has_cover_page else pno
            canvas.drawCentredString(page_w / 2.0, max(14.0, margin - 16.0), str(display_no))
        canvas.restoreState()

    doc = _BookmarkDoc(
        buf,
        pagesize=pagesize,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=margin,
        title=book_title,
        author=meta.get("author") or "",
        subject=meta.get("description") or "",
    )
    if running_headers or page_numbers:
        doc.build(story, onFirstPage=_draw_running_chrome, onLaterPages=_draw_running_chrome)
    else:
        doc.build(story)
    buf.seek(0)

    reader = PdfReader(buf)
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)

    # Set clean PDF /Info metadata
    info_dict = {"/Title": book_title, "/Creator": "ZPDF E-Book Studio"}
    if meta.get("author"):
        info_dict["/Author"] = meta["author"]
    if meta.get("description"):
        info_dict["/Subject"] = meta["description"][:500]
    writer.add_metadata(info_dict)

    # Build hierarchical PDF Outline bookmarks using parsed TOC mapped to page_marks
    parent_stack: list[tuple[int, object]] = []
    if toc:
        for item in toc:
            cidx = item.get("chapter_index")
            pno = page_marks.get(cidx)
            if pno and 1 <= pno <= len(writer.pages):
                lvl = max(0, int(item.get("level") or 0))
                while parent_stack and parent_stack[-1][0] >= lvl:
                    parent_stack.pop()
                parent_ref = parent_stack[-1][1] if parent_stack else None
                outline_ref = writer.add_outline_item(title=item["title"], page_number=pno - 1, parent=parent_ref)
                parent_stack.append((lvl, outline_ref))
    else:
        for idx_k, title_v in chapter_titles:
            pno = page_marks.get(idx_k)
            if pno and 1 <= pno <= len(writer.pages):
                writer.add_outline_item(title=title_v, page_number=pno - 1)

    if rtl:
        writer._root_object[NameObject("/ViewerPreferences")] = DictionaryObject(
            {NameObject("/Direction"): NameObject("/R2L")}
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as fh:
        writer.write(fh)

    return {
        "pages": len(writer.pages),
        "chapters": rendered_chapters,
        "rtl": rtl,
        "title": book_title,
        "metadata": meta,
        "output": str(dst),
    }


def fb2_to_pdf(src_path, output_pdf, **options) -> dict:
    """Convert ``.fb2`` or ``.fb2.zip`` into a publication-grade PDF."""
    book = parse_fb2(src_path)
    return render_book_to_pdf(book, output_pdf, **options)


def mobi_to_pdf(src_path, output_pdf, **options) -> dict:
    """Convert a DRM-free ``.mobi``/``.prc``/``.azw``/``.azw3`` into a publication-grade PDF."""
    book = parse_mobi(src_path)
    return render_book_to_pdf(book, output_pdf, **options)


def ebook_to_pdf(src_path, output_pdf, **options) -> dict:
    """Convert any supported e-book format into a publication-grade PDF with preset options."""
    book = parse_ebook(src_path)
    return render_book_to_pdf(book, output_pdf, **options)
