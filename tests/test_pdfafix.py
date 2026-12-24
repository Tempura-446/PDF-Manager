# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The built-in PDF/A engine: PDF/A without Ghostscript."""
import io
import sys
from pathlib import Path

import pikepdf
import pytest
from PIL import Image
from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).parent))

from pdfmanager import archive, core, fonts, pdfacheck, pdfafix, pdfafonts  # noqa: E402


def passes(path, level="2"):
    result = pdfacheck.check(path, level=f"{level}b", engine="builtin")
    assert result["passed"], [i["message"] for i in result["issues"]]
    return True


def picture_pdf(path, colour=(200, 60, 40)):
    """A page that is one RGB picture, as a scan is: no fonts."""
    buf = io.BytesIO()
    Image.new("RGB", (400, 560), colour).save(buf, "JPEG")
    pdf = pikepdf.new()
    name = pikepdf.Name
    picture = pikepdf.Stream(pdf, buf.getvalue(), Type=name.XObject, Subtype=name.Image, Width=400, Height=560,
                             ColorSpace=name.DeviceRGB, BitsPerComponent=8, Filter=name.DCTDecode)
    page = pdf.add_blank_page(page_size=(400, 560))
    page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im=picture))
    page.Contents = pdf.make_stream(b"q 400 0 0 560 0 0 cm /Im Do Q")
    pdf.save(path)
    return Path(path)


def text_pdf(path, font="Helvetica", text="Invoice 42: total 176.16", **info):
    c = canvas.Canvas(str(path))
    for key, value in info.items():
        getattr(c, f"set{key}")(value)
    c.setFont(font, 14)
    c.drawString(72, 720, text)
    c.save()
    return Path(path)


@pytest.fixture(autouse=True)
def no_ghostscript(monkeypatch):
    """Nothing here may lean on Ghostscript."""
    monkeypatch.setattr(archive, "find_ghostscript", lambda: None)


@pytest.mark.parametrize("level", ["1", "2", "3"])
def test_a_scan_becomes_pdfa_without_ghostscript(tmp_path, level):
    out = pdfafix.convert(picture_pdf(tmp_path / "scan.pdf"), tmp_path / "out.pdf", level=level)
    assert passes(out, level) and archive.pdfa_level(out) == f"{level}B"
    assert core.open_pdf(out).pages[0].images, "the picture is still there"


def test_title_author_and_dates_carry_over_and_agree(tmp_path):
    src = text_pdf(tmp_path / "a.pdf", "Courier", Title="Résumé – 2024", Author="J. Smith", Subject="Pay")
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    info = core.open_pdf(out).metadata
    assert info["/Title"] == "Résumé – 2024" and info["/Author"] == "J. Smith"
    assert passes(out)


