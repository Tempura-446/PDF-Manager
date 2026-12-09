# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Reflowable E-Book Reading View, bidirectional EPUB export, re-typesetting, and annotation HTTP routes."""

import collections
import hashlib
import json
import math
import secrets
import tempfile
import threading
import urllib.parse
from http import HTTPStatus
from pathlib import Path

from pdfmanager.server.common import (
    MAX_UPLOAD, UserError, _bool, _download_headers, _num, _parse_multipart,
    gui_hook, lazy_module,
)

appdata = lazy_module("pdfmanager.appdata")
ebooks = lazy_module("pdfmanager.ebooks")
epub = lazy_module("pdfmanager.epub")
universal = lazy_module("pdfmanager.universal")

_SAFE_INLINE_ASSET_MIMES = frozenset({
    "image/png", "image/jpeg", "image/gif", "image/webp",
    "image/bmp", "image/tiff", "image/avif",
})

_EBOOK_CACHE_LOCK = threading.Lock()
_EBOOK_CACHE = collections.OrderedDict()  # token -> {"assets": dict, "cover_bytes": bytes|None, "cover_mime": str|None, "bytes_size": int}
_EBOOK_SOURCE_TOKENS = {}  # (resolved_str, mtime_ns, size) -> token
_EBOOK_CACHE_MAX_BOOKS = 6
_EBOOK_CACHE_MAX_BYTES = 120 * 1024 * 1024

_ANNOT_LOCK = threading.Lock()


def _safe_book_key(raw: str) -> str:
    clean = "".join(ch for ch in str(raw or "").strip() if ch.isalnum() or ch in "_-.")[:80]
    return clean


def _notes_path() -> Path:
    return appdata.data_dir() / "ebook-notes.json"


def _load_all_notes() -> dict:
    p = _notes_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _put_ebook_cache(assets: dict, cover_bytes, cover_mime, source_key=None) -> str:
    token = secrets.token_urlsafe(12)
    assets_size = sum(len(v[0]) for v in (assets or {}).values()) + (len(cover_bytes) if cover_bytes else 0)
    with _EBOOK_CACHE_LOCK:
        _EBOOK_CACHE[token] = {
            "assets": assets or {},
            "cover_bytes": cover_bytes,
            "cover_mime": cover_mime,
            "bytes_size": assets_size,
        }
        _EBOOK_CACHE.move_to_end(token)
        if source_key is not None:
            _EBOOK_SOURCE_TOKENS[source_key] = token
        while len(_EBOOK_CACHE) > _EBOOK_CACHE_MAX_BOOKS or (
            len(_EBOOK_CACHE) > 1 and sum(v["bytes_size"] for v in _EBOOK_CACHE.values()) > _EBOOK_CACHE_MAX_BYTES
        ):
            old_tok, _ = _EBOOK_CACHE.popitem(last=False)
            stale_keys = [k for k, v in _EBOOK_SOURCE_TOKENS.items() if v == old_tok]
            for sk in stale_keys:
                _EBOOK_SOURCE_TOKENS.pop(sk, None)
    return token


