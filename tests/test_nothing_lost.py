# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What a document has besides its pages is still there afterwards:
bookmarks, form fields, links, layers (and which are off), the tags for
screen readers, page numbers, title, language, attached files, password."""

import io
import threading
import urllib.request

import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, NumberTree, OutlineItem

from pdfmanager import cbz, core, filing, gui, preflight, textlayer, translate
from pdfmanager.cli import main
from pdfmanager.translate import manga


def _document(path, off=True):
    """Four pages (i, ii, 1, 2) with one of everything; page 1 has two marked texts, a form field and a link to page 3."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                        Encoding=Name.WinAnsiEncoding))
    layer = pdf.make_indirect(Dictionary(Type=Name.OCG, Name="Prices"))
    tree = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot, RoleMap=Dictionary(Heading=Name.H1)))
    whole = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Document, P=tree, K=Array()))
    tree.K = whole
    numbers = []
    for n in range(4):
        pdf.add_blank_page(page_size=(400, 500))
        page = pdf.pages[-1].obj
        page.Resources = Dictionary(Font=Dictionary(F=font), Properties=Dictionary(L=layer))
        page.Contents = pdf.make_stream(
            f"/H1 <</MCID 0>> BDC BT /F 18 Tf 40 440 Td (Heading {n + 1}) Tj ET EMC "
            f"/P <</MCID 1>> BDC BT /F 12 Tf 40 400 Td (Text number {n + 1} of the agreement) Tj ET EMC "
            "/OC /L BDC 0 g 40 100 100 50 re f EMC".encode())
        page.StructParents = n
        parts = [pdf.make_indirect(Dictionary(Type=Name.StructElem, S=kind, P=whole, Pg=page, K=mark))
                 for mark, kind in enumerate((Name.Heading, Name.P))]
        whole.K.extend(parts)
        numbers += [n, pdf.make_indirect(Array(parts))]
    pages = [page.obj for page in pdf.pages]
    field = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T="name", V="Typed answer",
                                         DA="/Helv 12 Tf 0 g", Rect=[40, 300, 300, 320], F=4, P=pages[0]))
    link = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Link, Rect=[40, 390, 200, 415], Border=[0, 0, 0],
                                        Dest="target", StructParent=4))
    said = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Link, P=whole, Pg=pages[0],
                                        K=Dictionary(Type=Name.OBJR, Obj=link)))
    whole.K.append(said)
    tree.ParentTree = pdf.make_indirect(Dictionary(Nums=Array([*numbers, 4, said])))
    pages[0].Annots = Array([field, link])
    root = pdf.Root
    root.StructTreeRoot, root.MarkInfo, root.Lang = tree, Dictionary(Marked=True), "en-GB"
    root.AcroForm = Dictionary(Fields=Array([field]), DA="/Helv 12 Tf 0 g", DR=Dictionary(Font=Dictionary(Helv=font)))
    root.OCProperties = Dictionary(OCGs=Array([layer]), D=Dictionary(Order=Array([layer]), OFF=Array([layer] if off else [])))
    root.Names = Dictionary(Dests=Dictionary(Names=Array(["target", Array([pages[2], Name.Fit])])))
    root.PageLabels = Dictionary(Nums=Array([0, Dictionary(S=Name.r), 2, Dictionary(S=Name.D)]))
    root.PageMode, root.ViewerPreferences = Name.UseOutlines, Dictionary(DisplayDocTitle=True)
    pdf.attachments["notes.txt"] = pikepdf.AttachedFileSpec(pdf, b"Attached", filename="notes.txt")
    with pdf.open_outline() as outline:
        outline.root += [OutlineItem("One", 0), OutlineItem("Three", 2)]
        outline.root[0].children.append(OutlineItem("Two", 1))
    pdf.docinfo["/Title"] = "The agreement"
    with pdf.open_metadata() as details:
        details["dc:title"] = "The agreement"
    pdf.save(path)
    return path


@pytest.fixture
def full(tmp_path):
    return _document(tmp_path / "full.pdf")