def test_links_are_set_to_print(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        name = pikepdf.Name
        pdf.pages[0].Annots = [pdf.make_indirect(pikepdf.Dictionary(
            Type=name.Annot, Subtype=name.Link, Rect=[10, 10, 100, 40], F=256,
            A=pikepdf.Dictionary(S=name.URI, URI=pikepdf.String("https://example.com"))))]
        pdf.save()
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    with pikepdf.open(out) as pdf:
        link = pdf.pages[0].Annots[0]
        assert int(link.F) == 4 and str(link.A.URI) == "https://example.com"
    assert passes(out)


def test_scripts_and_attachments_go(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.Root.OpenAction = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert(1)"))
        pdf.attachments["note.txt"] = b"hello"
        pdf.save()
    notes = []
    out = pdfafix.convert(src, tmp_path / "out.pdf", notes=notes)
    with pikepdf.open(out) as pdf:
        assert "/OpenAction" not in pdf.Root and not pdf.attachments
    assert passes(out) and any("attach" in n for n in notes) and any("script" in n.lower() for n in notes)


def test_a_protected_file_comes_out_unprotected_pdfa(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    core.encrypt(src, tmp_path / "locked.pdf", "secret")
    out = pdfafix.convert(tmp_path / "locked.pdf", tmp_path / "out.pdf", password="secret")
    assert not core.open_pdf(out).is_encrypted and passes(out)


def test_cmyk_colours_stay_and_get_a_profile(tmp_path):
    c = canvas.Canvas(str(tmp_path / "a.pdf"))
    c.setFillColorCMYK(0.2, 0.5, 0, 0)
    c.rect(72, 500, 100, 50, fill=1)
    c.save()
    out = pdfafix.convert(tmp_path / "a.pdf", tmp_path / "out.pdf")
    assert passes(out)


def test_lzw_and_smoothing_are_put_right(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Resources.XObject.Im.Interpolate = True
        # "Hi" in LZW (clear, H, i, end), as old programs wrote content.
        pdf.pages[0].Contents = pikepdf.Stream(pdf, bytes.fromhex("80120d2010"), Filter=pikepdf.Name.LZWDecode)
        pdf.save()
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    assert passes(out)


def test_an_embedded_font_needs_nothing_more(tmp_path):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("Vera", "Vera.ttf"))
    out = pdfafix.convert(text_pdf(tmp_path / "a.pdf", "Vera"), tmp_path / "out.pdf")
    assert passes(out) and "Invoice 42" in core.extract_text(out)


# -- fonts that aren't in the file -----------------------------------------------------

has_like = {kind: pdfafonts.stand_in(name) is not None
            for kind, name in (("sans", "Helvetica"), ("serif", "Times-Bold"), ("mono", "Courier"))}
needs_like = pytest.mark.skipif(not has_like["sans"], reason="needs Arial or Liberation Sans")


@pytest.mark.skipif(not all(has_like.values()), reason="needs Arial/Times New Roman/Courier New or Liberation")
@pytest.mark.parametrize("font", ["Helvetica", "Helvetica-BoldOblique", "Times-Roman", "Times-Bold", "Courier"])
def test_a_standard_font_is_embedded_from_the_computers_own(tmp_path, font):
    text = "Invoice 42: total 176.16 (fi fl) - \xa3 \xe9"
    src = text_pdf(tmp_path / "a.pdf", font, text)
    notes = []
    out = pdfafix.convert(src, tmp_path / "out.pdf", notes=notes)
    assert passes(out)
    assert core.extract_text(out).strip() == core.extract_text(src).strip()
    assert any("embedded" in n and font.split("-")[0] in n for n in notes), notes
    # The page looks the same: letters where they were (the stand-in has the same widths).
    import numpy as np
    import pypdfium2 as pdfium

    def render(path):
        doc = pdfium.PdfDocument(str(path))
        try:
            return np.asarray(doc[0].render(scale=2).to_pil().convert("L"), int)
        finally:
            doc.close()

    a, b = render(src), render(out)
    assert np.abs(a - b).mean() < 1.5
    ink_a, ink_b = np.argwhere(a < 128), np.argwhere(b < 128)
    assert abs(ink_a[:, 1].max() - ink_b[:, 1].max()) <= 3, "the line ends where it did"


def test_without_any_font_installed_it_stops_and_says_which(tmp_path, monkeypatch):
    monkeypatch.setattr(fonts, "_font_index", lambda: [])
    with pytest.raises(pdfafix.CannotConvert, match="Helvetica.*isn't embedded") as caught:
        pdfafix.convert(text_pdf(tmp_path / "a.pdf"), tmp_path / "out.pdf")
    assert caught.value.reasons and not (tmp_path / "out.pdf").exists()


def embedded_font(path):
    """(name, {code: width}) of the one font in a file, and that its program agrees."""
    rows = program_widths(path)
    assert rows and all(abs(inside - said) <= 1 for _, _, inside, said in rows)
    return rows[0][0], {code: said for _, code, _, said in rows}


@needs_like
def test_a_font_of_other_widths_is_fitted_and_said(tmp_path, monkeypatch):
    """Nothing as wide as the file's font: the nearest one, each letter drawn
    as wide as the file says."""
    monkeypatch.setattr(pdfafonts, "stand_in", lambda name: None)
    src, notes = text_pdf(tmp_path / "a.pdf", "Helvetica", "Wide mill 42"), []
    out = pdfafix.convert(src, tmp_path / "out.pdf", notes=notes)
    assert passes(out) and core.extract_text(out).strip() == "Wide mill 42"
    _, widths = embedded_font(out)
    assert widths[ord("W")] == 944 and widths[ord("i")] == 222 and widths[ord("m")] == 833, "Helvetica's own"
    assert any("Helvetica" in n and "fitted to the same widths" in n for n in notes), notes


def test_transparency_in_pdfa_1_says_to_use_2(tmp_path):
    c = canvas.Canvas(str(tmp_path / "a.pdf"))
    c.setFillAlpha(0.5)
    c.rect(72, 500, 100, 50, fill=1)
    c.save()
    with pytest.raises(pdfafix.CannotConvert, match="PDF/A-2"):
        pdfafix.convert(tmp_path / "a.pdf", tmp_path / "out.pdf", level="1")
    assert passes(pdfafix.convert(tmp_path / "a.pdf", tmp_path / "out2.pdf", level="2"))


# -- the tool ---------------------------------------------------------------------------

def test_to_pdfa_needs_no_ghostscript_and_says_how(tmp_path):
    out, engine = archive.to_pdfa(picture_pdf(tmp_path / "a.pdf"), tmp_path / "out.pdf", with_engine=True)
    assert engine == "builtin" and passes(out)


def test_to_pdfa_turns_to_ghostscript_for_what_zpdf_cant_fix(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(fonts, "_font_index", lambda: [])
    monkeypatch.setattr(archive, "find_ghostscript", lambda: "gs")
    monkeypatch.setattr(archive, "_ghostscript_pdfa", lambda *a, **k: called.append(a) or Path(a[1]))
    archive.to_pdfa(text_pdf(tmp_path / "a.pdf"), tmp_path / "out.pdf")
    assert len(called) == 1
    # Without it, the message says what stood in the way and what would help.
    monkeypatch.setattr(archive, "find_ghostscript", lambda: None)
    with pytest.raises(core.PdfManagerError, match="Helvetica.*Ghostscript"):
        archive.to_pdfa(text_pdf(tmp_path / "b.pdf"), tmp_path / "out2.pdf")


def test_the_app_and_pdfm_convert_without_ghostscript(tmp_path):
    from pdfmanager import cli, gui

    src = picture_pdf(tmp_path / "a.pdf")
    notes = []
    (tmp_path / "work").mkdir()
    name, data, _ = gui.run_operation("pdfa", [src], {"level": "2"}, None, {}, tmp_path / "work", notes)
    (tmp_path / "app.pdf").write_bytes(data)
    assert passes(tmp_path / "app.pdf") and any("passes" in n.lower() or "checked" in n for n in notes)
    assert cli.main(["pdfa", str(src), "-o", str(tmp_path / "cli.pdf")]) in (0, None)
    assert passes(tmp_path / "cli.pdf")
    op = next(o for o in gui.OPERATIONS if o["id"] == "pdfa")
    assert "Needs Ghostscript" not in op["help"]


# -- found by the review: never the wrong letters or widths under a PDF/A label ---------

HELVETICA_WIDTHS = None


def font_pdf(path, font, text=b"(Hello World) Tj", direct=False, in_pattern=False):
    """A page showing ``text`` with the font dictionary ``font`` (not embedded)."""
    pdf = pikepdf.new()
    font = pikepdf.Dictionary(Type=pikepdf.Name.Font, **font)
    held = font if direct else pdf.make_indirect(font)
    page = pdf.add_blank_page(page_size=(400, 200))
    show = b"BT /F1 24 Tf 40 100 Td " + text + b" ET"
    if in_pattern:
        pattern = pikepdf.Stream(pdf, show, Type=pikepdf.Name.Pattern, PatternType=1, PaintType=1, TilingType=1,
                                 BBox=[0, 0, 400, 200], XStep=400, YStep=200,
                                 Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=held)))
        page.Resources = pikepdf.Dictionary(Pattern=pikepdf.Dictionary(P1=pattern))
        page.Contents = pdf.make_stream(b"/Pattern cs /P1 scn 0 0 400 200 re f")
    else:
        page.Resources = pdf.make_indirect(pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=held)))
        page.Contents = pdf.make_stream(show)
    pdf.save(path)
    return Path(path)


