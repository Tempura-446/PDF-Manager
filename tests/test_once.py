# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Work that needs doing once is done once."""

import numpy as np
import pikepdf
import pypdf._page
import pytest
from pikepdf import Dictionary, Name
from PIL import Image

from pdfmanager import core, layout


def _pages(path, count=5):
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                        Encoding=Name.WinAnsiEncoding))
    for n in range(count):
        pdf.add_blank_page(page_size=(300, 200))
        pdf.pages[-1].Resources = Dictionary(Font=Dictionary(F=font))
        pdf.pages[-1].Contents = pdf.make_stream(f"BT /F 12 Tf 20 100 Td (Page number {n + 1}) Tj ET".encode())
    pdf.save(path)
    return path


def test_a_font_is_read_once_for_all_pages(tmp_path, monkeypatch):
    from pypdf.generic import _font

    read = []
    original = _font.get_encoding
    monkeypatch.setattr(_font, "get_encoding", lambda font: read.append(font) or original(font))
    path = _pages(tmp_path / "a.pdf")
    assert core.extract_text(path).split("\n\f\n") == [f"Page number {n}" for n in range(1, 6)]
    assert len(read) == 1
    core.extract_text(path)
    assert len(read) == 2  # another reader of the same file reads it itself


def test_a_font_that_is_being_written_is_read_as_it_is_now(tmp_path):
    writer = core.clone_document(core.open_pdf(_pages(tmp_path / "a.pdf", 1)))
    font = writer.pages[0]["/Resources"]["/Font"]["/F"]
    read = pypdf._page.Font.from_font_resource
    assert read(font).name == "Helvetica"
    font[pypdf.generic.NameObject("/BaseFont")] = pypdf.generic.NameObject("/Courier")
    assert read(font).name == "Courier"


@pytest.mark.parametrize("kind", ["jpeg", "png"])
def test_a_photo_is_not_packed_as_png_as_well_as_can_be(monkeypatch, kind):
    if kind == "jpeg":  # a photo: soft shapes and some grain
        y, x = np.mgrid[0:300, 0:400]
        rng = np.random.default_rng(1)
        picture = np.stack([120 + 90 * np.sin((x + y * k) / 60) for k in (1, 2, 3)], axis=2) + rng.normal(0, 4, (300, 400, 3))
        image = Image.fromarray(np.clip(picture, 0, 255).astype("uint8"))
    else:
        image = Image.new("RGB", (400, 300), "white")
        image.paste((200, 0, 0), (50, 50, 200, 120))
    slow = []
    original = layout.saved
    monkeypatch.setattr(layout, "saved", lambda im, k, **how: slow.append(how) or original(im, k, **how))
    data, made = layout.encode(image)
    assert made == kind and len(data) == min(len(original(image, "JPEG", quality=85, optimize=True)),
                                             len(original(image, "PNG", optimize=True)))
    assert ({"optimize": True} in slow) == (kind == "png")
