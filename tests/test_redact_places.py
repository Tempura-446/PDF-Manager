# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""A blacked-out word in the places a page doesn't show: the check finds it there, and "Clean those too" takes it out."""

import json
import re
import threading
import urllib.request

import pikepdf
import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from pdfmanager import gui, redact
from pdfmanager.cli import main

NAME = "Jane Doe"


def everywhere(path, name=NAME):
    """Three pages; ``name`` stands on the first, and in every hidden place."""
    c = canvas.Canvas(str(path), pagesize=(600, 800))
    c.setTitle(f"Contract with {name}")
    c.setAuthor(name)
    c.setKeywords(f"contract, {name}, 2026")
    c.setSubject("A contract")
    c.drawString(72, 700, f"Between {name} and the firm")
    c.showPage()
    c.drawString(72, 700, "Write to the office")
    c.linkURL(f"mailto:{name.replace(' ', '%20')}@example.com", (72, 690, 200, 712))
    c.linkURL("https://example.com/terms", (72, 640, 200, 662))
    c.showPage()
    c.drawString(72, 700, "The end")
    c.save()
    D, N = pikepdf.Dictionary, pikepdf.Name
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=False) as meta:  # (an older pikepdf drops the subject)
            meta["dc:title"], meta["dc:creator"] = f"Contract with {name}", [name]
            meta["pdf:Keywords"], meta["pdfaid:part"] = f"contract, {name}, 2026", "2"
        second, third = pdf.pages[1], pdf.pages[2]
        figure = pdf.make_indirect(D(Type=N.StructElem, S=N.Figure, Alt=f"Photo of {name}", Pg=second.obj))
        other = pdf.make_indirect(D(Type=N.StructElem, S=N.Figure, Alt="A map", Pg=second.obj))
        pdf.Root.StructTreeRoot = pdf.make_indirect(D(Type=N.StructTreeRoot, K=pikepdf.Array([figure, other])))

        def widget(name_, y, **more):
            return pdf.make_indirect(D(Type=N.Annot, Subtype=N.Widget, T=name_, Rect=[72, y, 300, y + 20], DA="/Helv 12 Tf 0 g", **more))

        fields = [widget("client", 500, FT=N.Tx, V=name, DV=name), widget("signed", 460, FT=N.Tx, V=f"by {name}, manager", TU=f"Signature of {name}"),
                  widget("city", 420, FT=N.Tx, V="Lyon")]
        notes = [pdf.make_indirect(D(Type=N.Annot, Subtype=N.Text, Rect=[400, 600, 420, 620], Contents=f"Ask {name} first", T="Reviewer")),
                 pdf.make_indirect(D(Type=N.Annot, Subtype=N.Text, Rect=[400, 560, 420, 580], Contents="Looks good", T=name)),
                 pdf.make_indirect(D(Type=N.Annot, Subtype=N.FreeText, Rect=[72, 300, 300, 330], Contents=f"{name} agreed", DA="/Helv 12 Tf 0 g"))]
        third.Annots = pikepdf.Array(fields + notes)
        pdf.Root.AcroForm = pdf.make_indirect(D(Fields=pikepdf.Array(fields), DA="/Helv 12 Tf 0 g"))
        pdf.attachments["letter.txt"] = f"Dear {name}".encode()
        pdf.attachments["prices.txt"] = b"All 5"
        pdf.save(path)
    return path


def everything_in(path):
    """All the text of a file: its objects' strings and its streams."""
    said = []
    with pikepdf.open(path) as pdf:
        def walk(thing, depth=0):
            if isinstance(thing, pikepdf.String):
                said.append(str(thing))
            elif isinstance(thing, (pikepdf.Dictionary, pikepdf.Stream)) and depth < 5:
                for value in dict(thing).values():
                    walk(value, depth + 1)
            elif isinstance(thing, pikepdf.Array) and depth < 5:
                for value in thing:
                    walk(value, depth + 1)
        for obj in pdf.objects:
            walk(obj)
            if isinstance(obj, pikepdf.Stream):
                said.append(obj.read_bytes().decode("latin-1"))
        walk(pdf.trailer)
    return "\n".join(said)


