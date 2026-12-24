# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What belongs to pages but is kept with the document, for a document made
of pages of others (Delete pages, Extract, Split, Merge, the reader's page
tools). pypdf's ``append`` brings bookmarks, form fields and links; this
brings the rest:

- the list of layers: without it, layers that are off would show;
- the tags for screen readers, as far as they are about the pages taken;
- the pages' own numbers (i, ii, 1, 2...), which are printed on them too;
- the language, how the document opens, its XMP details and, when it stays
  the same document, attached files and scripts.
"""

import contextlib

from pypdf.errors import PyPdfError
from pypdf.generic import (ArrayObject, BooleanObject, DictionaryObject, IndirectObject, NameObject, NullObject,
                           NumberObject, TextStringObject)


def carry_over(writer, order, main=None):
    """Complete ``writer``, whose pages are ``order``: [(the reader a page is
    from, its 0-based number there)]. ``main``: the reader whose document
    goes on as this one (pages were deleted, added or moved in it)."""
    readers = list({id(reader): reader for reader, _ in order}.values())
    steps = [lambda: _layers(writer, readers), lambda: _tags(writer, order, readers)]
    if main is not None or len(readers) == 1:
        steps += [lambda: _details(writer, main or readers[0], main is not None),
                  lambda: number_pages(writer, order, main or readers[0])]
    else:
        steps.append(lambda: _language(writer, readers))
    for step in steps:
        # (Damaged entries in a document that otherwise works: go on without them.)
        with contextlib.suppress(PyPdfError, AttributeError, KeyError, TypeError, ValueError, IndexError, RecursionError):
            step()


def _root(reader):
    return reader.root_object


def _get(holder, key, kind=DictionaryObject):
    """``holder[key]`` when it is a ``kind``, or an empty one."""
    value = holder.get(key) if isinstance(holder, DictionaryObject) else None
    value = value.get_object() if value is not None else None
    return value if isinstance(value, kind) else kind()


def _new(writer, reader):
    """What finds the copy in ``writer`` of an object of ``reader`` that is
    there already, by its reference; None when it isn't."""
    known = writer._id_translated.get(id(reader), {})

    def find(ref):
        if not isinstance(ref, IndirectObject):
            return None
        number = known.get((ref.idnum, ref.generation)) or known.get(ref.idnum)  # (pypdf before 7.4: the latter)
        return IndirectObject(number, 0, writer) if number else None

    return find


def _names(**entries):
    return DictionaryObject({NameObject("/" + key): value for key, value in entries.items()})


# -- layers ---------------------------------------------------------------------------------------------------

def keep_layers(writer, source, *copies):
    """The layers of ``source`` (a reader or writer), whose pages were merged
    into those of ``writer``. Pages of ``copies`` of it were too: what is on
    a layer there goes on the same layer."""
    with contextlib.suppress(PyPdfError, AttributeError, KeyError, TypeError, ValueError, IndexError, RecursionError):
        _layers(writer, [source, *(copy for copy in copies if not _on_the_same_layers(writer, source, copy))])


def _on_the_same_layers(writer, source, copy):
    """Let what came into ``writer`` from ``copy`` use the layers of
    ``source``. Returns whether that is done for all of them."""
    layers, twins = (_get(_get(_root(doc), "/OCProperties"), "/OCGs", ArrayObject) for doc in (source, copy))
    known, new, instead = _new(writer, source), _new(writer, copy), {}
    if len(layers) != len(twins):
        return False
    for layer, twin in zip(layers, twins):
        if new(twin) is None:
            continue
        if known(layer) is None or _get(layer.get_object(), "/Name", str) != _get(twin.get_object(), "/Name", str):
            return False
        instead[new(twin).idnum] = known(layer)
    ahead = list(writer._objects) if instead else []
    while ahead:
        holder = ahead.pop()
        if isinstance(holder, DictionaryObject):
            items = [(key, holder.raw_get(key)) for key in holder]
        elif isinstance(holder, ArrayObject):
            items = list(enumerate(list.__iter__(holder)))
        else:
            continue
        for key, value in items:
            if not isinstance(value, IndirectObject):
                ahead.append(value)
            elif value.idnum in instead:
                holder[key] = instead[value.idnum]
    return True


