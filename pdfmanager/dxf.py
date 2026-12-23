# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""PDF ↔ DXF conversion (and DWG through an optional ODA File Converter).

- ``pdf_to_dxf`` reads vector paths, solid fills and text from PDF content
  streams (including Form XObjects and ``/OC`` layers), tells circles, arcs
  and ellipses from the pieces they're drawn with (curves.py), applies the page's drawing scale (``/VP /Measure`` or
  an explicit scale), and writes an AutoCAD-compatible DXF via ``ezdxf``.
- ``dxf_to_pdf`` draws a DXF's model space or paper-space layout, with its
  curves as curves (cadread.py), onto a
  chosen paper size and scale, preserving DXF layers as PDF optional content
  groups (``/OCProperties``) and writing ``/VP /Measure`` so ZPDF measures
  the result in real units right away.
- ``dwg_to_pdf`` / ``drawing_to_pdf`` converts ``.dwg`` files through the
  user's own ODA File Converter if installed, or explains how to get it.
"""

from __future__ import annotations

import logging

import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pikepdf
from pikepdf import Array, Dictionary, Name, Stream

from pdfmanager import cadread, core, curves, update, viewports


def _require_ezdxf():
    try:
        import ezdxf
        from ezdxf import colors as dxf_colors
        return ezdxf, dxf_colors
    except ImportError:
        raise core.PdfManagerError(
            "DXF conversion requires the optional 'ezdxf' package. Install it with: pip install ezdxf"
        ) from None

# Paper sizes in PDF points (portrait width, height; auto-rotated to match drawing).
PAPERS = {
    "A4": (595.2756, 841.8898),
    "A3": (841.8898, 1190.5512),
    "A2": (1190.5512, 1683.7795),
    "A1": (1683.7795, 2383.9370),
    "A0": (2383.9370, 3370.3937),
    "Letter": (612.0, 792.0),
    "Tabloid": (792.0, 1224.0),
    "ANSI C": (1224.0, 1584.0),
    "ANSI D": (1584.0, 2448.0),
    "Arch A": (648.0, 864.0),
    "Arch B": (864.0, 1296.0),
    "Arch C": (1296.0, 1728.0),
    "Arch D": (1728.0, 2592.0),
    "Arch E": (2592.0, 3456.0),
}

# DXF $INSUNITS codes ↔ unit names and metres per unit.
_UNIT_TO_INSUNITS = {"in": 1, "ft": 2, "mm": 4, "cm": 5, "m": 6}
_INSUNITS_TO_UNIT = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}
_PT_PER_UNIT = {
    "in": 72.0,
    "ft": 72.0 * 12.0,
    "mm": 72.0 / 25.4,
    "cm": 72.0 / 2.54,
    "m": 72.0 / 0.0254,
}
# Standard DXF lineweights in 1/100 mm.
_DXF_LINEWEIGHTS = (
    0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90,
    100, 106, 120, 140, 158, 200, 211,
)

DRAWING_EXTENSIONS = {".dxf", ".dwg"}


def _sanitize_layer(name: str) -> str:
    clean = re.sub(r'[<>/\\\":;?*|=`,]', "_", str(name or "").strip())
    return clean[:200] or "0"


def _nearest_lw(pt_width: float) -> int:
    mm100 = max(0.0, float(pt_width) * (25.4 / 72.0) * 100.0)
    return min(_DXF_LINEWEIGHTS, key=lambda w: abs(w - mm100))


def _rgb_to_int(rgb: tuple[float, float, float]) -> int:
    _, dxf_colors = _require_ezdxf()
    r = max(0, min(255, int(round(rgb[0] * 255))))
    g = max(0, min(255, int(round(rgb[1] * 255))))
    b = max(0, min(255, int(round(rgb[2] * 255))))
    return dxf_colors.rgb2int((r, g, b))


def _cmyk_to_rgb(c: float, m: float, y: float, k: float) -> tuple[float, float, float]:
    return ((1.0 - c) * (1.0 - k), (1.0 - m) * (1.0 - k), (1.0 - y) * (1.0 - k))


def _parse_fraction(text: str) -> float | None:
    t = re.sub(r"\s*-\s*(?=\d+/)", " ", text.strip())
    m = re.match(r"^(\d+)\s+(\d+)/(\d+)$", t)
    if m and int(m.group(3)):
        return int(m.group(1)) + int(m.group(2)) / int(m.group(3))
    m = re.match(r"^(\d+)/(\d+)$", t)
    if m and int(m.group(2)):
        return int(m.group(1)) / int(m.group(2))
    try:
        return float(t)
    except ValueError:
        return None


def _parse_scale(scale) -> dict | None:
    """Normalise a scale specification into ``{"ratio": float, "units": str}`` or None.
    Supports metric ratios (``1:100``), architectural scales (``1/4" = 1'-0"``,
    ``1 1/2" = 1'``), engineering scales (``1" = 20'``), plain ratios, or ``fit``."""
    if not scale:
        return None
    if isinstance(scale, dict) and scale.get("ratio") is not None:
        ratio = float(scale["ratio"])
        if ratio <= 0:
            raise core.PdfManagerError(f"Unsupported scale {scale!r} (ratio must be greater than zero).")
        units = str(scale.get("units") or "m").lower()
        if units not in _PT_PER_UNIT:
            units = "m"
        return {"ratio": ratio, "units": units}
    text = str(scale).strip().lower().replace("’", "'").replace("′", "'").replace("”", '"').replace("″", '"').replace("''", '"')
    if not text or text == "fit":
        return None
    # Architectural: 1/4" = 1'-0", 1 1/2" = 1', 1/8 in = 1 ft
    m = re.match(r'^(\d+(?:\s*-?\s*\d+/\d+|/\d+|\.\d+)?)\s*(?:"|in(?:ch(?:es)?)?\.?)\s*=\s*1\s*(?:\'|f(?:ee)?t\.?)(?:\s*-?\s*0\s*(?:"|in\.?)?)?$', text)
    if m:
        paper_in = _parse_fraction(m.group(1))
        if paper_in and 0 < paper_in <= 12:
            return {"ratio": 12.0 / paper_in, "units": "ft"}
    # Engineering: 1" = 20', 1 in = 50 ft
    m = re.match(r'^1\s*(?:"|in(?:ch(?:es)?)?\.?)\s*=\s*(\d+(?:\.\d+)?)\s*(?:\'|f(?:ee)?t\.?)$', text)
    if m:
        feet = float(m.group(1))
        if feet > 0:
            return {"ratio": 12.0 * feet, "units": "ft"}
    # Metric ratio: 1:100
    m = re.match(r"^1\s*:\s*([0-9]+(?:\.[0-9]+)?)$", text)
    if m:
        ratio = float(m.group(1))
        if ratio > 0:
            return {"ratio": ratio, "units": "m"}
        raise core.PdfManagerError(f"Unsupported scale {scale!r} (ratio must be greater than zero).")
    try:
        val = float(text)
        if val > 0:
            return {"ratio": val, "units": "m"}
    except ValueError:
        pass
    raise core.PdfManagerError(f"Unsupported scale {scale!r} (use e.g. '1:100', '1/4\" = 1\\'-0\"', '1\" = 20\\'', or 'fit').")


# ---- Matrix math (2D affine [a, b, c, d, e, f]) ----------------------------

def _mat_mul(m1, m2):
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _pt_mul(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


# ---- Curve fitting (cubic Bézier → LINE / ARC / CIRCLE / SPLINE) -----------

# ---- Simple /ToUnicode CMap reader for PDF text extraction -----------------

def _utf16(digits):
    """The text ``digits`` (UTF-16, in hexadecimal) stand for; half a character is none."""
    digits = "".join(digits.split())
    return bytes.fromhex(digits.zfill(-(-len(digits) // 4) * 4)).decode("utf-16-be", errors="ignore")


def _parse_tounicode(font_obj) -> dict[int, str]:
    cmap: dict[int, str] = {}
    if not isinstance(font_obj, Dictionary):
        return cmap
    tu = font_obj.get("/ToUnicode")
    if not isinstance(tu, Stream):
        return cmap
    try:
        text = bytes(tu.read_bytes()).decode("latin-1", errors="ignore")
    except Exception:
        return cmap
    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src_h, dst_h in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f\s]+)>", block):
            cmap[int(src_h, 16)] = _utf16(dst_h)
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        # The text of the first code, or a list with a text for each.
        for lo_h, hi_h, dst_h, each in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f\s]+)>|\[(.*?)\])", block, re.S):
            lo, hi = int(lo_h, 16), int(hi_h, 16)
            if each:
                for code, one in zip(range(lo, hi + 1), re.findall(r"<([0-9A-Fa-f\s]+)>", each)):
                    cmap[code] = _utf16(one)
                continue
            first = _utf16(dst_h)
            for n in range(min(hi - lo + 1, 256) if first else 0):
                last = ord(first[-1]) + n
                cmap[lo + n] = first[:-1] + ("" if 0xD800 <= last < 0xE000 or last > 0x10FFFF else chr(last))
    return cmap


