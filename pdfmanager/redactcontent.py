# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""True redaction: take out what lies under the redaction boxes, keep the
rest of the page as it was.

A black box drawn over text hides nothing: the words are still in the
page's content and can be copied out. Turning the page into a picture
(redact.py's other method) is safe but makes the whole page unsearchable.
Like Acrobat, this module edits the page's own content instead:

- text: the letters under a box are dropped from the strings that draw
  them, and the letters after them are moved back where they were with TJ
  offsets, so everything else stays selectable and searchable;
- pictures: the covered pixels are painted black in a copy of the picture
  (a picture that is covered completely is dropped);
- drawings: shapes that lie completely under a box are dropped; plain
  rectangles (a tinted row, the page's background) and level or upright
  lines are cut where a box begins (redactshapes.py);
- form XObjects (reusable bits of page) get the same treatment, in a copy.

Shared objects are never changed in place: anything edited is a new
object, so other pages that use the original keep it. Pages using
something this can't safely edit (Type3 fonts, vertical text, unusual
font encodings, damaged content, JPEG 2000 pictures) raise
:class:`Unsupported`; :func:`remove` then leaves them to the picture
method. After editing, :func:`remove` checks every page with pdfium: no
letter may remain under a box, the searched words must be gone and the
remaining letters must not have moved. Edited pictures are decoded again
to check the covered pixels really are black.

A page with any other shape that goes under a box is left to the picture
method too. Not removed (covered by the black box only): shadings and
pattern cells are left as they are, and a font keeps the shapes of all its letters (not which were used
where).
"""

import contextlib
import functools
import io
import math
import re
import zlib

import pikepdf
from pikepdf import Name

from pdfmanager import core, progress, redactshapes, resourcelists

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
MAX_DEPTH = 12  # forms inside forms
EPS = 1e-3


class Unsupported(Exception):
    """The page uses something that can't be edited safely; the message
    says what, in words for the user ("it uses a Type3 font")."""


# -- geometry --------------------------------------------------------------------------------

def _mul(m, n):
    """m then n (PDF row-vector convention: [x y 1] x m x n)."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + b * c2, a * b2 + b * d2, c * a2 + d * c2, c * b2 + d * d2,
            e * a2 + f * c2 + e2, e * b2 + f * d2 + f2)


def _apply(m, x, y):
    return x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]


def _invert(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return None
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def _bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


_CORNERS = ((0, 0), (1, 0), (1, 1), (0, 1))


def _common(box, other):
    """What two boxes have in common (upside down when that's nothing)."""
    return max(box[0], other[0]), max(box[1], other[1]), min(box[2], other[2]), min(box[3], other[3])


def _overlaps(box, area):
    return box[0] < area[2] and box[2] > area[0] and box[1] < area[3] and box[3] > area[1]


def _inside(box, area, slack=0.01):
    return (box[0] >= area[0] - slack and box[1] >= area[1] - slack
            and box[2] <= area[2] + slack and box[3] <= area[3] + slack)


def _clip(poly, axis, limit, keep_above):
    """Sutherland-Hodgman: the part of ``poly`` with coordinate ``axis`` >=
    (or <=) ``limit``."""
    def ins(p):
        return p[axis] >= limit if keep_above else p[axis] <= limit

    result = []
    for i, cur in enumerate(poly):
        prev = poly[i - 1]
        if ins(cur):
            if not ins(prev):
                result.append(_cross(prev, cur, axis, limit))
            result.append(cur)
        elif ins(prev):
            result.append(_cross(prev, cur, axis, limit))
    return result


def _cross(p, q, axis, limit):
    t = (limit - p[axis]) / (q[axis] - p[axis])
    return (p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]))


def _clip_rect(poly, rect):
    x0, y0, x1, y1 = rect
    for axis, limit, above in ((0, x0, True), (0, x1, False), (1, y0, True), (1, y1, False)):
        poly = _clip(poly, axis, limit, above)
        if not poly:
            break
    return poly


def _area(poly):
    return abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(poly, poly[1:] + poly[:1]))) / 2


HIT_SHARE = 0.3  # how much of a letter must be under a box for it to go (its middle always does)


def _hits(quad, areas):
    """Whether a letter is to go: its middle or a good part of it is under
    a box. ``quad`` is the letter's box in page space (advance width by
    ascent and descent), with the sides pulled in a little: letters seldom
    reach the edges of their box, and the padding around found words
    should not take the full stop after them."""
    box, whole = _bbox(quad), None
    for area in areas.spanning(box[1], box[3]) if isinstance(areas, _Areas) else areas:
        if not (box[0] <= area[2] and box[2] >= area[0] and box[1] <= area[3] and box[3] >= area[1]):
            continue
        if whole is None:  # (most letters are nowhere near a box)
            whole = _area(quad)
            cx = sum(p[0] for p in quad) / 4
            cy = sum(p[1] for p in quad) / 4
        if area[0] <= cx <= area[2] and area[1] <= cy <= area[3]:
            return True
        if whole > 1e-9 and _area(_clip_rect(list(quad), area)) >= HIT_SHARE * whole:
            return True
    return False


# -- fonts ------------------------------------------------------------------------------------

_STD14_ALIASES = {
    "Arial": "Helvetica", "Arial,Bold": "Helvetica-Bold", "Arial,Italic": "Helvetica-Oblique",
    "Arial,BoldItalic": "Helvetica-BoldOblique", "Arial-BoldMT": "Helvetica-Bold",
    "ArialMT": "Helvetica", "Arial-ItalicMT": "Helvetica-Oblique",
    "Arial-BoldItalicMT": "Helvetica-BoldOblique",
    "TimesNewRoman": "Times-Roman", "TimesNewRoman,Bold": "Times-Bold",
    "TimesNewRoman,Italic": "Times-Italic", "TimesNewRoman,BoldItalic": "Times-BoldItalic",
    "TimesNewRomanPSMT": "Times-Roman", "TimesNewRomanPS-BoldMT": "Times-Bold",
    "TimesNewRomanPS-ItalicMT": "Times-Italic", "TimesNewRomanPS-BoldItalicMT": "Times-BoldItalic",
    "CourierNew": "Courier", "CourierNew,Bold": "Courier-Bold", "CourierNew,Italic": "Courier-Oblique",
    "CourierNew,BoldItalic": "Courier-BoldOblique", "CourierNewPSMT": "Courier",
}


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


@functools.lru_cache(maxsize=16)
def _standard_table(name):
    """How a standard encoding of Chinese, Japanese and Korean fonts splits
    text: {byte: character number, or the same for the next byte}."""
    from pdfminer.cmapdb import CMapDB

    try:
        return CMapDB.get_cmap(name).code2cid
    except Exception:  # (one that isn't standard)
        raise Unsupported("a font uses an encoding that can't be edited") from None


