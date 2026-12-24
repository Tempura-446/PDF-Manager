# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What the review of 3.7.1 found: what Redact and Crop left in the file out of sight, and the rest."""
import re
import sys
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name, String
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).parent))

from pdfmanager import cli, core, crop, formdetect, imaging, preflight, redact, risks, sheetsets, webpage  # noqa: E402
from pdfmanager.server.operations import dispatch  # noqa: E402
from pdfmanager.translate import pipeline  # noqa: E402

PIXELS = np.random.default_rng(1).integers(0, 255, (60, 120, 3), np.uint8)
PHOTO = PIXELS.tobytes()
RIGHT = PIXELS[:, 90:].tobytes()  # (the part of a photo that is hidden, row by row: see _left_of)


def _helvetica(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def _photo(pdf):
    return pdf.make_stream(PHOTO, Type=Name.XObject, Subtype=Name.Image, Width=120, Height=60, ColorSpace=Name.DeviceRGB,
                           BitsPerComponent=8)


def _page(pdf, content, size=(400, 200), **resources):
    page = pdf.add_blank_page(page_size=size)
    page.Resources = Dictionary(**{"Font": Dictionary(F=_helvetica(pdf)), **resources})
    page.Contents = pdf.make_stream(content)
    return page


def _streams(path):
    with pikepdf.open(path) as pdf:
        return [o.read_bytes() for o in pdf.objects if isinstance(o, pikepdf.Stream)]


def _holds(path, words):
    return any(words in data for data in _streams(path))


def _hidden_part_is_there(path):
    """Whether any row of the right quarter of the photo is still in the file."""
    rows = [RIGHT[n * 90:n * 90 + 90] for n in range(60)]
    return any(row in data for data in _streams(path) for row in rows)


def _drawn(path, page=0, scale=2):
    return np.asarray(pdfium.PdfDocument(path)[page].render(scale=scale).to_pil().convert("L"), dtype=int)


def _cropped(tmp_path, frame=(0, 0, 200, 200), page=1):
    done = crop.crop_pages(tmp_path / "a.pdf", tmp_path / "o.pdf", frame, page_num=page, trim_permanently=True)
    return tmp_path / "o.pdf", done.left


# -- pages that go by one list of pictures ----------------------------------------------------

def _two_pages(tmp_path, how, second=b"BT /F 12 Tf 20 100 Td (The other page) Tj ET"):
    """A photo (or words in a form) on page 1; page 2 has it on its list too, and draws ``second``."""
    pdf = pikepdf.new()
    first = b"q 300 0 0 150 50 20 cm /I Do Q"
    form = pdf.make_stream(b"BT /F 12 Tf 60 100 Td (Open words) Tj 200 0 Td (Secretname) Tj ET", Type=Name.XObject,
                           Subtype=Name.Form, BBox=[0, 0, 400, 200], Resources=Dictionary(Font=Dictionary(F=_helvetica(pdf))))
    a = _page(pdf, first if how != "words" else b"/W Do")
    b = _page(pdf, second)
    shared = pdf.make_indirect(Dictionary(Font=Dictionary(F=_helvetica(pdf)), XObject=Dictionary(I=_photo(pdf), W=form)))
    if how == "inherited":
        del a.Resources, b.Resources
        pdf.Root.Pages.Resources = shared
    else:
        a.Resources = b.Resources = shared
    pdf.save(tmp_path / "a.pdf")


@pytest.mark.parametrize("how", ["shared", "inherited"])
def test_a_cropped_photo_isnt_left_on_the_list_of_another_page(tmp_path, how):
    _two_pages(tmp_path, how)
    out, left = _cropped(tmp_path)
    assert _hidden_part_is_there(tmp_path / "a.pdf") and not _hidden_part_is_there(out) and left == {}
    assert np.abs(_drawn(out, 1) - _drawn(tmp_path / "a.pdf", 1)).max() == 0


@pytest.mark.parametrize("how", ["shared", "inherited", "words"])
@pytest.mark.parametrize("method", ["remove", "image"])
def test_what_is_redacted_isnt_left_on_the_list_of_another_page(tmp_path, how, method):
    _two_pages(tmp_path, how)
    report = redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(200, 0, 400, 200)]}, method=method)
    assert not _hidden_part_is_there(tmp_path / "o.pdf") and not _holds(tmp_path / "o.pdf", b"Secretname")
    assert report.proof["status"] == "verified_clean" and not report.pictures
    assert np.abs(_drawn(tmp_path / "o.pdf", 1) - _drawn(tmp_path / "a.pdf", 1)).max() == 0


