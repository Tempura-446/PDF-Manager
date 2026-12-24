# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What CMYK colours look like on a screen.

The usual formula (red = 1 - cyan - black) makes printed colours far too
bright: a leaf turns neon, black goes blacker than the ink. Viewers use a
table of measured ink colours instead. ZPDF reads that table off its own
viewer, once, and makes a colour profile of it, so that

- a picture or colour converted to RGB is the colour the page showed
  (``to_rgb``, ``rgb``), and
- a file can say what its CMYK means and keep it (``profile``: PDF/A).
"""
import functools
import io
import logging
import struct

STEPS = 9  # shades of each ink in the table (the viewer's own table has as many)
# sRGB's primaries brought to D50, what colour profiles count in.
_TO_XYZ = ((0.4360747, 0.3850649, 0.1430804), (0.2225045, 0.7168786, 0.0606169),
           (0.0139322, 0.0971045, 0.7141733))
_WHITE = (0.9642, 1.0, 0.8249)


@functools.lru_cache(maxsize=1)
def table():
    """The sRGB colours (0-255) of STEPS shades of each ink, as the viewer
    shows them: an array [cyan][magenta][yellow][black][3]."""
    import numpy as np

    levels = np.round(np.linspace(0, 255, STEPS)).astype(np.uint8)
    inks = np.stack(np.meshgrid(levels, levels, levels, levels, indexing="ij"), axis=-1).reshape(-1, 4)
    try:
        shown = _shown(inks)
    except Exception as exc:  # the viewer isn't there: the plain formula
        logging.getLogger("zpdf").debug("cmyk.table: %s", exc)
        part = 1 - inks.astype(float) / 255
        shown = np.round(255 * part[:, :3] * part[:, 3:]).astype(np.uint8)
    return shown.reshape(STEPS, STEPS, STEPS, STEPS, 3)


def _shown(inks):
    """The viewer's colours for rows of (cyan, magenta, yellow, black)."""
    import pikepdf
    import pypdfium2 as pdfium

    from pdfmanager import engines

    side = STEPS * STEPS
    with pikepdf.new() as pdf:
        page = pdf.add_blank_page(page_size=(side * 4, side * 4))
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(I=pdf.make_stream(
            inks.tobytes(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=side, Height=side,
            BitsPerComponent=8, ColorSpace=pikepdf.Name.DeviceCMYK)))
        page.Contents = pdf.make_stream(b"%d 0 0 %d 0 0 cm /I Do" % (side * 4, side * 4))
        data = io.BytesIO()
        pdf.save(data)
    with engines.PDFIUM_LOCK:
        doc = pdfium.PdfDocument(data.getvalue())
        try:
            page = doc[0]
            image = page.render(scale=1, rev_byteorder=True).to_numpy()[:, :, :3].copy()
            page.close()
        finally:
            doc.close()
    return image[2::4, 2::4].reshape(-1, 3)  # the middle of each patch


@functools.lru_cache(maxsize=1)
def profile():
    """An ICC (version 2) profile for the CMYK the viewer shows."""
    import numpy as np

    colours = table().reshape(-1, 3) / 255
    linear = np.where(colours <= 0.04045, colours / 12.92, ((colours + 0.055) / 1.055) ** 2.4)
    xyz = linear @ np.array(_TO_XYZ).T / np.array(_WHITE)
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    lab = np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)
    numbers = np.stack([lab[:, 0] * 652.8, (lab[:, 1] + 128) * 256, (lab[:, 2] + 128) * 256], axis=1)
    numbers = np.clip(np.round(numbers), 0, 65535).astype(">u2")
    straight = struct.pack(">HH", 0, 65535)
    identity = [0x10000 if i % 4 == 0 else 0 for i in range(9)]
    lut = (b"mft2" + bytes(4) + bytes([4, 3, STEPS, 0]) + struct.pack(">9i", *identity)
           + struct.pack(">HH", 2, 2) + straight * 4 + numbers.tobytes() + straight * 3)
    name = b"CMYK (ZPDF)"
    desc = (b"desc" + bytes(4) + struct.pack(">I", len(name) + 1) + name + b"\0" + bytes(8)
            + bytes(3) + bytes(67))
    white = b"XYZ " + bytes(4) + struct.pack(">3i", *(round(v * 65536) for v in _WHITE))
    tags = [(b"desc", desc), (b"cprt", b"text" + bytes(4) + b"No copyright, use freely\0"),
            (b"wtpt", white), (b"A2B0", lut)]
    offset, rows, body = 128 + 4 + 12 * len(tags), b"", b""
    for tag, data in tags:
        rows += tag + struct.pack(">II", offset + len(body), len(data))
        body += data + bytes(-len(data) % 4)
    header = (struct.pack(">I", offset + len(body)) + bytes(4) + bytes([2, 0x40, 0, 0]) + b"scnrCMYKLab "
              + struct.pack(">6H", 2026, 1, 1, 0, 0, 0) + b"acsp" + bytes(28)
              + struct.pack(">3i", *(round(v * 65536) for v in _WHITE)) + bytes(48))
    return header + struct.pack(">I", len(tags)) + rows + body


@functools.lru_cache(maxsize=1)
def _transform():
    from PIL import ImageCms

    return ImageCms.buildTransform(ImageCms.ImageCmsProfile(io.BytesIO(profile())),
                                   ImageCms.createProfile("sRGB"), "CMYK", "RGB")


def to_rgb(image):
    """A CMYK picture (Pillow) in RGB, in the colours the viewer shows."""
    return _transform().apply(image)


def rgb(c, m, y, k):
    """One CMYK colour (0-1 each) as (red, green, blue), 0-1 each."""
    return _rgb(tuple(round(255 * min(1.0, max(0.0, float(v)))) for v in (c, m, y, k)))


@functools.lru_cache(maxsize=4096)
def _rgb(inks):
    from PIL import Image

    return tuple(v / 255 for v in to_rgb(Image.new("CMYK", (1, 1), inks)).getpixel((0, 0)))
