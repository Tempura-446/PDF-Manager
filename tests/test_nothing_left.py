# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What a tool takes out of a document is gone from the file, not only from view."""

import re

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject

from pdfmanager import archive, core, risks


@pytest.fixture
def full(tmp_path):
    """A page with an attached file, a script, a comment and details, each with a word of its own."""
    path = tmp_path / "full.pdf"
    pdf = pikepdf.new()
    for number in (1, 2):
        pdf.add_blank_page(page_size=(300, 300))
        pdf.pages[-1].Contents = pdf.make_stream(f"BT (PAGE{number}SECRET) Tj ET".encode())
    pdf.attachments["a.exe"] = pikepdf.AttachedFileSpec(pdf, b"ATTACHEDSECRET", filename="a.exe")
    pdf.Root.OpenAction = pdf.make_indirect(Dictionary(S=Name.JavaScript, JS=pdf.make_stream(b"SCRIPTSECRET")))
    pdf.docinfo["/Author"] = "AUTHORSECRET"
    look = pdf.make_stream(b"BT (LOOKSECRET) Tj ET", Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 9, 9])
    pdf.pages[0].Annots = pdf.make_indirect(Array([pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Text, Rect=[10, 10, 30, 30], Contents="COMMENTSECRET", AP=Dictionary(N=look)))]))
    pdf.save(path)
    return path


def _left(path):
    """The secrets anywhere in the file's objects, linked or not."""
    with pikepdf.open(path) as pdf:
        data = b"\n".join(o.read_bytes() if isinstance(o, pikepdf.Stream) else repr(o).encode() for o in pdf.objects)
    return {word.decode() for word in re.findall(rb"([A-Z]+\d?)SECRET", data)}


def test_the_file_has_all_of_them(full):
    assert _left(full) == {"PAGE1", "PAGE2", "ATTACHED", "SCRIPT", "AUTHOR", "COMMENT", "LOOK"}


def test_remove_hidden_data(full, tmp_path):
    archive.sanitize(full, tmp_path / "o.pdf")
    assert _left(tmp_path / "o.pdf") == {"PAGE1", "PAGE2", "COMMENT", "LOOK"}
    archive.sanitize(full, tmp_path / "o.pdf", comments=True)
    assert _left(tmp_path / "o.pdf") == {"PAGE1", "PAGE2"}


def test_make_safe(full, tmp_path):
    assert [r["count"] for r in risks.check(full)["risks"] if r["kind"] == "attachments"] == [1]
    assert risks.make_safe(full, tmp_path / "o.pdf")["attachments"] == 1
    assert _left(tmp_path / "o.pdf") == {"PAGE1", "PAGE2", "AUTHOR", "COMMENT", "LOOK"}


def test_delete_pages(full, tmp_path):
    core.delete_pages(full, tmp_path / "o.pdf", "1")
    assert not _left(tmp_path / "o.pdf") & {"PAGE1", "COMMENT", "LOOK"} and "PAGE2" in _left(tmp_path / "o.pdf")


@pytest.mark.parametrize("password", [None, "secret"])
def test_only_what_is_used_is_written(full, tmp_path, password):
    writer = PdfWriter(clone_from=PdfReader(full))
    writer._add_object(DictionaryObject({NameObject("/Old"): TextStringObject("OLDSECRET")}))
    kept = writer._add_object(DictionaryObject({NameObject("/New"): TextStringObject("NEWSECRET")}))
    writer._root_object[NameObject("/Extra")] = kept
    if password:
        writer.encrypt(password)
    objects = list(writer._objects)
    core._write(writer, tmp_path / "o.pdf")
    assert writer._objects == objects and "_write_pdf_structure" not in vars(writer)  # as it was
    with pikepdf.open(tmp_path / "o.pdf", password=password or "") as pdf:
        assert pdf.check_pdf_syntax() == [] and len(pdf.pages) == 2 and str(pdf.docinfo["/Author"]) == "AUTHORSECRET"
        said = " ".join(repr(o) for o in pdf.objects if not isinstance(o, pikepdf.Stream))
        assert "NEWSECRET" in said and "OLDSECRET" not in said


@pytest.mark.parametrize("place", ["document", "page"])
def test_a_program_that_is_only_associated_with_a_part(tmp_path, place):
    """Not in the list of attached files, but readers offer it all the same."""
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(300, 300))
    files = [pdf.make_indirect(Dictionary(Type=Name.Filespec, F=name, UF=name, EF=Dictionary(
        F=pdf.make_stream(data, Type=Name.EmbeddedFile)))) for name, data in (("a.exe", b"PROGRAMSECRET"), ("b.txt", b"NOTESECRET"))]
    (pdf.Root if place == "document" else pdf.pages[0].obj).AF = Array(files)
    pdf.save(tmp_path / "p.pdf")
    assert [r["examples"] for r in risks.check(tmp_path / "p.pdf")["risks"]] == [["a.exe"]]
    assert risks.make_safe(tmp_path / "p.pdf", tmp_path / "o.pdf")["attachments"] == 1
    assert _left(tmp_path / "o.pdf") == {"NOTE"} and risks.check(tmp_path / "o.pdf")["risks"] == []
    archive.sanitize(tmp_path / "p.pdf", tmp_path / "o.pdf")
    assert _left(tmp_path / "o.pdf") == set()
