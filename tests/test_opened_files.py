# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Pictures, Office files, texts and books opened in the reader are shown as a
PDF: the side panel knows them and every tool takes them, like a PDF."""

import json
import threading
import urllib.error
import urllib.request
import uuid
import zipfile

import pytest
from PIL import Image

from pdfmanager import filefacts, gui
from pdfmanager.server.operations.catalog import OPERATIONS


def make(folder, kind):
    path = folder / f"My file.{kind}"
    if kind == "md":
        path.write_text("# Title\n\nName: ____________________\n\nSome text")
    elif kind == "csv":
        path.write_text("a,b\n1,2\n")
    elif kind == "html":
        path.write_text("<h1>Title</h1><p>Some text</p>")
    elif kind == "png":
        Image.new("RGB", (300, 200), "red").save(path)
    elif kind == "docx":
        office = "http://schemas.openxmlformats.org"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("[Content_Types].xml", f'<Types xmlns="{office}/package/2006/content-types">'
                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                       '<Override PartName="/word/document.xml" ContentType='
                       '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", f'<Relationships xmlns="{office}/package/2006/relationships"><Relationship Id="r1" '
                       f'Type="{office}/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
            z.writestr("word/document.xml", f'<w:document xmlns:w="{office}/wordprocessingml/2006/main"><w:body><w:p><w:r>'
                       "<w:t>Some text</w:t></w:r></w:p></w:body></w:document>")
    elif kind == "fb2":
        path.write_text('<?xml version="1.0"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
                        "<body><section><title><p>One</p></title><p>Some text</p></section></body></FictionBook>")
    elif kind == "cbz":
        with zipfile.ZipFile(path, "w") as z:
            for n in range(2):
                Image.new("RGB", (200, 300), "blue").save(folder / "p.png")
                z.write(folder / "p.png", f"{n}.png")
    return path


KINDS = ("md", "fb2", "csv", "html", "png", "docx", "cbz")


@pytest.fixture
def app():
    server, url = gui.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, token = url.split("/#token=")

    def ask(path, fields=None, files=()):
        body, headers = None, {"X-Pdfm-Token": token}
        if fields is not None:
            mark = uuid.uuid4().hex
            headers["Content-Type"] = "multipart/form-data; boundary=" + mark
            body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                            for k, v in fields.items())
            body += b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{n}"; filename="{f}"\r\n\r\n'.encode()
                             + data + b"\r\n" for n, f, data in files) + f"--{mark}--\r\n".encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(base + path, data=body, headers=headers), timeout=120) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    ask.open = server.RequestHandlerClass.opened.add
    yield ask
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_opened_file_is_known_and_every_tool_takes_it(app, tmp_path, kind):
    key = app.open(make(tmp_path, kind))
    code, data, _ = app("/api/facts/" + key)
    facts = json.loads(data)
    assert code == 200 and facts["pages"] == (2 if kind == "cbz" else 1), facts
    assert not facts.get("error") and "repair" not in [s["op"] for s in facts["suggestions"]]
    for op, options in (("rotate", {"degrees": "90"}), ("compress", {}), ("extract", {"pages": "1"})):
        code, data, headers = app("/api/run", {"op": op, "ids": key, **options})
        assert code == 200, (op, data[:300])
        assert data[:5] == b"%PDF-", (op, data[:80])
        assert headers["X-Pdfm-Filename"].lower().startswith("my%20file"), headers["X-Pdfm-Filename"]


@pytest.mark.parametrize("path, fields", [
    ("/api/preflight/check", {}), ("/api/preflight/preview", {}), ("/api/preflight/inkmap", {}),
    ("/api/sign/verify", {}), ("/api/form/detect", {}), ("/api/form/fillable", {}),
])
def test_the_readers_own_looks_take_it(app, tmp_path, path, fields):
    key = app.open(make(tmp_path, "md"))
    code, data, _ = app(path, {"id": key, **fields})
    if path == "/api/form/fillable" and code == 400:
        assert b"no fields found" in data  # (read, and nothing to fill in)
    else:
        assert code == 200, data[:300]


def test_two_opened_files_are_compared(app, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    old, new = make(tmp_path / "a", "md"), make(tmp_path / "b", "md")
    new.write_text("# Title\n\nOther text")
    code, data, _ = app("/api/reader/compare", {"old_id": app.open(old), "new_id": app.open(new)})
    assert code == 200, data[:300]


def test_a_tool_for_that_kind_gets_the_file_itself(app, tmp_path):
    """Books to PDF, pictures to PDF and so on read the original, not the PDF made to show it."""
    for op, kind in (("ebook-to-pdf", "fb2"), ("from-images", "png")):
        code, data, _ = app("/api/run", {"op": op, "ids": app.open(make(tmp_path, kind))})
        assert code == 200, (op, data[:300])
    assert {o["files"] for o in OPERATIONS} <= {
        "reader", "pdf", "pdf2", "scan", "images", "ebook", "manga", "web", "office", "drawing", None}


def test_recent_doesnt_convert_a_file_to_say_what_it_is(tmp_path, monkeypatch):
    path = make(tmp_path, "md")
    from pdfmanager import universal

    monkeypatch.setattr(universal, "to_pdf_bytes_cached", lambda p: pytest.fail("converted"))
    seen = filefacts.remembered(path, convert=False)
    assert seen == {"size": path.stat().st_size, "pages": None, "later": True}
    monkeypatch.undo()
    assert filefacts.remembered(path)["pages"] == 1
    assert filefacts.remembered(path, convert=False)["pages"] == 1  # known by now


def test_a_file_that_isnt_what_it_says_is_still_said(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not a picture")
    assert filefacts.facts(bad)["error"] == "can't be read"


def test_the_original_is_never_changed(app, tmp_path):
    path = make(tmp_path, "png")
    before = path.read_bytes()
    app("/api/run", {"op": "rotate", "ids": app.open(path), "degrees": "90"})
    assert path.read_bytes() == before
