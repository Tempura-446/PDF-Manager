# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Reader HTTP route handlers (file streaming, save/undo, layers, text edit, OCR fix, markups, comments)."""

import logging
import json
import tempfile
import urllib.parse
from http import HTTPStatus
from pathlib import Path

from pdfmanager import filefacts
from pdfmanager.server.common import (
    MARKUPS_IN_HEADER, RecentFiles, SavedOver, UserError,
    _bool, _byte_range, _download_headers, _file_stamp, _parse_multipart,
    _replace_file, _safe_name, gui_hook, lazy_module, reveal_in_file_manager,
)

comments = lazy_module("pdfmanager.comments")
core = lazy_module("pdfmanager.core")
crop = lazy_module("pdfmanager.crop")
layers = lazy_module("pdfmanager.layers")
markup = lazy_module("pdfmanager.markup")
outline = lazy_module("pdfmanager.outline")
pageimages = lazy_module("pdfmanager.pageimages")
textedit = lazy_module("pdfmanager.textedit")
viewports = lazy_module("pdfmanager.viewports")


import collections
import threading

_SAFE_OPEN_CACHE = collections.OrderedDict()
_SAFE_OPEN_LOCK = threading.Lock()
_SAFE_OPEN_MAX = 4
_COMPANION_SYNC_LOCK = threading.Lock()


def _get_safe_open_cached(cache_key, path):
    from pdfmanager import risks

    with _SAFE_OPEN_LOCK:
        hit = _SAFE_OPEN_CACHE.get(cache_key)
        if hit is not None:
            _SAFE_OPEN_CACHE.move_to_end(cache_key)
            return hit
    with tempfile.TemporaryDirectory(prefix="pdfm-safe-") as tmp:
        safe_path = Path(tmp) / "safe.pdf"
        try:
            risks.make_safe(path, safe_path)
        except Exception as exc:  # noqa: BLE001 - fail closed when policy requires Make Safe
            return exc
        safe_bytes = safe_path.read_bytes()
    with _SAFE_OPEN_LOCK:
        _SAFE_OPEN_CACHE[cache_key] = safe_bytes
        _SAFE_OPEN_CACHE.move_to_end(cache_key)
        while len(_SAFE_OPEN_CACHE) > _SAFE_OPEN_MAX:
            _SAFE_OPEN_CACHE.popitem(last=False)
    return safe_bytes


from pdfmanager import universal as _universal

_BOOK_OPEN_EXTS = _universal.CONVERTIBLE_EXTS


def _get_cbz_open_cached(cache_key, path):
    del cache_key  # universal.to_pdf_bytes_cached keys on (resolved, mtime_ns, size)
    return _universal.to_pdf_bytes_cached(path)


def _resolve_opened_pdf(opened_path, tmp_dir):
    """Return a PDF Path for ``opened_path``, converting & caching any supported non-PDF format."""
    p = Path(opened_path)
    if p.suffix.lower() not in _BOOK_OPEN_EXTS:
        return p
    pdf_bytes = _universal.to_pdf_bytes_cached(p)
    if isinstance(pdf_bytes, Exception):
        raise UserError(f"could not open {p.name}: {pdf_bytes}") from None
    out = Path(tmp_dir) / "book.pdf"
    out.write_bytes(pdf_bytes)
    return out


