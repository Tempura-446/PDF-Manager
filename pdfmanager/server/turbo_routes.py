# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Turbo Native Render (PDFium C++) and Read Aloud / TTS HTTP route mixin."""

import json
import tempfile
from http import HTTPStatus
from pathlib import Path

from pdfmanager import universal as _universal
from pdfmanager.server.common import UserError, _parse_multipart

_BOOK_OPEN_EXTS = _universal.CONVERTIBLE_EXTS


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


class TurboRoutesMixin:
    """Turbo C++ PDFium rendering/text/search and TTS read-aloud endpoints."""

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