@pytest.mark.parametrize("second", [b"q 60 0 0 30 10 10 cm /I Do Q", b"q 60 0 0 30 10 10 cm /#49 Do Q", b"/I  \n Do", b"/W Do /I Do"])
def test_a_photo_that_another_page_shows_stays_there(tmp_path, second):
    _two_pages(tmp_path, "shared", second)
    out, _left = _cropped(tmp_path)
    assert _hidden_part_is_there(out)
    assert np.abs(_drawn(out, 1) - _drawn(tmp_path / "a.pdf", 1)).max() == 0


def test_a_form_without_a_list_of_its_own_keeps_what_it_draws(tmp_path):
    pdf = pikepdf.new()
    form = pdf.make_stream(b"q 60 0 0 30 10 10 cm /I Do Q", Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 400, 200])
    first, second = _page(pdf, b"q 300 0 0 150 50 20 cm /I Do Q"), _page(pdf, b"/W Do")
    first.Resources = second.Resources = pdf.make_indirect(Dictionary(XObject=Dictionary(I=_photo(pdf), W=form)))
    pdf.save(tmp_path / "a.pdf")
    out, _left = _cropped(tmp_path)
    assert _drawn(out, 1).min() < 150 and np.abs(_drawn(out, 1) - _drawn(tmp_path / "a.pdf", 1)).max() == 0


@pytest.mark.parametrize("where", ["form", "tags", "both"])
def test_nothing_else_leads_to_a_photo_that_was_cut(tmp_path, where):
    pdf = pikepdf.new()
    page = _page(pdf, b"q 300 0 0 150 50 20 cm /I Do Q")
    page.Resources = pdf.make_indirect(Dictionary(XObject=Dictionary(I=_photo(pdf)), Font=Dictionary(F=_helvetica(pdf))))
    if where != "tags":  # the list of a form's own fonts is the page's
        pdf.Root.AcroForm = Dictionary(Fields=Array([]), DR=page.Resources)
    if where != "form":
        root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
        root.K = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Figure, P=root, Pg=page.obj, K=Dictionary(
            Type=Name.OBJR, Obj=page.Resources.XObject.I)))
        pdf.Root.StructTreeRoot = root
    pdf.save(tmp_path / "a.pdf")
    out, left = _cropped(tmp_path)
    assert not _hidden_part_is_there(out) and left == {} and _drawn(out).min() < 150
    redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(200, 0, 400, 200)]})
    assert not _hidden_part_is_there(tmp_path / "o.pdf")


def test_the_look_of_a_comment_keeps_the_photo_it_shows(tmp_path):
    pdf = pikepdf.new()  # (one without a list of its own goes by the page's)
    look = pdf.make_stream(b"q 60 0 0 30 0 0 cm /I Do Q", Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 60, 30])
    page = _page(pdf, b"q 300 0 0 100 50 90 cm /I Do Q", XObject=Dictionary(I=_photo(pdf)))
    page.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Stamp, Rect=[10, 10, 70, 40], F=4,
                                                      AP=Dictionary(N=look)))])
    pdf.save(tmp_path / "a.pdf")
    redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(200, 80, 400, 200)]})
    seen, was = _drawn(tmp_path / "o.pdf"), _drawn(tmp_path / "a.pdf")
    assert np.abs(seen[310:, :180] - was[310:, :180]).max() == 0


def test_a_form_still_finds_a_photo_that_was_cut_on_the_page(tmp_path):
    pdf = pikepdf.new()  # the form goes by the page's list, and stays as it is
    form = pdf.make_stream(b"q 60 0 0 30 10 10 cm /I Do Q", Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 80, 50])
    _page(pdf, b"q 300 0 0 100 50 90 cm /I Do Q /W Do", XObject=Dictionary(I=_photo(pdf), W=form))
    pdf.save(tmp_path / "a.pdf")
    redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(200, 80, 400, 200)]})
    seen, was = _drawn(tmp_path / "o.pdf"), _drawn(tmp_path / "a.pdf")
    assert was[320:380, 20:140].min() < 150 and np.abs(seen[260:, :180] - was[260:, :180]).max() == 0


