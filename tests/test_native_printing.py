# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Unit, security, geometry, API, and Playwright E2E tests for Native Tier-1 Printing."""

from __future__ import annotations

import ctypes
import io
import json
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pikepdf
import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from pdfmanager import appdata, gui, printing
from pdfmanager.errors import PdfManagerError
from tests.layerpdfs import layered_pdf


def _make_sample_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    # Page 1: Portrait Letter
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, 720, "NATIVE_PRINT_PAGE_1_PORTRAIT")
    c.showPage()
    # Page 2: Landscape Letter
    c.setPageSize((792, 612))
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, 540, "NATIVE_PRINT_PAGE_2_LANDSCAPE")
    c.showPage()
    # Page 3: Portrait with an annotation
    c.setPageSize((612, 792))
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, 720, "NATIVE_PRINT_PAGE_3_ANNOT")
    c.linkURL("https://example.com", (72, 700, 220, 730))
    c.showPage()
    c.save()
    return path


def _multipart_body(fields: dict[str, str], file_bytes: bytes | None = None, filename: str = "doc.pdf") -> tuple[bytes, str]:
    boundary = f"----zpdfTestBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for k, v in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    if file_bytes is not None:
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n".encode("utf-8")
            + file_bytes
            + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def test_prepare_print_pdf_preserves_vector_rotation_layers_annots_and_password(tmp_path: Path) -> None:
    src = _make_sample_pdf(tmp_path / "src.pdf")
    out = tmp_path / "prepared.pdf"

    meta = printing.prepare_print_pdf(
        src,
        out,
        pages=[3, 1],
        view_rotation=90,
        include_annotations=False,
    )
    assert meta["page_count"] == 2
    assert meta["pages"][0]["landscape"] is True
    assert meta["pages"][1]["landscape"] is True

    reader = PdfReader(str(out))
    assert len(reader.pages) == 2
    assert "NATIVE_PRINT_PAGE_3_ANNOT" in (reader.pages[0].extract_text() or "")
    assert "NATIVE_PRINT_PAGE_1_PORTRAIT" in (reader.pages[1].extract_text() or "")
    assert "/Annots" not in reader.pages[0]
    assert int(reader.pages[0].get("/Rotate", 0)) % 360 == 90

    # Mixed orientation preserved when view_rotation=0
    out_mixed = tmp_path / "mixed.pdf"
    meta_mixed = printing.prepare_print_pdf(src, out_mixed, pages=[1, 2], include_annotations=True)
    assert meta_mixed["pages"][0]["landscape"] is False
    assert meta_mixed["pages"][1]["landscape"] is True
    reader_mixed = PdfReader(str(out_mixed))
    assert abs(float(reader_mixed.pages[0].mediabox.width) - 612.0) < 1.0
    assert abs(float(reader_mixed.pages[1].mediabox.width) - 792.0) < 1.0

    # Annotations kept when requested
    out_annot = tmp_path / "with_annot.pdf"
    printing.prepare_print_pdf(src, out_annot, pages=[3], include_annotations=True)
    assert "/Annots" in PdfReader(str(out_annot)).pages[0]

    # OCG hidden layers flattened out cleanly
    ocg_src = layered_pdf(tmp_path / "layered.pdf")
    ocg_out = tmp_path / "layered_flat.pdf"
    printing.prepare_print_pdf(ocg_src, ocg_out, hidden_layers=["Dimensions", "Scheme B"])
    ocg_text = PdfReader(str(ocg_out)).pages[0].extract_text() or ""
    assert "WALLS" in ocg_text
    assert "TITLE BLOCK" in ocg_text
    assert "DIMENSION 3600" not in ocg_text
    assert "SCHEME B" not in ocg_text

    # Encrypted input decrypted cleanly for OS spooler
    enc_src = tmp_path / "enc.pdf"
    with pikepdf.open(src) as pdf:
        pdf.save(str(enc_src), encryption=pikepdf.Encryption(owner="owner-pw", user="user-pw"))
    enc_out = tmp_path / "dec_out.pdf"
    printing.prepare_print_pdf(enc_src, enc_out, password="user-pw")
    dec_reader = PdfReader(str(enc_out))
    assert not dec_reader.is_encrypted
    assert "NATIVE_PRINT_PAGE_1_PORTRAIT" in (dec_reader.pages[0].extract_text() or "")


