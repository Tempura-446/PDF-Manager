# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Regression tests for WebView2/PDF.js RAM limits and resilient update fetching."""

from __future__ import annotations

import http.client
import io
import json
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import Message
from pathlib import Path

import pytest
from pypdf import PdfWriter

from pdfmanager import applog, errors as core, gui, policy, turborender, update

ROOT = Path(__file__).resolve().parent.parent


class _Resp(io.BytesIO):
    def __init__(self, payload: bytes, *, headers: dict[str, str] | None = None, url: str = "") -> None:
        super().__init__(payload)
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self._url = url
        self.status = 200

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def test_pdfjs_and_viewer_memory_controls() -> None:
    static = ROOT / "pdfmanager" / "static"
    pdfjs_js = (static / "pdfjs.js").read_text(encoding="utf-8")
    render_js = (static / "reader-render.js").read_text(encoding="utf-8")
    split_js = (static / "splitview.js").read_text(encoding="utf-8")
    nav_js = (static / "reader-nav.js").read_text(encoding="utf-8")
    overlay_js = (static / "overlay.js").read_text(encoding="utf-8")
    turbo_js = (static / "reader-turbo.js").read_text(encoding="utf-8")
    ebook_js = (static / "reader-ebook.js").read_text(encoding="utf-8")
    regions_js = (static / "regions.js").read_text(encoding="utf-8")
    textedit_js = (static / "textedit-ui.js").read_text(encoding="utf-8")
    checkocr_js = (static / "checkocr.js").read_text(encoding="utf-8")
    sign_js = (static / "sign.js").read_text(encoding="utf-8")
    measuring_js = (static / "measuring.js").read_text(encoding="utf-8")
    layers_js = (static / "layers.js").read_text(encoding="utf-8")
    annotate_js = (static / "annotate.js").read_text(encoding="utf-8")

    assert "enableHWA: false" in pdfjs_js
    assert "maxImageSize: -1" in pdfjs_js
    assert "canvasMaxAreaInBytes: 32 * 1024 * 1024" in pdfjs_js
    assert "VIEWER_MEMORY_OPTIONS" in pdfjs_js
    assert "enableDetailCanvas: false" in pdfjs_js
    assert "prev.terminate" in pdfjs_js
    assert "export function trimPdfViewerMemory" in pdfjs_js
    assert "if (!aggressive && keepIds.size === 0) return;" in pdfjs_js

    assert "...VIEWER_MEMORY_OPTIONS" in render_js
    assert "renderingQueue.onIdle" in render_js
    assert "visibilitychange" in render_js
    assert "overlayActive" in render_js
    assert "clearTimeout(this._trimTimer)" in render_js
    assert "this._pendingScaleValue" in render_js
    assert "lastW = 0;" in render_js
    reader_js = (static / "reader.js").read_text(encoding="utf-8")
    assert "this.pdfViewer.update?.()" in reader_js

    assert "...VIEWER_MEMORY_OPTIONS" in split_js
    assert "splitViewer.renderingQueue.onIdle" in split_js
    assert "await openDocument({" in split_js
    assert "openDocument(pdfjs" not in split_js
    assert "destroyTask(task, false)" not in split_js
    assert "destroyTask(doc.loadingTask || task, false)" not in split_js

    assert "THUMBS_KEPT = 36" in nav_js
    assert "this._clearThumbCanvases?.()" in nav_js
    assert "Math.min(2, window.devicePixelRatio || 1)" in nav_js

    assert "other.cleanup?.()" in overlay_js
    assert "ctx.canvas.width = 0" in overlay_js
    assert "n.width = 0" in overlay_js

    assert "this._trimAllReaderMemory?.(true)" in turbo_js
    assert "t.cache.size > 10" in turbo_js
    assert "t._evictedSrcUrls" in turbo_js
    assert "this.pdfViewer.update?.()" in turbo_js

    assert "this._trimAllReaderMemory?.(true)" in ebook_js
    assert "this.pdfViewer.update?.()" in ebook_js

    assert "this.canvas.width = 0" in regions_js
    assert "page.cleanup?.()" in regions_js
    assert "off.width = 0" in textedit_js
    assert "canvas.width = 0" in textedit_js
    assert "c.width = 0" in checkocr_js
    assert "out.width = 0" in sign_js
    assert "page.cleanup?.()" in measuring_js
    assert "page.cleanup?.()" in layers_js
    assert "page.cleanup?.()" in annotate_js


