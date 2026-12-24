# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What the review of 3.7.0 found, one test each (the follow-up of releases: test_follow_release.py)."""
import io
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
import reportlab
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
from pikepdf import Array, Dictionary, Name, String
from PIL import Image
from pypdf import PdfReader, PdfWriter

sys.path.insert(0, str(Path(__file__).parent))

from pdfmanager import (archive, core, crop, formdetect, gui, imaging, pdfafix, pdfafonts, redact,  # noqa: E402
                        risks, webpage)
from pdfmanager.translate import pipeline  # noqa: E402

VERA = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"


def _helvetica(pdf):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))


def _page(pdf, content, size=(400, 200), **resources):
    page = pdf.add_blank_page(page_size=size)
    page.Resources = Dictionary(**{"Font": Dictionary(F=_helvetica(pdf)), **resources})
    page.Contents = pdf.make_stream(content)
    return page


def _text(path, page=0):
    return pdfium.PdfDocument(path)[page].get_textpage().get_text_range()


def _drawn(path, page=0, scale=2):
    return np.asarray(pdfium.PdfDocument(path)[page].render(scale=scale).to_pil().convert("L"), dtype=int)


def _holds(path, words):
    with pikepdf.open(path) as pdf:
        return any(isinstance(o, pikepdf.Stream) and words in o.read_bytes() for o in pdf.objects)


# -- Make safe, Remove hidden data ------------------------------------------------------------

@pytest.mark.parametrize("listed", [False, True])
def test_a_program_goes_from_every_place_that_names_it(tmp_path, listed):
    pdf = pikepdf.new()
    page = _page(pdf, b"")
    spec = pdf.make_indirect(Dictionary(Type=Name.Filespec, F=String("evil.exe"), UF=String("evil.exe"),
                                        EF=Dictionary(F=pdf.make_stream(b"MZprogrambytes" * 20))))
    picture = pdf.make_stream(b"\0", Type=Name.XObject, Subtype=Name.Image, Width=1, Height=1,
                              ColorSpace=Name.DeviceGray, BitsPerComponent=8, AF=Array([spec]))
    page.Resources.XObject = Dictionary(I=picture)
    pdf.Root.AF, page.AF = Array([spec]), Array([spec])
    if listed:
        pdf.Root.Names = Dictionary(EmbeddedFiles=Dictionary(Names=Array([String("evil.exe"), spec])))
    else:
        page.Annots = Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=Name.FileAttachment,
                                                          Rect=[5, 5, 20, 20], FS=spec))])
    pdf.save(tmp_path / "a.pdf")
    risks.make_safe(tmp_path / "a.pdf", tmp_path / "o.pdf")
    assert _holds(tmp_path / "a.pdf", b"MZprogram") and not _holds(tmp_path / "o.pdf", b"MZprogram")


def test_a_font_that_is_called_af_is_no_attached_file(tmp_path):
    pdf = pikepdf.new()
    page = _page(pdf, b"BT /AF 20 Tf 50 100 Td (Words) Tj ET")
    page.Resources.Font = pdf.make_indirect(Dictionary(AF=_helvetica(pdf)))
    pdf.save(tmp_path / "a.pdf")
    archive.sanitize(tmp_path / "a.pdf", tmp_path / "o.pdf")
    with pikepdf.open(tmp_path / "o.pdf") as done:
        assert list(done.pages[0].Resources.Font.keys()) == ["/AF"]
    assert _text(tmp_path / "o.pdf").strip() == "Words"


# -- Crop with removal ------------------------------------------------------------------------