def test_compute_native_print_rect_geometry() -> None:
    # 600 DPI Letter printer with 0.25in (150px) hardware offset -> 4800x6300 printable inside 5100x6600 physical
    dpi = 600.0
    phys_w, phys_h = 5100, 6600
    off_x, off_y = 150, 150
    pr_w, pr_h = 4800, 6300

    # 1. Exact Letter with safe margins -> fills printable area (0, 0, 4800, 6204) centered vertically
    r_fit_safe = printing.compute_native_print_rect(
        612, 792, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="fit", margins="safe"
    )
    assert r_fit_safe.rotate_deg == 0
    assert r_fit_safe.dest_x >= 0 and r_fit_safe.dest_y >= 0
    assert r_fit_safe.dest_x + r_fit_safe.dest_w <= pr_w
    assert r_fit_safe.dest_y + r_fit_safe.dest_h <= pr_h
    assert r_fit_safe.dest_w == 4800

    # 2. Margin="none" maps to full physical sheet (-150, -150, 5100, 6600)
    r_none = printing.compute_native_print_rect(
        612, 792, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="fit", margins="none"
    )
    assert (r_none.dest_x, r_none.dest_y, r_none.dest_w, r_none.dest_h) == (-150, -150, 5100, 6600)

    # 3. Standard 0.5in (300px) margin from physical edges -> (150, 150) to (4650, 6150) in printable DC coords
    r_std = printing.compute_native_print_rect(
        612, 792, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="fit", margins="standard"
    )
    assert r_std.dest_x >= 150 and r_std.dest_y >= 150
    assert r_std.dest_x + r_std.dest_w <= pr_w - 150
    assert r_std.dest_y + r_std.dest_h <= pr_h - 150

    # 4. Small 4x6 (288x432pt = 2400x3600px at 600 DPI): fit enlarges, shrink & actual keep 2400x3600
    r_small_fit = printing.compute_native_print_rect(
        288, 432, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="fit", margins="safe"
    )
    assert r_small_fit.dest_h == pr_h
    r_small_shrink = printing.compute_native_print_rect(
        288, 432, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="shrink", margins="safe"
    )
    assert (r_small_shrink.dest_w, r_small_shrink.dest_h) == (2400, 3600)
    r_small_actual = printing.compute_native_print_rect(
        288, 432, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="actual", margins="safe"
    )
    assert (r_small_actual.dest_w, r_small_actual.dest_h) == (2400, 3600)
    assert r_small_actual.dest_x == round(-off_x + (phys_w - 2400) / 2.0)

    # 5. Oversized Tabloid (792x1224pt = 6600x10200px at 600 DPI): shrink scales down inside printable box
    r_tab_shrink = printing.compute_native_print_rect(
        792, 1224, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="shrink", margins="safe"
    )
    assert r_tab_shrink.dest_h == pr_h
    assert r_tab_shrink.dest_w < pr_w

    # 6. Landscape page inside portrait DC auto-rotates 90 deg
    r_rot = printing.compute_native_print_rect(
        792, 612, dpi, dpi, phys_w, phys_h, off_x, off_y, pr_w, pr_h, fit_mode="fit", orientation="auto"
    )
    assert r_rot.rotate_deg == 90
    assert r_rot.dest_w == 4800


def test_cups_lpstat_parser_command_builder_and_validation() -> None:
    lpstat_p = (
        "printer Canon_PIXMA is idle.  enabled since Mon Dec  1 09:00:00 2026\n"
        "printer HP_LaserJet_Pro now printing HP_LaserJet_Pro-42.  enabled\n"
    )
    lpstat_d = "system default destination: HP_LaserJet_Pro\n"
    printers, default = printing.parse_lpstat_output(lpstat_p, lpstat_d)
    assert default == "HP_LaserJet_Pro"
    assert [p["name"] for p in printers] == ["HP_LaserJet_Pro", "Canon_PIXMA"]
    assert printers[0]["is_default"] is True and printers[1]["is_default"] is False

    cmd = printing.build_cups_lp_command(
        "/tmp/prepared.pdf",
        printer_name="HP_LaserJet_Pro",
        copies=3,
        duplex="long",
        color="gray",
        fit_mode="shrink",
        margins="standard",
        orientation="landscape",
        title="--Bad\x00Title\nHere",
        lp_exe="/usr/bin/lp",
    )
    assert cmd[:5] == ["/usr/bin/lp", "-d", "HP_LaserJet_Pro", "-n", "3"]
    assert "-t" in cmd and cmd[cmd.index("-t") + 1] == "Bad Title Here"
    assert "print-scaling=auto-fit" in cmd
    assert "orientation-requested=4" in cmd
    assert "sides=two-sided-long-edge" in cmd
    assert "print-color-mode=monochrome" in cmd
    assert "page-left=36" in cmd and "page-bottom=36" in cmd
    assert cmd[-2:] == ["--", "/tmp/prepared.pdf"]

    for bad_name in ("", "   ", "-o evil", "printer\nname", "bad\x00name"):
        with pytest.raises(PdfManagerError):
            printing.validate_printer_name(bad_name)


