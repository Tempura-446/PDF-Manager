# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The interface upgrades of 3.8.0 (upgrades38.js drives the app in a headless Chromium)."""

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from pdfmanager import appdata, gui

HERE = Path(__file__).parent


def a_pdf(path, pages):
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setTitle(path.stem)
    for n in range(pages):
        c.setFont("Helvetica", 18)
        c.drawString(72, 700, f"Page {n + 1} of the report")
        c.showPage()
    c.save()
    return path


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    folder = tmp_path_factory.mktemp("upgrades")
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=folder).returncode:
        pytest.skip("needs Node.js with Playwright")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(appdata, "data_dir", lambda: folder / "appdata")
        srv, url = gui.make_server()
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            opened = srv.RequestHandlerClass.opened
            cfg = {"report": opened.add(a_pdf(folder / "Report.pdf", 5)), "shots": os.environ.get("ZPDF_SHOTS"),
                   "only": os.environ.get("ZPDF_ONLY")}
            run = subprocess.run([node, str(HERE / "upgrades38.js"), url, json.dumps(cfg)],
                                 capture_output=True, text=True, encoding="utf-8", cwd=folder, timeout=240)
        finally:
            srv.shutdown()
            srv.server_close()
    assert run.returncode == 0, run.stderr
    found = json.loads(run.stdout.strip().splitlines()[-1])
    assert found["errors"] == []
    return found


def test_edit_has_its_own_button(seen):
    edit = seen["edit"]
    tools = ["Edit text", "Edit pictures", "Links", "Redact"]
    first = edit["edit"]
    assert first["shown"] and first["name"] == "Edit" and first["mode"] == "EDITTEXT" and first["pressed"] == ["Edit"], first
    assert first["tools"][1:] == tools and first["lines"] == 1, first
    assert edit["opened"], "a click on a line opens it to change"
    marks = edit["annotate"]
    assert marks["name"] == "Annotate" and marks["mode"] == "NONE" and marks["pressed"] == ["Annotate & sign"], marks
    assert "Highlight" in marks["tools"] and not set(tools) & set(marks["tools"]), marks
    assert edit["draw"]["mode"] == "INK"
    assert edit["back"]["mode"] == "EDITTEXT" and edit["back"]["pressed"] == ["Edit"], "Draw is put away"
    assert edit["escape"]["shown"] and edit["escape"]["mode"] == "NONE" and edit["escape"]["name"] == "Edit"
    assert not edit["closed"]["shown"] and edit["closed"]["pressed"] == [] and edit["closed"]["focus"] == "Edit"
    assert edit["redact"]["name"] == "Edit" and edit["redact"]["mode"] == "REDACT"
    assert edit["afterFind"] == edit["redact"]
    assert not {width: over for width, over in edit["fits"].items() if any(over)}
