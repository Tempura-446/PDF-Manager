# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""PDF -> BookDocument extractor and ReportLab book typesetter."""
from __future__ import annotations

import base64
import html as html_mod
import io
import re
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

from pdfmanager import core, fonts, outline, progress
from ._common import *  # noqa: F403
from .fb2 import parse_fb2
from .mobi import parse_mobi
from .xhtml import *  # noqa: F403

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
    from . import parse_ebook

    book = parse_ebook(src_path)
    return render_book_to_pdf(book, output_pdf, **options)

__all__ = ['_segments_to_html_and_text', 'pdf_to_book_document', '_pick_font', 'render_book_to_pdf', 'fb2_to_pdf', 'mobi_to_pdf', 'ebook_to_pdf']
