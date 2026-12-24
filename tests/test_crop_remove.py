# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Crop: the frame lands where it was drawn, the document keeps the rest of
what it has, and "remove what's cut off" really takes it out of the file
(crop.py, trimcontent.py)."""

import io

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from PIL import Image
from pikepdf import Array, Dictionary, Name

from pdfmanager import cli, crop, trimcontent

FRAME = (40, 80, 260, 200)


def _page(pdf, content, resources=None, size=(300, 300)):
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                        Encoding=Name.WinAnsiEncoding))
    pdf.add_blank_page(page_size=size)
    page = pdf.pages[-1]
    page.Resources = Dictionary(Font=Dictionary(F=font), **(resources or {}))
    page.Contents = pdf.make_stream(content.encode() if isinstance(content, str) else content)
    return page.obj


def _saved(pdf, path):
    pdf.save(path)
    return path


@pytest.fixture
def full(tmp_path):
    """Two pages with words inside and outside the frame, a bookmark, a title and form fields."""
    pdf = pikepdf.new()
    for _ in range(2):
        _page(pdf, "BT /F 12 Tf 60 150 Td (Inside words) Tj 0 100 Td (OUTSIDESECRET) Tj ET")
    fields = [pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.Widget, FT=Name.Tx, T=name, V=value, Rect=rect))
              for name, value, rect in (("kept", "stays", [60, 100, 160, 120]), ("gone", "FIELDSECRET", [60, 220, 160, 240]))]
    pdf.pages[0].Annots = Array([*fields, pdf.make_indirect(Dictionary(
        Type=Name.Annot, Subtype=Name.Text, Rect=[5, 5, 20, 20], Contents="COMMENTSECRET"))])
    pdf.Root.AcroForm = pdf.make_indirect(Dictionary(Fields=Array(fields)))
    with pdf.open_outline() as outline:
        outline.root.append(pikepdf.OutlineItem("Chapter", 1))
    pdf.docinfo["/Title"] = "My title"
    return _saved(pdf, tmp_path / "full.pdf")


def _inside(path):
    with pikepdf.open(path) as pdf:
        return b"\n".join(o.read_bytes() if isinstance(o, pikepdf.Stream) else repr(o).encode() for o in pdf.objects)


def _text(path, page=0):
    return pdfium.PdfDocument(path)[page].get_textpage().get_text_range()


def _drawn(path, page=0, scale=2):
    return np.asarray(pdfium.PdfDocument(path)[page].render(scale=scale).to_pil().convert("RGB"), dtype=int)


def _same(one, other):
    a, b = _drawn(one), _drawn(other)
    return a.shape == b.shape and (np.abs(a - b).max(axis=2) > 40).sum() < 4


@pytest.mark.parametrize("remove", [False, True])
def test_the_document_keeps_its_bookmarks_fields_and_title(tmp_path, full, remove):
    done = crop.crop_pages(full, tmp_path / "o.pdf", FRAME, scope="all", trim_permanently=remove)
    assert done == [1, 2] and done.left == {}
    with pikepdf.open(tmp_path / "o.pdf") as pdf:
        assert str(pdf.docinfo["/Title"]) == "My title"
        assert [str(f.T) for f in pdf.Root.AcroForm.Fields] == (["kept"] if remove else ["kept", "gone"])
        with pdf.open_outline() as outline:
            assert [item.title for item in outline.root] == ["Chapter"]
        assert list(map(float, pdf.pages[0].CropBox)) == list(FRAME)
        assert list(map(float, pdf.pages[0].MediaBox)) == (list(FRAME) if remove else [0, 0, 300, 300])


def test_what_is_cut_off_is_gone_from_the_file_and_the_rest_shows(tmp_path, full):
    crop.crop_pages(full, tmp_path / "a.pdf", FRAME, scope="all")
    crop.crop_pages(full, tmp_path / "b.pdf", FRAME, scope="all", trim_permanently=True)
    assert b"SECRET" in _inside(tmp_path / "a.pdf") and b"SECRET" not in _inside(tmp_path / "b.pdf")
    assert _text(tmp_path / "b.pdf").strip() == "Inside words"
    assert (_drawn(tmp_path / "b.pdf") < 100).sum() > 500 and _same(tmp_path / "a.pdf", tmp_path / "b.pdf")


def test_only_the_chosen_pages_change(tmp_path, full):
    assert crop.crop_pages(full, tmp_path / "o.pdf", FRAME, page_num=2, trim_permanently=True) == [2]
    assert "OUTSIDESECRET" in _text(tmp_path / "o.pdf", 0) and "OUTSIDE" not in _text(tmp_path / "o.pdf", 1)


@pytest.mark.parametrize("rotate, turned", [(0, 0), (90, 0), (0, 90), (180, 90), (270, 270)])
def test_the_frame_lands_where_it_was_drawn(tmp_path, rotate, turned):
    """On a page that was cropped before, that is turned, and in a view that is turned."""
    pdf = pikepdf.new()
    page = _page(pdf, "BT /F 12 Tf 130 150 Td (Here) Tj ET", size=(400, 300))
    page.CropBox, page.Rotate = Array([50, 90, 250, 190]), rotate
    path = _saved(pdf, tmp_path / "c.pdf")
    x0, y0, x1, y1 = (75, 55, 115, 75)  # around the word, from the corner of what shows (200 x 100)
    shown = {0: (x0, y0, x1, y1), 90: (y0, 200 - x1, y1, 200 - x0), 180: (200 - x1, 100 - y1, 200 - x0, 100 - y0),
             270: (100 - y1, x0, 100 - y0, x1)}[(rotate + turned) % 360]
    crop.crop_pages(path, tmp_path / "o.pdf", shown, turned=turned, trim_permanently=True)
    with pikepdf.open(tmp_path / "o.pdf") as pdf:
        assert list(map(float, pdf.pages[0].CropBox)) == [125, 145, 165, 165]
    assert _text(tmp_path / "o.pdf").strip() == "Here"


def test_a_page_whose_size_is_given_upside_down(tmp_path, full):
    with pikepdf.open(full) as pdf:
        pdf.pages[0].MediaBox = Array([0, 300, 300, 0])
        _saved(pdf, tmp_path / "u.pdf")
    crop.crop_pages(tmp_path / "u.pdf", tmp_path / "o.pdf", FRAME, trim_permanently=True)
    assert _text(tmp_path / "o.pdf").strip() == "Inside words"
    assert cli.main(["crop", str(tmp_path / "u.pdf"), "-o", str(tmp_path / "m.pdf"), "-m", "10"]) in (0, None)


def _jpeg(mode, **options):
    y, x = np.mgrid[0:120, 0:160]
    bands = [((x * (k + 1) + y * (3 - k)) % 200 + 20).astype(np.uint8) for k in range(len(mode))]
    image = Image.merge(mode, [Image.fromarray(b) for b in bands]) if len(mode) > 1 else Image.fromarray(bands[0])
    data = io.BytesIO()
    image.save(data, "JPEG", quality=92, **options)
    return data.getvalue()


def _dots():
    y, x = np.mgrid[0:120, 0:160]
    return Image.fromarray(((x // 7 + y // 5) % 3 > 0).astype(np.uint8) * 255).convert("1")


def _picture(pdf, kind):
    size = {"Type": Name.XObject, "Subtype": Name.Image, "Width": 160, "Height": 120}
    if kind == "rgb":
        return pdf.make_stream(_jpeg("RGB"), Filter=Name.DCTDecode, ColorSpace=Name.DeviceRGB, BitsPerComponent=8, **size)
    if kind in ("cmyk", "cmyk turned"):
        more = {"Decode": Array([1, 0] * 4)} if kind == "cmyk turned" else {}
        return pdf.make_stream(_jpeg("CMYK"), Filter=Name.DCTDecode, ColorSpace=Name.DeviceCMYK, BitsPerComponent=8, **size, **more)
    if kind == "black ink":
        tint = pdf.make_indirect(pikepdf.Stream(pdf, b"{0 exch 0 exch 0 exch}", FunctionType=4, Domain=[0, 1], Range=[0, 1] * 4))
        return pdf.make_stream(_jpeg("L"), Filter=Name.DCTDecode, BitsPerComponent=8,
                               ColorSpace=Array([Name.Separation, Name.Black, Name.DeviceCMYK, tint]), **size)
    tiff = io.BytesIO()
    _dots().save(tiff, "TIFF", compression="group4")
    tiff = Image.open(tiff)
    offset, count = tiff.tag_v2[273][0], tiff.tag_v2[279][0]
    data = tiff.fp
    data.seek(offset)
    fax = dict(Filter=Name.CCITTFaxDecode, DecodeParms=Dictionary(K=-1, Columns=160, Rows=120), BitsPerComponent=1, **size)
    kinds = {"fax": {"ColorSpace": Name.DeviceGray}, "fax turned": {"ColorSpace": Name.DeviceGray, "Decode": Array([1, 0])},
             "stencil": {"ImageMask": True}, "stencil turned": {"ImageMask": True, "Decode": Array([1, 0])}}
    return pdf.make_stream(data.read(count), **fax, **kinds[kind])


PICTURES = ["rgb", "cmyk", "cmyk turned", "black ink", "fax", "fax turned", "stencil", "stencil turned"]


@pytest.mark.parametrize("kind", PICTURES)
def test_the_hidden_part_of_a_picture_is_blanked(tmp_path, kind):
    pdf = pikepdf.new()
    picture = pdf.make_indirect(_picture(pdf, kind))
    _page(pdf, "0.8 0.1 0.1 rg q 160 0 0 120 100 120 cm /P Do Q", {"XObject": Dictionary(P=picture)})
    path = _saved(pdf, tmp_path / "p.pdf")
    crop.crop_pages(path, tmp_path / "a.pdf", FRAME)
    assert crop.crop_pages(path, tmp_path / "b.pdf", FRAME, trim_permanently=True).left == {}
    assert _same(tmp_path / "a.pdf", tmp_path / "b.pdf")
    for name in "ab":  # the whole page again: the picture above y = 200 was cut off
        with pikepdf.open(tmp_path / f"{name}.pdf") as pdf:
            pdf.pages[0].CropBox = pdf.pages[0].MediaBox = Array([0, 0, 300, 300])
            pdf.save(tmp_path / f"{name}w.pdf")
    hidden = [_drawn(tmp_path / f"{name}w.pdf", scale=1)[63:97, 103:257] for name in "ab"]
    assert hidden[0].std() > 15 and hidden[1].std() < 12


@pytest.mark.parametrize("kind", PICTURES)
def test_redaction_blacks_out_part_of_any_of_them(tmp_path, kind):
    from pdfmanager import redact

    pdf = pikepdf.new()
    picture = pdf.make_indirect(_picture(pdf, kind))
    _page(pdf, "0.8 0.1 0.1 rg q 160 0 0 120 100 120 cm /P Do Q", {"XObject": Dictionary(P=picture)})
    path = _saved(pdf, tmp_path / "p.pdf")
    assert redact.redact(path, tmp_path / "o.pdf", boxes={0: [(140, 150, 200, 190)]}).pictures == {}
    before, after = _drawn(path, scale=1), _drawn(tmp_path / "o.pdf", scale=1)
    assert after[112:148, 142:198].max() < 40
    beside = np.ones((300, 300), dtype=bool)
    beside[108:152, 138:202] = False
    assert np.abs(before - after)[beside].max() < 40


def test_drawings_outside_go_and_those_across_the_edge_are_cut(tmp_path):
    pdf = pikepdf.new()
    _page(pdf, "1 0 0 rg 10 210 50 50 re f 0 0 1 rg 100 100 m 150 260 l 200 100 l h f 5 5 11 11 re 60 90 20 20 re f "
               "0 G 2 w 20 20 m 20 290 l S 240 20 m 240 290 l S")
    path = _saved(pdf, tmp_path / "d.pdf")
    crop.crop_pages(path, tmp_path / "a.pdf", FRAME)
    assert crop.crop_pages(path, tmp_path / "b.pdf", FRAME, trim_permanently=True).left == {}
    assert _same(tmp_path / "a.pdf", tmp_path / "b.pdf")
    with pikepdf.open(tmp_path / "b.pdf") as pdf:
        said = pdf.pages[0].Contents.read_bytes()
    assert b"10 210 50 50 re" not in said and b"5 5 11 11 re" not in said and b"20 290 l" not in said
    assert b"60 90 20 20 re" in said and b"100 100 m" in said and b"200 100 l" in said
    assert b"260 l" not in said and b"240 290 l" not in said  # the top of the triangle, the end of the line


def test_letters_go_by_what_is_seen_of_them(tmp_path):
    """The edge runs just under a line of capitals: nothing of it shows, so it isn't in the file either."""
    pdf = pikepdf.new()
    _page(pdf, "BT /F 20 Tf 60 201 Td (HIDDEN) Tj 0 -21.5 Td (Shown) Tj ET")
    crop.crop_pages(_saved(pdf, tmp_path / "l.pdf"), tmp_path / "o.pdf", FRAME, trim_permanently=True)
    assert _text(tmp_path / "o.pdf").strip() == "Shown"