def _decode_pdf_str(raw, cmap: dict[int, str]) -> str:
    if isinstance(raw, pikepdf.String):
        b = bytes(raw)
    elif isinstance(raw, (bytes, bytearray)):
        b = bytes(raw)
    else:
        return str(raw)
    if cmap:
        # Try 2-byte codes if any key > 255 and even length, else 1-byte
        two_byte = any(k > 255 for k in cmap) and len(b) % 2 == 0
        out = []
        if two_byte:
            for i in range(0, len(b), 2):
                code = (b[i] << 8) | b[i + 1]
                out.append(cmap.get(code, chr(code) if 32 <= code < 127 else ""))
        else:
            for byte in b:
                out.append(cmap.get(byte, chr(byte) if 32 <= byte < 127 else ""))
        res = "".join(out)
        if res.strip():
            return res
    try:
        return b.decode("cp1252")
    except Exception:
        return b.decode("latin-1", errors="ignore")


# ---- PDF → DXF -------------------------------------------------------------

def pdf_to_dxf(path, output, pages=None, scale=None, password=None):
    """Export vector geometry, solid fills and text from ``path`` to DXF ``output``.

    ``pages`` is a 1-based list of page numbers (or ``None`` for all pages).
    ``scale`` is an optional ``{"ratio": float, "units": str}`` or ``"1:100"``;
    when omitted, the page's ``/VP /Measure`` scale is used if present, else
    PDF points.
    """
    src = Path(path)
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)

    explicit_scale = _parse_scale(scale)
    stored = viewports.stored_scales(src, password)

    try:
        pdf = pikepdf.open(str(src), password=password or "")
    except pikepdf.PasswordError:
        raise core.PdfManagerError(f"wrong password for {src}") from None
    except pikepdf.PdfError as exc:
        raise core.PdfManagerError(f"{src} is not a readable PDF ({exc})") from None

    with pdf:
        total = len(pdf.pages)
        page_nums = list(range(1, total + 1)) if not pages else [p for p in pages if 1 <= p <= total]
        if not page_nums:
            raise core.PdfManagerError("No pages selected for DXF export.")

        # Choose unit system from explicit scale or first selected page's /VP /Measure.
        active_scale = explicit_scale
        if not active_scale:
            for pno in page_nums:
                if pno in stored and stored[pno]:
                    first = stored[pno][0]
                    active_scale = {"ratio": first["ratio"], "units": first["unit"] if first["unit"] in _PT_PER_UNIT else first["units"]}
                    break

        if active_scale:
            units = active_scale["units"]
            pt_factor = active_scale["ratio"] / _PT_PER_UNIT[units]
            insunits = _UNIT_TO_INSUNITS.get(units, 0)
        else:
            units = "pt"
            pt_factor = 1.0
            insunits = 0

        ezdxf, _ = _require_ezdxf()
        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = insunits
        msp = doc.modelspace()
        created_layers: set[str] = {"0"}
        linetypes: dict[tuple, str] = {}

        def ensure_layer(name: str, color_int: int | None = None, lw: int | None = None) -> str:
            lname = _sanitize_layer(name)
            if lname not in created_layers:
                dxfattribs = {}
                if color_int is not None:
                    dxfattribs["true_color"] = color_int
                if lw is not None:
                    dxfattribs["lineweight"] = lw
                doc.layers.add(lname, dxfattribs=dxfattribs)
                created_layers.add(lname)
            return lname

        def hidden_layer() -> str:
            """Where text goes that the page has but doesn't show: a layer that is off."""
            if "Hidden text" not in created_layers:
                doc.layers.add("Hidden text").off()
                created_layers.add("Hidden text")
            return "Hidden text"

        # Check whether document defines OCG layers.
        has_ocg = bool(pdf.Root.get("/OCProperties"))

        x_offset_pt = 0.0
        entity_count = 0

        for idx, pno in enumerate(page_nums):
            page = pdf.pages[pno - 1]
            mbox = [float(v) for v in page.mediabox]
            pw = abs(mbox[2] - mbox[0])
            # Shift each page's origin so page 1 starts at (0, 0) and subsequent pages sit to the right.
            # A page that is shown turned comes out the way it is shown.
            ph = abs(mbox[3] - mbox[1])
            x0, y0 = min(mbox[0], mbox[2]), min(mbox[1], mbox[3])
            turn = {90: (0, -1, 1, 0, -y0, pw + x0), 180: (-1, 0, 0, -1, pw + x0, ph + y0), 270: (0, 1, -1, 0, ph + y0, -x0)}
            a, b, c, d, e, f = turn.get(int(page.get("/Rotate", 0) or 0) % 360, (1, 0, 0, 1, -x0, -y0))
            big = float(page.get("/UserUnit", 1) or 1)
            if int(page.get("/Rotate", 0) or 0) % 180:
                pw = ph
            pw *= big
            base_ctm = (a * big, b * big, c * big, d * big, e * big + x_offset_pt, f * big)
            if len(page_nums) > 1:
                x_offset_pt += pw + 36.0  # 0.5 in gap between sheets

            font_cmaps: dict[str, dict[int, str]] = {}

            def load_fonts(resources):
                if not isinstance(resources, Dictionary):
                    return {}
                fonts = resources.get("/Font")
                if not isinstance(fonts, Dictionary):
                    return {}
                local = {}
                for k, v in fonts.items():
                    key = str(k)
                    if key not in font_cmaps:
                        font_cmaps[key] = _parse_tounicode(v)
                    local[key] = font_cmaps[key]
                return local

            def oc_name_of(prop_name, resources) -> str | None:
                if not isinstance(resources, Dictionary):
                    return None
                props = resources.get("/Properties")
                if not isinstance(props, Dictionary):
                    return None
                oc = props.get(prop_name)
                if isinstance(oc, Dictionary):
                    if str(oc.get("/Type", "")) == "/OCG":
                        return str(oc.get("/Name", "")).strip() or None
                    ocgs = oc.get("/OCGs")
                    if isinstance(ocgs, Dictionary):
                        return str(ocgs.get("/Name", "")).strip() or None
                    if isinstance(ocgs, Array) and len(ocgs) > 0 and isinstance(ocgs[0], Dictionary):
                        return str(ocgs[0].get("/Name", "")).strip() or None
                return None

            def walk(stream_obj, resources, init_ctm, init_layer, depth=0):
                nonlocal entity_count
                if depth > 8:
                    return
                local_fonts = load_fonts(resources)
                state = {
                    "ctm": init_ctm,
                    "stroke": (0.0, 0.0, 0.0),
                    "fill": (0.0, 0.0, 0.0),
                    "lw": 1.0,
                    "dash": (),
                    "seen": True,  # (text drawn invisibly, over a scan or drawn letters, isn't)
                }
                stack = []
                oc_stack = [init_layer] if init_layer else []
                subpaths = []  # list of {"pts": [(kind, ...)], "closed": bool}
                cur_sub = None
                cur_pt = (0.0, 0.0)
                whole = True  # the path's points are all whole numbers
                in_text = False
                tm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
                tlm = tm
                t_font = None
                t_size = 12.0
                t_leading = 0.0

                def active_layer(rgb, lw_pt):
                    for name in reversed(oc_stack):
                        if name:
                            return ensure_layer(name)
                    if has_ocg:
                        return "0"
                    cint = _rgb_to_int(rgb)
                    lw_code = _nearest_lw(lw_pt)
                    return ensure_layer(f"C_{cint:06X}_{lw_code:03d}", cint, lw_code)

                def linetype(dash):
                    """The DXF line type for a PDF dash pattern (in points)."""
                    if len(dash) % 2:
                        dash = dash * 2
                    dash = [round(v * pt_factor, 6) for v in dash]
                    if not dash or min(dash) < 0 or sum(dash) <= 0 or sum(dash[1::2]) <= 0:
                        return None
                    key = tuple(dash)
                    if key not in linetypes:
                        linetypes[key] = f"DASH_{len(linetypes) + 1}"
                        pattern = [sum(dash), *(v if i % 2 == 0 else -v for i, v in enumerate(dash))]
                        doc.linetypes.add(linetypes[key], pattern, description="Dashes " + " ".join(f"{v:g}" for v in dash))
                    return linetypes[key]

                def to_dxf(x, y):
                    px, py = _pt_mul(state["ctm"], x, y)
                    return (px * pt_factor, py * pt_factor)

                def grid():
                    # Points written as whole numbers and made small by the
                    # matrix (AutoCAD's 600 dots an inch) are that exact.
                    ctm = state["ctm"]
                    step = max(math.hypot(ctm[0], ctm[1]), math.hypot(ctm[2], ctm[3]))
                    return step * pt_factor if whole and step < 0.3 else 0.0

                def emit_path(do_stroke: bool, do_fill: bool):
                    nonlocal subpaths, cur_sub, entity_count, whole
                    if not subpaths:
                        return
                    stroke_rgb = state["stroke"]
                    fill_rgb = state["fill"]
                    # Approximate line width scale from CTM
                    ctm = state["ctm"]
                    ctm_scale = math.hypot(ctm[0], ctm[1]) or 1.0
                    lw_pt = state["lw"] * ctm_scale

                    if do_fill:
                        layer = active_layer(fill_rgb, lw_pt)
                        fill_int = _rgb_to_int(fill_rgb)
                        hatch_polys = [curves.rounded(sp["segs"], sp["closed"], pt_factor, grid()) for sp in subpaths]
                        hatch_polys = [pts for pts in hatch_polys if len(pts) >= 3 or any(p[2] for p in pts)]
                        if hatch_polys:
                            hatch = msp.add_hatch(dxfattribs={"layer": layer, "true_color": fill_int})
                            hatch.set_solid_fill(rgb=(
                                max(0, min(255, int(round(fill_rgb[0] * 255)))),
                                max(0, min(255, int(round(fill_rgb[1] * 255)))),
                                max(0, min(255, int(round(fill_rgb[2] * 255)))),
                            ))
                            for pts in hatch_polys:
                                hatch.paths.add_polyline_path(pts, is_closed=True)
                            entity_count += 1

                    if do_stroke:
                        layer = active_layer(stroke_rgb, lw_pt)
                        stroke_int = _rgb_to_int(stroke_rgb)
                        lw_code = _nearest_lw(lw_pt)
                        attribs = {"layer": layer, "true_color": stroke_int, "lineweight": lw_code}
                        dashes = linetype([v * ctm_scale for v in state["dash"]])
                        if dashes:
                            attribs["linetype"] = dashes
                        for sp in subpaths:
                            segs = sp["segs"]
                            if not segs:
                                continue
                            for shape in curves.shapes(segs, sp["closed"], pt_factor, grid()):
                                _add_shape(msp, shape, attribs)
                                entity_count += 1

                    subpaths = []
                    cur_sub = None
                    whole = True

                def emit_text(text_str: str):
                    nonlocal entity_count
                    cleaned = text_str.strip()
                    if not cleaned:
                        return
                    full = _mat_mul(tm, state["ctm"])
                    tx, ty = full[4] * pt_factor, full[5] * pt_factor
                    # Text height = font size scaled by vertical text matrix + CTM
                    height = abs(t_size) * math.hypot(full[2], full[3]) * pt_factor
                    if height <= 1e-6:
                        height = max(1.0, abs(t_size)) * pt_factor
                    angle = math.degrees(math.atan2(full[1], full[0])) % 360.0
                    fill_rgb = state["fill"]
                    layer = active_layer(fill_rgb, 0.25) if state["seen"] else hidden_layer()
                    msp.add_text(
                        cleaned,
                        dxfattribs={
                            "layer": layer,
                            "height": height,
                            "rotation": angle,
                            "insert": (tx, ty),
                            "true_color": _rgb_to_int(fill_rgb),
                        },
                    )
                    entity_count += 1

                try:
                    instructions = pikepdf.parse_content_stream(stream_obj)
                except Exception:
                    return

                for operands, operator in instructions:
                    op = str(operator)
                    if whole and op in ("m", "l", "c", "v", "y", "re"):
                        whole = all(float(v) == int(float(v)) for v in operands)
                    if op == "q":
                        stack.append(dict(state))
                    elif op == "Q":
                        if stack:
                            state = stack.pop()
                    elif op == "cm" and len(operands) >= 6:
                        m = tuple(float(operands[i]) for i in range(6))
                        state["ctm"] = _mat_mul(m, state["ctm"])
                    elif op == "w" and operands:
                        state["lw"] = float(operands[0])
                    elif op == "d" and operands and isinstance(operands[0], Array):
                        state["dash"] = tuple(float(v) for v in operands[0])
                    elif op == "Tr" and operands:
                        state["seen"] = int(operands[0]) not in (3, 7)
                    elif op == "RG" and len(operands) >= 3:
                        state["stroke"] = (float(operands[0]), float(operands[1]), float(operands[2]))
                    elif op == "rg" and len(operands) >= 3:
                        state["fill"] = (float(operands[0]), float(operands[1]), float(operands[2]))
                    elif op == "G" and operands:
                        g = float(operands[0])
                        state["stroke"] = (g, g, g)
                    elif op == "g" and operands:
                        g = float(operands[0])
                        state["fill"] = (g, g, g)
                    elif op == "K" and len(operands) >= 4:
                        state["stroke"] = _cmyk_to_rgb(*(float(operands[i]) for i in range(4)))
                    elif op == "k" and len(operands) >= 4:
                        state["fill"] = _cmyk_to_rgb(*(float(operands[i]) for i in range(4)))
                    elif op == "BDC":
                        lname = None
                        if len(operands) >= 2 and str(operands[0]) == "/OC":
                            lname = oc_name_of(operands[1], resources)
                        oc_stack.append(lname)
                    elif op == "BMC":
                        oc_stack.append(None)
                    elif op == "EMC":
                        if oc_stack:
                            oc_stack.pop()
                    elif op == "m" and len(operands) >= 2:
                        cur_pt = to_dxf(float(operands[0]), float(operands[1]))
                        cur_sub = {"start": cur_pt, "segs": [], "closed": False}
                        subpaths.append(cur_sub)
                    elif op == "l" and len(operands) >= 2:
                        p = to_dxf(float(operands[0]), float(operands[1]))
                        if cur_sub is None:
                            cur_sub = {"start": p, "segs": [], "closed": False}
                            subpaths.append(cur_sub)
                        else:
                            cur_sub["segs"].append(("L", cur_pt, p))
                        cur_pt = p
                    elif op == "c" and len(operands) >= 6:
                        p1 = to_dxf(float(operands[0]), float(operands[1]))
                        p2 = to_dxf(float(operands[2]), float(operands[3]))
                        p3 = to_dxf(float(operands[4]), float(operands[5]))
                        if cur_sub is not None:
                            cur_sub["segs"].append(("C", cur_pt, p1, p2, p3))
                        cur_pt = p3
                    elif op == "v" and len(operands) >= 4:
                        p2 = to_dxf(float(operands[0]), float(operands[1]))
                        p3 = to_dxf(float(operands[2]), float(operands[3]))
                        if cur_sub is not None:
                            cur_sub["segs"].append(("C", cur_pt, cur_pt, p2, p3))
                        cur_pt = p3
                    elif op == "y" and len(operands) >= 4:
                        p1 = to_dxf(float(operands[0]), float(operands[1]))
                        p3 = to_dxf(float(operands[2]), float(operands[3]))
                        if cur_sub is not None:
                            cur_sub["segs"].append(("C", cur_pt, p1, p3, p3))
                        cur_pt = p3
                    elif op == "h":
                        if cur_sub is not None:
                            if math.dist(cur_pt, cur_sub["start"]) > 1e-6:
                                cur_sub["segs"].append(("L", cur_pt, cur_sub["start"]))
                            cur_sub["closed"] = True
                            cur_pt = cur_sub["start"]
                    elif op == "re" and len(operands) >= 4:
                        x, y, w, h = (float(operands[i]) for i in range(4))
                        p0 = to_dxf(x, y)
                        p1 = to_dxf(x + w, y)
                        p2 = to_dxf(x + w, y + h)
                        p3 = to_dxf(x, y + h)
                        subpaths.append({
                            "start": p0,
                            "segs": [("L", p0, p1), ("L", p1, p2), ("L", p2, p3), ("L", p3, p0)],
                            "closed": True,
                        })
                        cur_sub = None
                        cur_pt = p0
                    elif op == "S":
                        emit_path(True, False)
                    elif op == "s":
                        if cur_sub is not None:
                            if math.dist(cur_pt, cur_sub["start"]) > 1e-6:
                                cur_sub["segs"].append(("L", cur_pt, cur_sub["start"]))
                            cur_sub["closed"] = True
                        emit_path(True, False)
                    elif op in ("f", "F", "f*"):
                        emit_path(False, True)
                    elif op in ("B", "B*"):
                        emit_path(True, True)
                    elif op in ("b", "b*"):
                        if cur_sub is not None:
                            if math.dist(cur_pt, cur_sub["start"]) > 1e-6:
                                cur_sub["segs"].append(("L", cur_pt, cur_sub["start"]))
                            cur_sub["closed"] = True
                        emit_path(True, True)
                    elif op == "n":
                        subpaths = []
                        cur_sub = None
                        whole = True
                    elif op == "BT":
                        in_text = True
                        tm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
                        tlm = tm
                    elif op == "ET":
                        in_text = False
                    elif in_text and op == "Tf" and len(operands) >= 2:
                        t_font = str(operands[0])
                        t_size = float(operands[1])
                    elif in_text and op == "TL" and operands:
                        t_leading = float(operands[0])
                    elif in_text and op == "Tm" and len(operands) >= 6:
                        tm = tuple(float(operands[i]) for i in range(6))
                        tlm = tm
                    elif in_text and op == "Td" and len(operands) >= 2:
                        tlm = _mat_mul((1.0, 0.0, 0.0, 1.0, float(operands[0]), float(operands[1])), tlm)
                        tm = tlm
                    elif in_text and op == "TD" and len(operands) >= 2:
                        t_leading = -float(operands[1])
                        tlm = _mat_mul((1.0, 0.0, 0.0, 1.0, float(operands[0]), float(operands[1])), tlm)
                        tm = tlm
                    elif in_text and op == "T*":
                        tlm = _mat_mul((1.0, 0.0, 0.0, 1.0, 0.0, -t_leading), tlm)
                        tm = tlm
                    elif in_text and op == "Tj" and operands:
                        emit_text(_decode_pdf_str(operands[0], local_fonts.get(t_font or "", {})))
                    elif in_text and op == "TJ" and operands:
                        cmap = local_fonts.get(t_font or "", {})
                        parts = []
                        for item in operands[0]:
                            if isinstance(item, (pikepdf.String, bytes, bytearray)):
                                parts.append(_decode_pdf_str(item, cmap))
                            elif isinstance(item, (int, float)) and float(item) < -200:
                                parts.append(" ")
                        emit_text("".join(parts))
                    elif in_text and op in ("'", '"') and operands:
                        tlm = _mat_mul((1.0, 0.0, 0.0, 1.0, 0.0, -t_leading), tlm)
                        tm = tlm
                        raw_s = operands[-1]
                        emit_text(_decode_pdf_str(raw_s, local_fonts.get(t_font or "", {})))
                    elif op == "Do" and operands and isinstance(resources, Dictionary):
                        xobjs = resources.get("/XObject")
                        if isinstance(xobjs, Dictionary):
                            xo = xobjs.get(operands[0])
                            if isinstance(xo, Stream) and str(xo.get("/Subtype", "")) == "/Form":
                                fm = xo.get("/Matrix")
                                fmat = tuple(float(fm[i]) for i in range(6)) if fm and len(fm) >= 6 else (1, 0, 0, 1, 0, 0)
                                new_ctm = _mat_mul(fmat, state["ctm"])
                                x_layer = None
                                xoc = xo.get("/OC")
                                if isinstance(xoc, Dictionary) and str(xoc.get("/Type", "")) == "/OCG":
                                    x_layer = str(xoc.get("/Name", "")).strip() or None
                                walk(xo, xo.get("/Resources") or resources, new_ctm, x_layer or (oc_stack[-1] if oc_stack else None), depth + 1)

            walk(page, page.get("/Resources"), base_ctm, None)

        doc.saveas(str(out))
        return {"pages": len(page_nums), "entities": entity_count, "units": units, "scale": active_scale}