class EbookRoutesMixin:
    """E-Book Reading View structure, safe asset serving, re-typesetting PDF, EPUB export, and highlights."""

    def _resolve_ebook_request(self, body: bytes, tmp_dir: Path):
        """Parse JSON {file_id, ...} OR multipart upload (file + fields) into (path, fields_dict, from_disk_bool)."""
        ctype = (self.headers.get("Content-Type") or "").lower()
        if "multipart/form-data" in ctype:
            fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
            if not uploads:
                raise UserError("no file received")
            _field_name, raw_name, file_bytes = uploads[0]
            if not file_bytes or len(file_bytes) > MAX_UPLOAD:
                raise UserError("invalid uploaded file")
            clean_name = Path(raw_name or "book.epub").name or "book.epub"
            ext = universal.file_ext(clean_name)
            safe_fname = universal.SAFE_INPUT_FILENAMES.get(ext)
            if not safe_fname:
                raise UserError(f"unsupported file type: {ext or clean_name}")
            src = tmp_dir / safe_fname
            src.write_bytes(file_bytes)
            fields.setdefault("_original_name", clean_name)
            return src, fields, False

        data = json.loads((body or b"{}").decode("utf-8"))
        if not isinstance(data, dict):
            raise UserError("invalid JSON payload")
        file_id = str(data.get("file_id") or data.get("id") or "").strip()
        if not file_id or self.opened is None:
            raise UserError("no open document specified")
        path = self.opened.get(file_id)
        if path is None or not path.is_file():
            raise UserError("that file is no longer available")
        data.setdefault("_original_name", path.name)
        return path, data, True

    def _ebook_structure(self, body: bytes):
        with tempfile.TemporaryDirectory(prefix="pdfm-ebview-") as tmp:
            src, opts, on_disk = self._resolve_ebook_request(body, Path(tmp))
            password = (str(opts.get("password") or "") or None)
            orig_name = str(opts.get("_original_name") or src.name)
            ext = universal.file_ext(orig_name)
            is_native_ebook = ext in ebooks.EBOOK_EXTS

            book_id = ""
            if on_disk:
                try:
                    resolved = str(src.resolve())
                    book_id = hashlib.sha256(resolved.encode("utf-8", errors="ignore")).hexdigest()[:16]
                except OSError:
                    book_id = ""
            else:
                book_id = hashlib.sha256(orig_name.encode("utf-8", errors="ignore")).hexdigest()[:16]

            if is_native_ebook:
                doc = ebooks.parse_ebook(src, load_assets=True, parse_chapters=True)
            elif ext == ".pdf":
                doc = ebooks.pdf_to_book_document(src, password=password)
            elif ext in universal.CONVERTIBLE_EXTS:
                pdf_bytes = universal.to_pdf_bytes_cached(src)
                if isinstance(pdf_bytes, Exception):
                    raise UserError(f"could not read {orig_name}: {pdf_bytes}") from None
                pdf_tmp = Path(tmp) / "converted.pdf"
                pdf_tmp.write_bytes(pdf_bytes)
                doc = ebooks.pdf_to_book_document(pdf_tmp)
            else:
                raise UserError(f"unsupported format for Reading View: {ext or orig_name}")

        if not on_disk and (doc["metadata"].get("title") or "").lower() in ("", "input", "upload", "converted"):
            doc["metadata"]["title"] = ebooks.book_stem(orig_name) or orig_name

        token = _put_ebook_cache(doc.get("assets") or {}, doc.get("cover_bytes"), doc.get("cover_mime"))
        asset_base = f"/api/ebook/asset/{token}/"
        chapters_out = []
        for ch in doc.get("chapters") or ():
            chapters_out.append({
                "index": ch["index"],
                "id": ch["id"],
                "title": ch["title"],
                "href": ch.get("href") or ch["id"],
                "html": (ch.get("html") or "").replace("__ASSET__/", asset_base),
                "footnotes": ch.get("footnotes") or {},
                "word_count": int(ch.get("word_count") or 0),
            })

        return self._send(HTTPStatus.OK, {
            "ok": True,
            "token": token,
            "book_id": book_id,
            "is_ebook": is_native_ebook,
            "format": doc["metadata"].get("format") or ext.lstrip("."),
            "metadata": doc["metadata"],
            "toc": doc.get("toc") or [],
            "chapters": chapters_out,
            "total_words": int(doc["metadata"].get("word_count") or 0),
            "est_read_min": int(doc["metadata"].get("est_read_min") or 0),
            "has_cover": bool(doc.get("cover_bytes")),
        })

    def _ebook_asset(self, rel_path: str):
        raw = str(rel_path or "").lstrip("/")
        if "\x00" in raw or ".." in raw.split("/"):
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        book_token, sep, asset_enc = raw.partition("/")
        if not book_token or not sep or not asset_enc:
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        asset_key = urllib.parse.unquote(asset_enc).split("?", 1)[0]
        if "\x00" in asset_key or ".." in asset_key.split("/"):
            return self._error(HTTPStatus.NOT_FOUND, "not found")

        with _EBOOK_CACHE_LOCK:
            entry = _EBOOK_CACHE.get(book_token)
            if entry is not None:
                _EBOOK_CACHE.move_to_end(book_token)
        if entry is None:
            return self._error(HTTPStatus.NOT_FOUND, "e-book session expired")

        def _asset_response(data_bytes: bytes, mime_type: str | None):
            base_mime = (mime_type or "application/octet-stream").split(";", 1)[0].strip().lower()
            headers = {
                "Cache-Control": "private, max-age=300",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox",
            }
            if base_mime in _SAFE_INLINE_ASSET_MIMES:
                out_mime = base_mime
            else:
                out_mime = "application/octet-stream"
                headers["Content-Disposition"] = "attachment"
            return self._send(HTTPStatus.OK, data_bytes, out_mime, headers)

        if asset_key == "__cover__":
            cov_bytes = entry.get("cover_bytes")
            cov_mime = entry.get("cover_mime") or "image/jpeg"
            if not cov_bytes:
                return self._error(HTTPStatus.NOT_FOUND, "no cover")
            return _asset_response(cov_bytes, cov_mime)

        found = (entry.get("assets") or {}).get(asset_key)
        if found is None:
            return self._error(HTTPStatus.NOT_FOUND, "asset not found")
        data, mime = found
        return _asset_response(data, mime)

    def _ebook_export_pdf(self, body: bytes):
        with tempfile.TemporaryDirectory(prefix="pdfm-ebpdf-") as tmp:
            tmp_dir = Path(tmp)
            src, opts, _ = self._resolve_ebook_request(body, tmp_dir)
            orig_name = str(opts.get("_original_name") or src.name)
            ext = universal.file_ext(orig_name)
            if ext not in ebooks.EBOOK_EXTS:
                raise UserError("Re-typesetting requires an .epub, .fb2, .fb2.zip, or .mobi/.azw e-book")
            preset = str(opts.get("preset") or "trade_6x9").strip().lower()
            if preset not in ebooks.BOOK_PRESETS:
                preset = "trade_6x9"
            font_family = str(opts.get("font_family") or "serif").strip().lower()
            font_size = _num(opts.get("font_size"), float, 11.0)
            line_height = _num(opts.get("line_height"), float, 1.45)
            margin_raw = opts.get("margin_pt")
            margin_pt = _num(margin_raw, float, 44.0) if margin_raw not in (None, "") else None
            justify = _bool(opts.get("justify", True))
            running_headers = _bool(opts.get("running_headers", True))
            page_numbers = _bool(opts.get("page_numbers", True))
            include_cover = _bool(opts.get("include_cover", True))

            out_pdf = tmp_dir / "typeset.pdf"
            ebooks.ebook_to_pdf(
                src,
                out_pdf,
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
            pdf_bytes = out_pdf.read_bytes()

        stem = ebooks.book_stem(orig_name) or "book"
        dl_hdrs = gui_hook("_download_headers", _download_headers)(f"{stem}_{preset}.pdf")
        return self._send(HTTPStatus.OK, pdf_bytes, "application/pdf", dl_hdrs)

    def _ebook_to_epub(self, body: bytes):
        with tempfile.TemporaryDirectory(prefix="pdfm-pdf2ep-") as tmp:
            tmp_dir = Path(tmp)
            src, opts, _ = self._resolve_ebook_request(body, tmp_dir)
            orig_name = str(opts.get("_original_name") or src.name)
            ext = universal.file_ext(orig_name)
            if ext != ".pdf":
                raise UserError("PDF -> EPUB conversion requires a PDF file")
            password = (str(opts.get("password") or "") or None)
            title = str(opts.get("title") or "").strip() or None
            author = str(opts.get("author") or "").strip() or None
            language = str(opts.get("language") or "en").strip() or "en"
            include_cover = _bool(opts.get("include_cover", True))
            extract_images = _bool(opts.get("extract_images", True))
            split_chapters = _bool(opts.get("split_chapters", True))

            out_epub = tmp_dir / "export.epub"
            epub.pdf_to_epub(
                src,
                out_epub,
                password=password,
                title=title,
                author=author,
                language=language,
                include_cover=include_cover,
                extract_images=extract_images,
                split_chapters=split_chapters,
            )
            ep_bytes = out_epub.read_bytes()

        stem = ebooks.book_stem(orig_name) or "document"
        dl_hdrs = gui_hook("_download_headers", _download_headers)(f"{stem}.epub")
        return self._send(HTTPStatus.OK, ep_bytes, "application/epub+zip", dl_hdrs)

    def _ebook_annotations_get(self, book_id: str):
        key = _safe_book_key(book_id)
        if not key:
            return self._send(HTTPStatus.OK, {"book_id": "", "highlights": [], "bookmarks": []})
        with _ANNOT_LOCK:
            data = _load_all_notes()
            entry = data.get(key) if isinstance(data.get(key), dict) else {}
        return self._send(HTTPStatus.OK, {
            "book_id": key,
            "highlights": list(entry.get("highlights") or ()),
            "bookmarks": list(entry.get("bookmarks") or ()),
        })

    def _ebook_annotations_save(self, body: bytes):
        def _safe_nonneg_int(val) -> int:
            if isinstance(val, bool) or val is None or val == "":
                return 0
            try:
                num = float(val)
            except (TypeError, ValueError, OverflowError):
                return 0
            if not math.isfinite(num):
                return 0
            return max(0, int(num))

        def _safe_ratio(val) -> float:
            if isinstance(val, bool) or val is None or val == "":
                return 0.0
            try:
                num = float(val)
            except (TypeError, ValueError, OverflowError):
                return 0.0
            if not math.isfinite(num):
                return 0.0
            return max(0.0, min(1.0, num))

        try:
            data = json.loads((body or b"{}").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise UserError("invalid annotations JSON payload")
        if not isinstance(data, dict):
            raise UserError("invalid annotations JSON payload")
        key = _safe_book_key(data.get("book_id") or "")
        if not key:
            raise UserError("missing book_id")
        raw_hl = data.get("highlights")
        raw_bm = data.get("bookmarks")

        clean_hl = []
        if isinstance(raw_hl, list):
            for h in raw_hl[:500]:
                if not isinstance(h, dict):
                    continue
                txt = " ".join(str(h.get("text") or "").split())[:2000]
                if not txt:
                    continue
                color = str(h.get("color") or "yellow").lower()
                if color not in ("yellow", "mint", "sky", "rose"):
                    color = "yellow"
                clean_hl.append({
                    "id": str(h.get("id") or secrets.token_hex(6))[:32],
                    "chapter": _safe_nonneg_int(h.get("chapter")),
                    "chapter_title": str(h.get("chapter_title") or "")[:120],
                    "text": txt,
                    "note": " ".join(str(h.get("note") or "").split())[:2000],
                    "color": color,
                    "created_at": str(h.get("created_at") or "")[:40],
                })

        clean_bm = []
        if isinstance(raw_bm, list):
            for b in raw_bm[:200]:
                if not isinstance(b, dict):
                    continue
                clean_bm.append({
                    "id": str(b.get("id") or secrets.token_hex(6))[:32],
                    "chapter": _safe_nonneg_int(b.get("chapter")),
                    "ratio": _safe_ratio(b.get("ratio")),
                    "label": " ".join(str(b.get("label") or "").split())[:160],
                    "created_at": str(b.get("created_at") or "")[:40],
                })

        with _ANNOT_LOCK:
            all_notes = _load_all_notes()
            if not clean_hl and not clean_bm:
                all_notes.pop(key, None)
            else:
                all_notes[key] = {"highlights": clean_hl, "bookmarks": clean_bm}
            if len(all_notes) > 500:
                all_notes = dict(list(all_notes.items())[-500:])
            appdata.write_private(_notes_path(), json.dumps(all_notes, indent=2, ensure_ascii=False))

        return self._send(HTTPStatus.OK, {"ok": True, "book_id": key, "highlights": clean_hl, "bookmarks": clean_bm})
