# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Batch Receipt & Invoice Extractor -> Excel (.xlsx) / CSV.

100% offline. Extracts structured accounting fields (Vendor, Date, Invoice #,
Currency, Subtotal, Tax, Total) from one or more PDF receipts/invoices using
deterministic layout/regex heuristics with optional local-LLM refinement.
"""
from __future__ import annotations

import csv
import datetime as _dt
import json
import logging
import re
from pathlib import Path

from pdfmanager import core

_LOG = logging.getLogger("zpdf")

_SKIP_VENDOR_RE = re.compile(
    r"^(?:tax\s+invoice|invoice|receipt|statement|order\s+summary|bill\s+to|ship\s+to|"
    r"page\s+\d+|date\b|invoice\s*#|receipt\s*#|tel\b|phone\b|www\.|https?://|\d[\d\s\-/.,]+)$",
    re.IGNORECASE,
)

_INV_NUM_RE = re.compile(
    r"(?:invoice|inv\.?|receipt|order|bill|ref(?:erence)?)[ \t]*(?:#|no\.?|number|id)?[ \t]*[:#][ \t]*"
    r"((?=[A-Z0-9\-/]*\d)[A-Z0-9][A-Z0-9\-/]{2,28})",
    re.IGNORECASE,
)

_ISO_DATE_RE = re.compile(r"\b(20\d{2}|19\d{2})[-/.](0?[1-9]|1[0-2])[-/.](0?[1-9]|[12]\d|3[01])\b")
_US_DATE_RE = re.compile(r"\b(0?[1-9]|1[0-2])[-/](0?[1-9]|[12]\d|3[01])[-/](20\d{2}|19\d{2})\b")
_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_NAMED_DATE_MDY_RE = re.compile(
    r"\b(" + "|".join(_MONTH_MAP) + r")\.?\s+(0?[1-9]|[12]\d|3[01]),?\s+(20\d{2}|19\d{2})\b",
    re.IGNORECASE,
)
_NAMED_DATE_DMY_RE = re.compile(
    r"\b(0?[1-9]|[12]\d|3[01])\s+(" + "|".join(_MONTH_MAP) + r")\.?,?\s+(20\d{2}|19\d{2})\b",
    re.IGNORECASE,
)

_MONEY_VAL_RE = re.compile(r"(?:USD|EUR|GBP|CAD|AUD|JPY|[$€£¥])?\s*(\d{1,3}(?:,\d{3})*(?:\.\d{2})|\d+\.\d{2})\b")
_SUBTOTAL_RE = re.compile(r"(?:sub\s*-?\s*total|net\s+amount)[^\n\r]{0,30}?" + _MONEY_VAL_RE.pattern, re.IGNORECASE)
_TAX_RE = re.compile(r"(?:sales\s+tax|tax|vat|gst|hst)[^\n\r]{0,30}?" + _MONEY_VAL_RE.pattern, re.IGNORECASE)
_TOTAL_RE = re.compile(
    r"(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|total\s+amount|total)[^\n\r]{0,30}?"
    + _MONEY_VAL_RE.pattern,
    re.IGNORECASE,
)


def _parse_money(raw: str | None) -> float | None:
    if not raw:
        return None
    try:
        return round(float(str(raw).replace(",", "").strip()), 2)
    except ValueError:
        return None


def _detect_currency(text: str) -> str:
    if "EUR" in text or "€" in text:
        return "EUR"
    if "GBP" in text or "£" in text:
        return "GBP"
    if "JPY" in text or "¥" in text:
        return "JPY"
    if "CAD" in text or "C$" in text:
        return "CAD"
    if "AUD" in text or "A$" in text:
        return "AUD"
    return "USD"


def _extract_date(text: str) -> str:
    m = _ISO_DATE_RE.search(text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return _dt.date(y, mo, d).isoformat()
        except ValueError:
            pass
    m = _NAMED_DATE_MDY_RE.search(text)
    if m:
        mo, d, y = _MONTH_MAP[m.group(1).lower()], int(m.group(2)), int(m.group(3))
        try:
            return _dt.date(y, mo, d).isoformat()
        except ValueError:
            pass
    m = _NAMED_DATE_DMY_RE.search(text)
    if m:
        d, mo, y = int(m.group(1)), _MONTH_MAP[m.group(2).lower()], int(m.group(3))
        try:
            return _dt.date(y, mo, d).isoformat()
        except ValueError:
            pass
    m = _US_DATE_RE.search(text)
    if m:
        mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return _dt.date(y, mo, d).isoformat()
        except ValueError:
            pass
    return ""


def _extract_vendor(text: str, fallback_stem: str) -> str:
    for raw_line in text.splitlines()[:12]:
        ln = " ".join(raw_line.split()).strip(" -:|")
        if len(ln) < 3 or len(ln) > 72:
            continue
        if _SKIP_VENDOR_RE.match(ln):
            continue
        if not any(ch.isalpha() for ch in ln):
            continue
        return ln
    return fallback_stem.replace("_", " ").replace("-", " ").strip()


def _refine_with_ai(text: str, row: dict, model: str | None) -> dict:
    """Optionally fill missing receipt fields using the configured local LLM."""
    from pdfmanager import assistant

    prompt = (
        "Extract invoice/receipt fields as a single JSON object with keys: "
        'vendor, date (YYYY-MM-DD), invoice_number, currency, subtotal, tax, total. '
        "Return ONLY valid JSON.\n\n"
        f"{text[:4500]}"
    )
    reply, _ = assistant._chat(
        [
            {"role": "system", "content": "You extract structured accounting fields from receipts as strict JSON."},
            {"role": "user", "content": prompt},
        ],
        model=model,
    )
    m = re.search(r"\{.*\}", str(reply or ""), re.DOTALL)
    if not m:
        return row
    parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        return row
    out = dict(row)
    for key in ("vendor", "date", "invoice_number", "currency"):
        if not out.get(key) and parsed.get(key):
            out[key] = str(parsed[key]).strip()[:80]
    for key in ("subtotal", "tax", "total"):
        if out.get(key) is None and parsed.get(key) is not None:
            val = _parse_money(str(parsed[key]))
            if val is not None:
                out[key] = val
    return out


def extract_receipt(
    pdf_path,
    *,
    password: str | None = None,
    use_ai: bool = False,
    model: str | None = None,
) -> dict:
    """Extract structured accounting fields from a single PDF receipt/invoice."""
    src = Path(pdf_path)
    parts = []
    try:
        reader = core.open_pdf(src, password)
        for page in reader.pages[:3]:
            t = (page.extract_text() or "").strip()
            if t:
                parts.append(t)
    except Exception as exc:  # noqa: BLE001
        _LOG.debug("receipts.extract_receipt %s: %s", src, exc)

    text = "\n".join(parts)
    vendor = _extract_vendor(text, src.stem)
    date = _extract_date(text)
    inv_m = _INV_NUM_RE.search(text)
    invoice_number = inv_m.group(1).strip() if inv_m else ""
    currency = _detect_currency(text)

    sub_m = _SUBTOTAL_RE.search(text)
    subtotal = _parse_money(sub_m.group(1)) if sub_m else None

    tax_m = _TAX_RE.search(text)
    tax = _parse_money(tax_m.group(1)) if tax_m else None

    total = None
    total_matches = list(_TOTAL_RE.finditer(text))
    if total_matches:
        # Prefer the last "Total / Amount Due" line (usually the grand total at bottom)
        total = _parse_money(total_matches[-1].group(1))
    if total is None:
        all_vals = [_parse_money(m.group(1)) for m in _MONEY_VAL_RE.finditer(text)]
        nums = [v for v in all_vals if v is not None]
        if nums:
            total = max(nums)

    row = {
        "file": src.name,
        "vendor": vendor,
        "date": date,
        "invoice_number": invoice_number,
        "currency": currency,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
    }
    if use_ai and text.strip():
        try:
            row = _refine_with_ai(text, row, model=model)
        except Exception as exc:  # noqa: BLE001
            _LOG.debug("receipts.ai fallback %s: %s", src, exc)

    if row["vendor"] and row["date"] and row["total"] is not None:
        conf = "high"
    elif row["total"] is not None:
        conf = "medium"
    else:
        conf = "low"
    row["confidence"] = conf
    return row


def extract_batch(
    pdf_paths,
    *,
    password: str | None = None,
    use_ai: bool = False,
    model: str | None = None,
) -> dict:
    """Extract receipts/invoices from a list of PDF paths or folders."""
    expanded: list[Path] = []
    for raw in pdf_paths:
        p = Path(raw)
        if p.is_dir():
            expanded.extend(sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() == ".pdf"))
        elif p.is_file():
            expanded.append(p)

    rows = [
        extract_receipt(p, password=password, use_ai=use_ai, model=model)
        for p in expanded
    ]
    totals_by_currency: dict[str, float] = {}
    for r in rows:
        if r.get("total") is not None:
            cur = r.get("currency") or "USD"
            totals_by_currency[cur] = round(totals_by_currency.get(cur, 0.0) + float(r["total"]), 2)
    return {
        "count": len(rows),
        "rows": rows,
        "totals_by_currency": totals_by_currency,
    }


_HEADERS = ["File", "Vendor", "Date", "Invoice #", "Currency", "Subtotal", "Tax", "Total", "Confidence"]


def export_csv(result: dict, out_path) -> Path:
    """Write extracted receipts to a UTF-8 CSV ledger."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(_HEADERS)
        for r in result.get("rows") or ():
            w.writerow([
                r.get("file", ""),
                r.get("vendor", ""),
                r.get("date", ""),
                r.get("invoice_number", ""),
                r.get("currency", ""),
                "" if r.get("subtotal") is None else f"{r['subtotal']:.2f}",
                "" if r.get("tax") is None else f"{r['tax']:.2f}",
                "" if r.get("total") is None else f"{r['total']:.2f}",
                r.get("confidence", ""),
            ])
    return out