def arial(**more):
    name = pikepdf.Name
    return dict(Subtype=name.TrueType, BaseFont=name.Helvetica, Encoding=name.WinAnsiEncoding, **more)


def refused(src, tmp_path, match):
    with pytest.raises(pdfafix.CannotConvert, match=match):
        pdfafix.convert(src, tmp_path / "out.pdf")
    assert not (tmp_path / "out.pdf").exists()


@needs_like
def test_a_letter_the_engine_cant_name_stops_it(tmp_path):
    encoding = pikepdf.Dictionary(BaseEncoding=pikepdf.Name.WinAnsiEncoding,
                                  Differences=[1, pikepdf.Name("/f_i"), pikepdf.Name("/T_h")])
    font = dict(Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=encoding)
    refused(font_pdf(tmp_path / "a.pdf", font, b"(\\001ve \\002e end) Tj"), tmp_path, "Helvetica")


@needs_like
@pytest.mark.parametrize("direct, in_pattern", [(False, False), (True, False), (False, True)])
def test_a_font_with_its_own_wider_letters_keeps_them(tmp_path, direct, in_pattern):
    font = arial(FirstChar=32, LastChar=126, Widths=[600] * 95)
    src = font_pdf(tmp_path / "a.pdf", font, direct=direct, in_pattern=in_pattern)
    _, widths = embedded_font(pdfafix.convert(src, tmp_path / "out.pdf"))
    assert {w for w in widths.values() if w} == {600}, "no line moves"


@needs_like
def test_a_font_written_straight_into_the_page_is_embedded_too(tmp_path):
    font = dict(Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding)
    src = font_pdf(tmp_path / "a.pdf", font, direct=True)
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    assert core.extract_text(out).strip() == "Hello World"