# -- patterns and soft masks ------------------------------------------------------------------

def _pattern(pdf, content, box=(0, 0, 300, 150), step=None, at=(50, 20), **resources):
    return pdf.make_stream(content, Type=Name.Pattern, PatternType=1, PaintType=1, TilingType=1, BBox=list(box),
                           XStep=(step or box[2:])[0], YStep=(step or box[2:])[1], Matrix=[1, 0, 0, 1, *at],
                           Resources=Dictionary(**resources))


def _photo_in(tmp_path, what):
    pdf = pikepdf.new()
    if what == "mask":
        group = pdf.make_stream(b"q 300 0 0 150 50 20 cm /I Do Q", Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 400, 200],
                                Group=Dictionary(S=Name.Transparency, CS=Name.DeviceRGB),
                                Resources=Dictionary(XObject=Dictionary(I=_photo(pdf))))
        _page(pdf, b"/G gs 0 0 1 rg 50 20 300 150 re f",
              ExtGState=Dictionary(G=Dictionary(SMask=Dictionary(S=Name.Luminosity, G=group))))
    elif what == "form":  # the colour is chosen on the page, the form paints with it
        tile = _pattern(pdf, b"q 300 0 0 150 0 0 cm /I Do Q", XObject=Dictionary(I=_photo(pdf)))
        form = pdf.make_stream(b"50 20 300 150 re f", Type=Name.XObject, Subtype=Name.Form, BBox=[0, 0, 400, 200])
        _page(pdf, b"/Pattern cs /P scn /W Do", Pattern=Dictionary(P=tile), XObject=Dictionary(W=form))
    else:
        tile = _pattern(pdf, b"q 300 0 0 150 0 0 cm /I Do Q", XObject=Dictionary(I=_photo(pdf)))
        _page(pdf, b"/Pattern cs /P scn 50 20 300 150 re f", Pattern=Dictionary(P=tile))
    pdf.save(tmp_path / "a.pdf")


@pytest.mark.parametrize("what", ["pattern", "mask", "form"])
def test_crop_cuts_photos_in_patterns_and_masks(tmp_path, what):
    _photo_in(tmp_path, what)
    out, left = _cropped(tmp_path)
    assert _hidden_part_is_there(tmp_path / "a.pdf") and not _hidden_part_is_there(out) and left == {}
    seen, was = _drawn(out), _drawn(tmp_path / "a.pdf")[:, :400]
    assert np.abs(seen[:, :396] - was[:, :396]).mean() < 1


@pytest.mark.parametrize("what", ["pattern", "mask", "form"])
@pytest.mark.parametrize("box", [(200, 0, 400, 200), (0, 0, 400, 200)])
def test_redact_blackens_photos_in_patterns_and_masks(tmp_path, what, box):
    _photo_in(tmp_path, what)
    report = redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [box]})
    assert not _hidden_part_is_there(tmp_path / "o.pdf") and report.proof["status"] == "verified_clean"
    seen, was = _drawn(tmp_path / "o.pdf"), _drawn(tmp_path / "a.pdf")
    assert seen[4:-4, box[0] * 2 + 4:-4].max() < 10
    if box[0]:
        assert not report.pictures and np.abs(seen[:, :396] - was[:, :396]).mean() < 1


def test_words_in_a_pattern_go_too(tmp_path):
    pdf = pikepdf.new()
    tile = _pattern(pdf, b"BT /F 14 Tf 10 60 Td (Openwords) Tj 200 0 Td (Secretname) Tj ET", Font=Dictionary(F=_helvetica(pdf)))
    _page(pdf, b"/Pattern cs /P scn 50 20 300 150 re f", Pattern=Dictionary(P=tile))
    pdf.save(tmp_path / "a.pdf")
    out, left = _cropped(tmp_path)
    assert not _holds(out, b"Secretname") and _holds(out, b"Openwords") and left == {}
    redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(200, 0, 400, 200)]})
    assert not _holds(tmp_path / "o.pdf", b"Secretname") and _holds(tmp_path / "o.pdf", b"Openwords")