class _Font:
    """What redaction needs to know about a font: how its strings split
    into character codes, each code's width (in 1/1000 em) and how far
    letters reach above and below the baseline (in em)."""

    def __init__(self, font):
        subtype = str(font.get("/Subtype", ""))
        if subtype == "/Type3":
            raise Unsupported("it uses a Type3 font")
        descriptor = font.get("/FontDescriptor")
        self.two_byte = subtype == "/Type0"
        self.widths, self.ranges, self.missing = {}, [], 0.0
        base = str(font.get("/BaseFont", ""))[1:]
        base = base.split("+", 1)[1] if re.match(r"^[A-Z]{6}\+", base) else base
        if self.two_byte:
            encoding = font.get("/Encoding")
            name = str(encoding.get("/CMapName", "")) if isinstance(encoding, pikepdf.Stream) \
                else str(encoding)
            if name.endswith("-V") or name == "/V":
                raise Unsupported("it has vertical text")
            self.table = None if name == "/Identity-H" else _standard_table(name[1:])
            self.unicode = "UCS2" in name or "UTF16" in name
            kids = font.get("/DescendantFonts")
            if not isinstance(kids, pikepdf.Array) or len(kids) != 1:
                raise Unsupported("a font is damaged")
            cid = kids[0]
            descriptor = cid.get("/FontDescriptor")
            self.missing = _num(cid.get("/DW"), 1000.0)
            self._read_w(cid.get("/W"))
        else:
            descriptor_missing = _num(descriptor.get("/MissingWidth")) if descriptor is not None else 0.0
            self.missing = descriptor_missing
            widths = font.get("/Widths")
            if isinstance(widths, pikepdf.Array):
                first = int(_num(font.get("/FirstChar")))
                for i, w in enumerate(widths):
                    self.widths[first + i] = _num(w)
            else:
                self._standard_widths(font, base)
        ascent = descent = 0.0
        if descriptor is not None:
            ascent, descent = _num(descriptor.get("/Ascent")), _num(descriptor.get("/Descent"))
        if not ascent or not descent:
            from reportlab.pdfbase import _fontdata

            std = _fontdata.ascent_descent.get(_STD14_ALIASES.get(base, base))
            if std and std[0]:
                ascent, descent = std
        self.ascent = min(max(ascent / 1000 if ascent else 0.8, 0.5), 1.2)
        self.descent = max(min(-abs(descent) / 1000 if descent else -0.2, 0.0), -0.5)

    def _read_w(self, w):
        if not isinstance(w, pikepdf.Array):
            return
        items = list(w)
        i = 0
        try:
            while i < len(items):
                first = int(items[i])
                nxt = items[i + 1]
                if isinstance(nxt, pikepdf.Array):
                    for k, value in enumerate(nxt):
                        self.widths[first + k] = _num(value)
                    i += 2
                else:
                    self.ranges.append((first, int(nxt), _num(items[i + 2])))
                    i += 3
        except (IndexError, TypeError, ValueError):
            raise Unsupported("a font is damaged") from None

    def _standard_widths(self, font, base):
        from reportlab.pdfbase import _fontdata

        name = _STD14_ALIASES.get(base, base)
        metrics = _fontdata.widthsByFontGlyph.get(name)
        if metrics is None:
            raise Unsupported("a font has no character widths")
        if name in ("Symbol", "ZapfDingbats"):
            names = list(_fontdata.encodings[name + "Encoding"])
        else:
            encoding = font.get("/Encoding")
            base_name = "StandardEncoding"
            differences = None
            if isinstance(encoding, pikepdf.Dictionary):
                base_name = str(encoding.get("/BaseEncoding", "/StandardEncoding"))[1:]
                differences = encoding.get("/Differences")
            elif encoding is not None:
                base_name = str(encoding)[1:]
            if base_name not in ("StandardEncoding", "WinAnsiEncoding", "MacRomanEncoding"):
                raise Unsupported("a font uses an encoding that can't be edited")
            names = list(_fontdata.encodings[base_name])
            if isinstance(differences, pikepdf.Array):
                code = 0
                for item in differences:
                    if isinstance(item, Name):
                        if 0 <= code < 256:
                            names[code] = str(item)[1:]
                        code += 1
                    else:
                        code = int(item)
        for code, glyph in enumerate(names):
            if glyph:
                self.widths[code] = metrics.get(glyph, 0)

    def codes(self, data):
        """[(the bytes of a character, the number its width is filed under)]."""
        if not self.two_byte:
            return [(bytes([b]), b) for b in data]
        if self.table is not None:
            found, at = [], 0
            while at < len(data):
                entry, end = self.table, at
                while isinstance(entry, dict) and end < len(data):
                    entry, end = entry.get(data[end]), end + 1
                if not isinstance(entry, int):
                    if not self.unicode or at + 2 > len(data):
                        raise Unsupported("a font's text is damaged")
                    entry, end = 0, at + 2  # a character the font hasn't got
                found.append((data[at:end], entry))
                at = end
            return found
        if len(data) % 2:
            raise Unsupported("a font's text is damaged")
        return [(data[i:i + 2], data[i] * 256 + data[i + 1]) for i in range(0, len(data), 2)]

    def width(self, code):
        w = self.widths.get(code)
        if w is not None:
            return w
        for first, last, value in self.ranges:
            if first <= code <= last:
                return value
        return self.missing


# -- pictures ---------------------------------------------------------------------------------

_LOSSLESS = {"/FlateDecode", "/LZWDecode", "/RunLengthDecode", "/ASCII85Decode",
             "/ASCIIHexDecode"}


def _filters(image):
    f = image.get("/Filter")
    if f is None:
        return []
    return [str(x) for x in f] if isinstance(f, pikepdf.Array) else [str(f)]


def _colorspace(cs, resources, depth=0):
    """(family, number of components, extra) of a colour space."""
    if depth > 4:
        raise Unsupported("a picture's colours can't be read")
    if isinstance(cs, Name):
        name = str(cs)
        known = {"/DeviceGray": ("gray", 1), "/G": ("gray", 1), "/CalGray": ("gray", 1),
                 "/DeviceRGB": ("rgb", 3), "/RGB": ("rgb", 3), "/DeviceCMYK": ("cmyk", 4),
                 "/CMYK": ("cmyk", 4)}
        if name in known:
            return known[name] + (None,)
        found = _resource(resources, "/ColorSpace", name)
        if found is None:
            raise Unsupported("a picture's colours can't be read")
        return _colorspace(found, resources, depth + 1)
    if isinstance(cs, pikepdf.Array) and len(cs):
        family = str(cs[0])
        if family in ("/CalGray",):
            return "gray", 1, None
        if family in ("/CalRGB",):
            return "rgb", 3, None
        if family == "/Lab":
            return "lab", 3, cs[1] if len(cs) > 1 else None
        if family == "/ICCBased":
            n = int(_num(cs[1].get("/N"), 0))
            return {1: "gray", 3: "rgb", 4: "cmyk"}.get(n, "other"), n, None
        if family in ("/Indexed", "/I"):
            return "indexed", 1, cs
        if family == "/Separation":
            return "tint", 1, None
        if family == "/DeviceN":
            return "tint", len(cs[1]), None
        if len(cs) == 1:
            return _colorspace(cs[0], resources, depth + 1)
    raise Unsupported("a picture's colours can't be read")


def _darkest(indexed, resources):
    """Index of the darkest colour in an /Indexed palette."""
    try:
        family, n, _ = _colorspace(indexed[1], resources)
        hival = int(indexed[2])
        lookup = indexed[3]
        table = lookup.read_bytes() if isinstance(lookup, pikepdf.Stream) else bytes(lookup)
    except (Unsupported, IndexError, TypeError, ValueError, pikepdf.PdfError):
        return 0
    best, best_light = 0, 2.0
    for i in range(hival + 1):
        entry = table[i * n:(i + 1) * n]
        if len(entry) < n:
            break
        v = [b / 255 for b in entry]
        if family == "gray":
            light = v[0]
        elif family == "rgb":
            light = 0.3 * v[0] + 0.59 * v[1] + 0.11 * v[2]
        elif family == "cmyk":
            light = 1 - min(1.0, 0.3 * v[0] + 0.59 * v[1] + 0.11 * v[2] + v[3])
        else:
            return 0
        if light < best_light:
            best, best_light = i, light
    return best


def _fill_samples(image, resources, purpose):
    """The sample values (one per component) that paint a pixel black in
    ``image`` (purpose "image"), opaque (an /SMask), painted (a /Mask) or
    not at all (a stencil mask, which draws in the current colour)."""
    bpc = int(_num(image.get("/BitsPerComponent"), 1 if image.get("/ImageMask") else 8))
    maxval = (1 << bpc) - 1
    if image.get("/ImageMask") is True or purpose in ("mask", "stencil"):
        targets, n, default = [1.0 if purpose == "stencil" else 0.0], 1, [0.0, 1.0]
    elif purpose == "smask":
        targets, n, default = [1.0], 1, [0.0, 1.0]
    else:
        family, n, extra = _colorspace(image.get("/ColorSpace"), resources)
        if family in ("gray", "rgb"):
            targets = [0.0] * n
        elif family in ("cmyk", "tint"):
            targets = [1.0] * n
        elif family == "lab":
            targets = [0.0, 0.0, 0.0]
        elif family == "indexed":
            targets = [float(_darkest(extra, resources))]
        else:
            raise Unsupported("a picture's colours can't be edited")
        if family == "indexed":
            default = [0.0, float(maxval)]
        elif family == "lab":
            rng = [(_num(v)) for v in extra.get("/Range", [-100, 100, -100, 100])] \
                if isinstance(extra, pikepdf.Dictionary) else [-100, 100, -100, 100]
            default = [0.0, 100.0] + rng
        else:
            default = [0.0, 1.0] * n
    decode = image.get("/Decode")
    decode = [_num(v) for v in decode] if isinstance(decode, pikepdf.Array) and \
        len(decode) >= 2 * n else default
    samples = []
    for i, target in enumerate(targets):
        lo, hi = decode[2 * i], decode[2 * i + 1]
        s = 0 if hi == lo else round((target - lo) / (hi - lo) * maxval)
        samples.append(min(max(s, 0), maxval))
    return samples, n, bpc


def _spans(matrix, width, height, areas):
    """{row: [(first, end) columns]} of the pixels of a ``width`` x
    ``height`` picture placed with ``matrix`` that any area touches."""
    inverse = _invert(matrix)
    spans = {}
    if inverse is None or width <= 0 or height <= 0:
        return spans
    for x0, y0, x1, y1 in areas:
        quad = []
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            u, v = _apply(inverse, x, y)
            quad.append((u * width, (1 - v) * height))
        quad = _clip_rect(quad, (0, 0, width, height))
        if len(quad) < 3 or _area(quad) < 1e-6:
            continue
        ys = [p[1] for p in quad]
        for row in range(max(0, math.floor(min(ys) + EPS)), min(height, math.ceil(max(ys) - EPS))):
            band = _clip(_clip(quad, 1, row, True), 1, row + 1, False)
            if len(band) < 2:
                continue
            xs = [p[0] for p in band]
            first = max(0, math.floor(min(xs) + EPS))
            end = min(width, math.ceil(max(xs) - EPS))
            if end > first:
                spans.setdefault(row, []).append((first, end))
    for row, found in spans.items():
        found.sort()
        merged = [list(found[0])]
        for first, end in found[1:]:
            if first <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([first, end])
        spans[row] = [tuple(m) for m in merged]
    return spans


def _covers_all(spans, width, height):
    return len(spans) == height and all(s == [(0, width)] for s in spans.values())


