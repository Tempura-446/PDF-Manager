# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What a tool saves looks like what it was given: Compress reads every kind
of picture right, and a page that changed all the same is noticed."""

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest

from pdfmanager import core

RGB16 = [(k * 15, 255 - k * 12, (k * 53) % 256) for k in range(16)]
SPACES = {"/DeviceRGB": 3, "/DeviceGray": 1, "/DeviceCMYK": 4}


def seen(path, number=0, scale=1.0):
    doc = pdfium.PdfDocument(str(path))
    try:
        return np.asarray(doc[number].render(scale=scale).to_pil().convert("RGB"), dtype=float)
    finally:
        doc.close()


def indexed(path, base="/DeviceRGB", bits=8, extra=0, as_string=False, side=160):
    """A page with a 16-colour picture whose colour table is ``extra`` bytes too long (or short)."""
    n = SPACES[base]
    table = b"".join(bytes(c[:n]) if n == 3 else bytes([c[0]]) if n == 1 else bytes((c[0], c[1], c[2], 0))
                     for c in RGB16)
    table = table + b"\n" * extra if extra >= 0 else table[:extra]
    noise = np.random.default_rng(1).integers(0, 4, (side, side))  # (not worth shrinking without it)
    cells = (np.add.outer(np.arange(side) // 40 * 2, np.arange(side) // 40 * 2) + noise) % 16
    if bits == 8:
        data = cells.astype("uint8").tobytes()
    else:
        data = ((cells[:, ::2] << 4) | cells[:, 1::2]).astype("uint8").tobytes()
    with pikepdf.new() as pdf:
        page = pdf.add_blank_page(page_size=(200, 200))
        lookup = pikepdf.String(table) if as_string else pdf.make_stream(table)
        picture = pdf.make_stream(data, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=side,
                                  Height=side, BitsPerComponent=bits,
                                  ColorSpace=pikepdf.Array([pikepdf.Name.Indexed, pikepdf.Name(base), 15, lookup]))
        page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im1=picture))
        page.obj.Contents = pdf.make_stream(b"q 40 0 0 40 80 80 cm /Im1 Do Q")
        pdf.save(path)
    return path


@pytest.mark.parametrize("base", SPACES)
@pytest.mark.parametrize("bits, extra, as_string", [(8, 0, False), (8, 1, False), (8, 1, True),
                                                    (4, 1, False), (4, 0, True)])
def test_a_picture_with_a_colour_table_keeps_its_colours(tmp_path, base, bits, extra, as_string):
    """(A real form's logo had a table one byte too long, a line end: it came out black.)"""
    src = indexed(tmp_path / "a.pdf", base, bits, extra, as_string)
    core.compress(src, tmp_path / "b.pdf", level="high", keep_smaller=False)
    with pikepdf.open(tmp_path / "b.pdf") as pdf:
        assert int(pdf.pages[0].Resources.XObject.Im1.Width) < 160  # it was read and made smaller
    for part in (slice(81, 89), slice(91, 99), slice(101, 109), slice(111, 119)):  # square by square
        before, after = seen(src)[part, part], seen(tmp_path / "b.pdf")[part, part]
        assert np.abs(before.mean((0, 1)) - after.mean((0, 1))).max() < 14


def test_a_picture_with_too_few_colours_in_its_table_stays_as_it_is(tmp_path):
    """(Viewers don't agree on what a missing colour is.)"""
    src = indexed(tmp_path / "a.pdf", extra=-1, as_string=True)
    core.compress(src, tmp_path / "b.pdf", level="high", keep_smaller=False)
    with pikepdf.open(tmp_path / "b.pdf") as pdf:
        assert int(pdf.pages[0].Resources.XObject.Im1.Width) == 160
    assert np.array_equal(seen(src), seen(tmp_path / "b.pdf"))


# -- noticing a page that changed -------------------------------------------------------

def report(path, pages=3, logo=(200, 30, 30), words="Quarterly report", quality=90):
    """Pages with a heading, text and a photo-like logo."""
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    rng = np.random.default_rng(3)
    photo = np.clip(np.array(logo) + rng.normal(0, 14, (400, 500, 3)), 0, 255).astype("uint8")
    buf = path.parent / f"{path.stem}.jpg"
    Image.fromarray(photo).save(buf, quality=quality)
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    for n in range(pages):
        c.drawImage(ImageReader(str(buf)), 450, 700, 100, 60)
        c.setFont("Helvetica-Bold", 18)
        c.drawString(72, 720, f"{words} {n + 1}")
        c.setFont("Helvetica", 11)
        for k in range(20):
            c.drawString(72, 680 - 16 * k, f"Line {k} of the text on page {n + 1}, as long as such lines are.")
        c.showPage()
    c.save()
    return path


def test_a_changed_page_is_noticed_and_re_encoding_is_not(tmp_path):
    from pdfmanager import looks

    src = report(tmp_path / "a.pdf")
    assert looks.changed_pages(src, src) == []
    assert looks.changed_pages(src, report(tmp_path / "q.pdf", quality=25)) == []
    assert looks.changed_pages(src, report(tmp_path / "black.pdf", logo=(0, 0, 0))) == [0, 1, 2]
    assert looks.changed_pages(src, report(tmp_path / "word.pdf", words="report")) == [0, 1, 2]
    assert looks.changed_pages(src, report(tmp_path / "short.pdf", pages=2)) == [2]
    (tmp_path / "bad.pdf").write_bytes(b"not a PDF")
    assert looks.changed_pages(tmp_path / "bad.pdf", src) == looks.changed_pages(src, tmp_path / "bad.pdf") == []


def test_only_what_went_missing_counts_when_a_tool_may_add(tmp_path):
    from pdfmanager import looks

    less, more = report(tmp_path / "a.pdf", words=" "), report(tmp_path / "b.pdf", words="Quarterly report of the year")
    assert looks.changed_pages(less, more, lost_only=True) == []
    assert looks.changed_pages(more, less, lost_only=True) == [0, 1, 2]


def test_a_picture_compress_would_spoil_stays_as_it_was(tmp_path, monkeypatch):
    """Whatever goes wrong in reading a picture: the others are still made smaller."""
    from PIL import Image

    from pdfmanager import imaging

    core.merge([report(tmp_path / "a.pdf", 1), report(tmp_path / "b.pdf", 1, logo=(30, 90, 200))], tmp_path / "c.pdf")
    read = imaging._decode

    def spoilt(obj, size=None):
        image = read(obj, size)
        return Image.new("RGB", image.size) if np.asarray(image)[:, :, 0].mean() > 128 else image
    monkeypatch.setattr(imaging, "_decode", spoilt)
    notes = []
    core.compress(tmp_path / "c.pdf", tmp_path / "d.pdf", level="high", notes=notes)
    assert notes == ["1 page kept its original pictures"]
    with pikepdf.open(tmp_path / "d.pdf") as pdf:
        widths = [int(next(iter(page.Resources.XObject.values())).Width) for page in pdf.pages]
    assert widths[0] == 500 and widths[1] < 200
    assert np.abs(seen(tmp_path / "c.pdf") - seen(tmp_path / "d.pdf")).mean() < 1


@pytest.mark.parametrize("over_itself", [False, True])
def test_a_tool_that_spoils_a_page_saves_nothing_and_says_which(tmp_path, over_itself):
    from pdfmanager import looks

    @looks.kept("Tidying")
    def tidy(path, output, password=None):
        with pikepdf.open(path, allow_overwriting_input=True) as pdf:
            pdf.pages[1].Contents = pdf.make_stream(b"")
            pdf.save(output)

    src = report(tmp_path / "a.pdf")
    whole = src.read_bytes()
    out = src if over_itself else tmp_path / "b.pdf"
    with pytest.raises(core.PdfManagerError, match="^Tidying would have changed how page 2 looks, so nothing was saved"):
        tidy(src, out)
    assert src.read_bytes() == whole and out.exists() == over_itself
    assert looks.pages_text([0, 2]) == "pages 1 and 3"
    assert looks.pages_text([0, 2, 4, 5, 6]) == "pages 1, 3, 5 and 2 more"


def test_what_was_asked_to_go_may_go(tmp_path):
    """Comments taken out on request change the page, and that's right."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.annotations import Highlight
    from pypdf.generic import ArrayObject, FloatObject

    from pdfmanager import archive

    writer = PdfWriter(clone_from=PdfReader(report(tmp_path / "a.pdf", 1)))
    quad = ArrayObject(FloatObject(v) for v in (72, 735, 300, 735, 72, 715, 300, 715))
    writer.add_annotation(0, Highlight(rect=(72, 715, 300, 735), quad_points=quad, highlight_color="ff0000"))
    writer.write(tmp_path / "b.pdf")
    assert archive.sanitize(tmp_path / "b.pdf", tmp_path / "c.pdf", comments=True)["comments"] == 1
    assert archive.sanitize(tmp_path / "b.pdf", tmp_path / "d.pdf")["comments"] == 0