def test_turborender_large_blueprint_capped_and_zoom_crisp(tmp_path: Path) -> None:
    pdf_path = tmp_path / "sheet_36x24.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=2592, height=1728)  # 36" x 24"
    with pdf_path.open("wb") as fh:
        writer.write(fh)

    full = turborender.render_page_info(str(pdf_path), 1, dpi=300)
    fw, fh_px = full["width"], full["height"]
    assert max(fw, fh_px) <= turborender._MAX_TURBO_DIM
    assert fw * fh_px <= turborender._MAX_TURBO_PIXELS

    zoomed = turborender.render_page_info(str(pdf_path), 1, dpi=300, clip=(0.0, 0.0, 0.1, 0.1))
    # 0.1 * 2592 * (300/72) = 1080, 0.1 * 1728 * (300/72) = 720 (un-downscaled)
    assert abs(zoomed["width"] - 1080) <= 4
    assert abs(zoomed["height"] - 720) <= 4


def test_gui_webview2_memory_env_win32(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gui.sys, "platform", "win32")
    monkeypatch.setenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--custom-flag=1")
    gui._configure_webview2_memory_env()
    gui._configure_webview2_memory_env()
    val = gui.os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"].split()
    assert "--custom-flag=1" in val
    assert val.count("--force-gpu-mem-available-mb=256") == 1
    assert val.count("--gpu-rasterization-msaa-sample-count=0") == 1


def test_validate_update_url_cdn_and_trailing_dot() -> None:
    for ok in (
        "https://objects-origin.githubusercontent.com/a/b.zip",
        "https://github-releases.githubusercontent.com/1/z.zip",
        "https://github.com./Tempura-446/ZPDF-releases/releases/latest",
    ):
        assert update._validate_update_url(ok) == ok
    for bad in (
        "http://github.com/Tempura-446/ZPDF-releases/releases/latest",
        "https://evil.example.com/ZPDF.zip",
    ):
        with pytest.raises(core.PdfManagerError):
            update._validate_update_url(bad)


def test_redirect_handler_strips_api_headers_off_api_host() -> None:
    req = urllib.request.Request("https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/assets/1")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_unredirected_header("Authorization", "Bearer secret-tok")
    handler = update._TrustedRedirectHandler()
    redirected = handler.redirect_request(
        req, None, 302, "Found", Message(),
        "https://objects-origin.githubusercontent.com/asset/123?sig=abc",
    )
    assert redirected is not None
    assert "Authorization" not in redirected.headers
    assert "Authorization" not in redirected.unredirected_hdrs
    assert "X-github-api-version" not in {k.lower(): v for k, v in redirected.headers.items()}