def _paint(data, spans, width, samples, bpc):
    """Set the pixels in ``spans`` of raw image ``data`` to ``samples``."""
    n = len(samples)
    pixel_bits = n * bpc
    stride = (width * pixel_bits + 7) // 8
    pixel = 0
    for s in samples:
        pixel = (pixel << bpc) | s
    data = bytearray(data)
    total = stride * 8
    for row, found in spans.items():
        start = row * stride
        value = int.from_bytes(data[start:start + stride], "big")
        for first, end in found:
            count = end - first
            pattern = pixel * (((1 << (count * pixel_bits)) - 1) // ((1 << pixel_bits) - 1))
            shift = total - end * pixel_bits
            mask = ((1 << (count * pixel_bits)) - 1) << shift
            value = (value & ~mask) | (pattern << shift)
        data[start:start + stride] = value.to_bytes(stride, "big")
    return bytes(data)


def _check_painted(data, spans, width, samples, bpc):
    """The pixels in ``spans`` hold ``samples`` (the picture was really edited)."""
    return _paint(data, spans, width, samples, bpc) == bytes(data)


def _predecode(data, filters):
    """Undo the text and zip encodings some files wrap around a JPEG."""
    import base64
    import binascii

    for name in filters:
        if name in ("/ASCII85Decode", "/A85"):
            body = re.sub(rb"\s+", b"", data)
            body = body[2:] if body.startswith(b"<~") else body
            data = base64.a85decode(body.split(b"~>")[0])
        elif name in ("/ASCIIHexDecode", "/AHx"):
            body = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
            data = binascii.unhexlify(body + b"0" * (len(body) % 2))
        elif name in ("/FlateDecode", "/Fl"):
            data = zlib.decompress(data)
        else:
            raise Unsupported("a picture is stored in a way that can't be edited")
    return data


def _dots(image, width, height):
    """The samples of a black-and-white picture (rows of bits), as its fax or
    JBIG2 data holds them; None when they can't be read."""
    plain = {Name.Type: Name.XObject, Name.Subtype: Name.Image, Name.Width: width, Name.Height: height,
             Name.ColorSpace: Name.DeviceGray, Name.BitsPerComponent: 1}
    import pypdfium2 as pdfium

    from pdfmanager import engines

    # pdfium reads both kinds; pikepdf would need another program for JBIG2.
    with pikepdf.new() as pdf:
        copy = pikepdf.Stream(pdf, image.read_raw_bytes(), {str(k): v for k, v in plain.items()})
        copy.Filter = _own(pdf, image.Filter)
        if "/DecodeParms" in image:
            copy.DecodeParms = _own(pdf, image.DecodeParms)
        pdf.add_blank_page(page_size=(72, 72))  # (any size will do; a page can't be as large as some scans)
        pdf.pages[0].Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(P=pdf.make_indirect(copy)))
        pdf.pages[0].Contents = pdf.make_stream(b"72 0 0 72 0 0 cm /P Do")
        data = io.BytesIO()
        pdf.save(data)
    try:
        with engines.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(data.getvalue())
            try:
                picture = next(doc[0].get_objects(max_depth=1)).get_bitmap(render=False).to_pil()
                picture.load()
            finally:
                doc.close()
    except (pdfium.PdfiumError, StopIteration, ValueError, OSError):
        return None
    if picture.size != (width, height):
        return None
    return picture.convert("L").point(lambda v: 255 if v > 127 else 0).convert("1", dither=0).tobytes()


def _own(pdf, value):
    """A copy of ``value``, from another file, for ``pdf``."""
    if isinstance(value, pikepdf.Stream):
        return pdf.make_indirect(pikepdf.Stream(pdf, value.read_bytes()))
    if isinstance(value, pikepdf.Array):
        return pikepdf.Array([_own(pdf, v) for v in value])
    if isinstance(value, pikepdf.Dictionary):
        return pikepdf.Dictionary({k: _own(pdf, v) for k, v in value.items()})
    if isinstance(value, pikepdf.Name):  # (the last pikepdf for Python 3.10 refuses a name read from another file)
        return Name(str(value))
    if isinstance(value, pikepdf.String):
        return pikepdf.String(bytes(value))
    return value


class _Pictures:
    """Paints the covered parts of pictures black, in copies."""

    def __init__(self, pdf):
        self.pdf = pdf

    def edit(self, image, matrix, areas, resources):
        """None (untouched), "drop" (covered completely) or a new picture."""
        width = int(_num(image.get("/Width")))
        height = int(_num(image.get("/Height")))
        spans = _spans(matrix, width, height, areas)
        if not spans:
            return None
        if _covers_all(spans, width, height):
            return "drop"
        stencil = image.get("/ImageMask") is True
        new = self._painted(image, spans, width, height, resources, "stencil" if stencil else "image")
        for key, purpose in (("/SMask", "smask"), ("/Mask", "mask")):
            mask = image.get(key)
            if isinstance(mask, pikepdf.Stream):
                w, h = int(_num(mask.get("/Width"))), int(_num(mask.get("/Height")))
                mask_spans = _spans(matrix, w, h, areas)
                new[Name(key)] = self._painted(mask, mask_spans, w, h, resources, purpose) \
                    if mask_spans else mask
        return new

    def _painted(self, image, spans, width, height, resources, purpose):
        filters = _filters(image)
        if any(f in ("/JPXDecode",) for f in filters):
            raise Unsupported("it has a JPEG 2000 picture")
        if filters and filters[-1] in ("/DCTDecode", "/DCT"):
            return self._painted_jpeg(image, spans, width, height, resources, filters)
        if filters and filters[-1] in ("/CCITTFaxDecode", "/CCF", "/JBIG2Decode"):
            return self._painted_bilevel(image, spans, width, height, resources, purpose)
        if not all(f in _LOSSLESS or f in ("/Fl", "/LZW", "/RL", "/A85", "/AHx") for f in filters):
            raise Unsupported("a picture is stored in a way that can't be edited")
        samples, n, bpc = _fill_samples(image, resources, purpose)
        if bpc not in (1, 2, 4, 8, 16):
            raise Unsupported("a picture is damaged")
        try:
            data = image.read_bytes(decode_level=pikepdf.StreamDecodeLevel.specialized)
        except pikepdf.PdfError:
            raise Unsupported("a picture is damaged") from None
        stride = (width * n * bpc + 7) // 8
        if len(data) < stride * height:
            raise Unsupported("a picture is damaged")
        data = _paint(data[:stride * height], spans, width, samples, bpc)
        new = self._copy(image, zlib.compress(data, 6), Name.FlateDecode)
        if not _check_painted(new.read_bytes(), spans, width, samples, bpc):
            raise Unsupported("a picture couldn't be blacked out")
        return new

    def _painted_jpeg(self, image, spans, width, height, resources, filters):
        from PIL import Image, ImageChops, JpegImagePlugin

        family, n, _ = _colorspace(image.get("/ColorSpace"), resources)
        mode = {("gray", 1): "L", ("tint", 1): "L", ("rgb", 3): "RGB", ("cmyk", 4): "CMYK",
                ("tint", 4): "CMYK"}.get((family, n))
        if mode is None:
            raise Unsupported("a JPEG picture uses colours that can't be edited")
        try:
            picture = Image.open(io.BytesIO(_predecode(image.read_raw_bytes(), filters[:-1])))
            picture.load()
        except (OSError, ValueError, zlib.error, pikepdf.PdfError):
            raise Unsupported("a picture is damaged") from None
        if picture.size != (width, height) or picture.mode != mode:
            raise Unsupported("a JPEG picture uses colours that can't be edited")
        samples = _fill_samples(image, resources, "image")[0]
        if mode == "CMYK":  # (Pillow turns these around when it opens them, and back when it saves them)
            samples = [255 - s for s in samples]
        data = _paint(picture.tobytes(), spans, width, samples, 8)
        painted = Image.frombytes(picture.mode, picture.size, data)
        tables = getattr(picture, "quantization", None)
        if tables and mode == "CMYK":  # one for all inks: the finest of each
            tables = {0: [min(values) for values in zip(*tables.values())]}
        options = {"qtables": tables} if tables else {"quality": 90}
        sampling = JpegImagePlugin.get_sampling(picture)
        if sampling != -1 and n == 3:
            options["subsampling"] = sampling
        buf = io.BytesIO()
        painted.save(buf, "JPEG", **options)
        new = self._copy(image, buf.getvalue(), Name.DCTDecode)
        # JPEG is lossy: allow a little noise from the edges next to the black.
        check = Image.open(io.BytesIO(new.read_raw_bytes()))
        off = ImageChops.difference(check, Image.new(mode, check.size, tuple(samples) if n > 1 else samples[0]))
        dark = off.convert("L").tobytes() if mode != "CMYK" else \
            functools.reduce(ImageChops.lighter, off.split()).tobytes()
        worst = 0
        for row, found in spans.items():
            if 1 <= row < height - 1:
                for first, end in found:
                    if end - first > 4:
                        worst = max(worst, max(dark[row * width + first + 2:row * width + end - 2]))
        if worst > 96:
            raise Unsupported("a picture couldn't be blacked out")
        return new

    def _painted_bilevel(self, image, spans, width, height, resources, purpose):
        """Fax (CCITT) and JBIG2 pictures and masks: their dots, painted and
        kept without that compression."""
        dots = _dots(image, width, height)
        samples, _n, bpc = _fill_samples(image, resources, purpose)
        if dots is None or bpc != 1:
            raise Unsupported("a picture is stored in a way that can't be edited")
        data = _paint(dots, spans, width, samples, 1)
        new = self._copy(image, zlib.compress(data, 6), Name.FlateDecode)
        if not _check_painted(new.read_bytes(), spans, width, samples, 1):
            raise Unsupported("a picture couldn't be blacked out")
        return new

    def _copy(self, image, data, filter_name):
        new = pikepdf.Stream(self.pdf, b"")
        new.write(data, filter=filter_name)
        for key, value in image.items():
            if key not in ("/Length", "/Filter", "/DecodeParms", "/DP", "/F", "/Metadata",
                           "/Alternates", "/OPI", "/SMask", "/Mask"):
                new[Name(key)] = value
        mask = image.get("/Mask")
        if isinstance(mask, pikepdf.Array):
            new.Mask = mask
        new.Type = Name.XObject
        new.Subtype = Name.Image
        return self.pdf.make_indirect(new)


