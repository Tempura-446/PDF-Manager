# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Unified Offline E-Book Engine (EPUB 2/3, FB2 / FB2.ZIP, DRM-free MOBI/AZW, Typesetting)."""
from __future__ import annotations

import base64
import html as html_mod
import re
from pathlib import Path

from pdfmanager import core
from ._common import *  # noqa: F403
from .epub_parser import *  # noqa: F403
from .fb2 import *  # noqa: F403
from .mobi import *  # noqa: F403
from .pdf_export import *  # noqa: F403
from .xhtml import *  # noqa: F403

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


