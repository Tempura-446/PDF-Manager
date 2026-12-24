# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The built-in PDF/A engine: makes a PDF conform to PDF/A-1b, -2b or -3b
without Ghostscript, by putting right what the standard asks for and
leaving the pages as they are:

- the file says it is PDF/A (XMP metadata, agreeing with the document
  information), and names a colour profile (sRGB) for its colours;
- scripts and, for parts 1 and 2, attached files are taken out;
- protection is removed (PDF/A files can't be encrypted);
- CMYK colours stay as they are, with a profile saying which colours they
  are (the ones the viewer shows: cmyk.py);
- links and comments are set to print, none hidden;
- LZW-packed streams are repacked, pictures aren't asked to be smoothed;
- fonts that aren't in the file are embedded from the computer's own, letters
  as wide as the original's so no line moves, and fonts that contradict
  themselves are put right (pdfafonts.py).

What it can't put right (a font only its maker has the letters of,
transparency in PDF/A-1) stops it with CannotConvert, which says what stood in the way.
The result is checked with pdfacheck's own rules before it is handed over.
"""
import datetime
import shutil
import struct
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from pdfmanager import core, icc, pdfafonts

LEVELS = ("1", "2", "3")


class CannotConvert(core.PdfManagerError):
    """The file can't be made PDF/A by ZPDF alone; ``reasons`` says why."""

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__("; ".join(self.reasons))


def _older_profiles(pdf):
    """PDF/A-1 knows colour profiles up to version 2 only."""
    import pikepdf

    for thing in pdf.objects:
        if isinstance(thing, pikepdf.Stream) and "/N" in thing and "/Subtype" not in thing:
            try:
                data = thing.read_bytes()
                older = icc.version_2(data) if (icc.about(data) or [0])[0] > 2 else None
            except (pikepdf.PdfError, ValueError, OverflowError, struct.error):
                continue  # left for the check to judge
            if older:
                thing.write(older)


