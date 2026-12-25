# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The reader's bars, Book View and the Bookshelf as people see them
(readingui.js drives the app in a headless Chromium)."""

import json
import os
import shutil
import subprocess
import threading
import zipfile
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


def a_book(path, chapters=3):
    """An EPUB without a cover, each chapter several screens long."""
    text = "".join(f"<p>{'The river rose over the meadow that spring and the mill stood empty. ' * 8}</p>" for _ in range(14))
    items = "".join(f'<item id="c{n}" href="c{n}.xhtml" media-type="application/xhtml+xml"/>' for n in range(chapters))
    spine = "".join(f'<itemref idref="c{n}"/>' for n in range(chapters))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="b.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("b.opf", '<package version="3.0" xmlns="http://www.idpf.org/2007/opf" unique-identifier="i">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="i">river</dc:identifier>'
                   '<dc:title>The River</dc:title><dc:creator>A. Writer</dc:creator><dc:language>en</dc:language></metadata>'
                   f'<manifest>{items}</manifest><spine>{spine}</spine></package>')
        for n in range(chapters):
            z.writestr(f"c{n}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Part {n + 1}</title></head>'
                       f"<body><h1>Part {n + 1}</h1>{text}</body></html>")
    return path


def test_bars_book_view_and_bookshelf(tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=tmp_path).returncode:
        pytest.skip("needs Node.js with Playwright")
    monkeypatch.setattr(appdata, "data_dir", lambda: tmp_path / "appdata")
    shelf = tmp_path / "Shelf"
    shelf.mkdir()
    a_pdf(shelf / "Single.pdf", 1)
    a_pdf(shelf / "Six pages.pdf", 6)
    a_book(shelf / "River.epub")
    srv, url = gui.make_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ident = srv.RequestHandlerClass.opened.add(a_pdf(tmp_path / "Quarterly report.pdf", 11))
        run = subprocess.run([node, str(HERE / "readingui.js"), url, ident, str(shelf), os.environ.get("ZPDF_SHOTS", "")],
                             capture_output=True, text=True, cwd=tmp_path, timeout=240)
    finally:
        srv.shutdown()
        srv.server_close()
    assert run.returncode == 0, run.stderr
    seen = json.loads(run.stdout.strip().splitlines()[-1])
    assert seen["errors"] == []

    # Text and pen lines take the colour and size the bar shows, before anything is picked there.
    assert seen["drawn"] == {"shown": "Green", "text": "rgb(31, 138, 59)", "size": 24, "pen": "#1f8a3b"}

    # Nothing in the bars is out of reach, at any width; what has no room is behind their last button.
    # (The smallest windows scroll what's left, with the ends of the bars staying put.)
    for width, bar in seen["bars"].items():
        assert bar["measuring"]["close"] and (bar["measuring"]["over"] <= 1 or int(width) < 700), (width, bar)
        assert bar["circle"], (width, "Circle can be reached", bar)
        assert bar["magnet"], (width, "the magnet's choices can be clicked", bar)
        assert bar["shapes"]["close"] and (bar["shapes"]["over"] <= 1 or int(width) < 800), (width, bar)
        assert bar["toolbar"]["reach"] and not bar["toolbar"]["cut"], (width, bar)
        assert bar["toolbar"]["over"] <= 1 or int(width) < 700, (width, bar)

    # An empty Bookshelf's hint has the room of the whole row; covers on their way show no broken picture.
    assert seen["hint"] > 0.95
    assert seen["waiting"] and all(cover == {"seen": False, "alt": ""} for cover in seen["waiting"]), seen["waiting"]
    assert seen["covers"] == 3

    # Opened and nothing read yet is 0%; one page alone isn't "finished".
    assert "p. 1/6 · 0%" in seen["cards"]["Six pages"], seen["cards"]
    assert "Finished" not in seen["cards"]["Single"] and "%" not in seen["cards"]["Single"], seen["cards"]

    book = seen["book"]
    assert "null" not in book["hero"] and "The River" in book["hero"]
    assert book["start"].startswith("Ch 1/3 · 0% ·"), book
    assert book["middle"].startswith(("Ch 2/3 · 49% ·", "Ch 2/3 · 50% ·", "Ch 2/3 · 51% ·")), book
    assert book["marked"] == book["middle"], "a highlight doesn't move the page"
    assert all(45 <= done <= 55 for done in book["looks"]), book["looks"]
    assert book["again"].split("%")[0] == book["middle"].split("%")[0], "opened again where it was left"
    assert book["end"].startswith("Ch 3/3 · 100% ·") and book["end"].endswith("~0 min left"), book
    # Its own bar at the bottom is free, and the page tools rest while it's open.
    assert book["next"] and not book["pill"], book
    assert book["resting"] == [True] * 6 and book["turned"] == 0, book
    assert book["find"] and book["back"] == [False] * 6 and not book["open"], book
    assert "Finished" in seen["finished"], seen["finished"]
