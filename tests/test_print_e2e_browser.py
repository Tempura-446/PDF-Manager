# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Playwright Chromium E2E tests for high-DPI & fit-to-page Reader printing."""

from __future__ import annotations

import json
import re
import threading
import urllib.request
import zlib
from pathlib import Path

import pytest

sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

from pdfmanager import appdata, gui, printing  # noqa: E402


def _make_mixed_pdf(path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=(612, 792))
    # Page 1: US Letter portrait (612 x 792 pt)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 720, "Page 1: Letter Portrait")
    c.rect(18, 18, 612 - 36, 792 - 36)
    c.showPage()

    # Page 2: US Letter landscape (792 x 612 pt)
    c.setPageSize((792, 612))
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, 540, "Page 2: Letter Landscape")
    c.rect(18, 18, 792 - 36, 612 - 36)
    c.showPage()

    # Page 3: Small 4x6 card (288 x 432 pt)
    c.setPageSize((288, 432))
    c.setFont("Helvetica-Bold", 14)
    c.drawString(24, 380, "Page 3: 4x6 Small")
    c.rect(10, 10, 288 - 20, 432 - 20)
    c.showPage()

    # Page 4: Oversized Tabloid (792 x 1224 pt)
    c.setPageSize((792, 1224))
    c.setFont("Helvetica-Bold", 20)
    c.drawString(72, 1140, "Page 4: Tabloid Oversized")
    c.rect(24, 24, 792 - 48, 1224 - 48)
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
    raise RuntimeError("Could not launch Chromium for Playwright print E2E:\n" + "\n".join(launch_errors))


def _parse_pdf_geometry(pdf_bytes: bytes) -> tuple[list[tuple[float, float]], list[tuple[float, float, float, float]]]:
    media_boxes: list[tuple[float, float]] = []
    for m in re.findall(rb"/MediaBox\s*\[([^\]]+)\]", pdf_bytes):
        parts = [float(x) for x in m.decode().split()]
        if len(parts) == 4:
            media_boxes.append((round(parts[2] - parts[0], 1), round(parts[3] - parts[1], 1)))

    rects: list[tuple[float, float, float, float]] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.S):
        raw = m.group(1)
        try:
            dec = zlib.decompress(raw)
        except Exception:
            dec = raw
        if b"Do" not in dec:
            continue
        text = dec.decode("latin1", errors="ignore")
        stack = [[1.0, 0.0, 0.0, 1.0, 0.0, 0.0]]

        def mul(m1: list[float], m2: list[float]) -> list[float]:
            a1, b1, c1, d1, e1, f1 = m1
            a2, b2, c2, d2, e2, f2 = m2
            return [
                a1 * a2 + c1 * b2,
                b1 * a2 + d1 * b2,
                a1 * c2 + c1 * d2,
                b1 * c2 + d1 * d2,
                a1 * e2 + c1 * f2 + e1,
                b1 * e2 + d1 * f2 + f1,
            ]

        for line in text.splitlines():
            toks = line.strip().split()
            if not toks:
                continue
            if toks == ["q"]:
                stack.append(stack[-1][:])
            elif toks == ["Q"]:
                if len(stack) > 1:
                    stack.pop()
            elif toks[-1] == "cm" and len(toks) >= 7:
                stack[-1] = mul(stack[-1], [float(x) for x in toks[-7:-1]])
            elif toks[-1] == "Do":
                mat = stack[-1]
                pts = [
                    (mat[4], mat[5]),
                    (mat[0] + mat[4], mat[1] + mat[5]),
                    (mat[2] + mat[4], mat[3] + mat[5]),
                    (mat[0] + mat[2] + mat[4], mat[1] + mat[3] + mat[5]),
                ]
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                rects.append((
                    round(min(xs), 1),
                    round(min(ys), 1),
                    round(max(xs) - min(xs), 1),
                    round(max(ys) - min(ys), 1),
                ))
    return media_boxes, rects