def _add_shape(msp, shape, attribs):
    """One shape as told by curves.shapes, as the DXF entity it is."""
    kind = shape[0]
    if kind == "circle":
        msp.add_circle(shape[1:3], shape[3], dxfattribs=attribs)
    elif kind == "arc":
        msp.add_arc(shape[1:3], shape[3], math.degrees(shape[4]) % 360.0, math.degrees(shape[5]) % 360.0, dxfattribs=attribs)
    elif kind == "ellipse":
        _, cx, cy, mx, my, ratio, start, end = shape
        msp.add_ellipse((cx, cy), (mx, my), ratio, start, end, dxfattribs=attribs)
    elif kind == "line":
        msp.add_line(shape[1], shape[2], dxfattribs=attribs)
    elif kind == "poly":
        msp.add_lwpolyline(shape[1], format="xyb", close=shape[2], dxfattribs=attribs)
    else:
        # Cubic curves one after the other are a B-spline as they are: the
        # same points, with a knot of three where one goes on from the other.
        spline, n = msp.add_spline(dxfattribs=attribs), len(shape[1])
        spline.dxf.degree = 3
        spline.control_points = [(*p, 0.0) for p in [shape[1][0][0], *(p for c in shape[1] for p in c[1:])]]
        spline.knots = [0.0] * 4 + [float(k) for k in range(1, n) for _ in range(3)] + [float(n)] * 4