PLACES = {"the document's details (title)", "the document's details (author)", "the document's details (keywords)",
          "the document's details (XMP)", "a form field (client)", "a form field (signed)", "a comment on page 3",
          "a link on page 2", "a description for screen readers", "inside attached file (letter.txt)"}


def test_the_check_finds_every_hidden_place(tmp_path):
    report = redact.redact(everywhere(tmp_path / "a.pdf"), tmp_path / "b.pdf", terms=[NAME])
    assert {f["where"] for f in report.proof["found"]} == PLACES
    assert not report.proof["clean"] and report.cleaned == []
    words = redact.proof_words(report.proof)
    assert words.startswith("Careful:") and "“Clean those too” takes it out of there" in words, words


def test_clean_those_too(tmp_path):
    out = tmp_path / "b.pdf"
    report = redact.redact(everywhere(tmp_path / "a.pdf"), out, terms=[NAME], clean=True)
    assert report.proof["clean"], report.proof
    assert set(report.cleaned) == PLACES
    left = everything_in(out).lower()
    assert "jane" not in left
    # The rest stays: what else was said there, and everything that doesn't say it.
    reader = PdfReader(out)
    assert reader.metadata.title == "Contract with ███" and reader.metadata.subject == "A contract"
    assert reader.metadata.author is None and reader.metadata["/Keywords"] == "contract, ███, 2026"
    with pikepdf.open(out) as pdf:
        meta = pdf.open_metadata()
        assert meta["dc:title"] == "Contract with ███" and meta["pdfaid:part"] == "2"
        assert sorted(pdf.attachments) == ["prices.txt"]
        assert [str(a.A.URI) for a in pdf.pages[1].Annots] == ["https://example.com/terms"]
        assert [str(k.Alt) for k in pdf.Root.StructTreeRoot.K if "/Alt" in k] == ["A map"]
    fields = reader.get_fields()
    assert not fields["client"].get("/V") and fields["city"]["/V"] == "Lyon"
    assert fields["signed"]["/V"] == "by ***, manager"
    notes = [a.get_object() for a in reader.pages[2]["/Annots"] if a.get_object()["/Subtype"] != "/Widget"]
    assert [(n["/Subtype"], n["/Contents"]) for n in notes] == [("/Text", "Ask ███ first"), ("/Text", "Looks good")]
    said = redact.cleaned_words(report.cleaned)
    assert re.match(r"Also taken out of the document's details \((title|author|keywords), \w+, \w+, XMP\)", said), said
    assert "a link on page 2" in said and "a comment on page 3" in said and re.search(r"form fields \((client, signed|signed, client)\)", said), said
    assert said.endswith("Also removed, because it says it: the attached file letter.txt."), said


def test_only_what_says_it_is_touched(tmp_path):
    """Without a hidden place there's nothing to clean, and a short word is only that word."""
    src = tmp_path / "a.pdf"
    c = canvas.Canvas(str(src), pagesize=(600, 800))
    c.setTitle("Savannah in spring")
    c.drawString(72, 700, "Anna")
    c.save()
    report = redact.redact(src, tmp_path / "b.pdf", boxes={0: [(70, 695, 110, 715)]}, clean=True)
    assert report.proof["clean"] and report.cleaned == [], report.proof["found"]
    assert PdfReader(tmp_path / "b.pdf").metadata.title == "Savannah in spring"


