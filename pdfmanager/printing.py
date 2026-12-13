# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Native Tier-1 Desktop Printing Engine (Windows Win32 GDI/PDFium & macOS/Linux CUPS).

Prepares clean, unencrypted, layer-flattened, rotated vector PDF subsets and
prints directly through OS spoolers:
- Windows: Win32 printer HDC + PDFium ``FPDF_RenderPage`` (with high-DPI
  ``FPDF_PRINTING`` ``StretchDIBits`` fallback) and optional ``PrintDlgW`` dialog.
- macOS & Linux: Lossless vector PDF spooling via CUPS ``lp``.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pdfmanager.errors import PdfCorruptError, PdfManagerError, PdfPasswordError

_LOG = logging.getLogger("zpdf")

VALID_FIT_MODES = frozenset({"fit", "shrink", "actual"})
VALID_MARGINS = frozenset({"safe", "none", "standard"})
VALID_ORIENTATIONS = frozenset({"auto", "portrait", "landscape"})
VALID_DUPLEX = frozenset({"none", "long", "short"})
VALID_COLOR = frozenset({"color", "gray"})

MAX_PDFIUM_PRINT_DIM = 10240
MAX_PDFIUM_PRINT_PIXELS = 50_000_000

_WCHAR = ctypes.c_wchar if sys.platform == "win32" else ctypes.c_uint16
_PTR_PACK = 1 if ctypes.sizeof(ctypes.c_void_p) == 4 else 8


class _DEVMODE_PRINTER_FIELDS(ctypes.Structure):
    _fields_ = [
        ("dmOrientation", ctypes.c_int16),
        ("dmPaperSize", ctypes.c_int16),
        ("dmPaperLength", ctypes.c_int16),
        ("dmPaperWidth", ctypes.c_int16),
        ("dmScale", ctypes.c_int16),
        ("dmCopies", ctypes.c_int16),
        ("dmDefaultSource", ctypes.c_int16),
        ("dmPrintQuality", ctypes.c_int16),
    ]


class DEVMODEW(ctypes.Structure):
    """Win32 ``DEVMODEW`` structure (exact 220-byte header layout)."""

    _fields_ = [
        ("dmDeviceName", _WCHAR * 32),
        ("dmSpecVersion", ctypes.c_uint16),
        ("dmDriverVersion", ctypes.c_uint16),
        ("dmSize", ctypes.c_uint16),
        ("dmDriverExtra", ctypes.c_uint16),
        ("dmFields", ctypes.c_uint32),
        ("printer", _DEVMODE_PRINTER_FIELDS),
        ("dmColor", ctypes.c_int16),
        ("dmDuplex", ctypes.c_int16),
        ("dmYResolution", ctypes.c_int16),
        ("dmTTOption", ctypes.c_int16),
        ("dmCollate", ctypes.c_int16),
        ("dmFormName", _WCHAR * 32),
        ("dmLogPixels", ctypes.c_uint16),
        ("dmBitsPerPel", ctypes.c_uint32),
        ("dmPelsWidth", ctypes.c_uint32),
        ("dmPelsHeight", ctypes.c_uint32),
        ("dmDisplayFlags", ctypes.c_uint32),
        ("dmDisplayFrequency", ctypes.c_uint32),
        ("dmICMMethod", ctypes.c_uint32),
        ("dmICMIntent", ctypes.c_uint32),
        ("dmMediaType", ctypes.c_uint32),
        ("dmDitherType", ctypes.c_uint32),
        ("dmReserved1", ctypes.c_uint32),
        ("dmReserved2", ctypes.c_uint32),
        ("dmPanningWidth", ctypes.c_uint32),
        ("dmPanningHeight", ctypes.c_uint32),
    ]