def test_hatching_stays_as_it_is(tmp_path):
    pdf = pikepdf.new()
    tile = _pattern(pdf, b"0 0 m 10 10 l S", box=(0, 0, 10, 10), at=(0, 0))
    _page(pdf, b"/Pattern cs /P scn 53 23 291 141 re f", Pattern=Dictionary(P=tile))
    pdf.save(tmp_path / "a.pdf")
    report = redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(200, 50, 260, 90)]})
    assert not report.pictures and _holds(tmp_path / "o.pdf", b"10 10 l")
    seen, was = _drawn(tmp_path / "o.pdf"), _drawn(tmp_path / "a.pdf")
    was[2 * 110:2 * 150, 400:520] = seen[2 * 110:2 * 150, 400:520] = 0
    assert np.abs(seen - was).mean() < 0.5
    out, left = _cropped(tmp_path, (0, 0, 203, 200))
    assert left == {} and np.abs(_drawn(out)[:, :400] - _drawn(tmp_path / "a.pdf")[:, :400]).mean() < 0.5


def test_a_pattern_that_cant_be_cut_is_said_or_drawn(tmp_path):
    pdf = pikepdf.new()  # two halves of one photo, side by side: no whole one is seen anywhere
    tile = _pattern(pdf, b"q 300 0 0 150 0 0 cm /I Do Q", at=(-150, 20), XObject=Dictionary(I=_photo(pdf)))
    _page(pdf, b"/Pattern cs /P scn 50 20 200 150 re f", Pattern=Dictionary(P=tile))
    pdf.save(tmp_path / "a.pdf")
    _out, left = _cropped(tmp_path)
    assert list(left) == [1] and "pattern" in left[1]
    report = redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(200, 0, 400, 200)]})
    assert list(report.pictures) == [1] and not _hidden_part_is_there(tmp_path / "o.pdf")


# -- crop -------------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [["-m", "20"], ["--auto"]])
def test_no_file_is_left_that_looks_cropped_and_isnt(tmp_path, monkeypatch, args):
    pdf = pikepdf.new()
    _page(pdf, b"BT /F 12 Tf 5 5 Td (SECRETWORDS) Tj 150 90 Td (Seen) Tj ET")
    pdf.save(tmp_path / "a.pdf")
    command = ["crop", str(tmp_path / "a.pdf"), "-o", str(tmp_path / "o.pdf"), *args, "--remove"]
    assert not cli.main(command) and (tmp_path / "o.pdf").exists()
    (tmp_path / "o.pdf").unlink()

    def fails(*_args, **_named):
        raise core.PdfManagerError("the disk is full")

    monkeypatch.setattr(crop, "remove_outside", fails)
    assert cli.main(command) and not (tmp_path / "o.pdf").exists()


@pytest.mark.parametrize("password", ["", "pw"])
def test_the_app_crops_and_removes(tmp_path, password):
    pdf = pikepdf.new()
    _page(pdf, b"BT /F 12 Tf 5 5 Td (SECRETWORDS) Tj 150 90 Td (Seen) Tj ET")
    _page(pdf, b"BT /F 12 Tf 5 5 Td (SECONDPAGE) Tj ET")
    pdf.save(tmp_path / "a.pdf", encryption=pikepdf.Encryption(user=password, owner=password) if password else None)
    context = type("Context", (), {"src": tmp_path / "a.pdf", "out": tmp_path / "o.pdf", "password": password or None, "notes": [],
                                   "opts": {"left": 20, "bottom": 20, "remove": "true", "pages": "1"}})()
    dispatch._op_crop(context)
    assert not _holds(tmp_path / "o.pdf", b"SECRETWORDS") and _holds(tmp_path / "o.pdf", b"SECONDPAGE")
    assert _holds(tmp_path / "o.pdf", b"Seen") and "no longer in the file" in context.notes[0]