def _kinds(pdf, page):
    """What the tags say about a page's marks, looked up as a screen reader does."""
    if "/StructParents" not in page.obj:
        return None
    marks = NumberTree(pdf.Root.StructTreeRoot.ParentTree)[int(page.obj.StructParents)]
    return [str(pdf.Root.StructTreeRoot.RoleMap.get(mark.S, mark.S)) for mark in marks]


def _facts(path, password=""):
    with pikepdf.open(path, password=password) as pdf:
        root = pdf.Root
        layers = root.get("/OCProperties")
        with pdf.open_outline() as outline:
            marks = [item.title for top in outline.root for item in (top, *top.children)]
        form = root.get("/AcroForm")
        return {
            "bookmarks": marks,
            "fields": [str(field.V) for field in form.Fields] if form is not None else [],
            "layers off": [str(layer.Name) for layer in layers.D.get("/OFF", [])] if layers is not None else None,
            "tags": [_kinds(pdf, page) for page in pdf.pages] if "/StructTreeRoot" in root else None,
            "numbers": [page.label for page in pdf.pages],
            "title": (str(pdf.docinfo.get("/Title")), root.Metadata.read_bytes().count(b"The agreement")
                      if "/Metadata" in root else 0),
            "language": str(root.get("/Lang")),
            "opens": (str(root.get("/PageMode")), "/ViewerPreferences" in root),
            "attached": list(pdf.attachments),
        }


def _dark(path, page, box, forms=True):
    """How much of a place on a page is dark (0 to 1), as a viewer shows it."""
    doc = pdfium.PdfDocument(path)
    try:
        if forms:
            doc.init_forms()
        image = doc[page].render(scale=1, may_draw_forms=forms).to_pil().convert("L")
        x0, y0, x1, y1 = box
        part = image.crop((x0, image.height - y1, x1, image.height - y0))
        return sum(part.histogram()[:128]) / (part.width * part.height)
    finally:
        doc.close()


ALL = {"bookmarks": ["One", "Two", "Three"], "fields": ["Typed answer"], "layers off": ["Prices"],
       "tags": [["/H1", "/P"]] * 4, "numbers": ["i", "ii", "1", "2"], "title": ("The agreement", 1),
       "language": "en-GB", "opens": ("/UseOutlines", True), "attached": ["notes.txt"]}


def test_the_sample_has_everything(full):
    assert _facts(full) == ALL


@pytest.mark.parametrize("change, expected", [
    (lambda a, b: core.delete_pages(a, b, "2"), {"bookmarks": ["One", "Three"], "numbers": ["i", "1", "2"]}),
    (lambda a, b: core.reverse(a, b), {"numbers": ["2", "1", "ii", "i"]}),
    (lambda a, b: core.select_pages(a, b, "4,1-3"), {"numbers": ["2", "i", "ii", "1"]}),
    (lambda a, b: core.select_pages(a, b, "1,3"), {"bookmarks": ["One", "Three"], "numbers": ["i", "1"], "attached": []}),
    (lambda a, b: core.arrange(a, b, [{"page": 3}, {"page": 1}, {"page": 1}, {"page": 2}, {"page": 4}]),
     {"numbers": ["1", "i", "i", "ii", "2"]}),
])
def test_page_tools(tmp_path, full, change, expected):
    out = tmp_path / "out.pdf"
    change(full, out)
    now = _facts(out)
    marks = now.pop("bookmarks")
    assert sorted(marks) == sorted(expected.get("bookmarks", ALL["bookmarks"]))
    want = {**ALL, "tags": [["/H1", "/P"]] * len(expected["numbers"]), **expected}
    want.pop("bookmarks")
    assert now == want
    assert _dark(out, 0, (40, 100, 140, 150)) == 0  # the layer that is off doesn't show


def test_pages_from_another_file_get_a_number_of_their_own(tmp_path, full):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(100, 100))
    pdf.save(tmp_path / "other.pdf")
    core.arrange(full, tmp_path / "out.pdf", [{"page": 1}, {"file": 1}, {"file": 1}, *({"page": n} for n in (2, 3, 4))],
                 [tmp_path / "other.pdf"])
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        assert [page.label for page in pdf.pages] == ["i", "ia", "ib", "ii", "1", "2"]
        assert list(pdf.attachments) == ["notes.txt"] and str(pdf.docinfo["/Title"]) == "The agreement"
        assert _kinds(pdf, pdf.pages[3]) == ["/H1", "/P"] and "/StructParents" not in pdf.pages[1].obj