def export_xlsx(result: dict, out_path) -> Path:
    """Write extracted receipts to a styled Excel (.xlsx) workbook with SUM formulas."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Receipts & Invoices"

    ws.append(_HEADERS)
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    rows = result.get("rows") or []
    for r in rows:
        ws.append([
            r.get("file", ""),
            r.get("vendor", ""),
            r.get("date", ""),
            r.get("invoice_number", ""),
            r.get("currency", ""),
            r.get("subtotal"),
            r.get("tax"),
            r.get("total"),
            r.get("confidence", ""),
        ])

    for row_idx in range(2, len(rows) + 2):
        for col_idx in (6, 7, 8):
            c = ws.cell(row=row_idx, column=col_idx)
            if c.value is not None:
                c.number_format = "#,##0.00"

    if rows:
        last_data = len(rows) + 1
        sum_row = last_data + 1
        ws.cell(row=sum_row, column=1, value="TOTAL").font = Font(bold=True)
        for col_idx, col_letter in ((6, "F"), (7, "G"), (8, "H")):
            cell = ws.cell(row=sum_row, column=col_idx, value=f"=SUM({col_letter}2:{col_letter}{last_data})")
            cell.font = Font(bold=True)
            cell.number_format = "#,##0.00"

    widths = [26, 28, 13, 18, 10, 13, 11, 14, 12]
    for idx, w in enumerate(widths, 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w

    wb.save(str(out))
    return out


def export_receipts(
    pdf_paths,
    out_path,
    *,
    fmt: str = "xlsx",
    password: str | None = None,
    use_ai: bool = False,
    model: str | None = None,
) -> dict:
    """End-to-end helper: extract batch receipts and write .xlsx or .csv."""
    result = extract_batch(pdf_paths, password=password, use_ai=use_ai, model=model)
    f = str(fmt or "xlsx").strip().lower().lstrip(".")
    if f == "csv":
        export_csv(result, out_path)
    else:
        export_xlsx(result, out_path)
    result["output"] = str(out_path)
    return result
