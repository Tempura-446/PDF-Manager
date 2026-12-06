# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""v3.0.0 Browser E2E suite (Python Playwright + Chromium)."""

import json
import threading
import urllib.request
from pathlib import Path

import pytest

sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

from pdfmanager import appdata, gui  # noqa: E402


def _make_sample_pdf(path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 720, "ZPDF v3.0.0 E2E Sample Document")
    c.setFont("Helvetica", 12)
    c.drawString(72, 690, "Page 1 — Bookshelf, Print, Grouped Menu, and Turbo Render test.")
    c.showPage()
    c.setFont("Helvetica", 14)
    c.drawString(72, 720, "Page 2 — Second page for Reader navigation.")
    c.showPage()
    c.save()
    return path


def _launch_browser(pw):
    launch_errors = []
    for kwargs in (
        {"args": ["--no-sandbox"]},
        {"args": ["--no-sandbox", "--disable-dev-shm-usage"]},
        {"executable_path": "/usr/bin/google-chrome", "args": ["--no-sandbox"]},
    ):
        try:
            return pw.chromium.launch(**kwargs)
        except Exception as exc:  # pragma: no cover - fallback path
            launch_errors.append(f"{kwargs}: {exc}")
    raise RuntimeError("Could not launch Chromium for Playwright E2E:\n" + "\n".join(launch_errors))


@pytest.fixture
def live_app(tmp_path, monkeypatch):
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    lib_dir = tmp_path / "shelf"
    lib_dir.mkdir(parents=True, exist_ok=True)
    _make_sample_pdf(lib_dir / "E2E_Handbook.pdf")

    srv, url = gui.make_server()
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    token = srv.token

    req = urllib.request.Request(
        f"{base}/api/library/folder",
        data=json.dumps({"action": "add", "path": str(lib_dir)}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Pdfm-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        assert resp.status == 200

    try:
        yield srv, url, base, token
    finally:
        srv.shutdown()
        srv.server_close()


def test_v300_browser_e2e_flows(live_app):
    srv, url, base, _token = live_app

    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()

            console_errors = []
            page_errors = []
            external_requests = []

            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            def _route_handler(route):
                req_url = route.request.url
                if req_url.startswith((base, "blob:", "data:", "about:")):
                    route.continue_()
                else:
                    external_requests.append(req_url)
                    route.abort()

            page.route("**/*", _route_handler)

            # 1. Home screen: no console/page errors, no horizontal overflow at 1280x800 and 1000x700,
            #    and Bookshelf lazy blob cover renders with naturalWidth > 0.
            page.goto(url, wait_until="domcontentloaded")
            cover_img = page.locator(".shelf-card img.shelf-cover").first
            cover_img.wait_for(state="visible", timeout=15000)
            page.wait_for_function(
                """() => {
                    const img = document.querySelector('.shelf-card img.shelf-cover');
                    return !!(img && img.src.startsWith('blob:') && img.complete && img.naturalWidth > 0);
                }""",
                timeout=15000,
            )

            for vw, vh in ((1280, 800), (1000, 700)):
                page.set_viewport_size({"width": vw, "height": vh})
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 0, f"Horizontal overflow {overflow}px at {vw}x{vh}"

            page.set_viewport_size({"width": 1280, "height": 800})

            # 2. Dark mode toggle + reduced-motion transition check
            page.locator("#settings-btn").click()
            page.locator("#settings-dialog[open]").wait_for(state="visible", timeout=5000)
            page.locator("#theme").select_option("dark")
            assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
            dark_bg = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()")
            assert dark_bg == "#0f1114"

            page.emulate_media(reduced_motion="reduce")
            reduced_t = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--t').trim()")
            assert reduced_t == "0ms"
            trans_dur = page.evaluate(
                """() => {
                    const btn = document.querySelector('#settings-btn');
                    return btn ? getComputedStyle(btn).transitionDuration : '0s';
                }"""
            )
            assert all(part.strip() in ("0s", "0ms") for part in trans_dur.split(","))

            page.locator("#theme").select_option("light")
            page.emulate_media(reduced_motion="no-preference")
            page.keyboard.press("Escape")
            page.locator("#settings-dialog[open]").wait_for(state="hidden", timeout=5000)

            # 3. Open PDF via Bookshelf card -> Reader opens, Print dialog opens/cancels,
            #    Overflow menu shows grouped category headers.
            page.locator(".shelf-card").first.click()
            print_btn = page.locator('.rd-toolbar button[title="Print (Ctrl+P)"]')
            print_btn.wait_for(state="visible", timeout=15000)
            page.wait_for_function(
                """() => {
                    const b = document.querySelector('.rd-toolbar button[title="Print (Ctrl+P)"]');
                    return !!(b && !b.disabled);
                }""",
                timeout=15000,
            )

            # Open and cancel Print dialog
            print_btn.click()
            print_dlg = page.locator("dialog.rd-dialog[open]")
            print_dlg.wait_for(state="visible", timeout=5000)
            assert "Print" in print_dlg.locator("h3").inner_text()
            print_dlg.locator('button[value="cancel"]').click()
            print_dlg.wait_for(state="hidden", timeout=5000)

            # Check grouped overflow menu headers
            more_btn = page.locator('.rd-toolbar button[title="More"]')
            more_btn.click()
            menu = page.locator(".rd-menu:not([hidden])")
            menu.wait_for(state="visible", timeout=5000)
            labels = menu.locator(".label").evaluate_all(
                "els => els.map(el => (el.textContent || '').trim())"
            )
            assert labels[:4] == [
                "View & Themes",
                "Document & Save",
                "Review, Forms & OCR",
                "AI, Translate & Export",
            ], f"Unexpected grouped menu headers: {labels}"

            # 4. Launch Turbo Native Render from menu, verify rendered image naturalWidth > 0, Escape teardown
            menu.locator("button", has_text="Turbo Native Render").click()
            turbo_overlay = page.locator(".rd-turbo-overlay")
            turbo_overlay.wait_for(state="visible", timeout=10000)
            page.wait_for_function(
                """() => {
                    const img = document.querySelector('.rd-turbo-overlay .rd-turbo-page-wrap img');
                    return !!(img && img.complete && img.naturalWidth > 0 && img.src.length > 0);
                }""",
                timeout=15000,
            )
            page.keyboard.press("Escape")
            turbo_overlay.wait_for(state="detached", timeout=5000)

            assert not external_requests, f"Unexpected external requests: {external_requests}"
            assert not page_errors, f"Uncaught page errors: {page_errors}"
            assert not console_errors, f"Console errors: {console_errors}"
        finally:
            browser.close()
