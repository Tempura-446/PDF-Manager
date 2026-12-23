# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Small drawings with written dimensions, for the tests of measuring."""

import io
import math

import pikepdf


class Sheet:
    """One page: lines and text in points; ``dim`` writes a dimension over a line."""

    def __init__(self, size=(1000, 700)):
        self.size, self.ops, self.texts = size, [], []

    def line(self, *p):
        self.ops.append(f"{p[0]:.4f} {p[1]:.4f} m " + " ".join(f"{p[i]:.4f} {p[i + 1]:.4f} l" for i in range(2, len(p), 2)) + " S")

    def text(self, x, y, text, size=8, up=False):
        raw = text.encode("cp1252").hex()
        self.texts.append((x, y, text, size, up))
        self.ops.append(f"BT /F {size} Tf {'0 1 -1 0' if up else '1 0 0 1'} {x:.3f} {y:.3f} Tm <{raw}> Tj ET")

    def dim(self, x, y, length, text, up=False, size=6):
        """A dimension line from (x, y), with extension lines, ticks and its text above the middle."""
        def at(s, o):
            return (x - o, y + s) if up else (x + s, y + o)
        self.line(*at(0, 0), *at(length, 0))
        for s in (0, length):
            self.line(*at(s, -12), *at(s, 3))
            self.line(*at(s - 2, -2), *at(s + 2, 2))
        wide = sum(0.556 if c.isdigit() else 0.3 for c in text) * size
        self.text(*at(length / 2 - wide / 2, 2), text, size, up)

    def room(self, x, y, w, h, wall=4):
        self.line(x, y, x + w, y, x + w, y + h, x, y + h, x, y)
        self.line(x - wall, y - wall, x + w + wall, y - wall, x + w + wall, y + h + wall, x - wall, y + h + wall, x - wall, y - wall)

    def save(self, path, scale=1.0):
        """``scale``: as if the sheet was printed at that size."""
        pdf = pikepdf.new()
        page = pdf.add_blank_page(page_size=self.size)
        page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F=pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding)))
        page.Contents = pdf.make_stream("\n".join([f"0.4 w {scale} 0 0 {scale} 0 0 cm", *self.ops]).encode())
        pdf.save(path)
        return path

    def scan(self, path, dpi=200, tilt=0.5, stretch=(1.0, 1.0), words=True, rotate=0):
        """The sheet as a scan: a grey picture of it, turned by ``tilt``
        degrees, longer by ``stretch`` across and up, blurred, noisy and
        compressed; ``words``: with recognised text over it. Returns where a
        point of the sheet is on the scanned page."""
        import numpy as np
        import pypdfium2 as pdfium
        from PIL import Image, ImageFilter

        plain = io.BytesIO()
        self.save(plain)
        fine = 2 * dpi / 72
        ink = pdfium.PdfDocument(plain.getvalue())[0].render(scale=fine, grayscale=True).to_pil().convert("L")
        (w, h), (sx, sy) = self.size, stretch
        size = round(w * sx * dpi / 72), round(h * sy * dpi / 72)
        across, up = size[0] * 72 / dpi, size[1] * 72 / dpi
        c, s = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))

        def to(x, y):
            dx, dy = x - w / 2, y - h / 2
            return (w / 2 + c * dx - s * dy) * sx, (h / 2 + s * dx + c * dy) * sy

        def back(px, py):  # a pixel of the scan, in the fine picture
            x, y = px * 72 / dpi / sx - w / 2, (up - py * 72 / dpi) / sy - h / 2
            return (w / 2 + c * x + s * y) * fine, (h - (h / 2 - s * x + c * y)) * fine

        (a0, b0), (a1, b1), (a2, b2) = back(0, 0), back(1, 0), back(0, 1)
        grey = ink.filter(ImageFilter.GaussianBlur(1.1)).transform(size, Image.Transform.AFFINE, (a1 - a0, a2 - a0, a0, b1 - b0, b2 - b0, b0),
                                                                   Image.Resampling.BICUBIC, fillcolor=255)
        grey = np.asarray(grey, float) * 0.88 + 20 + np.random.default_rng(1).normal(0, 6, grey.size[::-1])
        jpeg = io.BytesIO()
        Image.fromarray(np.clip(grey, 0, 255).astype(np.uint8)).save(jpeg, "JPEG", quality=70)
        pdf = pikepdf.new()
        page = pdf.add_blank_page(page_size=(across, up))
        picture = pdf.make_stream(jpeg.getvalue(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=size[0], Height=size[1],
                                  ColorSpace=pikepdf.Name.DeviceGray, BitsPerComponent=8, Filter=pikepdf.Name.DCTDecode)
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(P=picture), Font=pikepdf.Dictionary(F=pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding)))
        ops = [f"q {across} 0 0 {up} 0 0 cm /P Do Q"]
        for x, y, text, size, turned in self.texts if words else []:
            x, y = to(x, y)
            ops.append(f"BT 3 Tr /F {size} Tf {'0 1 -1 0' if turned else '1 0 0 1'} {x:.3f} {y:.3f} Tm <{text.encode('cp1252').hex()}> Tj ET")
        page.Contents = pdf.make_stream("\n".join(ops).encode())
        if rotate:
            page.Rotate = rotate
        pdf.save(path)
        return to


def feet(inches):
    whole, part = int(inches // 12), inches % 12
    bit = part - int(part)
    return f"{whole}'-{int(part)}" + (f" {int(bit * 2)}/2" if bit else "") + '"'


def house(ratio=48, written='1/4" = 1\'-0"', wrong=()):
    """A plan of three rooms in feet and inches; ``wrong``: which dimensions say something else than what's drawn."""
    s = Sheet()
    pt = 72 / ratio
    x = 100.0
    for k, (w, d) in enumerate(((150, 144), (126, 102.5), (180, 163))):
        s.room(x, 300, w * pt, d * pt)
        s.dim(x, 280, w * pt, feet(w + (17 if 2 * k in wrong else 0)))
        s.dim(x - 20, 300, d * pt, feet(d + (31 if 2 * k + 1 in wrong else 0)), up=True)
        x += w * pt + 60
    if written:
        s.text(100, 80, f"FLOOR PLAN   SCALE: {written}", 9)
    return s


def details(titles=True):
    """A plan at 1:100 with two details at 1:20, dimensions in millimetres."""
    s = Sheet((1190, 842))
    mm = 72 / 25.4
    s.line(20, 20, 1170, 20, 1170, 822, 20, 822, 20, 20)
    for x, w, d in ((80, 4200, 3600), (260, 3650, 2900), (440, 5100, 4150)):
        s.room(x, 480, w * mm / 100, d * mm / 100)
        s.dim(x, 460, w * mm / 100, str(w))
        s.dim(x - 20, 480, d * mm / 100, str(d), up=True)
    for x, sizes in ((120, (450, 300, 175)), (560, (600, 240, 125))):
        y = 120
        for w in sizes:
            s.room(x, y, w * mm / 20, 40, wall=3)
            s.dim(x, y - 16, w * mm / 20, str(w))
            s.dim(x - 20, y, 40, str(round(40 / mm * 20)), up=True)
            y += 72
    if titles:
        s.text(80, 420, "GROUND FLOOR   Scale 1:100", 10)
        s.text(120, 60, "SILL DETAIL   1:20", 10)
        s.text(560, 60, "HEAD DETAIL   1:20", 10)
    s.text(900, 40, "Scale 1:100" if not titles else "Scale as shown", 10)
    return s
