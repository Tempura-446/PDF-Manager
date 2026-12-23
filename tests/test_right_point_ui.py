# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The reader says how sure a measurement is (rightpoint.js drives it in a
browser; docs/superpowers/specs/2026-12-23-measuring-right-point-design.md)."""

import json
import shutil
import subprocess
import threading
from pathlib import Path

import pikepdf
import pytest

from pdfmanager import gui

HERE = Path(__file__).parent
GAP = 100 / 25.4 * 72 / 100   # 100 mm at 1:100


def drawing(folder):
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(500, 400))
    page.Contents = pdf.make_stream(f"0.3 w 50 150 m 50 250 l S 250 150 m 250 250 l S {250 + GAP:.6f} 150 m {250 + GAP:.6f} 250 l S".encode())
    path = folder / "walls.pdf"
    pdf.save(path)
    return path


def test_measuring_says_when_it_is_not_sure(tmp_path):
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=tmp_path).returncode:
        pytest.skip("needs Node.js with Playwright")
    srv, url = gui.make_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ident = srv.RequestHandlerClass.opened.add(drawing(tmp_path))
        run = subprocess.run([node, str(HERE / "rightpoint.js"), url, ident], capture_output=True, text=True, encoding="utf-8", timeout=180)
    finally:
        srv.shutdown()
        srv.server_close()
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert not out["errors"], out["errors"]

    assert out["hint"].startswith("end of line") and "2 points within 100 mm" in out["hint"] and "Tab: next" in out["hint"]
    assert out["loupe"]
    assert out["doubt"]["rows"] == [["7.056 m", "±100 mmCheck"]]
    assert out["doubt"]["labels"] == ["7.056 m ±100 mm"]
    assert out["doubt"]["pts"] == [[50, 150], [250, 150]]          # exactly on the ends

    assert out["zoomed"] * 96 / 72 * GAP > 30 and out["shown"]     # (apart enough to see which is which)
    assert out["kept"] == [["7.056 m"]] and out["undone"] == [["7.056 m", "±100 mmCheck"]]

    assert "points within" not in out["tabHint"]
    assert out["tabbed"]["rows"] == [["7.156 m"]]
    assert out["tabbed"]["pts"][1] == pytest.approx([250 + GAP, 150], abs=0.001)

    assert out["same"][0] == 1 and "the point you started from" in out["same"][1]
    assert out["free"][0].startswith("3.6") and out["free"][1].endswith("placed by hand") and out["free"][1].startswith("±")

    assert out["movedWhole"] and out["nudged"][1].endswith("placed by hand")
    assert out["older"] == ["7.156 m"] * 3

    assert out["choices"] == ["Automatic (1 mm)", "1 cm", "5 mm", "1 mm", "0.1 mm", "0.01 mm"]
    assert out["fine"] == ["7.15556 m"] and out["coarse"] == ["7.16 m"]