@needs_like
def test_a_wide_space_stays_as_wide(tmp_path):
    encoding = pikepdf.Dictionary(BaseEncoding=pikepdf.Name.WinAnsiEncoding, Differences=[200, pikepdf.Name.space])
    widths = [278] * 224
    widths[200 - 32] = 1000
    font = dict(Subtype=pikepdf.Name.TrueType, BaseFont=pikepdf.Name.Helvetica, Encoding=encoding,
                FirstChar=32, LastChar=255, Widths=widths)
    out = pdfafix.convert(font_pdf(tmp_path / "a.pdf", font, b"(\\310\\310) Tj"), tmp_path / "out.pdf")
    assert embedded_font(out)[1][200] == 1000


@needs_like
def test_a_font_with_its_own_code_table_is_not_guessed_at(tmp_path):
    pdf_font = dict(Subtype=pikepdf.Name.TrueType, BaseFont=pikepdf.Name.Helvetica)   # no /Encoding
    refused(font_pdf(tmp_path / "a.pdf", pdf_font, b"(Cr\\350me) Tj"), tmp_path, "Helvetica")


@needs_like
def test_the_embedded_font_agrees_with_its_widths_and_has_every_letter(tmp_path):
    import struct

    src = text_pdf(tmp_path / "a.pdf", "Helvetica", "Invoice 42: \xa3 176.16 \xe9")
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    with pikepdf.open(out) as pdf:
        font = next(o for o in pdf.objects if isinstance(o, pikepdf.Dictionary) and o.get("/Type") == "/Font")
        program = font.FontDescriptor.FontFile2.read_bytes()
        widths = [int(w) for w in font.Widths]
    tables = {program[12 + 16 * i:16 + 16 * i]: struct.unpack(">II", program[20 + 16 * i:28 + 16 * i])
              for i in range(struct.unpack(">H", program[4:6])[0])}
    units = struct.unpack(">H", program[tables[b"head"][0] + 18:tables[b"head"][0] + 20])[0]
    cmap = tables[b"cmap"][0]
    first, count = struct.unpack(">HH", program[cmap + 18:cmap + 22])
    glyphs = struct.unpack(f">{count}H", program[cmap + 22:cmap + 22 + 2 * count])
    hmtx = tables[b"hmtx"][0]
    long_metrics = struct.unpack(">H", program[tables[b"hhea"][0] + 34:tables[b"hhea"][0] + 36])[0]
    for code in "Invoice 42: \xa3 176.16 \xe9".encode("cp1252"):
        glyph = glyphs[code - first]
        assert glyph != 0, f"code {code} has no glyph"
        advance = struct.unpack(">H", program[hmtx + 4 * min(glyph, long_metrics - 1):][:2])[0]
        assert abs(advance * 1000 / units - widths[code]) <= 1, code


def test_only_the_normal_look_of_a_field_is_kept_and_hidden_fields_stop_it(tmp_path):
    c = canvas.Canvas(str(tmp_path / "form.pdf"))
    c.acroForm.checkbox(name="agree", x=72, y=700, size=14)
    c.showPage()
    c.save()
    out = pdfafix.convert(tmp_path / "form.pdf", tmp_path / "out.pdf")
    with pikepdf.open(out) as pdf:
        assert all(set(a.AP.keys()) == {"/N"} for a in pdf.pages[0].Annots)
    with pikepdf.open(tmp_path / "form.pdf") as pdf:
        pdf.pages[0].Annots[0].F = 2
        pdf.save(tmp_path / "hidden.pdf")
    with pytest.raises(pdfafix.CannotConvert, match="hidden"):
        pdfafix.convert(tmp_path / "hidden.pdf", tmp_path / "out2.pdf")


def test_a_hidden_comment_is_taken_out_and_said(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        name = pikepdf.Name
        pdf.pages[0].Annots = [pdf.make_indirect(pikepdf.Dictionary(
            Type=name.Annot, Subtype=name.Square, Rect=[10, 10, 100, 40], F=2))]
        pdf.save()
    notes = []
    out = pdfafix.convert(src, tmp_path / "out.pdf", notes=notes)
    with pikepdf.open(out) as pdf:
        assert not list(pdf.pages[0].get("/Annots") or [])
    assert any("hidden" in n for n in notes)


def test_a_font_that_is_never_drawn_doesnt_stand_in_the_way(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        zapf = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                    BaseFont=pikepdf.Name.ZapfDingbats))
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=[], DR=pikepdf.Dictionary(Font=pikepdf.Dictionary(ZaDb=zapf)))
        pdf.save()
    assert passes(pdfafix.convert(src, tmp_path / "out.pdf"))


