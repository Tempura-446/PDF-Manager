# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for v1.1.0–v1.1.1 Turbo Native C++ PDFium Render Engine 2.0 & Android Offline Reader."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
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
    c.drawString(72, 750, "Page 2 — Electrical Schedule Panel B")
    c.showPage()
    c.drawString(72, 750, "Page 3 — Plumbing Riser Diagram")
    c.showPage()
    c.save()
    return path


def _start_server():
    server, _ = gui.make_server(port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", server.token


def test_turborender_webp_png_doc_pool_and_rotation(tmp_path):
    turborender.clear_cache()
    pdf = _make_pdf(tmp_path / "sheet.pdf")

    info1 = turborender.render_page_info(pdf, 1, dpi=100, fmt="webp")
    assert info1["mime"] == "image/webp"
    assert info1["bytes"][:4] == b"RIFF"
    assert info1["width"] > 0 and info1["height"] > 0 and info1["total_pages"] == 3
    assert info1["cache_hit"] is False
    assert info1["etag"].startswith('"')

    st = turborender.cache_stats()
    assert st["entries"] == 1
    assert st["bytes"] == len(info1["bytes"])
    assert st["open_docs"] == 1

    # Cache hit returns identical bytes with cache_hit=True
    info2 = turborender.render_page_info(pdf, 1, dpi=100, fmt="webp")
    assert info2["cache_hit"] is True
    assert info2["bytes"] is info1["bytes"]

    # Rotation 90 swaps portrait width & height natively in C++
    rot_raw, _, rw, rh, _ = turborender.render_page(pdf, 1, dpi=100, fmt="webp", rotation=90)
    assert rot_raw[:4] == b"RIFF"
    assert rw == info1["height"] and rh == info1["width"]

    # PNG format also works
    raw_p, mime_p, *_ = turborender.render_page(pdf, 2, dpi=100, fmt="png")
    assert mime_p == "image/png"
    assert raw_p[:8] == b"\x89PNG\r\n\x1a\n"

    turborender.clear_cache()
    st_after = turborender.cache_stats()
    assert st_after["entries"] == 0
    assert st_after["open_docs"] == 0


def test_turborender_background_prefetch_and_cpp_text_search(tmp_path):
    turborender.clear_cache()
    pdf = _make_pdf(tmp_path / "prefetch.pdf")

    queued = turborender.prefetch_neighbors(pdf, 1, total_pages=3, dpi=100, fmt="webp")
    assert queued >= 1
    # Wait briefly for daemon worker to warm page 2
    deadline = time.monotonic() + 5.0
    hit = False
    while time.monotonic() < deadline:
        st = turborender.cache_stats()
        if st["entries"] >= 2:
            hit = True
            break
        time.sleep(0.03)
    assert hit, "background prefetch worker did not warm neighbor pages"
    info_p2 = turborender.render_page_info(pdf, 2, dpi=100, fmt="webp")
    assert info_p2["cache_hit"] is True

    # Native C++ text extraction & Find-in-Page highlight boxes
    txt = turborender.extract_page_text(pdf, 1)
    assert txt["page"] == 1 and txt["total_pages"] == 3
    assert "CAD Blueprint" in txt["text"]

    found = turborender.search_page_text(pdf, 1, "Blueprint", rotation=0)
    assert found["count"] >= 1
    box = found["matches"][0]
    assert 0.0 <= box["x"] < 1.0 and 0.0 <= box["y"] < 1.0
    assert box["w"] > 0 and box["h"] > 0

    found_rot = turborender.search_page_text(pdf, 1, "Blueprint", rotation=90)
    assert found_rot["count"] >= 1
    rbox = found_rot["matches"][0]
    assert 0.0 <= rbox["x"] < 1.0 and 0.0 <= rbox["y"] < 1.0

    turborender.clear_cache()


def test_turborender_http_endpoints_etag_and_text(tmp_path):
    turborender.clear_cache()
    pdf = _make_pdf(tmp_path / "drawing.pdf")
    server, base, tok = _start_server()
    try:
        fid = server.RequestHandlerClass.opened.add(pdf)
        req = urllib.request.Request(
            f"{base}/api/render/page?id={fid}&page=2&dpi=120&fmt=webp&rotation=0",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            pcount = resp.headers.get("X-Pdfm-Page-Count", "")
            etag = resp.headers.get("ETag", "")
            render_ms = resp.headers.get("X-Pdfm-Render-Ms", "")
            cache_hdr = resp.headers.get("X-Pdfm-Cache", "")
        assert ctype == "image/webp"
        assert raw[:4] == b"RIFF"
        assert pcount == "3"
        assert etag.startswith('"')
        assert float(render_ms) >= 0.0
        assert cache_hdr in ("HIT", "MISS")

        # Conditional GET with matching ETag returns 304 Not Modified
        req_304 = urllib.request.Request(
            f"{base}/api/render/page?id={fid}&page=2&dpi=120&fmt=webp&rotation=0",
            headers={"X-Pdfm-Token": tok, "If-None-Match": etag},
        )
        got_304 = False
        try:
            urllib.request.urlopen(req_304, timeout=10)
        except urllib.error.HTTPError as exc:
            got_304 = exc.code == 304
        assert got_304

        # /api/render/text (plain extraction)
        req_txt = urllib.request.Request(
            f"{base}/api/render/text?id={fid}&page=2",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req_txt, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        assert "Electrical Schedule" in payload["text"]

        # /api/render/text?q=... (C++ Find-in-Page highlight boxes)
        req_find = urllib.request.Request(
            f"{base}/api/render/text?id={fid}&page=2&q=Electrical",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req_find, timeout=10) as resp:
            fpayload = json.loads(resp.read().decode("utf-8"))
        assert fpayload["count"] >= 1
        assert fpayload["matches"][0]["w"] > 0

        # /api/render/find (cross-page C++ search forward + backward wrap)
        req_next = urllib.request.Request(
            f"{base}/api/render/find?id={fid}&page=1&q=Plumbing&dir=1",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req_next, timeout=10) as resp:
            npayload = json.loads(resp.read().decode("utf-8"))
        assert npayload["found"] is True and npayload["page"] == 3

        req_prev = urllib.request.Request(
            f"{base}/api/render/find?id={fid}&page=1&q=Plumbing&dir=-1",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req_prev, timeout=10) as resp:
            ppayload = json.loads(resp.read().decode("utf-8"))
        assert ppayload["found"] is True and ppayload["page"] == 3

        # POST /api/text/rescue-ocr (single-region 240 DPI C++ crop + offline OCR)
        req_ocr = urllib.request.Request(
            f"{base}/api/text/rescue-ocr",
            data=json.dumps({"id": fid, "page": 1, "rect": [50, 720, 400, 770]}).encode("utf-8"),
            headers={"X-Pdfm-Token": tok, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_ocr, timeout=15) as resp:
            opayload = json.loads(resp.read().decode("utf-8"))
        assert opayload["page"] == 1 and opayload["width"] > 0 and opayload["height"] > 0

        # Idle memory trimmer closes pooled doc handles
        trim = turborender.trim_idle(force=True)
        assert trim["trimmed"] is True
        assert trim["open_docs"] == 0
    finally:
        server.shutdown()
        server.server_close()
        turborender.clear_cache()


def test_v110_frontend_and_android_wiring():
    reader_js = (STATIC / "reader.js").read_text(encoding="utf-8") + "\n" + (STATIC / "reader-turbo.js").read_text(encoding="utf-8")
    render_js = (STATIC / "reader-render.js").read_text(encoding="utf-8")
    pdfjs_js = (STATIC / "pdfjs.js").read_text(encoding="utf-8")

    for sym in (
        "toggleTurboMode",
        "/api/render/page",
        "/api/render/text",
        "/api/render/find",
        "_searchTurboPage",
        "_findTurboNextPage",
        "_copyTurboPageText",
        "_setTurboZoom",
        "_rotateTurbo",
        "_toggleTurboNight",
        "_effectiveTurboDpi",
    ):
        assert sym in reader_js, f"Missing {sym} in reader.js"
    assert "closeTurboMode" in render_js
    assert "enableHWA: false" in pdfjs_js
    assert "maxImageSize" in pdfjs_js
    assert "VIEWER_MEMORY_OPTIONS" in pdfjs_js

    android_dir = ROOT / "mobile" / "android" / "app" / "src" / "main"
    zpdf_pkg = android_dir / "java" / "com" / "tempura446" / "zpdf"
    offline_kt = "\n".join(
        (zpdf_pkg / name).read_text(encoding="utf-8")
        for name in ("OfflinePdfActivity.kt", "ZoomPdfImageView.kt", "ReaderAdapters.kt", "ReaderTtsController.kt", "ReaderSheets.kt")
    )
    main_kt = "\n".join(
        (zpdf_pkg / name).read_text(encoding="utf-8")
        for name in ("MainActivity.kt", "BookshelfAdapter.kt", "AppSettingsSheet.kt", "OfflineToolsSheet.kt", "DesktopHubSheet.kt")
    )
    engine_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "DocumentEngine.kt").read_text(encoding="utf-8")
    store_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "RecentDocsStore.kt").read_text(encoding="utf-8")
    tools_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "MobilePdfTools.kt").read_text(encoding="utf-8")
    ink_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "InkOverlayView.kt").read_text(encoding="utf-8")
    manifest = (android_dir / "AndroidManifest.xml").read_text(encoding="utf-8")

    assert "PdfRenderer" in engine_kt
    assert "PDFTextStripper" in engine_kt
    assert "PdfPasswordRequiredException" in engine_kt
    assert "getTableOfContents" in engine_kt
    assert "searchText" in engine_kt
    assert "burnInkAnnotations" in tools_kt
    assert "mergePdfs" in tools_kt
    assert "extractPages" in tools_kt
    assert "imagesToPdf" in tools_kt
    assert "InkOverlayView" in ink_kt
    assert "FileProvider" in manifest
    assert (android_dir / "res" / "xml" / "file_paths.xml").is_file()
    assert "CbzOfflineDocument" in engine_kt
    assert "TextOfflineDocument" in engine_kt
    assert "PageBitmapCache" in engine_kt
    assert "autoCropWhiteMargins" in engine_kt
    assert "RecentDocsStore" in store_kt
    assert "saveThumbnail" in store_kt

    assert "ScaleGestureDetector" in offline_kt
    assert "onFling" in offline_kt
    assert "clampTranslation" in offline_kt
    assert "BottomSheetDialog" in offline_kt
    assert "GridLayoutManager" in offline_kt
    assert "showSearchSheet" in offline_kt
    assert "showTocSheet" in offline_kt
    assert "showPageTextSheet" in offline_kt
    assert "promptPdfPassword" in offline_kt
    assert "zpdf_offline_pos" in offline_kt
    assert "zpdf_offline_bookmarks" in offline_kt
    assert "SeekBar" in offline_kt
    assert "Sepia" in offline_kt
    assert "AMOLED" in offline_kt
    assert "openOfflineReader" in main_kt
    assert "showHomeScreen(" in main_kt
    assert "probeAndConnect(" in main_kt
    assert "CONNECT_PROBE_TIMEOUT_MS" in main_kt
    assert "BookshelfAdapter" in main_kt
    assert "takePersistableUriPermission" in main_kt
    assert "OfflinePdfActivity" in manifest
    assert 'android:theme="@style/Theme.ZPDF"' in manifest
    assert 'android:icon="@mipmap/ic_launcher"' in manifest
    assert 'android:roundIcon="@mipmap/ic_launcher_round"' in manifest

    res_dir = android_dir / "res"
    assert (res_dir / "values" / "themes.xml").is_file()
    assert (res_dir / "drawable" / "ic_launcher_background.xml").is_file()
    assert (android_dir / "java" / "com" / "tempura446" / "zpdf" / "UiTokens.kt").is_file()
    updater_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "UpdateChecker.kt").read_text(encoding="utf-8")
    assert "ZPDF-releases/releases/latest" in updater_kt
    assert "isNewerVersion" in updater_kt
    assert "clearAppCache" in updater_kt
    assert "showAppSettingsSheet" in main_kt
    assert "renderUpdateBanner" in main_kt
    for icon_name in (
        "ic_zpdf_back.xml",
        "ic_zpdf_search.xml",
        "ic_zpdf_grid.xml",
        "ic_zpdf_star_outline.xml",
        "ic_zpdf_star_filled.xml",
        "ic_zpdf_settings.xml",
        "ic_zpdf_toc.xml",
        "ic_zpdf_text.xml",
        "ic_zpdf_share.xml",
        "ic_zpdf_edit.xml",
        "ic_zpdf_tools.xml",
    ):
        assert (res_dir / "drawable" / icon_name).is_file(), f"Missing vector icon {icon_name}"
    assert (res_dir / "mipmap-anydpi-v26" / "ic_launcher.xml").is_file()
    assert (res_dir / "mipmap-anydpi-v26" / "ic_launcher_round.xml").is_file()
    for bucket in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
        for fname in ("ic_launcher.png", "ic_launcher_round.png", "ic_launcher_foreground.png"):
            p = res_dir / f"mipmap-{bucket}" / fname
            assert p.is_file() and p.stat().st_size > 100, f"Missing/empty Android icon: {p}"

    # v1.9.0 Acrobat-Killer Companion Suite assertions
    companion_kt = (android_dir / "java" / "com" / "tempura446" / "zpdf" / "CompanionSync.kt").read_text(encoding="utf-8")
    assert "discoverDesktops" in companion_kt
    assert "fetchDesktopFiles" in companion_kt
    assert "pullDesktopFile" in companion_kt
    assert "sendFileToDesktop" in companion_kt
    assert "showDesktopHubSheet" in main_kt
    assert "sendUriToDesktop" in main_kt
    assert "TextStamp" in tools_kt
    assert "organizePages" in tools_kt
    assert "PdfLabel(pd, typed)" in tools_kt  # (draws every letter: see PdfLabel.kt)
    assert "textStampMode" in ink_kt
    assert "promptTextStamp" in offline_kt
    assert "TextToSpeech" in offline_kt
    assert "toggleReadAloud" in offline_kt
    assert "saveOrganizedLauncher" in offline_kt
    assert "sendCurrentDocToDesktop" in offline_kt