@pytest.mark.parametrize("turned, box", [(0, [0, 0, 400, 180]), (90, [20, 0, 400, 200]), (180, [0, 20, 400, 200]),
                                         (270, [0, 0, 380, 200])])
def test_the_top_margin_comes_off_the_top_of_a_turned_page(tmp_path, turned, box):
    pdf = pikepdf.new()
    _page(pdf, b"").Rotate = turned
    pdf.save(tmp_path / "a.pdf", encryption=pikepdf.Encryption(user="pw", owner="pw") if turned == 90 else None)
    millimetres = str(20 / core.POINTS_PER_MM)
    assert not cli.main(["crop", str(tmp_path / "a.pdf"), "-o", str(tmp_path / "o.pdf"), "-m", millimetres, "0", "0", "0",
                         "--password", "pw"])
    with pikepdf.open(tmp_path / "o.pdf", password="pw" if turned == 90 else "") as done:
        assert [round(float(v)) for v in done.pages[0].mediabox] == box


def test_crop_keeps_form_fields_that_arent_seen(tmp_path):
    pdf = pikepdf.new()
    page = _page(pdf, b"")
    fields = [pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=String(name), V=String("1"), Rect=rect,
                                           F=flags))
              for name, rect, flags in (("subtotal", [0, 0, 0, 0], 4), ("total", [150, 50, 190, 70], 4), ("gone", [300, 50, 350, 70], 4))]
    page.Annots = Array(fields)
    pdf.Root.AcroForm = Dictionary(Fields=Array(fields))
    pdf.save(tmp_path / "a.pdf")
    out, left = _cropped(tmp_path, (100, 0, 200, 200))
    with pikepdf.open(out) as done:
        assert [str(field.T) for field in done.Root.AcroForm.Fields] == ["subtotal", "total"]
    assert left == {}


# -- pages left out ---------------------------------------------------------------------------

def _with_button(path):
    pdf = pikepdf.new()
    for words in (b"FIRSTSECRET", b"kept", b"THIRDSECRET"):
        _page(pdf, b"BT /F 12 Tf 50 100 Td (" + words + b") Tj ET")
    button = pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Btn, Ff=65536, T=String("Next"),
                                          Rect=[10, 10, 60, 30], P=pdf.pages[1].obj,
                                          A=Dictionary(S=Name.GoTo, D=Array([pdf.pages[2].obj, Name.Fit]))))
    pdf.pages[1].Annots = Array([button])
    pdf.Root.AcroForm = Dictionary(Fields=Array([button]))
    pdf.save(path)


@pytest.mark.parametrize("how", ["delete", "extract", "split", "merge", "arrange"])
def test_pages_left_out_dont_stay_behind_a_button(tmp_path, how):
    source, out = tmp_path / "a.pdf", tmp_path / "o.pdf"
    _with_button(source)
    if how == "delete":
        core.delete_pages(source, out, "1,3")
    elif how == "extract":
        core.select_pages(source, out, "2")
    elif how == "split":
        out = Path(core.split(source, tmp_path / "parts", every=1)[1])
    elif how == "merge":
        core.merge([(source, "2")], out)
    else:
        _with_button(tmp_path / "b.pdf")
        core.arrange(source, out, [{"page": 2}, {"file": 1, "page": 2}], [tmp_path / "b.pdf"])
    assert _holds(source, b"THIRDSECRET") and _holds(out, b"kept")
    assert not _holds(out, b"THIRDSECRET") and not _holds(out, b"FIRSTSECRET")
    assert "Next" in PdfReader(out).get_fields()


def test_a_sheet_split_off_has_no_other_sheets_in_it(tmp_path, monkeypatch):
    pdf = pikepdf.new()
    for words in (b"SHEETONE", b"SHEETTWO"):
        _page(pdf, b"BT /F 12 Tf 50 100 Td (" + words + b") Tj ET")
    pdf.pages[0].Annots = Array([pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Link, Rect=[10, 10, 60, 30], Dest=Array([pdf.pages[1].obj, Name.Fit])))])
    pdf.save(tmp_path / "a.pdf")
    monkeypatch.setattr(sheetsets, "detect_sheets", lambda *_a, **_k: [
        {"page": 1, "number": "A1", "title": "One"}, {"page": 2, "number": "A2", "title": "Two"}])
    made = sheetsets.split_sheets(tmp_path / "a.pdf", tmp_path / "parts")
    assert _holds(made[0]["output"], b"SHEETONE") and not _holds(made[0]["output"], b"SHEETTWO")