# ---- DXF → PDF -------------------------------------------------------------

def _entity_rgb(entity, doc, monochrome: bool) -> tuple[float, float, float]:
    if monochrome:
        return (0.0, 0.0, 0.0)
    _, dxf_colors = _require_ezdxf()
    rgb = None
    if entity.dxf.hasattr("true_color"):
        rgb = dxf_colors.int2rgb(entity.dxf.true_color)
    else:
        aci = entity.dxf.color
        if aci == 256:  # BYLAYER
            lname = entity.dxf.layer
            layer = doc.layers.get(lname) if lname in doc.layers else None
            if layer is not None:
                if layer.dxf.hasattr("true_color"):
                    rgb = dxf_colors.int2rgb(layer.dxf.true_color)
                else:
                    aci = layer.color
        if rgb is None and isinstance(aci, int) and 1 <= aci <= 255:
            rgb = dxf_colors.aci2rgb(aci)
    if not rgb:
        return (0.0, 0.0, 0.0)
    # AutoCAD white (255,255,255) on dark modelspace should draw black on white paper.
    if rgb[0] > 245 and rgb[1] > 245 and rgb[2] > 245:
        return (0.0, 0.0, 0.0)
    return (rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0)


def _entity_lw_pt(entity, doc) -> float:
    lw = entity.dxf.get("lineweight", -1)
    if lw == -1:  # BYLAYER
        lname = entity.dxf.layer
        layer = doc.layers.get(lname) if lname in doc.layers else None
        if layer is not None:
            lw = layer.dxf.get("lineweight", -3)
    if lw is None or lw < 0:
        return 0.7  # default ~0.25 mm
    return max(0.25, (lw / 100.0) * (72.0 / 25.4))