def _cropped(tmp_path, content, frame=(0, 0, 200, 200), **more):
    """The page's content after a crop with removal, and why something is left;
    what shows has to be the same as after a crop without, and not nothing."""
    tmp_path = Path(tempfile.mkdtemp(dir=tmp_path))
    pdf = pikepdf.new()
    page = _page(pdf, content)
    for key, value in more.items():
        page[f"/{key}"] = value(pdf)
    pdf.save(tmp_path / "a.pdf")
    crop.crop_pages(tmp_path / "a.pdf", tmp_path / "kept.pdf", frame)
    left = crop.crop_pages(tmp_path / "a.pdf", tmp_path / "cut.pdf", frame, trim_permanently=True).left
    kept, cut = _drawn(tmp_path / "kept.pdf"), _drawn(tmp_path / "cut.pdf")
    assert kept.shape == cut.shape and (np.abs(kept - cut) > 90).sum() < 12
    assert (cut < 200).sum() > (40 if content else -1)
    with pikepdf.open(tmp_path / "cut.pdf") as done:
        return done.pages[0].Contents.read_bytes(), left


@pytest.mark.parametrize("content, secret", [
    (b"0 0 1 rg 20 20 m 380 20 l 380 180 l 200 30 l 20 180 l f", b"380"),                       # a filled shape
    (b"3 w 20 20 m 150 190 300 190 390 77 c S", b"390 77"),                                      # a curve
    (b"0.9 0.2 0.1 RG 0.8 g 4 w 20 20 m 377 40 l 120 170 l b", b"377"),                          # filled, closed and drawn around
    (b"[7 3] 2 d 2 w 20 50 m 377 90 l S", b"377"),                                               # a dashed line
    (b"q 0.8 0.6 -0.6 0.8 60 -60 cm 100 100 m 377 100 l 100 250 l h W n 0 1 0 rg 0 0 400 400 re f Q", b"377"),  # a clip, turned
    (b"0 1 1 0 k 150 50 233 60 re f", b"233"),                                                   # a rectangle
])
def test_a_drawing_that_crosses_the_edge_ends_there(tmp_path, content, secret):
    said, left = _cropped(tmp_path, content)
    assert left == {} and secret not in said


def test_what_still_crosses_the_edge_is_said(tmp_path):
    said, left = _cropped(tmp_path, b"[7 3] 0 d 20 20 m 377 20 l 377 180 l h S")
    assert left == {1: "a dashed line crosses the edge"} and b"377" in said

    def box(kind):
        return lambda pdf: Array([pdf.make_indirect(Dictionary(Type=Name.Annot, Subtype=kind, Rect=[100, 50, 300, 90]))])

    assert _cropped(tmp_path, b"", Annots=box(Name.Square))[1] == {1: "a comment or a form field crosses the edge"}
    assert _cropped(tmp_path, b"", Annots=box(Name.Link))[1] == {}  # (nothing of it shows)


def test_no_file_is_left_when_removing_fails(tmp_path, monkeypatch):
    pdf = pikepdf.new()
    _page(pdf, b"")
    pdf.save(tmp_path / "a.pdf")

    def fails(*_args, **_options):
        raise core.PdfManagerError("no")

    monkeypatch.setattr(crop, "remove_outside", fails)
    with pytest.raises(core.PdfManagerError):
        crop.crop_pages(tmp_path / "a.pdf", tmp_path / "o.pdf", (0, 0, 200, 200), trim_permanently=True)
    assert not (tmp_path / "o.pdf").exists()


def test_deleted_elements_of_a_tagged_file_are_no_obstacle(tmp_path):
    def tags(pdf):
        root = pdf.make_indirect(Dictionary(Type=Name.StructTreeRoot))
        part = Dictionary(Type=Name.StructElem, S=Name.P, P=root, Pg=pdf.pages[0].obj, K=Array([None, 1]), Alt=String("OUTSIDEWORDS"))
        gone = Dictionary(Type=Name.StructElem, S=Name.P, P=root, Pg=pdf.pages[0].obj,
                          K=Dictionary(Type=Name.MCR, Pg=pdf.pages[0].obj, MCID=None))
        root.K = Array([pdf.make_indirect(part), pdf.make_indirect(gone)])
        pdf.Root.StructTreeRoot = root
        return 0

    said, left = _cropped(tmp_path, b"/P <</MCID 0>> BDC BT /F 12 Tf 20 100 Td (in) Tj ET EMC "
                                    b"/P <</MCID 1>> BDC BT /F 12 Tf 300 100 Td (out) Tj ET EMC", StructParents=tags)
    assert left == {} and b"(in)" in said and b"(out)" not in said