def _layers(writer, readers):
    layers, hidden, shown, order = ArrayObject(), ArrayObject(), ArrayObject(), ArrayObject()
    locked, groups, uses = ArrayObject(), ArrayObject(), ArrayObject()
    own = None
    for reader in readers:
        props = _get(_root(reader), "/OCProperties")
        new, how = _new(writer, reader), _get(props, "/D")
        on = {ref.idnum for ref in _get(how, "/ON", ArrayObject) if isinstance(ref, IndirectObject)}
        off = {ref.idnum for ref in _get(how, "/OFF", ArrayObject) if isinstance(ref, IndirectObject)}
        closed = how.get("/BaseState") == "/OFF"
        for ref in _get(props, "/OCGs", ArrayObject):
            if new(ref) is not None:
                layers.append(new(ref))
                (hidden if ref.idnum in off or (closed and ref.idnum not in on) else shown).append(new(ref))
        order += _only(_get(how, "/Order", ArrayObject), new)
        locked += _only(_get(how, "/Locked", ArrayObject), new)
        groups += ArrayObject(g for g in _only(_get(how, "/RBGroups", ArrayObject), new) if g)
        for use in _get(how, "/AS", ArrayObject):
            use = use.get_object()
            about = _only(_get(use, "/OCGs", ArrayObject), new)
            if about:
                uses.append(DictionaryObject({**{k: v for k, v in use.items() if k != "/OCGs"}, NameObject("/OCGs"): about}))
        own = how if own is None else own
    if not layers:
        return
    config = DictionaryObject({NameObject(key): own[key] for key in ("/Name", "/Creator", "/ListMode")
                               if len(readers) == 1 and key in own})
    for key, value in (("/ON", shown), ("/OFF", hidden), ("/Order", order), ("/Locked", locked), ("/RBGroups", groups),
                       ("/AS", uses)):
        if value:
            config[NameObject(key)] = value
    writer._root_object[NameObject("/OCProperties")] = _names(OCGs=layers, D=config)


def _only(items, new):
    """An array of layers (with names and arrays of layers in it) with only those that are there."""
    kept = ArrayObject()
    for item in items:
        if isinstance(item, IndirectObject) and not isinstance(item.get_object(), ArrayObject):
            if new(item) is not None:
                kept.append(new(item))
            continue
        item = item.get_object()
        if not isinstance(item, ArrayObject):
            kept.append(item)  # the name of the group that it begins
        else:
            inner = _only(item, new)
            if any(not isinstance(one, TextStringObject) for one in inner):
                kept.append(inner)
    return kept


# -- tags -----------------------------------------------------------------------------------------------------

class _Tag:
    __slots__ = ("item", "parent", "page", "kids", "says")

    def __init__(self, item, parent, page):
        self.item, self.parent, self.page = item, parent, page  # its page: a number of an object, or None
        self.kids = []     # (kind, page, what): a mark's number, a part (dictionary) or the place of a tag in the list
        self.says = False  # whether there is anything on a page in it


def _read_tags(reader):
    """All tags of a document, each after the one it is in (kept with the reader: Split asks many times)."""
    tags = getattr(reader, "_zpdf_tags", None)
    if tags is not None:
        return tags
    tags, seen = [], set()

    def number(item, page):
        ref = item.raw_get("/Pg") if "/Pg" in item else None
        return ref.idnum if isinstance(ref, IndirectObject) else page

    def kids_of(item):
        kids = item.get("/K")
        kids = kids.get_object() if kids is not None else None
        return kids if isinstance(kids, ArrayObject) else [] if kids is None else [item.raw_get("/K")]

    top = _get(_root(reader), "/StructTreeRoot")
    ahead = [(kid, None, None) for kid in reversed(kids_of(top))]
    while ahead:
        kid, parent, page = ahead.pop()
        item = kid.get_object() if kid is not None else None
        above = tags[parent] if parent is not None else None
        if isinstance(item, DictionaryObject) and item.get("/Type") not in ("/MCR", "/OBJR"):
            if id(item) in seen:
                continue
            seen.add(id(item))
            tags.append(_Tag(item, parent, number(item, page)))
            if above is not None:
                above.kids.append(("tag", None, len(tags) - 1))
            ahead += [(one, len(tags) - 1, tags[-1].page) for one in reversed(kids_of(item))]
        elif above is not None:
            if isinstance(item, DictionaryObject):
                above.kids.append(("part", number(item, page), item))
            elif isinstance(item, int):
                above.kids.append(("mark", page, int(item)))
            else:
                continue
            while above is not None and not above.says:
                above.says = True
                above = tags[above.parent] if above.parent is not None else None
    reader._zpdf_tags = tags
    reader._zpdf_empty_tags = [place for place, tag in enumerate(tags) if not tag.says]
    reader._zpdf_tags_on = pages = {}
    for place, tag in enumerate(tags):
        for kind, page, _ in tag.kids:
            if kind != "tag" and place not in pages.setdefault(page, []):
                pages[page].append(place)
    return tags