def test_what_cant_be_removed_is_said(tmp_path, full):
    with pikepdf.open(full) as pdf:
        shape = pdf.make_stream(b"500 0 0 0 500 500 d1 0 0 400 400 re f")
        pdf.pages[1].Resources.Font.F = pdf.make_indirect(Dictionary(
            Type=Name.Font, Subtype=Name.Type3, FontBBox=[0, 0, 500, 500], FontMatrix=[0.001, 0, 0, 0.001, 0, 0],
            CharProcs=Dictionary(a=shape), Encoding=Dictionary(Differences=Array([32, *[Name.a] * 95])),
            FirstChar=32, LastChar=126, Widths=Array([500] * 95)))
        _saved(pdf, tmp_path / "t.pdf")
    done = crop.crop_pages(tmp_path / "t.pdf", tmp_path / "o.pdf", FRAME, scope="all", trim_permanently=True)
    assert done.left == {2: "it uses a Type3 font"}
    assert crop.left_words(done.left).startswith("Page 2: something that was cut off is still in the file")
    crop.crop_pages(tmp_path / "t.pdf", tmp_path / "a.pdf", FRAME, scope="all")
    assert (_drawn(tmp_path / "a.pdf", 1) == _drawn(tmp_path / "o.pdf", 1)).all()


