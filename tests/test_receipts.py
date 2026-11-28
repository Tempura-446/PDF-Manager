# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for v0.99.0 Batch Receipt & Invoice Extractor -> Excel / CSV."""
from __future__ import annotations

from pathlib import Path

import openpyxl
from reportlab.pdfgen import canvas

from pdfmanager import cli, receipts
from pdfmanager.server.operations import catalog, runner

STATIC = Path(__file__).resolve().parents[1] / "pdfmanager" / "static"


def _make_invoice_pdf(path: Path, lines: list[str]) -> Path:
    c = canvas.Canvas(str(path))
    y = 750
    for ln in lines:
        c.drawString(72, y, ln)
        y -= 20
    c.showPage()
    c.save()
    return path


def test_receipt_extraction_and_excel_csv_export(tmp_path):
    p1 = _make_invoice_pdf(
        tmp_path / "acme.pdf",
        [
            "INVOICE",
            "Acme Cloud Hosting LLC",
            "Date: November 14, 2026",
            "Invoice #: INV-2026-0042",
            "Subtotal: $1,200.00",
            "Sales Tax: $96.00",
            "Total Due: $1,296.00",
        ],
    )
    p2 = _make_invoice_pdf(
        tmp_path / "coffee.pdf",
        [
            "Blue Bottle Coffee",
            "2026-11-20",
            "Receipt #: RC-8812",
            "Subtotal: $18.50",
            "Tax: $1.48",
            "Grand Total: $19.98",
        ],
    )

    batch = receipts.extract_batch([p1, p2])
    assert batch["count"] == 2
    r1, r2 = batch["rows"]
    assert "Acme Cloud Hosting" in r1["vendor"]
    assert r1["date"] == "2026-11-14"
    assert r1["invoice_number"] == "INV-2026-0042"
    assert r1["subtotal"] == 1200.0
    assert r1["tax"] == 96.0
    assert r1["total"] == 1296.0
    assert r1["confidence"] == "high"

    assert "Blue Bottle" in r2["vendor"]
    assert r2["date"] == "2026-11-20"
    assert r2["total"] == 19.98
    assert batch["totals_by_currency"]["USD"] == 1315.98

    # Excel export with SUM row
    xlsx_p = receipts.export_xlsx(batch, tmp_path / "expenses.xlsx")
    wb = openpyxl.load_workbook(xlsx_p)
    ws = wb.active
    assert ws["A1"].value == "File"
    assert ws["H2"].value == 1296.0
    assert ws["H3"].value == 19.98
    assert ws["A4"].value == "TOTAL"
    assert ws["H4"].value == "=SUM(H2:H3)"

    # CSV export + CLI
    csv_p = tmp_path / "expenses.csv"
    rc = cli.main(["receipts", str(p1), str(p2), "-o", str(csv_p), "--format", "csv"])
    assert rc == 0
    txt = csv_p.read_text(encoding="utf-8")
    assert "INV-2026-0042" in txt
    assert "1296.00" in txt


def test_receipts_runner_and_catalog_wiring(tmp_path):
    p1 = _make_invoice_pdf(
        tmp_path / "vendor.pdf",
        ["Studio Supplies Inc.", "Date: 2026-11-25", "Total: $45.00"],
    )
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    notes: list[str] = []
    fname, raw, _mime = runner.run_operation("receipts", [p1], {"format": "xlsx"}, work=work_dir, notes=notes)
    assert fname == "receipts_ledger.xlsx"
    assert raw[:2] == b"PK"
    assert any("Extracted 1 receipt" in n for n in notes)

    op_ids = {op["id"] for op in catalog.OPERATIONS}
    assert "receipts" in op_ids
    app_core = (STATIC / "app-core.js").read_text(encoding="utf-8")
    assert "receipts:" in app_core