# -- Redact, Make fillable, colours -----------------------------------------------------------

def test_a_very_large_fax_scan_is_redacted_beside_text_that_stays(tmp_path):
    kept = io.BytesIO()
    Image.new("1", (15000, 400), 0).save(kept, "TIFF", compression="group4", tiffinfo={278: 400})
    tags = Image.open(io.BytesIO(kept.getvalue())).tag_v2
    pdf = pikepdf.new()
    fax = pdf.make_stream(kept.getvalue()[tags[273][0]:tags[273][0] + tags[279][0]], Type=Name.XObject, Subtype=Name.Image,
                          Width=15000, Height=400, ColorSpace=Name.DeviceGray, BitsPerComponent=1,
                          Filter=Name.CCITTFaxDecode, DecodeParms=Dictionary(K=-1, Columns=15000, Rows=400))
    _page(pdf, b"q 1500 0 0 40 0 0 cm /I Do Q BT /F 12 Tf 20 10 Td (keep these words) Tj ET", (1500, 40),
          XObject=Dictionary(I=fax))
    pdf.save(tmp_path / "a.pdf")
    done = redact.redact(tmp_path / "a.pdf", tmp_path / "o.pdf", boxes={0: [(700, 0, 800, 40)]})
    assert done.pictures == {} and _text(tmp_path / "o.pdf").strip() == "keep these words"
    drawn = _drawn(tmp_path / "o.pdf", scale=1)
    assert drawn[4:-4, 704:796].max() < 40 and drawn[:, 200:690].min() > 200


def test_a_tinted_box_that_runs_off_the_page_has_its_edges(tmp_path):
    page = np.full((200, 300), 255, np.uint8)
    page[50:100, 0:150] = 225
    assert formdetect._shade_ends(page, -10, 150, 50, 2) and formdetect._shade_ends(page, 4, 150, 50, 2)
    page[20:100, 0:150] = 225  # the same tint goes on above
    assert not formdetect._shade_ends(page, -10, 150, 50, 2)


def test_cmyk_colours_stay_what_they_are(tmp_path):
    pdf = pikepdf.new()
    _page(pdf, b"1 0 0 0 k 0 0 9 9 re f 0.2 0.3 0 0.5 K 9 9 9 9 re S 1 0 0 rg 20 20 9 9 re f")
    pdf.save(tmp_path / "a.pdf")
    writer = PdfWriter(clone_from=str(tmp_path / "a.pdf"))
    imaging.convert_colors(writer, "cmyk")
    said = [(op.decode(), [round(float(v), 3) for v in values]) for values, op in
            writer.pages[0].get_contents().operations if op in (b"k", b"K", b"rg")]
    assert said[:2] == [("k", [1, 0, 0, 0]), ("K", [0.2, 0.3, 0, 0.5])] and said[2][0] == "k"


# -- Translate, Web page, Redline -------------------------------------------------------------