def _tags(writer, order, readers):
    top, ids = None, {}
    numbers = []  # the tags that a page's marks (a list), a picture or a comment with that number have
    for thing in writer._objects:  # the numbers they had
        if isinstance(thing, DictionaryObject):
            for key in ("/StructParents", "/StructParent"):
                if key in thing:
                    del thing[key]
    pages = {id(reader): {} for reader in readers}  # {the page object's number there: the pages here}
    for page, (reader, number) in zip(writer.pages, order):
        pages[id(reader)].setdefault(reader.pages[number].indirect_reference.idnum, []).append(page)
    for reader in readers:
        kept, new = pages[id(reader)], _new(writer, reader)
        tags = _read_tags(reader)
        wanted = set()
        for page in kept:
            for place in reader._zpdf_tags_on.get(page, ()):
                while place is not None and place not in wanted:
                    wanted.add(place)
                    place = tags[place].parent
        if not wanted:
            continue
        for place in reader._zpdf_empty_tags:  # one with nothing in it (an empty cell) goes with its row
            tag = tags[place]
            if tag.parent in wanted and ("/Pg" not in tag.item or tag.page in kept):
                wanted.add(place)
        if top is None:
            top = writer._add_object(_names(Type=NameObject("/StructTreeRoot"), K=ArrayObject()))
        rename = _roles(writer, top.get_object(), _get(_root(reader), "/StructTreeRoot"))
        made = {place: writer._add_object(DictionaryObject()) for place in sorted(wanted)}
        about = {}  # {("page" or "part", which): {mark: tag}} and {("one", which): tag}
        for place, ref in made.items():
            tag, item = tags[place], ref.get_object()
            for key in tag.item:
                if key not in ("/P", "/K", "/Pg", "/Ref"):
                    item[NameObject(key)] = tag.item.raw_get(key).clone(writer)
            if item.get("/S") in rename:
                item[NameObject("/S")] = rename[item["/S"]]
            if "/ID" in item:
                ids.setdefault(item["/ID"], ref)
            item[NameObject("/P")] = made.get(tag.parent, top)
            if tag.parent is None:
                top.get_object()["/K"].append(ref)
            if "/Pg" in tag.item and tag.page in kept:
                item[NameObject("/Pg")] = kept[tag.page][0].indirect_reference
            item[NameObject("/K")] = kids = ArrayObject()
            for kind, page, what in tag.kids:
                if kind == "tag":
                    if what in made:
                        kids.append(made[what])
                elif page in kept and kind == "mark":
                    kids.append(NumberObject(what))
                    about.setdefault(("page", page), {})[what] = ref
                elif page in kept:
                    part = _part(what, kept[page][0], new)
                    if part is None:
                        continue
                    kids.append(part)
                    if "/Obj" in part:
                        about["one", part.raw_get("/Obj").idnum] = ref
                    else:
                        where = ("part", part.raw_get("/Stm").idnum) if "/Stm" in part else ("page", page)
                        about.setdefault(where, {})[int(part.get("/MCID", 0))] = ref
        for (kind, which), tagged in about.items():
            for holder in kept[which] if kind == "page" else [writer._objects[which - 1]]:
                holder[NameObject("/StructParent" if kind == "one" else "/StructParents")] = NumberObject(len(numbers))
            numbers.append(tagged if kind == "one" else writer._add_object(ArrayObject(
                tagged.get(mark) or NullObject() for mark in range(max(tagged) + 1))))
    if top is None:
        return
    root = top.get_object()
    root[NameObject("/ParentTree")] = writer._add_object(_names(
        Nums=ArrayObject(x for number, value in enumerate(numbers) for x in (NumberObject(number), value))))
    root[NameObject("/ParentTreeNextKey")] = NumberObject(len(numbers))
    if ids:
        root[NameObject("/IDTree")] = writer._add_object(_names(
            Names=ArrayObject(x for name in sorted(ids, key=_bytes) for x in (name, ids[name])),
            Limits=ArrayObject([min(ids, key=_bytes), max(ids, key=_bytes)])))
    writer._root_object[NameObject("/StructTreeRoot")] = top
    writer._root_object[NameObject("/MarkInfo")] = _names(Marked=BooleanObject(True))


