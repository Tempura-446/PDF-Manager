# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Zooming a filled form in the reader (a browser, Node's Playwright; skipped
where there is none): the text in fields that size it themselves keeps its
size relative to the page, and still fits its box."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdfmanager import forms
from test_reader_open import app  # noqa: F401

HERE = Path(__file__).resolve().parent
LONG = "A value that is much too long for the small box it has been typed in"


def test_field_text_zooms_with_the_page(app, tmp_path):  # noqa: F811
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=tmp_path).returncode:
        pytest.skip("needs Node.js with Playwright")
    base, token, srv = app
    c = canvas.Canvas(str(tmp_path / "plain.pdf"), pagesize=letter)
    c.drawString(72, 740, "Form")
    c.save()
    src = tmp_path / "form.pdf"
    forms.add_fields(tmp_path / "plain.pdf", tmp_path / "empty.pdf", [
        {"page": 1, "type": "text", "name": "Short", "rect": [72, 690, 272, 706]},
        {"page": 1, "type": "text", "name": "Long", "rect": [72, 650, 272, 666]},
        {"page": 1, "type": "multiline", "name": "Notes", "rect": [72, 580, 272, 630]},
        {"page": 1, "type": "text", "name": "Typed", "rect": [72, 540, 272, 556]},
    ])
    forms.fill_form(tmp_path / "empty.pdf", src, {"Short": "Jane", "Long": LONG, "Notes": LONG * 4})
    run = subprocess.run([node, str(HERE / "formzoom.js"), f"{base}/#token={token}", srv.RequestHandlerClass.opened.add(src)],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    if run.returncode and "Executable doesn't exist" in run.stderr:
        pytest.skip("Playwright's browser isn't installed")
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert not out["errors"], out["errors"]
    start, steps = out["steps"]["start"], out["steps"]
    assert start["Long"]["size"] < start["Short"]["size"]  # (made smaller to fit)
    for step, fields in steps.items():
        for name in ("Short", "Long", "Notes"):
            assert fields[name]["size"] == pytest.approx(start[name]["size"], rel=0.08), (step, name, fields)
        assert all(f["fits"] for f in fields.values()), (step, fields)
    # What was typed at one zoom is as large as its box allows at another.
    assert steps["out"]["Typed"]["size"] == pytest.approx(start["Short"]["size"], rel=0.08)
    assert steps["back"]["Typed"]["size"] == pytest.approx(steps["back"]["Long"]["size"], rel=0.25)
