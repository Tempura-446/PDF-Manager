# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Crop in the reader: the frame lands on what it was drawn around, also in
a turned view (cropui.js drives the reader in a headless Chromium)."""

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name

from pdfmanager import gui

HERE = Path(__file__).parent


def test_crop_in_a_turned_view_of_a_page_that_was_cropped_before(tmp_path):
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=tmp_path).returncode:
        pytest.skip("needs Node.js with Playwright")
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(400, 300))
    page = pdf.pages[0]
    page.Resources = Dictionary(Font=Dictionary(F=pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))))
    page.Contents = pdf.make_stream(b"BT /F 14 Tf 130 150 Td (Here) Tj 60 -40 Td (Elsewhere) Tj ET")
    page.CropBox = Array([50, 90, 250, 190])
    with pdf.open_outline() as outline:
        outline.root.append(pikepdf.OutlineItem("Chapter", 0))
    pdf.save(tmp_path / "Plan.pdf")
    srv, url = gui.make_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ident = srv.RequestHandlerClass.opened.add(tmp_path / "Plan.pdf")
        run = subprocess.run([node, str(HERE / "cropui.js"), url, ident, os.environ.get("ZPDF_SHOTS", "")],
                             capture_output=True, text=True, cwd=tmp_path, timeout=180)
    finally:
        srv.shutdown()
        srv.server_close()
    assert run.returncode == 0, run.stderr
    seen = json.loads(run.stdout.strip().splitlines()[-1])
    assert seen["errors"] == [] and seen["before"] == ["Here", "Elsewhere"]
    kept, removed = seen["runs"]
    for done in (kept, removed):
        assert done["chapters"] == ["Chapter"] and 30 < done["size"][0] < 45 and done["size"][1] < 30, done
    # (The reader leaves out words that are out of sight; what the files hold: test_crop_remove.py.)
    assert kept["words"] == ["Here"] and "still in the file" in kept["said"]
    assert removed["words"] == ["Here"] and "no longer in the file" in removed["said"]
