# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The fonts of a PDF/A file (pdfafix.py): every font text is shown with is
in the file, and says the same about its letters inside and out.

- A font that isn't in the file is embedded from the computer's own: the
  font itself or one made to the same letter widths. When there is neither,
  the nearest one is fitted: each letter is drawn as wide as the file says it
  is, so every line keeps its place and its length (viewers do the same with
  a font they don't have). What was used is told in the notes.
- A font that is in the file but contradicts itself is put right where that
  doesn't change the page: widths, code tables, the "no such letter" sign.
"""
import dataclasses
import functools
import io
import logging
import struct

from pdfmanager import fonts, looks

# Installed fonts with the same letter widths as well-known others.
SAME_WIDTHS = {
    "helvetica": ("Arial", "Liberation Sans", "Arimo", "Nimbus Sans"),
    "arial": ("Arial", "Liberation Sans", "Arimo"),
    "times": ("Times New Roman", "Liberation Serif", "Tinos", "Nimbus Roman"),
    "timesnewroman": ("Times New Roman", "Liberation Serif", "Tinos"),
    "courier": ("Courier New", "Liberation Mono", "Cousine", "Nimbus Mono PS"),
    "couriernew": ("Courier New", "Liberation Mono", "Cousine"),
    "calibri": ("Calibri", "Carlito"),
    "cambria": ("Cambria", "Caladea"),
    "georgia": ("Georgia", "Gelasio"),
    "arialnarrow": ("Arial Narrow", "Liberation Sans Narrow"),
}
# Where the nearest font is looked for, by kind of type.
NEAR = {
    "sans": ("Arial", "Liberation Sans", "Arimo", "Verdana", "Tahoma", "Segoe UI", "Calibri", "Carlito",
             "DejaVu Sans", "Helvetica", "FreeSans", "Noto Sans", "Roboto"),
    "serif": ("Times New Roman", "Liberation Serif", "Tinos", "Georgia", "Cambria", "Caladea",
              "Palatino Linotype", "Book Antiqua", "DejaVu Serif", "FreeSerif", "Noto Serif"),
    "mono": ("Courier New", "Liberation Mono", "Cousine", "Consolas", "DejaVu Sans Mono", "FreeMono", "Noto Mono"),
}
SYMBOLS = ("Segoe UI Symbol", "Cambria Math", "Arial Unicode MS", "Apple Symbols", "DejaVu Sans", "FreeSerif",
           "FreeSans", "Lucida Sans Unicode", "Noto Sans Symbols", "Noto Sans Symbols2", "Noto Sans Math")
# Chinese, Japanese and Korean, by the character collection the PDF names.
ASIAN = {
    "GB1": ("Chinese", ("SimSun", "NSimSun", "Microsoft YaHei", "SimHei", "Songti SC", "Heiti SC", "Noto Sans SC",
                        "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "AR PL UMing CN", "Droid Sans Fallback",
                        "Arial Unicode MS")),
    "CNS1": ("Chinese (traditional)", ("PMingLiU", "MingLiU", "Microsoft JhengHei", "Songti TC", "Heiti TC",
                                       "Noto Sans TC", "AR PL UMing TW", "WenQuanYi Zen Hei",
                                       "Droid Sans Fallback", "Arial Unicode MS")),
    "Japan1": ("Japanese", ("MS Mincho", "MS PMincho", "Yu Mincho", "MS Gothic", "MS PGothic", "Yu Gothic", "Meiryo",
                            "IPAMincho", "IPAexMincho", "IPAGothic", "IPAexGothic", "TakaoGothic", "Noto Sans JP",
                            "Droid Sans Fallback", "Arial Unicode MS")),
    "Korea1": ("Korean", ("Batang", "Malgun Gothic", "Gulim", "Dotum", "Apple SD Gothic Neo", "AppleGothic",
                          "NanumGothic", "NanumMyeongjo", "UnBatang", "Noto Sans KR", "Droid Sans Fallback",
                          "Arial Unicode MS")),
}
WIDTH_SLACK = 2    # thousandths of the type size a same-width font's letter may differ by
WIDEST = 1.3       # a letter is stretched this far at most (more looks odd; the rest is space)
SLANT = 0.2        # how far an upright letter leans to stand in for an italic one
EMBEDDED = ("/FontFile", "/FontFile2", "/FontFile3")


# --------------------------------------------------------------------------
# What a PDF shows with its fonts
# --------------------------------------------------------------------------

@dataclasses.dataclass
class Shown:
    """A font text is shown with, the character codes shown (numbers), and
    the streams (pages and forms) that show code 0."""
    font: object
    codes: set
    zero: list = dataclasses.field(default_factory=list)
    text: list = dataclasses.field(default_factory=list)  # strings with codes of more than a byte


def _two_bytes(font):
    """Whether a Type 0 font's codes are simply two bytes each."""
    import pikepdf

    encoding = font.get("/Encoding")
    return isinstance(encoding, pikepdf.Name) and str(encoding) in ("/Identity-H", "/Identity-V")


def shown(pdf):
    """{object number: Shown} for the fonts text is shown with, across pages,
    the forms and patterns they draw and the looks of annotations. A font written
    straight into a resource dictionary is made an object of its own, so it
    can be told apart."""
    import pikepdf

    used, seen = {}, set()

    def note(entry, font, piece, stream):
        data = bytes(piece)
        if font.get("/Subtype") != "/Type0":
            entry.codes.update(data)
        elif _two_bytes(font):
            data = data[:len(data) // 2 * 2]
            codes = struct.unpack(f">{len(data) // 2}H", data)
            entry.codes.update(codes)
            if 0 in codes and not any(s is stream for s in entry.zero):
                entry.zero.append(stream)
        else:
            entry.text.append(data)

    def walk(stream, resources, depth=0):
        if depth > 8 or not isinstance(resources, pikepdf.Dictionary):
            return
        font_of = resources.get("/Font")
        font_of = font_of if isinstance(font_of, pikepdf.Dictionary) else None
        current, stack = None, []
        try:
            instructions = pikepdf.parse_content_stream(stream, "Tf Tj ' \" TJ Do q Q scn SCN")
        except Exception:
            return
        for operands, operator in instructions:
            op = str(operator)
            if op == "Tf" and operands:
                key = str(operands[0])
                current = font_of.get(key) if font_of is not None else None
                if isinstance(current, pikepdf.Dictionary) and not current.is_indirect:
                    current = font_of[key] = pdf.make_indirect(current)
                if not isinstance(current, pikepdf.Dictionary):
                    current = None
                else:  # chosen, even if nothing is shown with it here
                    used.setdefault(current.objgen, Shown(current, set()))
            elif op == "q":
                stack.append(current)
            elif op == "Q":
                current = stack.pop() if stack else current
            elif op in ("Do", "scn", "SCN"):
                if not operands or not isinstance(operands[-1], pikepdf.Name):
                    continue
                forms = resources.get("/XObject" if op == "Do" else "/Pattern")
                form = forms.get(str(operands[-1])) if isinstance(forms, pikepdf.Dictionary) else None
                if isinstance(form, pikepdf.Stream) and (form.get("/Subtype") == "/Form" or op != "Do") \
                        and form.objgen not in seen:
                    seen.add(form.objgen)
                    walk(form, form.get("/Resources", resources), depth + 1)
            elif current is not None and operands:
                last = operands[-1]
                entry = used[current.objgen]
                for piece in (last if isinstance(last, pikepdf.Array) else [last]):
                    if isinstance(piece, pikepdf.String):
                        note(entry, current, piece, stream)

    form_fonts = pdf.Root.get("/AcroForm")
    form_fonts = form_fonts.get("/DR") if isinstance(form_fonts, pikepdf.Dictionary) else None
    for page in pdf.pages:
        walk(page, page.get("/Resources"))
        annots = page.get("/Annots")
        for annot in annots if isinstance(annots, pikepdf.Array) else []:
            looks = annot.get("/AP") if isinstance(annot, pikepdf.Dictionary) else None
            for look in (looks.values() if isinstance(looks, pikepdf.Dictionary) else []):
                for stream in ([look] if isinstance(look, pikepdf.Stream) else
                               list(look.values()) if isinstance(look, pikepdf.Dictionary) else []):
                    if isinstance(stream, pikepdf.Stream) and stream.objgen not in seen:
                        seen.add(stream.objgen)
                        walk(stream, stream.get("/Resources", form_fonts))
    return used


def code_chars(font):
    """{character code: Unicode character} of a simple font, from its
    encoding and the changes made to it."""
    from reportlab.pdfbase import _fontdata

    import pikepdf

    encoding = font.get("/Encoding")
    base, changes = encoding, None
    if isinstance(encoding, pikepdf.Dictionary):
        base, changes = encoding.get("/BaseEncoding"), encoding.get("/Differences")
    own = {"symbol": "SymbolEncoding", "zapfdingbats": "ZapfDingbatsEncoding"}.get(fonts.family_key(base_name(font)))
    table = own or {"/WinAnsiEncoding": "WinAnsiEncoding", "/MacRomanEncoding": "MacRomanEncoding"}.get(
        str(base) if base is not None else "", "StandardEncoding")
    names = list(_fontdata.encodings[table])
    code = 0
    for item in (changes if changes is not None else []):
        if isinstance(item, pikepdf.Name):
            if 0 <= code < 256:
                names[code] = str(item).lstrip("/")
            code += 1
        else:
            code = int(item)
    chars = {}
    for code, glyph in enumerate(names):
        char = _named_char(glyph, own == "ZapfDingbatsEncoding") if glyph else None
        if char:
            chars[code] = char
    return chars


# Pieces of tall brackets and the like, which Adobe's own list keeps in a
# private corner of Unicode: where ordinary fonts have them.
_PIECES = {
    "parenlefttp": 0x239B, "parenleftex": 0x239C, "parenleftbt": 0x239D, "parenrighttp": 0x239E,
    "parenrightex": 0x239F, "parenrightbt": 0x23A0, "bracketlefttp": 0x23A1, "bracketleftex": 0x23A2,
    "bracketleftbt": 0x23A3, "bracketrighttp": 0x23A4, "bracketrightex": 0x23A5, "bracketrightbt": 0x23A6,
    "bracelefttp": 0x23A7, "braceleftmid": 0x23A8, "braceleftbt": 0x23A9, "braceex": 0x23AA,
    "bracerighttp": 0x23AB, "bracerightmid": 0x23AC, "bracerightbt": 0x23AD, "integralex": 0x23AE,
    "arrowvertex": 0x23D0, "arrowhorizex": 0x23AF, "registersans": 0xAE, "copyrightsans": 0xA9,
    "trademarksans": 0x2122, "registerserif": 0xAE, "copyrightserif": 0xA9, "trademarkserif": 0x2122,
}


def _named_char(glyph, dingbats=False):
    if glyph in _PIECES:
        return chr(_PIECES[glyph])
    if dingbats:
        from fontTools import agl

        return agl.toUnicode(glyph, isZapfDingbats=True) or None
    return fonts._glyph_char(glyph) or None


def base_name(font):
    return fonts.strip_subset(str(font.get("/BaseFont", "")).lstrip("/"))


def descendant(font):
    """The font that holds a Type 0 font's letters."""
    import pikepdf

    kids = font.get("/DescendantFonts")
    kid = kids[0] if isinstance(kids, pikepdf.Array) and len(kids) else None
    return kid if isinstance(kid, pikepdf.Dictionary) else None


def descriptor_of(font):
    import pikepdf

    holder = descendant(font) if font.get("/Subtype") == "/Type0" else font
    descriptor = holder.get("/FontDescriptor") if holder is not None else None
    return descriptor if isinstance(descriptor, pikepdf.Dictionary) else None


def embedded(font):
    descriptor = descriptor_of(font)
    return descriptor is not None and any(k in descriptor for k in EMBEDDED)


def simple_widths(font):
    """A function giving the width (thousandths) the file's font has for a
    code: from its /Widths (its MissingWidth outside them), or for a
    standard font without them the widths every reader knows. None when
    neither is known."""
    if "/Widths" in font and "/FirstChar" in font:
        first = int(font.FirstChar)
        table = {first + i: float(w) for i, w in enumerate(font.Widths)}
        descriptor = font.get("/FontDescriptor")
        missing = float(descriptor.get("/MissingWidth", 0)) if descriptor is not None else 0.0
        return lambda code: table.get(code, missing)
    from reportlab.pdfbase import pdfmetrics

    name = base_name(font)
    try:
        widths = pdfmetrics.getFont(name).widths
    except Exception:
        return None
    if name in ("Symbol", "ZapfDingbats"):
        return lambda code: float(widths[code])
    # reportlab's table is in WinAnsi order: by character, for any encoding.
    by_char = {bytes([code]).decode("cp1252", "ignore"): w for code, w in enumerate(widths)}
    chars = code_chars(font)
    return lambda code: float(by_char[chars[code]]) if chars.get(code) in by_char else None


def cid_widths(cid_font):
    """The same for a CID font: by CID, from /W and /DW."""
    import pikepdf

    table, listed = {}, list(cid_font.get("/W") or [])
    at = 0
    while at + 1 < len(listed):
        first, then = int(listed[at]), listed[at + 1]
        if isinstance(then, pikepdf.Array):
            table.update({first + i: float(w) for i, w in enumerate(then)})
            at += 2
        elif at + 2 < len(listed):
            width = float(listed[at + 2])
            table.update(dict.fromkeys(range(first, min(int(then), 65535) + 1), width))
            at += 3
        else:
            break
    usual = float(cid_font.get("/DW", 1000))
    return lambda cid: table.get(cid, usual)


# --------------------------------------------------------------------------
# Fonts of this computer
# --------------------------------------------------------------------------

def stand_in(name):
    """(path, number in a collection) of an installed TrueType font to embed
    for the font a PDF calls ``name``: the font itself when it's installed,
    else one made to the same widths. None when there is none."""
    bold, italic = fonts.font_style(name)
    key, family = fonts.font_key(name), fonts.family_key(name)
    index = fonts._font_index()
    for entry in index:
        if key and key in (entry[0], entry[1]):
            return entry[5], entry[6]
    for wanted in (family,) + tuple(SAME_WIDTHS.get(family, ())):
        found = _face(wanted, bold, italic)
        if found:
            return found[:2]
    return None


def _face(family, bold, italic, strict=True):
    """(path, number, whether it is slanted as asked) of an installed face."""
    family = fonts.family_key(family)
    faces = [e for e in fonts._font_index() if fonts.family_key(e[7]) == family]
    faces.sort(key=lambda e: e[8])  # (the normal width before the condensed ones)
    for wanted in ((bold, italic),) if strict else ((bold, italic), (bold, False), (False, italic), (False, False)):
        for entry in faces:
            if (entry[3], entry[4]) == wanted:
                return entry[5], entry[6], entry[4] == italic
    return None


class NoFont(ValueError):
    """Why a font can't be put into the file."""


@functools.lru_cache(maxsize=None)
def _open(path, number):
    """An installed font: (fontTools font, {character: glyph name}, family)."""
    from fontTools.ttLib import TTFont

    face = TTFont(path, fontNumber=number, lazy=True)
    names = face["name"]
    family = names.getDebugName(16) or names.getDebugName(1) or "a font"
    try:
        licence = face["OS/2"].fsType
    except Exception:
        licence = 0
    if licence & 0x0002 or licence & 0x0100:
        raise NoFont(f"the installed {family} doesn't allow being put into documents")
    return face, face.getBestCmap() or {}, family


# --------------------------------------------------------------------------
# A font fitted to the file's widths
# --------------------------------------------------------------------------

def _fitted_glyph(face, name, scale, slant):
    """A letter's outline, in the font's own units, drawn ``scale`` times as wide."""
    from fontTools.misc.transform import Transform
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    glyphs = face.getGlyphSet()
    drawing = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(drawing)
    pen = TTGlyphPen(None)
    drawing.replay(TransformPen(pen, Transform(scale, 0, slant, 1, 0, 0)))
    return pen.glyph()


def fitted_program(face, letters, slant=0.0):
    """A TrueType program with one glyph per letter wanted, numbered from 1:
    ``letters`` is [(glyph name in ``face``, or None for a gap, width in
    thousandths)]. Glyph 0 is the empty "no such letter"."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    units = face["head"].unitsPerEm
    advance = face["hmtx"].metrics
    order, outlines, metrics = [".notdef"], {".notdef": TTGlyphPen(None).glyph()}, {".notdef": (0, 0)}
    for number, (name, width) in enumerate(letters, 1):
        mine, room = f"g{number}", round(width * units / 1000)
        glyph = TTGlyphPen(None).glyph()
        if name is not None:
            own = advance[name][0]
            scale = min(WIDEST, room / own) if own > 0 and room > 0 else 1.0
            if abs(scale - 1) * 1000 <= WIDTH_SLACK:
                scale = 1.0
            glyph = _fitted_glyph(face, name, scale, slant)
        order.append(mine)
        outlines[mine] = glyph
        metrics[mine] = (max(0, room), 0)
    build = FontBuilder(units, isTTF=True)
    build.setupGlyphOrder(order)
    build.setupGlyf(outlines)
    table = build.font["glyf"]
    build.setupHorizontalMetrics({n: (w, getattr(table[n], "xMin", 0) or 0) for n, (w, _) in metrics.items()})
    build.setupHorizontalHeader(ascent=face["hhea"].ascent, descent=face["hhea"].descent)
    build.setupPost(keepGlyphNames=False)
    return build.font


def _saved(font, codes=None):
    """The program's bytes; ``codes``: {character code: glyph number}, its
    one code table (a simple, symbolic font's)."""
    from fontTools.ttLib import newTable
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

    if codes is not None:
        order = font.getGlyphOrder()
        rows = CmapSubtable.newSubtable(6)
        rows.platformID, rows.platEncID, rows.language = 1, 0, 0
        rows.cmap = {code: order[glyph] for code, glyph in codes.items()}
        font["cmap"] = newTable("cmap")
        font["cmap"].tableVersion, font["cmap"].tables = 0, [rows]
    data = io.BytesIO()
    font.save(data)
    return data.getvalue()


def _tag(program):
    """Six letters that mark a font as cut down to what a file uses."""
    return "".join(chr(65 + (sum(program[i::6]) + i) % 26) for i in range(6))


def _new_descriptor(pdf, face, base, program, symbolic=True):
    import pikepdf

    units, head = face["head"].unitsPerEm, face["head"]
    post, os2 = face["post"], face["OS/2"] if "OS/2" in face else None

    def part(value):
        return round(value * 1000 / units)

    return pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.FontDescriptor, FontName=base, Flags=4 if symbolic else 32,
        FontBBox=[part(v) for v in (head.xMin, head.yMin, head.xMax, head.yMax)],
        ItalicAngle=round(post.italicAngle), Ascent=part(face["hhea"].ascent), Descent=part(face["hhea"].descent),
        CapHeight=part(getattr(os2, "sCapHeight", 0) or face["hhea"].ascent * 0.8),
        StemV=round(50 + ((getattr(os2, "usWeightClass", 400) or 400) / 65) ** 2),
        FontFile2=pdf.make_stream(program, Length1=len(program))))


def _put(pdf, made, face, family, letters, slant=0.0, codes=None):
    """Put the letters into the file as a font program: (its name in the
    file, its descriptor). A file put together from many has the same font
    many times: ``made`` keeps what is there already."""
    import pikepdf

    key = (id(face), tuple(letters), slant, tuple(codes.items()) if codes is not None else None)
    if key not in made:
        program = _saved(fitted_program(face, letters, slant), codes)
        base = pikepdf.Name(f"/{_tag(program)}+{_postscript_name(face, family)}")
        made[key] = base, _new_descriptor(pdf, face, base, program), face
    return made[key][:2]


def _postscript_name(face, family):
    name = face["name"].getDebugName(6) or family
    return "".join(ch for ch in name if ch.isalnum() or ch in "-_") or "Font"


def _candidates(name, descriptor, chars):
    """Installed faces to try for the font ``name``, likely ones first:
    [(path, number, slant to add)]."""
    bold, italic = fonts.font_style(name)
    flags = int(descriptor.get("/Flags", 0)) if descriptor is not None else 0
    bold = bold or bool(flags & 0x40000)
    italic = italic or bool(flags & 0x40) or (descriptor is not None
                                              and abs(float(descriptor.get("/ItalicAngle", 0))) > 4)
    family = fonts.family_key(name)
    kind = fonts.kind_of(name)
    if kind == "sans" and descriptor is not None and flags & 1:
        kind = "mono"
    elif kind == "sans" and flags & 2 and "sans" not in name.lower():
        kind = "serif"
    symbols = SYMBOLS if any(ord(c) > 0x370 and not 0x2010 <= ord(c) <= 0x2044 for c in chars) else ()
    found, seen = [], set()
    for wanted in (family, *SAME_WIDTHS.get(family, ()), *NEAR[kind], *symbols):
        face = _face(wanted, bold, italic, strict=False)
        if face and face[:2] not in seen:
            seen.add(face[:2])
            found.append((face[0], face[1], SLANT if italic and not face[2] else 0.0))
    return found


def _nearest(name, descriptor, wanted):
    """The installed face whose letters come nearest to the widths wanted,
    {character: width}, among those that have them all."""
    best, why = None, None
    for place, (path, number, slant) in enumerate(_candidates(name, descriptor, wanted)):
        try:
            face, glyphs, family = _open(path, number)
        except NoFont as exc:
            why = exc
            continue
        except Exception as exc:
            logging.getLogger("zpdf").debug("pdfafonts._nearest %s: %s", path, exc)
            continue
        if any(ord(char) not in glyphs for char in wanted if not char.isspace()):
            continue
        units, advance = face["head"].unitsPerEm, face["hmtx"].metrics
        off = [abs(advance[glyphs[ord(c)]][0] * 1000 / units - w) for c, w in wanted.items()
               if ord(c) in glyphs and not c.isspace()]
        score = (sum(off) / len(off) if off else 0) + place * 3 + (40 if slant else 0)
        if best is None or score < best[0]:
            best = (score, face, glyphs, family, slant)
    if best is None:
        raise why or NoFont("no installed font has all its letters")
    return best[1:]


def _bare(font):
    """Forget everything a font dictionary said about the font it had."""
    for key in ("/Encoding", "/FontDescriptor", "/Widths", "/FirstChar", "/LastChar", "/ToUnicode"):
        if key in font:
            del font[key]


def _fit(pdf, font, codes, made):
    """Embed the nearest installed font for the simple font ``font``, each
    letter fitted to the width the file gives it. Returns the family used."""
    import pikepdf

    chars, original = code_chars(font), simple_widths(font)
    if original is None:
        raise NoFont("the widths of its letters aren't known")
    codes = sorted(codes) or [c for c in range(32, 127) if c in chars]
    unknown = [c for c in codes if len(chars.get(c) or "") != 1]
    if unknown:
        raise NoFont(f"it shows a letter (code {unknown[0]}) the engine can't name")
    widths = {code: original(code) for code in codes}
    if any(w is None for w in widths.values()):
        raise NoFont("the widths of its letters aren't known")
    face, glyphs, family, slant = _nearest(base_name(font), descriptor_of(font),
                                           {chars[c]: widths[c] for c in codes})
    letters = [(glyphs.get(ord(chars[c])), widths[c]) for c in codes]
    base, descriptor = _put(pdf, made, face, family, letters, slant, {code: i for i, code in enumerate(codes, 1)})
    _bare(font)
    font.Type, font.Subtype, font.BaseFont = pikepdf.Name.Font, pikepdf.Name.TrueType, base
    font.FirstChar, font.LastChar = codes[0], codes[-1]
    font.Widths = [round(widths.get(code, 0), 3) for code in range(codes[0], codes[-1] + 1)]
    font.FontDescriptor = descriptor
    font.ToUnicode = pdf.make_stream(to_unicode({c: chars[c] for c in codes}))
    return family


# --------------------------------------------------------------------------
# Fonts with numbered letters (CID): Chinese, Japanese, Korean and others
# --------------------------------------------------------------------------

def _split(cmap, data):
    """The codes of a string shown with a predefined table: [(bytes, CID or None)]."""
    found, table, start = [], cmap.code2cid, 0
    for at, byte in enumerate(data):
        then = table.get(byte)
        if isinstance(then, dict):
            table = then
            continue
        found.append((data[start:at + 1], then))
        table, start = cmap.code2cid, at + 1
    return found


def _cid_letters(font, entry):
    """What is shown with a Type 0 font that isn't in the file: {code (bytes):
    (character or None, its number (CID) in the font)}, or NoFont."""
    import pikepdf
    from pdfminer.cmapdb import CMapDB

    encoding, holder = font.get("/Encoding"), descendant(font)
    if not isinstance(encoding, pikepdf.Name):
        raise NoFont("it has its own table of letters, which only the font itself knows")
    name, ordering = str(encoding).lstrip("/"), _ordering(holder)
    said = fonts.parse_to_unicode(font.ToUnicode.read_bytes()) if "/ToUnicode" in font else {}
    if _two_bytes(font):
        codes = {struct.pack(">H", cid): cid for cid in entry.codes}
    elif "UCS2" in name or "UTF16" in name:  # plain Unicode, two bytes at a time
        cmap = CMapDB.get_cmap(name)
        units = {data[i:i + 2] for data in entry.text for i in range(0, len(data) // 2 * 2, 2)}
        codes = {unit: next(iter(_split(cmap, unit)))[1] for unit in units}
    else:
        try:
            cmap = CMapDB.get_cmap(name)
        except Exception:
            raise NoFont("its table of letters isn't known") from None
        codes = {code: cid for data in entry.text for code, cid in _split(cmap, data)}
    named = CMapDB.get_unicode_map(f"Adobe-{ordering}", name.endswith("V")) if ordering in ASIAN else None
    letters = {}
    for code, cid in codes.items():
        char = said.get(code)
        if not char and ("UCS2" in name or "UTF16" in name):
            char = code.decode("utf-16-be", "ignore")
            if not char:  # half of a character beyond these fonts (an emoji): no letter
                letters[code] = (None, cid or 0)
                continue
        if not char and named is not None and cid is not None:
            try:
                char = named.get_unichr(cid)
            except KeyError:
                pass
        if len(char or "") != 1 and any(code):
            raise NoFont(f"it shows a letter (number {int.from_bytes(code, 'big')}) the engine can't name")
        letters[code] = (char or None, cid or 0)
    return letters


def _ordering(cid_font):
    import pikepdf

    info = cid_font.get("/CIDSystemInfo")
    return str(info.get("/Ordering", "")) if isinstance(info, pikepdf.Dictionary) else ""


def _asian(name, ordering, chars):
    """An installed font with these Chinese, Japanese or Korean characters."""
    import unicodedata

    bold, italic = fonts.font_style(name)
    language, families = ASIAN[ordering]
    for wanted in families:
        found = _face(wanted, bold, False, strict=False)
        try:
            face, glyphs, family = _open(*found[:2]) if found else (None, None, None)
        except Exception as exc:
            logging.getLogger("zpdf").debug("pdfafonts._asian %s: %s", wanted, exc)
            continue
        if not face:
            continue
        glyphs = {ord(c): glyphs.get(ord(c)) or glyphs.get(ord(unicodedata.normalize("NFKC", c)[0])) for c in chars}
        if all(glyphs[ord(c)] for c in chars if not c.isspace()):
            return face, glyphs, family, SLANT if italic else 0.0
    raise NoFont(f"it needs a {language} font, and none with all its letters is installed "
                 f"({families[0]} or {families[2]}, for example)")


def _fit_cid(pdf, font, entry, level, made):
    """The same as :func:`_fit` for a Type 0 font. Its codes keep their
    well-known table; where that lacks a letter shown, or the standard wants
    the table itself in the file (PDF/A-1), they get one of their own."""
    import pikepdf

    holder = descendant(font)
    if holder is None:
        raise NoFont("it is damaged")
    letters = _cid_letters(font, entry)
    if not letters:
        raise NoFont("it isn't seen to show anything")
    said, ordering, name = cid_widths(holder), _ordering(holder), base_name(holder) or base_name(font)
    wanted = {char: said(cid) for char, cid in letters.values() if char}
    if ordering in ASIAN and any(ord(char) >= 0x2E80 for char in wanted):
        face, glyphs, family, slant = _asian(name, ordering, wanted)
    else:
        face, glyphs, family, slant = _nearest(name, descriptor_of(font), wanted)
    codes, wide = sorted(letters), int(str(font.Encoding).endswith("V"))
    widths = [said(cid) for _, cid in (letters[code] for code in codes)]
    outlines = [glyphs.get(ord(letters[code][0])) if letters[code][0] else None for code in codes]
    base, descriptor = _put(pdf, made, face, family, list(zip(outlines, widths)), slant)
    holder.Subtype, holder.BaseFont, font.BaseFont = pikepdf.Name.CIDFontType2, base, base
    font.ToUnicode = pdf.make_stream(to_unicode({c: letters[c][0] for c in codes if letters[c][0]}))
    if _two_bytes(font) or (level != "1" and all(cid for _, cid in letters.values())):
        table = bytearray(2 * (max(cid for _, cid in letters.values()) + 1))
        for number, code in enumerate(codes, 1):
            struct.pack_into(">H", table, 2 * letters[code][1], number)
        holder.CIDToGIDMap = pdf.make_stream(bytes(table))
    else:
        system = pikepdf.Dictionary(Registry=pikepdf.String("Adobe"), Ordering=pikepdf.String("Identity"),
                                    Supplement=0)
        rows = [f"<{code.hex().upper()}> {number}" for number, code in enumerate(codes, 1)]
        font.Encoding = pdf.make_stream(
            _cmap("ZPDF-Fitted", "Identity", 1, _code_ranges(codes) + _blocks(rows, "cidchar"), wide),
            Type=pikepdf.Name.CMap, CMapName=pikepdf.Name("/ZPDF-Fitted"), CIDSystemInfo=system, WMode=wide)
        holder.CIDSystemInfo, holder.CIDToGIDMap = system, pikepdf.Name.Identity
        holder.W = pikepdf.Array([1, pikepdf.Array([round(w, 3) for w in widths])])
        if "/W2" in holder:
            del holder["/W2"]
    holder.FontDescriptor = descriptor
    return family


# --------------------------------------------------------------------------
# Embedding
# --------------------------------------------------------------------------

def _blocks(lines, kind):
    """CMap lines in blocks of a hundred, as the format wants them."""
    return "".join(f"{len(part)} begin{kind}\n" + "\n".join(part) + f"\nend{kind}\n"
                   for part in (lines[i:i + 100] for i in range(0, len(lines), 100)))


def _code_ranges(codes):
    """The codespace of codes given as bytes: one range for each first byte."""
    heads = sorted({(code[:-1], len(code)) for code in codes})
    lines = [f"<{head.hex().upper()}00> <{head.hex().upper()}FF>" for head, size in heads if size > 1]
    lines += [f"<{code.hex().upper()}> <{code.hex().upper()}>" for code in sorted(codes) if len(code) == 1]
    return _blocks(lines, "codespacerange")


def _cmap(name, ordering, kind, body, wide=0):
    return ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            f"/CIDSystemInfo << /Registry (Adobe) /Ordering ({ordering}) /Supplement 0 >> def\n"
            f"/CMapName /{name} def\n/CMapType {kind} def\n" + (f"/WMode {wide} def\n" if kind == 1 else "")
            + body + "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n").encode("ascii")


def to_unicode(chars):
    """A ToUnicode map for {code: text}; a code is a number (one byte) or bytes."""
    rows = {bytes([code]) if isinstance(code, int) else code: text for code, text in chars.items()}
    ranges = "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n" if all(len(c) == 1 for c in rows) \
        else _code_ranges(rows)
    lines = [f"<{code.hex().upper()}> <{text.encode('utf-16-be').hex().upper()}>" for code, text in sorted(rows.items())]
    return _cmap("Adobe-Identity-UCS", "UCS", 2, ranges + _blocks(lines, "bfchar"))


def _same_widths(pdf, font, codes, made):
    """Embed the font itself, or one made to the same widths, whole: every
    code of its encoding keeps working (a form field can still be typed in).
    Raises NoFont unless every code shown is known to come out as the same
    letter, as wide as it was."""
    import pikepdf

    name = base_name(font) or "a font"
    found = stand_in(name)
    if found is None:
        raise NoFont("no font with the same letter widths is installed")
    chars, original = code_chars(font), simple_widths(font)
    face, glyphs, family = _open(*found)
    if original is None:
        raise NoFont("the widths of its letters aren't known")
    units, advance = face["head"].unitsPerEm, face["hmtx"].metrics

    def width_of(char):
        return round(advance[glyphs[ord(char)]][0] * 1000 / units)

    space = width_of(" ") if 0x20 in glyphs else 0
    widths = [space] * 256  # codes with no letter show the stand-in's space
    for code, char in chars.items():
        if len(char) == 1 and ord(char) in glyphs:
            widths[code] = width_of(char)
    # Chosen but not seen showing anything (it may, where the engine doesn't
    # look): held to the plain letters, digits and signs.
    for code in sorted(codes) or [c for c in range(32, 127) if c in chars]:
        char = chars.get(code)
        if not char or len(char) != 1:
            raise NoFont(f"it shows a letter (code {code}) the engine can't name")
        if ord(char) not in glyphs:
            raise NoFont(f"the installed {family} has no {char!r}")
        was = original(code)
        if was is None or abs(widths[code] - was) > WIDTH_SLACK:
            raise NoFont(f"the installed {family} has letters of other widths")
    order, table = [], {}
    for code in range(256):
        char = chars.get(code)
        glyph = glyphs.get(ord(char)) if char and len(char) == 1 else None
        glyph = glyph or glyphs.get(0x20)
        order.append((glyph, widths[code]))
        table[code] = code + 1
    base, descriptor = _put(pdf, made, face, family, order, codes=table)
    _bare(font)
    font.Type, font.Subtype, font.BaseFont = pikepdf.Name.Font, pikepdf.Name.TrueType, base
    font.FirstChar, font.LastChar, font.Widths = 0, 255, widths
    font.FontDescriptor = descriptor
    font.ToUnicode = pdf.make_stream(to_unicode(chars))
    return family


def _own_table(font):
    """Whether a font's codes mean what only the font itself knows."""
    if fonts.family_key(base_name(font)) in ("symbol", "zapfdingbats"):
        return False
    descriptor = descriptor_of(font)
    flags = int(descriptor.get("/Flags", 0)) if descriptor is not None else 0
    return bool(flags & 4) or (font.get("/Subtype") == "/TrueType" and "/Encoding" not in font)


def _own_descendants(pdf):
    """Fonts that take their letters from one and the same font that isn't in
    the file (the same one for level and for upright text) get one each: what
    is embedded there holds the letters one of them shows, not the other's."""
    import pikepdf

    taken = set()
    for font in list(pdf.objects):
        if not isinstance(font, pikepdf.Dictionary) or font.get("/Subtype") != "/Type0" or embedded(font):
            continue
        kid = descendant(font)
        if kid is None or not kid.is_indirect:
            continue
        if kid.objgen in taken:
            font.DescendantFonts = pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary({k: v for k, v in kid.items()}))])
        taken.add(kid.objgen)