class DOCINFOW(ctypes.Structure):
    """Win32 ``DOCINFOW`` passed to ``StartDocW``."""

    _fields_ = [
        ("cbSize", ctypes.c_int32),
        ("lpszDocName", ctypes.c_wchar_p),
        ("lpszOutput", ctypes.c_wchar_p),
        ("lpszDatatype", ctypes.c_wchar_p),
        ("fwType", ctypes.c_uint32),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    """Win32 ``BITMAPINFOHEADER`` for 32-bpp DIB raster fallback."""

    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class PRINTDLGW(ctypes.Structure):
    """Win32 ``PRINTDLGW`` structure (1-byte packed on 32-bit, natural on 64-bit)."""

    if _PTR_PACK == 1:
        _pack_ = 1
    _fields_ = [
        ("lStructSize", ctypes.c_uint32),
        ("hwndOwner", ctypes.c_void_p),
        ("hDevMode", ctypes.c_void_p),
        ("hDevNames", ctypes.c_void_p),
        ("hDC", ctypes.c_void_p),
        ("Flags", ctypes.c_uint32),
        ("nFromPage", ctypes.c_uint16),
        ("nToPage", ctypes.c_uint16),
        ("nMinPage", ctypes.c_uint16),
        ("nMaxPage", ctypes.c_uint16),
        ("nCopies", ctypes.c_uint16),
        ("hInstance", ctypes.c_void_p),
        ("lCustData", ctypes.c_ssize_t),
        ("lpfnPrintHook", ctypes.c_void_p),
        ("lpfnSetupHook", ctypes.c_void_p),
        ("lpPrintTemplateName", ctypes.c_void_p),
        ("lpSetupTemplateName", ctypes.c_void_p),
        ("hPrintTemplate", ctypes.c_void_p),
        ("hSetupTemplate", ctypes.c_void_p),
    ]


class PRINTER_INFO_4W(ctypes.Structure):
    """Win32 ``PRINTER_INFO_4W`` returned by ``EnumPrintersW`` level 4."""

    _fields_ = [
        ("pPrinterName", ctypes.c_wchar_p),
        ("pServerName", ctypes.c_wchar_p),
        ("Attributes", ctypes.c_uint32),
    ]


class _DEVNAMES(ctypes.Structure):
    _fields_ = [
        ("wDriverOffset", ctypes.c_uint16),
        ("wDeviceOffset", ctypes.c_uint16),
        ("wOutputOffset", ctypes.c_uint16),
        ("wDefault", ctypes.c_uint16),
    ]


@dataclass(frozen=True)
class NativePrintRect:
    dest_x: int
    dest_y: int
    dest_w: int
    dest_h: int
    rotate_deg: int


def validate_printer_name(name: str) -> str:
    """Validate an OS printer queue name, rejecting flag-injection and control characters."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise PdfManagerError("printer name cannot be empty")
    if len(cleaned) > 256:
        raise PdfManagerError("printer name is too long")
    if cleaned.startswith("-"):
        raise PdfManagerError("invalid printer name")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise PdfManagerError("printer name contains invalid control characters")
    return cleaned


def sanitize_job_title(title: str | None) -> str:
    """Sanitize a document title for spooler display and CLI safety."""
    raw = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in (title or ""))
    collapsed = re.sub(r"\s+", " ", raw).strip().lstrip("-")
    if not collapsed:
        return "ZPDF Document"
    return collapsed[:120]


def compute_native_print_rect(
    page_width_pt: float,
    page_height_pt: float,
    dpi_x: float,
    dpi_y: float,
    phys_w: int,
    phys_h: int,
    offset_x: int,
    offset_y: int,
    printable_w: int,
    printable_h: int,
    *,
    fit_mode: str = "fit",
    margins: str = "safe",
    orientation: str = "auto",
) -> NativePrintRect:
    """Compute device-space destination rectangle and rotation inside a Win32 printer HDC."""
    fit = fit_mode if fit_mode in VALID_FIT_MODES else "fit"
    margin_mode = margins if margins in VALID_MARGINS else "safe"
    orient_mode = orientation if orientation in VALID_ORIENTATIONS else "auto"

    dx = max(72.0, float(dpi_x or 72.0))
    dy = max(72.0, float(dpi_y or 72.0))
    pw_dc = max(1, int(printable_w))
    ph_dc = max(1, int(printable_h))
    full_w = max(pw_dc, int(phys_w))
    full_h = max(ph_dc, int(phys_h))
    ox = int(offset_x)
    oy = int(offset_y)

    page_w = max(1.0, float(page_width_pt))
    page_h = max(1.0, float(page_height_pt))

    rotate_deg = 0
    if orient_mode == "auto" and abs(page_w - page_h) > 1.0 and (page_w > page_h) != (pw_dc > ph_dc):
        rotate_deg = 90
        eff_w, eff_h = page_h, page_w
    else:
        eff_w, eff_h = page_w, page_h

    nat_w = max(1.0, eff_w * dx / 72.0)
    nat_h = max(1.0, eff_h * dy / 72.0)

    if fit == "actual":
        dest_w = max(1, round(nat_w))
        dest_h = max(1, round(nat_h))
        dest_x = round(-ox + (full_w - dest_w) / 2.0)
        dest_y = round(-oy + (full_h - dest_h) / 2.0)
        return NativePrintRect(dest_x=dest_x, dest_y=dest_y, dest_w=dest_w, dest_h=dest_h, rotate_deg=rotate_deg)

    if margin_mode == "none":
        box_x, box_y, box_w, box_h = float(-ox), float(-oy), float(full_w), float(full_h)
    elif margin_mode == "standard":
        std_x = 0.5 * dx
        std_y = 0.5 * dy
        left = max(0.0, std_x - ox)
        top = max(0.0, std_y - oy)
        right = min(float(pw_dc), (full_w - std_x) - ox)
        bottom = min(float(ph_dc), (full_h - std_y) - oy)
        if right - left >= 16.0 and bottom - top >= 16.0:
            box_x, box_y, box_w, box_h = left, top, right - left, bottom - top
        else:
            box_x, box_y, box_w, box_h = 0.0, 0.0, float(pw_dc), float(ph_dc)
    else:
        box_x, box_y, box_w, box_h = 0.0, 0.0, float(pw_dc), float(ph_dc)

    if fit == "shrink":
        scale = min(1.0, box_w / nat_w, box_h / nat_h)
    else:
        scale = min(box_w / nat_w, box_h / nat_h)

    dest_w = max(1, round(nat_w * scale))
    dest_h = max(1, round(nat_h * scale))
    dest_x = round(box_x + (box_w - dest_w) / 2.0)
    dest_y = round(box_y + (box_h - dest_h) / 2.0)
    return NativePrintRect(dest_x=dest_x, dest_y=dest_y, dest_w=dest_w, dest_h=dest_h, rotate_deg=rotate_deg)


def _page_visual_size_pt(page: Any) -> tuple[float, float]:
    """Return visual ``(width_pt, height_pt)`` honoring CropBox/MediaBox, UserUnit, and /Rotate."""
    def _box_dims(box_obj: Any) -> tuple[float, float] | None:
        if box_obj is None:
            return None
        try:
            coords = [float(v) for v in box_obj]
        except (TypeError, ValueError):
            return None
        if len(coords) < 4:
            return None
        w = abs(coords[2] - coords[0])
        h = abs(coords[3] - coords[1])
        return (w, h) if w >= 1.0 and h >= 1.0 else None

    dims = _box_dims(page.get("/CropBox")) or _box_dims(page.get("/MediaBox")) or (612.0, 792.0)
    w_pt, h_pt = dims
    try:
        user_unit = float(page.get("/UserUnit", 1.0) or 1.0)
    except (TypeError, ValueError):
        user_unit = 1.0
    if user_unit > 0.0:
        w_pt *= user_unit
        h_pt *= user_unit
    try:
        rot = int(page.get("/Rotate", 0) or 0) % 360
    except (TypeError, ValueError):
        rot = 0
    if (rot % 180) == 90:
        w_pt, h_pt = h_pt, w_pt
    return w_pt, h_pt


def prepare_print_pdf(
    src_path: str | Path,
    output_path: str | Path,
    *,
    pages: list[int] | None = None,
    view_rotation: int = 0,
    include_annotations: bool = True,
    hidden_layers: list[str] | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    """Produce a clean, decrypted, subsetted, rotated vector PDF ready for OS spooling."""
    import pikepdf

    from pdfmanager import engines, layers

    src = Path(src_path)
    out = Path(output_path)
    raw_rot = int(view_rotation or 0) % 360
    rot_delta = raw_rot if raw_rot in (0, 90, 180, 270) else 0

    with tempfile.TemporaryDirectory(prefix="zpdf-flat-") as flat_tmp_dir:
        active_src = src
        active_password = password
        if hidden_layers:
            flat_tmp = Path(flat_tmp_dir) / "flattened.pdf"
            try:
                layers.flatten_layers(src, flat_tmp, hidden=hidden_layers, password=password)
                active_src = flat_tmp
                active_password = None
            except (PdfPasswordError, PdfCorruptError):
                raise
            except PdfManagerError as exc:
                if "has no layers" not in str(exc).lower():
                    raise

        with engines.open_qpdf(active_src, password=active_password) as src_pdf:
            total = len(src_pdf.pages)
            if total <= 0:
                raise PdfManagerError("document has no pages to print")

            if pages is not None:
                selected = list(
                    dict.fromkeys(p for p in pages if isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= total)
                )
                if not selected:
                    raise PdfManagerError("no valid pages selected for printing")
            else:
                selected = list(range(1, total + 1))

            page_meta: list[dict[str, Any]] = []
            with pikepdf.Pdf.new() as out_pdf:
                for pnum in selected:
                    out_pdf.pages.append(src_pdf.pages[pnum - 1])
                    out_page = out_pdf.pages[-1]
                    if rot_delta:
                        try:
                            cur_rot = int(out_page.get("/Rotate", 0) or 0)
                        except (TypeError, ValueError):
                            cur_rot = 0
                        out_page.Rotate = (cur_rot + rot_delta) % 360
                    if not include_annotations and "/Annots" in out_page:
                        del out_page["/Annots"]
                    w_pt, h_pt = _page_visual_size_pt(out_page)
                    page_meta.append({
                        "width_pt": round(w_pt, 2),
                        "height_pt": round(h_pt, 2),
                        "landscape": w_pt > h_pt,
                    })

                engines.keep_size(out_pdf)
                engines.atomic_write_file(out, lambda fh: out_pdf.save(fh))

    return {"page_count": len(page_meta), "pages": page_meta}


def parse_lpstat_output(printers_text: str, default_text: str) -> tuple[list[dict[str, Any]], str | None]:
    """Parse ``lpstat -p`` and ``lpstat -d`` output into a sorted printer list."""
    default_name: str | None = None
    for line in (default_text or "").splitlines():
        m = re.match(r"^\s*system default destination:\s*(.+?)\s*$", line)
        if m:
            candidate = m.group(1).strip()
            if candidate:
                default_name = candidate
            break

    found: dict[str, dict[str, Any]] = {}
    for line in (printers_text or "").splitlines():
        m = re.match(r"^\s*printer\s+(\S+)\s+(.*)$", line)
        if not m:
            continue
        name = m.group(1).strip()
        if not name or name.startswith("-"):
            continue
        status = m.group(2).strip().rstrip(".")
        if name not in found:
            found[name] = {
                "name": name,
                "is_default": name == default_name,
                "status": status or "ready",
            }

    if default_name and default_name not in found and not default_name.startswith("-"):
        found[default_name] = {"name": default_name, "is_default": True, "status": "ready"}

    printers = sorted(found.values(), key=lambda p: (not p["is_default"], p["name"].lower()))
    return printers, default_name


def build_cups_lp_command(
    pdf_path: str | Path,
    *,
    printer_name: str | None = None,
    copies: int = 1,
    duplex: str = "none",
    color: str = "color",
    fit_mode: str = "fit",
    margins: str = "safe",
    orientation: str = "auto",
    title: str | None = None,
    lp_exe: str = "lp",
) -> list[str]:
    """Build a safe ``argv`` list for CUPS ``lp`` vector PDF printing."""
    fit = fit_mode if fit_mode in VALID_FIT_MODES else "fit"
    margin_mode = margins if margins in VALID_MARGINS else "safe"
    orient_mode = orientation if orientation in VALID_ORIENTATIONS else "auto"
    duplex_mode = duplex if duplex in VALID_DUPLEX else "none"
    color_mode = color if color in VALID_COLOR else "color"
    safe_copies = max(1, min(99, int(copies or 1)))
    safe_title = sanitize_job_title(title)

    cmd: list[str] = [lp_exe]
    if printer_name and printer_name.strip():
        cmd.extend(["-d", validate_printer_name(printer_name)])
    cmd.extend(["-n", str(safe_copies), "-t", safe_title])

    if fit == "fit":
        cmd.extend(["-o", "fit-to-page"])
    elif fit == "shrink":
        cmd.extend(["-o", "print-scaling=auto-fit"])
    else:
        cmd.extend(["-o", "print-scaling=none"])

    if orient_mode == "portrait":
        cmd.extend(["-o", "orientation-requested=3"])
    elif orient_mode == "landscape":
        cmd.extend(["-o", "orientation-requested=4"])

    if duplex_mode == "long":
        cmd.extend(["-o", "sides=two-sided-long-edge"])
    elif duplex_mode == "short":
        cmd.extend(["-o", "sides=two-sided-short-edge"])
    else:
        cmd.extend(["-o", "sides=one-sided"])

    if color_mode == "gray":
        cmd.extend(["-o", "print-color-mode=monochrome"])
    else:
        cmd.extend(["-o", "print-color-mode=color"])

    if margin_mode == "none":
        for side in ("page-left=0", "page-right=0", "page-top=0", "page-bottom=0"):
            cmd.extend(["-o", side])
    elif margin_mode == "standard":
        for side in ("page-left=36", "page-right=36", "page-top=36", "page-bottom=36"):
            cmd.extend(["-o", side])

    cmd.extend(["--", str(pdf_path)])
    return cmd


def _list_cups_printers() -> tuple[list[dict[str, Any]], str | None]:
    lp_exe = shutil.which("lp")
    lpstat_exe = shutil.which("lpstat")
    if not lp_exe or not lpstat_exe:
        return [], None
    env = {**os.environ, "LC_ALL": "C"}
    try:
        printers_proc = subprocess.run([lpstat_exe, "-p"], capture_output=True, text=True, timeout=4, env=env)
        default_proc = subprocess.run([lpstat_exe, "-d"], capture_output=True, text=True, timeout=4, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return [], None
    return parse_lpstat_output(printers_proc.stdout or "", default_proc.stdout or "")


def _print_cups_vector(
    pdf_path: str | Path,
    *,
    printer_name: str | None = None,
    copies: int = 1,
    duplex: str = "none",
    color: str = "color",
    fit_mode: str = "fit",
    margins: str = "safe",
    orientation: str = "auto",
    title: str | None = None,
    page_count: int | None = None,
) -> dict[str, Any]:
    lp_exe = shutil.which("lp")
    if not lp_exe:
        raise PdfManagerError("CUPS print command (lp) is not available on this system")
    cmd = build_cups_lp_command(
        pdf_path,
        printer_name=printer_name,
        copies=copies,
        duplex=duplex,
        color=color,
        fit_mode=fit_mode,
        margins=margins,
        orientation=orientation,
        title=title,
        lp_exe=lp_exe,
    )
    env = {**os.environ, "LC_ALL": "C"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PdfManagerError(f"Could not submit print job: {exc}") from None
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip() or f"lp exited with code {proc.returncode}"
        raise PdfManagerError(f"Print failed: {err}")

    out_text = (proc.stdout or "").strip()
    m_job = re.search(r"request id is\s+(\S+)", out_text)
    job_id = m_job.group(1) if m_job else None
    _, default_printer = _list_cups_printers()
    target_printer = (printer_name or "").strip() or default_printer or "Default printer"
    return {
        "ok": True,
        "cancelled": False,
        "engine": "cups-vector",
        "printer": target_printer,
        "pages": int(page_count or 0),
        "job_id": job_id,
    }


def _default_windows_printer(winspool: Any) -> str | None:
    buf_len = ctypes.c_uint32(0)
    winspool.GetDefaultPrinterW(None, ctypes.byref(buf_len))
    if buf_len.value <= 0:
        return None
    buf = ctypes.create_unicode_buffer(buf_len.value)
    if winspool.GetDefaultPrinterW(buf, ctypes.byref(buf_len)):
        name = buf.value.strip()
        return name or None
    return None


def _list_windows_printers() -> tuple[list[dict[str, Any]], str | None]:
    windll = getattr(ctypes, "windll", None)
    if sys.platform != "win32" or windll is None:
        return [], None

    winspool = windll.winspool
    winspool.GetDefaultPrinterW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    winspool.GetDefaultPrinterW.restype = ctypes.c_int32
    winspool.EnumPrintersW.argtypes = [
        ctypes.c_uint32,
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    winspool.EnumPrintersW.restype = ctypes.c_int32

    default_name = _default_windows_printer(winspool)
    flags = 0x00000002 | 0x00000004  # PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS
    needed = ctypes.c_uint32(0)
    returned = ctypes.c_uint32(0)
    winspool.EnumPrintersW(flags, None, 4, None, 0, ctypes.byref(needed), ctypes.byref(returned))
    if needed.value <= 0:
        printers = [{"name": default_name, "is_default": True, "status": "ready"}] if default_name else []
        return printers, default_name

    buf = ctypes.create_string_buffer(needed.value)
    if not winspool.EnumPrintersW(flags, None, 4, buf, needed.value, ctypes.byref(needed), ctypes.byref(returned)):
        printers = [{"name": default_name, "is_default": True, "status": "ready"}] if default_name else []
        return printers, default_name

    arr_type = PRINTER_INFO_4W * returned.value
    infos = arr_type.from_buffer(buf)
    seen: dict[str, dict[str, Any]] = {}
    for info in infos:
        name = (info.pPrinterName or "").strip()
        if not name or name.startswith("-") or name in seen:
            continue
        seen[name] = {
            "name": name,
            "is_default": name == default_name,
            "status": "ready",
        }
    if default_name and default_name not in seen and not default_name.startswith("-"):
        seen[default_name] = {"name": default_name, "is_default": True, "status": "ready"}
    printers = sorted(seen.values(), key=lambda p: (not p["is_default"], p["name"].lower()))
    return printers, default_name


def _print_windows_pdfium(
    pdf_path: str | Path,
    *,
    printer_name: str | None = None,
    copies: int = 1,
    duplex: str = "none",
    color: str = "color",
    fit_mode: str = "fit",
    margins: str = "safe",
    orientation: str = "auto",
    include_annotations: bool = True,
    title: str | None = None,
    page_count: int | None = None,
) -> dict[str, Any]:
    windll = getattr(ctypes, "windll", None)
    if sys.platform != "win32" or windll is None:
        raise PdfManagerError("Windows print engine is only available on Windows")

    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    from pdfmanager import engines

    winspool = windll.winspool
    gdi32 = windll.gdi32
    comdlg32 = windll.comdlg32
    kernel32 = windll.kernel32

    winspool.GetDefaultPrinterW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    winspool.GetDefaultPrinterW.restype = ctypes.c_int32
    winspool.OpenPrinterW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    winspool.OpenPrinterW.restype = ctypes.c_int32
    winspool.ClosePrinter.argtypes = [ctypes.c_void_p]
    winspool.ClosePrinter.restype = ctypes.c_int32
    winspool.DocumentPropertiesW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    winspool.DocumentPropertiesW.restype = ctypes.c_int32

    gdi32.CreateDCW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p]
    gdi32.CreateDCW.restype = ctypes.c_void_p
    gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi32.DeleteDC.restype = ctypes.c_int32
    gdi32.ResetDCW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi32.ResetDCW.restype = ctypes.c_void_p
    gdi32.GetDeviceCaps.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    gdi32.GetDeviceCaps.restype = ctypes.c_int32
    gdi32.StartDocW.argtypes = [ctypes.c_void_p, ctypes.POINTER(DOCINFOW)]
    gdi32.StartDocW.restype = ctypes.c_int32
    gdi32.EndDoc.argtypes = [ctypes.c_void_p]
    gdi32.EndDoc.restype = ctypes.c_int32
    gdi32.AbortDoc.argtypes = [ctypes.c_void_p]
    gdi32.AbortDoc.restype = ctypes.c_int32
    gdi32.StartPage.argtypes = [ctypes.c_void_p]
    gdi32.StartPage.restype = ctypes.c_int32
    gdi32.EndPage.argtypes = [ctypes.c_void_p]
    gdi32.EndPage.restype = ctypes.c_int32
    gdi32.SetStretchBltMode.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    gdi32.SetStretchBltMode.restype = ctypes.c_int32
    gdi32.StretchDIBits.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
    ]
    gdi32.StretchDIBits.restype = ctypes.c_int32

    comdlg32.PrintDlgW.argtypes = [ctypes.POINTER(PRINTDLGW)]
    comdlg32.PrintDlgW.restype = ctypes.c_int32
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int32
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    dm_orientation_flag = 0x00000001
    dm_copies_flag = 0x00000100
    dm_color_flag = 0x00000800
    dm_duplex_flag = 0x00001000
    dmorient_portrait = 1
    dmorient_landscape = 2
    dmcolor_monochrome = 1
    dmcolor_color = 2
    dmdup_simplex = 1
    dmdup_vertical = 2
    dmdup_horizontal = 3
    dm_out_buffer = 2
    dm_in_buffer = 8

    safe_copies = max(1, min(99, int(copies or 1)))
    safe_title = sanitize_job_title(title)
    use_system_dialog = (printer_name or "").strip() == "__system__"

    hdc: Any = None
    hprinter = ctypes.c_void_p(None)
    devmode_buf: Any = None
    dm: DEVMODEW | None = None
    dlg_hdevmode: Any = None
    dlg_hdevnames: Any = None
    resolved_printer = ""
    doc_started = False

    try:
        if use_system_dialog:
            pd = PRINTDLGW()
            pd.lStructSize = ctypes.sizeof(PRINTDLGW)
            pd.Flags = 0x00000100 | 0x00080000 | 0x00000004 | 0x00000008  # PD_RETURNDC | PD_USEDEVMODECOPIESANDCOLLATE | PD_NOSELECTION | PD_NOPAGENUMS
            pd.nCopies = safe_copies
            if not comdlg32.PrintDlgW(ctypes.byref(pd)):
                dlg_hdevmode = pd.hDevMode
                dlg_hdevnames = pd.hDevNames
                return {"ok": True, "cancelled": True, "engine": "win32-pdfium", "printer": "", "pages": 0}
            hdc = pd.hDC
            dlg_hdevmode = pd.hDevMode
            dlg_hdevnames = pd.hDevNames
            safe_copies = max(1, min(99, int(pd.nCopies or 1)))
            if dlg_hdevnames:
                ptr = kernel32.GlobalLock(dlg_hdevnames)
                if ptr:
                    try:
                        dn = _DEVNAMES.from_address(ptr)
                        resolved_printer = ctypes.wstring_at(ptr + dn.wDeviceOffset * 2)
                    finally:
                        kernel32.GlobalUnlock(dlg_hdevnames)
            if not resolved_printer:
                resolved_printer = "System Printer"
        else:
            if printer_name and printer_name.strip():
                resolved_printer = validate_printer_name(printer_name)
            else:
                resolved_printer = _default_windows_printer(winspool) or ""
                if not resolved_printer:
                    raise PdfManagerError("No default Windows printer is configured")

            if not winspool.OpenPrinterW(resolved_printer, ctypes.byref(hprinter), None):
                raise PdfManagerError(f"Could not open printer {resolved_printer!r}")

            dm_bytes = winspool.DocumentPropertiesW(None, hprinter, resolved_printer, None, None, 0)
            if dm_bytes >= ctypes.sizeof(DEVMODEW):
                devmode_buf = ctypes.create_string_buffer(dm_bytes)
                res = winspool.DocumentPropertiesW(None, hprinter, resolved_printer, devmode_buf, None, dm_out_buffer)
                if res > 0:
                    dm = DEVMODEW.from_buffer(devmode_buf)
                    if orientation == "portrait":
                        dm.dmFields |= dm_orientation_flag
                        dm.printer.dmOrientation = dmorient_portrait
                    elif orientation == "landscape":
                        dm.dmFields |= dm_orientation_flag
                        dm.printer.dmOrientation = dmorient_landscape
                    dm.dmFields |= dm_copies_flag | dm_duplex_flag | dm_color_flag
                    dm.printer.dmCopies = 1
                    dm.dmDuplex = {"none": dmdup_simplex, "long": dmdup_vertical, "short": dmdup_horizontal}.get(
                        duplex, dmdup_simplex
                    )
                    dm.dmColor = dmcolor_monochrome if color == "gray" else dmcolor_color
                    winspool.DocumentPropertiesW(
                        None, hprinter, resolved_printer, devmode_buf, devmode_buf, dm_in_buffer | dm_out_buffer
                    )
                else:
                    devmode_buf = None
                    dm = None

            hdc = gdi32.CreateDCW("WINSPOOL", resolved_printer, None, devmode_buf)
            if not hdc:
                raise PdfManagerError(f"Could not create printer device context for {resolved_printer!r}")

        di = DOCINFOW()
        di.cbSize = ctypes.sizeof(DOCINFOW)
        di.lpszDocName = safe_title
        di.lpszOutput = None
        di.lpszDatatype = None
        di.fwType = 0
        if gdi32.StartDocW(hdc, ctypes.byref(di)) <= 0:
            raise PdfManagerError("Windows printer rejected StartDoc")
        doc_started = True

        has_fpdf_render_page = hasattr(pdfium_c, "FPDF_RenderPage")
        fpdf_render_page = getattr(pdfium_c, "FPDF_RenderPage", None)
        fpdf_set_print_mode = getattr(pdfium_c, "FPDF_SetPrintMode", None)
        if fpdf_set_print_mode is not None:
            try:
                fpdf_set_print_mode(5)  # FPDF_PRINTMODE_EMF_IMAGE_MASKS
            except Exception as exc:
                _LOG.debug("printing.FPDF_SetPrintMode: %s", exc)

        fpdf_printing_flag = int(getattr(pdfium_c, "FPDF_PRINTING", 2048))
        fpdf_annot_flag = int(getattr(pdfium_c, "FPDF_ANNOT", 1))
        render_flags = fpdf_printing_flag | (fpdf_annot_flag if include_annotations else 0)

        with engines.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(pdf_path))
            try:
                try:
                    doc.init_forms()
                except Exception as exc:
                    _LOG.debug("printing.init_forms: %s", exc)
                n_pages = len(doc)
                if n_pages <= 0:
                    raise PdfManagerError("Prepared PDF has no pages to print")

                for _copy_idx in range(safe_copies):
                    for page_idx in range(n_pages):
                        page = engines.show_whole_page(doc[page_idx])
                        try:
                            pw_pt, ph_pt = page.get_size()
                            if orientation == "auto" and dm is not None and devmode_buf is not None:
                                want_orient = dmorient_landscape if pw_pt > ph_pt else dmorient_portrait
                                if dm.printer.dmOrientation != want_orient:
                                    dm.dmFields |= dm_orientation_flag
                                    dm.printer.dmOrientation = want_orient
                                    gdi32.ResetDCW(hdc, devmode_buf)

                            dpi_x = gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
                            dpi_y = gdi32.GetDeviceCaps(hdc, 90)  # LOGPIXELSY
                            phys_w = gdi32.GetDeviceCaps(hdc, 110)  # PHYSICALWIDTH
                            phys_h = gdi32.GetDeviceCaps(hdc, 111)  # PHYSICALHEIGHT
                            offset_x = gdi32.GetDeviceCaps(hdc, 112)  # PHYSICALOFFSETX
                            offset_y = gdi32.GetDeviceCaps(hdc, 113)  # PHYSICALOFFSETY
                            printable_w = gdi32.GetDeviceCaps(hdc, 8)  # HORZRES
                            printable_h = gdi32.GetDeviceCaps(hdc, 10)  # VERTRES

                            rect = compute_native_print_rect(
                                pw_pt,
                                ph_pt,
                                dpi_x,
                                dpi_y,
                                phys_w,
                                phys_h,
                                offset_x,
                                offset_y,
                                printable_w,
                                printable_h,
                                fit_mode=fit_mode,
                                margins=margins,
                                orientation=orientation,
                            )

                            if gdi32.StartPage(hdc) <= 0:
                                raise PdfManagerError(f"Windows printer StartPage failed on page {page_idx + 1}")
                            try:
                                if has_fpdf_render_page and fpdf_render_page is not None:
                                    fpdf_render_page(
                                        hdc,
                                        page.raw,
                                        rect.dest_x,
                                        rect.dest_y,
                                        rect.dest_w,
                                        rect.dest_h,
                                        rect.rotate_deg // 90,
                                        render_flags,
                                    )
                                else:
                                    eff_w = ph_pt if rect.rotate_deg in (90, 270) else pw_pt
                                    eff_h = pw_pt if rect.rotate_deg in (90, 270) else ph_pt
                                    target_scale = min(
                                        max(1.0, rect.dest_w / max(1.0, eff_w)),
                                        MAX_PDFIUM_PRINT_DIM / max(1.0, eff_w, eff_h),
                                        (MAX_PDFIUM_PRINT_PIXELS / max(1.0, eff_w * eff_h)) ** 0.5,
                                    )
                                    bmp = page.render(
                                        scale=target_scale,
                                        rotation=rect.rotate_deg,
                                        may_draw_forms=include_annotations,
                                        draw_annots=include_annotations,
                                        optimize_mode="print",
                                        prefer_bgrx=True,
                                        force_bitmap_format=pdfium_c.FPDFBitmap_BGRx,
                                        fill_color=(255, 255, 255, 255),
                                    )
                                    try:
                                        bmi = BITMAPINFOHEADER()
                                        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                                        bmi.biWidth = bmp.width
                                        bmi.biHeight = -bmp.height  # top-down DIB
                                        bmi.biPlanes = 1
                                        bmi.biBitCount = 32
                                        bmi.biCompression = 0  # BI_RGB
                                        bmi.biSizeImage = bmp.stride * bmp.height
                                        raw_bytes = bytes(bmp.buffer)
                                        gdi32.SetStretchBltMode(hdc, 4)  # HALFTONE
                                        gdi32.StretchDIBits(
                                            hdc,
                                            rect.dest_x,
                                            rect.dest_y,
                                            rect.dest_w,
                                            rect.dest_h,
                                            0,
                                            0,
                                            bmp.width,
                                            bmp.height,
                                            raw_bytes,
                                            ctypes.byref(bmi),
                                            0,  # DIB_RGB_COLORS
                                            0x00CC0020,  # SRCCOPY
                                        )
                                    finally:
                                        bmp.close()
                            finally:
                                gdi32.EndPage(hdc)
                        finally:
                            page.close()
            finally:
                doc.close()

        gdi32.EndDoc(hdc)
        doc_started = False
        return {
            "ok": True,
            "cancelled": False,
            "engine": "win32-pdfium",
            "printer": resolved_printer,
            "pages": int(page_count or n_pages),
            "job_id": None,
        }
    except Exception:
        if doc_started and hdc:
            try:
                gdi32.AbortDoc(hdc)
            except Exception as exc:
                _LOG.debug("printing.AbortDoc: %s", exc)
        raise
    finally:
        if hdc:
            try:
                gdi32.DeleteDC(hdc)
            except Exception as exc:
                _LOG.debug("printing.DeleteDC: %s", exc)
        if hprinter.value:
            try:
                winspool.ClosePrinter(hprinter)
            except Exception as exc:
                _LOG.debug("printing.ClosePrinter: %s", exc)
        if dlg_hdevmode:
            try:
                kernel32.GlobalFree(dlg_hdevmode)
            except Exception as exc:
                _LOG.debug("printing.GlobalFree(hDevMode): %s", exc)
        if dlg_hdevnames:
            try:
                kernel32.GlobalFree(dlg_hdevnames)
            except Exception as exc:
                _LOG.debug("printing.GlobalFree(hDevNames): %s", exc)


def list_printers() -> tuple[list[dict[str, Any]], str | None]:
    """Return ``(printers, default_printer_name)`` for the host OS."""
    if sys.platform == "win32":
        return _list_windows_printers()
    return _list_cups_printers()


def native_print_capabilities() -> dict[str, Any]:
    """Describe available OS native vector printing capabilities for the print dialog."""
    printers, default_printer = list_printers()
    supports_system_dialog = sys.platform == "win32"
    if sys.platform == "win32":
        engine = "win32-pdfium"
        available = True
    else:
        engine = "cups-vector"
        available = bool(shutil.which("lp") and printers)
    return {
        "available": available,
        "engine": engine,
        "printers": printers,
        "default_printer": default_printer,
        "supports_system_dialog": supports_system_dialog,
    }


def print_pdf_native(
    pdf_path: str | Path,
    *,
    printer_name: str | None = None,
    copies: int = 1,
    duplex: str = "none",
    color: str = "color",
    fit_mode: str = "fit",
    margins: str = "safe",
    orientation: str = "auto",
    include_annotations: bool = True,
    title: str | None = None,
    page_count: int | None = None,
) -> dict[str, Any]:
    """Print a prepared vector PDF using the host OS native print engine."""
    fit = fit_mode if fit_mode in VALID_FIT_MODES else "fit"
    margin_mode = margins if margins in VALID_MARGINS else "safe"
    orient_mode = orientation if orientation in VALID_ORIENTATIONS else "auto"
    duplex_mode = duplex if duplex in VALID_DUPLEX else "none"
    color_mode = color if color in VALID_COLOR else "color"
    safe_copies = max(1, min(99, int(copies or 1)))

    if sys.platform == "win32":
        return _print_windows_pdfium(
            pdf_path,
            printer_name=printer_name,
            copies=safe_copies,
            duplex=duplex_mode,
            color=color_mode,
            fit_mode=fit,
            margins=margin_mode,
            orientation=orient_mode,
            include_annotations=include_annotations,
            title=title,
            page_count=page_count,
        )
    return _print_cups_vector(
        pdf_path,
        printer_name=printer_name,
        copies=safe_copies,
        duplex=duplex_mode,
        color=color_mode,
        fit_mode=fit,
        margins=margin_mode,
        orientation=orient_mode,
        title=title,
        page_count=page_count,
    )
