# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for ZPDF v2.4.0 Mega-Release:
- Instant Trigram Full-Text Search (fast_search.py + /api/search/fast)
- Desktop Standalone Release Selector & SHA-256 Verified Downloader (update.py)
- Desktop <-> Android AirDrop Library Pull, Live Drop Toast & Bookmark Sync (/api/companion/*)
- Android v2.4.0 On-Device OCR, Sticky Notes, Permanent Redaction, Watermark & PNG Export
"""

from __future__ import annotations

import hashlib
import io
import json
import urllib.request
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from pdfmanager import appdata, bookshelf, fast_search, gui, update


def _make_pdf(path: Path, pages: list[str]) -> Path:
    c = canvas.Canvas(str(path))
    for text in pages:
        c.drawString(72, 720, text)
        c.showPage()
    c.save()
    return path


def test_fast_doc_search_index_multiterm_case_and_cache(tmp_path: Path):
    fast_search.clear_cache()
    pdf_path = _make_pdf(
        tmp_path / "manual.pdf",
        [
            "Chapter One: Introduction to ZPDF Offline Studio",
            "Chapter Two: Cryptographic SHA256 Verification and Redaction",
            "Chapter Three: Hybrid Neural Scanner and ZPDF Companion",
        ],
    )

    res = fast_search.search_document(pdf_path, "zpdf companion")
    assert res["page_count"] == 3
    assert res["hit_pages"] == 1
    assert res["hits"][0]["page"] == 3
    assert "Companion" in res["hits"][0]["snippet"]

    # Case-sensitive vs case-insensitive
    res_cs = fast_search.search_document(pdf_path, "ZPDF", case_sensitive=True)
    assert [h["page"] for h in res_cs["hits"]] == [1, 3]
    res_miss = fast_search.search_document(pdf_path, "zpdf", case_sensitive=True)
    assert res_miss["hit_pages"] == 0

    # Short (<3 char) query fallback still works
    res_short = fast_search.search_document(pdf_path, "to")
    assert res_short["hit_pages"] >= 1


def test_select_standalone_asset_per_platform():
    assets = {
        "ZPDF-2.4.0-windows-standalone.zip": "https://example/win.zip",
        "ZPDF-2.4.0-windows-standalone.zip.sha256": "https://example/win.sha",
        "ZPDF-2.4.0-macos.dmg": "https://example/mac.dmg",
        "ZPDF-2.4.0-macos.dmg.sha256": "https://example/mac.sha",
        "zpdf_2.4.0_amd64.deb": "https://example/lin.deb",
        "zpdf_2.4.0_amd64.deb.sha256": "https://example/lin.sha",
    }
    assert update.select_standalone_asset("2.4.0", assets, "win32") == "ZPDF-2.4.0-windows-standalone.zip"
    assert update.select_standalone_asset("2.4.0", assets, "darwin") == "ZPDF-2.4.0-macos.dmg"
    assert update.select_standalone_asset("2.4.0", assets, "linux") == "zpdf_2.4.0_amd64.deb"


def test_download_standalone_release_verifies_sha256(tmp_path: Path, monkeypatch):
    from pdfmanager import relsign

    priv_pem, pub_pem = relsign.generate_keypair()
    payload = b"PK\x03\x04fake-standalone-installer-bytes-v2.4.0"
    digest = hashlib.sha256(payload).hexdigest()
    sha_text = f"{digest}  ZPDF-2.4.0-windows-standalone.zip\n".encode("ascii")
    sig_text = relsign.sign_checksum(sha_text, priv_pem).encode("ascii")

    win_zip_url = "https://github.com/Tempura-446/ZPDF-releases/releases/download/v2.4.0/win.zip"
    win_sha_url = "https://github.com/Tempura-446/ZPDF-releases/releases/download/v2.4.0/win.sha"
    win_sig_url = "https://github.com/Tempura-446/ZPDF-releases/releases/download/v2.4.0/win.sig"
    release_json = json.dumps({
        "tag_name": "v2.4.0",
        "assets": [
            {"name": "ZPDF-2.4.0-windows-standalone.zip", "url": win_zip_url},
            {"name": "ZPDF-2.4.0-windows-standalone.zip.sha256", "url": win_sha_url},
            {"name": "ZPDF-2.4.0-windows-standalone.zip.sig", "url": win_sig_url},
        ],
    }).encode("utf-8")

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url.endswith("/releases/latest"):
            return _FakeResp(release_json)
        if url == win_zip_url:
            return _FakeResp(payload)
        if url == win_sha_url:
            return _FakeResp(sha_text)
        if url == win_sig_url:
            return _FakeResp(sig_text)
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(relsign, "RELEASE_PUBLIC_KEY", pub_pem)
    monkeypatch.setattr(update, "_open", fake_open)
    # Downgrade refusal (2.4.0 < current 2.5.1)
    with pytest.raises(Exception, match="downgrade"):
        update.download_standalone_release(dest_dir=tmp_path / "upd", platform_name="win32")
    res = update.download_standalone_release(dest_dir=tmp_path / "upd", platform_name="win32", allow_downgrade=True)
    assert res["verified"] is True
    assert res["version"] == "2.4.0"
    assert res["sha256"] == digest
    assert Path(res["path"]).read_bytes() == payload


def test_companion_library_bookmark_sync_and_fast_search_http(tmp_path: Path, monkeypatch):
    import threading

    data_dir = tmp_path / "data"
    shelf_dir = tmp_path / "shelf"
    shelf_dir.mkdir()
    monkeypatch.setattr(appdata, "_data_dir", lambda: data_dir)

    book_pdf = _make_pdf(shelf_dir / "Contract_Alpha.pdf", ["Confidential Agreement Page One", "Signature Page Two"])
    shelf_only = _make_pdf(shelf_dir / "Shelf_Book.pdf", ["Bookshelf Download Verification"])
    bookshelf.add_folder(str(shelf_dir))

    server, _ = gui.make_server(port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        fid = server.RequestHandlerClass.opened.add(book_pdf)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        headers = {"X-Pdfm-Token": server.token}

        # 1. /api/companion/library returns both open tab and Bookshelf book
        req = urllib.request.Request(f"{base}/api/companion/library", headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            lib = json.loads(resp.read().decode("utf-8"))
        assert any(f["name"] == "Contract_Alpha.pdf" for f in lib["files"])
        shelf_entry = next(f for f in lib["files"] if f["name"] == "Shelf_Book.pdf")

        # 1b. /api/companion/library/download streams Bookshelf PDF with HTTP 200 (no NameError)
        req_dl = urllib.request.Request(
            f"{base}/api/companion/library/download?id={shelf_entry['id']}",
            headers=headers,
        )
        with urllib.request.urlopen(req_dl, timeout=5) as resp:
            dl_bytes = resp.read()
            assert dl_bytes.startswith(b"%PDF")
            assert "attachment" in (resp.headers.get("Content-Disposition") or "")

        # 1c. /mobile-drop serves text/html (not application/octet-stream)
        with urllib.request.urlopen(f"{base}/mobile-drop", timeout=5) as resp:
            ctype = resp.headers.get("Content-Type") or ""
            assert ctype.startswith("text/html"), f"Expected text/html, got {ctype}"

        # 2. /api/companion/sync merges bookmarks & writes progress to Desktop Bookshelf
        sync_body = json.dumps({
            "items": [{
                "title": "Contract_Alpha.pdf",
                "page": 1,
                "total_pages": 2,
                "favorite": True,
                "bookmarks": [0, 1],
                "updated_at": 9999999999999,
            }]
        }).encode("utf-8")
        req_sync = urllib.request.Request(
            f"{base}/api/companion/sync",
            data=sync_body,
            headers={**headers, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_sync, timeout=5) as resp:
            synced = json.loads(resp.read().decode("utf-8"))
        assert synced["ok"] is True
        entry = next(i for i in synced["items"] if i["title"] == "Contract_Alpha.pdf")
        assert entry["bookmarks"] == [0, 1]
        assert entry["favorite"] is True

        # 3. /api/search/fast returns instant trigram search hits
        search_body = json.dumps({"id": fid, "query": "Signature"}).encode("utf-8")
        req_search = urllib.request.Request(
            f"{base}/api/search/fast",
            data=search_body,
            headers={**headers, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_search, timeout=5) as resp:
            sres = json.loads(resp.read().decode("utf-8"))
        assert sres["hit_pages"] == 1
        assert sres["hits"][0]["page"] == 2
        assert shelf_only.is_file()
    finally:
        server.shutdown()
        server.server_close()


def test_android_v240_ocr_annotations_redaction_watermark_and_airdrop():
    root = Path(__file__).resolve().parent.parent / "mobile" / "android" / "app"
    src = root / "src" / "main" / "java" / "com" / "tempura446" / "zpdf"

    gradle_kts = (root / "build.gradle.kts").read_text(encoding="utf-8")
    proguard = (root / "proguard-rules.pro").read_text(encoding="utf-8")
    ocr_kt = (src / "OfflineOcrEngine.kt").read_text(encoding="utf-8")
    tools_kt = (src / "MobilePdfTools.kt").read_text(encoding="utf-8")
    ink_kt = (src / "InkOverlayView.kt").read_text(encoding="utf-8")
    sync_kt = (src / "CompanionSync.kt").read_text(encoding="utf-8")
    main_kt = "\n".join(
        (src / name).read_text(encoding="utf-8")
        for name in ("MainActivity.kt", "BookshelfAdapter.kt", "AppSettingsSheet.kt", "OfflineToolsSheet.kt", "DesktopHubSheet.kt")
    )
    offline_kt = "\n".join(
        (src / name).read_text(encoding="utf-8")
        for name in ("OfflinePdfActivity.kt", "ZoomPdfImageView.kt", "ReaderAdapters.kt", "ReaderTtsController.kt", "ReaderSheets.kt")
    )

    # Track 1: AirDrop Live Sync
    assert "isAutoBeamScansEnabled" in sync_kt
    assert "/api/companion/library" in sync_kt
    assert "/api/file/" in sync_kt
    assert "/api/open/" not in sync_kt
    assert "zpdf_offline_bookmarks" in sync_kt
    assert "R.string.autosend_on" in main_kt and "R.string.autosend_off" in main_kt
    assert "setAutoBeamScansEnabled" in main_kt

    # Track 2: On-Device ML Kit OCR + Real PDF Sticky Notes
    assert "com.google.mlkit:text-recognition:16.0.1" in gradle_kts
    assert "com.google.mlkit.vision.text.**" in proguard
    assert "ocrPdfToSearchablePdf" in ocr_kt
    assert "RenderingMode.NEITHER" in ocr_kt
    assert "PDAnnotationText" in tools_kt
    assert "stickyNoteMode" in ink_kt
    assert "promptStickyNote" in offline_kt
    assert "OfflineOcrEngine.recognizeBitmap" in offline_kt

    # Track 3: Permanent Black-Box Redaction + Watermark + PNG Export
    assert "flattenRedactedPages" in tools_kt
    assert "fun watermarkPdf(" in tools_kt
    assert "fun exportPageAsImage(" in tools_kt
    assert "redactMode" in ink_kt
    assert "pickOcrPdfLauncher" in main_kt
    assert "pickWatermarkPdfLauncher" in main_kt
    assert "exportPagePngLauncher" in offline_kt

    # v2.5.0 Native QR Code Pairing + Unlimited Multi-Computer Support
    manifest = (root / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
    qr_act_kt = (src / "QrPairScannerActivity.kt").read_text(encoding="utf-8")
    store_kt = (src / "PairedComputersStore.kt").read_text(encoding="utf-8")
    assert "com.google.mlkit:barcode-scanning:17.3.0" in gradle_kts
    assert "com.google.mlkit.vision.barcode.**" in proguard
    assert "QrPairScannerActivity" in manifest
    assert "BarcodeScanning.getClient" in qr_act_kt
    assert "parsePairingPayload" in store_kt
    assert "PairedComputersStore.upsert" in main_kt
    assert "R.string.scan_code" in main_kt and "launchQrPairScanner" in main_kt
    assert "R.string.hub_computers" in main_kt

    # v2.5.1 Bug-Squash Hardening regressions
    assert "PairedComputersStore.getActive" in offline_kt
    assert "HorizontalScrollView" in offline_kt
    assert "setChunkedStreamingMode" in sync_kt
    assert "webView.destroy()" in main_kt