def test_only_the_second_page_is_drawn_on(tmp_path):
    pdf = pikepdf.new()
    for words in (b"Original", b"Overlay"):
        _page(pdf, b"BT /F 20 Tf 50 100 Td (" + words + b") Tj ET")
    pdf.save(tmp_path / "a.pdf")
    pages, writer = PdfReader(tmp_path / "a.pdf").pages, PdfWriter()
    writer.add_page(pages[0])
    pipeline._second_page(writer, 0, pages[0]).merge_page(pages[1])
    writer.write(tmp_path / "o.pdf")
    assert _text(tmp_path / "o.pdf").strip() == "Original" and "Overlay" in _text(tmp_path / "o.pdf", 1)


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_a_translated_text_stands_upright_where_the_page_shows(tmp_path, monkeypatch, rotate):
    """On a page whose corner isn't at 0, 0, and that is turned."""
    pdf = pikepdf.new()
    page = _page(pdf, b"BT /F 12 Tf 1050 1500 Td (Some words to be translated here) Tj ET", (400, 600))
    page.MediaBox, page.Rotate = Array([1000, 1000, 1400, 1600]), rotate
    pdf.save(tmp_path / "a.pdf")
    monkeypatch.setattr(pipeline, "_extract_layout_blocks", lambda *_a, **_k: [])
    pipeline.translate_pdf(tmp_path / "a.pdf", tmp_path / "o.pdf", "en", "de", mode="in-place",
                           translator=lambda text, *_a, **_k: "Einige Worte" if isinstance(text, str) else ["Einige Worte"] * len(text))
    rows, columns = (_drawn(tmp_path / "o.pdf") < 120).nonzero()
    assert len(rows) and np.ptp(columns) > 3 * np.ptp(rows)  # a line of words, not a column
    assert rows.max() < 300 and columns.min() < 200          # at the top, on the left


@pytest.mark.parametrize("first, start", [(0, ' start="0"'), (1, ""), (4, ' start="4"')])
def test_a_list_begins_with_its_own_number(tmp_path, first, start):
    pdf = pikepdf.new()
    lines = b" ".join(b"(%d. %s) '" % (first + i, words) for i, words in
                      enumerate((b"Preparation of the parts", b"Install the parts", b"Run the machine")))
    _page(pdf, b"BT /F 12 Tf 14 TL 50 700 Td " + lines + b" ET", (612, 792))
    pdf.save(tmp_path / "a.pdf")
    webpage.pdf_to_html(tmp_path / "a.pdf", tmp_path / "a.html")
    assert f"<ol{start}>" in (tmp_path / "a.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("protected", ["original", "revised", None])
def test_a_comparison_with_a_protected_file_is_protected_too(tmp_path, protected):
    raw = {}
    for name, days in (("original", b"30"), ("revised", b"60")):
        pdf = pikepdf.new()
        _page(pdf, b"BT /F 12 Tf 20 100 Td (Payment shall be Net " + days + b" days.) Tj ET")
        kept = io.BytesIO()
        pdf.save(kept, **({"encryption": pikepdf.Encryption(user="pw", owner="pw")} if name == protected else {}))
        raw[name] = kept.getvalue()
    parts = [b'name="password"\r\n\r\npw'] + [b'name="%s"; filename="%s.pdf"\r\nContent-Type: application/pdf\r\n\r\n%s' % (
        field, name.encode(), raw[name]) for field, name in ((b"old", "original"), (b"new", "revised"))]
    body = b"".join(b"--zpdfedge\r\nContent-Disposition: form-data; " + part + b"\r\n" for part in parts) + b"--zpdfedge--\r\n"
    server, _ = gui.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}/api/redline", data=body, method="POST",
            headers={"X-Pdfm-Token": server.token, "Content-Type": "multipart/form-data; boundary=zpdfedge"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            done = PdfReader(io.BytesIO(answer.read()))
    finally:
        server.shutdown()
        server.server_close()
    assert done.is_encrypted == bool(protected)


# -- PDF/A --------------------------------------------------------------------------------------

def _pdfa(tmp_path):
    notes = []
    pdfafix.convert(tmp_path / "a.pdf", tmp_path / "o.pdf", level="2", notes=notes)
    return notes


def _truetype(pdf, drop=()):
    """An embedded font that calls itself symbolic, names WinAnsi, and whose
    own table is in the Mac's order (without the codes of ``drop``)."""
    font = TTFont(VERA)
    best, wide, em = font.getBestCmap(), font["hmtx"], font["head"].unitsPerEm
    mac = CmapSubtable.newSubtable(6)
    mac.platformID, mac.platEncID, mac.language = 1, 0, 0
    of_mac = {code: ord(bytes([code]).decode("mac_roman")) for code in range(32, 256) if code != 127 and code not in drop}
    mac.cmap = {code: best[char] for code, char in of_mac.items() if char in best}
    font["cmap"].tables = [t for t in font["cmap"].tables if (t.platformID, t.platEncID) == (3, 1)] + [mac]
    kept = io.BytesIO()
    font.save(kept)
    chars = [ord(bytes([code]).decode("cp1252", "replace")) for code in range(32, 256)]
    widths = [round(wide[best[char]][0] * 1000 / em) if char in best else 600 for char in chars]
    name = Name("/ABCDEF+BitstreamVeraSans")
    about = Dictionary(Type=Name.FontDescriptor, FontName=name, Flags=4, FontBBox=[-1000, -300, 1500, 1000], ItalicAngle=0,
                       Ascent=900, Descent=-230, CapHeight=700, StemV=80, FontFile2=pdf.make_stream(kept.getvalue()))
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.TrueType, BaseFont=name, FirstChar=32, LastChar=255,
                                        Widths=Array(widths), Encoding=Name.WinAnsiEncoding,
                                        FontDescriptor=pdf.make_indirect(about)))