# -- attached files ---------------------------------------------------------------------------

@pytest.mark.parametrize("where", ["picture", "element", "marked", "comment"])
def test_a_program_attached_to_a_part_of_a_page_is_found(tmp_path, where):
    pdf = pikepdf.new()
    page = _page(pdf, b"q 50 0 0 50 20 20 cm /I Do Q", XObject=Dictionary(I=_photo(pdf)))
    spec = pdf.make_indirect(Dictionary(Type=Name.Filespec, F=String("evil.exe"), UF=String("evil.exe"),
                                        EF=Dictionary(F=pdf.make_stream(b"MZprogrambytes" * 20))))
    if where == "picture":
        page.Resources.XObject.I.AF = Array([spec])
    elif where == "element":
        root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
        root.K = pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.Figure, P=root, AF=Array([spec])))
        pdf.Root.StructTreeRoot = root
    elif where == "marked":
        page.Resources.Properties = Dictionary(A=Dictionary(MCAF=Array([spec])))
    else:
        page.Annots = Array([Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=[5, 5, 20, 20], AF=Array([spec]))])
    pdf.save(tmp_path / "a.pdf")
    found = {risk["kind"]: risk for risk in risks.check(tmp_path / "a.pdf")["risks"]}
    assert found["attachments"]["examples"] == ["evil.exe"] and found["attachments"]["count"] == 1
    assert risks.make_safe(tmp_path / "a.pdf", tmp_path / "o.pdf")["attachments"] == 1
    assert not _holds(tmp_path / "o.pdf", b"MZprogram") and risks.check(tmp_path / "o.pdf")["level"] == "none"


def test_redact_looks_in_files_attached_to_a_picture(tmp_path):
    pdf = pikepdf.new()
    page = _page(pdf, b"BT /F 12 Tf 50 100 Td (Mr Secretname) Tj ET q 9 0 0 9 9 9 cm /I Do Q", XObject=Dictionary(I=_photo(pdf)))
    page.Resources.XObject.I.AF = Array([pdf.make_indirect(Dictionary(
        Type=Name.Filespec, F=String("list.txt"), UF=String("list.txt"),
        EF=Dictionary(F=pdf.make_stream(b"Names: Secretname", Type=Name.EmbeddedFile))))])
    pdf.save(tmp_path / "a.pdf")
    report = redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", terms=["Secretname"])
    assert report.proof["status"] == "findings_detected" and "list.txt" in str(report.proof["found"])


# -- the rest ---------------------------------------------------------------------------------

@pytest.mark.parametrize("before", [1, 3, 8])
def test_two_long_words_of_a_justified_line_stay_together(tmp_path, before):
    full, long = "Some more words that fill the whole width here", "Incomprehensibilities notwithstandingly"
    width, y = stringWidth(full, "Helvetica", 11), 740
    c = canvas.Canvas(str(tmp_path / "a.pdf"))
    c.setFont("Helvetica", 11)
    for line in [full] * before + [long] + [full] * 3:
        words = line.split()
        gap, x = (width - sum(stringWidth(w, "Helvetica", 11) for w in words)) / (len(words) - 1), 72
        for word in words:
            c.drawString(x, y, word)
            x += stringWidth(word, "Helvetica", 11) + gap
        y -= 13
    c.save()
    webpage.pdf_to_html(tmp_path / "a.pdf", tmp_path / "a.html")
    assert long in re.sub(r"\s+", " ", (tmp_path / "a.html").read_text(encoding="utf-8"))


