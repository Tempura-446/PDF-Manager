# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Localhost-only native vector / C++ PDFium desktop printing HTTP routes."""

from __future__ import annotations

import json
import tempfile
from http import HTTPStatus
from pathlib import Path
from typing import Any

from pdfmanager import printing
from pdfmanager.server.common import UserError, _bool, _parse_multipart
from pdfmanager.server.turbo_routes import _resolve_opened_pdf


class PrintRoutesMixin:
    """HTTP handlers for native OS printer discovery and vector/PDFium printing."""

    def _get_print_printers(self: Any) -> None:
        return self._send(HTTPStatus.OK, printing.native_print_capabilities())

    def _post_print_native(self: Any, body: bytes) -> None:
        from pdfmanager import engines, pageranges

        fields, uploads = _parse_multipart(self.headers.get("Content-Type", ""), body)
        password: str | None = fields.get("password") or None
        printer: str | None = (fields.get("printer") or "").strip() or None
        file_id = (fields.get("file_id") or "").strip()

        raw_copies = (fields.get("copies") or "1").strip()
        try:
            copies = max(1, min(99, int(raw_copies)))
        except ValueError:
            raise UserError("copies must be a whole number") from None

        duplex = (fields.get("duplex") or "none").strip().lower()
        if duplex not in printing.VALID_DUPLEX:
            raise UserError("invalid duplex option")

        color = (fields.get("color") or "color").strip().lower()
        if color not in printing.VALID_COLOR:
            raise UserError("invalid color option")

        fit_mode = (fields.get("fit_mode") or "fit").strip().lower()
        if fit_mode not in printing.VALID_FIT_MODES:
            raise UserError("invalid fit_mode option")

        margins = (fields.get("margins") or "safe").strip().lower()
        if margins not in printing.VALID_MARGINS:
            raise UserError("invalid margins option")

        orientation = (fields.get("orientation") or "auto").strip().lower()
        if orientation not in printing.VALID_ORIENTATIONS:
            raise UserError("invalid orientation option")

        raw_rot = (fields.get("view_rotation") or "0").strip()
        try:
            view_rotation = int(raw_rot)
        except ValueError:
            raise UserError("invalid view_rotation") from None

        include_annotations = _bool(fields["annotations"]) if "annotations" in fields else True
        title: str | None = fields.get("title") or None

        hidden_layers: list[str] | None = None
        raw_layers = (fields.get("hidden_layers") or "").strip()
        if raw_layers:
            try:
                parsed_layers = json.loads(raw_layers)
            except ValueError:
                raise UserError("hidden_layers must be a JSON list") from None
            if not isinstance(parsed_layers, list) or not all(isinstance(x, str) for x in parsed_layers):
                raise UserError("hidden_layers must be a list of strings")
            hidden_layers = parsed_layers

        with tempfile.TemporaryDirectory(prefix="zpdf-print-") as tmp:
            tmp_dir = Path(tmp)
            if file_id:
                opened_path = self.opened.get(file_id) if self.opened is not None else None
                if opened_path is None or not opened_path.is_file():
                    raise UserError("file is no longer open")
                src_pdf = _resolve_opened_pdf(opened_path, tmp_dir)
            elif uploads:
                src_pdf = tmp_dir / "source.pdf"
                src_pdf.write_bytes(uploads[0][2])
            else:
                raise UserError("no file")

            selected_pages: list[int] | None = None
            raw_pages = (fields.get("pages") or "").strip()
            if raw_pages:
                parsed_json: Any = None
                is_json_list = False
                try:
                    parsed_json = json.loads(raw_pages)
                    is_json_list = isinstance(parsed_json, list)
                except ValueError:
                    is_json_list = False
                if is_json_list:
                    if not parsed_json or not all(isinstance(x, int) and not isinstance(x, bool) for x in parsed_json):
                        raise UserError("pages must be a non-empty list of page numbers")
                    selected_pages = list(parsed_json)
                else:
                    with engines.open_qpdf(src_pdf, password=password) as qpdf:
                        total_pages = len(qpdf.pages)
                    selected_pages = [idx + 1 for idx in pageranges.parse_page_ranges(raw_pages, total_pages)]

            prepared_pdf = tmp_dir / "prepared.pdf"
            meta = printing.prepare_print_pdf(
                src_pdf,
                prepared_pdf,
                pages=selected_pages,
                view_rotation=view_rotation,
                include_annotations=include_annotations,
                hidden_layers=hidden_layers,
                password=password,
            )
            result = printing.print_pdf_native(
                prepared_pdf,
                printer_name=printer,
                copies=copies,
                duplex=duplex,
                color=color,
                fit_mode=fit_mode,
                margins=margins,
                orientation=orientation,
                include_annotations=include_annotations,
                title=title,
                page_count=int(meta["page_count"]),
            )
        return self._send(HTTPStatus.OK, result)