def test_what_is_about_deleted_pages_goes_with_them(tmp_path, full):
    core.delete_pages(full, tmp_path / "out.pdf", "1")
    assert _facts(tmp_path / "out.pdf")["fields"] == []
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        kids = pdf.Root.StructTreeRoot.K[0].K
        assert len(kids) == 6 and all(kid.Pg.objgen in {page.obj.objgen for page in pdf.pages} for kid in kids)
        assert sum(1 for obj in pdf.objects if isinstance(obj, Dictionary) and obj.get("/Type") == "/Page") == 3


def test_the_page_it_opens_at(tmp_path, full):
    with pikepdf.open(full, allow_overwriting_input=True) as pdf:
        pdf.Root.OpenAction = Array([pdf.pages[2].obj, Name.Fit])
        pdf.save(full)
    core.delete_pages(full, tmp_path / "out.pdf", "1")
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        assert pdf.Root.OpenAction[0].objgen == pdf.pages[1].obj.objgen
    core.delete_pages(full, tmp_path / "out.pdf", "3")
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        assert "/OpenAction" not in pdf.Root


def test_damaged_lists_do_not_stop_it(tmp_path, full):
    with pikepdf.open(full, allow_overwriting_input=True) as pdf:
        labels = pdf.make_indirect(Dictionary(Nums=Array([0, Dictionary(S=Name.r)])))
        labels.Kids = Array([labels])  # leads back to itself
        pdf.Root.PageLabels = labels
        tag = pdf.Root.StructTreeRoot.K.K[0]
        tag.K = Array([0, tag, None, Name.Odd])
        pdf.Root.OCProperties.D.Order = Array([5, Array([Array([])])])
        pdf.save(full)
    core.delete_pages(full, tmp_path / "out.pdf", "2")
    now = _facts(tmp_path / "out.pdf")
    assert now["numbers"] == ["i", "iii", "iv"] and now["tags"] == [["/H1", "/P"]] * 3
    assert now["layers off"] == ["Prices"]


def test_split_and_merge(tmp_path, full):
    one, two = core.split(full, tmp_path / "parts", every=2)
    first, second = _facts(one), _facts(two)
    assert (first["numbers"], second["numbers"]) == (["i", "ii"], ["1", "2"])
    assert first["tags"] == second["tags"] == [["/H1", "/P"]] * 2
    assert first["layers off"] == second["layers off"] == ["Prices"] and first["language"] == "en-GB"
    # In a merged file every layer keeps its own state, and both files' tags are there.
    shown = _document(tmp_path / "shown.pdf", off=False)
    core.merge([full, shown], tmp_path / "both.pdf")
    both = _facts(tmp_path / "both.pdf")
    assert both["tags"] == [["/H1", "/P"]] * 8 and both["layers off"] == ["Prices"] and both["language"] == "en-GB"
    assert _dark(tmp_path / "both.pdf", 0, (40, 100, 140, 150)) == 0
    assert _dark(tmp_path / "both.pdf", 4, (40, 100, 140, 150)) > .9


def test_two_files_that_name_their_tags_differently(tmp_path, full):
    other = _document(tmp_path / "other.pdf")
    with pikepdf.open(other, allow_overwriting_input=True) as pdf:
        pdf.Root.StructTreeRoot.RoleMap.Heading = Name.H2
        pdf.save(other)
    core.merge([full, other], tmp_path / "both.pdf")
    assert _facts(tmp_path / "both.pdf")["tags"] == [["/H1", "/P"]] * 4 + [["/H2", "/P"]] * 4


def test_a_link_finds_its_tag(tmp_path, full):
    core.delete_pages(full, tmp_path / "out.pdf", "2")
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        link = next(a for a in pdf.pages[0].obj.Annots if a.Subtype == "/Link")
        tag = NumberTree(pdf.Root.StructTreeRoot.ParentTree)[int(link.StructParent)]
        assert tag.S == "/Link" and tag.K[0].Obj.objgen == link.objgen