def embed_missing(pdf, used, notes, reasons, level="2"):
    """Embed the fonts text is shown with that aren't in the file. A font
    that isn't seen to be used is left alone: the check afterwards objects
    if it is used after all (in a pattern, say)."""
    fitted, made = {}, {}
    _own_descendants(pdf)
    for entry in used.values():
        font = entry.font
        kind = font.get("/Subtype")
        if kind not in ("/Type1", "/MMType1", "/TrueType", "/Type0") or embedded(font):
            continue
        name = base_name(font) or "a font"
        try:
            if kind == "/Type0":
                fitted.setdefault(_fit_cid(pdf, font, entry, level, made), []).append(name)
                continue
            if _own_table(font):
                raise NoFont("it has its own table of letters, which only the font itself knows")
            try:
                family = _same_widths(pdf, font, entry.codes, made)
            except NoFont:
                fitted.setdefault(_fit(pdf, font, entry.codes, made), []).append(name)
            else:
                said = f"embedded {family} for the font {name}"
                notes.extend([said] if said not in notes else [])
        except Exception as exc:
            if not isinstance(exc, NoFont):
                logging.getLogger("zpdf").debug("pdfafonts.embed_missing %s: %s", name, exc)
            reasons.append(f"the font {name} isn't embedded and can't be: {exc}")
    _open.cache_clear()  # (closes the font files)
    if fitted:
        looks.other_letters()
    for family, names in fitted.items():
        names = list(dict.fromkeys(names))
        shown_names = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        notes.append(f"{shown_names} {'is' if len(names) == 1 else 'are'}n't on this computer: embedded {family}, "
                     "fitted to the same widths, instead")


