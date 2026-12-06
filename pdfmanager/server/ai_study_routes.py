# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""AI assistant, VLM OCR, manga batch translation, Smart Redline, study pack,
and knowledge-bundle export HTTP routes."""

import json
import tempfile
import urllib.parse
from http import HTTPStatus
from pathlib import Path

from pdfmanager.server.common import UserError, _bool, _parse_multipart, _safe_name, lazy_module
from pdfmanager.server.turbo_routes import _BOOK_OPEN_EXTS, _resolve_opened_pdf

core = lazy_module("pdfmanager.core")


class AiStudyRoutesMixin:
    """Local LLM assistant, VLM OCR, manga batch translation, redline, study, and KB bundle routes."""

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