_decode_cad_text = cadread.decode_text


def _pdf_escape(text: str) -> str:
    return (
        text.encode("cp1252", errors="replace")
        .decode("latin-1")
        .replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )


MAX_RENDER_ENTITIES = 250_000
MAX_BLOCK_DEPTH = 12


def _iter_render_entities(layout):
    """Yield flat drawable entities, expanding blocks (also those inside
    blocks) and dimensions, with DoS caps."""
    from pdfmanager import progress

    emitted = 0

    def expand(entities, depth):
        nonlocal emitted
        for ent in entities:
            emitted += 1
            if emitted % 1000 == 0:
                progress.check()
            if emitted > MAX_RENDER_ENTITIES:
                raise core.PdfManagerError("DXF drawing has too many entities to render safely")
            kind = ent.dxftype()
            if kind not in ("INSERT", "DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION", "LEADER", "MULTILEADER", "MLEADER", "MLINE", "ACAD_PROXY_ENTITY"):
                yield ent
                continue
            if depth >= MAX_BLOCK_DEPTH:
                continue
            parts = []
            try:
                for one in (ent.multi_insert() if kind == "INSERT" and ent.mcount > 1 else [ent]):
                    for part in one.virtual_entities():
                        parts.append(part)
                        if emitted + len(parts) > MAX_RENDER_ENTITIES:
                            raise core.PdfManagerError("DXF drawing has too many entities to render safely")
                    if kind == "INSERT":
                        parts.extend(one.attribs)
            except core.PdfManagerError:
                raise
            except Exception as exc:
                logging.getLogger("zpdf").debug("dxf: %s not expanded: %s", kind, exc)
            for part in parts:
                _inherit(part, ent)
            yield from expand(parts, depth + 1)

    yield from expand(layout, 0)