def test_a_page_made_the_usual_size_shows_no_more_than_before(tmp_path):
    pdf = pikepdf.new()
    for n in range(4):
        _page(pdf, b"BT /F 40 Tf 230 200 Td (CUTOFF) Tj 0 300 Td (Shown) Tj ET", (595, 842) if n < 3 else (700, 1000))
    last = pdf.pages[3]
    last.CropBox = Array([200, 300, 500, 700])
    last.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Square, Rect=rect, F=4, C=[1, 0, 0]))
                         for rect in ([20, 20, 60, 60], [250, 400, 300, 450])])
    pdf.save(tmp_path / "a.pdf")
    preflight.fix(tmp_path / "a.pdf", tmp_path / "o.pdf", normalize_size=True)
    before, after = _drawn(tmp_path / "a.pdf", 3), _drawn(tmp_path / "o.pdf", 3)
    assert after.shape == _drawn(tmp_path / "o.pdf", 0).shape
    ink = np.argwhere(after < 120)
    assert abs((after < 120).sum() - (before < 120).sum()) < 0.05 * (before < 120).sum()
    assert np.ptp(ink[:, 0]) <= before.shape[0] and abs(ink[:, 1].mean() - after.shape[1] / 2) < before.shape[1] / 2
    with pikepdf.open(tmp_path / "o.pdf") as done:
        assert [int(a.F) & 2 for a in done.pages[3].Annots] == [2, 0]


def test_a_picture_in_print_colours_keeps_its_inks():
    class Profile:
        @staticmethod
        def apply(image):
            return Image.new("CMYK", image.size, (190, 170, 160, 230))  # what a real one makes of black

    black = Image.new("CMYK", (4, 4), (0, 0, 0, 255))
    assert imaging._convert_image(black, "cmyk", Profile()).getpixel((0, 0)) == (0, 0, 0, 255)
    assert imaging._convert_image(Image.new("RGB", (4, 4)), "cmyk", Profile()).getpixel((0, 0)) == (190, 170, 160, 230)


def test_a_hidden_layer_stays_hidden_beside_the_translation(tmp_path):
    pdf = pikepdf.new()
    layer = pdf.make_indirect(Dictionary(Type=Name.OCG, Name=String("Answers")))
    _page(pdf, b"BT /F 12 Tf 20 170 Td (Some words here) Tj ET /OC /A BDC 0 g 50 20 100 100 re f EMC",
          Properties=Dictionary(A=layer))
    pdf.Root.OCProperties = Dictionary(OCGs=Array([layer]), D=Dictionary(OFF=Array([layer]), Order=Array([layer])))
    pdf.save(tmp_path / "a.pdf")
    pipeline.translate_pdf(tmp_path / "a.pdf", tmp_path / "o.pdf", "en", "de", mode="side-by-side",
                           translator=lambda text, *_a, **_k: "Worte" if isinstance(text, str) else ["Worte"] * len(text))
    with pikepdf.open(tmp_path / "o.pdf") as done:  # one layer for both halves, that shows or hides both
        assert [str(one.Name) for one in done.Root.OCProperties.OCGs] == ["Answers"]
        done.Root.OCProperties.D = Dictionary(ON=done.Root.OCProperties.OCGs)
        done.save(tmp_path / "shown.pdf")
    both = _drawn(tmp_path / "shown.pdf", scale=1)
    seen = _drawn(tmp_path / "o.pdf", scale=1)
    half = seen.shape[1] // 2
    assert (seen[90:170, 60:140] < 120).sum() == 0 and (seen[90:170, half + 60:half + 140] < 120).sum() == 0
    assert (both[90:170, 60:140] < 120).all() and (both[90:170, half + 60:half + 140] < 120).all()


@pytest.mark.parametrize("under, fields", [
    ("Signature of applicant", 2), ("*Signature of applicant", 2), ("1 Name of witness", 2), ("** Date", 2),
    ("1 See the annual report.", 1), ("* Prices without tax", 1),
    ("1 The name of the witness is given in the register that the town keeps for this.", 1)])
def test_a_line_to_sign_on_isnt_a_footnote_rule(tmp_path, under, fields):
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(612, 792))
    c.setFont("Helvetica", 11)
    c.drawString(72, 720, "Name:")
    c.line(110, 718, 360, 718)
    c.line(72, 200, 272, 200)
    c.setFont("Helvetica", 9)
    c.drawString(72, 189, under)
    c.save()
    found = formdetect.detect(tmp_path / "a.pdf", quick=False)
    assert sum(map(len, found.values())) == fields