# -- content streams -------------------------------------------------------------------------

class _Use:
    """A tiling pattern that is painted with."""
    __slots__ = ("pattern", "at", "places")

    def __init__(self, pattern):
        self.pattern = pattern
        self.at = []      # where in the content it is chosen
        self.places = []  # [(box on the page, whether all of that box is painted)]


class _State:
    __slots__ = ("ctm", "font", "size", "tc", "tw", "tz", "tl", "ts", "lw", "dash", "fill", "stroke", "clip")

    def __init__(self, ctm):
        self.ctm = ctm
        self.font = None
        self.size = 0.0
        self.tc = self.tw = self.tl = self.ts = 0.0
        self.tz = 100.0
        self.lw = 1.0
        self.dash = ()  # the lengths of a dashed line's dashes and gaps
        self.fill = self.stroke = None  # the _Use of a tiling pattern that is the colour
        self.clip = None  # (the box nothing shows outside of, whether all of it shows)

    def copy(self):
        new = _State(self.ctm)
        for key in self.__slots__:
            setattr(new, key, getattr(self, key))
        return new


def _resource(resources, category, name):
    if not isinstance(resources, pikepdf.Dictionary):
        return None
    group = resources.get(category)
    if not isinstance(group, pikepdf.Dictionary):
        return None
    return group.get(name)


def _op(operands, operator):
    return pikepdf.ContentStreamInstruction(operands, pikepdf.Operator(operator))


def _n(value, digits=4):
    """A number for a content stream: short, but exact enough."""
    value = round(value, digits)
    return int(value) if value == int(value) else value


_PATH_OPS = {"m", "l", "c", "v", "y", "h", "re"}
_PAINT_OPS = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"}
_STROKES = {"S", "s", "B", "B*", "b", "b*"}
_FILL_OF = {"B": "f", "B*": "f*", "b": "f", "b*": "f*"}
_STROKE_OF = {"B": "S", "B*": "S", "b": "s", "b*": "s"}
_TEXT_OPS = {"Tj", "TJ", "'", '"'}
_FILL_COLOURS = {"g", "rg", "k", "cs", "sc", "scn"}
_STROKE_COLOURS = {"G", "RG", "K", "CS", "SC", "SCN"}
MAX_CELLS = 10_000  # places of a pattern's tile that are looked at one by one
_ALT_KEYS = ("/ActualText", "/Alt", "/E")


