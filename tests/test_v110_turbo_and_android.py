# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for v1.1.0 Turbo Native C++ PDFium Render & Android Standalone Offline Reader."""
from __future__ import annotations

import threading
import urllib.request
from pathlib import Path

from reportlab.pdfgen import canvas

from pdfmanager import gui, turborender

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "pdfmanager" / "static"


def _make_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path))
    c.drawString(72, 750, "Page 1 — CAD Blueprint Sheet A-101")
    c.showPage()
    c.drawString(72, 750, "Page 2 — Electrical Schedule")
    c.showPage()
    c.save()
    return path


def _start_server():
    server, _ = gui.make_server(port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", server.token


def test_turborender_webp_png_and_lru_cache(tmp_path):
    turborender.clear_cache()
    pdf = _make_pdf(tmp_path / "sheet.pdf")

    raw_w, mime_w, w, h, total = turborender.render_page(pdf, 1, dpi=100, fmt="webp")
    assert mime_w == "image/webp"
    assert raw_w[:4] == b"RIFF"
    assert w > 0 and h > 0 and total == 2

    st = turborender.cache_stats()
    assert st["entries"] == 1
    assert st["bytes"] == len(raw_w)

    # Cache hit returns identical bytes
    raw_w2, *_ = turborender.render_page(pdf, 1, dpi=100, fmt="webp")
    assert raw_w2 is raw_w

    # PNG format also works
    raw_p, mime_p, *_ = turborender.render_page(pdf, 2, dpi=100, fmt="png")
    assert mime_p == "image/png"
    assert raw_p[:8] == b"\x89PNG\r\n\x1a\n"
    turborender.clear_cache()
    assert turborender.cache_stats()["entries"] == 0


def test_turborender_http_endpoint(tmp_path):
    pdf = _make_pdf(tmp_path / "drawing.pdf")
    server, base, tok = _start_server()
    try:
        fid = server.RequestHandlerClass.opened.add(pdf)
        req = urllib.request.Request(
            f"{base}/api/render/page?id={fid}&page=2&dpi=120&fmt=webp",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            pcount = resp.headers.get("X-Pdfm-Page-Count", "")
        assert ctype == "image/webp"
        assert raw[:4] == b"RIFF"
        assert pcount == "2"
    finally:
        server.shutdown()
        server.server_close()


def test_v110_frontend_and_android_wiring():
    reader_js = (STATIC / "reader.js").read_text(encoding="utf-8")
    render_js = (STATIC / "reader-render.js").read_text(encoding="utf-8")
    pdfjs_js = (STATIC / "pdfjs.js").read_text(encoding="utf-8")

    assert "toggleTurboMode" in reader_js
    assert "/api/render/page" in reader_js
    assert "closeTurboMode" in render_js
    assert "enableHWA: true" in pdfjs_js

    android_dir = ROOT / "mobile" / "android" / "app" / "src" / "main"
    offline_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "OfflinePdfActivity.kt").read_text(encoding="utf-8")
    main_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "MainActivity.kt").read_text(encoding="utf-8")
    manifest = (android_dir / "AndroidManifest.xml").read_text(encoding="utf-8")

    assert "PdfRenderer" in offline_kt
    assert "ScaleGestureDetector" in offline_kt
    assert "openOfflineReader" in main_kt
    assert "OfflinePdfActivity" in manifest
