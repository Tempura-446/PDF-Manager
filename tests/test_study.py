# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for v0.97.0 Study & Research Mode (Anki Flashcards & Study Guide export)."""
from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

from reportlab.pdfgen import canvas

from pdfmanager import cli, gui, study
from pdfmanager.server.operations import catalog

STATIC = Path(__file__).resolve().parents[1] / "pdfmanager" / "static"


def _make_study_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path))
    lines = [
        "Mitosis: The process of nuclear division producing two genetically identical daughter cells.",
        "Photosynthesis is defined as the conversion of light energy into chemical energy by plants.",
        "The human heart beats approximately 100000 times per day to circulate blood.",
        "Adenosine Triphosphate is a high-energy molecule used across cellular metabolism.",
    ]
    y = 750
    for ln in lines:
        c.drawString(60, y, ln)
        y -= 24
    c.showPage()
    c.save()
    return path


def _start_server():
    server, _ = gui.make_server(port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", server.token


def test_study_exporters_all_formats(tmp_path):
    pdf = _make_study_pdf(tmp_path / "biology_ch1.pdf")
    deck = study.generate_flashcards(pdf, max_cards=20)
    assert len(deck["cards"]) >= 3
    assert any(c["kind"] == "definition" for c in deck["cards"])

    tsv_p = study.export_anki_tsv(deck, tmp_path / "deck.tsv")
    tsv_text = tsv_p.read_text(encoding="utf-8")
    assert tsv_text.startswith("#separator:tab\n")
    assert "\t" in tsv_text

    csv_p = study.export_anki_csv(deck, tmp_path / "deck.csv")
    assert "Front,Back,Page,Kind,Tags" in csv_p.read_text(encoding="utf-8")

    md_p = study.export_study_guide_md(deck, tmp_path / "guide.md")
    assert "# Study Guide: biology_ch1.pdf" in md_p.read_text(encoding="utf-8")

    pdf_p = study.export_study_guide_pdf(deck, tmp_path / "guide.pdf")
    assert pdf_p.read_bytes().startswith(b"%PDF-")


def test_study_http_endpoint_and_cli(tmp_path):
    pdf = _make_study_pdf(tmp_path / "notes.pdf")

    # CLI test
    out_tsv = tmp_path / "cli_cards.tsv"
    rc = cli.main(["study", str(pdf), "-o", str(out_tsv), "--format", "tsv"])
    assert rc == 0
    assert out_tsv.is_file() and "#separator:tab" in out_tsv.read_text(encoding="utf-8")

    # HTTP POST /api/study/export (PDF Study Guide)
    server, base, tok = _start_server()
    try:
        fid = server.RequestHandlerClass.opened.add(pdf)
        req = urllib.request.Request(
            f"{base}/api/study/export",
            data=json.dumps({"id": fid, "format": "pdf"}).encode("utf-8"),
            headers={"X-Pdfm-Token": tok, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            fname = resp.headers.get("X-Pdfm-Filename", "")
        assert raw.startswith(b"%PDF-")
        assert "study.pdf" in fname
    finally:
        server.shutdown()
        server.server_close()


def test_study_catalog_and_frontend_wiring():
    op_ids = {op["id"] for op in catalog.OPERATIONS}
    assert "study" in op_ids
    reader_js = (STATIC / "reader.js").read_text(encoding="utf-8") + "\n" + (STATIC / "reader-tools.js").read_text(encoding="utf-8")
    app_core = (STATIC / "app-core.js").read_text(encoding="utf-8")
    assert "exportStudyPack" in reader_js
    assert "/api/study/export" in reader_js
    assert "study:" in app_core
