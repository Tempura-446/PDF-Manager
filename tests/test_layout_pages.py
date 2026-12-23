# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for how layout.py reads pages: turned ones, in any order, and which
kind of file a picture becomes."""
import random

import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from pdfmanager import layout


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_box_goes_to_the_page_as_shown_and_back(rotation):
    geometry = layout.Geometry((-11.5, 20, 600.5, 812), rotation)
    box = (30, 100, 250, 180)
    shown = geometry.box(*box)
    assert (shown[2] - shown[0], shown[3] - shown[1]) == ((80, 220) if rotation in (90, 270) else (220, 80))
    assert geometry.back(shown) == pytest.approx(box)


def test_letters_dont_depend_on_what_was_read_before(tmp_path):
    """Fonts that aren't in the file are lent by one that is stretched for
    each letter: pdfium gave a letter's box as the last one drawn had it."""
    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=(400, 300))
    words = ["Waffle Avenue", "Type fjord", "MMM iii WWW", "Total 1,204.50", "(quick) [brown]"]
    for page in range(5):
        for k, name in enumerate(("Helvetica", "Times-Italic", "Helvetica-BoldOblique", "Courier")):
            c.setFont(name, 9 + 2 * k)
            c.drawString(30, 250 - 40 * k, words[(page + k) % 5])
        c.showPage()
    c.save()

    def boxes(order):
        with layout.Document(tmp_path / "a.pdf") as doc:
            read = {i: [(ch.text, round(ch.x0, 3), round(ch.x1, 3), ch.space)
                        for line in doc.page(i).lines for ch in line.chars] for i in order}
        return [read[i] for i in range(5)]

    assert boxes([0, 1, 2, 3, 4]) == boxes([4, 2, 0, 3, 1])


def test_a_flat_picture_stays_exact_however_well_png_packs(monkeypatch):
    """How small a quickly packed PNG gets differs between systems: on Windows
    and macOS a picture of one colour was taken for a photo."""
    real = layout.saved

    def packs_badly(image, kind, **options):
        data = real(image, kind, **options)
        return data + bytes(image.width * image.height // 10) if options.get("compress_level") == 1 else data

    flat = Image.new("RGB", (300, 200), (30, 120, 200))
    assert layout.encode(flat)[1] == "png"
    monkeypatch.setattr(layout, "saved", packs_badly)
    assert layout.encode(flat)[1] == "png"
    dice = random.Random(1)
    photo = Image.frombytes("RGB", (30, 20), dice.randbytes(1800)).resize((300, 200), Image.BICUBIC)
    assert layout.encode(photo)[1] == "jpeg"