@pytest.mark.parametrize("make", [lambda a, b: core.n_up(a, b, 2), core.booklet])
def test_several_pages_on_a_sheet(tmp_path, full, make):
    out = tmp_path / "sheets.pdf"
    make(full, out)
    now = _facts(out)
    assert sorted(now["bookmarks"]) == ["One", "Three", "Two"] and now["layers off"] == ["Prices"]
    assert now["title"][0] == "The agreement"
    with pikepdf.open(out) as pdf:
        sheet, link = next((n, a) for n, page in enumerate(pdf.pages) for a in page.obj.get("/Annots", [])
                           if a.Subtype == "/Link")
        words = pdfium.PdfDocument(out)
        there = [n for n, page in enumerate(pdf.pages) if page.obj.objgen == link.Dest[0].objgen]
        assert "Heading 3" in words[there[0]].get_textpage().get_text_range()
        assert "Heading 1" in words[sheet].get_textpage().get_text_range()
        typed = next(a for page in pdf.pages for a in page.obj.get("/Annots", []) if a.Subtype == "/Widget")
        assert b"Typed answer" in typed.AP.N.read_bytes()  # drawn, though the file left that to the viewer
        words.close()


def _loud(texts):
    return [text.upper() for text in texts]


def test_translated_in_place(tmp_path, full):
    out = tmp_path / "de.pdf"
    translate.translate_pdf(full, out, "en", "de", mode="in-place", translator=_loud)
    now = _facts(out)
    assert now == {**ALL, "bookmarks": ["ONE", "TWO", "THREE"], "fields": ["TYPED ANSWER"], "tags": None, "language": "de"}
    assert "HEADING 1" in pdfium.PdfDocument(out)[0].get_textpage().get_text_range()


def test_translated_with_the_original_next_to_it(tmp_path, full):
    out = tmp_path / "book.pdf"
    translate.translate_pdf(full, out, "en", "de", mode="bilingual-pages", translator=_loud)
    now = _facts(out)
    assert now["numbers"] == ["i", "ia", "ii", "iia", "1", "1a", "2", "2a"]
    assert now["bookmarks"] == ["ONE", "TWO", "THREE"] and now["title"][0] == "The agreement"
    assert now["fields"] == ["Typed answer"] and now["layers off"] == ["Prices"]
    assert now["tags"] == [["/H1", "/P"], None] * 4
    with pikepdf.open(out) as pdf:
        assert [str(a.Subtype) for a in pdf.pages[1].obj.Annots] == ["/Link"]
        assert sum(1 for obj in pdf.objects if isinstance(obj, Dictionary) and obj.get("/Type") == "/Page") == 8
    for mode, pages in (("side-by-side", 4), ("bilingual", None)):
        translate.translate_pdf(full, out, "en", "de", mode=mode, translator=_loud)
        now = _facts(out)
        assert now["bookmarks"] == ["ONE", "TWO", "THREE"] and now["title"][0] == "The agreement"
        assert pages is None or len(now["numbers"]) == pages and now["layers off"] == ["Prices"]


def test_comics_print_fixes_and_corrected_words(tmp_path, full):
    out = tmp_path / "out.pdf"
    bubble = {"x0": .1, "y0": .1, "x1": .5, "y1": .2, "translated": "Hello"}
    manga.apply_manga_page_bubbles(full, out, 2, [bubble], "en")
    assert _facts(out) == ALL and "Hello" in pdfium.PdfDocument(out)[1].get_textpage().get_text_range()
    translate.translate_pdf(full, out, "ja", "en", mode="manga", translator=_loud)
    assert _facts(out) == ALL
    preflight.fix(full, out, add_bleed_mm=3, add_crop_marks=True, fix_hairlines=.25)
    assert _facts(out) == ALL
    textlayer.correct_words(full, out, [])
    assert _facts(out) == ALL


