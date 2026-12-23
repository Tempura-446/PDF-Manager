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
