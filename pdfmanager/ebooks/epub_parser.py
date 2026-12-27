# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""EPUB 2 / 3 parser."""
from __future__ import annotations

import base64
import html as html_mod
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from pdfmanager import core
from ._common import *  # noqa: F403
from .xhtml import *  # noqa: F403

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



__all__ = ['_find_opf_path_in_zip', '_parse_epub_nav_toc', '_parse_epub_ncx_toc', 'parse_epub']