def _inherit(part, block):
    """What a part of a block takes from the block: its layer when it's on
    layer 0, and colour and line width where they say "as the block"."""
    try:
        if part.dxf.get("layer", "0") == "0":
            part.dxf.layer = block.dxf.get("layer", "0")
        if part.dxf.get("color", 256) == 0:
            if block.dxf.hasattr("true_color"):
                part.dxf.true_color = block.dxf.true_color
            part.dxf.color = block.dxf.get("color", 256)
        if part.dxf.get("lineweight", -1) == -2:
            part.dxf.lineweight = block.dxf.get("lineweight", -1)
    except Exception as exc:
        logging.getLogger("zpdf").debug("dxf._inherit: %s", exc)


def _entity_dashes(entity, doc) -> tuple[float, ...]:
    """The dashes and gaps of an entity's line type, in drawing units (() when it's a full line)."""
    try:
        name = str(entity.dxf.get("linetype", "BYLAYER") or "BYLAYER")
        if name.upper() == "BYLAYER":
            layer = entity.dxf.get("layer", "0")
            name = str(doc.layers.get(layer).dxf.get("linetype", "CONTINUOUS")) if layer in doc.layers else "CONTINUOUS"
        if name.upper() in ("CONTINUOUS", "BYBLOCK", "BYLAYER") or name not in doc.linetypes:
            return ()
        k = float(entity.dxf.get("ltscale", 1.0) or 1.0) * float(doc.header.get("$LTSCALE", 1.0) or 1.0)
        pattern = [float(v) * k for v in doc.linetypes.get(name).simplified_line_pattern()]
        # (Where the lengths don't quite add up to the total the drawing gives,
        # ezdxf ends with a gap of next to nothing: that isn't in the drawing.)
        if len(pattern) % 2 and pattern[-1] < 1e-6 * sum(pattern):
            pattern.pop()
        return tuple(pattern)
    except Exception as exc:
        logging.getLogger("zpdf").debug("dxf._entity_dashes: %s", exc)
        return ()


