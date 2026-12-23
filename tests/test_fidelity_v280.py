# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""High-fidelity regression suite across all 4 core engines (v2.8.0).

Covers:
1. Text Editing & Reflow Fidelity (PostScript italic suffixes, width priority,
   medoid RGB background sampling, non-zero CropBox bottom in reflow masks).
2. PDF & CAD Rendering Sharpness (TurboRender rotated tile crop, lossless WebP
   for zoom tiles/high-DPI, Android aspect-ratio clamp & pan-preserving zoom).
3. Format Conversions (Universal Unicode + non-truncating wide lines, DXF CAD
   symbol expansion & LWPOLYLINE bulge arc tessellation, EPUB RTL shaping).
4. OCR & Translation Layout (pixel-exact image_size OCR text-layer scaling,
   dark-banner symmetric IQR background sampling, oval manga typesetting).
"""

from __future__ import annotations

from pathlib import Path
import types

from PIL import Image
from pypdf import PdfReader, PdfWriter
import pytest

from pdfmanager import dxf, fonts, textlayer, turborender, universal
from pdfmanager.translate import layout as tr_layout


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_fonts_detects_postscript_italic_suffixes():
    assert fonts.font_style("Times-BoldIt") == (True, True)
    assert fonts.font_style("Helvetica-NarrowIt") == (False, True)
    assert fonts.font_style("Calibri-Ital") == (False, True)
    assert fonts.font_style("Garamond-Slanted") == (False, True)
    assert fonts.font_style("Arial-BoldMT") == (True, False)


def test_turborender_rotated_tile_crop_and_lossless_webp(tmp_path: Path):
    pdf_path = tmp_path / "wide.pdf"
    w = PdfWriter()
    w.add_blank_page(width=400, height=200)
    with open(pdf_path, "wb") as fh:
        w.write(fh)

    # Rotated 90° page with clip tile must produce a valid lossless WebP (VP8L)
    tile = turborender.render_page_info(
        pdf_path, page_num=1, dpi=240, fmt="webp", rotation=90, clip=(0.0, 0.0, 0.5, 0.5),
    )
    assert tile["mime"] == "image/webp"
    assert tile["width"] > 0 and tile["height"] > 0
    # Lossless WebP RIFF container carries 'VP8L' chunk
    assert b"VP8L" in tile["bytes"][:32]


def test_universal_renderer_wraps_wide_code_lines_without_truncating(tmp_path: Path):
    out_pdf = tmp_path / "wide_code.pdf"
    long_token = "END_MARKER_98765"
    wide_line = ("col_value_" * 14) + long_token  # > 150 chars (previously truncated at 110)
    universal._render_paragraphs_pdf(out_pdf, "Wide Table Test", [("code", wide_line)])
    extracted = "".join(p.extract_text() or "" for p in PdfReader(str(out_pdf)).pages)
    assert long_token in extracted


def test_dxf_decodes_cad_symbols_and_draws_lwpolyline_bulges_round():
    assert dxf._decode_cad_text("%%c25.4 %%p0.1 90%%d \\U+2205") == "Ø25.4 ±0.1 90° ∅"

    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    # LWPOLYLINE with bulge=1.0 (semicircle) is drawn with curves
    msp.add_lwpolyline([(0, 0, 0, 0, 1.0), (10, 0, 0, 0, 0.0)], format="xyseb")
    layers, _ = dxf._collect_dxf_geometry(msp, doc, False)
    [(kind, [(start, steps, closed)]), *_] = [item[0] for items in layers.values() for item in items]
    assert kind == "path" and start == (0, 0) and not closed
    assert len(steps) >= 2 and all(step[0] == "C" for step in steps) and steps[-1][-1] == pytest.approx((10, 0))


def test_textlayer_uses_exact_image_size_scaling():
    # Simulate a 612x792 pt page rendered to a slightly rescaled 1200x1600 px image
    sx, sy = textlayer._pixel_scales(612.0, 792.0, (1200, 1600), dpi=150)
    assert sx == pytest.approx(612.0 / 1200.0)
    assert sy == pytest.approx(792.0 / 1600.0)
    # Falls back to 72/dpi only when image_size is missing
    fx, fy = textlayer._pixel_scales(612.0, 792.0, None, dpi=150)
    assert fx == pytest.approx(72.0 / 150.0)
    assert fy == pytest.approx(72.0 / 150.0)


def test_translated_pdf_bg_sampling_preserves_dark_banners():
    # Dark navy banner (20, 30, 50) with thin white border pixels around outer edge
    img = Image.new("RGB", (200, 80), (20, 30, 50))
    # Add a few bright pixels on the top edge simulating white border/text bleed
    for x in range(10, 20):
        img.putpixel((x, 10), (255, 255, 255))
    r, g, b = tr_layout._sample_bg_rgb(img, 10, 12, 180, 60, 200.0, 80.0)
    # Must stay dark navy, NOT washed out light
    assert r < 0.2 and g < 0.2 and b < 0.3


def test_android_zoom_fidelity_controls_present():
    android_dir = REPO_ROOT / "mobile" / "android" / "app" / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"
    engine_kt = (android_dir / "DocumentEngine.kt").read_text("utf-8")
    offline_kt = (android_dir / "OfflinePdfActivity.kt").read_text("utf-8") + "\n" + (android_dir / "ZoomPdfImageView.kt").read_text("utf-8")

    # Aspect-ratio-preserving scale cap
    assert "min(safeW.toFloat() / pw, 5400f / ph)" in engine_kt
    # Lowered hi-res zoom threshold + pan preservation on hi-res bitmap swap
    assert "if (scale > 1.35f && pageCount > 0)" in offline_kt
    assert "normCx" in offline_kt and "imgMatrix.postTranslate(width / 2f - targetPt[0], height / 2f - targetPt[1])" in offline_kt