@pytest.fixture
def live_app(tmp_path, monkeypatch):
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    monkeypatch.setattr(
        printing,
        "native_print_capabilities",
        lambda: {
            "available": False,
            "engine": "browser",
            "printers": [],
            "default_printer": None,
            "supports_system_dialog": False,
        },
    )
    lib_dir = tmp_path / "shelf"
    lib_dir.mkdir(parents=True, exist_ok=True)
    _make_mixed_pdf(lib_dir / "Mixed_Print_Suite.pdf")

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


def _select_dialog_option(dlg, label_text: str, value: str) -> None:
    sel = dlg.locator("label.rd-field", has_text=label_text).locator("select")
    sel.select_option(value)


def _run_print_job(
    page,
    print_btn,
    *,
    sizing: str,
    margins: str | None,
    dpi: str,
    orientation: str = "auto",
) -> dict:
    page.evaluate("() => { window.__printCalls = 0; window.print = () => { window.__printCalls += 1; }; }")
    print_btn.click()
    dlg = page.locator("dialog.rd-dialog[open]")
    dlg.wait_for(state="visible", timeout=5000)

    _select_dialog_option(dlg, "Page sizing", sizing)
    if margins is not None:
        _select_dialog_option(dlg, "Margins", margins)
    _select_dialog_option(dlg, "Orientation", orientation)
    _select_dialog_option(dlg, "Print quality", dpi)
    dlg.locator('button[value="print"]').click()
    dlg.wait_for(state="hidden", timeout=5000)

    page.wait_for_function("() => window.__printCalls === 1", timeout=30000)
    return page.evaluate(
        """async () => {
            const box = document.getElementById("rd-print");
            const imgs = [...box.querySelectorAll("img")];
            const mimes = await Promise.all(imgs.map((im) => fetch(im.src).then((r) => r.blob()).then((b) => b.type)));
            return {
                hasHtmlClass: document.documentElement.classList.contains("rd-printing"),
                hasBodyClass: document.body.classList.contains("rd-printing"),
                boxClass: box.className,
                marginVar: box.style.getPropertyValue("--rd-print-margin"),
                pages: imgs.map((im, idx) => ({
                    w: im.naturalWidth,
                    h: im.naturalHeight,
                    mime: mimes[idx],
                    cls: im.parentElement.className,
                })),
                styleText: document.getElementById("rd-print-page")?.textContent || "",
            };
        }"""
    )


def _finish_print(page) -> None:
    page.evaluate('() => window.dispatchEvent(new Event("afterprint"))')
    page.wait_for_function(
        """() => !document.getElementById("rd-print")
            && !document.getElementById("rd-print-page")
            && !document.documentElement.classList.contains("rd-printing")
            && !document.body.classList.contains("rd-printing")""",
        timeout=5000,
    )