@pytest.mark.parametrize("kind", ["phones", "numbers"])
def test_the_files_own_dates_and_numbers_are_nobodys(tmp_path, kind):
    """A creation date looks like a phone number: it's no find, and stays."""
    src = everywhere(tmp_path / "a.pdf", name="0555 123 4567")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata() as meta:
            meta["xmp:CreateDate"], meta["xmpMM:DocumentID"] = "2026-12-25T00:15:14+00:00", "uuid:12345678-1234-4abc-8def-123456789012"
        pdf.save(src)
    pattern = [redact.PRESETS[kind]]
    report = redact.redact(src, tmp_path / "b.pdf", patterns=pattern)
    assert {f["what"] for f in report.proof["found"]} == {"0555 123 4567"}, report.proof["found"]
    report = redact.redact(src, tmp_path / "c.pdf", patterns=pattern, clean=True)
    assert report.proof["clean"], report.proof
    reader = PdfReader(tmp_path / "c.pdf")
    assert reader.metadata.creation_date is not None
    assert reader.xmp_metadata.xmp_create_date.year == 2026 and "12345678-1234" in reader.xmp_metadata.xmpmm_document_id


def test_a_signature_and_words_split_by_tags(tmp_path):
    """A digital signature that names the person goes with its picture (it doesn't hold any more anyhow)."""
    src = everywhere(tmp_path / "a.pdf", name="Ann Other")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        sig = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, T="Sig1", FT=pikepdf.Name.Sig, Rect=[72, 200, 300, 240],
            V=pikepdf.Dictionary(Type=pikepdf.Name.Sig, Filter=pikepdf.Name("/Adobe.PPKLite"), Name="Ann Other", Contents=b"\x30\x00"),
            AP=pikepdf.Dictionary(N=pdf.make_stream(b"BT (Ann Other) Tj ET", BBox=[0, 0, 100, 20], Subtype=pikepdf.Name.Form))))
        pdf.pages[2].Annots.append(sig)
        pdf.Root.AcroForm.Fields.append(sig)
        pdf.save(src)
    report = redact.redact(src, tmp_path / "b.pdf", terms=["Ann Other"], clean=True)
    assert report.proof["clean"], report.proof
    assert "a form field (Sig1)" in report.cleaned and "Ann Other" not in everything_in(tmp_path / "b.pdf")


def test_command_line(tmp_path, capsys):
    src = everywhere(tmp_path / "a.pdf")
    assert main(["redact", str(src), "-o", str(tmp_path / "b.pdf"), "--text", NAME]) == 0
    assert "--clean-hidden takes it out of there" in capsys.readouterr().out
    assert main(["redact", str(src), "-o", str(tmp_path / "c.pdf"), "--text", NAME, "--clean-hidden"]) == 0
    said = capsys.readouterr().out
    assert "Also taken out of" in said and "Checked: nothing redacted is left" in said
    assert "jane" not in everything_in(tmp_path / "c.pdf").lower()


@pytest.fixture
def app():
    srv, url = gui.make_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield url
    srv.shutdown()
    srv.server_close()


def post(url, path, fields, data):
    base, token = url.split("/#token=")
    edge = "x" * 20
    parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    body = b"".join(parts) + f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'.encode() + data + f"\r\n--{edge}--\r\n".encode()
    req = urllib.request.Request(base + path, body, {"Content-Type": f"multipart/form-data; boundary={edge}", "X-Pdfm-Token": token})
    with urllib.request.urlopen(req) as res:
        return res.read(), json.loads(res.headers["X-Pdfm-Redacted"])


def test_the_reader_is_told_and_can_clean(app, tmp_path):
    """The reader's Black out says where the word still is; a second step takes it out of there."""
    src = everywhere(tmp_path / "a.pdf")
    data, said = post(app, "/api/redact/apply", {"boxes": json.dumps({"1": [[120, 695, 174.5, 712]]})}, src.read_bytes())
    assert said["areas"] == 1 and said["terms"] == [NAME], said
    assert set(said["hidden"]) == PLACES, said
    data, said = post(app, "/api/redact/clean", {"terms": json.dumps(said["terms"])}, data)
    assert set(said["cleaned"]) == PLACES and said["hidden"] == [], said
    (tmp_path / "b.pdf").write_bytes(data)
    assert "jane" not in everything_in(tmp_path / "b.pdf").lower()
    assert "Between" in PdfReader(tmp_path / "b.pdf").pages[0].extract_text()