def test_part_3_ties_its_attachments_to_the_document(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.attachments["data.csv"] = b"a,b\n1,2\n"
        pdf.save()
    out = pdfafix.convert(src, tmp_path / "out.pdf", level="3")
    with pikepdf.open(out) as pdf:
        spec = pdf.attachments["data.csv"].obj
        assert "/AFRelationship" in spec and "/Subtype" in spec.EF.F
        assert [a.objgen for a in pdf.Root.AF] == [spec.objgen]
        assert pdf.attachments["data.csv"].get_file().read_bytes() == b"a,b\n1,2\n"


def test_one_cmyk_colour_doesnt_rewrite_the_pictures(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        before = pdf.pages[0].Resources.XObject.Im.read_raw_bytes()
        pdf.pages[0].Contents = pdf.make_stream(b"q 400 0 0 560 0 0 cm /Im Do Q 0.2 0.5 0 0 k 10 10 50 50 re f")
        pdf.save()
    notes = []
    out = pdfafix.convert(src, tmp_path / "out.pdf", notes=notes)
    with pikepdf.open(out) as pdf:
        assert pdf.pages[0].Resources.XObject.Im.read_raw_bytes() == before
        content = pdf.pages[0].Contents.read_bytes()
        assert "/DefaultCMYK" in pdf.pages[0].Resources.ColorSpace
    assert b"0.2 0.5 0 0 k" in content and any("CMYK" in n for n in notes)


def test_lzw_and_smoothing_are_really_gone(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Resources.XObject.Im.Interpolate = True
        pdf.save()
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    with pikepdf.open(out) as pdf:
        assert "/Interpolate" not in pdf.pages[0].Resources.XObject.Im
        assert not any("/LZWDecode" in str(o.get("/Filter")) for o in pdf.objects if isinstance(o, pikepdf.Stream))


def test_damaged_and_locked_files_give_the_usual_messages(tmp_path):
    import badpdfs

    files = badpdfs.build(tmp_path / "bad")
    for name in ("page_tree_loop", "zero_pages", "truncated", "encrypted_unknown_password", "not_a_pdf"):
        with pytest.raises(core.PdfManagerError):
            pdfafix.convert(files[name], tmp_path / f"{name}-out.pdf")
        assert not (tmp_path / f"{name}-out.pdf").exists()


def test_a_title_with_stray_control_characters_is_tidied(tmp_path):
    src = picture_pdf(tmp_path / "a.pdf")
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.docinfo["/Title"] = pikepdf.String("Report\r\n2024\x07")
        pdf.save()
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    assert core.open_pdf(out).metadata["/Title"] == "Report 2024"


# -- found by veraPDF ---------------------------------------------------------------------

def program_widths(path):
    """[(font name, code, width the embedded program gives, width the dictionary says)]
    for every code of every simple TrueType font embedded in the file."""
    import struct

    rows = []
    with pikepdf.open(path) as pdf:
        for font in pdf.objects:
            if not (isinstance(font, pikepdf.Dictionary) and font.get("/Subtype") == "/TrueType"
                    and "/FontDescriptor" in font and "/FontFile2" in font.FontDescriptor):
                continue
            program = font.FontDescriptor.FontFile2.read_bytes()
            tables = {program[12 + 16 * i:16 + 16 * i]: struct.unpack(">II", program[20 + 16 * i:28 + 16 * i])[0]
                      for i in range(struct.unpack(">H", program[4:6])[0])}
            units = struct.unpack(">H", program[tables[b"head"] + 18:tables[b"head"] + 20])[0]
            first, count = struct.unpack(">HH", program[tables[b"cmap"] + 18:tables[b"cmap"] + 22])
            glyphs = struct.unpack(f">{count}H", program[tables[b"cmap"] + 22:tables[b"cmap"] + 22 + 2 * count])
            full = struct.unpack(">H", program[tables[b"hhea"] + 34:tables[b"hhea"] + 36])[0]
            for code, said in enumerate(font.Widths, int(font.FirstChar)):
                glyph = glyphs[code - first]
                advance = struct.unpack(">H", program[tables[b"hmtx"] + 4 * min(glyph, full - 1):][:2])[0]
                rows.append((str(font.BaseFont), code, advance * 1000 / units, float(said)))
    return rows


MONO_SHORT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf")


@pytest.mark.skipif(not MONO_SHORT.is_file(), reason="needs DejaVu Sans Mono Bold")
def test_a_fixed_width_font_keeps_its_widths_inside_the_font_too(tmp_path, monkeypatch):
    """Fixed-width fonts (Courier New) list one width for all their glyphs;
    the subset must carry it in the font's own units."""
    real = pdfafonts.stand_in
    monkeypatch.setattr(pdfafonts, "stand_in",
                        lambda name: (str(MONO_SHORT), 0) if "Courier" in name else real(name))
    out = pdfafix.convert(text_pdf(tmp_path / "a.pdf", "Courier-Bold", "Total 176.16"), tmp_path / "out.pdf")
    rows = program_widths(out)
    assert rows and all(abs(inside - said) <= 1 for _, _, inside, said in rows), \
        [r for r in rows if abs(r[2] - r[3]) > 1][:3]


@pytest.mark.skipif(not all(has_like.values()), reason="needs Arial/Times New Roman/Courier New or Liberation")
@pytest.mark.parametrize("font", ["Helvetica", "Times-BoldItalic", "Courier", "Courier-BoldOblique"])
def test_every_embedded_font_agrees_with_its_dictionary(tmp_path, font):
    out = pdfafix.convert(text_pdf(tmp_path / "a.pdf", font, "Invoice 42: \xa3 176.16 \xe9"), tmp_path / "out.pdf")
    rows = program_widths(out)
    assert rows and all(abs(inside - said) <= 1 for _, _, inside, said in rows)


def cid_page(path):
    """A page whose font is a CID subset with no CIDSet, as browsers write."""
    from reportlab.pdfbase.ttfonts import TTFontFile

    import reportlab

    vera = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
    face = TTFontFile(str(vera))
    program = face.makeSubset([ord(c) for c in "Hello"])
    pdf = pikepdf.new()
    name = pikepdf.Name
    descriptor = pdf.make_indirect(pikepdf.Dictionary(
        Type=name.FontDescriptor, FontName=name("/AAAAAA+Vera"), Flags=4, FontBBox=[0, -200, 1000, 900],
        ItalicAngle=0, Ascent=900, Descent=-200, CapHeight=700, StemV=80,
        FontFile2=pdf.make_stream(program, Length1=len(program))))
    widths = [round(face.charWidths[ord(c)]) for c in "Helo"]
    cid = pdf.make_indirect(pikepdf.Dictionary(
        Type=name.Font, Subtype=name.CIDFontType2, BaseFont=name("/AAAAAA+Vera"),
        CIDSystemInfo=pikepdf.Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"),
                                         Supplement=0),
        FontDescriptor=descriptor, CIDToGIDMap=name.Identity, DW=600, W=[1, widths]))
    to_unicode = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def "
                  b"/CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange 4 beginbfchar "
                  b"<0001> <0048> <0002> <0065> <0003> <006C> <0004> <006F> endbfchar endcmap "
                  b"CMapName currentdict /CMap defineresource pop end end")
    font = pdf.make_indirect(pikepdf.Dictionary(
        Type=name.Font, Subtype=name.Type0, BaseFont=name("/AAAAAA+Vera"), Encoding=name("/Identity-H"),
        DescendantFonts=[cid], ToUnicode=pdf.make_stream(to_unicode)))
    page = pdf.add_blank_page(page_size=(300, 100))
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    page.Contents = pdf.make_stream(b"BT /F1 24 Tf 20 40 Td <00010002000300030004> Tj ET")
    pdf.save(path)
    return Path(path)


def test_pdfa_1_gets_the_list_of_glyphs_a_cid_subset_needs(tmp_path):
    src = cid_page(tmp_path / "cid.pdf")
    found = pdfacheck.check(src, level="1b", engine="builtin")["issues"]
    assert any("CIDSet" in i["message"] for i in found), "ZPDF's own check sees it too"
    out = pdfafix.convert(src, tmp_path / "out.pdf", level="1")
    with pikepdf.open(out) as pdf:
        descriptor = next(o for o in pdf.objects if isinstance(o, pikepdf.Dictionary)
                          and o.get("/Type") == "/FontDescriptor")
        listed = descriptor.CIDSet.read_bytes()
        import struct

        program = descriptor.FontFile2.read_bytes()
        tables = {program[12 + 16 * i:16 + 16 * i]: struct.unpack(">II", program[20 + 16 * i:28 + 16 * i])[0]
                  for i in range(struct.unpack(">H", program[4:6])[0])}
        glyphs = struct.unpack(">H", program[tables[b"maxp"] + 4:tables[b"maxp"] + 6])[0]
    bits = "".join(f"{byte:08b}" for byte in listed)
    assert bits[:glyphs] == "1" * glyphs and "1" not in bits[glyphs:]
    assert core.extract_text(out).strip() == "Hello"


def test_protecting_a_pdfa_file_drops_its_pdfa_claim(tmp_path):
    """PDF/A forbids encryption: a protected copy must not still say it is PDF/A."""
    pdfa = pdfafix.convert(picture_pdf(tmp_path / "scan.pdf"), tmp_path / "pdfa.pdf", level="2")
    assert archive.pdfa_level(pdfa) == "2B"
    locked = core.encrypt(pdfa, tmp_path / "locked.pdf", "secret")
    with pikepdf.open(locked, password="secret") as pdf:
        meta = bytes(pdf.Root.Metadata.read_bytes()).decode("utf-8", "replace") if "/Metadata" in pdf.Root else ""
    assert "pdfaid:part" not in meta
    from pdfmanager import filefacts
    assert not filefacts.facts(locked, password="secret").get("pdfa")


# -- what veraPDF found in files the check had called good ---------------------------------

def changed(path, change):
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        change(pdf)
        pdf.save()
    return path


def one(pdf, kind):
    return next(o for o in pdf.objects if isinstance(o, pikepdf.Dictionary) and o.get("/Subtype") == kind)


def objections(path, level="2"):
    return [i["message"] for i in pdfacheck.check(path, level=f"{level}b", engine="builtin")["issues"]]


def test_an_incomplete_list_of_letters_goes(tmp_path):
    def add(pdf):
        one(pdf, "/CIDFontType2").FontDescriptor.CIDSet = pdf.make_stream(b"\x40")
    src = changed(cid_page(tmp_path / "a.pdf"), add)
    assert any("CIDSet" in m for m in objections(src))
    assert passes(pdfafix.convert(src, tmp_path / "out.pdf"))


def test_how_codes_lead_to_letters_is_said(tmp_path):
    src = changed(cid_page(tmp_path / "a.pdf"), lambda pdf: one(pdf, "/CIDFontType2").__delitem__("/CIDToGIDMap"))
    assert any("CIDToGIDMap" in m for m in objections(src))
    assert passes(pdfafix.convert(src, tmp_path / "out.pdf"))


def test_widths_that_contradict_the_font_are_put_right_inside_it(tmp_path):
    def widen(pdf):
        one(pdf, "/CIDFontType2").W = pikepdf.Array([1, pikepdf.Array([900, 900, 900, 900])])
    src = changed(cid_page(tmp_path / "a.pdf"), widen)
    assert any("other widths" in m for m in objections(src))
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    assert passes(out) and core.extract_text(out).strip() == "Hello"


def test_the_sign_for_no_such_letter_isnt_shown_but_the_page_looks_the_same(tmp_path):
    from pdfmanager import looks

    def odd(pdf):
        pdf.pages[0].Contents = pdf.make_stream(b"BT /F1 24 Tf 2 Tc 20 40 Td <000100000002> Tj [<0003> 20 <00000004>] TJ ET")
    src = changed(cid_page(tmp_path / "a.pdf"), odd)
    assert any(".notdef" in m for m in objections(src))
    out = pdfafix.convert(src, tmp_path / "out.pdf")
    assert passes(out) and not looks.changed_pages(src, out)


def test_a_symbolic_font_with_an_encoding_keeps_its_own_table(tmp_path):
    """What subset fonts of old printer drivers look like: codes 1, 2, 3, and names for them."""
    from reportlab.pdfbase.ttfonts import TTFontFile

    import reportlab

    face = TTFontFile(str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"))
    program = face.makeSubset([ord(c) for c in "xHelo"])   # code 1 is H, 2 is e ...
    pdf, name = pikepdf.new(), pikepdf.Name
    page = pdf.add_blank_page(page_size=(300, 100))
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=pikepdf.Dictionary(
        Type=name.Font, Subtype=name.TrueType, BaseFont=name("/AAAAAA+Vera"), FirstChar=1, LastChar=4,
        Widths=[round(face.charWidths[ord(c)]) for c in "Helo"],
        Encoding=pikepdf.Dictionary(Type=name.Encoding, BaseEncoding=name.WinAnsiEncoding,
                                    Differences=[1, name.H, name.e, name.l, name.o]),
        FontDescriptor=pdf.make_indirect(pikepdf.Dictionary(
            Type=name.FontDescriptor, FontName=name("/AAAAAA+Vera"), Flags=4, FontBBox=[0, -200, 1000, 900],
            ItalicAngle=0, Ascent=900, Descent=-200, CapHeight=700, StemV=80,
            FontFile2=pdf.make_stream(program, Length1=len(program)))))))
    page.Contents = pdf.make_stream(b"BT /F1 24 Tf 20 40 Td <0102030304> Tj ET")
    pdf.save(tmp_path / "a.pdf")
    assert any("table of codes" in m for m in objections(tmp_path / "a.pdf"))
    out = archive.to_pdfa(tmp_path / "a.pdf", tmp_path / "out.pdf", engine="builtin")
    assert passes(out) and core.extract_text(out).strip() == "Hello"


