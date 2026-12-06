# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for v0.98.0 Obsidian / Notion Knowledge-Base Export Bundle."""
from __future__ import annotations

import json
import threading
import urllib.request
import zipfile
from pathlib import Path

from reportlab.pdfgen import canvas

from pdfmanager import cli, gui, markdown_export
from pdfmanager.server.operations import catalog

STATIC = Path(__file__).resolve().parents[1] / "pdfmanager" / "static"


def _make_sample_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path))
    c.setTitle("Architecture Notes")
    c.setAuthor("ZPDF Team")
    c.drawString(72, 750, "System Overview")
    c.drawString(72, 725, "ZPDF runs 100% locally with zero cloud uploads.")
    c.showPage()
    c.save()
    return path


def _start_server():
    server, _ = gui.make_server(port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", server.token


def test_knowledge_bundle_obsidian_and_notion(tmp_path):
    pdf = _make_sample_pdf(tmp_path / "arch.pdf")

    # Format callouts unit check
    sample_notes = [{"page": 1, "kind": "Highlight", "author": "Alice", "marked": "Zero cloud", "text": "Key privacy promise"}]
    obs_md = markdown_export._format_notes_section(sample_notes, style="obsidian")
    assert "> [!quote] Page 1 · Highlight (Alice)" in obs_md
    assert "**Note:** Key privacy promise" in obs_md

    not_md = markdown_export._format_notes_section(sample_notes, style="notion")
    assert "### Page 1 · Highlight (Alice)" in not_md

    # Full ZIP bundle export
    out_zip = tmp_path / "arch_obsidian.zip"
    st = markdown_export.export_knowledge_bundle(pdf, out_zip, style="obsidian")
    assert out_zip.is_file()
    assert st["style"] == "obsidian"
    with zipfile.ZipFile(out_zip) as zf:
        names = zf.namelist()
        assert "arch.md" in names
        md_text = zf.read("arch.md").decode("utf-8")
    assert md_text.startswith("---\n")
    assert "Architecture Notes" in md_text
    assert "System Overview" in md_text


def test_knowledge_bundle_cli_and_http(tmp_path):
    pdf = _make_sample_pdf(tmp_path / "notes.pdf")

    # CLI
    cli_zip = tmp_path / "cli_bundle.zip"
    rc = cli.main(["kb-bundle", str(pdf), "-o", str(cli_zip), "--style", "notion"])
    assert rc == 0
    assert zipfile.is_zipfile(cli_zip)

    # HTTP POST /api/export/kb-bundle
    server, base, tok = _start_server()
    try:
        fid = server.RequestHandlerClass.opened.add(pdf)
        req = urllib.request.Request(
            f"{base}/api/export/kb-bundle",
            data=json.dumps({"id": fid, "style": "obsidian"}).encode("utf-8"),
            headers={"X-Pdfm-Token": tok, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            fname = resp.headers.get("X-Pdfm-Filename", "")
        assert raw[:2] == b"PK"
        assert "bundle.zip" in fname
    finally:
        server.shutdown()
        server.server_close()


def test_knowledge_bundle_catalog_and_wiring():
    op_ids = {op["id"] for op in catalog.OPERATIONS}
    assert "kb-bundle" in op_ids
    reader_js = (STATIC / "reader.js").read_text(encoding="utf-8") + "\n" + (STATIC / "reader-tools.js").read_text(encoding="utf-8")
    app_core = (STATIC / "app-core.js").read_text(encoding="utf-8")
    assert "exportKnowledgeBundle" in reader_js
    assert "/api/export/kb-bundle" in reader_js
    assert '"kb-bundle":' in app_core