class Scrubber:
    """Removes what lies under ``areas`` (page space boxes) from one page."""

    def __init__(self, pdf, areas):
        self.pdf = pdf
        self.alt_text_dropped = False  # pdfium then reads other letters there: see _verify
        self.areas = [tuple(map(float, a)) for a in areas]
        self.filed = _Areas(self.areas)  # (the same, found quickly by height on the page)
        self.fonts = {}
        self.pictures = _Pictures(pdf)
        self.active = []  # forms being edited, against loops
        self.masks = {}   # soft masks that were looked at: see _masked
        self.shown = None  # the part of the page that is seen
        self.gone = set()  # the numbers of the objects that were replaced or dropped
        self.changed = False

    # -- the page --
    def page(self, page):
        """Edit ``page`` (a pikepdf.Page) in place and draw the black boxes."""
        resources = self._page_resources(page)
        try:
            instructions = pikepdf.parse_content_stream(page)
        except pikepdf.PdfError:
            raise Unsupported("its content is damaged") from None
        self.shown = self._seen(page)
        out, resources, depth = self._run(instructions, resources, IDENTITY)
        body = pikepdf.unparse_content_stream(out)
        data = b"q\n" + body + b"\n" + b"Q\n" * (depth + 1) + self._boxes()
        stream = pikepdf.Stream(self.pdf, b"")
        stream.write(zlib.compress(data, 6), filter=Name.FlateDecode)
        page.obj.Contents = self.pdf.make_indirect(stream)
        page.obj.Resources = resources if resources is not None else pikepdf.Dictionary()
        # A thumbnail, an editing program's private copy (/PieceInfo) and
        # page metadata could all still show what was under the boxes.
        for key in ("/Thumb", "/PieceInfo", "/Metadata"):
            if key in page.obj:
                del page.obj[key]

    def _boxes(self):
        """What is drawn over the page at the end: the black boxes."""
        boxes = b"".join(b"%s %s %s %s re\n" % tuple(
            str(_n(v)).encode() for v in (a[0], a[1], a[2] - a[0], a[3] - a[1]))
            for a in self.areas)
        return b"q 0 g 0 G\n" + boxes + b"f\nQ\n"

    # (These say what goes and what stays: trimcontent.py turns them around.)
    def _goes(self, quad):
        """Whether the letter in ``quad`` goes."""
        return _hits(quad, self.filed)

    def _no_letter_goes(self, low, high):
        """Whether it's certain that no letter between these heights goes."""
        return not self.filed.overlaps_y(low, high)

    def _untouched(self, box):
        """Whether nothing in ``box`` goes."""
        return not any(_overlaps(box, area) for area in self.areas)

    def _picture(self, image, matrix, resources):
        """None (it stays as it is), "drop" or the picture to draw instead."""
        return self.pictures.edit(image, matrix, self.areas, resources)

    @staticmethod
    def _page_resources(page):
        node = page.obj
        for _ in range(64):
            if node is None:
                break
            if "/Resources" in node:
                return node.Resources
            node = node.get("/Parent")
        return pikepdf.Dictionary()

    # -- one content stream --
    def _run(self, instructions, resources, ctm, state=None):
        """(new instructions, resources to use with them, unclosed q's)."""
        out = []
        state = state.copy() if state is not None else _State(ctm)
        state.ctm = ctm
        stack = []
        tm = tlm = IDENTITY
        path = []        # [(instruction, [points in page space], starts subpath)]
        clip = None      # a W or W* waiting for the paint operator
        marked = []      # [index in out or None, touched]
        added = {}       # (kind of resource, new name) -> object
        patterns = {}    # name -> _Use
        for ins in instructions:
            if isinstance(ins, pikepdf.ContentStreamInlineImage):
                self._inline(ins, state, resources, out, added, marked)
                continue
            op = str(ins.operator)
            ops = ins.operands
            if op in _PATH_OPS:
                path.append((ins, self._path_points(op, ops, state.ctm), op in ("m", "re")))
                continue
            if op in ("W", "W*"):
                clip = ins
                continue
            if op in _PAINT_OPS:
                if path and (state.fill or state.stroke) and op != "n":
                    self._painted(state, [p for item in path for p in item[1]], op)
                self._paint_path(path, clip, ins, op, state, out, marked)
                if clip is not None and path:
                    self._clipped(state, path)
                path, clip = [], None
                continue
            if path:  # an operator inside a path: keep the path as it was
                out.extend(p[0] for p in path)
                if clip is not None:
                    out.append(clip)
                path, clip = [], None
            if op == "q":
                stack.append(state.copy())
            elif op == "Q":
                if stack:
                    state = stack.pop()
            elif op == "cm" and len(ops) == 6:
                state.ctm = _mul(tuple(_num(v) for v in ops), state.ctm)
            elif op == "w" and ops:
                state.lw = _num(ops[0], 1.0)
            elif op == "d" and ops and isinstance(ops[0], pikepdf.Array):
                state.dash = tuple(_num(v) for v in ops[0])
            elif op == "gs" and ops:
                gstate = _resource(resources, "/ExtGState", ops[0])
                self._extgstate(gstate, state)
                masked = self._masked(gstate, state, resources)
                if masked is not None:
                    out.append(_op([self._add("/ExtGState", masked, resources, added)], "gs"))
                    self._touch(marked)
                    continue
            elif op in _FILL_COLOURS or op in _STROKE_COLOURS:
                use = None
                if ops and isinstance(ops[-1], Name) and op in ("scn", "SCN"):
                    pattern = _resource(resources, "/Pattern", ops[-1])
                    if isinstance(pattern, pikepdf.Stream):
                        use = patterns.setdefault(str(ops[-1]), _Use(pattern))
                        use.at.append(len(out))
                if op in _FILL_COLOURS:
                    state.fill = use
                else:
                    state.stroke = use
            elif op == "BT":
                tm = tlm = IDENTITY
            elif op == "Tf" and len(ops) == 2:
                state.font = _resource(resources, "/Font", ops[0])
                if state.font is None:
                    state.font = ops[0]  # unknown: fails only if text is shown with it
                state.size = _num(ops[1])
            elif op == "Tc" and ops:
                state.tc = _num(ops[0])
            elif op == "Tw" and ops:
                state.tw = _num(ops[0])
            elif op == "Tr" and ops and _num(ops[0]) >= 4:
                state.clip = state.clip[0] if state.clip else (-1e9, -1e9, 1e9, 1e9), False  # (from here on only within the letters)
            elif op == "Tz" and ops:
                state.tz = _num(ops[0], 100.0)
            elif op == "TL" and ops:
                state.tl = _num(ops[0])
            elif op == "Ts" and ops:
                state.ts = _num(ops[0])
            elif op in ("Td", "TD") and len(ops) == 2:
                tx, ty = _num(ops[0]), _num(ops[1])
                if op == "TD":
                    state.tl = -ty
                tm = tlm = _mul((1, 0, 0, 1, tx, ty), tlm)
            elif op == "Tm" and len(ops) == 6:
                tm = tlm = tuple(_num(v) for v in ops)
            elif op == "T*":
                tm = tlm = _mul((1, 0, 0, 1, 0, -state.tl), tlm)
            elif op in _TEXT_OPS:
                if op in ("'", '"'):
                    if op == '"' and len(ops) == 3:
                        state.tw, state.tc = _num(ops[0]), _num(ops[1])
                    tm = tlm = _mul((1, 0, 0, 1, 0, -state.tl), tlm)
                before = tm
                tm = self._text(ins, op, ops, state, tm, out, marked)
                if state.fill or state.stroke:
                    font, first, last = self._font(state.font), _mul(before, state.ctm), _mul(tm, state.ctm)
                    self._painted(state, [_apply(m, 0, state.ts + high * state.size)
                                          for m in (first, last) for high in (font.descent, font.ascent)], "text")
                continue
            elif op in ("BDC", "BMC"):
                out.append(ins)
                marked.append([len(out) - 1 if op == "BDC" else None, False])
                continue
            elif op == "EMC":
                if marked:
                    index, touched = marked.pop()
                    if touched and index is not None:
                        out[index] = self._without_alt_text(out[index], resources)
            elif op == "Do" and ops:
                if self._do(ops[0], state, resources, out, added, marked):
                    continue
            out.append(ins)
        if path:
            out.extend(p[0] for p in path)
        for index, touched in marked:
            if touched and index is not None:
                out[index] = self._without_alt_text(out[index], resources)
        for use in patterns.values():
            new = self._tiles(use, resources, ctm)
            if new is None:
                continue
            self.changed = True
            self.gone.add(use.pattern.objgen)
            fresh = self._add("/Pattern", new, resources, added) if new != "drop" else None
            for at in use.at:
                out[at] = None if fresh is None else _op([*list(out[at].operands)[:-1], fresh], str(out[at].operator))
        if patterns:
            out = [ins for ins in out if ins is not None]
        if added:  # (what isn't drawn any more leaves the list at the end: see resourcelists.py)
            resources = self._with(added, resources)
        return out, resources, len(stack)

    def _touch(self, marked):
        self.changed = True
        for entry in marked:
            entry[1] = True

    def _without_alt_text(self, ins, resources):
        """A BDC whose words were partly removed: drop the replacement
        text it carries (/ActualText and the like repeat those words)."""
        tag, props = (list(ins.operands) + [None, None])[:2]
        if isinstance(props, Name):
            found = _resource(resources, "/Properties", props)
            if not isinstance(found, pikepdf.Dictionary) or not any(k in found for k in _ALT_KEYS):
                return ins
            props = found
        if not isinstance(props, pikepdf.Dictionary) or not any(k in props for k in _ALT_KEYS):
            return ins
        clean = pikepdf.Dictionary({k: v for k, v in props.items() if k not in _ALT_KEYS})
        self.alt_text_dropped = True
        return _op([tag, clean], "BDC")

    def _extgstate(self, gstate, state):
        if not isinstance(gstate, pikepdf.Dictionary):
            return
        if "/LW" in gstate:
            state.lw = _num(gstate.LW, state.lw)
        dash = gstate.get("/D")
        if isinstance(dash, pikepdf.Array) and len(dash) and isinstance(dash[0], pikepdf.Array):
            state.dash = tuple(_num(v) for v in dash[0])
        font = gstate.get("/Font")
        if isinstance(font, pikepdf.Array) and len(font) == 2:
            state.font, state.size = font[0], _num(font[1])

    @staticmethod
    def _with(added, resources):
        new = pikepdf.Dictionary({k: v for k, v in resources.items()}) \
            if isinstance(resources, pikepdf.Dictionary) else pikepdf.Dictionary()
        for kind in {kind for kind, _ in added}:
            old = new.get(kind)
            listed = pikepdf.Dictionary({k: v for k, v in old.items()}) \
                if isinstance(old, pikepdf.Dictionary) else pikepdf.Dictionary()
            for (of, name), obj in added.items():
                if of == kind:
                    listed[name] = obj
            new[kind] = listed
        return new

    @staticmethod
    def _add(kind, obj, resources, added):
        """Give ``obj`` a name of its own; returns that."""
        existing = resources.get(kind) if isinstance(resources, pikepdf.Dictionary) else None
        i = len(added) + 1
        while (kind, f"/ZRed{i}") in added or (isinstance(existing, pikepdf.Dictionary) and f"/ZRed{i}" in existing):
            i += 1
        added[(kind, f"/ZRed{i}")] = obj
        return Name(f"/ZRed{i}")

    # -- patterns and soft masks --
    @staticmethod
    def _seen(page):
        """The part of the page that is seen, or None when that doesn't matter."""
        with contextlib.suppress(pikepdf.PdfError, AttributeError, KeyError, TypeError, ValueError):
            x0, y0, x1, y1 = (_num(v) for v in page.cropbox)
            return _bbox([(x0, y0), (x1, y1)])
        return None

    def _cannot(self, why):
        """Something stays that has a part that ought to go."""
        raise Unsupported(why)

    def _all_goes(self, box):
        """Whether nothing in ``box`` stays."""
        return any(_inside(box, area) for area in self.areas)

    @staticmethod
    def _clipped(state, path):
        """Nothing shows outside of ``path`` from now on."""
        points = [p for item in path for p in item[1]]
        if points:
            box, whole = _bbox(points), redactshapes.rectangle(points) is not None
            if state.clip is not None:
                box, whole = _common(box, state.clip[0]), whole and state.clip[1]
            state.clip = box, whole

    def _painted(self, state, points, op="f"):
        """Take down where a pattern shows that is the colour now."""
        if not points:
            return
        box, whole = _bbox(points), redactshapes.rectangle(points) is not None
        if self.shown is not None:
            box = _common(box, self.shown)
        if state.clip is not None:
            box, whole = _common(box, state.clip[0]), whole and state.clip[1]
        if box[0] > box[2] or box[1] > box[3]:
            return
        if state.fill is not None and op not in ("S", "s"):
            state.fill.places.append((box, whole))
        if state.stroke is not None and (op in _STROKES or op == "text"):
            grow = state.lw / 2 * max(abs(v) for v in state.ctm[:4]) * 1.5
            state.stroke.places.append(((box[0] - grow, box[1] - grow, box[2] + grow, box[3] + grow), False))

    def _tiles(self, use, resources, base):
        """What becomes of a tiling pattern: None (it stays as it is), "drop"
        or the pattern to paint with instead. A tile that shows once is a
        drawing like others. Of one that shows several times nothing is hidden
        when it can be seen whole somewhere."""
        away = all(self._untouched(box) for box, _ in use.places)
        if use.places and all(self._all_goes(box) for box, _ in use.places):
            return "drop"
        pattern = use.pattern
        matrix, bbox = pattern.get("/Matrix"), pattern.get("/BBox")
        matrix = tuple(_num(v) for v in matrix) if isinstance(matrix, pikepdf.Array) and len(matrix) == 6 else IDENTITY
        placed = _mul(matrix, base)
        inverse = _invert(placed)
        if inverse is None or not isinstance(bbox, pikepdf.Array) or len(bbox) != 4:
            if away:
                return None
            raise Unsupported("a pattern is damaged")
        x0, y0, x1, y1 = _bbox([(_num(bbox[0]), _num(bbox[1])), (_num(bbox[2]), _num(bbox[3]))])
        wide, high = abs(_num(pattern.get("/XStep"))) or x1 - x0, abs(_num(pattern.get("/YStep"))) or y1 - y0
        if wide <= 0 or high <= 0:
            if away:
                return None
            raise Unsupported("a pattern is damaged")
        cells, whole_somewhere = set(), False
        for box, whole in use.places:
            u0, v0, u1, v1 = _bbox([_apply(inverse, x, y) for x, y in
                                    ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]))])
            across = range(math.floor((u0 - x1) / wide + 1e-4) + 1, math.ceil((u1 - x0) / wide - 1e-4))
            along = range(math.floor((v0 - y1) / high + 1e-4) + 1, math.ceil((v1 - y0) / high - 1e-4))
            for n, (i, j) in enumerate((i, j) for i in across for j in along):
                if n >= MAX_CELLS or whole_somewhere:
                    break
                cells.add((i, j))
                if whole:
                    tile = _bbox([_apply(placed, x + i * wide, y + j * high) for x, y in
                                  ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
                    whole_somewhere = _inside(tile, box) and self._untouched(tile)
        if whole_somewhere or not cells:
            return None
        if len(cells) == 1:
            i, j = cells.pop()
            ctm = _mul((1, 0, 0, 1, i * wide, j * high), placed)
            return self._if_it_tells(pattern, resources, lambda: self._edited(pattern, ctm, _State(ctm), resources))
        if not away and self._tells(pattern, resources):
            self._cannot(self.PATTERN)
        return None

    PATTERN = "a pattern with a picture or words lies across a redacted area"

    def _if_it_tells(self, drawing, resources, edit):
        """What ``edit`` makes of a drawing; when it can't, that only matters if there's more in it than lines."""
        try:
            return edit()
        except Unsupported as exc:
            if self._tells(drawing, resources):
                self._cannot(str(exc))
            return None

    def _tells(self, drawing, resources, depth=0):
        """Whether there is a picture in a form or pattern, or words, and not only lines and areas."""
        own = drawing.get("/Resources")
        resources = own if isinstance(own, pikepdf.Dictionary) else resources
        for ins in pikepdf.parse_content_stream(drawing):
            if isinstance(ins, pikepdf.ContentStreamInlineImage) or str(ins.operator) in _TEXT_OPS:
                return True
            if str(ins.operator) == "Do" and ins.operands:
                form = _resource(resources, "/XObject", ins.operands[0])
                if isinstance(form, pikepdf.Stream) and (
                        form.get("/Subtype") != Name.Form or depth >= MAX_DEPTH or self._tells(form, resources, depth + 1)):
                    return True
        return False

    def _masked(self, gstate, state, resources):
        """A copy of a graphics state whose soft mask has nothing left of what goes, or None."""
        mask = gstate.get("/SMask") if isinstance(gstate, pikepdf.Dictionary) else None
        group = mask.get("/G") if isinstance(mask, pikepdf.Dictionary) else None
        if not isinstance(group, pikepdf.Stream):
            return None
        key = (gstate.objgen if gstate.is_indirect else gstate.unparse(), tuple(round(v, 3) for v in state.ctm))
        if key not in self.masks:
            new = self._if_it_tells(group, resources, lambda: self._form(group, _State(state.ctm), resources))
            if new is not None:
                self.gone.add(group.objgen)
                if new == "drop":  # (a mask of nothing, which isn't the same as no mask)
                    new = self._with_content(group, b"", pikepdf.Dictionary())
                kept = pikepdf.Dictionary({k: v for k, v in mask.items()})
                kept.G = new
                new = pikepdf.Dictionary({k: v for k, v in gstate.items()})
                new.SMask = kept
                new = self.pdf.make_indirect(new)
            self.masks[key] = new
        return self.masks[key]

    # -- drawings --
    @staticmethod
    def _path_points(op, ops, ctm):
        values = [_num(v) for v in ops]
        if op == "re" and len(values) == 4:
            x, y, w, h = values
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        else:
            pts = list(zip(values[0::2], values[1::2]))
        return [_apply(ctm, x, y) for x, y in pts]

    def _paint_path(self, path, clip, paint, op, state, out, marked):
        """Emit a path without what of it lies under a redaction box, so that
        no part of its shape can be found there (R-002): parts of it inside a
        box go, plain rectangles and level or upright lines are cut where a
        box begins. Raises Unsupported for any other shape a box covers a
        part of."""
        def as_it_was():
            out.extend(p[0] for p in path)
            if clip is not None:
                out.append(clip)
            out.append(paint)

        if op == "n" or not path:
            as_it_was()
            return
        grow = 0.0
        if op in _STROKES:
            a, b, c, d = state.ctm[:4]
            grow = state.lw / 2 * max(math.hypot(a, b), math.hypot(c, d))
        subpaths = []
        for item in path:
            if item[2] or not subpaths:
                subpaths.append([])
            subpaths[-1].append(item)
        boxes = [redactshapes.box_of(points) if points else None
                 for points in ([p for item in sub for p in item[1]] for sub in subpaths)]
        boxes = [box and (box[0] - grow, box[1] - grow, box[2] + grow, box[3] + grow) for box in boxes]
        if not any(box and any(_overlaps(box, area) for area in self.areas) for box in boxes):
            as_it_was()
            return
        inside = [bool(box) and any(_inside(box, area) for area in self.areas) for box in boxes]
        partly = [bool(box) and not within and any(_overlaps(box, area) for area in self.areas)
                  for box, within in zip(boxes, inside)]
        if any(partly) and clip is not None:
            raise Unsupported("a drawing crosses a redacted area")  # (what clips stays whole)
        if any(partly) and op in _FILL_OF:  # filled and drawn around: one after the other
            before = len(out)
            self._paint_path(path, None, _op([], _FILL_OF[op]), _FILL_OF[op], state, out, marked)
            self._paint_path(path, None, _op([], _STROKE_OF[op]), _STROKE_OF[op], state, out, marked)
            if out[before:] == [*(p[0] for p in path), out[-1]]:
                del out[before:]
                as_it_was()
            return
        keep, dropped, last_whole = [], any(inside), False
        for sub, within, part in zip(subpaths, inside, partly):
            rest = [] if within else self._outside(sub, op, state, grow, sub is subpaths[-1]) if part else None
            last_whole = rest is None
            dropped = dropped or not last_whole
            keep.append([item[0] for item in sub] if last_whole else rest)
        if not dropped:
            as_it_was()
            return
        self._touch(marked)
        if any(keep):
            if op == "s":  # closes the last part, which may be another one now
                if last_whole:
                    keep[-1].append(_op([], "h"))
                paint = _op([], "S")
            out.extend(ins for sub in keep for ins in sub)
            out.append(paint)
        if clip is not None:  # the clip still uses the whole path
            out.extend(p[0] for p in path)
            out.append(clip)
            out.append(_op([], "n"))

    def _outside(self, sub, op, state, grow, last):
        """The instructions that draw what of a part of a path shows outside
        the boxes; None when no box covers any of it (a frame around one)."""
        inverse = _invert(state.ctm)
        if inverse is None:
            raise Unsupported("a drawing crosses a redacted area")
        scale = max(abs(v) for v in state.ctm[:4])
        digits = min(max(4, 4 + math.ceil(math.log10(scale))), 6) if scale > 0 else 4

        def step(operator, *points):
            return _op([_n(v, digits) for p in points for v in _apply(inverse, *p)], operator)

        try:
            if op not in _STROKES:
                points = [p for item in sub for p in item[1]]
                if any(str(item[0].operator) in ("c", "v", "y") for item in sub) \
                        or redactshapes.rectangle(points) is None:
                    raise redactshapes.CannotCut
                done = []
                for outline in redactshapes.rectangle_outside(points, self.areas):
                    done += [step("m", outline[0]), *(step("l", p) for p in outline[1:]), _op([], "h")]
                return done
            pieces, start, here, closed = [], None, None, op == "s" and last
            for ins, points, _begins in sub:
                name = str(ins.operator)
                if name == "re":
                    start = here = points[0]
                    pieces += [("l", p, [q]) for p, q in zip(points, points[1:] + points[:1])]
                    closed = True
                elif name == "m":
                    start = here = points[0]
                elif name == "h":
                    closed = True
                elif here is None:
                    raise redactshapes.CannotCut  # (a path that begins without a point)
                else:
                    pieces.append((name, here, points))
                    here = points[-1]
            if closed and here != start:
                pieces.append(("l", here, [start]))
            chains = redactshapes.stroke_outside(pieces, closed, self.areas, grow)
        except redactshapes.CannotCut:
            raise Unsupported("a drawing crosses a redacted area") from None
        if chains is None:
            return None
        return [ins for begin, steps in chains
                for ins in (step("m", begin), *(step(how, *to) for how, to in steps))]

    # -- text --
    def _font(self, font):
        if not isinstance(font, pikepdf.Dictionary):
            raise Unsupported("a font is missing")
        key = font.objgen if font.objgen != (0, 0) else None
        if key is not None and key in self.fonts:
            return self.fonts[key]
        info = _Font(font)
        if key is not None:
            self.fonts[key] = info
        return info

    def _text(self, ins, op, ops, state, tm, out, marked):
        """Show text, leaving out letters under a box. Returns the new text matrix."""
        if op == "TJ":
            items = list(ops[0]) if ops and isinstance(ops[0], pikepdf.Array) else []
        else:
            items = [ops[-1]] if ops else []
        font = self._font(state.font)
        size, th = state.size, state.tz / 100
        if size == 0 or th == 0:
            raise Unsupported("it has text of size zero")
        trm_base = _mul(tm, state.ctm)
        x = 0.0
        # Fast path: for unrotated horizontal text, every glyph in this operator
        # shares the same vertical span [y_lo, y_hi]. If no redaction box overlaps
        # that vertical span, skip per-glyph matrix/quad/_hits checks completely.
        if trm_base[1] == 0 and trm_base[2] == 0:
            y_a = trm_base[5] + (state.ts + font.descent * size) * trm_base[3]
            y_b = trm_base[5] + (state.ts + font.ascent * size) * trm_base[3]
            y_lo, y_hi = (y_a, y_b) if y_a <= y_b else (y_b, y_a)
            if self._no_letter_goes(y_lo, y_hi):
                for item in items:
                    if isinstance(item, pikepdf.String):
                        for raw, code in font.codes(bytes(item)):
                            w0 = font.width(code) / 1000
                            space = state.tw if raw == b" " else 0.0
                            x += (w0 * size + state.tc + space) * th
                    else:
                        x -= _num(item) / 1000 * size * th
                out.append(ins)
                return _mul((1, 0, 0, 1, x, 0), tm)
        result, buf, pending = [], b"", 0.0
        dropped = False
        for item in items:
            if isinstance(item, pikepdf.String):
                for raw, code in font.codes(bytes(item)):
                    w0 = font.width(code) / 1000
                    space = state.tw if raw == b" " else 0.0
                    advance = (w0 * size + state.tc + space) * th
                    glyph = (size * th, 0, 0, size, x, state.ts)
                    m = _mul(glyph, trm_base)
                    gw = w0 if abs(w0) > 0.05 else 0.05
                    inset = 0.1 * gw
                    quad = [_apply(m, gx, gy) for gx, gy in
                            ((inset, font.descent), (gw - inset, font.descent),
                             (gw - inset, font.ascent), (inset, font.ascent))]
                    if self._goes(quad):
                        dropped = True
                        if buf:
                            result.append(buf)
                            buf = b""
                        pending -= advance * 1000 / (size * th)
                    else:
                        if pending:
                            if buf:
                                result.append(buf)
                                buf = b""
                            result.append(pending)
                            pending = 0.0
                        buf += raw
                    x += advance
            else:
                n = _num(item)
                x -= n / 1000 * size * th
                if buf:
                    result.append(buf)
                    buf = b""
                pending += n
        if buf:
            result.append(buf)
        if pending:
            result.append(pending)
        if dropped:
            self._touch(marked)
            array = pikepdf.Array([pikepdf.String(r) if isinstance(r, bytes) else _n(r)
                                   for r in result])
            if op == '"' and len(ops) == 3:
                out.extend([_op([ops[0]], "Tw"), _op([ops[1]], "Tc")])
            if op in ("'", '"'):
                out.append(_op([], "T*"))
            out.append(_op([array], "TJ"))
        else:
            out.append(ins)
        return _mul((1, 0, 0, 1, x, 0), tm)

    # -- pictures and forms --
    def _do(self, name, state, resources, out, added, marked):
        """Handle ``/name Do``; True when it was replaced or dropped."""
        xobject = _resource(resources, "/XObject", name)
        if not isinstance(xobject, pikepdf.Stream):
            return False
        subtype = xobject.get("/Subtype")
        if subtype == Name.Image:
            if state.fill and xobject.get("/ImageMask") is True:
                self._painted(state, [_apply(state.ctm, x, y) for x, y in _CORNERS])
            new = self._picture(xobject, state.ctm, resources)
        elif subtype == Name.Form:
            new = self._form(xobject, state, resources)
        else:
            return False
        if new is None:
            return False
        self.gone.add(xobject.objgen)
        self._touch(marked)
        if new != "drop":
            out.append(_op([self._add("/XObject", new, resources, added)], "Do"))
        return True

    def _inline(self, ins, state, resources, out, added, marked):
        try:
            image = ins.iimage
            if hasattr(image, "read_raw_bytes"):
                raw = image.read_raw_bytes()
            else:  # pikepdf before 9.x
                raw = bytes(image._data._inline_image_raw_bytes())
            info = image.obj
            stream = pikepdf.Stream(self.pdf, b"")
            stream.write(raw, filter=info.get("/Filter"), decode_parms=info.get("/DecodeParms"))
            for key, value in info.items():
                if key not in ("/Filter", "/DecodeParms", "/Length"):
                    stream[Name(key)] = value
        except (pikepdf.PdfError, AttributeError, ValueError, TypeError):
            raise Unsupported("a picture is damaged") from None
        if state.fill and stream.get("/ImageMask", stream.get("/IM")) is True:
            self._painted(state, [_apply(state.ctm, x, y) for x, y in _CORNERS])
        new = self._picture(stream, state.ctm, resources)
        if new is None:
            out.append(ins)
            return
        self._touch(marked)
        if new != "drop":
            out.append(_op([self._add("/XObject", new, resources, added)], "Do"))

    def _form(self, form, state, resources):
        """A copy of a form XObject without what's under the boxes, or None."""
        matrix = form.get("/Matrix")
        matrix = tuple(_num(v) for v in matrix) if isinstance(matrix, pikepdf.Array) and \
            len(matrix) == 6 else IDENTITY
        ctm = _mul(matrix, state.ctm)
        bbox = form.get("/BBox")
        if isinstance(bbox, pikepdf.Array) and len(bbox) == 4:
            x0, y0, x1, y1 = (_num(v) for v in bbox)
            box = _bbox([_apply(ctm, x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))])
            if self._untouched(box):
                self._painted(state, [(box[0], box[1]), (box[2], box[3])], "text")  # (perhaps)
                return None
            state = state.copy()
            state.clip = (box, False) if state.clip is None else (_common(box, state.clip[0]), False)
        return self._edited(form, ctm, state, resources)

    def _edited(self, form, ctm, state, resources):
        """A copy of a form or a pattern without what goes, or None when that is all of it."""
        if len(self.active) >= MAX_DEPTH or form.objgen in self.active:
            raise Unsupported("its drawings refer to themselves")
        own = form.get("/Resources")
        form_resources = own if isinstance(own, pikepdf.Dictionary) else resources
        try:
            instructions = pikepdf.parse_content_stream(form)
        except pikepdf.PdfError:
            raise Unsupported("its content is damaged") from None
        before = self.changed
        self.changed = changed = False
        self.active.append(form.objgen)
        try:
            out, new_resources, _ = self._run(instructions, form_resources, ctm, state)
            changed = self.changed
        finally:
            self.active.pop()
            self.changed = before or changed
        if not changed:
            return None
        return self._with_content(form, pikepdf.unparse_content_stream(out), new_resources)

    def _with_content(self, form, content, resources):
        """A copy of a form or a pattern with other content."""
        new = pikepdf.Stream(self.pdf, b"")
        new.write(zlib.compress(content, 6), filter=Name.FlateDecode)
        for key, value in form.items():
            if key not in ("/Length", "/Filter", "/DecodeParms", "/Metadata", "/PieceInfo",
                           "/LastModified", "/Resources"):
                new[Name(key)] = value
        if isinstance(resources, pikepdf.Dictionary):
            new.Resources = resources
        return self.pdf.make_indirect(new)


def only_drawn(path, password, areas):
    """The file (a buffer) without what the pages of ``areas`` have on their
    lists and don't draw: see resourcelists.py. None when there's nothing like that."""
    with core.open_pikepdf(path, password) as pdf:
        if not resourcelists.only_drawn(pdf, resourcelists.on_lists_of(pdf, areas)):
            return None
        buf = io.BytesIO()
        pdf.save(buf)
    return buf


# -- the document --------------------------------------------------------------------------------

def remove(path, password, areas, regexes=()):
    """Remove what lies under ``areas`` ({0-based page: [(x0, y0, x1, y1)]}
    in PDF points) and draw the black boxes. Returns (PDF bytes, {page:
    reason} for pages this couldn't do, {page: text that was removed})."""
    pdf = core.open_pikepdf(path, password)
    failed, loose, gone = {}, set(), set()
    with pdf:
        theirs = resourcelists.on_lists_of(pdf, areas)
        for n, (number, boxes) in enumerate(sorted(areas.items())):
            progress.report(n, len(areas), "removing what's under the boxes")
            scrubber = Scrubber(pdf, boxes)
            try:
                scrubber.page(pdf.pages[number])
            except Unsupported as exc:
                failed[number] = str(exc)
            except (pikepdf.PdfError, ValueError, TypeError, KeyError, IndexError,
                    AttributeError, OverflowError, RecursionError, ZeroDivisionError):
                failed[number] = "its content couldn't be read"
            if scrubber.alt_text_dropped:
                loose.add(number)
            gone |= scrubber.gone
        resourcelists.only_drawn(pdf, theirs, gone)
        buf = io.BytesIO()
        pdf.save(buf)
    data = buf.getvalue()
    removed = {}
    checks = {n: b for n, b in areas.items() if n not in failed}
    for number, (reason, text) in _verify(path, password, data, checks, regexes, loose).items():
        if reason:
            failed[number] = reason
        removed[number] = text
    return data, failed, removed


_BROKEN = re.compile(r"[-\u2010\x02\ufffe\xad][ \t]*\r?\n[ \t]*|[\x02\ufffe]")  # a word that goes on on the next line
_UNSEEN = re.compile("[\x00\x01\x03-\x08\x0b\x0c\x0e-\x1f\xad\u200b-\u200d\u2060\ufeff]")


def shown(text):
    """``text`` without what doesn't show in it, or around it."""
    return _UNSEEN.sub(" ", text).strip()


def page_texts(textpage):
    """What a page says, in each way it can be read, to look for words in:
    [(text, the character index in pdfium of each of its letters)]. More than
    one when a word is broken over two lines ("Alexan-der" is also Alexander,
    and "4929-" and "1234" are one number), or when there are characters in it
    that don't show (which may stand for spaces, or for nothing)."""
    text = core.text_by_char(textpage)
    readings = [(_UNSEEN.sub(" ", text), range(len(text)))]
    if _BROKEN.search(text) or _UNSEEN.search(text):
        for hyphen in ("-", ""):
            said, index, at = [], [], 0
            for m in _BROKEN.finditer(text):
                said.append(text[at:m.start()] + hyphen)
                index += range(at, m.start() + len(hyphen))
                at = m.end()
            said.append(text[at:])
            index += range(at, len(text))
            letters = [(ch, i) for ch, i in zip("".join(said), index) if not _UNSEEN.match(ch)]
            readings.append(("".join(ch for ch, _ in letters), [i for _, i in letters]))
    return readings


_FLAT = 0.01  # a letter's box is flat when one side is less than this share of the other


def _flat(box):
    wide, high = box[2] - box[0], box[3] - box[1]
    return wide <= _FLAT * high or high <= _FLAT * wide


def letter_box(textpage, index):
    """(x0, y0, x1, y1) of a letter on a pdfium text page. For one without
    a shape (its font isn't in the file, and this computer has none with
    that letter) pdfium says a sliver a thousandth of its size high: then
    the room it takes up in the line, so that a box around it covers it."""
    from ctypes import byref, c_double

    import pypdfium2.raw as raw

    box = textpage.get_charbox(index)
    if not _flat(box):
        return box
    room = textpage.get_charbox(index, loose=True)
    if not _flat(room):
        return room
    # A font that doesn't say how high its letters are either: from its size.
    x, y, m = c_double(), c_double(), raw.FS_MATRIX()
    if not (raw.FPDFText_GetCharOrigin(textpage, index, byref(x), byref(y)) and raw.FPDFText_GetMatrix(textpage, index, byref(m))):
        return room
    size = raw.FPDFText_GetFontSize(textpage, index)
    ends = [(x.value + share * size * m.c, y.value + share * size * m.d) for share in (-0.2, 0.8)]
    return (min(room[0], *(px for px, _ in ends)), min(room[1], *(py for _, py in ends)),
            max(room[2], *(px for px, _ in ends)), max(room[3], *(py for _, py in ends)))


def _chars(textpage):
    """[(character, (x0, y0, x1, y1))] of a pdfium text page, with None
    boxes for spaces and line breaks. (See ``letter_box``.)"""
    from ctypes import byref, c_double

    import pypdfium2.raw as pdfium_c

    tp_raw = textpage.raw
    get_unicode = pdfium_c.FPDFText_GetUnicode
    is_gen = pdfium_c.FPDFText_IsGenerated
    get_box = pdfium_c.FPDFText_GetCharBox
    x0, x1, y0, y1 = c_double(), c_double(), c_double(), c_double()
    into = byref(x0), byref(x1), byref(y0), byref(y1)
    chars = []
    append = chars.append
    for i in range(textpage.count_chars()):
        code = get_unicode(tp_raw, i)
        if code <= 32:
            append((" ", None))
            continue
        ch = chr(code)
        if ch.isspace() or is_gen(tp_raw, i) == 1:
            append((" ", None))
        else:
            get_box(tp_raw, i, *into)
            box = (x0.value, y0.value, x1.value, y1.value)
            append((ch, letter_box(textpage, i) if _flat(box) else box))
    return chars


_BAND = 16.0  # points: the height of the bands boxes are filed in for looking up


class _Areas:
    """Boxes filed by horizontal bands of the page, so finding the ones
    around a point looks at a few, not at every box: a page of small print
    can have thousands of letters to black out and a hundred thousand to
    check."""

    MANY = 1000  # bands: a box (or a letter) taller than this is looked at every time

    def __init__(self, boxes):
        self.all, self.bands, self.tall = list(boxes), {}, []
        if self.all:
            self.min_x = min(a[0] for a in self.all)
            self.min_y = min(a[1] for a in self.all)
            self.max_x = max(a[2] for a in self.all)
            self.max_y = max(a[3] for a in self.all)
        else:
            self.min_x = self.min_y = 1e18
            self.max_x = self.max_y = -1e18
        for a in self.all:
            first, last = self._band(a[1]), self._band(a[3])
            if last - first > self.MANY:
                self.tall.append(a)
                continue
            for band in range(first, last + 1):
                self.bands.setdefault(band, []).append(a)

    @staticmethod
    def _band(y):
        if y < -1e9:
            return int(-1e9 // _BAND)
        if y > 1e9:
            return int(1e9 // _BAND)
        return int(y // _BAND)

    def overlaps_y(self, y0, y1):
        """Fast check whether any redaction box overlaps vertical range [y0, y1]."""
        if y1 < self.min_y or y0 > self.max_y:
            return False
        if self.tall:
            return True
        first, last = self._band(y0), self._band(y1)
        if last - first > self.MANY:
            return True
        bands = self.bands
        for band in range(first, last + 1):
            if band in bands:
                return True
        return False

    def near(self, y):
        yield from self.bands.get(self._band(y), ())
        yield from self.tall

    def spanning(self, y0, y1):
        """The boxes in the bands from ``y0`` up to ``y1`` (some more than once)."""
        if y1 < self.min_y or y0 > self.max_y:
            return
        first, last = self._band(y0), self._band(y1)
        if last - first > self.MANY:
            yield from self.all
            return
        for band in range(first, last + 1):
            yield from self.bands.get(band, ())
        yield from self.tall


def _center_in(box, areas, shrink=0.5):
    cx, cy = (box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5
    if isinstance(areas, _Areas):
        if cy <= areas.min_y + shrink or cy >= areas.max_y - shrink or cx <= areas.min_x + shrink or cx >= areas.max_x - shrink:
            return False
        for a in areas.bands.get(areas._band(cy), ()):
            if a[0] + shrink < cx < a[2] - shrink and a[1] + shrink < cy < a[3] - shrink:
                return True
        for a in areas.tall:
            if a[0] + shrink < cx < a[2] - shrink and a[1] + shrink < cy < a[3] - shrink:
                return True
        return False
    for a in areas:
        if a[0] + shrink < cx < a[2] - shrink and a[1] + shrink < cy < a[3] - shrink:
            return True
    return False


def left_under(textpage, areas, share=0.5):
    """The letters of a page (a pdfium text page) that are still under each
    of ``areas``: [(area, text)] for those with any. A letter counts whose
    middle, or half of what is seen of it (``share``), is under one: the
    neighbour of a removed word that only touches its box is no finding."""
    filed, found = _Areas(areas), {}
    for index, (ch, box) in enumerate(_chars(textpage)):
        if box is None:
            continue
        size = (box[2] - box[0]) * (box[3] - box[1])
        for a in filed.spanning(box[1], box[3]):
            wide, high = min(a[2], box[2]) - max(a[0], box[0]), min(a[3], box[3]) - max(a[1], box[1])
            if wide <= 0 or high <= 0:
                continue
            if _center_in(box, [a]) or (size > 0 and wide * high >= share * size):
                found.setdefault(a, {})[index] = ch
    return [(a, "".join(text)) for a, text in ((a, [found[a][k] for k in sorted(found[a])]) for a in areas if a in found)]


def _verify(path, password, data, areas, regexes, loose=()):
    """Check the edited pages with pdfium, which reads text much like other
    programs do: {page: (why it failed or None, the text that was under
    the boxes)}. Pages in ``loose`` lost replacement text (/ActualText),
    which changes where pdfium puts letters, so they skip the check that
    nothing moved."""
    import pypdfium2 as pdfium

    results = {}
    if not areas:
        return results
    with core.PDFIUM_LOCK:
        old_doc = pdfium.PdfDocument(str(path), password=password)
        new_doc = pdfium.PdfDocument(data)
        try:
            for number, boxes in sorted(areas.items()):
                old_page = old_doc[number]
                new_page = new_doc[number]
                old_text = new_text = None
                try:
                    old_text = old_page.get_textpage()
                    new_text = new_page.get_textpage()
                    old, new = _chars(old_text), _chars(new_text)
                    texts = [text for text, _ in page_texts(new_text)]
                finally:
                    if old_text is not None:
                        old_text.close()
                    if new_text is not None:
                        new_text.close()
                    old_page.close()
                    new_page.close()
                boxes = _Areas(boxes)
                gone = [box is not None and _center_in(box, boxes, 0) for _, box in old]
                removed = "".join(ch if hit else " " for (ch, _), hit in zip(old, gone))
                old = [c for c, hit in zip(old, gone) if c[1] is not None and not hit]
                new = [c for c in new if c[1] is not None]
                reason = None
                if any(_center_in(box, boxes) for _, box in new):
                    reason = "some text under a box couldn't be removed"
                elif any(r.search(text) for r in regexes for text in texts):
                    reason = "the words you searched for could still be found"
                elif number not in loose and not _same_places(old, new, sum(gone)):
                    reason = "the rest of the text would have moved"
                results[number] = (reason, " ".join(removed.split()))
        finally:
            old_doc.close()
            new_doc.close()
    return results


def _same_places(old, new, removed=0):
    """Every letter left on the page is one that was there, in the same
    place. pdfium rounds character widths to whole units, so letters after
    removed ones may seem to move by up to a unit per removed letter
    (other programs place them exactly)."""
    where = {}  # (letter, band of its bottom edge) -> boxes; a letter may only move 0.75 up or down
    for ch, box in old:
        key = (ch, int(box[1] // 2))
        bucket = where.get(key)
        if bucket is None:
            where[key] = [box]
        else:
            bucket.append(box)
    get_bucket = where.get
    for ch, box in new:
        bx0, by0, bx1, by1 = box
        h = by1 - by0
        size = min((h if h > 1.0 else 1.0) / 0.6, 100.0)
        slack_x = 0.75 + removed * size / 1000
        band = int(by0 // 2)
        found = False
        for b in (band, band - 1, band + 1):
            bucket = get_bucket((ch, b))
            if bucket is None:
                continue
            for o in bucket:
                if (abs(bx0 - o[0]) <= slack_x and abs(bx1 - o[2]) <= slack_x
                        and abs(by0 - o[1]) <= 0.75 and abs(by1 - o[3]) <= 0.75):
                    found = True
                    break
            if found:
                break
        if not found:
            return False
    return True