@pytest.mark.parametrize("drop", [(), (0x80, 0xE9)])
def test_accented_letters_stay_the_same_ones(tmp_path, drop):
    pdf = pikepdf.new()
    line = "Un été très agréable à la forêt".encode("cp1252")
    _page(pdf, b"BT /T 14 Tf 20 100 Td (" + line + b") Tj ET", Font=Dictionary(T=_truetype(pdf, drop)))
    pdf.save(tmp_path / "a.pdf")
    _pdfa(tmp_path)
    before, after = _drawn(tmp_path / "a.pdf"), _drawn(tmp_path / "o.pdf")
    assert (before < 120).sum() > 500 and (np.abs(before - after) > 60).sum() == 0
    assert _text(tmp_path / "o.pdf").strip() == line.decode("cp1252")


def _composite(pdf, encoding, kid):
    return pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type0, BaseFont=kid.BaseFont,
                                        Encoding=Name(f"/{encoding}"), DescendantFonts=Array([kid])))


def _level_and_upright(pdf):
    """Two fonts, for level and for upright text, that share one that isn't in the file."""
    about = pdf.make_indirect(Dictionary(Type=Name.FontDescriptor, FontName=Name("/MS-Mincho"), Flags=6, Ascent=880, Descent=-120,
                                         CapHeight=700, ItalicAngle=0, StemV=80, FontBBox=[-25, -254, 1000, 880]))
    kid = pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.CIDFontType0, BaseFont=Name("/MS-Mincho"), DW=1000, FontDescriptor=about,
        CIDSystemInfo=Dictionary(Registry=String("Adobe"), Ordering=String("Japan1"), Supplement=2)))
    return _composite(pdf, "UniJIS-UTF16-H", kid), _composite(pdf, "UniJIS-UTF16-V", kid)


def test_level_and_upright_text_get_a_font_each():
    pdf = pikepdf.new()
    level, upright = _level_and_upright(pdf)
    pdf.Root.Kept = Array([level, upright])
    pdfafonts._own_descendants(pdf)
    one, other = level.DescendantFonts[0], upright.DescendantFonts[0]
    assert one.objgen != other.objgen and one.BaseFont == other.BaseFont == "/MS-Mincho"


@pytest.mark.skipif(not any(pdfafonts._face(f, False, False, strict=False) for f in pdfafonts.ASIAN["Japan1"][1]),
                    reason="needs a Japanese font")