def _cid_fonts(pdf, level, used):
    """Fonts with numbered letters: the file says how the numbers lead to the
    font's own (the usual "they are the same" can't go without saying), and
    lists the letters it holds (CIDSet) in PDF/A-1 only. Later parts don't
    ask for the list, and object to one that isn't complete, as the lists of
    most programs aren't."""
    import pikepdf

    codes = {pdfafonts.descendant(entry.font).objgen: entry.codes for entry in used.values()
             if entry.font.get("/Subtype") == "/Type0"}
    for font in pdf.objects:
        if not (isinstance(font, pikepdf.Dictionary)
                and font.get("/Subtype") in ("/CIDFontType2", "/CIDFontType0")):
            continue
        descriptor = font.get("/FontDescriptor")
        if not isinstance(descriptor, pikepdf.Dictionary):
            continue
        if font.Subtype == "/CIDFontType2" and "/FontFile2" in descriptor and "/CIDToGIDMap" not in font:
            font.CIDToGIDMap = pikepdf.Name.Identity
        if level != "1":
            if "/CIDSet" in descriptor:
                del descriptor["/CIDSet"]
            continue
        try:
            # (with those shown that the font has no shape for: a space, say)
            held = pdfafonts.held_cids(font) | codes.get(font.objgen, set())
        except Exception:
            continue  # left for the check to judge
        bits = bytearray(max(held) // 8 + 1)
        for cid in held:
            bits[cid // 8] |= 0x80 >> (cid % 8)
        descriptor.CIDSet = pdf.make_stream(bytes(bits))


def _opaque(pdf):
    """PDF/A-1 allows no transparency. Much of it is only said, not used:
    pages and drawings declared see-through groups with nothing see-through
    in them, soft masks that let everything or nothing through. That goes,
    or becomes a plain mask, and nothing looks different."""
    import pikepdf

    def see_through(state):
        mask = state.get("/SMask")
        modes = state.get("/BM")
        modes = list(modes) if isinstance(modes, pikepdf.Array) else [modes] if modes is not None else []
        return (mask is not None and mask != "/None") or any(float(state.get(k, 1)) < 1 for k in ("/CA", "/ca")) \
            or any(m not in ("/Normal", "/Compatible") for m in modes)

    streams = [o for o in pdf.objects if isinstance(o, pikepdf.Stream)]
    left = False
    for obj in streams:
        if obj.get("/Subtype") == "/Image" and isinstance(obj.get("/SMask"), pikepdf.Stream):
            left = not _plain_mask(pdf, obj) or left
        left = left or int(obj.get("/SMaskInData", 0)) > 0
    states = [o for o in pdf.objects if isinstance(o, pikepdf.Dictionary) and o.get("/Type") == "/ExtGState"]
    for _holder, resources in _resource_holders(pdf):
        named = resources.get("/ExtGState")
        states += [s for s in (named.values() if isinstance(named, pikepdf.Dictionary) else ())
                   if isinstance(s, pikepdf.Dictionary)]
    if left or any(see_through(s) for s in states):
        return  # it is really used somewhere: the check says so
    for obj in [page.obj for page in pdf.pages] + streams:
        group = obj.get("/Group")
        if isinstance(group, pikepdf.Dictionary) and group.get("/S") == "/Transparency":
            del obj["/Group"]


def _plain_mask(pdf, picture):
    """Whether a picture's soft mask could be done without: it lets
    everything through, or is only ever all or nothing (a stencil)."""
    import numpy as np

    import pikepdf

    mask = picture.SMask
    if "/Matte" in mask or "/Decode" in mask or int(mask.get("/BitsPerComponent", 8)) != 8:
        return False
    try:
        values = np.frombuffer(mask.read_bytes(), dtype=np.uint8)
    except pikepdf.PdfError:
        return False
    width, height = int(mask.Width), int(mask.Height)
    if len(values) < width * height:
        return False
    values = values[:width * height].reshape(height, width)
    if ((values > 2) & (values < 253)).any():
        return False
    del picture["/SMask"]
    if (values < 128).any():
        picture.Mask = pdf.make_stream(
            np.packbits(values < 128, axis=1).tobytes(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image,
            Width=width, Height=height, ImageMask=True, BitsPerComponent=1)
    return True


HIDDEN = 1 | 2 | 32   # invisible, hidden, not shown on screen


def _annotations(pdf, notes, reasons):
    """Annotations print, show only their normal look, and none is hidden.
    A hidden comment is taken out (the page looks the same without it); a
    hidden form field can't be, nor shown: that stops the conversion."""
    import pikepdf

    removed = 0
    for page in pdf.pages:
        annots = page.get("/Annots")
        if not isinstance(annots, pikepdf.Array):
            continue
        keep = []
        for annot in annots:
            if not isinstance(annot, pikepdf.Dictionary):
                keep.append(annot)
                continue
            flags = int(annot.get("/F", 0))
            if flags & HIDDEN and annot.get("/Subtype") != "/Popup":
                if annot.get("/Subtype") == "/Widget":
                    reasons.append("a form field is hidden, which PDF/A doesn't allow (showing it "
                                   "would change the page)")
                    keep.append(annot)
                else:
                    removed += 1
                continue
            annot.F = (flags | 4) & ~(HIDDEN | 256)
            looks = annot.get("/AP")
            if isinstance(looks, pikepdf.Dictionary):
                for key in [k for k in looks.keys() if k != "/N"]:
                    del looks[key]
            keep.append(annot)
        if len(keep) != len(annots):
            page.Annots = pikepdf.Array(keep)
    if removed:
        notes.append(f"removed {removed} hidden comment{'s' if removed != 1 else ''} "
                     "(PDF/A allows none)")


def _attachments(pdf):
    """PDF/A-3: every attached file says what it is and is tied to the document."""
    import mimetypes

    import pikepdf

    specs = []
    for name, attached in pdf.attachments.items():
        spec = attached.obj
        if "/AFRelationship" not in spec:
            spec.AFRelationship = pikepdf.Name.Unspecified
        files = spec.get("/EF")
        for key in (files.keys() if isinstance(files, pikepdf.Dictionary) else []):
            stream = files[key]
            if isinstance(stream, pikepdf.Stream) and "/Subtype" not in stream:
                kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
                stream.Subtype = pikepdf.Name("/" + kind)
        specs.append(spec if spec.is_indirect else pdf.make_indirect(spec))
    if specs:
        tied = pdf.Root.get("/AF")
        tied = list(tied) if isinstance(tied, pikepdf.Array) else []
        have = {a.objgen for a in tied if a.is_indirect}
        pdf.Root.AF = pikepdf.Array(tied + [s for s in specs if s.objgen not in have])


def _streams(pdf):
    import pikepdf

    for obj in pdf.objects:
        if not isinstance(obj, pikepdf.Stream):
            continue
        if obj.get("/Subtype") == "/Image" and obj.get("/Interpolate") is not None:
            del obj["/Interpolate"]
        filters = obj.get("/Filter")
        names = [str(f) for f in filters] if isinstance(filters, pikepdf.Array) else [str(filters)]
        if "/LZWDecode" in names:
            try:
                obj.write(obj.read_bytes())  # stored again without it (packed with Flate on saving)
            except pikepdf.PdfError:
                pass  # can't be unpacked here: the check afterwards says so


def _resource_holders(pdf):
    """Everything in the file that can draw and says what with: pages (and the
    branches of the page tree they take it from), forms, patterns, Type 3 fonts."""
    import pikepdf

    for obj in pdf.objects:
        if isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)):
            resources = obj.get("/Resources")
            if isinstance(resources, pikepdf.Dictionary):
                yield obj, resources
    defaults = pdf.Root.get("/AcroForm")
    defaults = defaults.get("/DR") if isinstance(defaults, pikepdf.Dictionary) else None
    if isinstance(defaults, pikepdf.Dictionary):
        yield pdf.Root.AcroForm, defaults


def _uses_cmyk(pdf):
    """Whether anything in the file is in plain CMYK, which means no colour
    in particular: a different one on every printer."""
    import pikepdf

    def named(value, depth=0):
        if isinstance(value, pikepdf.Name):
            return value in ("/DeviceCMYK", "/CMYK")
        if depth > 6 or isinstance(value, pikepdf.Stream):
            return False
        if isinstance(value, pikepdf.Array):
            return len(value) < 64 and any(named(v, depth + 1) for v in value)
        if isinstance(value, pikepdf.Dictionary):
            return any(named(v, depth + 1) for k, v in value.items()
                       if k in ("/ColorSpace", "/CS", "/Group", "/Shading", "/Colorants", "/Process"))
        return False

    drawn = []
    for obj in pdf.objects:
        if isinstance(obj, pikepdf.Stream):
            if named(obj.stream_dict.get("/ColorSpace")) or named(obj.stream_dict.get("/Group")):
                return True
            if obj.get("/Subtype") == "/Form" or "/PatternType" in obj:
                drawn.append(obj)
        elif isinstance(obj, pikepdf.Dictionary):
            if any(named(obj.get(key)) for key in ("/ColorSpace", "/Group", "/Shading")):
                return True
            kinds = obj.get("/ColorSpace") if "/ProcSet" in obj or "/Font" in obj or "/XObject" in obj else None
            if isinstance(kinds, pikepdf.Dictionary) and any(named(v) for v in kinds.values()):
                return True
            glyphs = obj.get("/CharProcs")
            if isinstance(glyphs, pikepdf.Dictionary):
                drawn += [g for g in glyphs.values() if isinstance(g, pikepdf.Stream)]
        elif isinstance(obj, pikepdf.Array) and named(obj):
            return True
    for _holder, resources in _resource_holders(pdf):
        kinds = resources.get("/ColorSpace")
        if isinstance(kinds, pikepdf.Dictionary) and any(named(v) for v in kinds.values()):
            return True
        for kind in ("/Shading", "/Pattern"):
            entries = resources.get(kind)
            for entry in (entries.values() if isinstance(entries, pikepdf.Dictionary) else ()):
                entry = entry.stream_dict if isinstance(entry, pikepdf.Stream) else entry
                if named(entry):
                    return True
    for stream in [*pdf.pages, *drawn]:
        try:
            for step in pikepdf.parse_content_stream(stream, "k K BI ID EI"):
                if not isinstance(step, pikepdf.ContentStreamInlineImage):
                    return True
                image = step.iimage.obj
                if named(image.get("/ColorSpace", image.get("/CS"))):
                    return True
        except pikepdf.PdfError:
            continue
    return False


def _colours(pdf, notes):
    """Say which colours the file's CMYK stands for, and leave it alone."""
    import pikepdf

    from pdfmanager import cmyk

    if not _uses_cmyk(pdf):
        return
    space = pdf.make_indirect(pikepdf.Array([pikepdf.Name.ICCBased, pdf.make_stream(
        cmyk.profile(), N=4, Alternate=pikepdf.Name.DeviceCMYK)]))
    for holder, resources in list(_resource_holders(pdf)):
        spaces = resources.get("/ColorSpace")
        if not isinstance(spaces, pikepdf.Dictionary):
            resources.ColorSpace = spaces = pikepdf.Dictionary()
        if "/DefaultCMYK" not in spaces:
            spaces.DefaultCMYK = space
        # (These may be written straight into the resources, where they aren't objects of their own.)
        for kind in ("/ExtGState", "/Shading", "/Pattern"):
            named = resources.get(kind)
            for item in named.values() if isinstance(named, pikepdf.Dictionary) else ():
                _uncalled_for(item, space)
    for obj in pdf.objects:
        group = obj.get("/Group") if isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)) else None
        for group in (group, obj):
            if isinstance(group, pikepdf.Dictionary) and group.get("/S") == "/Transparency" \
                    and group.get("/CS") == "/DeviceCMYK":
                group.CS = space
        _uncalled_for(obj, space)
    notes.append("the CMYK colours stay as they are, with a profile that says which colours they are")


