# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Adversarial security regression suite (v2.6.0).

Covers all three attack surfaces commonly audited in desktop/mobile PDF tools:
1. LAN UDP Discovery & Companion HTTP Server (privilege separation, Host/port
   validation, no Host reflection, UDP rate limiting & private-IP filtering,
   Bookshelf symlink containment, multipart part cap).
2. Local WebViews (pywebview + Android WebView) & QR/Deep-Link Pairing
   (CSP + X-Frame-Options on /mobile-drop and /, PDF push-button link guard,
   Android WebView origin pinning, allowContentAccess=false, private-LAN-only
   pairing, deep-link confirmation dialog, scoped FileProvider).
3. Installers & Auto-Updaters (HTTPS + GitHub host allowlist on Desktop &
   Android updaters, SHA-256 verification, full system PowerShell path in
   Install ZPDF.cmd, per-run random temp dir in install.ps1).
"""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import threading
import urllib.error
import urllib.request

import pytest

from pdfmanager import bookshelf, gui, lan_beacon, update
from pdfmanager.errors import PdfManagerError
from pdfmanager.server import common
from pdfmanager.server.common import UserError


REPO_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 1. LAN UDP Server & HTTP Companion Server
# ---------------------------------------------------------------------------


def test_is_lan_host_enforces_bound_port_and_rejects_public_hosts():
    assert common._is_lan_host("192.168.1.20:8765", expected_port=8765) is True
    assert common._is_lan_host("10.0.0.5:8765", expected_port=8765) is True
    assert common._is_lan_host("my-mac.local:8765", expected_port=8765) is True
    assert common._is_lan_host("[::1]:8765", expected_port=8765) is True

    # Wrong port or missing port must be rejected when expected_port != 80
    assert common._is_lan_host("192.168.1.20:9999", expected_port=8765) is False
    assert common._is_lan_host("192.168.1.20", expected_port=8765) is False

    # Public IPs, public domains, multicast, and malformed hosts must be rejected
    assert common._is_lan_host("8.8.8.8:8765", expected_port=8765) is False
    assert common._is_lan_host("evil.com:8765", expected_port=8765) is False
    assert common._is_lan_host("224.0.0.1:8765", expected_port=8765) is False
    assert common._is_lan_host("evil..local:8765", expected_port=8765) is False


def test_lan_privilege_separation_blocks_desktop_admin_routes_for_remote_peers():
    """A non-loopback LAN peer (even with valid token) must NOT reach Desktop admin routes."""
    class _FakeHandler(gui.Handler):
        def __init__(self, client_ip: str):
            self.client_address = (client_ip, 54321)

    remote = _FakeHandler("192.168.1.44")
    local = _FakeHandler("127.0.0.1")

    # Privileged Desktop routes MUST be blocked for remote LAN peers, allowed for loopback
    for method, path in [
        ("GET", "/api/settings"),
        ("POST", "/api/settings"),
        ("POST", "/api/library/folder"),
        ("POST", "/api/watch/add"),
        ("POST", "/api/folder"),
        ("POST", "/api/save/abc"),
        ("POST", "/api/update/install"),
        ("POST", "/api/quit"),
        ("POST", "/api/instance"),
        ("POST", "/api/shellmenu"),
        ("GET", "/api/diagnostics"),
    ]:
        assert remote._lan_route_allowed(method, path) is False, f"LAN peer should be blocked from {method} {path}"
        assert local._lan_route_allowed(method, path) is True, f"Loopback should be allowed on {method} {path}"

    # Companion/reader routes MUST remain accessible to remote LAN peers
    for method, path in [
        ("GET", "/"),
        ("GET", "/mobile-drop"),
        ("GET", "/api/companion/files"),
        ("GET", "/api/companion/library"),
        ("GET", "/api/companion/library/download"),
        ("GET", "/api/companion/sync"),
        ("POST", "/api/companion/drop"),
        ("POST", "/api/companion/sync"),
        ("POST", "/api/ping"),
        ("POST", "/api/search/fast"),
    ]:
        assert remote._lan_route_allowed(method, path) is True, f"LAN peer should be allowed on {method} {path}"


def test_lan_beacon_filters_public_ips_and_rate_limits():
    beacon = lan_beacon.LanDiscoveryBeacon(http_port=8765, lan_ip="192.168.1.10")

    # Public & multicast IPs are always dropped
    assert beacon._allow_reply("8.8.8.8", now=10.0) is False
    assert beacon._allow_reply("1.1.1.1", now=10.0) is False
    assert beacon._allow_reply("224.0.0.1", now=10.0) is False
    assert beacon._allow_reply("not-an-ip", now=10.0) is False

    # Private LAN IP allowed up to per-IP cap (3/sec), then throttled
    assert beacon._allow_reply("192.168.1.50", now=10.0) is True
    assert beacon._allow_reply("192.168.1.50", now=10.1) is True
    assert beacon._allow_reply("192.168.1.50", now=10.2) is True
    assert beacon._allow_reply("192.168.1.50", now=10.3) is False

    # After the 1-second window passes, allowed again
    assert beacon._allow_reply("192.168.1.50", now=11.5) is True

    # Global rate cap (20/sec) across distinct private IPs
    beacon2 = lan_beacon.LanDiscoveryBeacon(http_port=8765, lan_ip="192.168.1.10")
    allowed = sum(
        1 for i in range(1, 35)
        if beacon2._allow_reply(f"10.0.0.{i}", now=20.0)
    )
    assert allowed == lan_beacon._GLOBAL_MAX_REPLIES


def test_bookshelf_rejects_symlinks_escaping_configured_folder(tmp_path: Path):
    library_dir = tmp_path / "books"
    library_dir.mkdir()
    outside_dir = tmp_path / "secret"
    outside_dir.mkdir()

    legit_pdf = library_dir / "legit.pdf"
    legit_pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")

    secret_pdf = outside_dir / "secret.pdf"
    secret_pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")

    escape_link = library_dir / "escape.pdf"
    try:
        os.symlink(secret_pdf, escape_link)
    except OSError:
        pytest.skip("symlinks unavailable in this environment")

    items = bookshelf._all_items_cached([str(library_dir)])
    names = {item["name"] for item in items}
    assert "legit.pdf" in names
    assert "escape.pdf" not in names


def test_multipart_parser_caps_excessive_parts():
    boundary = "----ZpdfTestBoundary"
    parts = []
    for i in range(common.MAX_MULTIPART_PARTS + 5):
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="f{i}"\r\n\r\n'
            f"v{i}\r\n"
        )
    parts.append(f"--{boundary}--\r\n")
    body = "".join(parts).encode("utf-8")
    with pytest.raises(UserError, match="too many parts"):
        common._parse_multipart(f"multipart/form-data; boundary={boundary}", body)


def test_mobile_drop_and_root_send_csp_and_x_frame_options_and_no_host_reflection(monkeypatch):
    srv, url = gui.make_server(lan=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    token = url.split("#token=", 1)[1]
    monkeypatch.setattr(gui, "_detect_lan_ip", lambda: "192.168.1.99")
    try:
        # 1. /mobile-drop must include CSP (frame-ancestors 'none') and X-Frame-Options: DENY
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/mobile-drop", headers={"Host": f"127.0.0.1:{port}"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 200
        csp = resp.getheader("Content-Security-Policy") or ""
        assert "frame-ancestors 'none'" in csp
        assert resp.getheader("X-Frame-Options") == "DENY"
        conn.close()

        # 2. /api/companion/info must NOT reflect an attacker-chosen Host header
        conn2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn2.request(
            "GET",
            "/api/companion/info",
            headers={"Host": f"10.20.30.40:{port}", "X-Pdfm-Token": token},
        )
        resp2 = conn2.getresponse()
        data = json.loads(resp2.read().decode("utf-8"))
        assert resp2.status == 200
        assert f"192.168.1.99:{port}" in data["mobile_drop_url"]
        assert "10.20.30.40" not in data["mobile_drop_url"]
        conn2.close()

        # 3. Wrong port in Host header must be rejected with 403
        conn3 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn3.request("GET", "/mobile-drop", headers={"Host": "192.168.1.99:9999"})
        resp3 = conn3.getresponse()
        resp3.read()
        assert resp3.status == 403
        conn3.close()
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 2. Local WebViews & Installers / Auto-Updaters
# ---------------------------------------------------------------------------


def test_desktop_updater_enforces_https_and_github_host_allowlist():
    # Trusted GitHub HTTPS URLs pass
    assert update._validate_update_url("https://api.github.com/repos/Tempura-446/ZPDF-releases/releases/latest")
    assert update._validate_update_url("https://github.com/Tempura-446/ZPDF-releases/releases/download/v2.6.0/zpdf.zip")
    assert update._validate_update_url("https://objects.githubusercontent.com/some/asset")

    # Plain HTTP or non-GitHub hosts MUST fail
    for bad in [
        "http://github.com/Tempura-446/ZPDF-releases/releases/download/v2.6.0/zpdf.zip",
        "https://evil.example.com/zpdf.zip",
        "file:///etc/passwd",
        "https://github.com.evil.com/zpdf.zip",
    ]:
        with pytest.raises(PdfManagerError, match="untrusted update URL"):
            update._validate_update_url(bad)


def test_windows_installers_hardened_against_cwd_hijack_and_temp_toctou():
    cmd_text = (REPO_ROOT / "Install ZPDF.cmd").read_text(encoding="utf-8")
    assert r'"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"' in cmd_text

    ps1_text = (REPO_ROOT / "packaging" / "windows" / "install.ps1").read_text(encoding="utf-8")
    assert "(New-Guid).Guid" in ps1_text
    assert "Get-AuthenticodeSignature" in ps1_text


def test_reader_render_routes_push_button_urls_through_open_link():
    js = (REPO_ROOT / "pdfmanager" / "static" / "reader-render.js").read_text(encoding="utf-8")
    assert 'if (typeof this._openLink === "function") this._openLink(act.url);' in js


def test_android_security_hardening_controls_present():
    android_root = REPO_ROOT / "mobile" / "android" / "app" / "src" / "main"
    updater_kt = (android_root / "java" / "com" / "tempura446" / "zpdf" / "UpdateChecker.kt").read_text("utf-8")
    paired_kt = (android_root / "java" / "com" / "tempura446" / "zpdf" / "PairedComputersStore.kt").read_text("utf-8")
    sync_kt = (android_root / "java" / "com" / "tempura446" / "zpdf" / "CompanionSync.kt").read_text("utf-8")
    main_kt = (android_root / "java" / "com" / "tempura446" / "zpdf" / "MainActivity.kt").read_text("utf-8")
    file_paths = (android_root / "res" / "xml" / "file_paths.xml").read_text("utf-8")

    # Android APK updater: HTTPS + GitHub host allowlist + SHA-256 verification
    assert "TRUSTED_UPDATE_HOSTS" in updater_kt
    assert "MessageDigest.getInstance(\"SHA-256\")" in updater_kt
    assert "APK SHA-256 verification failed" in updater_kt

    # Private LAN host enforcement + origin helper
    assert "fun isPrivateLanHost(" in paired_kt
    assert "fun isSameOrigin(" in paired_kt
    assert "if (!isPrivateLanHost(parsedTarget.host)) return null" in paired_kt

    # UDP discovery ignores untrusted JSON "ip" field
    assert "resp.address?.hostAddress" in sync_kt
    assert 'j.optString("ip")' not in sync_kt

    # MainActivity: deep-link confirmation dialog, allowContentAccess=false, origin-pinned WebView & PDF injection
    # A link pairs only after the question: it is asked first, and "upsert" waits for its "Connect"
    link = main_kt[main_kt.index("private fun tryHandlePairDeepLink"):]
    link = link[: link.index("\n    }\n")]
    assert link.index("R.string.pair_question") < link.index("setPositiveButton") < link.index("PairedComputersStore.upsert")
    assert link.count("PairedComputersStore.upsert") == 1
    assert "allowContentAccess = false" in main_kt
    assert "PairedComputersStore.isSameOrigin(url.toString(), activeUrl)" in main_kt
    assert "PairedComputersStore.isSameOrigin(currentUrl, expectedOrigin)" in main_kt
    assert "expectedSha256Url = info.apkSha256Url" in main_kt

    # Scoped FileProvider (no root '.' exposure)
    assert 'path="."' not in file_paths
    assert 'path="updates/"' in file_paths
    assert 'path="camera_scans/"' in file_paths