def test_a_page_that_would_look_different_is_left_as_it_is(tmp_path, full, monkeypatch):
    monkeypatch.setattr(trimcontent.Trimmer, "_goes", lambda self, quad: True)
    done = crop.crop_pages(full, tmp_path / "o.pdf", FRAME, scope="all", trim_permanently=True)
    assert set(done.left) == {1, 2} and "look different" in done.left[1] and "Inside words" in _text(tmp_path / "o.pdf")


def test_descriptions_of_parts_that_are_gone_go_too(tmp_path):
    pdf = pikepdf.new()
    page = _page(pdf, "/P <</MCID 0>> BDC BT /F 12 Tf 60 150 Td (Inside) Tj ET EMC "
                      "/Span <</MCID 1>> BDC BT /F 12 Tf 60 250 Td (Out) Tj ET EMC")
    page.StructParents = 0
    root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
    root.K = Array([pdf.make_indirect(Dictionary(Type=Name.StructElem, S=Name.P, P=root, Pg=page, K=k, ActualText=words, Alt=words))
                    for k, words in enumerate(("KEPTWORDS", "ALTSECRET"))])
    pdf.Root.StructTreeRoot, pdf.Root.MarkInfo = root, Dictionary(Marked=True)
    crop.crop_pages(_saved(pdf, tmp_path / "s.pdf"), tmp_path / "o.pdf", FRAME, trim_permanently=True)
    assert b"KEPTWORDS" in _inside(tmp_path / "o.pdf") and b"ALTSECRET" not in _inside(tmp_path / "o.pdf")