def _uncalled_for(item, space):
    """What of a shading, a pattern or a graphics state speaks of bare CMYK."""
    import pikepdf

    if isinstance(item, (pikepdf.Dictionary, pikepdf.Stream)) and "/ShadingType" in item \
            and item.get("/ColorSpace") == "/DeviceCMYK":
        item.ColorSpace = space
    if not isinstance(item, pikepdf.Dictionary):
        return
    # Overprinting "only the inks named" is for bare CMYK, not one with a profile.
    if item.get("/OPM") == 1:
        item.OPM = 0
    for part in (item.get("/Shading"), item.get("/ExtGState")) if "/PatternType" in item else ():
        _uncalled_for(part, space)


def _drawing_settings(pdf):
    """Settings meant for one printing press, which PDF/A doesn't allow and no
    screen shows: transfer functions that change nothing, halftones."""
    import pikepdf

    def tidy(state):
        for key in ("/TR", "/TR2"):
            curve = state.get(key)
            same = curve in ("/Identity", "/Default") or (
                isinstance(curve, pikepdf.Array) and all(c == "/Identity" for c in curve))
            if curve is not None and same:
                del state[key]
        for key in ("/HTP", "/HT"):
            if key in state:
                del state[key]
        if "/RI" in state and str(state.RI) not in INTENTS:
            state.RI = pikepdf.Name.RelativeColorimetric

    for obj in pdf.objects:
        if isinstance(obj, pikepdf.Dictionary) and obj.get("/Type") == "/ExtGState":
            tidy(obj)
        elif isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == "/Image" \
                and "/Intent" in obj and str(obj.Intent) not in INTENTS:
            del obj["/Intent"]
    for _holder, resources in _resource_holders(pdf):
        states = resources.get("/ExtGState")
        for state in (states.values() if isinstance(states, pikepdf.Dictionary) else ()):
            if isinstance(state, pikepdf.Dictionary):
                tidy(state)