class ReaderRoutesMixin:
    """Reader, annotation, layer, text-edit, OCR-correction, and markup endpoints."""

    def _open_file(self, key):
        """A file opened from this computer. Big files are read in pieces
        (HTTP Range): the reader shows the first pages without waiting for
        the whole file."""
        from pdfmanager import policy, risks

        path = self.opened.get(key) if self.opened is not None else None
        if path is None or not path.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "that file is no longer available")
        # The path is percent-encoded like the name: a folder called
        # "Документы" would otherwise be unsendable.
        is_book = path.suffix.lower() in _BOOK_OPEN_EXTS
        display_name = f"{path.stem}.pdf" if is_book else path.name
        headers = {"X-Pdfm-Filename": gui_hook("_download_headers", _download_headers)(display_name)["X-Pdfm-Filename"],
                   "X-Pdfm-Path": urllib.parse.quote(str(path), safe=""),
                   "X-Pdfm-Stamp": _file_stamp(path), "Accept-Ranges": "bytes"}

        if is_book:
            cache_key = (str(path), headers["X-Pdfm-Stamp"])
            cbz_bytes = _get_cbz_open_cached(cache_key, path)
            if isinstance(cbz_bytes, Exception):
                return self._error(HTTPStatus.UNPROCESSABLE_ENTITY, f"couldn't open {path.suffix.upper()} file: {cbz_bytes}")
            size = len(cbz_bytes)
            wanted = self.headers.get("Range")
            span = _byte_range(wanted, size) if wanted else (0, size - 1)
            if span is None:
                return self._send(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"", "application/pdf",
                                  {**headers, "Content-Range": f"bytes */{size}"})
            start, end = span
            if start == 0:
                RecentFiles.add(path)
            if wanted:
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            self._start(HTTPStatus.PARTIAL_CONTENT if wanted else HTTPStatus.OK, "application/pdf",
                        end - start + 1, headers)
            self.wfile.write(cbz_bytes[start:end + 1])
            return

        if policy.requires_make_safe_on_open():
            # Administrator policy requires Make Safe sanitization before opening.
            # Cache sanitized bytes by (path, stamp) so multi-range pdf.js loads don't re-run make_safe per chunk.
            cache_key = (str(path), headers["X-Pdfm-Stamp"])
            safe_bytes = _get_safe_open_cached(cache_key, path)
            if isinstance(safe_bytes, Exception):
                return self._error(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    f"cannot open file: administrator policy requires Make Safe sanitization ({safe_bytes})",
                )
            headers["X-Pdfm-Made-Safe"] = "1"
            size = len(safe_bytes)
            wanted = self.headers.get("Range")
            span = _byte_range(wanted, size) if wanted else (0, size - 1)
            if span is None:
                return self._send(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"", "application/pdf",
                                  {**headers, "Content-Range": f"bytes */{size}"})
            start, end = span
            if start == 0:
                RecentFiles.add(path)
            if wanted:
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            self._start(HTTPStatus.PARTIAL_CONTENT if wanted else HTTPStatus.OK, "application/pdf",
                        end - start + 1, headers)
            self.wfile.write(safe_bytes[start:end + 1])
            return

        size = path.stat().st_size
        wanted = self.headers.get("Range")
        span = _byte_range(wanted, size) if wanted else (0, size - 1)
        if span is None:
            return self._send(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, b"", "application/pdf",
                              {**headers, "Content-Range": f"bytes */{size}"})
        start, end = span
        if start == 0:
            RecentFiles.add(path)
        if wanted:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._start(HTTPStatus.PARTIAL_CONTENT if wanted else HTTPStatus.OK, "application/pdf",
                    end - start + 1, headers)
        # The file is open only while a piece is read, never while it's being
        # sent: on Windows an open file can't be replaced (Save) or deleted,
        # and the reader may act on it as soon as the last byte arrives.
        at, left = start, end - start + 1
        while left > 0:
            with path.open("rb") as f:
                f.seek(at)
                chunk = f.read(min(left, 1 << 20))
            if not chunk:
                break
            self.wfile.write(chunk)
            at += len(chunk)
            left -= len(chunk)

    def _layers(self, body):
        """The layers of a PDF, for the reader's Layers tab (see layers.info):
        of a file opened from this computer (field "id") or of an uploaded copy."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        password = fields.get("password") or None
        if fields.get("id"):
            opened = self._opened_path(fields["id"])
            if opened.suffix.lower() in _BOOK_OPEN_EXTS:
                return self._send(HTTPStatus.OK, {"layers": []})
            return self._send(HTTPStatus.OK, layers.info(opened, password))
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            path = Path(tmp) / "file.pdf"
            path.write_bytes(uploads[0][2])
            return self._send(HTTPStatus.OK, layers.info(path, password))

    def _layers_change(self, how, body):
        """The reader's choice of layers ("hidden": a JSON list of pdf.js
        ids), saved as the way the file opens ("save") or made part of the
        page ("flatten"); sends back the changed PDF."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            hidden = json.loads(fields.get("hidden") or "[]")
        except ValueError:
            hidden = None
        if not isinstance(hidden, list) or not all(isinstance(h, str) for h in hidden):
            raise UserError("hidden must be a list of layers")
        password = fields.get("password") or None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src, out = Path(tmp) / "file.pdf", Path(tmp) / "layers.pdf"
            src.write_bytes(uploads[0][2])
            if how == "save":
                layers.save_visibility(src, out, hidden, password)
            else:
                layers.flatten_layers(src, out, hidden=hidden, password=password)
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)  # stays protected
            data = out.read_bytes()
        return self._send(HTTPStatus.OK, data, "application/pdf")

    def _scales(self, body):
        """The drawing scales stored in a PDF (see viewports.py): of a file
        opened from this computer (field "id") or of an uploaded copy."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        password = fields.get("password") or None
        if fields.get("id"):
            path = self.opened.get(fields["id"]) if self.opened is not None else None
            if path is None:
                raise UserError("that file is no longer available")
            if path.suffix.lower() in _BOOK_OPEN_EXTS:
                return self._send(HTTPStatus.OK, {"pages": []})
            return self._send(HTTPStatus.OK, {"pages": viewports.stored_scales(path, password)})
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            path = Path(tmp) / "file.pdf"
            path.write_bytes(uploads[0][2])
            return self._send(HTTPStatus.OK, {"pages": viewports.stored_scales(path, password)})

    def _save_in_place(self, key, body):
        """Write the reader's copy of an opened file over the file itself:
        to a temporary file next to it first, then swapped in, so a failure
        halfway never leaves a broken file. If another program changed the
        file since it was opened, the answer is 409 unless X-Pdfm-Force."""
        path = self.opened.get(key) if self.opened is not None else None
        if path is None:
            raise UserError("this file can't be saved in place; use Save as")
        if path.suffix.lower() != ".pdf":
            raise UserError(f"{path.name} is not a PDF archive; use Save as to export your edits as a PDF")
        if b"%PDF" not in body[:1024]:
            raise UserError("not a PDF")
        expected = self.headers.get("X-Pdfm-Stamp", "")
        if (path.exists() and expected and _file_stamp(path) != expected
                and self.headers.get("X-Pdfm-Force") != "1"):
            return self._send(HTTPStatus.CONFLICT, {"error": f"{path.name} was changed by another "
                                                             "program", "changed": True})
        # What the file held, for Undo (not for big files: kept in memory).
        before = None
        try:
            if path.stat().st_size <= SavedOver.LIMIT:
                before = path.read_bytes()
        except OSError:
            pass
        _replace_file(path, body)
        RecentFiles.add(path)
        stamp = _file_stamp(path)
        undo = self.saved_over.add(path, before, stamp) if self.saved_over is not None else None
        return self._send(HTTPStatus.OK, {"path": str(path), "stamp": stamp, "undo": undo})

    def _unsave(self, data):
        """Put back what a file held before Save wrote over it (the "undo"
        that save gave). Refused when the file has changed since."""
        item = self.saved_over.pop(str(data.get("undo", ""))) if self.saved_over is not None else None
        if item is None:
            raise UserError("that can no longer be undone")
        path, before, stamp = item
        if not path.exists() or _file_stamp(path) != stamp:
            raise UserError(f"{path.name} has changed since it was saved, so it was left as it is")
        _replace_file(path, before)
        return self._send(HTTPStatus.OK, {"path": str(path), "stamp": _file_stamp(path)})

    def _reveal(self, data):
        """Show a file in Explorer / Finder / the file manager: only a file
        the app has open or has saved, never any path the page names."""
        known = None
        if self.opened is not None:
            if data.get("id"):
                known = self.opened.get(str(data["id"]))
            elif data.get("path"):
                known = self.opened.find(data["path"])
        if known is None:
            return self._error(HTTPStatus.FORBIDDEN, "not a file ZPDF has open")
        if not known.exists():
            raise UserError("that file is no longer there")
        gui_hook("reveal_in_file_manager", reveal_in_file_manager)(known)
        return self._send(HTTPStatus.OK, {"ok": True})

    def _recent(self):
        """Recently opened files that still exist, each with an id the
        reader can open."""
        files = []
        for item in RecentFiles.load():
            path = Path(item["path"])
            if path.is_file() and self.opened is not None:
                files.append({"id": self.opened.add(path), "name": path.name, "path": str(path),
                              "folder": str(path.parent), "opened": item.get("opened"),
                              "facts": filefacts.remembered(path), "failed": RecentFiles.is_failed(item)})
        return self._send(HTTPStatus.OK, {"files": files})

    def _outline(self, body):
        """The bookmarks of an uploaded PDF, or (detect=1) suggestions from
        its headings."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            path = Path(tmp) / "file.pdf"
            path.write_bytes(uploads[0][2])
            password = fields.get("password") or None
            pages = len(core.open_pdf(path, password).pages)
            items = (outline.detect_headings(path, password) if _bool(fields.get("detect"))
                     else outline.get_outline(path, password))
        return self._send(HTTPStatus.OK, {"items": items, "pages": pages})

    def _comments(self, what, body):
        """The reader's comment summary (PDF), XFDF export, or XFDF import
        (the changed PDF)."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        password = fields.get("password") or None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            out = Path(tmp) / "out"
            name = fields.get("name") or "document.pdf"
            if what == "summary":
                comments.summary_pdf(comments.collect(src, password), out, name)
                return self._send(HTTPStatus.OK, out.read_bytes(), "application/pdf")
            if what == "markdown":
                group_by = fields.get("group_by") or "page"
                if group_by not in comments.GROUP_MODES:
                    raise UserError(f"unknown grouping {group_by!r}")
                found = comments.filter_comments(
                    comments.collect(src, password),
                    author=fields.get("author") or None,
                    kind=fields.get("kind") or None,
                )
                md = comments.to_markdown(found, title=name, group_by=group_by)
                return self._send(HTTPStatus.OK, md.encode("utf-8"), "text/markdown; charset=utf-8",
                                  {"X-Pdfm-Count": str(comments.count(found))})
            if what == "export":
                n = comments.export_xfdf(src, out, password)
                return self._send(HTTPStatus.OK, out.read_bytes(), "application/vnd.adobe.xfdf",
                                  {"X-Pdfm-Count": str(n)})
            xfdf = next((data for key, _, data in uploads if key == "xfdf"), None)
            if xfdf is None:
                raise UserError("choose the comments file (.xfdf) to add")
            (Path(tmp) / "in.xfdf").write_bytes(xfdf)
            added, skipped = comments.import_xfdf(src, Path(tmp) / "in.xfdf", out, password)
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)  # stays protected
            return self._send(HTTPStatus.OK, out.read_bytes(), "application/pdf",
                              {"X-Pdfm-Added": str(added), "X-Pdfm-Skipped": ",".join(skipped)})

    def _drawing_open(self, body):
        """Convert an uploaded .dxf or .dwg drawing to a layered, scaled PDF for the reader."""
        from pdfmanager import dxf

        raw_name = self.headers.get("X-Pdfm-Filename") or "drawing.dxf"
        try:
            raw_name = urllib.parse.unquote(raw_name)
        except Exception as _exc:
            logging.getLogger("zpdf").debug("reader_routes.ReaderRoutesMixin._drawing_open: %s", _exc)
        name = Path(raw_name).name or "drawing.dxf"
        ext = Path(name).suffix.lower()
        if ext == ".dwg":
            temp_name = "input.dwg"
        elif ext == ".dxf":
            temp_name = "input.dxf"
        else:
            raise UserError("choose a .dxf or .dwg drawing")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / temp_name
            out = Path(tmp) / "output.pdf"
            src.write_bytes(body)
            dxf.drawing_to_pdf(src, out)
            pdf_bytes = out.read_bytes()
        return self._send(HTTPStatus.OK, pdf_bytes, "application/pdf",
                          {"X-Pdfm-Filename": urllib.parse.quote(f"{Path(name).stem}.pdf")})

    def _cbz_open(self, body):
        """Convert an uploaded .cbz comic/manga archive to a PDF for the reader."""
        from pdfmanager import cbz

        raw_name = self.headers.get("X-Pdfm-Filename") or "comic.cbz"
        try:
            raw_name = urllib.parse.unquote(raw_name)
        except Exception as _exc:
            logging.getLogger("zpdf").debug("reader_routes.ReaderRoutesMixin._cbz_open: %s", _exc)
        name = Path(raw_name).name or "comic.cbz"
        if Path(name).suffix.lower() != ".cbz":
            raise UserError("choose a .cbz comic or manga archive")
        with tempfile.TemporaryDirectory(prefix="pdfm-cbz-") as tmp:
            src = Path(tmp) / "input.cbz"
            out = Path(tmp) / "output.pdf"
            src.write_bytes(body)
            cbz.cbz_to_pdf(src, out)
            pdf_bytes = out.read_bytes()
        return self._send(HTTPStatus.OK, pdf_bytes, "application/pdf",
                          {"X-Pdfm-Filename": urllib.parse.quote(f"{Path(name).stem}.pdf")})

    def _epub_open(self, body):
        """Convert an uploaded .epub e-book to a PDF for the reader."""
        from pdfmanager import epub

        raw_name = self.headers.get("X-Pdfm-Filename") or "book.epub"
        try:
            raw_name = urllib.parse.unquote(raw_name)
        except Exception as _exc:
            logging.getLogger("zpdf").debug("reader_routes._epub_open: %s", _exc)
        name = Path(raw_name).name or "book.epub"
        if Path(name).suffix.lower() != ".epub":
            raise UserError("choose an .epub e-book")
        with tempfile.TemporaryDirectory(prefix="pdfm-epub-") as tmp:
            src = Path(tmp) / "input.epub"
            out = Path(tmp) / "output.pdf"
            src.write_bytes(body)
            epub.epub_to_pdf(src, out)
            pdf_bytes = out.read_bytes()
        return self._send(HTTPStatus.OK, pdf_bytes, "application/pdf",
                          {"X-Pdfm-Filename": urllib.parse.quote(f"{Path(name).stem}.pdf")})

    def _open_universal_upload(self, body):
        """Convert any uploaded supported file (Office, Markdown, CSV, JSON, HTML, EML, FB2, TIFF, DXF, etc.) to PDF."""
        if not body:
            raise UserError("no file received")
        raw_name = self.headers.get("X-Pdfm-Filename") or "document.txt"
        try:
            raw_name = urllib.parse.unquote(raw_name)
        except Exception as _exc:
            logging.getLogger("zpdf").debug("reader_routes._open_universal_upload: %s", _exc)
        name = Path(raw_name).name or "document.txt"
        ext = Path(name).suffix.lower()
        safe_in = _universal.SAFE_INPUT_FILENAMES.get(ext)
        if not safe_in:
            raise UserError(f"unsupported file type: {ext or '(none)'}")
        with tempfile.TemporaryDirectory(prefix="pdfm-univ-") as tmp:
            src = Path(tmp) / safe_in
            out = Path(tmp) / "output.pdf"
            src.write_bytes(body)
            _universal.to_pdf(src, out)
            pdf_bytes = out.read_bytes()
        return self._send(HTTPStatus.OK, pdf_bytes, "application/pdf",
                          {"X-Pdfm-Filename": urllib.parse.quote(f"{Path(name).stem}.pdf")})

    def _cbr_open(self, body):
        """Convert an uploaded .cbr comic archive to a PDF for the reader."""
        from pdfmanager import cbz

        raw_name = self.headers.get("X-Pdfm-Filename") or "comic.cbr"
        try:
            raw_name = urllib.parse.unquote(raw_name)
        except Exception as _exc:
            logging.getLogger("zpdf").debug("reader_routes._cbr_open: %s", _exc)
        name = Path(raw_name).name or "comic.cbr"
        if Path(name).suffix.lower() != ".cbr":
            raise UserError("choose a .cbr comic or manga archive")
        with tempfile.TemporaryDirectory(prefix="pdfm-cbr-") as tmp:
            src = Path(tmp) / "input.cbr"
            out = Path(tmp) / "output.pdf"
            src.write_bytes(body)
            cbz.cbr_to_pdf(src, out)
            pdf_bytes = out.read_bytes()
        return self._send(HTTPStatus.OK, pdf_bytes, "application/pdf",
                          {"X-Pdfm-Filename": urllib.parse.quote(f"{Path(name).stem}.pdf")})

    def _images_open(self, body):
        """Convert one or more uploaded images (or an image folder drop) into a single PDF."""
        from pdfmanager import cbz

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no images uploaded")
        items = [(fname or f"page_{i:03d}.png", data) for i, (_field, fname, data) in enumerate(uploads, 1)]
        title = (fields.get("title") or "").strip() or Path(items[0][0]).stem or "images"
        rtl = _bool(fields.get("rtl"))
        with tempfile.TemporaryDirectory(prefix="pdfm-imgs-") as tmp:
            out = Path(tmp) / "images.pdf"
            cbz.images_to_pdf(items, out, rtl_viewer=rtl)
            pdf_bytes = out.read_bytes()
        return self._send(HTTPStatus.OK, pdf_bytes, "application/pdf",
                          {"X-Pdfm-Filename": urllib.parse.quote(f"{_safe_name(title)}.pdf")})

    def _library_list(self, query="", tag="", favorite_only=False):
        from pdfmanager import bookshelf

        return self._send(HTTPStatus.OK, bookshelf.scan_library(query=query, tag=tag, favorite_only=favorite_only))

    def _library_favorite(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        book_id = str(data.get("id") or "").strip()
        if not book_id:
            raise UserError("no book id")
        fav = data.get("favorite")
        res = bookshelf.toggle_favorite(book_id, favorite=None if fav is None else bool(fav))
        if res is None:
            raise UserError("book not found")
        return self._send(HTTPStatus.OK, res)

    def _library_tags(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        book_id = str(data.get("id") or "").strip()
        if not book_id:
            raise UserError("no book id")
        raw_tags = data.get("tags")
        if isinstance(raw_tags, str):
            tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        elif isinstance(raw_tags, list):
            tags = [str(t).strip() for t in raw_tags if str(t).strip()]
        else:
            tags = []
        res = bookshelf.set_tags(book_id, tags)
        if res is None:
            raise UserError("book not found")
        return self._send(HTTPStatus.OK, res)

    def _library_auto_tag(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        overwrite = bool(data.get("overwrite", False))
        return self._send(HTTPStatus.OK, bookshelf.auto_tag_library(overwrite=overwrite))

    def _library_folder(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        action = str(data.get("action") or "add").strip().lower()
        folder = str(data.get("path") or "").strip()
        if action == "remove":
            bookshelf.remove_folder(folder)
        else:
            if not folder:
                raise UserError("enter a folder path")
            bookshelf.add_folder(folder)
        return self._send(HTTPStatus.OK, bookshelf.scan_library())

    def _library_thumb(self, book_id):
        from pdfmanager import bookshelf

        path = bookshelf.find_by_id(book_id)
        if path is None:
            return self._error(HTTPStatus.NOT_FOUND, "book not found")
        raw = bookshelf.cover_thumbnail(path)
        if not raw:
            return self._error(HTTPStatus.NOT_FOUND, "thumbnail unavailable")
        return self._send(HTTPStatus.OK, raw, "image/jpeg", {"Cache-Control": "private, max-age=300"})

    def _library_open(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        book_id = str(data.get("id") or "").strip()
        if not book_id:
            raise UserError("no book id")
        p = bookshelf.find_by_id(book_id)
        if p is None or not p.is_file():
            raise UserError("file not found")
        key = self.opened.add(p)
        return self._send(HTTPStatus.OK, {
            "id": key,
            "name": p.name,
            "path": str(p),
            "progress": bookshelf.get_progress(p),
        })

    def _library_progress_get(self, file_id=""):
        from pdfmanager import bookshelf

        path = self.opened.get(file_id) if (file_id and self.opened is not None) else None
        if path is None or not path.is_file():
            return self._send(HTTPStatus.OK, {"progress": None})
        return self._send(HTTPStatus.OK, {"progress": bookshelf.get_progress(path)})

    def _library_progress_save(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        file_id = str(data.get("file_id") or data.get("id") or "").strip()
        path = self.opened.get(file_id) if (file_id and self.opened is not None) else None
        if path is None or not path.is_file():
            return self._send(HTTPStatus.OK, {"ok": False, "progress": None})
        entry = bookshelf.save_progress(
            path,
            page=data.get("page", 1),
            total=data.get("total", 0),
            zoom=data.get("zoom", ""),
            rtl=bool(data.get("rtl", False)),
            spread=bool(data.get("spread", False)),
        )
        return self._send(HTTPStatus.OK, {"ok": True, "progress": entry})

    def _library_search(self, query="", limit=50):
        from pdfmanager import bookshelf

        try:
            cap = int(limit or 50)
        except ValueError:
            cap = 50
        return self._send(HTTPStatus.OK, bookshelf.search_library(query=query, limit=cap))

    def _library_index_status(self):
        from pdfmanager import bookshelf

        return self._send(HTTPStatus.OK, bookshelf.index_status())

    def _library_index_rebuild(self):
        from pdfmanager import bookshelf

        return self._send(HTTPStatus.OK, bookshelf.rebuild_index())

    def _library_ask(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        query = str(data.get("query") or data.get("q") or "").strip()
        if not query:
            raise UserError("enter a question")
        top_k = data.get("top_k") or 6
        model = (str(data.get("model") or "").strip() or None)
        return self._send(HTTPStatus.OK, bookshelf.ask_library(query, top_k=top_k, model=model))

    def _translate_manga_batch(self, body):
        """Batch-translate uploaded or bookshelf/opened .cbz/.cbr/.pdf manga chapters."""
        from pdfmanager import bookshelf, cbz

        ctype = self.headers.get("Content-Type", "")
        src_lang = "ja"
        dst_lang = "en"
        export_fmt = "cbz"
        manga_ai = True
        engine = "auto"

        with tempfile.TemporaryDirectory(prefix="pdfm-mbatch-") as tmp:
            tmp_root = Path(tmp)
            in_dir = tmp_root / "in"
            out_dir = tmp_root / "out"
            in_dir.mkdir()
            in_paths = []

            if "multipart/form-data" in ctype:
                fields, uploads = _parse_multipart(ctype, body)
                if not uploads:
                    raise UserError("upload one or more .cbz, .cbr, or .pdf manga files")
                src_lang = (fields.get("source_lang") or fields.get("from") or "ja").strip()
                dst_lang = (fields.get("target_lang") or fields.get("to") or "en").strip()
                export_fmt = (fields.get("export_format") or fields.get("format") or "cbz").strip().lower()
                manga_ai = _bool(fields.get("manga_ai", "1"))
                engine = (fields.get("engine") or "auto").strip()
                for idx, (_field, fname, raw) in enumerate(uploads):
                    ext = Path(str(fname or "")).suffix.lower()
                    if ext not in (".cbz", ".cbr", ".pdf"):
                        ext = ".cbz"
                    dest = in_dir / f"chapter_{idx + 1:03d}{ext}"
                    dest.write_bytes(raw)
                    in_paths.append(dest)
            else:
                data = json.loads(body or b"{}")
                src_lang = str(data.get("source_lang") or "ja").strip()
                dst_lang = str(data.get("target_lang") or "en").strip()
                export_fmt = str(data.get("export_format") or "cbz").strip().lower()
                manga_ai = bool(data.get("manga_ai", True))
                engine = str(data.get("engine") or "auto").strip()
                for bid in data.get("book_ids") or ():
                    p = bookshelf.find_by_id(str(bid))
                    if p is not None and p.is_file():
                        in_paths.append(p)
                for fid in data.get("file_ids") or ():
                    p = self.opened.get(str(fid)) if self.opened is not None else None
                    if p is not None and p.is_file():
                        in_paths.append(p)
                if not in_paths:
                    raise UserError("specify valid book_ids or file_ids")

            cbz.translate_manga_batch(
                in_paths, out_dir,
                src_lang=src_lang, dst_lang=dst_lang,
                export_format=export_fmt, manga_ai=manga_ai, engine=engine,
            )
            outs = sorted(p for p in out_dir.iterdir() if p.is_file()) if out_dir.is_dir() else []
            if not outs:
                raise UserError("no chapters could be translated")
            if len(outs) == 1:
                raw_out = outs[0].read_bytes()
                mime = "application/pdf" if outs[0].suffix.lower() == ".pdf" else "application/vnd.comicbook+zip"
                return self._send(
                    HTTPStatus.OK, raw_out, mime,
                    {"X-Pdfm-Filename": urllib.parse.quote(outs[0].name)},
                )
            import io
            import re
            import zipfile

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for p in outs:
                    zf.write(p, arcname=p.name)
            safe_lang = re.sub(r"[^A-Za-z0-9_-]+", "-", dst_lang).strip("-") or "en"
            return self._send(
                HTTPStatus.OK, buf.getvalue(), "application/zip",
                {"X-Pdfm-Filename": urllib.parse.quote(f"manga-translated-{safe_lang}.zip")},
            )

    def _companion_drop(self, body):
        """Receive camera scan photos or wireless file drops from a paired phone
        and immediately open the result in the desktop ZPDF Reader."""
        import os
        import re
        import time

        from pdfmanager import appdata, cbz

        ctype = self.headers.get("Content-Type", "")
        fields, uploads = _parse_multipart(ctype, body)
        if not uploads:
            raise UserError("no files uploaded")
        mode = str(fields.get("mode") or "open").strip().lower()
        drop_dir = (appdata.data_dir() / "phone-drops").resolve()
        drop_dir.mkdir(parents=True, exist_ok=True)
        drop_prefix = str(drop_dir) + os.sep
        stamp = time.strftime("%Y%m%d-%H%M%S")

        image_exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
        doc_exts = _universal.ALL_OPEN_EXTS

        opened_ids = []
        first_name = ""
        image_items = []

        for idx, (_field, fname, raw) in enumerate(uploads):
            ext = Path(str(fname or "")).suffix.lower()
            if mode == "scan" or ext in image_exts:
                image_items.append((f"page_{idx + 1:03d}{ext if ext in image_exts else '.jpg'}", raw))
            elif ext in doc_exts:
                stem = re.sub(r"[^\w.-]+", "_", Path(str(fname or "drop")).stem).strip("._") or f"phone_{stamp}"
                out_str = os.path.normpath(os.path.join(str(drop_dir), f"{stem}_{stamp}_{idx + 1}{ext}"))
                if not out_str.startswith(drop_prefix):
                    raise UserError("invalid filename")
                target = Path(out_str)
                target.write_bytes(raw)
                fid = self.opened.add(target)
                opened_ids.append(fid)
                if not first_name:
                    first_name = target.name
            else:
                raise UserError(f"unsupported file type: {ext or 'unknown'}")

        if image_items:
            pdf_name = f"PhoneScan_{stamp}.pdf"
            out_str = os.path.normpath(os.path.join(str(drop_dir), pdf_name))
            if not out_str.startswith(drop_prefix):
                raise UserError("invalid scan filename")
            pdf_target = Path(out_str)
            cbz.images_to_pdf(image_items, pdf_target)
            fid = self.opened.add(pdf_target)
            opened_ids.append(fid)
            if not first_name:
                first_name = pdf_target.name

        if opened_ids and getattr(self, "events", None) is not None:
            self.events.push({
                "open": opened_ids,
                "toast": f"Received from phone: {first_name}",
            })
        return self._send(HTTPStatus.OK, {
            "ok": True,
            "ids": opened_ids,
            "name": first_name,
            "pages": len(image_items) if image_items else len(opened_ids),
        })

    def _tts_status(self):
        from pdfmanager import tts

        return self._send(HTTPStatus.OK, tts.available_backends())

    def _tts_page_text(self, body):
        from pdfmanager import tts

        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" in ctype:
            fields, uploads = _parse_multipart(ctype, body)
            file_id = str(fields.get("id") or "").strip()
            page_num = max(1, int(fields.get("page") or 1))
            password = fields.get("password") or None
        else:
            data = self._json(body)
            uploads = []
            file_id = str(data.get("id") or data.get("file_id") or "").strip()
            page_num = max(1, int(data.get("page") or 1))
            password = data.get("password") or None

        opened_path = self.opened.get(file_id) if (file_id and self.opened is not None) else None
        if not uploads and (opened_path is None or not opened_path.is_file()):
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-tts-") as tmp:
            if opened_path is not None and opened_path.is_file() and not uploads:
                pdf_path = _resolve_opened_pdf(opened_path, tmp)
            else:
                pdf_path = Path(tmp) / "file.pdf"
                pdf_path.write_bytes(uploads[0][2])
            sents = tts.extract_readable_sentences(pdf_path, pages=str(page_num), password=password)
        return self._send(HTTPStatus.OK, {"page": page_num, "sentences": [s["text"] for s in sents]})

    def _tts_speak(self, body):
        from pdfmanager import tts

        data = self._json(body)
        text = str(data.get("text") or "").strip()
        if not text:
            raise UserError("no text to speak")
        voice = str(data.get("voice") or "af_heart").strip()
        speed = float(data.get("speed") or 1.0)
        backend = str(data.get("backend") or "auto").strip()
        with tempfile.TemporaryDirectory(prefix="pdfm-speak-") as tmp:
            out_wav = Path(tmp) / "speech.wav"
            used = tts.synthesize_wav(text[:4000], out_wav, voice=voice, speed=speed, backend=backend)
            raw = out_wav.read_bytes()
        return self._send(HTTPStatus.OK, raw, "audio/wav", {"X-Pdfm-Tts-Backend": used})

    def _library_progress_clear(self, body):
        from pdfmanager import bookshelf

        data = self._json(body)
        if data.get("all"):
            cleared = bookshelf.clear_all_progress()
            return self._send(HTTPStatus.OK, {"ok": True, "removed": cleared > 0, "cleared": cleared})
        target = str(data.get("id") or data.get("path") or "").strip()
        removed = bookshelf.clear_progress(target) if target else False
        return self._send(HTTPStatus.OK, {"ok": True, "removed": removed})

    def _companion_files(self):
        """Return currently opened desktop files so a paired phone can download them over LAN."""
        files = []
        if self.opened is not None:
            with self.opened.lock:
                snapshot = list(self.opened.items.items())
            for fid, p in snapshot:
                try:
                    if p.is_file():
                        files.append({
                            "id": fid,
                            "name": p.name,
                            "size_bytes": int(p.stat().st_size),
                        })
                except OSError:
                    continue
        return self._send(HTTPStatus.OK, {"files": files[-30:]})

    def _companion_library(self):
        """Return both open Desktop tabs and Bookshelf library documents for AirDrop-style pull on Android."""
        from pdfmanager import bookshelf

        items = []
        seen_names = set()
        if self.opened is not None:
            with self.opened.lock:
                snapshot = list(self.opened.items.items())
            for fid, p in snapshot:
                try:
                    if p.is_file():
                        seen_names.add(p.name.lower())
                        items.append({
                            "id": fid,
                            "name": p.name,
                            "size_bytes": int(p.stat().st_size),
                            "ext": p.suffix.lstrip(".").upper(),
                            "folder": "Open Tab",
                            "source": "open",
                        })
                except OSError:
                    continue
        try:
            shelf = bookshelf.scan_library(max_items=120)
            for b in shelf.get("items") or []:
                name = str(b.get("name") or "")
                if not name or name.lower() in seen_names:
                    continue
                seen_names.add(name.lower())
                items.append({
                    "id": str(b.get("id") or ""),
                    "name": name,
                    "size_bytes": int(b.get("size_bytes") or 0),
                    "ext": str(b.get("ext") or ""),
                    "folder": str(b.get("folder") or "Bookshelf"),
                    "source": "library",
                })
        except (OSError, ValueError, RuntimeError):
            items = items
        return self._send(HTTPStatus.OK, {"files": items[:120]})

    def _companion_library_download(self):
        """Stream a Desktop Bookshelf book to a paired Android device over local Wi-Fi."""
        import urllib.parse

        from pdfmanager import bookshelf

        query = urllib.parse.parse_qs(self.path.partition("?")[2])
        book_id = str((query.get("id") or [""])[0]).strip()
        if not book_id:
            raise UserError("missing book id")
        book_path = bookshelf.find_by_id(book_id)
        if book_path is None or not book_path.is_file():
            raise UserError("book not found in Desktop Bookshelf")
        size = book_path.stat().st_size
        ctype = "application/pdf" if book_path.suffix.lower() == ".pdf" else "application/octet-stream"
        self._start(HTTPStatus.OK, ctype, size, _download_headers(book_path.name))
        with book_path.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
        return None

    @staticmethod
    def _blend_desktop_bookshelf_progress(items: dict):
        """Blend newer Desktop Bookshelf reading progress into companion sync map."""
        from pdfmanager import bookshelf

        try:
            for entry in bookshelf.list_recent_progress(limit=40):
                name = str(entry.get("name") or "").strip()
                prog = entry.get("progress") if isinstance(entry.get("progress"), dict) else entry
                if not name or not isinstance(prog, dict):
                    continue
                key = name.lower()
                raw_ts = prog.get("updated_at") if prog.get("updated_at") is not None else prog.get("updated")
                updated_ms = int(float(raw_ts or 0) * 1000)
                prev = items.get(key)
                if prev is None or updated_ms > int(prev.get("updated_at") or 0):
                    items[key] = {
                        "title": name,
                        "page": max(0, int(prog.get("page") or 1) - 1),
                        "total_pages": max(0, int(prog.get("total") or 0)),
                        "favorite": bool(prev.get("favorite", False)) if prev else False,
                        "bookmarks": list(prev.get("bookmarks") or []) if prev else [],
                        "updated_at": updated_ms,
                    }
        except (OSError, ValueError, RuntimeError):
            items = items

    def _companion_sync_get(self):
        """Return synced reading progress, favorites & bookmarks for two-way Desktop <-> Android LAN sync."""
        from pdfmanager import appdata

        sync_file = appdata.data_dir() / "companion_sync.json"
        with _COMPANION_SYNC_LOCK:
            items: dict = {}
            if sync_file.is_file():
                try:
                    data = json.loads(sync_file.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        items = data
                except Exception:
                    items = {}
        self._blend_desktop_bookshelf_progress(items)
        return self._send(HTTPStatus.OK, {"items": list(items.values())})

    def _companion_sync_post(self, body):
        """Merge reading progress, favorites & bookmarks from Android companion with desktop state."""
        from pdfmanager import appdata, bookshelf

        try:
            payload = json.loads(body.decode("utf-8") or "{}")
        except Exception:
            raise UserError("invalid sync JSON payload")
        incoming = payload.get("items") or []
        if not isinstance(incoming, list):
            raise UserError("items must be a list")

        # Index Desktop Bookshelf books by filename so phone progress updates Desktop Continue Reading
        shelf_by_name: dict = {}
        try:
            for b in (bookshelf.scan_library(max_items=300).get("items") or []):
                n = str(b.get("name") or "").lower()
                if n and b.get("path"):
                    shelf_by_name[n] = Path(b["path"])
        except Exception:
            shelf_by_name = {}

        sync_file = appdata.data_dir() / "companion_sync.json"
        with _COMPANION_SYNC_LOCK:
            existing: dict = {}
            if sync_file.is_file():
                try:
                    raw = json.loads(sync_file.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        existing = raw
                except Exception:
                    existing = {}
            # Blend latest Desktop Bookshelf progress BEFORE merging incoming Android updates
            self._blend_desktop_bookshelf_progress(existing)

            for it in incoming[:200]:
                if not isinstance(it, dict):
                    continue
                title = str(it.get("title") or "").strip()
                if not title:
                    continue
                key = title.lower()
                updated_at = int(it.get("updated_at") or 0)
                prev = existing.get(key)
                prev_bm = set(int(x) for x in (prev.get("bookmarks") or []) if isinstance(x, (int, float)) and int(x) >= 0) if prev else set()
                inc_bm = set(int(x) for x in (it.get("bookmarks") or []) if isinstance(x, (int, float)) and int(x) >= 0)
                merged_bm = sorted(prev_bm | inc_bm)[:100]
                if prev is None or updated_at >= int(prev.get("updated_at") or 0):
                    page0 = max(0, int(it.get("page") or 0))
                    total = max(0, int(it.get("total_pages") or 0))
                    existing[key] = {
                        "title": title,
                        "page": page0,
                        "total_pages": total,
                        "favorite": bool(it.get("favorite", False)),
                        "bookmarks": merged_bm,
                        "updated_at": updated_at,
                    }
                    if key in shelf_by_name:
                        try:
                            bookshelf.save_progress(shelf_by_name[key], page=page0 + 1, total=total)
                        except (OSError, ValueError, RuntimeError):
                            shelf_by_name.pop(key, None)
                elif merged_bm != sorted(prev_bm):
                    prev["bookmarks"] = merged_bm

            try:
                appdata.write_private(sync_file, json.dumps(existing, indent=2))
            except OSError:
                logging.getLogger("zpdf").debug("companion_sync write failed for %s", sync_file)
            result_items = list(existing.values())
        return self._send(HTTPStatus.OK, {"ok": True, "items": result_items})

    def _fast_doc_search(self, body):
        """Instant trigram-indexed full-text search across an open PDF document (<5ms on repeat queries)."""
        from pdfmanager import fast_search

        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except Exception:
            raise UserError("invalid search JSON")
        file_id = str(data.get("id") or data.get("file_id") or "").strip()
        query = str(data.get("query") or "").strip()
        case_sensitive = bool(data.get("case_sensitive", False))
        password = data.get("password") or None
        if not file_id or self.opened is None:
            raise UserError("no file specified")
        opened_path = self.opened.get(file_id)
        if opened_path is None or not opened_path.is_file():
            raise UserError("file not found")
        with tempfile.TemporaryDirectory(prefix="pdfm-fsearch-") as tmp:
            pdf_path = _resolve_opened_pdf(opened_path, tmp)
            res = fast_search.search_document(
                pdf_path,
                query,
                password=password,
                case_sensitive=case_sensitive,
                cache_key_path=opened_path,
            )
        return self._send(HTTPStatus.OK, res)

    def _redline_pdf(self, body):
        """Generate a Smart Redline PDF comparing an open/uploaded original PDF against a revised PDF."""
        from pdfmanager import redline

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        file_id = str(fields.get("id") or "").strip()
        password = fields.get("password") or None
        opened_path = self.opened.get(file_id) if (file_id and self.opened is not None) else None

        by_field = {f: (name, raw) for f, name, raw in uploads}
        new_upload = by_field.get("new") or (uploads[-1][1:] if uploads else None)
        old_upload = by_field.get("old")
        if new_upload is None:
            raise UserError("choose a revised PDF to compare against")
        if old_upload is None and (opened_path is None or not opened_path.is_file()):
            raise UserError("original PDF not found")

        with tempfile.TemporaryDirectory(prefix="pdfm-redline-") as tmp:
            tmp_dir = Path(tmp)
            if old_upload is not None:
                old_pdf = tmp_dir / "original.pdf"
                old_pdf.write_bytes(old_upload[1])
                old_stem = Path(old_upload[0] or "original").stem
            else:
                old_pdf = _resolve_opened_pdf(opened_path, tmp)
                old_stem = opened_path.stem
            new_pdf = tmp_dir / "revised.pdf"
            new_pdf.write_bytes(new_upload[1])
            new_stem = Path(new_upload[0] or "revised").stem
            out_pdf = tmp_dir / "redline.pdf"

            report = redline.compute_redline(old_pdf, new_pdf, password=password)
            report["old_name"] = f"{old_stem}.pdf"
            report["new_name"] = f"{new_stem}.pdf"
            redline.export_redline_pdf(report, out_pdf)
            raw = out_pdf.read_bytes()
            s = report["summary"]
            note = (
                f"Redline: {s['total_changes']} change(s) "
                f"({s['modified']} modified, {s['added']} added, {s['removed']} removed, {s['material']} material)"
            )
        fname = _safe_name(f"{old_stem}_vs_{new_stem}_redline") + ".pdf"
        return self._send(
            HTTPStatus.OK,
            raw,
            "application/pdf",
            {
                "X-Pdfm-Filename": urllib.parse.quote(fname),
                "X-Pdfm-Note": urllib.parse.quote(note),
            },
        )

    def _study_export(self, body):
        """Export Anki flashcards (.tsv/.csv) or a Study Guide (.md/.pdf) from an open/uploaded PDF."""
        from pdfmanager import study

        ctype = self.headers.get("Content-Type", "")
        if ctype.startswith("multipart/form-data"):
            fields, uploads = _parse_multipart(ctype, body)
        else:
            fields, uploads = json.loads(body or b"{}"), []
        file_id = str(fields.get("id") or "").strip()
        password = fields.get("password") or None
        pages = str(fields.get("pages") or "").strip() or None
        raw_fmt = str(fields.get("format") or "tsv").strip().lower().lstrip(".")
        fmt_spec = {
            "tsv": ("tsv", "study.tsv", "text/tab-separated-values; charset=utf-8"),
            "csv": ("csv", "study.csv", "text/csv; charset=utf-8"),
            "md": ("md", "study.md", "text/markdown; charset=utf-8"),
            "pdf": ("pdf", "study.pdf", "application/pdf"),
        }
        fmt, out_name, mime = fmt_spec.get(raw_fmt, fmt_spec["tsv"])
        try:
            max_cards = max(5, min(200, int(fields.get("max_cards") or 40)))
        except (TypeError, ValueError):
            max_cards = 40
        use_ai = str(fields.get("use_ai") or "").lower() in ("1", "true", "yes")
        opened_path = self.opened.get(file_id) if (file_id and self.opened is not None) else None
        if not uploads and (opened_path is None or not opened_path.is_file()):
            raise UserError("PDF not found")

        with tempfile.TemporaryDirectory(prefix="pdfm-study-") as tmp:
            tmp_dir = Path(tmp)
            if uploads:
                src = tmp_dir / "source.pdf"
                src.write_bytes(uploads[0][2])
                stem = Path(uploads[0][1] or "document").stem
            else:
                src = _resolve_opened_pdf(opened_path, tmp)
                stem = opened_path.stem
            out = tmp_dir / out_name
            deck = study.export_study(
                src, out,
                fmt=fmt,
                pages=pages,
                password=password,
                max_cards=max_cards,
                use_ai=use_ai,
            )
            raw = out.read_bytes()
        fname = _safe_name(f"{stem}_study") + f".{fmt}"
        note = f"Generated {len(deck['cards'])} study card(s) ({deck['highlights_used']} highlight(s))."
        return self._send(
            HTTPStatus.OK,
            raw,
            mime,
            {
                "X-Pdfm-Filename": urllib.parse.quote(fname),
                "X-Pdfm-Note": urllib.parse.quote(note),
            },
        )

    def _kb_bundle_export(self, body):
        """Export an Obsidian/Notion Knowledge-Base .zip bundle from an open/uploaded PDF."""
        from pdfmanager import markdown_export

        ctype = self.headers.get("Content-Type", "")
        if ctype.startswith("multipart/form-data"):
            fields, uploads = _parse_multipart(ctype, body)
        else:
            fields, uploads = json.loads(body or b"{}"), []
        file_id = str(fields.get("id") or "").strip()
        password = fields.get("password") or None
        pages = str(fields.get("pages") or "").strip() or None
        style = "notion" if str(fields.get("style") or "").strip().lower() == "notion" else "obsidian"
        include_images = str(fields.get("include_images", "true")).lower() not in ("0", "false", "no")
        include_notes = str(fields.get("include_notes", "true")).lower() not in ("0", "false", "no")
        opened_path = self.opened.get(file_id) if (file_id and self.opened is not None) else None
        if not uploads and (opened_path is None or not opened_path.is_file()):
            raise UserError("PDF not found")

        with tempfile.TemporaryDirectory(prefix="pdfm-kb-api-") as tmp:
            tmp_dir = Path(tmp)
            if uploads:
                src = tmp_dir / "source.pdf"
                src.write_bytes(uploads[0][2])
                stem = Path(uploads[0][1] or "document").stem
            else:
                src = _resolve_opened_pdf(opened_path, tmp)
                stem = opened_path.stem
            out_zip = tmp_dir / "bundle.zip"
            st = markdown_export.export_knowledge_bundle(
                src, out_zip,
                password=password,
                pages=pages,
                include_images=include_images,
                include_notes=include_notes,
                style=style,
            )
            raw = out_zip.read_bytes()
        fname = _safe_name(f"{stem}_{style}_bundle") + ".zip"
        note = f"Exported {style} bundle ({st.get('images', 0)} figure(s), {st.get('notes', 0)} note(s))."
        return self._send(
            HTTPStatus.OK,
            raw,
            "application/zip",
            {
                "X-Pdfm-Filename": urllib.parse.quote(fname),
                "X-Pdfm-Note": urllib.parse.quote(note),
            },
        )

    def _turbo_render_page(
        self,
        file_id="",
        page="1",
        dpi="144",
        fmt="webp",
        rotation="0",
        prefetch="1",
        clip="",
    ):
        """Render a single PDF page (or normalized viewport tile) natively in C++ via PDFium."""
        from pdfmanager import turborender

        fid = str(file_id or "").strip()
        opened_path = self.opened.get(fid) if (fid and self.opened is not None) else None
        if opened_path is None or not opened_path.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "opened PDF not found")
        try:
            page_num = max(1, int(page or 1))
        except (TypeError, ValueError):
            page_num = 1
        clip_tuple = None
        if clip:
            try:
                parts = [float(x.strip()) for x in str(clip).split(",")]
                if len(parts) == 4:
                    clip_tuple = (parts[0], parts[1], parts[2], parts[3])
            except (TypeError, ValueError):
                clip_tuple = None
        try:
            max_dpi = 600 if clip_tuple is not None else 300
            dpi_val = max(72, min(max_dpi, int(dpi or 144)))
        except (TypeError, ValueError):
            dpi_val = 144
        try:
            rot_val = int(rotation or 0) % 360
        except (TypeError, ValueError):
            rot_val = 0
        if rot_val not in (0, 90, 180, 270):
            rot_val = 0

        is_book = opened_path.suffix.lower() in _BOOK_OPEN_EXTS
        try:
            if is_book:
                with tempfile.TemporaryDirectory(prefix="pdfm-turbo-") as tmp:
                    src = _resolve_opened_pdf(opened_path, tmp)
                    info = turborender.render_page_info(
                        src, page_num, dpi=dpi_val, fmt=fmt, rotation=rot_val, pool=False, clip=clip_tuple,
                    )
            else:
                info = turborender.render_page_info(
                    opened_path, page_num, dpi=dpi_val, fmt=fmt, rotation=rot_val, clip=clip_tuple,
                )
                if clip_tuple is None and str(prefetch or "1").strip() not in ("0", "false", "no"):
                    turborender.prefetch_neighbors(
                        opened_path,
                        page_num,
                        total_pages=info["total_pages"],
                        dpi=dpi_val,
                        fmt=fmt,
                        rotation=rot_val,
                    )
        except (ValueError, RuntimeError) as exc:
            raise UserError(str(exc)) from None
        except Exception as exc:
            if exc.__class__.__name__ == "PdfiumError":
                raise UserError(f"Could not render PDF page: {exc}") from None
            raise

        headers = {
            "Cache-Control": "private, max-age=120",
            "ETag": info["etag"],
            "X-Pdfm-Page-Count": str(info["total_pages"]),
            "X-Pdfm-Width": str(info["width"]),
            "X-Pdfm-Height": str(info["height"]),
            "X-Pdfm-Render-Ms": str(info["render_ms"]),
            "X-Pdfm-Cache": "HIT" if info["cache_hit"] else "MISS",
        }
        if_none_match = (self.headers.get("If-None-Match") or "").strip()
        if if_none_match and if_none_match == info["etag"]:
            return self._send(HTTPStatus.NOT_MODIFIED, b"", info["mime"], headers)

        return self._send(
            HTTPStatus.OK,
            info["bytes"],
            info["mime"],
            headers,
        )

    def _turbo_render_text(self, file_id="", page="1", q="", rotation="0"):
        """Extract page text or find search match boxes natively in C++ via PDFium."""
        from pdfmanager import turborender

        fid = str(file_id or "").strip()
        opened_path = self.opened.get(fid) if (fid and self.opened is not None) else None
        if opened_path is None or not opened_path.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "opened PDF not found")
        try:
            page_num = max(1, int(page or 1))
        except (TypeError, ValueError):
            page_num = 1
        try:
            rot_val = int(rotation or 0) % 360
        except (TypeError, ValueError):
            rot_val = 0
        if rot_val not in (0, 90, 180, 270):
            rot_val = 0
        query = str(q or "").strip()

        is_book = opened_path.suffix.lower() in _BOOK_OPEN_EXTS
        try:
            if is_book:
                with tempfile.TemporaryDirectory(prefix="pdfm-turbo-") as tmp:
                    src = _resolve_opened_pdf(opened_path, tmp)
                    payload = (
                        turborender.search_page_text(src, page_num, query, rotation=rot_val, pool=False)
                        if query
                        else turborender.extract_page_text(src, page_num, pool=False)
                    )
            else:
                payload = (
                    turborender.search_page_text(opened_path, page_num, query, rotation=rot_val)
                    if query
                    else turborender.extract_page_text(opened_path, page_num)
                )
        except (ValueError, RuntimeError) as exc:
            raise UserError(str(exc)) from None
        except Exception as exc:
            if exc.__class__.__name__ == "PdfiumError":
                raise UserError(f"Could not read PDF text: {exc}") from None
            raise
        return self._send(
            HTTPStatus.OK,
            json.dumps(payload).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _turbo_render_find(self, file_id="", page="1", q="", direction="1"):
        """Find the next/previous page containing ``q`` natively in C++ via PDFium."""
        from pdfmanager import turborender

        fid = str(file_id or "").strip()
        opened_path = self.opened.get(fid) if (fid and self.opened is not None) else None
        if opened_path is None or not opened_path.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "opened PDF not found")
        try:
            page_num = max(1, int(page or 1))
        except (TypeError, ValueError):
            page_num = 1
        try:
            dir_val = -1 if int(direction or 1) < 0 else 1
        except (TypeError, ValueError):
            dir_val = 1
        query = str(q or "").strip()

        is_book = opened_path.suffix.lower() in _BOOK_OPEN_EXTS
        try:
            if is_book:
                with tempfile.TemporaryDirectory(prefix="pdfm-turbo-") as tmp:
                    src = _resolve_opened_pdf(opened_path, tmp)
                    payload = turborender.find_next_page(src, page_num, query, direction=dir_val, pool=False)
            else:
                payload = turborender.find_next_page(opened_path, page_num, query, direction=dir_val)
        except (ValueError, RuntimeError) as exc:
            raise UserError(str(exc)) from None
        except Exception as exc:
            if exc.__class__.__name__ == "PdfiumError":
                raise UserError(f"Could not search PDF: {exc}") from None
            raise
        return self._send(
            HTTPStatus.OK,
            json.dumps(payload).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _text_rescue_ocr(self, body):
        """OCR a single broken-encoding paragraph region at 240 DPI to recover clean Unicode."""
        from pdfmanager import turborender

        data = self._json(body)
        if data is None:
            return
        fid = str(data.get("id") or data.get("file_id") or "").strip()
        opened_path = self.opened.get(fid) if (fid and self.opened is not None) else None
        if opened_path is None or not opened_path.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "opened PDF not found")
        try:
            page_num = max(1, int(data.get("page") or 1))
        except (TypeError, ValueError):
            page_num = 1
        rect = data.get("rect")
        if not (isinstance(rect, list) and len(rect) == 4):
            rect = None
        password = data.get("password") or None

        is_book = opened_path.suffix.lower() in _BOOK_OPEN_EXTS
        if is_book:
            with tempfile.TemporaryDirectory(prefix="pdfm-ocr-rescue-") as tmp:
                src = _resolve_opened_pdf(opened_path, tmp)
                payload = turborender.ocr_region(src, page_num, rect, password=password, pool=False)
        else:
            payload = turborender.ocr_region(opened_path, page_num, rect, password=password)
        return self._send(
            HTTPStatus.OK,
            json.dumps(payload).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def _library_neighbors(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        file_id = str(data.get("id") or "").strip()
        path = self.opened.get(file_id) if (file_id and self.opened is not None) else None
        if path is None or not path.is_file():
            return self._send(HTTPStatus.OK, {"prev": None, "next": None, "index": 0, "total": 0})
        info = bookshelf.sibling_chapters(path)
        want = str(data.get("open") or "").strip().lower()
        opened_neighbor = None
        if want in ("prev", "next") and info.get(want):
            np = Path(info[want])
            if np.is_file():
                nkey = self.opened.add(np)
                opened_neighbor = {"id": nkey, "name": np.name, "path": str(np)}
        return self._send(HTTPStatus.OK, {**info, "opened": opened_neighbor})

    def _text_edit(self, body):
        """Change words on the reader's pages; sends back the changed PDF."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            edits = json.loads(fields.get("edits") or "[]")
        except ValueError:
            raise UserError("the changes are damaged; make them again") from None
        password = fields.get("password") or None
        require_permanent = str(fields.get("require_permanent") or "").lower() in ("1", "true", "yes")
        verify_visual = str(fields.get("verify_visual") or "").lower() in ("1", "true", "yes")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src, out = Path(tmp) / "file.pdf", Path(tmp) / "edited.pdf"
            src.write_bytes(uploads[0][2])
            report = []
            visual_report = []
            textedit.edit_text(
                src, out, edits, password, report=report,
                require_permanent=require_permanent, verify_visual=verify_visual,
                visual_report=visual_report,
            )
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)  # stays protected
            data = out.read_bytes()
        summary = textedit.summarize_report(report)
        headers = {
            "X-Pdfm-Fonts": json.dumps(report, ensure_ascii=True),
            "X-Pdfm-Summary": json.dumps(summary, ensure_ascii=True),
        }
        if visual_report:
            headers["X-Pdfm-Visual"] = json.dumps(visual_report, ensure_ascii=True)
        # Which font each change got, plus permanent-vs-cover summary & visual verification.
        return self._send(HTTPStatus.OK, data, "application/pdf", headers)

    def _text_fonts(self, body):
        """The fonts the reader's text editor offers: the document's own
        first, then installed ones, then the standard PDF fonts."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            choices = textedit.font_choices(src, fields.get("password") or None)
        return self._send(HTTPStatus.OK, choices)

    def _text_runs(self, body):
        """How a paragraph's words look (bold, italic, colour), for the
        reader's paragraph editor (see textedit.paragraph_runs)."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            page, rect, text = int(fields.get("page", "")), json.loads(fields.get("rect") or "null"), fields.get("text", "")
            if not isinstance(rect, list) or len(rect) != 4:
                raise ValueError
        except ValueError:
            raise UserError("a paragraph needs a page and the box around its words") from None
        if len(text) > 20000:
            raise UserError("that paragraph is too long to edit at once")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            runs = textedit.paragraph_runs(src, page, rect, text, fields.get("password") or None)
        return self._send(HTTPStatus.OK, {"runs": runs})

    def _ocr_unsure(self, body):
        """Return unsure OCR words stored in the PDF's private /PieceInfo keys."""
        from pdfmanager import textlayer

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            found = textlayer.read_unsure_words(src, fields.get("password") or None)
        return self._send(HTTPStatus.OK, found)

    def _ocr_fix(self, body):
        """Correct (or accept) OCR words in the invisible text layer; sends back the updated PDF."""
        from pdfmanager import textlayer

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            edits = json.loads(fields.get("edits") or "[]")
        except ValueError:
            raise UserError("the OCR corrections are damaged; try again") from None
        if not isinstance(edits, list):
            raise UserError("the OCR corrections must be a list")
        password = fields.get("password") or None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src, out = Path(tmp) / "file.pdf", Path(tmp) / "fixed.pdf"
            src.write_bytes(uploads[0][2])
            textlayer.correct_words(src, out, edits, password=password)
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)  # stays protected
            data = out.read_bytes()
        return self._send(HTTPStatus.OK, data, "application/pdf",
                          {"X-Pdfm-Changed": str(len(edits))})

    def _ocr_words(self, body):
        """Return all invisible OCR words (high and low confidence) for in-place editing."""
        from pdfmanager import textlayer

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        page_str = (fields.get("page") or "").strip()
        page_num = int(page_str) if page_str.isdigit() else None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            found = textlayer.read_all_ocr_words(src, fields.get("password") or None, page=page_num)
        return self._send(HTTPStatus.OK, found)

    def _ocr_replace(self, body):
        """Batch find-and-replace across invisible OCR words; sends back the updated PDF."""
        from pdfmanager import textlayer

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        find_text = fields.get("find") or ""
        if not find_text:
            raise UserError("enter text to find in the OCR layer")
        replace_text = fields.get("replace") or ""
        case_sensitive = _bool(fields.get("case_sensitive"))
        password = fields.get("password") or None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src, out = Path(tmp) / "file.pdf", Path(tmp) / "replaced.pdf"
            src.write_bytes(uploads[0][2])
            res = textlayer.replace_ocr_text(
                src, out, find_text, replace_text,
                password=password, case_sensitive=case_sensitive,
            )
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)
            data = out.read_bytes()
        return self._send(HTTPStatus.OK, data, "application/pdf",
                          {"X-Pdfm-Changed": str(res["replaced"])})

    def _sessions_list(self):
        """Return saved workspace sessions with fresh OpenFiles IDs for existing files."""
        from pdfmanager import sessions

        out = []
        for s in sessions.list_sessions():
            tabs_out = []
            for tab in s.get("tabs") or []:
                p = Path(tab.get("path") or "")
                exists = p.is_file()
                file_id = self.opened.add(p) if (exists and self.opened is not None) else None
                tabs_out.append({
                    "id": file_id,
                    "name": tab.get("name") or p.name,
                    "page": tab.get("page", 1),
                    "scale": tab.get("scale", "auto"),
                    "rotation": tab.get("rotation", 0),
                    "missing": not exists,
                })
            out.append({
                "id": s.get("id"),
                "name": s.get("name"),
                "saved_at": s.get("saved_at"),
                "active_index": s.get("active_index", 0),
                "tabs": tabs_out,
                "split": s.get("split") or {"open": False},
            })
        return self._send(HTTPStatus.OK, {"sessions": out})

    def _sessions_save(self, body):
        """Save a named workspace session. Only accepts fileIds registered in self.opened."""
        from pdfmanager import sessions

        data = self._json(body)
        name = str(data.get("name") or "").strip()
        raw_tabs = data.get("tabs") or []
        if not isinstance(raw_tabs, list):
            raise UserError("tabs must be a list")
        resolved = []
        for t in raw_tabs:
            if not isinstance(t, dict):
                continue
            fid = str(t.get("fileId") or "").strip()
            known = self.opened.get(fid) if (fid and self.opened is not None) else None
            if known is None or not known.is_file():
                continue
            resolved.append({
                "path": str(known),
                "name": str(t.get("name") or known.name),
                "page": int(t.get("page") or 1),
                "scale": t.get("scale", "auto"),
                "rotation": int(t.get("rotation") or 0),
            })
        if not resolved:
            raise UserError("open at least one saved PDF from disk before saving a workspace session")
        try:
            saved = sessions.save_session(
                name=name,
                tabs=resolved,
                active_index=int(data.get("active_index") or 0),
                split=data.get("split") if isinstance(data.get("split"), dict) else None,
            )
        except ValueError as exc:
            raise UserError(str(exc)) from None
        return self._send(HTTPStatus.OK, {"session": saved})

    def _sessions_delete(self, body):
        """Delete a saved workspace session by ID."""
        from pdfmanager import sessions

        data = self._json(body)
        deleted = sessions.delete_session(str(data.get("id") or ""))
        return self._send(HTTPStatus.OK, {"deleted": deleted})

    def _ai_ask(self, body):
        """Ask a question about the uploaded PDF using the configured local LLM."""
        from pdfmanager import assistant

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        question = (fields.get("question") or "").strip()
        if not question:
            raise UserError("enter a question to ask about this PDF")
        max_pages = max(1, min(16, int(fields.get("max_pages") or 6)))
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            res = assistant.ask_pdf(
                src, question,
                password=fields.get("password") or None,
                max_pages=max_pages,
            )
        return self._send(HTTPStatus.OK, res)

    def _ai_summarize(self, body):
        """Summarize the uploaded PDF (or a page range) using the configured local LLM."""
        from pdfmanager import assistant

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            res = assistant.summarize_pdf(
                src,
                password=fields.get("password") or None,
                pages_spec=(fields.get("pages") or "").strip() or None,
                style=(fields.get("style") or "bullets").strip(),
            )
        return self._send(HTTPStatus.OK, res)

    def _ai_extract(self, body):
        """Extract structured key-value pairs or tables to JSON/CSV using the local LLM."""
        from pdfmanager import assistant

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            res = assistant.extract_structured(
                src,
                schema=(fields.get("schema") or "key_values").strip(),
                fields=(fields.get("fields") or "").strip() or None,
                fmt=(fields.get("format") or "json").strip(),
                pages_spec=(fields.get("pages") or "").strip() or None,
                password=fields.get("password") or None,
            )
        return self._send(HTTPStatus.OK, res)

    def _ai_vlm_ocr(self, body):
        """Run Vision-LLM OCR or direct visual page translation on a single PDF/CBZ/CBR/EPUB page."""
        from pdfmanager import vlm

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        file_id = (fields.get("id") or "").strip()
        opened_path = self.opened.get(file_id) if (file_id and self.opened is not None) else None
        if not uploads and (opened_path is None or not opened_path.is_file()):
            raise UserError("no file")
        page_num = int(fields.get("page") or 1)
        translate_to = (fields.get("translate_to") or "").strip()
        prompt = (fields.get("prompt") or "").strip() or None
        model = (fields.get("model") or "").strip() or None
        password = fields.get("password") or None

        with tempfile.TemporaryDirectory(prefix="pdfm-vlm-") as tmp:
            if opened_path is not None and opened_path.is_file() and not uploads:
                pdf_path = _resolve_opened_pdf(opened_path, tmp)
            else:
                pdf_path = Path(tmp) / "file.pdf"
                pdf_path.write_bytes(uploads[0][2])
            res = vlm.vlm_ocr_pdf_page(
                pdf_path, page_num, password=password,
                translate_to=translate_to, prompt=prompt, model=model,
            )
        return self._send(HTTPStatus.OK, res)

    def _images_list(self, body):
        """The pictures on the reader's pages (see pageimages.py)."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            found = pageimages.list_images(src, fields.get("password") or None)
        return self._send(HTTPStatus.OK, {"pages": found})

    def _images_edit(self, body):
        """Move, resize, replace or delete pictures; sends back the changed PDF.
        The first upload is the document, "picture" uploads are new pictures
        (by their field position: picture0, picture1, ...)."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            changes = json.loads(fields.get("changes") or "[]")
        except ValueError:
            raise UserError("the changes are damaged; make them again") from None
        if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
            raise UserError("the changes are damaged; make them again")
        pictures = {name: bytes(data) for name, _, data in uploads[1:] if name}
        password = fields.get("password") or None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src, out = Path(tmp) / "file.pdf", Path(tmp) / "edited.pdf"
            src.write_bytes(uploads[0][2])
            pageimages.edit_images(src, out, changes, password, pictures)
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)  # stays protected
            data = out.read_bytes()
        return self._send(HTTPStatus.OK, data, "application/pdf")

    def _markup(self, body):
        """Add notes, underlines, strikeouts and shapes, or change, answer or
        remove comments (see markup.py); sends back the changed PDF."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            changes = json.loads(fields.get("changes") or "[]")
        except ValueError:
            raise UserError("the changes are damaged; make them again") from None
        if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
            raise UserError("the changes are damaged; make them again")
        password = fields.get("password") or None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src, out = Path(tmp) / "file.pdf", Path(tmp) / "marked.pdf"
            src.write_bytes(uploads[0][2])
            added = markup.apply(src, out, changes, password, fields.get("author"))
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)  # stays protected
            data = out.read_bytes()
            # How its changeable markups are now, for the reader (which then doesn't send the
            # whole file again to ask); left out when it's too much for a header.
            headers = {"X-Pdfm-Added": json.dumps(added)}
            try:
                now = json.dumps(markup.describe_all(out, password), ensure_ascii=True, separators=(",", ":"))
                if len(now) <= gui_hook("MARKUPS_IN_HEADER", MARKUPS_IN_HEADER):
                    headers["X-Pdfm-Markups"] = now
            except Exception as _exc:  # noqa: BLE001 - the reader asks for them the usual way
                logging.getLogger("zpdf").debug("reader_routes.ReaderRoutesMixin._markup: %s", _exc)
        return self._send(HTTPStatus.OK, data, "application/pdf", headers)

    def _quantities(self, body):
        """The reader's Measurements panel: one schedule of what's measured in
        the open document (as it is now, unsaved changes included) and what's
        still only in the reader's list; sends back a workbook or a CSV file."""
        from pdfmanager import quantities

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            extra = json.loads(fields.get("measures") or "[]")
        except ValueError:
            raise UserError("the measurements are damaged; try again") from None
        as_csv = fields.get("format") == "csv"
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            found = quantities.schedule(src, fields.get("password") or None, extra)
            if not found["items"]:
                raise UserError("there's nothing measured yet: measure with the Scale bar, or place a dimension")
            out = Path(tmp) / ("q.csv" if as_csv else "q.xlsx")
            (quantities.write_csv(found, out) if as_csv
             else quantities.write_xlsx(found, out, str(fields.get("name") or "")[:120]))
            data = out.read_bytes()
        kind = "text/csv; charset=utf-8" if as_csv else \
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return self._send(HTTPStatus.OK, data, kind, {"X-Pdfm-Said": json.dumps(quantities.said(found))})

    def _markup_describe(self, body):
        """The markups of the open document that can be changed after placing
        (markup.describe_all), for the reader to select, move and reshape."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "file.pdf"
            src.write_bytes(uploads[0][2])
            found = markup.describe_all(src, fields.get("password") or None)
        return self._send(HTTPStatus.OK, {"pages": {str(n): shapes for n, shapes in found.items()}})

    def _arrange(self, body):
        """Reorder, turn, delete, copy or insert the reader's pages; sends back
        the new PDF. The first upload is the document, the others are PDFs
        whose pages go in."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            plan = json.loads(fields.get("plan") or "[]")
        except ValueError:
            raise UserError("the page order is damaged; try again") from None
        password = fields.get("password") or None
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            paths = []
            for n, (_, _, data) in enumerate(uploads):
                path = Path(tmp) / f"{n}.pdf"
                path.write_bytes(data)
                paths.append(path)
            out = Path(tmp) / "arranged.pdf"
            core.arrange(paths[0], out, plan, inserts=paths[1:], password=password)
            if password and core.open_pdf(paths[0], password).is_encrypted:
                core.encrypt(out, out, password)  # stays protected
            data = out.read_bytes()
        return self._send(HTTPStatus.OK, data, "application/pdf")

    def _crop(self, body):
        """Apply an interactive visual crop rectangle to selected pages and return the PDF."""
        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        if not uploads:
            raise UserError("no file")
        try:
            rect = json.loads(fields.get("rect") or "[]")
            if not isinstance(rect, list) or len(rect) != 4:
                raise ValueError("rect must have 4 coordinates")
        except ValueError as exc:
            raise UserError(f"invalid crop rectangle: {exc}") from None
        password = fields.get("password") or None
        scope = fields.get("scope") or "page"
        page_num = int(fields.get("page") or 1)
        pages_spec = fields.get("pages") or None
        trim_permanently = _bool(fields.get("trim_permanently"))
        with tempfile.TemporaryDirectory(prefix="pdfm-") as tmp:
            src = Path(tmp) / "in.pdf"
            out = Path(tmp) / "cropped.pdf"
            src.write_bytes(uploads[0][2])
            crop.crop_pages(
                src,
                out,
                rect,
                scope=scope,
                page_num=page_num,
                pages_spec=pages_spec,
                password=password,
                trim_permanently=trim_permanently,
            )
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)
            data = out.read_bytes()
        return self._send(HTTPStatus.OK, data, "application/pdf")

    def _reader_compare(self, body):
        """Compute a structured JSON diff summary for the Reader's interactive split-view diff mode."""
        from pdfmanager import compare

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        by_field = {}
        for field_name, filename, data in uploads:
            by_field[field_name] = (filename, data)

        old_id = (fields.get("old_id") or "").strip()
        new_id = (fields.get("new_id") or "").strip()
        old_opened = self.opened.get(old_id) if (old_id and self.opened is not None) else None
        new_opened = self.opened.get(new_id) if (new_id and self.opened is not None) else None

        mode = (fields.get("mode") or "both").strip().lower()
        if mode not in compare.MODES:
            raise UserError(f"unknown compare mode: {mode!r}")
        try:
            dpi = max(36, min(150, int(fields.get("dpi") or compare.DPI)))
        except ValueError:
            dpi = compare.DPI
        old_pw = fields.get("old_password") or None
        new_pw = fields.get("new_password") or None

        with tempfile.TemporaryDirectory(prefix="pdfm-cmp-") as tmp:
            tmp_dir = Path(tmp)
            if "file_old" in by_field:
                old_path = tmp_dir / "old.pdf"
                old_path.write_bytes(by_field["file_old"][1])
            elif old_opened is not None and old_opened.is_file():
                old_path = old_opened
            else:
                raise UserError("missing first PDF to compare")

            if "file_new" in by_field:
                new_path = tmp_dir / "new.pdf"
                new_path.write_bytes(by_field["file_new"][1])
            elif new_opened is not None and new_opened.is_file():
                new_path = new_opened
            else:
                raise UserError("missing second PDF to compare")

            summary = compare.compare_summary(
                old_path,
                new_path,
                old_password=old_pw,
                new_password=new_pw,
                all_pages=True,
                dpi=dpi,
                mode=mode,
            )
        return self._send(HTTPStatus.OK, summary)

    def _attachments_update(self, body):
        """Add or remove embedded attachments on the open PDF and return updated PDF bytes."""
        from pdfmanager import filetools

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        pdf_upload = None
        attach_uploads = []
        for field_name, filename, data in uploads:
            if field_name == "file" and pdf_upload is None:
                pdf_upload = (filename, data)
            elif field_name in ("attach", "attachment", "attachments"):
                attach_uploads.append((filename, data))
        if pdf_upload is None:
            raise UserError("no file")
        try:
            remove = json.loads(fields.get("remove") or "[]")
            if not isinstance(remove, list):
                remove = []
        except ValueError:
            raise UserError("invalid remove list") from None
        remove_all = _bool(fields.get("remove_all"))
        description = str(fields.get("description") or "").strip()
        password = fields.get("password") or None

        with tempfile.TemporaryDirectory(prefix="pdfm-att-") as tmp:
            tmp_dir = Path(tmp)
            src = tmp_dir / "in.pdf"
            out = tmp_dir / "out.pdf"
            src.write_bytes(pdf_upload[1])
            att_dir = tmp_dir / "files"
            att_dir.mkdir()
            add_paths = []
            for idx, (fname, data) in enumerate(attach_uploads):
                safe = _safe_name(fname) or f"attachment_{idx + 1}.bin"
                target = att_dir / safe
                if target.exists():
                    target = att_dir / f"{target.stem}_{idx + 1}{target.suffix}"
                target.write_bytes(data)
                add_paths.append(target)
            filetools.attach(
                src,
                out,
                files=add_paths,
                remove=[str(x) for x in remove],
                remove_all=remove_all,
                password=password,
                description=description,
            )
            if password and core.open_pdf(src, password).is_encrypted:
                core.encrypt(out, out, password)
            result_bytes = out.read_bytes()
        return self._send(HTTPStatus.OK, result_bytes, "application/pdf")
