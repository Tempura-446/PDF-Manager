# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Undo pressed right after a change in the reader (undosoon.js drives it in a browser)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from test_form_mode_ui import _two_page_blank, app  # noqa: F401 (the app's fixture)

HERE = Path(__file__).parent


def test_undo_waits_for_the_change_it_takes_back(app, tmp_path):  # noqa: F811
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=tmp_path).returncode:
        pytest.skip("needs Node.js with Playwright")
    blank_id = app[0].RequestHandlerClass.opened.add(_two_page_blank(tmp_path / "blank.pdf"))
    run = subprocess.run([node, str(HERE / "undosoon.js"), app[1], blank_id],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    if run.returncode and "Executable doesn't exist" in run.stderr:
        pytest.skip("Playwright's browser isn't installed")
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["whileWritten"] == 0   # one field added and taken back
    assert out["redone"] == 1
    assert out["added"] == 4
    assert out["threeBack"] == 1
    assert out["twoAgain"] == 3
