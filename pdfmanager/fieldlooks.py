# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What a form field says and how it looks: its name, what it takes from the
fields above it, and the appearance of typed text that a file leaves to the
viewer to draw. (Its own module: forms, archive and core all need it.)"""

import logging

from pypdf.generic import DictionaryObject


def _walk_up(field):
    """``field``, its parent, grandparent... stopping at a loop (a damaged
    or crafted file can point a field at its own child)."""
    seen = set()
    while field is not None and len(seen) < 64:
        key = getattr(getattr(field, "indirect_reference", None), "idnum", None) or id(field)
        if key in seen:
            return
        seen.add(key)
        yield field
        field = field["/Parent"].get_object() if "/Parent" in field else None


def _field_of(widget):
    """The field a widget belongs to (a widget may be its own field)."""
    last = widget
    for field in _walk_up(widget):
        last = field
        if "/T" in field:
            return field
    return last


def _inherited(field, key, default=None):
    for ancestor in _walk_up(field):
        if key in ancestor:
            return ancestor[key]
    return default


def _qualified_name(field):
    parts = [str(f["/T"]) for f in _walk_up(field) if "/T" in f]
    return ".".join(reversed(parts))


def _appearance(annot):
    """The normal appearance stream of an annotation, or None."""
    ap = annot.get("/AP")
    if ap is None:
        return None
    ap_obj = ap.get_object()
    if not isinstance(ap_obj, DictionaryObject):
        return None
    normal = ap_obj.get("/N")
    if normal is None:
        return None
    normal = normal.get_object()
    if not isinstance(normal, DictionaryObject):
        return None
    if "/BBox" not in normal:  # a dictionary of states, e.g. a check box's /On and /Off
        state = annot.get("/AS")
        if state is None or state not in normal:
            return None
        sub = normal.get(state)
        normal = sub.get_object() if sub is not None else None
        if not isinstance(normal, DictionaryObject) or "/BBox" not in normal:
            return None
    return normal


def _text_values(reader, all_fields):
    """{field name: value} of the filled-in text fields, or with
    ``all_fields`` False only of those whose widget has nothing to draw."""
    values = {}
    for page in reader.pages:
        for ref in page.get("/Annots") or []:
            annot = ref.get_object()
            if not isinstance(annot, DictionaryObject) or annot.get("/Subtype") != "/Widget":
                continue
            value = _inherited(annot, "/V")
            if _inherited(annot, "/FT") == "/Tx" and value and (all_fields or _appearance(annot) is None):
                values[_qualified_name(_field_of(annot))] = value
    return values


def draw_typed_text(reader, writer):
    """Give the filled-in text fields of ``writer`` (a copy of the reader's
    document) an appearance; some programs only store the value and leave
    drawing it to the viewer. Fields that have one keep it: pypdf's
    replacement would lose the border, background and text placement the
    file's producer drew."""
    if "/AcroForm" not in writer._root_object:
        return
    try:
        acroform = writer._root_object["/AcroForm"].get_object()
        stale = bool(acroform.get("/NeedAppearances"))  # the viewer was to redraw them all
        writer.set_need_appearances_writer(False)
        values = _text_values(reader, all_fields=stale)
        if values:
            writer.update_page_form_field_values(None, values, auto_regenerate=False)
    except Exception as _exc:
        logging.getLogger("zpdf").debug("fieldlooks.draw_typed_text: %s", _exc)  # keep whatever appearances the file has