def test_pages_made_the_usual_size_show_what_they_did(tmp_path, full):
    with pikepdf.open(full, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0].obj
        page.MediaBox = Array([0, 280, 400, 500])  # the lower part, with the layer, is out of sight
        pdf.Root.OCProperties.D.OFF = Array()
        pdf.save(full)
    out = tmp_path / "out.pdf"
    preflight.fix(full, out, normalize_size=True)
    with pikepdf.open(out) as pdf:
        assert [float(v) for v in pdf.pages[0].mediabox] == [0, 0, 400, 500]
        field = next(a for a in pdf.pages[0].obj.Annots if a.Subtype == "/Widget")
        assert [float(v) for v in field.Rect] == [40, 160, 300, 180]  # it moved along with the page
    assert _dark(out, 0, (0, 0, 400, 135)) == 0
    assert _dark(out, 0, (40, 295, 200, 320), forms=False) > .03


@pytest.mark.parametrize("password", [None, "secret"])
def test_filing_changes_only_the_title(tmp_path, full, password):
    if password:
        core.encrypt(full, full, password, "owner")
    plan = [{"src": str(full), "dst": str(tmp_path / "filed" / "a.pdf"), "matched": True,
             "metadata": {"title": "New", "colour": "blue"}}]
    filing.apply_filing(plan, undo_path=tmp_path / "undo.json", password=password)
    now = _facts(tmp_path / "filed" / "a.pdf", password or "")
    assert now == {**ALL, "title": ("New", 0)}
    if password:
        with pytest.raises(pikepdf.PasswordError):
            pikepdf.open(tmp_path / "filed" / "a.pdf")
        with pikepdf.open(tmp_path / "filed" / "a.pdf", password="owner") as pdf:
            assert pdf.owner_password_matched


def test_filing_can_be_undone_when_a_file_fails(tmp_path, full):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a PDF")
    entry = {"matched": True, "metadata": {"title": "New"}}
    plan = [{**entry, "src": str(full), "dst": str(tmp_path / "filed" / "a.pdf")},
            {**entry, "src": str(broken), "dst": str(tmp_path / "filed" / "b.pdf")}]
    with pytest.raises(Exception):  # noqa: B017 - whatever the reader says about it
        filing.apply_filing(plan, undo_path=tmp_path / "undo.json")
    assert filing.undo_filing(tmp_path / "undo.json") == {"restored": 2}
    assert full.exists() and broken.exists()


@pytest.mark.parametrize("kind", ["pdf", "cbz"])
def test_a_folder_of_comics_is_really_translated(tmp_path, full, monkeypatch, kind):
    monkeypatch.setattr(translate, "_load_offline_translator", lambda *_, **__: _loud)
    done = cbz.translate_manga_batch([full], tmp_path / "out", export_format=kind, manga_ai=False)
    assert (done["succeeded"], done["failed"], done["total_pages"]) == (1, 0, 4), done
    if kind == "pdf":
        assert _facts(tmp_path / "out" / "full_en.pdf") == ALL


def test_cropping_some_pages_for_good_from_the_command_line(tmp_path, full):
    out = tmp_path / "out.pdf"
    assert main(["crop", str(full), "-o", str(out), "--margins", "25", "--pages", "2", "--remove"]) == 0
    with pikepdf.open(out) as pdf:
        assert [float(page.cropbox[2]) for page in pdf.pages][0] == 400 and float(pdf.pages[1].cropbox[2]) < 400


@pytest.mark.parametrize("address, fields", [
    ("preflight/fix", {"normalize_size": "true"}), ("comments/summary", {"name": "a.pdf"}),
])
def test_what_is_made_from_a_protected_file_is_protected(tmp_path, full, address, fields):
    core.encrypt(full, full, "secret")
    body = b"".join(f'--x\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in {**fields, "password": "secret"}.items())
    body += (b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n'
             b"Content-Type: application/pdf\r\n\r\n" + full.read_bytes() + b"\r\n--x--\r\n")
    server, url = gui.make_server()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        request = urllib.request.Request(
            f"{url.split('#')[0].rstrip('/')}/api/{address}", body, {
                "X-Pdfm-Token": server.RequestHandlerClass.token, "Content-Type": "multipart/form-data; boundary=x"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            made = answer.read()
    finally:
        server.shutdown()
        server.server_close()
    with pytest.raises(pikepdf.PasswordError):
        pikepdf.open(io.BytesIO(made))
    pikepdf.open(io.BytesIO(made), password="secret").close()