def test_a_pictures_own_metadata_goes(tmp_path):
    def add(pdf):
        pdf.pages[0].Resources.XObject.Im.Metadata = pdf.make_stream(
            b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            b'<rdf:Description xmlns:c="http://camera.example/" c:mood="fine"/></rdf:RDF></x:xmpmeta>',
            Type=pikepdf.Name.Metadata, Subtype=pikepdf.Name.XML)
    src = changed(picture_pdf(tmp_path / "a.pdf"), add)
    assert any("metadata of a picture" in m for m in objections(src))
    assert passes(pdfafix.convert(src, tmp_path / "out.pdf"))


def test_settings_for_a_press_and_unnamed_layers_are_tidied(tmp_path):
    name = pikepdf.Name

    def add(pdf):
        page = pdf.pages[0]
        page.Resources.ExtGState = pikepdf.Dictionary(G=pikepdf.Dictionary(Type=name.ExtGState, TR=name.Identity))
        page.Contents = pdf.make_stream(b"/G gs " + page.Contents.read_bytes())
        layer = pdf.make_indirect(pikepdf.Dictionary(Type=name.OCG, Name=pikepdf.String("Plan")))
        pdf.Root.OCProperties = pikepdf.Dictionary(OCGs=[layer], D=pikepdf.Dictionary(Order=[]))
    src = changed(picture_pdf(tmp_path / "a.pdf"), add)
    assert len(objections(src)) > 1
    assert passes(pdfafix.convert(src, tmp_path / "out.pdf"))