def test_repo_normalization_and_cache_invalidation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(update, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(applog, "data_dir", lambda: tmp_path)
    update._cache_file().parent.mkdir(parents=True, exist_ok=True)
    update._cache_file().write_text('{"latest":"9.9.9"}', encoding="utf-8")

    update.save_settings(update_repo="  https://GitHub.com/Tempura-446/PDF-Manager.git/ ")
    assert not update._cache_file().exists()
    assert update._repo() == "Tempura-446/PDF-Manager"
    assert update._follows_branch() is True

    update.save_settings(update_repo="https://github.com/tempura-446/pdf-manager")
    assert update._follows_branch() is True

    update.save_settings(update_repo="")
    assert update._repo() == update.RELEASES
    assert update._follows_branch() is False


def test_request_omits_stale_token_on_public_releases(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(update, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(applog, "data_dir", lambda: tmp_path)
    update.save_settings(github_token="ghp_dev_token", update_repo=update.RELEASES)
    pub_req = update._request("/repos/Tempura-446/ZPDF-releases/releases/latest")
    assert "Authorization" not in pub_req.headers
    assert "Authorization" not in pub_req.unredirected_hdrs
    assert pub_req.get_header("X-github-api-version") == "2022-11-28"

    web_req = update._request("https://github.com/Tempura-446/ZPDF-releases/releases/latest", accept="text/html")
    assert web_req.get_header("X-github-api-version") is None

    update.save_settings(update_repo=update.REPO)
    dev_req = update._request("/repos/Tempura-446/PDF-Manager")
    assert dev_req.unredirected_hdrs.get("Authorization") == "Bearer ghp_dev_token"


def test_fetch_latest_release_browser_url_304_and_web_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(update, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(applog, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(update.sys, "platform", "win32")
    monkeypatch.setattr(update, "how_installed", lambda: "pip")

    release_json = {
        "tag_name": "v9.9.9",
        "assets": [
            {
                "name": "ZPDF-9.9.9-windows.zip",
                "url": "https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/assets/1",
                "browser_download_url": "https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-windows.zip",
            },
            {
                "name": "ZPDF-9.9.9-windows.zip.sha256",
                "url": "https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/assets/2",
                "browser_download_url": "https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-windows.zip.sha256",
            },
        ],
    }

    mode = {"step": "ok"}

    def fake_urlopen(req: urllib.request.Request, timeout: int = 20) -> _Resp:
        url = req.full_url
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        if mode["step"] == "ok" and url.endswith("/releases/latest") and host == "api.github.com":
            return _Resp(json.dumps(release_json).encode(), headers={"ETag": '"v999-etag"'}, url=url)
        if mode["step"] == "304" and url.endswith("/releases/latest") and host == "api.github.com":
            assert req.get_header("If-none-match") == '"v999-etag"'
            raise urllib.error.HTTPError(url, 304, "Not Modified", Message(), None)
        if mode["step"] == "web" and host == "api.github.com":
            raise urllib.error.HTTPError(url, 403, "rate limit exceeded", Message(), None)
        if url == "https://github.com/Tempura-446/ZPDF-releases/releases/latest":
            return _Resp(b"<html></html>", url="https://github.com/Tempura-446/ZPDF-releases/releases/tag/v9.9.10")
        if url == "https://github.com/Tempura-446/ZPDF-releases/releases/expanded_assets/v9.9.10":
            html = (
                '<a href="/Tempura-446/ZPDF-releases/releases/download/v9.9.10/ZPDF-9.9.10-windows.zip">w</a>'
                '<a href="/Tempura-446/ZPDF-releases/releases/download/v9.9.10/ZPDF-9.9.10-windows.zip.sha256">s</a>'
            )
            return _Resp(html.encode(), url=url)
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(update.urllib.request, "urlopen", fake_urlopen)

    res1 = update.check(force=True)
    assert res1["latest"] == "9.9.9"
    assert res1["error"] is None

    ver2, src2 = update.latest_version()
    assert ver2 == "9.9.9"
    assert src2["zip"].startswith("https://github.com/")

    mode["step"] = "304"
    ver3, src3 = update.latest_version()
    assert ver3 == "9.9.9"
    assert src3["zip"].startswith("https://github.com/")

    mode["step"] = "web"
    update._cache_file().unlink(missing_ok=True)
    res4 = update.check(force=True)
    assert res4["latest"] == "9.9.10"
    assert res4["error"] is None


def test_frozen_latest_release_requires_os_standalone_asset(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(update, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(applog, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(update.sys, "platform", "darwin")
    monkeypatch.setattr(update, "how_installed", lambda: "frozen")

    release_json = {
        "tag_name": "v9.9.9",
        "assets": [
            {"name": "ZPDF-9.9.9-windows.zip", "browser_download_url": "https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-windows.zip"},
            {"name": "ZPDF-9.9.9-windows.zip.sha256", "browser_download_url": "https://github.com/Tempura-446/ZPDF-releases/releases/download/v9.9.9/ZPDF-9.9.9-windows.zip.sha256"},
        ],
    }

    def fake_urlopen(req: urllib.request.Request, timeout: int = 20) -> _Resp:
        return _Resp(json.dumps(release_json).encode(), url=req.full_url)

    monkeypatch.setattr(update.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(core.PdfManagerError, match="no verified standalone installer"):
        update._latest_release()


def test_check_error_ttl_clock_guard_and_captive_portal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(update, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(applog, "data_dir", lambda: tmp_path)

    def captive_portal(req: urllib.request.Request, timeout: int = 20) -> _Resp:
        return _Resp(b"<!DOCTYPE html><html>Login required</html>", url=req.full_url)

    monkeypatch.setattr(update.urllib.request, "urlopen", captive_portal)
    res = update.check(force=True)
    assert res["latest"] is None
    assert res["error"] is not None

    # After 400s (> ERROR_RETRY_AFTER=300), failed check is NOT considered fresh.
    cached = json.loads(update._cache_file().read_text(encoding="utf-8"))
    cached["checked"] = time.time() - (update.ERROR_RETRY_AFTER + 60)
    update._cache_file().write_text(json.dumps(cached), encoding="utf-8")

    monkeypatch.setattr(update, "latest_version", lambda: ("9.9.9", {}))
    res2 = update.check(force=False)
    assert res2["latest"] == "9.9.9"
    assert res2["error"] is None

    # Future timestamp (clock moved backward) must NOT stay fresh.
    cached2 = json.loads(update._cache_file().read_text(encoding="utf-8"))
    cached2["checked"] = time.time() + 7200
    cached2["latest"] = "1.0.0"
    update._cache_file().write_text(json.dumps(cached2), encoding="utf-8")
    res3 = update.check(force=False)
    assert res3["latest"] == "9.9.9"


def test_ssl_context_and_strict_x509_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, mode = update._ssl_context(strict_x509=False, prefer_truststore=False)
    assert isinstance(ctx, ssl.SSLContext)
    if hasattr(ssl, "VERIFY_X509_STRICT"):
        assert (ctx.verify_flags & ssl.VERIFY_X509_STRICT) == 0
        assert "relaxed-x509" in mode

    # Simulate truststore/strict X509 rejection followed by fallback success on _open()
    monkeypatch.setattr(policy, "check_updates_allowed", lambda: None)
    monkeypatch.setattr(update.urllib.request, "urlopen", update._ORIG_URLOPEN)
    attempts: list[bool] = []

    class _FakeOpener:
        def __init__(self, *handlers: object) -> None:
            pass

        def open(self, req: object, timeout: int = 20) -> _Resp:
            attempts.append(True)
            if len(attempts) == 1:
                raise urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed: strict x509"))
            return _Resp(b'{"tag_name":"v1.0.0"}')

    monkeypatch.setattr(update.urllib.request, "build_opener", lambda *h: _FakeOpener(*h))
    res = update._open(update._request("https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest"))
    assert res.read() == b'{"tag_name":"v1.0.0"}'
    assert len(attempts) == 2


def test_download_bytes_streaming_limit_and_incomplete_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = b"x" * (600 * 1024)
    calls = {"n": 0}

    class _FlakyResp(_Resp):
        def read(self, size: int | None = -1) -> bytes:
            calls["n"] += 1
            if calls["n"] == 1:
                raise http.client.IncompleteRead(b"partial", 100)
            return super().read(size)

    monkeypatch.setattr(update, "_open", lambda req: _FlakyResp(payload, headers={"Content-Length": str(len(payload))}))
    got = update._download_bytes("https://github.com/Tempura-446/ZPDF-releases/releases/download/v1/a.zip")
    assert got == payload

    monkeypatch.setattr(update, "_open", lambda req: _Resp(b"0123456789"))
    with pytest.raises(core.PdfManagerError, match="exceeds maximum allowed download size"):
        update._download_bytes("https://github.com/Tempura-446/ZPDF-releases/releases/download/v1/a.zip", max_bytes=4)


def test_no_build_and_applog_diagnostics_scrubbed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert update._NO_BUILD.search("ERROR: No matching distribution found for onnxruntime")
    assert update._NO_BUILD.search("ERROR: Failed building wheel for ctranslate2")

    monkeypatch.setattr(update, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(applog, "data_dir", lambda: tmp_path)
    update.save_settings(github_token="ghp_super_secret_token_999")
    diag = applog.diagnostics()
    assert "Update diagnostics:" in diag
    assert "ghp_super_secret_token_999" not in diag


def test_packaging_tls_deps_and_settings_js() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    build_py = (ROOT / "packaging" / "build_app.py").read_text(encoding="utf-8")
    settings_js = (ROOT / "pdfmanager" / "static" / "settings.js").read_text(encoding="utf-8")

    for pkg in ("certifi>=2024.0", "truststore>=0.9"):
        assert pkg in pyproject
        assert pkg in reqs
    assert '"--collect-data", "certifi"' in build_py
    assert '"--collect-submodules", "truststore"' in build_py
    assert "btn.disabled = true;" in settings_js
    assert "updateInfo?.error" in settings_js
    assert "else if (info.latest)" in settings_js