def test_v190_lan_discovery_beacon_udp():
    """Verify LanDiscoveryBeacon responds to UDP discovery probes without leaking any auth token."""
    import socket
    from pdfmanager.lan_beacon import LanDiscoveryBeacon, PROBE_MAGIC

    beacon = LanDiscoveryBeacon(http_port=8765, lan_ip="192.168.1.42", port=0)
    assert beacon.start() is True
    try:
        bound_port = beacon._sock.getsockname()[1]
        assert bound_port > 0
        cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cli.settimeout(2.0)
        try:
            cli.sendto(PROBE_MAGIC, ("127.0.0.1", bound_port))
            data, _ = cli.recvfrom(1024)
            payload = json.loads(data.decode("utf-8"))
            assert payload["service"] == "zpdf"
            assert payload["ip"] == "192.168.1.42"
            assert payload["port"] == 8765
            assert payload["version"]
            assert "token" not in payload
        finally:
            cli.close()
    finally:
        beacon.stop()


def test_v200_viewport_tiling_companion_sync_and_android(tmp_path):
    """Verify v2.0.0 Desktop viewport tiling (up to 600 DPI), /api/companion/sync round-trip, and Android v2.0.0 engine."""
    pdf_path = tmp_path / "tile_test.pdf"
    _make_pdf(pdf_path)

    # 1. Desktop C++ viewport tile rendering (clip=[0.0, 0.0, 0.5, 0.5] at 300 DPI)
    full = turborender.render_page_info(pdf_path, 1, dpi=150, fmt="webp", pool=False)
    tile = turborender.render_page_info(pdf_path, 1, dpi=300, fmt="webp", pool=False, clip=(0.0, 0.0, 0.5, 0.5))
    assert tile["bytes"][:4] == b"RIFF"
    assert tile["width"] > 0 and tile["height"] > 0
    # Half-page at 2x DPI should be roughly same pixel width as full page at 1x DPI
    assert abs(tile["width"] - full["width"]) <= 6

    # 2. Live /api/companion/sync GET/POST two-way reading progress round-trip
    server, url = gui.make_server()
    base, tok = url.split("#token=")
    base = base.rstrip("/")
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        payload = json.dumps({
            "items": [
                {"title": "Blueprint.pdf", "page": 14, "total_pages": 40, "favorite": True, "updated_at": 1700000000}
            ]
        }).encode("utf-8")
        req_post = urllib.request.Request(
            f"{base}/api/companion/sync",
            data=payload,
            headers={"X-Pdfm-Token": tok, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_post, timeout=10) as resp:
            post_res = json.loads(resp.read().decode("utf-8"))
        assert post_res["ok"] is True
        assert any(i["title"] == "Blueprint.pdf" and i["page"] == 14 for i in post_res["items"])

        req_get = urllib.request.Request(
            f"{base}/api/companion/sync",
            headers={"X-Pdfm-Token": tok},
        )
        with urllib.request.urlopen(req_get, timeout=10) as resp:
            get_res = json.loads(resp.read().decode("utf-8"))
        assert any(i["title"] == "Blueprint.pdf" and i["favorite"] is True for i in get_res["items"])
    finally:
        server.shutdown()
        server.server_close()

    # 3. Android v2.0.0 engine & build optimizations
    android_root = ROOT / "mobile" / "android" / "app"
    gradle_kts = (android_root / "build.gradle.kts").read_text(encoding="utf-8")
    assert "isMinifyEnabled = true" in gradle_kts
    assert "isShrinkResources = true" in gradle_kts
    assert (android_root / "proguard-rules.pro").is_file()

    src_dir = android_root / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"
    engine_kt = (src_dir / "DocumentEngine.kt").read_text(encoding="utf-8")
    tools_kt = (src_dir / "MobilePdfTools.kt").read_text(encoding="utf-8")
    sig_kt = (src_dir / "SignatureStore.kt").read_text(encoding="utf-8")
    sync_kt = (src_dir / "CompanionSync.kt").read_text(encoding="utf-8")
    main_kt = (src_dir / "MainActivity.kt").read_text(encoding="utf-8")
    offline_kt = (src_dir / "OfflinePdfActivity.kt").read_text(encoding="utf-8")
    manifest = (android_root / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")

    assert "EpubOfflineDocument" in engine_kt
    assert "DocxOfflineDocument" in engine_kt
    assert "inspectFormFields" in tools_kt
    assert "fillFormFields" in tools_kt
    assert "compressPdf" in tools_kt
    assert "protectPdf" in tools_kt
    assert "StandardProtectionPolicy" in tools_kt
    assert "SavedSignature" in sig_kt
    assert "syncReadingProgress" in sync_kt
    assert "tryHandlePairDeepLink" in main_kt
    assert "pickCompressPdfLauncher" in main_kt
    assert "pickProtectPdfLauncher" in main_kt
    assert "showFormFillSheet" in offline_kt
    assert "showSignatureLibrarySheet" in offline_kt
    assert 'android:scheme="zpdf"' in manifest

    # v2.1.0 Pro Live Document Scanner (CameraX + auto-edge + auto-snap + perspective dewarp)
    assert "camera-camera2" in gradle_kts
    assert "CameraScannerActivity" in manifest
    assert "android.permission.CAMERA" in manifest
    scanner_engine_kt = (src_dir / "DocumentScannerEngine.kt").read_text(encoding="utf-8")
    scanner_act_kt = (src_dir / "CameraScannerActivity.kt").read_text(encoding="utf-8")
    assert "detectQuadFromLuma" in scanner_engine_kt
    assert "perspectiveDewarp" in scanner_engine_kt
    assert "setPolyToPoly" in scanner_engine_kt
    assert "BW_DOCUMENT" in scanner_engine_kt
    assert "ProcessCameraProvider" in scanner_act_kt
    assert "InteractiveQuadCropView" in scanner_act_kt
    assert "Auto-Snap" in scanner_act_kt
    assert "CameraScannerActivity.launch" in main_kt

    # v2.2.0 Hybrid Neural (ML Kit) + Flawless Built-In CameraX Scanner
    assert "play-services-mlkit-document-scanner" in gradle_kts
    assert "GmsDocumentScanning" in main_kt
    assert "launchNeuralDocumentScanner" in main_kt
    assert "removeShadowsIlluminationNorm" in scanner_engine_kt
    assert "bestComponent" in scanner_engine_kt
    assert "FocusMeteringAction" in scanner_act_kt
    assert "loupeClip" in scanner_act_kt
    assert "showFocusRing" in scanner_act_kt

    # v2.3.0 Permanent Release Signing + True In-App APK Installer
    build_wf = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build-app.yml").read_text(encoding="utf-8")
    updater_kt = (src_dir / "UpdateChecker.kt").read_text(encoding="utf-8")
    assert "signingConfigs" in gradle_kts
    assert "ANDROID_KEYSTORE_PATH" in gradle_kts
    assert "assembleRelease" in build_wf
    assert "ANDROID_KEYSTORE_B64" in build_wf
    assert "app-release.apk" in build_wf
    assert "android.permission.REQUEST_INSTALL_PACKAGES" in manifest
    assert "fun downloadApk(" in updater_kt
    assert "downloadAndInstallUpdate" in main_kt
    assert "launchApkInstaller" in main_kt
    assert "application/vnd.android.package-archive" in main_kt
