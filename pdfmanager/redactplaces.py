# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The places of a PDF where a blacked-out word can still stand without being
seen on a page: the document's details, form values, comments, links, the
descriptions screen readers say, attached files. ``redact.check_redacted``
looks there and says what it finds; ``clean`` takes the words out of there.

A word goes the least harmful way: it becomes "███" in a title or a comment
("***" in a form field, whose letters may not have the black one), and what
says nothing without it goes whole. A link, a description, a comment that is
drawn on the page (a text box, a stamp) and an attached file that say one of
the words are taken out: they can't be changed without making something up."""

import html
import re
from urllib.parse import unquote
from xml.sax.saxutils import escape

from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, StreamObject,
                           TextStringObject)

BLACKED = "███"  # what replaces the searched words
IN_FIELDS = "***"
SPOKEN = ("/Alt", "/ActualText", "/E")  # what a screen reader says for a picture, a drawing or an abbreviation
DRAWN = ("/FreeText", "/Stamp")  # comments whose words are drawn on the page
_XML = re.compile(r"""(<!--.*?-->|<\?.*?\?>|<(?:[^<>"']|"[^"]*"|'[^']*')*>)""", re.S)
_ATTRIBUTE = re.compile(r"""([\w:.-]+)(\s*=\s*)("[^"]*"|'[^']*')""")
# What a file notes about itself, when it was made and which one it is: long numbers, but nobody's.
_OWN = re.compile(r"D:\d{4,14}(?:Z|[+-]\d\d)?[\d']*|\d{4}-\d\d-\d\dT[\d:.]+(?:Z|[+-]\d\d:?\d\d)?"
                  r"|(?:urn:)?(?:uuid|xmp\.[a-z]+):[\w:-]{16,}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def files_own(text):
    """Whether ``text`` is a date or an identifier the file gives itself."""
    return _OWN.fullmatch(str(text).strip()) is not None


def blacked(text, regexes, mark=BLACKED):
    """``text`` with the words replaced; "" when nothing else was said."""
    new = str(text)
    for regex in regexes:
        new = regex.sub(mark, new)
    return new if new == str(text) or any(ch.isalnum() for ch in new) else ""


def _xmp_source(stream):
    """(The XML in ``stream``, how it was written.)"""
    data = stream.read_bytes() if hasattr(stream, "read_bytes") else stream.get_data()
    charset = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8"
    return data.decode(charset, "replace"), charset


def _map_xmp(source, change):
    """``source`` with ``change`` made to everything that is said in it: the
    texts, the values of attributes and the remarks, not the names of its
    parts (a document with the word "title" blacked out has a dc:title)."""
    def said(raw):
        plain = html.unescape(raw)
        if files_own(plain):
            return raw
        new = change(plain)
        return raw if new == plain else escape(new, {'"': "&quot;", "'": "&apos;"})

    def attribute(match):
        name, equals, value = match.groups()
        return match.group(0) if name.startswith("xmlns") else f"{name}{equals}{value[0]}{said(value[1:-1])}{value[0]}"

    out = []
    for part in _XML.split(source):
        if part.startswith("<!--") and part.endswith("-->"):
            out.append(part if change(part) == part else "")
        elif part.startswith("<") and part.endswith(">"):
            out.append(part if part.startswith("<?") else _ATTRIBUTE.sub(attribute, part))
        else:
            out.append(said(part))
    return "".join(out)


def xmp_text(stream):
    """What the details (XMP) in ``stream`` say, to look for words in."""
    said = []
    _map_xmp(_xmp_source(stream)[0], lambda text: said.append(text) or text)
    return "\n".join(said)


def addresses(annot):
    """What a link says without showing it: its address as written and as
    read, and its description."""
    action = annot.get("/A")
    action = action.get_object() if action is not None else None
    uri = action.get("/URI") if isinstance(action, DictionaryObject) else None
    uri = uri.get_object() if uri is not None else None
    uri = uri.decode("latin-1") if isinstance(uri, bytes) else str(uri or "")
    return list(dict.fromkeys(t for t in (uri, unquote(uri), str(annot.get("/Contents") or "")) if t))


def _drop_details_of_parts(writer, regexes):
    """A picture, a drawing or a font can have details of its own, like the
    document's: those that say one of the words go."""
    for item in writer._objects:
        if not isinstance(item, DictionaryObject) or "/Metadata" not in item or item is writer._root_object:
            continue
        try:
            details = item["/Metadata"].get_object()
            stays = isinstance(details, StreamObject) and not any(r.search(xmp_text(details)) for r in regexes)
        except Exception:  # can't be read: nor can it be said to be clean
            stays = False
        if not stays:
            del item["/Metadata"]


def _drop_annotations(page, areas):
    """Remove the comments, links and form fields on ``page`` that touch
    one of ``areas`` (and the pop-ups of removed comments); ``areas`` can
    also be a function that says whether one goes, from its box and itself.
    Returns ids of removed form widgets."""
    goes = areas if callable(areas) else lambda box, _annot: any(
        box[0] < a[2] and box[2] > a[0] and box[1] < a[3] and box[3] > a[1] for a in areas)
    annots = page.get("/Annots")
    annots = annots.get_object() if annots is not None else None
    if not isinstance(annots, ArrayObject):
        return set()
    gone, widgets, kept, broken = set(), set(), [], False
    for ref in annots:
        annot = ref.get_object() if ref is not None else None
        if not isinstance(annot, DictionaryObject):
            broken = True  # dangling or broken: nothing worth keeping
            continue
        try:
            x0, y0, x1, y1 = (float(v) for v in annot.get("/Rect", [0, 0, 0, 0]))
        except (TypeError, ValueError):
            x0 = y0 = x1 = y1 = 0.0
        box = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        if goes(box, annot):
            gone.add(getattr(ref, "idnum", id(annot)))
            if annot.get("/Subtype") == "/Widget":
                widgets.add(getattr(ref, "idnum", None))
            continue
        kept.append((ref, annot))
    if not gone and not broken:
        return set()
    result = ArrayObject()
    for ref, annot in kept:
        parent = annot.raw_get("/Parent") if "/Parent" in annot else None
        if annot.get("/Subtype") == "/Popup" and getattr(parent, "idnum", None) in gone:
            continue
        popup = annot.raw_get("/Popup") if "/Popup" in annot else None
        if getattr(popup, "idnum", None) in gone:
            del annot["/Popup"]
        result.append(ref)
    page[NameObject("/Annots")] = result
    return widgets - {None}


def _scrub_outline(writer, regexes):
    """Black out the searched words in bookmark titles, which would give
    them away otherwise. Returns how many titles changed."""
    outlines = writer._root_object.get("/Outlines")
    if outlines is None or not regexes:
        return 0
    changed = 0
    pending = [outlines.get_object()]
    seen = set()
    while pending:
        node = pending.pop()
        if not isinstance(node, DictionaryObject) or id(node) in seen:
            continue
        seen.add(id(node))
        title = node.get("/Title")
        if title is not None:
            new = str(title)
            for regex in regexes:
                new = regex.sub(BLACKED, new)
            if new != str(title):
                node[NameObject("/Title")] = TextStringObject(new)
                changed += 1
        for key in ("/First", "/Next"):
            if node.get(key) is not None:
                pending.append(node[key].get_object())
    return changed


def _says(value, regexes):
    return any(regex.search(str(value)) for regex in regexes)


def _clean_details(writer, regexes):
    info = writer._info.get_object() if writer._info is not None else {}
    for key in list(info):
        value = info[key]
        new = blacked(value, regexes)
        if new == str(value) or files_own(value):
            continue
        if new:
            info[NameObject(key)] = TextStringObject(new)
        else:
            del info[key]
    root = writer._root_object
    stream = root["/Metadata"].get_object() if "/Metadata" in root else None
    if stream is None or not _says(xmp_text(stream), regexes):
        return
    source, charset = _xmp_source(stream)
    new = DecodedStreamObject()
    new[NameObject("/Type")], new[NameObject("/Subtype")] = NameObject("/Metadata"), NameObject("/XML")
    new.set_data(_map_xmp(source, lambda text: blacked(text, regexes)).encode(charset))
    if _says(xmp_text(new), regexes):  # (said across two of its parts)
        del root["/Metadata"]
    else:
        root[NameObject("/Metadata")] = writer._add_object(new)


def _clean_fields(writer, regexes):
    from pdfmanager import risks
    from pdfmanager.forms import _base, data

    form = writer._root_object.get("/AcroForm")
    if form is None:
        return
    shown = {}  # what each field shows on the pages
    for _page, _index, widget, field in _base._widgets(writer.pages):
        shown.setdefault(id(field), []).append(widget)
    for field in risks._walk(form.get_object().get("/Fields"), "/Kids"):
        if "/TU" in field and _says(field["/TU"], regexes):
            new = blacked(field["/TU"], regexes)
            if new:
                field[NameObject("/TU")] = TextStringObject(new)
            else:
                del field["/TU"]
        value = field["/V"].get_object() if "/V" in field else None
        for key in ("/DV", "/RV"):
            if key in field and _says(field[key].get_object(), regexes):
                del field[key]
        if value is None or not _says(value, regexes):
            continue
        if "/RV" in field:
            del field["/RV"]
        if isinstance(value, DictionaryObject):  # a signature: after blacking out it doesn't hold any more anyhow
            del field["/V"]
            for widget in shown.get(id(field), ()):
                if "/AP" in widget:
                    del widget["/AP"]
            continue
        kind = _base._kind(field)
        if kind in ("checkbox", "radio"):  # (the name of a tick, in the form's own making)
            continue
        new = [text for text in (blacked(v, regexes, IN_FIELDS) for v in value) if text] if isinstance(value, ArrayObject) \
            else blacked(value, regexes, IN_FIELDS)
        data._set_field_value(writer, field, shown.get(id(field), []), kind, new)


def _clean_comments(writer, regexes):
    def goes(_box, annot):
        kind = annot.get("/Subtype")
        if kind == "/Link":
            return any(_says(text, regexes) for text in addresses(annot))
        return kind in DRAWN and any(_says(annot[key].get_object(), regexes)
                                     for key in ("/Contents", "/RC", "/Subj") if key in annot)

    for page in writer.pages:
        _drop_annotations(page, goes)
        annots = page.get("/Annots")
        for ref in annots.get_object() if annots is not None else ():
            annot = ref.get_object()
            if not isinstance(annot, DictionaryObject) or annot.get("/Subtype") in ("/Widget", "/Link"):
                continue
            if "/RC" in annot and _says(annot["/RC"].get_object(), regexes):  # (/Contents says the same, plain)
                del annot["/RC"]
            for key in ("/Contents", "/Subj", "/T"):
                if key in annot and _says(annot[key].get_object(), regexes):
                    new = blacked(annot[key].get_object(), regexes)
                    if new or key == "/Contents":
                        annot[NameObject(key)] = TextStringObject(new)
                    else:
                        del annot[key]


def _clean_spoken(writer, regexes):
    for item in writer._objects:
        if isinstance(item, DictionaryObject) and not isinstance(item, StreamObject):
            for key in SPOKEN:
                if key in item and _says(item[key], regexes):
                    del item[key]


def clean(writer, regexes, files=()):
    """Take the words out of the places in ``writer`` that no page shows, and
    the attached files named ``files`` with them."""
    from pdfmanager import risks

    _clean_details(writer, regexes)
    _drop_details_of_parts(writer, regexes)
    _scrub_outline(writer, regexes)
    _clean_fields(writer, regexes)
    _clean_comments(writer, regexes)
    _clean_spoken(writer, regexes)
    if files:
        risks.drop_attached(writer, lambda name: name in files)