def _bytes(text):
    return bytes(getattr(text, "original_bytes", text))


def _part(what, page, new):
    """A tag's part (/MCR, /OBJR) for this document; None when what it is about isn't there."""
    part = DictionaryObject({NameObject(k): what.raw_get(k) for k in ("/Type", "/MCID") if k in what})
    part[NameObject("/Pg")] = page.indirect_reference
    for key in ("/Obj", "/Stm"):
        if key in what:
            thing = new(what.raw_get(key))
            if thing is None:
                return None
            part[NameObject(key)] = thing
    return part


def _roles(writer, root, old):
    """Take over what a document's own kinds of tags stand for. Returns
    {kind: another name for it} for those another document uses otherwise."""
    rename = {}
    for key in ("/RoleMap", "/ClassMap"):
        for name, value in _get(old, key).items():
            table = root.setdefault(NameObject(key), DictionaryObject())
            if name not in table:
                table[NameObject(name)] = _get(old, key).raw_get(name).clone(writer)
            elif key == "/RoleMap" and table[name] != value:
                n = 2
                while f"{name}-{n}" in table and table[f"{name}-{n}"] != value:
                    n += 1
                rename[name] = NameObject(f"{name}-{n}")
                table[rename[name]] = NameObject(value)
    if "/Namespaces" in old:
        spaces = root.setdefault(NameObject("/Namespaces"), ArrayObject())
        spaces.extend(space.clone(writer) for space in _get(old, "/Namespaces", ArrayObject))
    return rename


# -- the rest -------------------------------------------------------------------------------------------------

def _language(writer, readers):
    """The language of documents put together, when it is the same."""
    said = {str(_root(reader).get("/Lang", "")) for reader in readers}
    if len(said) == 1 and said != {""}:
        writer._root_object[NameObject("/Lang")] = TextStringObject(said.pop())


def _details(writer, main, whole):
    old, root = _root(main), writer._root_object
    for key in ("/Lang", "/ViewerPreferences", "/PageLayout", "/OutputIntents", "/Metadata"):
        if key in old and key not in root:
            root[NameObject(key)] = old.raw_get(key).clone(writer)
    names, kept = _get(old, "/Names"), _get(root, "/Names")
    if whole:
        for key in ("/EmbeddedFiles", "/JavaScript"):
            if key in names and key not in kept:
                kept[NameObject(key)] = names.raw_get(key).clone(writer)
        if kept and "/Names" not in root:
            root[NameObject("/Names")] = writer._add_object(kept)
        if "/AF" in old and "/AF" not in root:
            root[NameObject("/AF")] = old.raw_get("/AF").clone(writer)
        opens = _get(old, "/OpenAction")
        place = _get(opens, "/D", ArrayObject) if opens.get("/S") == "/GoTo" else _get(old, "/OpenAction", ArrayObject)
        page = _new(writer, main)(place[0]) if place else None
        if page is not None and any(page == here.indirect_reference for here in writer.pages):
            root[NameObject("/OpenAction")] = ArrayObject([page, *place[1:]])
        elif opens.get("/S") == "/JavaScript" and "/Next" not in opens:
            root[NameObject("/OpenAction")] = old.raw_get("/OpenAction").clone(writer)
    needs = {"/UseOutlines": "/Outlines", "/UseOC": "/OCProperties"}.get(old.get("/PageMode"))
    if needs in root or (old.get("/PageMode") == "/UseAttachments" and "/EmbeddedFiles" in kept):
        root[NameObject("/PageMode")] = NameObject(old["/PageMode"])


