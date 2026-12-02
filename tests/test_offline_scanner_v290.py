# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression guards for the v2.9.0 60 FPS Silky Offline Android Scanner upgrade."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ANDROID_SRC = ROOT / "mobile" / "android" / "app" / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"
CAMERA_ACTIVITY = ANDROID_SRC / "CameraScannerActivity.kt"
SCANNER_ENGINE = ANDROID_SRC / "DocumentScannerEngine.kt"


def test_overlay_uses_display_synced_interpolation_and_hysteresis():
    src = CAMERA_ACTIVITY.read_text(encoding="utf-8")
    # 60/120 FPS display-synced postOnAnimation interpolation
    assert "postOnAnimation(" in src
    assert "displayedQuad" in src and "targetQuad" in src
    assert "displayedAlpha" in src and "targetAlpha" in src
    # 4-frame miss hysteresis prevents single-frame flicker
    assert "missedFrames <= 4" in src
    # Time-based auto-snap hold (650ms)
    assert "AUTO_SNAP_HOLD_MS = 650L" in src


def test_analysis_uses_640x480_zero_alloc_bytebuffer():
    cam_src = CAMERA_ACTIVITY.read_text(encoding="utf-8")
    eng_src = SCANNER_ENGINE.read_text(encoding="utf-8")
    assert "Size(640, 480)" in cam_src
    assert "ResolutionSelector.Builder()" in cam_src
    assert "detectQuadFromLumaBuffer(" in cam_src
    # Zero-alloc reusable ThreadLocal scratch buffers + 3x3 Gaussian blur + morphological closing
    assert "ThreadLocal<GridScratch>" in eng_src
    assert "detectQuadFromLumaBuffer(" in eng_src
    assert "val dilated = scratch.dilated" in eng_src
    assert "val closed = scratch.closed" in eng_src


def test_capture_is_in_memory_with_shutter_flash_and_async_review_filters():
    src = CAMERA_ACTIVITY.read_text(encoding="utf-8")
    # In-memory capture (no temp raw_scan_*.jpg disk round-trip)
    assert "OnImageCapturedCallback()" in src
    assert "decodeUprightBitmapFromBytes(" in src
    assert "raw_scan_" not in src
    # Instant shutter flash + viewfinder freeze + haptics
    assert "shutterFlashView" in src
    assert "captureFreezeView" in src
    assert "HapticFeedbackConstants" in src
    # Non-blocking async filter preview generation with generation token
    assert "applyFilterAsync(" in src
    assert "filterRequestGen" in src
    # Convexity constraint on manual corner drag
    assert "DocumentQuad.isPolygonConvex(" in src


def test_oriented_hough_white_on_white_accuracy_and_fov_alignment():
    cam_src = CAMERA_ACTIVITY.read_text(encoding="utf-8")
    eng_src = SCANNER_ENGINE.read_text(encoding="utf-8")
    # Consistent 4:3 FOV alignment across Preview, ImageCapture, and ImageAnalysis
    assert "RATIO_4_3_FALLBACK_AUTO_STRATEGY" in cam_src
    # Oriented-Edge NMS + Oriented Hough 4-Line Intersection + Sub-Pixel PCA Refinement
    assert "detectQuadByOrientedHough(" in eng_src
    assert "refineLinePca(" in eng_src
    assert "scoreSegment(" in eng_src
    assert "cornersLookRectangular(" in eng_src
    # White-on-white cap prevents heavy black text from drowning out faint paper edges
    assert "max(12, min(40, p82Bin shl 2))" in eng_src


def test_mobile_pdf_tools_decode_downsampled_does_not_elvis_on_bounds_null():
    tools_src = (ANDROID_SRC / "MobilePdfTools.kt").read_text(encoding="utf-8")
    # Regression guard: BitmapFactory.decodeStream(..., inJustDecodeBounds=true) ALWAYS returns null,
    # so chaining `?.use { BitmapFactory.decodeStream(...) } ?: return null` breaks all image-to-PDF saves.
    assert "val boundsStream = context.contentResolver.openInputStream(uri) ?: return null" in tools_src
    assert "if (opts.outWidth <= 0 || opts.outHeight <= 0) return null" in tools_src


def test_hybrid_bright_paper_primary_and_ink_masked_white_on_white():
    eng_src = SCANNER_ENGINE.read_text(encoding="utf-8")
    # Distinct-contrast scenes run bright-paper segmentation FIRST using borderMedian & centerP75
    assert "val isBrightPaper = (centerP75 - borderMedian) >= 18" in eng_src
    assert eng_src.index("detectQuadByConnectedComponent(scratch, w, h, borderMedian, centerP75)") < eng_src.index("return detectQuadByOrientedHough(")
    # White-on-white scenes mask out dark printed ink before Hough voting
    assert "val inkDilated = scratch.inkDilated" in eng_src
    assert "if (inkDilated[idx]) continue" in eng_src