def test_cmyk_in_a_blending_group_and_a_gradient_gets_the_profile_too(tmp_path):
    name = pikepdf.Name

    def add(pdf):
        page = pdf.pages[0]
        page.Group = pikepdf.Dictionary(S=name.Transparency, CS=name.DeviceCMYK)
        page.Resources.Shading = pikepdf.Dictionary(S=pikepdf.Dictionary(
            ShadingType=2, ColorSpace=name.DeviceCMYK, Coords=[0, 0, 400, 0],
            Function=pikepdf.Dictionary(FunctionType=2, Domain=[0, 1], N=1, C0=[1, 0, 0, 0], C1=[0, 1, 0, 0])))
        page.Contents = pdf.make_stream(b"/S sh")
    src = changed(picture_pdf(tmp_path / "a.pdf"), add)
    out = archive.to_pdfa(src, tmp_path / "out.pdf", engine="builtin")   # (checks the look as well)
    assert passes(out)
    with pikepdf.open(out) as pdf:
        assert pdf.pages[0].Group.CS[0] == "/ICCBased"


def test_transparency_that_is_only_said_goes_for_pdfa_1(tmp_path):
    def add(pdf):
        page = pdf.pages[0]
        page.Group = pikepdf.Dictionary(S=pikepdf.Name.Transparency, CS=pikepdf.Name.DeviceRGB)
        page.Resources.XObject.Im.SMask = pdf.make_stream(
            b"\xff" * 50 + b"\0" * 50, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=10, Height=10,
            ColorSpace=pikepdf.Name.DeviceGray, BitsPerComponent=8)
    src = changed(picture_pdf(tmp_path / "a.pdf"), add)
    out = archive.to_pdfa(src, tmp_path / "out.pdf", level="1", engine="builtin")
    assert passes(out, "1")


