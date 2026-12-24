# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Copying some of a PDF's pages without what belongs to the pages left out."""

import logging
import re

from pypdf.generic import (
    ArrayObject, DictionaryObject, IndirectObject, NameObject, StreamObject,
)

# The lists of a page's /Resources that can hold something to see or read.
LISTS = ("/XObject", "/Pattern", "/ExtGState", "/Font", "/Shading", "/Properties")
_NAME = re.compile(rb"/([^\x00\t\n\f\r ()<>\[\]{}/%]+)")
_CODE = re.compile(rb"#([0-9A-Fa-f]{2})")


def append_pages(writer, reader, indices=None, **more):
    """``writer.append(reader, pages=indices, **more)``, but

    - a picture (or form, pattern, font...) that only a page left out shows
      isn't copied. Many PDFs have one list of pictures for all pages, and
      with it "Delete pages" would leave a deleted page's picture in the file;
    - an article (a reading path over several pages) whose parts don't lead
      to each other is left out instead of stopping everything."""
    indices = list(range(len(reader.pages))) if indices is None else list(indices)
    if not _articles_hold(reader, indices):
        more["excluded_fields"] = [*(more.get("excluded_fields") or ()), "/B"]
    before = len(writer.pages)
    writer.append(reader, pages=indices, **more)
    for number in _with_more_than_their_own(reader, indices):
        _keep_what_is_drawn(writer, writer.pages[before + number])


def _is_dict(item):
    return isinstance(item, DictionaryObject)


def _look(holder, key):
    """``holder[key]``, or None."""
    value = holder.get(key) if _is_dict(holder) else None
    return value.get_object() if value is not None else None


def _articles_hold(reader, indices):
    """Whether every article with a part on these pages can be followed from
    its first part around to it again, over at least one of these pages."""
    kept = {reader.pages[i].indirect_reference.idnum for i in indices
            if reader.pages[i].indirect_reference is not None}
    known = {}
    for i in indices:
        parts = _look(reader.pages[i], "/B")
        if parts is None:
            continue
        if not isinstance(parts, ArrayObject):
            return False
        for part in parts:
            thread = _look(part.get_object(), "/T")
            if thread is None:  # (pypdf leaves that one out)
                continue
            if id(thread) not in known:
                known[id(thread)] = _article_holds(thread, kept)
            if not known[id(thread)]:
                return False
    return True


def _article_holds(thread, kept):
    first = at = _look(thread, "/F")
    seen, on_kept = set(), False
    while _is_dict(at) and "/R" in at and id(at) not in seen:
        seen.add(id(at))
        page = at.raw_get("/P") if "/P" in at else None
        on_kept |= isinstance(page, IndirectObject) and page.idnum in kept
        at = _look(at, "/N")
        if at is first:
            return on_kept
    return False


def _lists(page):
    """The page's lists: [(kind, dictionary)]."""
    resources = _look(page, "/Resources")
    found = ((kind, _look(resources, kind)) for kind in LISTS)
    return [(kind, listed) for kind, listed in found if _is_dict(listed) and listed]


def _with_more_than_their_own(reader, indices):
    """Which of the pages ``indices`` (by their place in it) list something
    that a page left out lists as well."""
    kept = set(indices)
    if len(kept) >= len(reader.pages):
        return
    outside = set()  # what the pages left out list
    seen = set()  # (lists shared by many pages are looked at once)
    for i, page in enumerate(reader.pages):
        if i not in kept:
            for _, listed in _lists(page):
                if id(listed) not in seen:
                    seen.add(id(listed))
                    outside.update(_key(value) for value in listed.values())
    known = {}
    for number, i in enumerate(indices):
        for _, listed in _lists(reader.pages[i]):
            if id(listed) not in known:
                known[id(listed)] = any(_key(value) in outside for value in listed.values())
            if known[id(listed)]:
                yield number
                break


def _key(value):
    return value.idnum if isinstance(value, IndirectObject) else -id(value)


def _keep_what_is_drawn(writer, page):
    """Give ``page`` lists of its own, with only what it draws with."""
    try:
        used = _names_drawn(page)
    except Exception as exc:  # instructions that can't be read: what they use can't be told
        logging.getLogger("zpdf").debug("pagecopy: %s", exc)
        return
    resources = DictionaryObject(page["/Resources"].get_object().items())
    for kind, listed in _lists(page):
        own = DictionaryObject((key, listed.raw_get(key)) for key in listed if key in used)
        resources[NameObject(kind)] = own
    page[NameObject("/Resources")] = writer._add_object(resources)


def _names_drawn(page):
    """The names ("/Im1") the page's instructions use. One too many (it
    could stand in a text) does no harm."""
    lists = dict(_lists(page))
    contents = page.get_contents()
    ahead = [contents] if contents is not None else []
    for note in _look(page, "/Annots") or []:
        for look in (_look(_look(note.get_object(), "/AP"), key) for key in ("/N", "/R", "/D")):
            ahead += _without_lists([look, *(look.values() if _is_dict(look) else ())])
    used, followed = set(), set()
    while ahead:
        for raw in set(_NAME.findall(ahead.pop().get_data())):
            plain = _CODE.sub(lambda m: bytes([int(m[1], 16)]), raw)
            for charset in ("utf-8", "gbk", "latin1"):  # (as pypdf reads names)
                used.add("/" + plain.decode(charset, "ignore"))
        # Forms, patterns, soft masks and drawn letters without lists of
        # their own use the page's.
        for name in used - followed:
            followed.add(name)
            for kind in ("/XObject", "/Pattern"):
                ahead += _without_lists([_look(lists.get(kind), name)])
            ahead += _without_lists([_look(_look(_look(lists.get("/ExtGState"), name), "/SMask"), "/G")])
            font = _look(lists.get("/Font"), name)
            if _is_dict(font) and "/Resources" not in font:
                ahead += _without_lists((_look(font, "/CharProcs") or {}).values())
    return used


def _without_lists(items):
    """The drawn ones of ``items`` that have no /Resources."""
    found = [item.get_object() for item in items if item is not None]
    return [item for item in found if isinstance(item, StreamObject) and "/Resources" not in item
            and item.get("/Subtype") != "/Image"]
