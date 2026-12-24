# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Colour profiles of phone pictures in PDF/A-1, and font tables cut short."""

import io
import struct

import numpy as np
import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name
from PIL import Image, ImageCms

from pdfmanager import archive, icc, pdfacheck, pdfafonts


def _fixed(*values):
    return struct.pack(f">{len(values)}i", *(round(v * 65536) for v in values))


def _phone_profile(curve=(3, 2.4, 1 / 1.055, 0.055 / 1.055, 1 / 12.92, 0.04045), extra=()):
    """What an iPhone puts in its pictures: Display P3, ICC version 4."""
    text = lambda t: b"mluc" + bytes(4) + struct.pack(">II2s2sII", 1, 12, b"en", b"US", 2 * len(t), 28) + t.encode("utf-16-be")
    xyz = lambda *v: b"XYZ " + bytes(4) + _fixed(*v)
    trc = b"para" + bytes(4) + struct.pack(">HH", curve[0], 0) + _fixed(*curve[1:])
    tags = {b"desc": text("Display P3"), b"cprt": text("Free"), b"wtpt": xyz(0.9642, 1, 0.8249),
            b"rXYZ": xyz(0.5151, 0.2412, -0.0011), b"gXYZ": xyz(0.292, 0.6922, 0.0419), b"bXYZ": xyz(0.1571, 0.0666, 0.7841),
            b"rTRC": trc, b"gTRC": trc, b"bTRC": trc, **dict(extra)}
    table, body, start = struct.pack(">I", len(tags)), b"", 132 + 12 * len(tags)
    for name, value in tags.items():
        table += name + struct.pack(">II", start + len(body), len(value))
        body += value + bytes(-len(value) % 4)
    head = (struct.pack(">I", start + len(body)) + bytes(4) + bytes([4, 0, 0, 0]) + b"mntrRGB XYZ " + bytes(12) + b"acsp"
            + bytes(28) + _fixed(0.9642, 1, 0.8249) + bytes(48))
    return head + table + body


@pytest.mark.parametrize("curve", [(0, 2.2), (1, 2.2, 0.9, 0.1), (2, 2.2, 0.9, 0.05, 0.01),
                                   (3, 2.4, 1 / 1.055, 0.055 / 1.055, 1 / 12.92, 0.04045),
                                   (4, 2.4, 1 / 1.055, 0.055 / 1.055, 1 / 12.92, 0.04045, 0.001, 0.001)])
def test_a_profile_in_version_2_means_the_same_colours(curve):
    old = _phone_profile(curve)
    new = icc.version_2(old)
    assert icc.about(old) == (4, "mntr", "RGB") and icc.about(new) == (2, "mntr", "RGB")
    assert len(new) == struct.unpack(">I", new[:4])[0]
    picture = Image.fromarray(np.random.default_rng(1).integers(0, 256, (100, 100, 3), "uint8"))
    shown = [np.asarray(ImageCms.profileToProfile(picture, ImageCms.ImageCmsProfile(io.BytesIO(p)),
                                                  ImageCms.createProfile("sRGB"))).astype(int) for p in (old, new)]
    assert abs(shown[0] - shown[1]).max() <= 2
    assert "Display P3" in ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(new)))


def test_a_profile_with_tables_of_colours_is_left_alone():
    assert icc.version_2(_phone_profile(extra=[(b"A2B0", bytes(32))])) is None
    assert icc.about(b"not a profile") is None


def _photo(path, profile):
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(200, 200))
    space = Array([Name.ICCBased, pdf.make_stream(profile, N=3)])
    pdf.pages[0].Resources = Dictionary(XObject=Dictionary(P=pdf.make_stream(
        bytes(range(12)), Type=Name.XObject, Subtype=Name.Image, Width=2, Height=2, BitsPerComponent=8, ColorSpace=space)))
    pdf.pages[0].Contents = pdf.make_stream(b"q 100 0 0 100 50 50 cm /P Do Q")
    pdf.save(path)
    return path


@pytest.mark.parametrize("level, version", [("1", 2), ("2", 4)])
def test_a_phone_picture_in_pdfa(tmp_path, level, version):
    src, out = _photo(tmp_path / "a.pdf", _phone_profile()), tmp_path / "out.pdf"
    said = [i["message"] for i in pdfacheck.check(src, level=f"{level}b", engine="builtin")["issues"]]
    assert any("ICC version 4" in message for message in said) == (level == "1")
    archive.to_pdfa(src, out, level=level, engine="builtin")
    assert pdfacheck.check(out, level=f"{level}b", engine="builtin")["issues"] == []
    with pikepdf.open(out) as pdf:
        assert icc.about(pdf.pages[0].Resources.XObject.P.ColorSpace[1].read_bytes())[0] == version


def test_a_damaged_profile_is_said(tmp_path):
    src = _photo(tmp_path / "a.pdf", b"nothing of the kind")
    said = [i["message"] for i in pdfacheck.check(src, level="2b", engine="builtin")["issues"]]
    assert any("profile in the file is damaged" in message for message in said)


def test_a_table_of_codes_that_is_cut_short():
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    build = FontBuilder(1000, isTTF=True)
    build.setupGlyphOrder([".notdef", "one"])
    build.setupCharacterMap({0x21: "one"})
    build.setupGlyf({name: TTGlyphPen(None).glyph() for name in (".notdef", "one")})
    build.setupHorizontalMetrics({".notdef": (500, 0), "one": (600, 0)})
    build.setupHorizontalHeader(ascent=800, descent=-200)
    build.setupPost()
    held = io.BytesIO()
    build.save(held)
    data = bytearray(held.getvalue())
    at = next(at for at in range(12, 12 + 16 * data[5], 16) if data[at:at + 4] == b"cmap")
    size = struct.unpack(">I", data[at + 12:at + 16])[0]
    assert pdfafonts._whole_codes(bytes(data)) == bytes(data)
    data[at + 12:at + 16] = struct.pack(">I", size - 6)
    pdf = pikepdf.new()
    program = pdfafonts.Program(pdf.make_stream(bytes(data)))
    assert program.by_char() == {0x21: 1}
    program.changed = True
    program.save()
    assert pdfafonts.Program(program.stream).by_char() == {0x21: 1}