asian = pytest.mark.skipif(not any(pdfafonts._face(f, False, False, strict=False) for f in pdfafonts.ASIAN["Japan1"][1]),
                           reason="needs a Japanese font")


@asian
@pytest.mark.parametrize("encoding, text", [("UniJIS-UCS2-H", "\u8acb\u6c42\u66f8 No. 42"), ("90ms-RKSJ-H", "\u8acb\u6c42\u66f8 42")])
def test_a_japanese_font_that_isnt_in_the_file_is_fitted(tmp_path, encoding, text):
    name, pdf = pikepdf.Name, pikepdf.new()
    page = pdf.add_blank_page(page_size=(400, 100))
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=pikepdf.Dictionary(
        Type=name.Font, Subtype=name.Type0, BaseFont=name("/KozMinPro-Regular"), Encoding=name("/" + encoding),
        DescendantFonts=[pdf.make_indirect(pikepdf.Dictionary(
            Type=name.Font, Subtype=name.CIDFontType0, BaseFont=name("/KozMinPro-Regular"), DW=1000, W=[1, 94, 500],
            CIDSystemInfo=pikepdf.Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Japan1"),
                                             Supplement=2)))])))
    data = text.encode("utf-16-be" if "UCS2" in encoding else "cp932")
    page.Contents = pdf.make_stream(b"BT /F1 24 Tf 20 40 Td <" + data.hex().encode() + b"> Tj ET")
    pdf.save(tmp_path / "a.pdf")
    notes = []
    out = archive.to_pdfa(tmp_path / "a.pdf", tmp_path / "out.pdf", engine="builtin", notes=notes)
    assert passes(out) and core.extract_text(out).strip() == text
    assert any("KozMinPro" in n and "fitted" in n for n in notes)


def test_without_a_chinese_font_it_says_which_kind_is_needed(monkeypatch):
    monkeypatch.setattr(fonts, "_font_index", lambda: [])
    with pytest.raises(pdfafonts.NoFont, match="needs a Chinese font.*SimSun"):
        pdfafonts._asian("STSong-Light", "GB1", {"\u4e2d"})