def _numbering(reader):
    """The number of each page of a document that numbers them itself: [(style, prefix, number)]."""
    ranges, ahead, seen = {}, [_get(_root(reader), "/PageLabels")], set()
    while ahead:
        node = ahead.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        nums = _get(node, "/Nums", ArrayObject)
        ranges.update({int(first): how.get_object() for first, how in zip(nums[0::2], nums[1::2])})
        ahead += [kid.get_object() for kid in _get(node, "/Kids", ArrayObject)]
    if not ranges:
        return []
    found, how, first = [], DictionaryObject(), 0
    for page in range(len(reader.pages)):
        if page in ranges:
            how, first = ranges[page], page
        found.append((how.get("/S"), str(how.get("/P", "")), int(how.get("/St", 1)) + page - first))
    return found


def number_pages(writer, order, main):
    """Keep the number each page has (and that is often printed on it).
    A page from elsewhere that comes after page 12 is 12a."""
    own = _numbering(main)
    if not own:
        return
    from pypdf.generic import create_string_object

    numbers, extra, before = [], 0, ""
    for reader, page in order:
        if reader is main:
            extra, now = 0, own[page]
            before = _said(*now)
        else:
            extra += 1
            now = (None, before + (chr(96 + extra) if extra <= 26 else f"-{extra}"), 1)
        numbers.append(now)
    ranges = ArrayObject()
    for page, (style, prefix, number) in enumerate(numbers):
        if page and style and numbers[page - 1] == (style, prefix, number - 1):
            continue
        how = DictionaryObject()
        if style:
            how[NameObject("/S")] = NameObject(style)
            if number != 1:
                how[NameObject("/St")] = NumberObject(number)
        if prefix:
            how[NameObject("/P")] = create_string_object(prefix)
        ranges += [NumberObject(page), how]
    writer._root_object[NameObject("/PageLabels")] = writer._add_object(_names(Nums=ranges))


def _said(style, prefix, number):
    """A page's number as it reads: "iv", "A-3"."""
    if style in ("/R", "/r"):
        text = ""
        for value, letters in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"),
                               (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
            text += letters * (number // value)
            number %= value
    elif style in ("/A", "/a"):
        text = chr(97 + (number - 1) % 26) * ((number - 1) // 26 + 1)
    else:
        text = str(number) if style else ""
    return prefix + (text.upper() if style in ("/R", "/A") else text)


# -- bookmarks ------------------------------------------------------------------------------------------------

def copy_bookmarks(writer, reader, page_of, say=None):
    """Give ``writer`` the bookmarks of ``reader``, for pages that are put
    together anew: ``page_of`` says on which page each of the reader's pages
    is now (0-based). ``say``: what makes the titles in another language from
    a list of them. Returns how many there are."""
    entries = []  # (title, page, the place of the one that it is under)

    def collect(items, under):
        last = under
        for item in items:
            if isinstance(item, list):
                collect(item, last)
                continue
            title = str(item.title or "").strip()
            page = page_of.get(reader.get_destination_page_number(item)) if title else None
            if page is None:
                last = under  # those under it go where it would have been
                continue
            last = len(entries)
            entries.append((title, page, under))

    with contextlib.suppress(PyPdfError, AttributeError, KeyError, TypeError, ValueError, IndexError, RecursionError):
        collect(reader.outline, None)
    if not entries:
        return 0
    titles = [title for title, _, _ in entries]
    made = []
    for title, (_, page, under) in zip(say(titles) if say else titles, entries):
        made.append(writer.add_outline_item(title=title, page_number=page,
                                            parent=made[under] if under is not None else None))
    return len(made)


def copy_title(writer, reader):
    """Title, author and the other details in the document's list of them."""
    with contextlib.suppress(PyPdfError, AttributeError, KeyError, TypeError, ValueError):
        writer.add_metadata({key: value for key, value in (reader.metadata or {}).items() if isinstance(value, str)})


def show_new_values(writer):
    """Have viewers draw the form fields again, whose values were changed."""
    form = writer._root_object.get("/AcroForm")
    if form is not None and isinstance(form.get_object(), DictionaryObject):
        form.get_object()[NameObject("/NeedAppearances")] = BooleanObject(True)