INTENTS = ("/RelativeColorimetric", "/AbsoluteColorimetric", "/Perceptual", "/Saturation")


def _layers(pdf):
    """Every layer and every set of layer settings has a name of its own, the
    list of layers names them all, and none switches by itself."""
    import pikepdf

    layers = pdf.Root.get("/OCProperties")
    if not isinstance(layers, pikepdf.Dictionary):
        return
    groups = [g for g in layers.get("/OCGs") or [] if isinstance(g, pikepdf.Dictionary)]
    for number, group in enumerate(groups, 1):
        if not str(group.get("/Name", "")):
            group.Name = pikepdf.String(f"Layer {number}")
    others = layers.get("/Configs")
    configs = [c for c in [layers.get("/D"), *(others if isinstance(others, pikepdf.Array) else [])]
               if isinstance(c, pikepdf.Dictionary)]
    taken = set()

    def listed(order, found, depth=0):
        for item in order if depth < 20 else ():
            if isinstance(item, pikepdf.Array):
                listed(item, found, depth + 1)
            elif isinstance(item, pikepdf.Dictionary):
                found.add(item.objgen)
        return found

    for number, config in enumerate(configs, 1):
        name = str(config.get("/Name", "")) or ("Layers" if number == 1 else f"Layers {number}")
        while name in taken:
            name += f" ({number})"
        taken.add(name)
        config.Name = pikepdf.String(name)
        if "/AS" in config:
            del config["/AS"]
        order = config.get("/Order")
        if isinstance(order, pikepdf.Array):
            shown = listed(order, set())
            for group in groups:
                if group.is_indirect and group.objgen not in shown:
                    order.append(group)


