# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""CMYK colours come out as the viewer shows them (pdfmanager/cmyk.py)."""
import io

import numpy as np
import pikepdf
import pypdfium2 as pdfium
from PIL import Image

from pdfmanager import cmyk, core, imaging


def seen(path):
    doc = pdfium.PdfDocument(str(path))
    try:
        return np.asarray(doc[0].render(scale=1).to_pil().convert("RGB"), int)
    finally:
        doc.close()


def inks():
    return np.random.default_rng(7).integers(0, 256, (64, 64, 4), dtype=np.uint8)


def test_a_picture_in_rgb_is_the_colour_the_viewer_showed():
    data = inks()
    mine = np.asarray(cmyk.to_rgb(Image.fromarray(data, "CMYK")), int)
    viewer = cmyk._shown(np.resize(data.reshape(-1, 4), (81 * 81, 4)))[:64 * 64].reshape(64, 64, 3).astype(int)
    off = np.abs(mine - viewer).max(axis=2)
    assert off.mean() < 2.5 and np.percentile(off, 99) < 12


def test_white_stays_white_and_single_colours_agree_with_pictures():
    assert cmyk.rgb(0, 0, 0, 0) == (1.0, 1.0, 1.0)
    whole = Image.new("CMYK", (1, 1), (255, 128, 0, 0))
    assert cmyk.rgb(1, 128 / 255, 0, 0) == tuple(v / 255 for v in cmyk.to_rgb(whole).getpixel((0, 0)))


def test_the_profile_is_a_whole_one():
    data = cmyk.profile()
    assert int.from_bytes(data[:4], "big") == len(data) and data[36:40] == b"acsp"
    assert data[8] == 2 and data[16:20] == b"CMYK" and len(data) < 45000


def test_converting_a_file_to_rgb_keeps_its_look(tmp_path):
    """The usual formula made printed colours neon: 20 levels off on average, up to 100."""
    data = inks()
    data[:, :, 3] //= 3
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(256, 256))
    name = pikepdf.Name
    page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im=pdf.make_stream(
        data.tobytes(), Type=name.XObject, Subtype=name.Image, Width=64, Height=64, BitsPerComponent=8,
        ColorSpace=name.DeviceCMYK)))
    page.Contents = pdf.make_stream(b"q 256 0 0 192 0 64 cm /Im Do Q 0.6 0 0.9 0.1 k 0 0 128 64 re f "
                                    b"0 0 0 1 k 128 0 128 64 re f")
    pdf.save(tmp_path / "a.pdf")
    core.convert_color(tmp_path / "a.pdf", tmp_path / "out.pdf", "rgb")
    before, after = seen(tmp_path / "a.pdf"), seen(tmp_path / "out.pdf")
    assert np.abs(before - after)[:190].mean() < 4
    assert np.abs(before[224, 64] - after[224, 64]).max() <= 6, "a leaf green stays one"
    assert tuple(after[224, 192]) == (0, 0, 0), "text black is black"


def test_black_ink_alone_is_a_plain_grey():
    r, g, b = imaging._rgb_from_cmyk(0, 0, 0, 0.5)
    assert r == g == b and 0.5 < r < 0.65
    assert imaging._rgb_from_cmyk(0, 0, 0, 1) == (0.0, 0.0, 0.0)


def test_a_broken_viewer_leaves_the_plain_formula(monkeypatch):
    monkeypatch.setattr(cmyk, "_shown", lambda inks: 1 / 0)
    table = cmyk.table.__wrapped__()
    assert tuple(table[0, 0, 0, 0]) == (255, 255, 255) and tuple(table[-1, 0, 0, 0]) == (0, 255, 255)
    assert io.BytesIO(cmyk.profile()).read(4)