def test_the_reader_is_told_of_other_pages(app, tmp_path):
    """The same word in the open on another page is said apart: that's seen, and may be meant to stay."""
    src = tmp_path / "a.pdf"
    c = canvas.Canvas(str(src), pagesize=(600, 800))
    for _ in range(2):
        c.drawString(72, 700, "Jane Doe")
        c.showPage()
    c.save()
    _, said = post(app, "/api/redact/apply", {"boxes": json.dumps({"1": [[70, 695, 130, 712]]})}, src.read_bytes())
    assert said["hidden"] == [] and said["shown"] == [2] and said["terms"] == ["Jane Doe"], said


def only_hidden(path):
    """NAME stands on no page any more, but in every hidden place and in a bookmark."""
    everywhere(path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Contents = pdf.make_stream(pdf.pages[0].Contents.read_bytes().replace(NAME.encode(), b"X"))
        with pdf.open_outline() as outline:
            outline.root.append(pikepdf.OutlineItem(f"The case of {NAME}", 0))
        pdf.save(path)
    return path


def test_words_left_only_in_hidden_places_are_found(tmp_path):
    """A file blacked out before: nothing to see on its pages, but the words are still in it."""
    src = only_hidden(tmp_path / "a.pdf")
    report = redact.redact(src, tmp_path / "b.pdf", terms=[NAME])
    assert not report and report.bookmarks == 1
    assert {f["where"] for f in report.proof["found"]} == PLACES
    report = redact.redact(src, tmp_path / "c.pdf", terms=[NAME], clean=True)
    assert not report and set(report.cleaned) == PLACES and report.proof["clean"], report.proof["found"]
    assert "jane" not in everything_in(tmp_path / "c.pdf").lower()
    report = redact.redact(src, tmp_path / "d.pdf", terms=["Nobody"], clean=True)
    assert not report and report.cleaned == [] and report.bookmarks == 0 and report.proof["clean"]


def test_the_tool_and_the_command_line_say_so(tmp_path, capsys):
    from pdfmanager import cli
    from pdfmanager.server.operations import dispatch

    src = only_hidden(tmp_path / "a.pdf")

    def said(**opts):
        ctx = dispatch.FileOpContext(op="redact", src=src, out_dir=tmp_path, out=tmp_path / "out.pdf", opts=opts, password=None, extra_files=[], notes=[])
        dispatch.FILE_OP_HANDLERS["redact"](ctx)
        return ctx.notes

    first, *more = said(terms=NAME)
    assert "stands on no page" in first and "1 bookmark" in first and "nothing matched" not in first
    assert len(more) == 1 and more[0].startswith("Careful:") and "“Clean those too”" in more[0]
    first, *more = said(terms=NAME, clean_hidden="true")
    assert len(more) == 2 and more[0].startswith("Also taken out of") and more[1].startswith("Checked:")
    assert said(terms="Nobody") == ["a.pdf: nothing matched, so nothing was blacked out"]

    cli.main(["redact", str(src), "-o", str(tmp_path / "x.pdf"), "--text", NAME])
    out = capsys.readouterr().out
    assert "Careful:" in out and "--clean-hidden" in out and "nothing found" not in out
    cli.main(["redact", str(src), "-o", str(tmp_path / "y.pdf"), "--text", NAME, "--clean-hidden"])
    assert "taken out of" in capsys.readouterr().out and "jane" not in everything_in(tmp_path / "y.pdf").lower()
    cli.main(["redact", str(src), "-o", str(tmp_path / "z.pdf"), "--text", "Nobody"])
    assert "nothing found to redact" in capsys.readouterr().out