def test_the_crop_tool_and_the_command_line_can_remove_it_too(tmp_path, full, capsys):
    out = tmp_path / "o.pdf"
    assert cli.main(["crop", str(full), "-o", str(out), "-m", "20"]) in (0, None)
    assert b"OUTSIDESECRET" in _inside(out)  # it only no longer shows
    assert cli.main(["crop", str(full), "-o", str(out), "-m", "35", "10", "20", "10", "--remove"]) in (0, None)
    assert "no longer in the file" in capsys.readouterr().out
    assert b"OUTSIDESECRET" not in _inside(out) and _text(out).strip() == "Inside words"


# -- fonts of Chinese, Japanese and Korean text ----------------------------------------------------------------

@pytest.mark.parametrize("cmap, order, codec, font", [
    ("GBK-EUC-H", "GB1", "gbk", "STSong-Light"), ("UniGB-UCS2-H", "GB1", "utf-16-be", "STSong-Light"),
    ("UniJIS-UTF16-H", "Japan1", "utf-16-be", "KozMinPro-Regular"), ("90ms-RKSJ-H", "Japan1", "cp932", "MS-Mincho")])
def test_their_standard_encodings_can_be_redacted(tmp_path, cmap, order, codec, font):
    from pdfmanager import redact

    words, name = ("合同 编号 AB 12 王小明 签字", "王小明") if order == "GB1" else ("契約 番号 AB 12 山田太郎 署名", "山田太郎")
    pdf = pikepdf.new()
    page = _page(pdf, b"BT /F 16 Tf 3 Tw 20 120 Td <" + words.encode(codec).hex().encode() + b"> Tj ET", size=(400, 200))
    descriptor = pdf.make_indirect(Dictionary(Type=Name.FontDescriptor, FontName=Name("/" + font), Flags=6, Ascent=880, Descent=-120,
                                              CapHeight=700, ItalicAngle=0, StemV=80, FontBBox=[-25, -254, 1000, 880]))
    kid = pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.CIDFontType0, BaseFont=Name("/" + font), DW=1000, W=Array([1, 95, 500, 231, 325, 500, 814, 939, 500]),
        CIDSystemInfo=Dictionary(Registry="Adobe", Ordering=order, Supplement=2), FontDescriptor=descriptor))
    page.Resources.Font.F = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type0, BaseFont=Name(f"/{font}-{cmap}"),
                                                         Encoding=Name("/" + cmap), DescendantFonts=Array([kid])))
    path = _saved(pdf, tmp_path / "j.pdf")
    assert _text(path).strip() == words
    report = redact.redact(path, tmp_path / "o.pdf", terms=[name])
    assert report == {1: 1} and report.pictures == {} and report.proof["clean"]
    assert _text(tmp_path / "o.pdf").split() == words.replace(name, "").split()


