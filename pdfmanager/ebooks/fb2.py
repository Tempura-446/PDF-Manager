# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""FictionBook 2 (.fb2 and .fb2.zip) parser."""
from __future__ import annotations

import base64
import html as html_mod
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from pdfmanager import core
from ._common import *  # noqa: F403
from .xhtml import *  # noqa: F403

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



__all__ = ['_read_fb2_xml_bytes', '_fb2_href', '_fb2_inline_runs', 'parse_fb2']