def test_upright_text_shows_beside_level_text(tmp_path):
    pdf = pikepdf.new()
    level, upright = _level_and_upright(pdf)
    words = [text.encode("utf-16-be").hex().encode() for text in ("契約番号山田太郎署名", "東京都港区")]
    _page(pdf, b"BT /H 16 Tf 20 200 Td <" + words[0] + b"> Tj ET BT /V 16 Tf 500 250 Td <" + words[1] + b"> Tj ET", (600, 300),
          Font=Dictionary(H=level, V=upright))
    pdf.save(tmp_path / "a.pdf")
    _pdfa(tmp_path)
    drawn = _drawn(tmp_path / "o.pdf") < 120
    assert drawn[:, :900].sum() > 500 and drawn[:, 940:].sum() > 500


def _squares(pdf):
    """An embedded font for upright text whose letters 1 to 3 are squares and whose 0 is empty."""
    def square(size):
        pen = TTGlyphPen(None)
        for at, point in enumerate(((100, 0), (100, size), (100 + size, size), (100 + size, 0))):
            (pen.lineTo if at else pen.moveTo)(point)
        pen.closePath()
        return pen.glyph()

    names = [".notdef", "a", "b", "c"]
    build = FontBuilder(1000, isTTF=True)
    build.setupGlyphOrder(names)
    build.setupCharacterMap({97: "a", 98: "b", 99: "c"})
    build.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "a": square(600), "b": square(650), "c": square(700)})
    build.setupHorizontalMetrics({name: (1000, 100 if name != ".notdef" else 0) for name in names})
    build.setupHorizontalHeader(ascent=880, descent=-120)
    build.setupOS2(sTypoAscender=880, usWinAscent=880, usWinDescent=120)
    build.setupNameTable({"familyName": "Squares", "styleName": "Regular"})
    build.setupPost()
    kept = io.BytesIO()
    build.save(kept)
    name = Name("/ABCDEF+Squares")
    about = Dictionary(Type=Name.FontDescriptor, FontName=name, Flags=4, Ascent=880, Descent=-120, CapHeight=700, ItalicAngle=0,
                       StemV=80, FontBBox=[0, -120, 1000, 880], FontFile2=pdf.make_stream(kept.getvalue()))
    kid = pdf.make_indirect(Dictionary(
        Type=Name.Font, Subtype=Name.CIDFontType2, BaseFont=name, DW=1000, CIDToGIDMap=Name.Identity,
        CIDSystemInfo=Dictionary(Registry=String("Adobe"), Ordering=String("Identity"), Supplement=0),
        FontDescriptor=pdf.make_indirect(about)))
    return _composite(pdf, "Identity-V", kid)


def test_upright_letters_after_a_gap_stay_in_their_places(tmp_path):
    pdf = pikepdf.new()
    _page(pdf, b"BT /V 16 Tf 100 250 Td <0001000000020003> Tj ET", (200, 300), Font=Dictionary(V=_squares(pdf)))
    pdf.save(tmp_path / "a.pdf")
    _pdfa(tmp_path)
    before, after = (_drawn(tmp_path / name) < 120 for name in ("a.pdf", "o.pdf"))
    assert before.sum() > 500 and (before != after).sum() < 12


@pytest.mark.parametrize("shared", [False, True])
def test_overprint_settings_go_wherever_they_are_written(tmp_path, shared):
    pdf = pikepdf.new()
    setting = Dictionary(OP=True, op=True, OPM=1)
    _page(pdf, b"/G gs 1 0 0 0 k 50 50 90 90 re f", Font=Dictionary(),
          ExtGState=Dictionary(G=pdf.make_indirect(setting) if shared else setting))
    pdf.save(tmp_path / "a.pdf")
    _pdfa(tmp_path)
    with pikepdf.open(tmp_path / "o.pdf") as done:
        assert int(done.pages[0].Resources.ExtGState.G.get("/OPM", 0)) == 0