def _inner_metadata(pdf):
    """Pictures, fonts and pieces of a page can carry metadata of their own (a
    camera's notes, an editing history), in words PDF/A doesn't know. Only
    the document's own is kept."""
    import pikepdf

    def strip(value, depth=0):
        if isinstance(value, (pikepdf.Dictionary, pikepdf.Stream)):
            if isinstance(value.get("/Metadata"), pikepdf.Stream):
                del value["/Metadata"]
            inner = value.values() if isinstance(value, pikepdf.Dictionary) else value.stream_dict.values()
        else:
            inner = value
        for item in inner if depth < 8 else ():
            if isinstance(item, (pikepdf.Dictionary, pikepdf.Array)) and not item.is_indirect:
                strip(item, depth + 1)

    for obj in pdf.objects:
        if isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)) and obj.objgen != pdf.Root.objgen:
            strip(obj)


def _output_intent(pdf):
    import pikepdf

    for intent in pdf.Root.get("/OutputIntents") or []:
        if isinstance(intent, pikepdf.Dictionary) and intent.get("/S") == "/GTS_PDFA1" \
                and "/DestOutputProfile" in intent:
            return
    from pdfmanager import archive

    profile = pdf.make_stream(archive.srgb_v2_profile(), N=3)
    pdf.Root.OutputIntents = pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.OutputIntent, S=pikepdf.Name.GTS_PDFA1,
        OutputConditionIdentifier=pikepdf.String("sRGB"), Info=pikepdf.String("sRGB IEC61966-2.1"),
        DestOutputProfile=profile))])


