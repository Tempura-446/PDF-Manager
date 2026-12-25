# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Rich XHTML -> Sanitized Reading View HTML + Structured ReportLab Blocks."""
from __future__ import annotations

import base64
import html as html_mod
import posixpath
import re
import urllib.parse
from html.parser import HTMLParser

from ._common import *  # noqa: F403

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



__all__ = ['_ALLOWED_HTML_TAGS', '_VOID_TAGS', '_DROP_SUBTREE_TAGS', '_INLINE_STYLE_ALLOW', '_SAFE_ALIGN', '_sanitize_style', '_extract_align', '_RichXhtmlExtractor', 'sanitize_chapter_html']