def _collect_dxf_geometry(layout, doc, monochrome: bool):
    """What to draw per DXF layer ([(item as in cadread, colour, line width,
    dashes)]) and the box round it all."""
    by_layer: dict[str, list] = {}
    low, high = [math.inf, math.inf], [-math.inf, -math.inf]
    for ent in _iter_render_entities(layout):
        if ent.dxf.get("invisible", 0):
            continue
        found = cadread.items(ent)
        if not found:
            continue
        bucket = by_layer.setdefault(ent.dxf.get("layer", "0"), [])
        rgb, lw, dashes = _entity_rgb(ent, doc, monochrome), _entity_lw_pt(ent, doc), _entity_dashes(ent, doc)
        for item in found:
            bucket.append((item, rgb, lw, dashes))
            for x, y in cadread.reach(item):
                low = [min(low[0], x), min(low[1], y)]
                high = [max(high[0], x), max(high[1], y)]
    if not math.isfinite(low[0]):
        low, high = [0.0, 0.0], [100.0, 100.0]
    return by_layer, (*low, *high)


def _unit_guess(header) -> str:
    """The unit of a drawing that doesn't say: inches when its lengths are
    shown in feet and inches (as house plans have them), else metres."""
    return "in" if int(header.get("$LUNITS", 2) or 2) in (3, 4) else "m"


def dxf_to_pdf(path, output, layout=None, paper="A3", scale="fit", monochrome=False):
    """Convert a DXF file to a layered, scaled PDF.

    - ``layout``: ``"Model"`` (default) or a paper-space layout name.
    - ``paper``: key of ``PAPERS`` (default ``"A3"``); oriented to match the drawing.
    - ``scale``: ``"fit"`` or a ratio string like ``"1:100"`` / ``"1:50"``.
    - ``monochrome``: draw all geometry in black.
    """
    src = Path(path)
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)

    ezdxf, _ = _require_ezdxf()
    try:
        dxf_doc = ezdxf.readfile(str(src))
    except Exception as exc:
        raise core.PdfManagerError(f"Could not read DXF file {src.name}: {exc}") from None

    if not layout or layout.lower() == "model":
        space = dxf_doc.modelspace()
    else:
        if layout not in dxf_doc.layouts:
            raise core.PdfManagerError(f"Layout {layout!r} not found in {src.name}.")
        space = dxf_doc.layouts.get(layout)

    by_layer, (min_x, min_y, max_x, max_y) = _collect_dxf_geometry(space, dxf_doc, bool(monochrome))
    dw = max(1e-6, max_x - min_x)
    dh = max(1e-6, max_y - min_y)

    paper_key = paper if paper in PAPERS else "A3"
    pw, ph = PAPERS[paper_key]
    # Auto-orient paper to match drawing aspect ratio.
    if dw > dh and pw < ph:
        pw, ph = ph, pw
    elif dh > dw and pw > ph:
        pw, ph = ph, pw

    margin = 28.3465  # 10 mm
    avail_w = pw - 2 * margin
    avail_h = ph - 2 * margin

    insunits = int(dxf_doc.header.get("$INSUNITS", 0) or 0)
    unit_name = _INSUNITS_TO_UNIT.get(insunits) or _unit_guess(dxf_doc.header)
    pt_per_unit = _PT_PER_UNIT[unit_name]

    parsed_scale = _parse_scale(scale)
    if parsed_scale:
        ratio = parsed_scale["ratio"]
        # 1 DXF unit (= 1 real unit) draws as (pt_per_unit / ratio) PDF points on paper.
        pt_per_dxf = pt_per_unit / ratio
        scale_label = f"1:{int(ratio) if ratio == int(ratio) else ratio}"
    else:
        pt_per_dxf = min(avail_w / dw, avail_h / dh)
        # Equivalent real-world ratio for /VP /Measure.
        ratio = pt_per_unit / pt_per_dxf
        scale_label = f"1:{ratio:.4g}" if ratio >= 1 else f"{1 / ratio:.4g}:1"

    # Centre drawing on paper.
    draw_w = dw * pt_per_dxf
    draw_h = dh * pt_per_dxf
    ox = (pw - draw_w) / 2.0 - min_x * pt_per_dxf
    oy = (ph - draw_h) / 2.0 - min_y * pt_per_dxf

    def px(x):
        return x * pt_per_dxf + ox

    def py(y):
        return y * pt_per_dxf + oy

    def dashed(dashes, lw):
        pattern = [max(v * pt_per_dxf, lw * 0.1) for v in dashes]
        # Too fine to see as dashes: the drawing meant them for another scale.
        if pattern and sum(pattern) < 1.5:
            pattern = [v * 9 / sum(pattern) for v in pattern]
        return "[" + " ".join(f"{v:.3f}" for v in pattern) + "]"

    pdf = pikepdf.new()
    try:
        # Collect all DXF layers (preserving order; include used layers).
        layer_names = []
        seen_layers = set()
        for lyr in dxf_doc.layers:
            lname = lyr.dxf.name
            if lname in by_layer and lname not in seen_layers:
                layer_names.append(lname)
                seen_layers.add(lname)
        for lname in by_layer:
            if lname not in seen_layers:
                layer_names.append(lname)
                seen_layers.add(lname)

        ocgs = Array()
        on_arr = Array()
        off_arr = Array()
        props_dict = Dictionary()
        stream_chunks: list[str] = ["1 J 1 j\n"]

        for idx, lname in enumerate(layer_names):
            ocg = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=lname))
            ocgs.append(ocg)
            dxf_lyr = dxf_doc.layers.get(lname) if lname in dxf_doc.layers else None
            is_on = True if dxf_lyr is None else (dxf_lyr.is_on() and not dxf_lyr.is_frozen())
            (on_arr if is_on else off_arr).append(ocg)
            oc_key = Name(f"/L{idx}")
            props_dict[oc_key] = ocg

            stream_chunks.append(f"/OC /L{idx} BDC\n")
            for item, rgb, lw, dashes in by_layer.get(lname, ()):
                colour = f"{rgb[0]:.3f} {rgb[1]:.3f} {rgb[2]:.3f}"
                if item[0] == "text":
                    _, (tx, ty), h, rot, txt, wide = item
                    size = max(0.5, h * pt_per_dxf / cadread.CAP_HEIGHT)
                    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
                    stream_chunks.append(
                        f"BT {colour} rg /F1 {size:.3f} Tf {wide * 100:.4g} Tz "
                        f"{c:.5f} {s:.5f} {-s:.5f} {c:.5f} {px(tx):.4f} {py(ty):.4f} Tm "
                        f"({_pdf_escape(txt)}) Tj ET\n"
                    )
                    continue
                fill = item[0] == "fill"
                stream_chunks.append(f"{colour} rg\n" if fill else f"{colour} RG {lw:.2f} w {dashed(dashes, lw)} 0 d\n")
                for start, steps, closed in item[1]:
                    stream_chunks.append(f"{px(start[0]):.4f} {py(start[1]):.4f} m ")
                    for step in steps:
                        stream_chunks.append(" ".join(f"{px(x):.4f} {py(y):.4f}" for x, y in step[1:]) + (" l " if step[0] == "L" else " c "))
                    if closed:
                        stream_chunks.append("h ")
                stream_chunks.append("f*\n" if fill else "S\n")
            stream_chunks.append("EMC\n")

        content_bytes = "".join(stream_chunks).encode("latin-1")
        font_dict = Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica, Encoding=Name.WinAnsiEncoding)
        resources = Dictionary(Font=Dictionary(F1=font_dict), Properties=props_dict)

        # /VP /Measure so ZPDF measures in real units immediately.
        # 1 PDF pt = 1 / pt_per_dxf DXF units (= 1 / pt_per_dxf real units of unit_name).
        per_pt = float(1.0 / pt_per_dxf)
        fine = {"m": 1000, "mm": 10, "cm": 100, "ft": 1000}.get(unit_name, 1000)  # shown to the millimetre or better
        pw, ph = float(pw), float(ph)
        measure = Dictionary(
            Type=Name.Measure,
            Subtype=Name.RL,
            R=scale_label,
            X=Array([Dictionary(Type=Name.NumberFormat, U=unit_name, C=per_pt, D=fine)]),
            D=Array([Dictionary(Type=Name.NumberFormat, U=unit_name, C=1.0, D=fine)]),
            A=Array([Dictionary(Type=Name.NumberFormat, U=f"sq {unit_name}", C=1.0, D=fine)]),
        )
        vp = Array([Dictionary(Type=Name.Viewport, Name=layout or "Model", BBox=Array([0, 0, pw, ph]), Measure=measure)])

        page_dict = Dictionary(
            Type=Name.Page,
            MediaBox=Array([0, 0, pw, ph]),
            Resources=resources,
            Contents=pdf.make_stream(content_bytes),
            VP=vp,
        )
        pdf.pages.append(pikepdf.Page(page_dict))

        if len(ocgs) > 0:
            d_cfg = Dictionary(Name="Default", BaseState=Name.ON, ON=on_arr, OFF=off_arr, Order=Array(list(ocgs)))
            pdf.Root[Name.OCProperties] = Dictionary(OCGs=ocgs, D=d_cfg)

        pdf.save(str(out))
    finally:
        pdf.close()
    return {"layers": layer_names, "paper": paper_key, "scale": scale_label, "units": unit_name, "ratio": float(ratio)}


