# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Bookshelf library, full-text index/RAG, neighbor navigation, and fast-search routes."""

import json
import tempfile
from http import HTTPStatus
from pathlib import Path

from pdfmanager.server.common import UserError
from pdfmanager.server.turbo_routes import _resolve_opened_pdf


class LibraryRoutesMixin:
    """Bookshelf, FTS5 search, RAG ask, progress, neighbor, and fast-search endpoints."""

    def _library_list(self, query="", tag="", favorite_only=False, fmt="", status="", sort="natural"):
        from pdfmanager import bookshelf

        return self._send(
            HTTPStatus.OK,
            bookshelf.scan_library(
                query=query,
                tag=tag,
                favorite_only=favorite_only,
                fmt=fmt,
                status=status,
                sort=sort,
            ),
        )

    def _library_book_details(self, book_id):
        from pdfmanager import bookshelf

        details = bookshelf.get_book_details(str(book_id or "").strip())
        if details is None:
            return self._error(HTTPStatus.NOT_FOUND, "book not found")
        return self._send(HTTPStatus.OK, details)

    def _library_status(self, body):
        from pdfmanager import bookshelf

        data = json.loads(body or b"{}")
        book_id = str(data.get("id") or "").strip()
        if not book_id:
            raise UserError("no book id")
        res = bookshelf.set_status(book_id, data.get("status") or "unread")
        if res is None:
            raise UserError("book not found")
        return self._send(HTTPStatus.OK, {"ok": True, "progress": res})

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
        from pdfmanager import bookshelf, ebooks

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
            "is_ebook": ebooks.is_ebook(p),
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
            chapter=data.get("chapter"),
            ebook_pos=data.get("ebook_pos"),
            status=data.get("status"),
            reading_seconds=float(data.get("reading_seconds") or 0),
        )
        return self._send(HTTPStatus.OK, {"ok": True, "progress": entry})

    def _library_progress_clear(self, body):
        from pdfmanager import bookshelf

        data = self._json(body)
        if data.get("all"):
            cleared = bookshelf.clear_all_progress()
            return self._send(HTTPStatus.OK, {"ok": True, "removed": cleared > 0, "cleared": cleared})
        target = str(data.get("id") or data.get("path") or "").strip()
        removed = bookshelf.clear_progress(target) if target else False
        return self._send(HTTPStatus.OK, {"ok": True, "removed": removed})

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