def held_cids(cid_font):
    """The numbers (CIDs) of the letters an embedded CID font holds."""
    import pikepdf

    descriptor = cid_font.FontDescriptor
    if "/FontFile2" in descriptor:
        program = Program(descriptor.FontFile2)
        mapping = cid_font.get("/CIDToGIDMap")
        if not isinstance(mapping, pikepdf.Stream):
            return set(range(program.count))
        data = mapping.read_bytes()
        table = struct.unpack(f">{len(data) // 2}H", data[:len(data) // 2 * 2])
        return {0} | {cid for cid, glyph in enumerate(table) if glyph}
    cff = _cff(descriptor.FontFile3.read_bytes())
    names = cff[0].charset
    if hasattr(cff[0], "ROS"):
        return {0} | {int(name[3:]) for name in names if name.startswith("cid")}
    return set(range(len(names)))


def _cff(data):
    from fontTools.cffLib import CFFFontSet

    if data[:4] == b"OTTO":
        from fontTools.ttLib import TTFont

        return TTFont(io.BytesIO(data), lazy=True)["CFF "].cff
    cff = CFFFontSet()
    cff.decompile(io.BytesIO(data), None)
    return cff


# --------------------------------------------------------------------------
# Fonts that contradict themselves
# --------------------------------------------------------------------------

def _whole_codes(data):
    """A TrueType program whose table of codes is cut a few bytes short (the
    fonts of MathType), with the rest filled in; readers put up with it."""
    for at in range(12, 12 + 16 * int.from_bytes(data[4:6], "big"), 16):
        name, _, start, size = struct.unpack(">4sIII", data[at:at + 16].ljust(16, b"\0"))
        if name != b"cmap":
            continue
        codes = data[start:start + size]
        ends = [size]
        for entry in range(4, 4 + 8 * int.from_bytes(codes[2:4], "big"), 8):
            first = int.from_bytes(codes[entry + 4:entry + 8], "big")
            if codes[first:first + 2] in (b"\0\0", b"\0\4", b"\0\6"):
                ends.append(first + int.from_bytes(codes[first + 2:first + 4], "big"))
        if max(ends) > size:
            data += bytes(-len(data) % 4)
            data = data[:at + 8] + struct.pack(">II", len(data), max(ends)) + data[at + 16:] + codes.ljust(max(ends), b"\0")
        break
    return data


class Program:
    """An embedded TrueType program, opened to be looked at and put right."""

    def __init__(self, stream):
        from fontTools.ttLib import TTFont

        self.stream = stream
        self.font = TTFont(io.BytesIO(_whole_codes(stream.read_bytes())), lazy=True, recalcBBoxes=False, recalcTimestamp=False)
        self.units = self.font["head"].unitsPerEm
        self.count = self.font["maxp"].numGlyphs
        self.changed = False
        self._tables = {}
        listed, rest = self.font["hhea"].numberOfHMetrics, self.count - self.font["hhea"].numberOfHMetrics
        widths, whole = self.font.reader["hmtx"], 4 * listed + 2 * max(0, rest)
        if len(widths) < whole:  # cut short after the last letter used, which readers put up with
            from fontTools.ttLib import newTable

            self.font["hmtx"] = table = newTable("hmtx")
            table.decompile(widths + bytes(whole - len(widths)), self.font)

    def tables(self):
        return self.font["cmap"].tables if "cmap" in self.font else []

    def by_code(self):
        """{code: glyph number} as the font's own table has it (a symbolic font's)."""
        if "code" not in self._tables:
            table = {}
            rows = {(t.platformID, t.platEncID): t for t in self.tables()}
            if (3, 0) in rows:
                for number, name in rows[(3, 0)].cmap.items():
                    if number < 256 or 0xF000 <= number <= 0xF0FF:
                        table.setdefault(number & 0xFF, self.font.getGlyphID(name))
            elif (1, 0) in rows:
                table = {number: self.font.getGlyphID(name) for number, name in rows[(1, 0)].cmap.items()}
            self._tables["code"] = table
        return self._tables["code"]

    def by_char(self):
        """{character number: glyph number}, from its Unicode table."""
        if "char" not in self._tables:
            rows = self.font["cmap"].getcmap(3, 1) if "cmap" in self.font else None
            self._tables["char"] = {number: self.font.getGlyphID(name) for number, name in rows.cmap.items()} \
                if rows is not None else {}
        return self._tables["char"]

    def width(self, glyph):
        """A letter's width in thousandths."""
        return self.font["hmtx"].metrics[self.font.getGlyphName(glyph)][0] * 1000 / self.units

    def set_width(self, glyph, width):
        name = self.font.getGlyphName(glyph)
        self.font["hmtx"].metrics[name] = (max(0, round(width * self.units / 1000)), self.font["hmtx"].metrics[name][1])
        self.changed = True

    def blank(self, glyph):
        return self.font["glyf"][self.font.getGlyphName(glyph)].numberOfContours == 0

    def save(self):
        data = io.BytesIO()
        self.font.save(data)
        self.stream.write(data.getvalue())
        self.stream.Length1 = len(data.getvalue())


def glyph_table(font, program):
    """A function giving the glyph number a code is shown with, or None where
    that can't be told."""
    import pikepdf

    if font.get("/Subtype") == "/Type0":
        if not _two_bytes(font):
            return lambda code: None
        mapping = descendant(font).get("/CIDToGIDMap")
        if isinstance(mapping, pikepdf.Stream):
            data = mapping.read_bytes()
            return lambda cid: struct.unpack_from(">H", data, 2 * cid)[0] if 2 * cid + 1 < len(data) else 0
        return lambda cid: cid if cid < program.count else 0
    descriptor = descriptor_of(font)
    flags = int(descriptor.get("/Flags", 0)) if descriptor is not None else 0
    if flags & 4 or "/Encoding" not in font:
        return program.by_code().get
    by_char, chars = program.by_char(), code_chars(font)
    return lambda code: by_char.get(ord(chars[code])) if len(chars.get(code) or "") == 1 else None


def programs(used):
    """[(Shown, Program)] for the fonts shown that have a TrueType program,
    fonts that share one sharing it here too."""
    opened, found = {}, []
    for entry in used.values():
        descriptor = descriptor_of(entry.font)
        stream = descriptor.get("/FontFile2") if descriptor is not None else None
        if stream is None:
            continue
        if stream.objgen not in opened:
            try:
                opened[stream.objgen] = Program(stream)
            except Exception as exc:
                logging.getLogger("zpdf").debug("pdfafonts.programs: %s", exc)
                opened[stream.objgen] = None
        if opened[stream.objgen] is not None:
            found.append((entry, opened[stream.objgen]))
    return found


def wrong_widths(entry, program):
    """{glyph number: width the file gives it} for the letters shown whose
    width inside the font is another."""
    font = entry.font
    if font.get("/Subtype") == "/Type0":
        said = cid_widths(descendant(font))
    elif "/Widths" in font:
        said = simple_widths(font)
    else:
        return {}
    glyph_of, wrong = glyph_table(font, program), {}
    for code in entry.codes:
        glyph = glyph_of(code)
        if glyph and glyph < program.count and abs(program.width(glyph) - said(code)) > 1:
            wrong[glyph] = said(code)
    return wrong


def mend(pdf, used, level="2"):
    """Put right embedded fonts that contradict what the file says of them."""
    for entry, program in programs(used):
        try:
            _own_codes(pdf, entry, program)
            if level == "1":
                _one_table(entry, program)
            for glyph, width in wrong_widths(entry, program).items():
                program.set_width(glyph, width)
            if entry.zero:
                _no_zero(pdf, entry, program)
            if program.changed:
                program.save()
                program.changed = False
        except Exception as exc:  # it stays as it is: the check afterwards judges
            logging.getLogger("zpdf").debug("pdfafonts.mend %s: %s", base_name(entry.font), exc)
    for entry in used.values():
        descriptor = descriptor_of(entry.font)
        if entry.zero and descriptor is not None and "/FontFile3" in descriptor:
            try:
                _no_zero(pdf, entry, None)
            except Exception as exc:
                logging.getLogger("zpdf").debug("pdfafonts.mend %s: %s", base_name(entry.font), exc)


def _own_codes(pdf, entry, program):
    """A symbolic font's codes mean what its own table says. One that also
    names an encoding says it twice: that goes, as long as the table has
    every letter shown, and the same one (what the names say is kept, for
    copying text). Viewers go by the names where the font also has a table of
    characters: its own may be in the Mac's order, where é is È."""
    import pikepdf

    font = entry.font
    if font.get("/Subtype") != "/TrueType" or "/Encoding" not in font:
        return
    flags = int(descriptor_of(font).get("/Flags", 0))
    if not flags & 4:
        return
    chars, own, by_char = code_chars(font), program.by_code(), program.by_char()
    changed = isinstance(font.Encoding, pikepdf.Dictionary) and "/Differences" in font.Encoding
    named = {} if changed else {code: by_char.get(ord(chars[code])) for code in entry.codes if len(chars.get(code) or "") == 1}
    if all(own.get(code) and named.get(code) in (None, 0, own[code]) for code in entry.codes):
        if "/ToUnicode" not in font:
            font.ToUnicode = pdf.make_stream(to_unicode({c: t for c, t in chars.items() if c in entry.codes}))
        del font["/Encoding"]
    elif by_char and not changed:
        descriptor_of(font).Flags = flags & ~4 | 32  # an ordinary font that calls itself symbolic


def list_letters(pdf):
    """PDF/A-1: a Type 1 font cut down to some letters names them (CharSet)."""
    import pikepdf

    for descriptor in pdf.objects:
        if not isinstance(descriptor, pikepdf.Dictionary) or descriptor.get("/Type") != "/FontDescriptor":
            continue
        try:
            names = _letter_names(descriptor)
        except Exception as exc:
            logging.getLogger("zpdf").debug("pdfafonts.list_letters: %s", exc)
            continue
        if names:
            descriptor.CharSet = pikepdf.String("".join("/" + name for name in names))


def _letter_names(descriptor):
    """The names of the letters a Type 1 font holds ([] for another kind)."""
    import re

    from fontTools.misc import eexec

    if "/FontFile" in descriptor:
        data, clear = descriptor.FontFile.read_bytes(), int(descriptor.FontFile.Length1)
        inner = eexec.decrypt(data[clear:], 55665)[0]
        names = re.findall(rb"/([^\s/{}()<>\[\]]+) \d+ (?:RD|-\|) ", inner[max(0, inner.find(b"/CharStrings")):])
        return list(dict.fromkeys(name.decode("latin-1") for name in names))
    if "/FontFile3" in descriptor and descriptor.FontFile3.get("/Subtype") == "/Type1C":
        letters = _cff(descriptor.FontFile3.read_bytes())[0]
        return [] if hasattr(letters, "ROS") else list(letters.charset)
    return []


def _one_table(entry, program):
    """PDF/A-1: a symbolic font has one table of codes, not several."""
    descriptor = descriptor_of(entry.font)
    if entry.font.get("/Subtype") != "/TrueType" or not int(descriptor.get("/Flags", 0)) & 4 \
            or len(program.tables()) < 2 or not program.by_code():
        return
    rows = {(t.platformID, t.platEncID): t for t in program.tables()}
    program.font["cmap"].tables = [rows.get((3, 0)) or rows[(1, 0)]]
    program.changed = True


def _blank_zero(font, program):
    """Whether the font's "no such letter" sign shows nothing."""
    if program is not None:
        return program.blank(0)
    from fontTools.pens.recordingPen import RecordingPen

    cff = _cff(descriptor_of(font).FontFile3.read_bytes())
    letters, pen = cff[0].CharStrings, RecordingPen()
    letters[".notdef"].draw(pen)
    return not any(step[0] in ("lineTo", "curveTo", "qCurveTo") for step in pen.value)


def _no_zero(pdf, entry, program):
    """Letter 0 is the "no such letter" sign, which PDF/A doesn't let a page
    show (a Word document with an odd character does). Where the sign is
    blank a gap as wide takes its place; else a copy of it under another
    number, so the page looks the same."""
    import pikepdf

    font, holder = entry.font, descendant(entry.font)
    width = cid_widths(holder)(0)
    down, hangs = _down(holder)
    other = None
    if not _blank_zero(font, program):
        if program is None or holder.get("/CIDToGIDMap", pikepdf.Name.Identity) != "/Identity" \
                or program.count >= 65535:
            return
        import copy

        name, table = "zero.copy", program.font
        order = list(table.getGlyphOrder())
        table["glyf"].glyphs[name] = copy.deepcopy(table["glyf"][order[0]])
        table["hmtx"].metrics[name] = (round(width * program.units / 1000), table["hmtx"].metrics[order[0]][1])
        table.setGlyphOrder(order + [name])
        table["glyf"].glyphOrder = order + [name]
        other = struct.pack(">H", program.count)
        program.count += 1
        program.changed = True
        listed = list(holder.get("/W") or [])
        holder.W = pikepdf.Array(listed + [program.count - 1, pikepdf.Array([width])])
        if 0 in hangs:
            holder.W2 = pikepdf.Array(list(holder.W2) + [program.count - 1, pikepdf.Array(hangs[0])])
    for stream in entry.zero:
        _rewrite(pdf, stream, font, down(0) if str(font.Encoding) == "/Identity-V" else width, other)


def _down(cid_font):
    """How far upright text goes on after a letter, in thousandths (down is
    less than 0), and where the letter hangs, by CID: from /W2 and /DW2."""
    import pikepdf

    table, listed, at = {}, list(cid_font.get("/W2") or []), 0
    while at + 1 < len(listed):
        first, then = int(listed[at]), listed[at + 1]
        if isinstance(then, pikepdf.Array):
            values = [float(v) for v in then]
            table.update({first + i: values[3 * i:3 * i + 3] for i in range(len(values) // 3)})
            at += 2
        elif at + 4 < len(listed):
            table.update(dict.fromkeys(range(first, min(int(then), 65535) + 1), [float(v) for v in listed[at + 2:at + 5]]))
            at += 5
        else:
            break
    usual = [float(v) for v in cid_font.get("/DW2") or (880, -1000)]
    return lambda cid: table[cid][0] if cid in table else usual[1], table


def _rewrite(pdf, stream, font, width, other):
    """Show ``other`` (two bytes; None: a gap ``width`` wide, or for upright
    text high) for code 0 of ``font`` in a page or form."""
    import pikepdf

    names = stream.get("/Resources").get("/Font")
    mine = {key for key in names.keys() if names[key].is_indirect and names[key].objgen == font.objgen}
    current, size, spacing, stack, steps = None, 1.0, 0.0, [], []

    def pieces(data):
        """The string cut at its zeros."""
        run, codes = b"", [data[i:i + 2] for i in range(0, len(data) // 2 * 2, 2)]
        for code in codes:
            if code != b"\0\0":
                run += code
                continue
            if other is not None:
                run += other
                continue
            if run:
                yield pikepdf.String(run)
            run = b""
            yield round(-(width + (spacing * 1000 / size if size else 0)), 3)
        if run:
            yield pikepdf.String(run)

    for step in pikepdf.parse_content_stream(stream):
        if isinstance(step, pikepdf.ContentStreamInlineImage):
            steps.append(step)
            continue
        operands, op = list(step.operands), str(step.operator)
        if op == "Tf":
            current, size = str(operands[0]), float(operands[1])
        elif op == "Tc":
            spacing = float(operands[0])
        elif op == "q":
            stack.append((current, size, spacing))
        elif op == "Q" and stack:
            current, size, spacing = stack.pop()
        elif op in ("Tj", "TJ", "'", '"') and current in mine and operands:
            if op == '"':
                spacing = float(operands[1])
                steps.append(([operands[0]], pikepdf.Operator("Tw")))
                steps.append(([operands[1]], pikepdf.Operator("Tc")))
            if op in ("'", '"'):
                steps.append(([], pikepdf.Operator("T*")))
            last = operands[-1]
            shown_now = []
            for piece in (last if isinstance(last, pikepdf.Array) else [last]):
                shown_now += pieces(bytes(piece)) if isinstance(piece, pikepdf.String) else [piece]
            steps.append(([pikepdf.Array(shown_now)], pikepdf.Operator("TJ")))
            continue
        steps.append(step)
    data = pikepdf.unparse_content_stream(steps)
    if isinstance(stream, pikepdf.Page):
        stream.Contents = pdf.make_stream(data)
    else:
        stream.write(data)
