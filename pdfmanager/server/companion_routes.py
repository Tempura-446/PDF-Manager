# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Mobile companion LAN sync, AirDrop-style library sharing, and wireless drop routes."""

import json
import logging
import threading
import urllib.parse
from http import HTTPStatus
from pathlib import Path

from pdfmanager import universal as _universal
from pdfmanager.server.common import UserError, _download_headers, _parse_multipart

_COMPANION_SYNC_LOCK = threading.Lock()
MAX_SYNC_ITEMS = 500
MAX_DROP_FILES = 100


def _safe_int(val, default=0):
    try:
        return int(float(val if val is not None and val != "" else default))
    except (TypeError, ValueError, OverflowError):
        return default


def _write_bytes_atomic(target: Path, data: bytes):
    import os
    import tempfile

    if target.is_symlink():
        raise UserError("invalid target path")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".part", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


class CompanionRoutesMixin:
    """Mobile companion drop, LAN library download, and bidirectional sync endpoints."""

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
        if len(uploads) > MAX_DROP_FILES:
            raise UserError(f"too many files in one companion transfer (max {MAX_DROP_FILES})")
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
                _write_bytes_atomic(target, raw)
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
            if pdf_target.is_symlink():
                raise UserError("invalid scan path")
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
            payload = json.loads((body or b"{}").decode("utf-8"))
        except Exception:
            raise UserError("invalid sync JSON payload")
        if not isinstance(payload, dict):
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
                title = str(it.get("title") or "").strip()[:260]
                if not title:
                    continue
                key = title.lower()
                updated_at = max(0, _safe_int(it.get("updated_at"), 0))
                prev = existing.get(key)
                prev_bm = set(
                    _safe_int(x, -1) for x in (prev.get("bookmarks") or [])
                    if isinstance(x, (int, float)) and _safe_int(x, -1) >= 0
                ) if prev else set()
                inc_bm = set(
                    _safe_int(x, -1) for x in (it.get("bookmarks") or [])
                    if isinstance(x, (int, float)) and _safe_int(x, -1) >= 0
                )
                merged_bm = sorted(prev_bm | inc_bm)[:100]
                if prev is None or updated_at >= _safe_int(prev.get("updated_at"), 0):
                    page0 = max(0, _safe_int(it.get("page"), 0))
                    total = max(0, _safe_int(it.get("total_pages"), 0))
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

            if len(existing) > MAX_SYNC_ITEMS:
                keep = sorted(
                    existing.items(),
                    key=lambda kv: _safe_int(kv[1].get("updated_at"), 0) if isinstance(kv[1], dict) else 0,
                    reverse=True,
                )[:MAX_SYNC_ITEMS]
                existing = dict(keep)

            try:
                appdata.write_private(sync_file, json.dumps(existing, indent=2))
            except OSError:
                logging.getLogger("zpdf").debug("companion_sync write failed for %s", sync_file)
            result_items = list(existing.values())
        return self._send(HTTPStatus.OK, {"ok": True, "items": result_items})