def _xmp_date(when):
    text = when.strftime("%Y-%m-%dT%H:%M:%S")
    if when.tzinfo is None:
        return text
    offset = when.utcoffset()
    minutes = int(offset.total_seconds() // 60)
    return text + ("Z" if minutes == 0 else f"{'+' if minutes > 0 else '-'}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}")


def _pdf_date(when):
    text = when.strftime("D:%Y%m%d%H%M%S")
    if when.tzinfo is None:
        return text
    minutes = int(when.utcoffset().total_seconds() // 60)
    return text + ("Z" if minutes == 0 else f"{'+' if minutes > 0 else '-'}{abs(minutes) // 60:02d}'{abs(minutes) % 60:02d}'")


def _metadata(pdf, level, fallback_title):
    """The document information and an XMP packet that says the same, and
    that the file is PDF/A."""
    import pikepdf

    from pdfmanager import __version__, pdfacheck

    old = pdf.trailer.get("/Info")
    values = {}
    for key in ("/Title", "/Author", "/Subject", "/Keywords", "/Creator"):
        value = str(old[key]) if old is not None and key in old else ""
        # No control characters: XML has no way to write them, and a title runs on one line.
        value = " ".join("".join(ch if ch.isprintable() or ch in "\r\n\t" else "" for ch in value).split())
        if value:
            values[key] = value
    values.setdefault("/Title", fallback_title)
    values["/Producer"] = f"ZPDF {__version__}"
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    created = pdfacheck._pdf_date(old["/CreationDate"]) if old is not None and "/CreationDate" in old else None
    created = created or now
    info = pikepdf.Dictionary({key: pikepdf.String(value) for key, value in values.items()})
    info.CreationDate, info.ModDate = pikepdf.String(_pdf_date(created)), pikepdf.String(_pdf_date(now))
    pdf.trailer.Info = pdf.make_indirect(info)

    def alt(tag, key):
        return (f"<{tag}><rdf:Alt><rdf:li xml:lang=\"x-default\">{escape(values[key])}</rdf:li>"
                f"</rdf:Alt></{tag}>") if key in values else ""

    parts = [
        alt("dc:title", "/Title"), alt("dc:description", "/Subject"),
        f"<dc:creator><rdf:Seq><rdf:li>{escape(values['/Author'])}</rdf:li></rdf:Seq></dc:creator>"
        if "/Author" in values else "",
        f"<pdf:Keywords>{escape(values['/Keywords'])}</pdf:Keywords>" if "/Keywords" in values else "",
        f"<pdf:Producer>{escape(values['/Producer'])}</pdf:Producer>",
        f"<xmp:CreatorTool>{escape(values['/Creator'])}</xmp:CreatorTool>" if "/Creator" in values else "",
        f"<xmp:CreateDate>{_xmp_date(created)}</xmp:CreateDate>",
        f"<xmp:ModifyDate>{_xmp_date(now)}</xmp:ModifyDate>",
        f"<xmp:MetadataDate>{_xmp_date(now)}</xmp:MetadataDate>",
        f"<pdfaid:part>{level}</pdfaid:part><pdfaid:conformance>B</pdfaid:conformance>",
    ]
    packet = ('<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
              '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
              '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
              '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
              'xmlns:pdf="http://ns.adobe.com/pdf/1.3/" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
              'xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">\n'
              + "\n".join(p for p in parts if p)
              + "\n</rdf:Description>\n</rdf:RDF>\n</x:xmpmeta>\n" + " " * 2000 + '\n<?xpacket end="w"?>')
    pdf.Root.Metadata = pikepdf.Stream(pdf, packet.encode("utf-8"), Type=pikepdf.Name.Metadata,
                                       Subtype=pikepdf.Name.XML)


def convert(path, output, level="2", password=None, notes=None):
    """Make ``path`` PDF/A-``level``b at ``output``. ``notes`` (a list) is
    told what was changed. Raises CannotConvert when something the standard
    forbids can't be put right here."""
    import pikepdf
    from pypdf.errors import PyPdfError

    level = str(level)
    if level not in LEVELS:
        raise core.PdfManagerError("PDF/A level must be 1, 2 or 3")
    try:
        return _convert(path, Path(output), level, password, [] if notes is None else notes)
    except pikepdf.PasswordError:
        raise core.PdfManagerError(f"{Path(path).name} is password-protected; give its password") from None
    except (PyPdfError, pikepdf.PdfError) as exc:
        raise core.PdfManagerError(f"{Path(path).name} is damaged or unusual and couldn't be "
                                   f"converted ({exc})") from None


def _convert(path, output, level, password, notes):
    import pikepdf

    from pdfmanager import archive, pdfacheck

    with tempfile.TemporaryDirectory(prefix="pdfm-pdfa-") as tmp:
        work, result = Path(tmp) / "work.pdf", Path(tmp) / "result.pdf"
        reader = core.open_pdf(path, password)
        if not len(reader.pages):
            raise core.PdfManagerError(f"{Path(path).name} has no pages")
        if reader.is_encrypted:
            core.decrypt(path, work, password or "")
            notes.append("removed the password protection (PDF/A files can't have any)")
        else:
            shutil.copyfile(path, work)
        counts = archive.sanitize(work, work, metadata=False, javascript=True, attachments=level != "3")
        if counts.get("javascript"):
            notes.append("removed scripts and actions")
        if counts.get("attachments"):
            notes.append(f"removed {counts['attachments']} attached file"
                         f"{'s' if counts['attachments'] != 1 else ''} (PDF/A-{level} allows none)")
        if counts.get("pages"):
            notes.append(f"left out {counts['pages']} page{'s' if counts['pages'] != 1 else ''} "
                         "in the file that no reader shows")
        reasons = []
        with pikepdf.open(work) as pdf:
            used = pdfafonts.shown(pdf)
            pdfafonts.embed_missing(pdf, used, notes, reasons, level)
            _annotations(pdf, notes, reasons)
            if reasons:
                raise CannotConvert(reasons)
            _streams(pdf)
            _drawing_settings(pdf)
            _layers(pdf)
            _inner_metadata(pdf)
            _colours(pdf, notes)
            if level == "3":
                _attachments(pdf)
            if level == "1":
                _opaque(pdf)
                _older_profiles(pdf)
                pdfafonts.list_letters(pdf)
            pdfafonts.mend(pdf, used, level)
            _cid_fonts(pdf, level, used)
            _output_intent(pdf)
            _metadata(pdf, level, output.stem)
            pdf.save(result, min_version="1.4" if level == "1" else "1.7",
                     force_version="1.4" if level == "1" else None,
                     object_stream_mode=(pikepdf.ObjectStreamMode.disable if level == "1"
                                         else pikepdf.ObjectStreamMode.generate),
                     compress_streams=True)
        left = pdfacheck.check(result, level=f"{level}b", engine="builtin")["issues"]
        if left:
            reasons = [i["message"].rstrip(".") for i in left]
            if level == "1" and any("transparen" in r or "see-through" in r for r in reasons):
                reasons.append("PDF/A-1 allows no transparency: choose PDF/A-2")
            raise CannotConvert(reasons)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(result), str(output))
    return output