def test_win32_ctypes_structs_layout() -> None:
    assert ctypes.sizeof(printing.DEVMODEW) == 220
    pd = printing.PRINTDLGW()
    pd.lStructSize = ctypes.sizeof(printing.PRINTDLGW)
    assert pd.lStructSize in (66, 120)


def test_native_print_routes_security_and_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    pdf_path = _make_sample_pdf(tmp_path / "api_doc.pdf")

    # Security: print endpoints must NEVER be exposed on LAN
    assert "/api/print/printers" not in gui.Handler._LAN_GET_EXACT
    assert "/api/print/native" not in gui.Handler._LAN_POST_EXACT

    fake_handler = type("Fake", (), {"_is_loopback_client": lambda self: False})()
    fake_handler._LAN_GET_EXACT = gui.Handler._LAN_GET_EXACT
    fake_handler._LAN_GET_PREFIXES = gui.Handler._LAN_GET_PREFIXES
    fake_handler._LAN_POST_EXACT = gui.Handler._LAN_POST_EXACT
    fake_handler._LAN_POST_PREFIXES = gui.Handler._LAN_POST_PREFIXES
    assert gui.Handler._lan_route_allowed(fake_handler, "GET", "/api/print/printers") is False
    assert gui.Handler._lan_route_allowed(fake_handler, "POST", "/api/print/native") is False

    captured: list[dict] = []

    def fake_caps():
        return {
            "available": True,
            "engine": "test-vector",
            "printers": [{"name": "Office_Laser", "is_default": True, "status": "idle"}],
            "default_printer": "Office_Laser",
            "supports_system_dialog": False,
        }

    def fake_print_native(prepared_path, **kwargs):
        reader = PdfReader(str(prepared_path))
        captured.append({
            "pages_in_pdf": len(reader.pages),
            "text0": reader.pages[0].extract_text() or "",
            **kwargs,
        })
        if kwargs.get("printer_name") == "__cancel_me__":
            return {"ok": True, "cancelled": True, "engine": "test-vector", "printer": "", "pages": 0}
        return {
            "ok": True,
            "cancelled": False,
            "engine": "test-vector",
            "printer": kwargs.get("printer_name") or "Office_Laser",
            "pages": kwargs.get("page_count") or len(reader.pages),
        }

    monkeypatch.setattr(printing, "native_print_capabilities", fake_caps)
    monkeypatch.setattr(printing, "print_pdf_native", fake_print_native)

    srv, _url = gui.make_server(open_paths=[pdf_path])
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    token = srv.token
    file_id = srv.RequestHandlerClass.opened.add(pdf_path)

    try:
        # 1. Missing token -> 403
        with pytest.raises(urllib.error.HTTPError) as err_info:
            urllib.request.urlopen(f"{base}/api/print/printers", timeout=5)
        assert err_info.value.code == 403

        # 2. Valid token -> capabilities JSON
        req_get = urllib.request.Request(f"{base}/api/print/printers", headers={"X-Pdfm-Token": token})
        with urllib.request.urlopen(req_get, timeout=5) as resp:
            assert resp.status == 200
            caps_json = json.loads(resp.read().decode("utf-8"))
            assert caps_json["available"] is True
            assert caps_json["default_printer"] == "Office_Laser"

        # 3. POST /api/print/native using opened file_id
        body1, ctype1 = _multipart_body({
            "file_id": file_id,
            "printer": "Office_Laser",
            "pages": "[2, 1]",
            "copies": "2",
            "duplex": "long",
            "color": "gray",
            "fit_mode": "shrink",
            "margins": "standard",
            "orientation": "landscape",
            "annotations": "0",
            "title": "Quarter Report",
        })
        req1 = urllib.request.Request(
            f"{base}/api/print/native",
            data=body1,
            headers={"X-Pdfm-Token": token, "Content-Type": ctype1},
            method="POST",
        )
        with urllib.request.urlopen(req1, timeout=10) as resp1:
            res1 = json.loads(resp1.read().decode("utf-8"))
        assert res1["ok"] is True and res1["pages"] == 2 and res1["printer"] == "Office_Laser"
        assert captured[-1]["pages_in_pdf"] == 2
        assert "NATIVE_PRINT_PAGE_2_LANDSCAPE" in captured[-1]["text0"]
        assert captured[-1]["copies"] == 2
        assert captured[-1]["duplex"] == "long"
        assert captured[-1]["color"] == "gray"
        assert captured[-1]["fit_mode"] == "shrink"
        assert captured[-1]["margins"] == "standard"
        assert captured[-1]["orientation"] == "landscape"
        assert captured[-1]["include_annotations"] is False

        # 4. POST /api/print/native using uploaded bytes & range string + cancelled response
        body2, ctype2 = _multipart_body(
            {"printer": "__cancel_me__", "pages": "1-2"},
            file_bytes=pdf_path.read_bytes(),
        )
        req2 = urllib.request.Request(
            f"{base}/api/print/native",
            data=body2,
            headers={"X-Pdfm-Token": token, "Content-Type": ctype2},
            method="POST",
        )
        with urllib.request.urlopen(req2, timeout=10) as resp2:
            res2 = json.loads(resp2.read().decode("utf-8"))
        assert res2["cancelled"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_native_print_dialog_e2e_browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    lib_dir = tmp_path / "shelf"
    lib_dir.mkdir(parents=True, exist_ok=True)
    _make_sample_pdf(lib_dir / "Native_Vector_Test.pdf")

    captured: list[dict] = []

    def fake_caps():
        return {
            "available": True,
            "engine": "win32-pdfium",
            "printers": [
                {"name": "HP LaserJet Pro", "is_default": True, "status": "ready"},
                {"name": "Canon Pixma", "is_default": False, "status": "ready"},
            ],
            "default_printer": "HP LaserJet Pro",
            "supports_system_dialog": True,
        }

    def fake_print_native(prepared_path, **kwargs):
        raw_bytes = Path(prepared_path).read_bytes()
        reader = PdfReader(io.BytesIO(raw_bytes))
        captured.append({
            "num_pages": len(reader.pages),
            "text": "\n".join((p.extract_text() or "") for p in reader.pages),
            "kwargs": kwargs,
        })
        return {
            "ok": True,
            "cancelled": False,
            "engine": "win32-pdfium",
            "printer": kwargs.get("printer_name") or "HP LaserJet Pro",
            "pages": len(reader.pages),
        }

    monkeypatch.setattr(printing, "native_print_capabilities", fake_caps)
    monkeypatch.setattr(printing, "print_pdf_native", fake_print_native)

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
        with sync_playwright() as pw:
            launch_errors = []
            browser = None
            for kwargs in (
                {"args": ["--no-sandbox"]},
                {"args": ["--no-sandbox", "--disable-dev-shm-usage"]},
                {"executable_path": "/usr/bin/google-chrome", "args": ["--no-sandbox"]},
            ):
                try:
                    browser = pw.chromium.launch(**kwargs)
                    break
                except Exception as exc:
                    launch_errors.append(str(exc))
            if browser is None:
                raise RuntimeError("Could not launch Chromium:\n" + "\n".join(launch_errors))

            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                console_errors: list[str] = []
                page_errors: list[str] = []
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))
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

                print_btn.click()
                dlg = page.locator("dialog.rd-dialog[open]")
                dlg.wait_for(state="visible", timeout=5000)

                dest_sel = dlg.locator("label.rd-field", has_text="Destination").locator("select")
                dpi_field = dlg.locator("label.rd-field", has_text="Print quality")
                copies_input = dlg.locator("label.rd-field", has_text="Copies").locator("input")
                duplex_sel = dlg.locator("label.rd-field", has_text="Two-sided").locator("select")
                badge = dlg.locator(".rd-print-badge")

                assert dest_sel.input_value() == "HP LaserJet Pro"
                assert "Native Vector" in badge.inner_text()
                assert copies_input.is_visible()
                assert not dpi_field.is_visible()

                # Switching to browser preview toggles DPI visible & hides native-only controls
                dest_sel.select_option("browser")
                assert dpi_field.is_visible()
                assert not copies_input.is_visible()
                assert "Browser Print Preview" in badge.inner_text()

                # Switch back to native printer, customize options, and print
                dest_sel.select_option("HP LaserJet Pro")
                assert not dpi_field.is_visible()
                copies_input.fill("2")
                duplex_sel.select_option("long")
                dlg.locator("label.rd-field", has_text="Page sizing").locator("select").select_option("fit")
                dlg.locator("label.rd-field", has_text="Margins").locator("select").select_option("safe")
                dlg.locator('button[value="print"]').click()
                dlg.wait_for(state="hidden", timeout=5000)

                page.locator(".rd-toast", has_text="Native Vector").wait_for(state="visible", timeout=10000)
                assert len(captured) == 1
                assert captured[0]["num_pages"] == 3
                assert "NATIVE_PRINT_PAGE_1_PORTRAIT" in captured[0]["text"]
                assert "NATIVE_PRINT_PAGE_2_LANDSCAPE" in captured[0]["text"]
                assert captured[0]["kwargs"]["printer_name"] == "HP LaserJet Pro"
                assert captured[0]["kwargs"]["copies"] == 2
                assert captured[0]["kwargs"]["duplex"] == "long"
                assert captured[0]["kwargs"]["fit_mode"] == "fit"
                assert captured[0]["kwargs"]["margins"] == "safe"
                assert not page_errors, f"Uncaught page errors: {page_errors}"
                assert not console_errors, f"Console errors: {console_errors}"
            finally:
                browser.close()
    finally:
        srv.shutdown()
        srv.server_close()