def test_print_high_dpi_and_fit_to_page_e2e(live_app):
    _srv, url, base, _token = live_app

    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.route(
                "**/*",
                lambda route: route.continue_()
                if route.request.url.startswith((base, "blob:", "data:", "about:"))
                else route.abort(),
            )

            page.goto(url, wait_until="domcontentloaded")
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

            # 1. Verify Print Options dialog defaults & Actual-size margin lock
            print_btn.click()
            dlg = page.locator("dialog.rd-dialog[open]")
            dlg.wait_for(state="visible", timeout=5000)
            dpi_sel = dlg.locator("label.rd-field", has_text="Print quality").locator("select")
            sizing_sel = dlg.locator("label.rd-field", has_text="Page sizing").locator("select")
            margin_sel = dlg.locator("label.rd-field", has_text="Margins").locator("select")
            orient_sel = dlg.locator("label.rd-field", has_text="Orientation").locator("select")

            assert dpi_sel.input_value() == "300"
            assert sizing_sel.input_value() == "fit"
            assert margin_sel.input_value() == "safe"
            assert orient_sel.input_value() == "auto"
            dpi_vals = dpi_sel.locator("option").evaluate_all("els => els.map(e => e.value)")
            assert dpi_vals == ["150", "300", "450", "600"]

            sizing_sel.select_option("actual")
            assert margin_sel.is_disabled()
            sizing_sel.select_option("fit")
            assert not margin_sel.is_disabled()
            dlg.locator('button[value="cancel"]').click()
            dlg.wait_for(state="hidden", timeout=5000)

            # 2. Default 300 DPI + Fit to page + Printer-safe margins + Mixed Portrait/Landscape
            info_300 = _run_print_job(page, print_btn, sizing="fit", margins="safe", dpi="300")
            assert info_300["hasHtmlClass"] and info_300["hasBodyClass"]
            assert info_300["boxClass"] == "rd-print-fit"
            assert info_300["marginVar"] == "6mm"
            assert "@page rd-print-portrait" in info_300["styleText"]
            assert "@page rd-print-landscape" in info_300["styleText"]
            assert len(info_300["pages"]) == 4
            assert abs(info_300["pages"][0]["w"] - 2550) <= 2 and abs(info_300["pages"][0]["h"] - 3300) <= 2
            assert abs(info_300["pages"][1]["w"] - 3300) <= 2 and abs(info_300["pages"][1]["h"] - 2550) <= 2
            assert all(p["mime"] == "image/png" for p in info_300["pages"])

            pdf_fit = page.pdf(format="Letter", prefer_css_page_size=True)
            mboxes_fit, rects_fit = _parse_pdf_geometry(pdf_fit)
            assert mboxes_fit == [(612.0, 792.0), (792.0, 612.0), (612.0, 792.0), (612.0, 792.0)]
            assert len(rects_fit) == 4
            for (pw_pt, ph_pt), (rx, ry, rw, rh) in zip(mboxes_fit, rects_fit):
                assert rx >= 16.0 and ry >= 16.0
                assert rx + rw <= pw_pt - 16.0
                assert ry + rh <= ph_pt - 16.0
            # Page 3 (4x6 = 288x432pt) was scaled UP to fill Letter printable height
            assert rects_fit[2][3] > 700.0
            _finish_print(page)

            # 3. Ultra-sharp 600 DPI + Shrink oversized pages only
            info_600 = _run_print_job(page, print_btn, sizing="shrink", margins="safe", dpi="600")
            assert info_600["boxClass"] == "rd-print-shrink"
            assert abs(info_600["pages"][0]["w"] - 5100) <= 2 and abs(info_600["pages"][0]["h"] - 6600) <= 2
            assert abs(info_600["pages"][1]["w"] - 6600) <= 2 and abs(info_600["pages"][1]["h"] - 5100) <= 2
            assert all(p["mime"] == "image/png" for p in info_600["pages"])

            pdf_shrink = page.pdf(format="Letter", prefer_css_page_size=True)
            mboxes_shrink, rects_shrink = _parse_pdf_geometry(pdf_shrink)
            assert len(mboxes_shrink) == 4 and len(rects_shrink) == 4
            # Page 3 (4x6) stays true 288x432pt; Page 4 (Tabloid) shrinks proportionally inside Letter
            assert abs(rects_shrink[2][2] - 288.0) <= 2.0
            assert abs(rects_shrink[2][3] - 432.0) <= 2.0
            assert rects_shrink[3][2] < 612.0 and rects_shrink[3][3] <= 760.0
            _finish_print(page)

            # 4. Actual size (100%)
            info_actual = _run_print_job(page, print_btn, sizing="actual", margins=None, dpi="300")
            assert info_actual["boxClass"] == "rd-print-actual"
            assert info_actual["marginVar"] == "0mm"
            pdf_actual = page.pdf(format="Letter", prefer_css_page_size=True)
            mboxes_actual, rects_actual = _parse_pdf_geometry(pdf_actual)
            assert len(mboxes_actual) == 4 and len(rects_actual) == 4
            assert abs(rects_actual[0][2] - 612.0) <= 2.0 and abs(rects_actual[0][3] - 792.0) <= 2.0
            assert abs(rects_actual[2][2] - 288.0) <= 2.0 and abs(rects_actual[2][3] - 432.0) <= 2.0
            _finish_print(page)

            assert not page_errors, f"Uncaught page errors: {page_errors}"
            assert not console_errors, f"Console errors: {console_errors}"
        finally:
            browser.close()
