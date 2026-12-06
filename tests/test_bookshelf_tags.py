# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for v0.96.0 Bookshelf 2.0 (Favorites, Custom Tags, Offline Auto-Tagging)."""
from __future__ import annotations

import json
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from reportlab.pdfgen import canvas

from pdfmanager import bookshelf, gui

STATIC = Path(__file__).resolve().parents[1] / "pdfmanager" / "static"


def _make_pdf(path: Path, lines: list[str]) -> Path:
    c = canvas.Canvas(str(path))
    y = 750
    for line in lines:
        c.drawString(72, y, line)
        y -= 20
    c.showPage()
    c.save()
    return path


def _start_server():
    server, _ = gui.make_server(port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", server.token


def test_favorites_tags_and_auto_tag_http_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(bookshelf, "_config_path", lambda: tmp_path / "bookshelf.json")
    monkeypatch.setattr(bookshelf, "_meta_path", lambda: tmp_path / "bookshelf-meta.json")
    monkeypatch.setattr(bookshelf, "_progress_path", lambda: tmp_path / "reading-progress.json")

    lib = tmp_path / "lib"
    lib.mkdir()
    _make_pdf(lib / "acme_invoice_2026.pdf", ["TAX INVOICE", "Subtotal: $500", "Total Due: $540"])
    _make_pdf(lib / "master_agreement.pdf", ["This Agreement hereinafter sets forth Governing Law and Indemnity."])
    (lib / "one_piece_vol1.cbz").write_bytes(b"PK\x05\x06" + b"\x00" * 18)

    bookshelf.add_folder(lib)
    initial = bookshelf.scan_library()
    assert len(initial["items"]) == 3
    by_name = {it["name"]: it for it in initial["items"]}
    inv_id = by_name["acme_invoice_2026.pdf"]["id"]
    agr_id = by_name["master_agreement.pdf"]["id"]

    server, base, tok = _start_server()
    try:
        # 1. Toggle favorite on invoice
        req = urllib.request.Request(
            f"{base}/api/library/favorite",
            data=json.dumps({"id": inv_id}).encode("utf-8"),
            headers={"X-Pdfm-Token": tok, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            fav = json.loads(resp.read().decode("utf-8"))
        assert fav["favorite"] is True

        # 2. Set custom tag on agreement
        req = urllib.request.Request(
            f"{base}/api/library/tags",
            data=json.dumps({"id": agr_id, "tags": "Priority, Q4 Review, priority"}).encode("utf-8"),
            headers={"X-Pdfm-Token": tok, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            tagged = json.loads(resp.read().decode("utf-8"))
        assert tagged["tags"] == ["Priority", "Q4 Review"]

        # 3. Auto-tag entire library (preserving user tags)
        req = urllib.request.Request(
            f"{base}/api/library/auto-tag",
            data=b"{}",
            headers={"X-Pdfm-Token": tok, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            auto = json.loads(resp.read().decode("utf-8"))
        assert auto["total_books"] == 3
        assert auto["tagged_books"] == 3

        # 4. Filter GET /api/library?favorite=1
        req = urllib.request.Request(f"{base}/api/library?favorite=1", headers={"X-Pdfm-Token": tok})
        with urllib.request.urlopen(req, timeout=5) as resp:
            fav_list = json.loads(resp.read().decode("utf-8"))
        assert fav_list["favorites_count"] == 1
        assert [it["name"] for it in fav_list["items"]] == ["acme_invoice_2026.pdf"]
        assert "Invoices & Receipts" in fav_list["items"][0]["tags"]

        # 5. Filter GET /api/library?tag=Contracts%20%26%20Legal
        tag_q = urllib.parse.quote("Contracts & Legal")
        req = urllib.request.Request(f"{base}/api/library?tag={tag_q}", headers={"X-Pdfm-Token": tok})
        with urllib.request.urlopen(req, timeout=5) as resp:
            tag_list = json.loads(resp.read().decode("utf-8"))
        assert [it["name"] for it in tag_list["items"]] == ["master_agreement.pdf"]
        # Custom tag preserved alongside auto-tag
        assert "Priority" in tag_list["items"][0]["tags"]
        assert "Contracts & Legal" in tag_list["items"][0]["tags"]
    finally:
        server.shutdown()
        server.server_close()


def test_bookshelf_2_frontend_wiring():
    tools_js = (STATIC / "tools.js").read_text(encoding="utf-8") + "\n" + (STATIC / "bookshelf-ui.js").read_text(encoding="utf-8")
    app_css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert "/api/library/favorite" in tools_js
    assert "/api/library/tags" in tools_js
    assert "/api/library/auto-tag" in tools_js
    assert "shelf-tags-bar" in tools_js
    assert "shelf-fav-btn" in app_css
    assert "shelf-tag-pill" in app_css