# ---- DWG via optional ODA File Converter -----------------------------------

_ODA_MISSING_MSG = (
    "DWG files require the free ODA File Converter (from opendesign.com) to be "
    "installed, or you can export the drawing as DXF from your CAD program. "
    "If ODA File Converter is already installed, set its path in Settings."
)


def find_oda_converter(custom_path: str | None = None) -> Path | None:
    """Locate ``ODAFileConverter`` if installed, else return ``None``."""
    candidates: list[str] = []
    if custom_path:
        candidates.append(custom_path)
    cfg = update.settings().get("oda_converter")
    if cfg:
        candidates.append(str(cfg))
    for name in ("ODAFileConverter.exe", "ODAFileConverter"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    # Standard Windows / Linux / macOS install locations
    for base in (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "ODA",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "ODA",
        Path("/usr/bin"),
        Path("/usr/local/bin"),
        Path("/Applications/ODAFileConverter.app/Contents/MacOS"),
    ):
        if base.is_dir():
            for hit in sorted(base.rglob("ODAFileConverter*")):
                if hit.is_file() and hit.name in ("ODAFileConverter.exe", "ODAFileConverter"):
                    candidates.append(str(hit))
    for c in candidates:
        p = Path(c)
        if p.is_file():
            return p
    return None


def dwg_to_dxf(path, output, oda_path: str | None = None) -> Path:
    """Convert a ``.dwg`` file to ``.dxf`` using the user's ODA File Converter."""
    converter = find_oda_converter(oda_path)
    if not converter:
        raise core.PdfManagerError(_ODA_MISSING_MSG)
    src = Path(path).resolve()
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zpdf_oda_") as tmp:
        in_dir = Path(tmp) / "in"
        out_dir = Path(tmp) / "out"
        in_dir.mkdir()
        out_dir.mkdir()
        shutil.copy2(src, in_dir / "drawing.dwg")
        cmd = [str(converter), str(in_dir), str(out_dir), "ACAD2018", "DXF", "0", "1", "drawing.dwg"]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except OSError as exc:
            raise core.PdfManagerError(f"Could not run ODA File Converter: {exc}") from None
        if res.returncode != 0:
            raise core.PdfManagerError(f"ODA File Converter failed: {(res.stderr or res.stdout).strip()}")
        produced = list(out_dir.glob("*.dxf"))
        if not produced:
            raise core.PdfManagerError("ODA File Converter did not produce a DXF file.")
        shutil.copy2(produced[0], out)
    return out


def drawing_to_pdf(path, output, layout=None, paper="A3", scale="fit", monochrome=False, oda_path: str | None = None):
    """Convert a ``.dxf`` or ``.dwg`` drawing to a layered, scaled PDF."""
    src = Path(path)
    ext = src.suffix.lower()
    if ext == ".dwg":
        with tempfile.TemporaryDirectory(prefix="zpdf_dwg_") as tmp:
            tmp_dxf = Path(tmp) / f"{src.stem}.dxf"
            dwg_to_dxf(src, tmp_dxf, oda_path=oda_path)
            return dxf_to_pdf(tmp_dxf, output, layout=layout, paper=paper, scale=scale, monochrome=monochrome)
    if ext == ".dxf":
        return dxf_to_pdf(src, output, layout=layout, paper=paper, scale=scale, monochrome=monochrome)
    raise core.PdfManagerError(f"Unsupported drawing format {ext!r} (expected .dxf or .dwg).")
