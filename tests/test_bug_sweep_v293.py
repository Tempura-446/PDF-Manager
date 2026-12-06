# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression tests for the v2.9.3 full-codebase bug sweep."""

from __future__ import annotations

import datetime as dt
import pathlib
import re
import xml.etree.ElementTree as ET

import pytest

from pdfmanager import certsign, core, dxf, fonts, redact, turborender

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
ANDROID_SRC = (
    REPO_ROOT
    / "mobile"
    / "android"
    / "app"
    / "src"
    / "main"
    / "java"
    / "com"
    / "tempura446"
    / "zpdf"
)


def test_redact_has_logging_imported():
    assert hasattr(redact, "logging")
    assert callable(redact.logging.getLogger)


def test_certsign_naive_timestamp_uses_dt_timezone():
    # _format_pdf_date / timestamp helpers must not hit NameError on naive datetimes
    src = (REPO_ROOT / "pdfmanager" / "certsign.py").read_text(encoding="utf-8")
    assert "dt.timezone.utc" in src
    assert re.search(r"(?<!dt\.)\btimezone\.utc\b", src) is None


def test_fonts_parse_to_unicode_handles_odd_hex_and_bfrange_overflow():
    # Odd-length hex in bfchar and huge bfrange should not raise ValueError/OverflowError
    cmap = b"""
    1 beginbfchar
    <0> <0041>
    endbfchar
    1 beginbfrange
    <0001> <0002> <FFFFFFFF>
    endbfrange
    """
    mapping = fonts.parse_to_unicode(cmap)
    assert isinstance(mapping, dict)
    assert hasattr(fonts, "_loaded_lock")


def test_dxf_lazy_import_helper():
    assert callable(dxf._require_ezdxf)
    src = (REPO_ROOT / "pdfmanager" / "dxf.py").read_text(encoding="utf-8")
    # ezdxf must not be imported unconditionally at module top level
    top_lines = "\n".join(src.splitlines()[:25])
    assert "\nimport ezdxf" not in top_lines


def test_turborender_and_universal_use_pdfium_lock():
    tr_src = (REPO_ROOT / "pdfmanager" / "turborender.py").read_text(encoding="utf-8")
    uni_src = (REPO_ROOT / "pdfmanager" / "universal.py").read_text(encoding="utf-8")
    assert "PDFIUM_LOCK" in tr_src
    assert "PDFIUM_LOCK" in uni_src


def test_frontend_js_no_undefined_bytes_or_toast():
    for rname in ("reader.js", "reader-preflight.js", "reader-tools.js", "reader-tts.js", "reader-turbo.js"):
        assert "this._bytes(" not in (REPO_ROOT / "pdfmanager" / "static" / rname).read_text(encoding="utf-8")

    for name in ("settings.js", "tools.js", "bookshelf-ui.js"):
        js = (REPO_ROOT / "pdfmanager" / "static" / name).read_text(encoding="utf-8")
        # No bare toast(...) calls (appToast(...) is fine)
        assert re.search(r"(?<![A-Za-z0-9_$.])toast\s*\(", js) is None, f"bare toast() found in {name}"


def test_pyproject_includes_all_static_assets():
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for pattern in ("static/*.html", "static/*.svg", "static/*.webmanifest"):
        assert pattern in pyproject


def test_windows_admx_valid_xml_and_windows_namespace():
    admx_path = REPO_ROOT / "packaging" / "windows" / "policy" / "ZPDF.admx"
    text = admx_path.read_text(encoding="utf-8")
    ET.fromstring(text)
    assert 'namespace="Microsoft.Policies.Windows"' in text
    assert 'ref="windows:SUPPORTED_Windows10"' in text
    assert 'ref="SUPPORTED_Windows10"' not in text


def test_android_kotlin_bug_sweep_guards():
    main_kt = (ANDROID_SRC / "MainActivity.kt").read_text(encoding="utf-8")
    assert "catch (e: SecurityException)" in main_kt

    paired_kt = (ANDROID_SRC / "PairedComputersStore.kt").read_text(encoding="utf-8")
    assert "requireNotNull(parsePairingPayload(rawUrl))" in paired_kt

    qr_kt = (ANDROID_SRC / "QrPairScannerActivity.kt").read_text(encoding="utf-8")
    assert "@Volatile\n    private var scannerInitialized" in qr_kt
    assert "if (isFinishing || isDestroyed) return@addListener" in qr_kt

    cam_kt = (ANDROID_SRC / "CameraScannerActivity.kt").read_text(encoding="utf-8")
    assert "@Volatile\n    private var missedFrames" in cam_kt
    assert "if (isFinishing || isDestroyed) return@addListener" in cam_kt

    offline_kt = (ANDROID_SRC / "OfflinePdfActivity.kt").read_text(encoding="utf-8") + "\n" + (ANDROID_SRC / "ReaderSheets.kt").read_text(encoding="utf-8")
    assert "p.coerceIn(0, span.length)" in offline_kt
