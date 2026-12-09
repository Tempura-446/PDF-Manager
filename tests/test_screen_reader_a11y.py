# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Screen-reader Accessibility Tree (CDP AXTree) verification via Playwright Chromium."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

from pdfmanager import appdata, gui  # noqa: E402


def _make_sample_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setFont("Helvetica", 12)
    c.drawString(72, 720, "ZPDF Accessibility Verification PDF")
    c.showPage()
    c.save()
    return path


def _launch_chromium(pw):
    errors = []
    for kwargs in (
        {"args": ["--no-sandbox"]},
        {"args": ["--no-sandbox", "--disable-dev-shm-usage"]},
    ):
        try:
            return pw.chromium.launch(**kwargs)
        except Exception as exc:  # pragma: no cover - fallback when chromium missing
            errors.append(str(exc))
    pytest.skip("Playwright Chromium unavailable: " + "; ".join(errors))


def _ax_nodes(cdp) -> list[dict]:
    resp = cdp.send("Accessibility.getFullAXTree")
    return [n for n in resp.get("nodes", []) if not n.get("ignored")]


def _ax_role(node: dict) -> str:
    return str((node.get("role") or {}).get("value") or "")


def _ax_name(node: dict) -> str:
    return str((node.get("name") or {}).get("value") or "")


def _find_unlabeled_controls(page) -> list[dict]:
    interactive_info = page.evaluate(
        """async () => {
            const els = Array.from(document.querySelectorAll(
                'button, a[href], input:not([type="file"]):not([type="hidden"]), select, textarea, [role="button"], [role="tab"], [role="combobox"]'
            ));
            const visible = [];
            for (const el of els) {
                if (el.closest('[aria-hidden="true"]') || el.getAttribute('aria-hidden') === 'true') continue;
                const style = getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden') continue;
                const rect = el.getBoundingClientRect();
                if (rect.width <= 0 || rect.height <= 0) continue;
                const tag = el.tagName.toLowerCase();
                const id = el.id || '';
                const cls = (el.className || '').toString();
                const text = (el.innerText || el.value || '').trim();
                const aria = (el.getAttribute('aria-label') || '').trim();
                const labelledBy = (el.getAttribute('aria-labelledby') || '').trim();
                const title = (el.getAttribute('title') || '').trim();
                let labelText = '';
                if (el.id) {
                    const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
                    if (lbl) labelText = (lbl.innerText || '').trim();
                }
                if (!labelText && el.closest('label')) {
                    labelText = (el.closest('label').innerText || '').trim();
                }
                visible.push({tag, id, cls, text, aria, labelledBy, title, labelText});
            }
            return visible;
        }"""
    )
    assert interactive_info, "Expected visible interactive controls on current view"
    return [
        item
        for item in interactive_info
        if not any((item["text"], item["aria"], item["labelledBy"], item["title"], item["labelText"]))
    ]