def test_words_in_letters_without_a_shape_are_covered_whole(tmp_path):
    """A scan with an invisible text layer in a font this computer doesn't have: pdfium gives such letters a
    sliver of a box, and the bar over a found word was a sliver too, with the word still to be read in the scan.
    (Here: a font whose letters are empty, so that it's the same on every computer.)"""
    import numpy as np
    import pypdfium2 as pdfium

    from pdfmanager import redact

    pdf = pikepdf.new()
    page = _page(pdf, b"q 400 0 0 200 0 0 cm /Im Do Q BT 3 Tr /F 16 Tf 20 120 Td (keep SECRET this) Tj ET", size=(400, 200))
    scan = pdf.make_stream(bytes([90]) * 80 * 40, Type=Name.XObject, Subtype=Name.Image, Width=80, Height=40,
                           ColorSpace=Name.DeviceGray, BitsPerComponent=8)
    page.Resources.XObject = Dictionary(Im=scan)
    empty = pdf.make_stream(b"600 0 0 0 0 0 d1")
    names = sorted({c for c in "keep SECRET this" if c != " "})
    page.Resources.Font.F = pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.Type3, FontBBox=[0, 0, 0, 0], FontMatrix=[0.001, 0, 0, 0.001, 0, 0], FirstChar=0, LastChar=127,
        Widths=Array([600] * 128), CharProcs=Dictionary({f"/{c}": empty for c in names}), Resources=Dictionary(),
        Encoding=Dictionary(Type=Name.Encoding, Differences=Array([x for c in names for x in (ord(c), Name("/" + c))]))))
    path = _saved(pdf, tmp_path / "e.pdf")
    assert _text(path).strip() == "keep SECRET this"
    (box,) = redact.find_text(path, ["SECRET"])[0]
    assert box[1] <= 117 and box[3] >= 132, box  # a letter of 16 points standing at 120
    report = redact.redact(path, tmp_path / "o.pdf", terms=["SECRET"])
    assert report == {1: 1} and report.proof["clean"]
    seen = np.asarray(pdfium.PdfDocument(tmp_path / "o.pdf")[0].render(scale=2).to_pil().convert("L"))
    under = seen[int((200 - 132) * 2):int((200 - 117) * 2), 70 * 2:123 * 2]  # SECRET: 68 to 125.6 across
    assert under.max() < 30, under.max()
    assert seen[(200 - 125) * 2, 30 * 2] > 60  # the scan around it stays