@pytest.fixture
def live_gui(tmp_path, monkeypatch):
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    lib_dir = tmp_path / "shelf"
    lib_dir.mkdir(parents=True, exist_ok=True)
    _make_sample_pdf(lib_dir / "sample.pdf")

    srv, url = gui.make_server()
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    req = urllib.request.Request(
        f"{base}/api/library/folder",
        data=json.dumps({"action": "add", "path": str(lib_dir)}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Pdfm-Token": srv.token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 200
        yield srv, url
    finally:
        srv.shutdown()
        srv.server_close()


def test_screen_reader_ax_tree_landmarks_names_live_regions_and_dialogs(live_gui):
    _srv, url = live_gui

    with sync_playwright() as pw:
        browser = _launch_chromium(pw)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 840})
            cdp = page.context.new_cdp_session(page)
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_selector("main#main", state="visible", timeout=15000)
            page.wait_for_selector("#settings-btn", state="visible", timeout=15000)

            # 1. Landmarks & Skip link activation
            nodes = _ax_nodes(cdp)
            roles = {_ax_role(n) for n in nodes}
            assert "navigation" in roles
            assert "main" in roles
            assert any(_ax_role(n) == "navigation" and _ax_name(n) == "Sections" for n in nodes)

            page.keyboard.press("Tab")
            skip_focused = page.evaluate("() => document.activeElement && document.activeElement.id")
            assert skip_focused == "skip-link"
            page.keyboard.press("Enter")
            main_focused = page.evaluate("() => document.activeElement && document.activeElement.id")
            assert main_focused == "main"

            # 2. Every visible interactive element on Home has a non-empty accessible name
            missing_home = _find_unlabeled_controls(page)
            assert not missing_home, f"Home visible controls missing accessible names: {missing_home}"

            ax_button_names = {_ax_name(n) for n in nodes if _ax_role(n) in ("button", "link", "combobox")}
            assert "Skip to main content" in ax_button_names
            assert "ZPDF start screen" in ax_button_names

            # 3. Switch to Merge tool view so #error / #result / #summary-live leave home-mode hiding
            page.evaluate('() => select("merge")')
            missing_merge = _find_unlabeled_controls(page)
            assert not missing_merge, f"Tool visible controls missing accessible names: {missing_merge}"

            assert page.get_attribute("#error", "role") == "alert"
            assert page.get_attribute("#result", "aria-live") == "polite"
            assert page.get_attribute("#summary-live", "role") == "status"
            page.evaluate(
                """() => {
                    const err = document.getElementById('error');
                    err.textContent = 'Screen reader test alert message';
                    err.hidden = false;
                }"""
            )
            post_alert_nodes = _ax_nodes(cdp)
            assert any(_ax_role(n) == "alert" for n in post_alert_nodes)
            assert any("Screen reader test alert message" in _ax_name(n) for n in post_alert_nodes)
            page.evaluate("() => { const e = document.getElementById('error'); e.textContent = ''; e.hidden = true; }")

            # 4. Settings dialog & tablist ARIA semantics + Escape close
            page.click("#settings-btn")
            page.wait_for_selector("#settings-dialog[open]", state="visible", timeout=5000)
            set_nodes = _ax_nodes(cdp)
            set_roles = {_ax_role(n) for n in set_nodes}
            assert "dialog" in set_roles
            assert "tablist" in set_roles
            assert "tabpanel" in set_roles
            assert any(_ax_role(n) == "tab" and _ax_name(n) == "Language" for n in set_nodes)

            page.click('.set-tab[data-tab="language"]')
            assert page.get_attribute('.set-tab[data-tab="language"]', "aria-selected") == "true"
            assert page.get_attribute('.set-tab[data-tab="general"]', "aria-selected") == "false"
            page.keyboard.press("Escape")
            page.wait_for_selector("#settings-dialog", state="hidden", timeout=5000)

            # 5. Command palette combobox + listbox semantics + Escape close
            page.click("#find")
            page.wait_for_selector("#palette[open]", state="visible", timeout=5000)
            pal_nodes = _ax_nodes(cdp)
            pal_roles = {_ax_role(n) for n in pal_nodes}
            assert "combobox" in pal_roles
            assert "listbox" in pal_roles
            page.keyboard.press("Escape")
            page.wait_for_selector("#palette", state="hidden", timeout=5000)

            # 6. Reader view accessible names & Print button in CDP AXTree
            page.evaluate('() => select("home")')
            card = page.locator(".shelf-card").first
            card.wait_for(state="visible", timeout=10000)
            card.click()
            page.locator(".rd-toolbar").wait_for(state="visible", timeout=15000)

            missing_reader = _find_unlabeled_controls(page)
            assert not missing_reader, f"Reader visible controls missing accessible names: {missing_reader}"
            reader_nodes = _ax_nodes(cdp)
            assert any(
                _ax_role(n) == "button" and "Print" in _ax_name(n)
                for n in reader_nodes
            )
        finally:
            browser.close()
