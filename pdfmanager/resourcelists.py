# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The lists of what pages draw (/Resources), when something is taken out of a file.

Some programs give all pages one and the same list. A picture taken off one
page would then stay in the file: on the list of the others, where nobody sees
it and any program that collects pictures finds it.
"""

import re

import pikepdf

_KIND_OF = {b"Do": "/XObject", b"scn": "/Pattern", b"SCN": "/Pattern", b"gs": "/ExtGState"}
KINDS = ("/XObject", "/Pattern", "/ExtGState")
_NAME = re.compile(rb"/([^\x00\t\n\x0c\r ()<>\[\]{}/%]+)")
_SHOWN = re.compile(_NAME.pattern + rb"[\x00\t\n\x0c\r ]+(Do|scn|SCN|gs)(?![^\x00\t\n\x0c\r ()<>\[\]{}/%])")


def _entries(resources):
    """(kind, name, value) of what a list holds that can hold a picture or words."""
    if not isinstance(resources, pikepdf.Dictionary):
        return
    for kind in KINDS:
        listed = resources.get(kind)
        if isinstance(listed, pikepdf.Dictionary):
            for name, value in listed.items():
                if kind == "/ExtGState":
                    if _mask(value) is None:
                        continue  # (a line width and the like)
                elif not isinstance(value, pikepdf.Stream):
                    continue
                yield kind, name, value


def _mask(gstate):
    """The drawing that serves as a soft mask in a graphics state, or None."""
    mask = gstate.get("/SMask") if isinstance(gstate, pikepdf.Dictionary) else None
    group = mask.get("/G") if isinstance(mask, pikepdf.Dictionary) else None
    return group if isinstance(group, pikepdf.Stream) else None


def _drawing(kind, value):
    return _mask(value) if kind == "/ExtGState" else value


def _content(holder):
    """The content of a page, form or pattern, or of the letters of a font."""
    if "/CharProcs" in holder:
        return b"\n".join(proc.read_bytes() for proc in holder.CharProcs.values() if isinstance(proc, pikepdf.Stream))
    if isinstance(holder, pikepdf.Stream):
        return holder.read_bytes()
    parts = holder.get("/Contents")
    parts = list(parts) if isinstance(parts, pikepdf.Array) else [parts]
    return b"\n".join(part.read_bytes() for part in parts if isinstance(part, pikepdf.Stream))


def _drawn(contents, names):
    """Those of ``names`` ({(kind, name)}) that one of the contents uses."""
    used, open_ = set(), set()
    for data in contents:
        kinds = {(_KIND_OF[op], "/" + name.decode("latin-1")) for name, op in _SHOWN.findall(data)}
        used |= kinds & names
        said = {"/" + name.decode("latin-1") for name in _NAME.findall(data)}
        odd = any("#" in name for name in said)
        open_ |= {(kind, name) for kind, name in names if name in said or odd or not name.isascii()}
    open_ -= used
    if open_:  # (written in another way, perhaps)
        for data in contents:
            for ins in _parsed(data):
                if not isinstance(ins, pikepdf.ContentStreamInlineImage) and len(ins.operands) \
                        and isinstance(ins.operands[-1], pikepdf.Name):
                    used.add((_KIND_OF.get(str(ins.operator).encode()), str(ins.operands[-1])))
    return used & names


def _parsed(data):
    with pikepdf.new() as pdf:
        return pikepdf.parse_content_stream(pdf.make_stream(data))


def _list_of(page):
    """The list of a page, its own or that of the part of the document it is in."""
    node = page
    for _ in range(64):
        if node is None:
            return None
        if "/Resources" in node:
            return node.Resources
        node = node.get("/Parent")
    return None


def on_lists_of(pdf, numbers):
    """The pictures, forms, patterns and masks on the lists of the pages
    ``numbers`` (0-based), and on the lists of those: their object numbers."""
    found, ahead = set(), [_list_of(pdf.pages[n].obj) for n in numbers]
    while ahead:
        for kind, _name, value in _entries(ahead.pop()):
            drawing = _drawing(kind, value)
            if drawing.objgen not in found:
                found.add(drawing.objgen)
                ahead.append(drawing.get("/Resources"))
    return found


def only_drawn(pdf, theirs, gone=()):
    """Leave on every list that has something of ``theirs`` (on_lists_of,
    before a page was changed) only what is drawn with that list. Nothing
    looks different. What is ``gone`` from a page (object numbers) and
    drawn nowhere else is emptied: whatever leads there finds nothing.
    Returns whether anything was changed."""
    if not theirs:
        return False
    lists = _Lists(theirs)
    pages = [page.obj for page in pdf.pages]
    numbers = {page.objgen for page in pages}
    changed = _own_lists(pdf, pages, lists)
    others = [thing for thing in pdf.objects if isinstance(thing, (pikepdf.Dictionary, pikepdf.Stream))
              and "/Resources" in thing and thing.objgen not in numbers and thing.get("/Type") not in ("/Pages", "/Page")]
    for holder in (*pages, *others):
        resources = holder.get("/Resources")
        listed, rest, matters = lists.of(resources)
        if not matters:
            continue
        try:
            used = _used(holder, resources, listed)
        except (pikepdf.PdfError, ValueError, TypeError):
            continue  # it can't be read: nothing is known
        if len(used) < len(listed):
            own = pikepdf.Dictionary({k: v for k, v in resources.items()})
            for kind in {kind for kind, _ in listed}:
                own[kind] = pikepdf.Dictionary({**rest.get(kind, {}), **{n: v for (k, n), v in listed.items() if k == kind and (k, n) in used}})
            holder.Resources = own
            changed = True
    if gone:
        _empty(pdf, set(gone) - _shown(pages))
    return changed


class _Lists:
    """What is on each list, looked up once: many pages can have the same."""

    def __init__(self, theirs):
        self.theirs, self.known = theirs, {}

    def of(self, resources):
        """({(kind, name): what is drawn by it}, {kind: {name: what else is
        there}}, whether anything of ``theirs`` is on this list)."""
        key = resources.objgen if isinstance(resources, pikepdf.Dictionary) and resources.is_indirect else None
        if key not in self.known or key is None:
            listed = {(kind, name): value for kind, name, value in _entries(resources)}
            rest = {kind: {n: v for n, v in resources[kind].items() if (kind, n) not in listed} for kind in {k for k, _ in listed}}
            matters = any(_drawing(kind, value).objgen in self.theirs for (kind, _), value in listed.items())
            self.known[key] = listed, rest, matters
        return self.known[key]


def _used(holder, resources, listed):
    """Those on the list ``resources`` that ``holder`` draws, or something it
    draws that has no list of its own and goes by this one."""
    contents, used = [_content(holder), *(_content(look) for look in _looks(holder) if "/Resources" not in look)], set()
    fonts = resources.get("/Font")
    for font in fonts.values() if isinstance(fonts, pikepdf.Dictionary) else ():
        if isinstance(font, pikepdf.Dictionary) and font.get("/Subtype") == "/Type3" and "/Resources" not in font:
            contents.append(_content(font))
    while contents:
        new = _drawn(contents, listed.keys() - used)
        used |= new
        drawings = [_drawing(kind, listed[kind, name]) for kind, name in new]
        contents = [_content(drawing) for drawing in drawings
                    if "/Resources" not in drawing and drawing.get("/Subtype") != "/Image"]
    return used


def _looks(page):
    """The drawings of the comments and form fields of a page."""
    annots = page.get("/Annots")
    for annot in annots if isinstance(annots, pikepdf.Array) else ():
        looks = annot.get("/AP") if isinstance(annot, pikepdf.Dictionary) else None
        for look in looks.values() if isinstance(looks, pikepdf.Dictionary) else ():
            if isinstance(look, pikepdf.Stream):
                yield look
            elif isinstance(look, pikepdf.Dictionary):
                yield from (one for one in look.values() if isinstance(one, pikepdf.Stream))


def _shown(pages):
    """The object numbers of all that the pages can draw, by their lists as they are now."""
    shown, ahead, lists = set(), [], set()
    for page in pages:
        ahead.append(page.get("/Resources"))
        for look in _looks(page):
            shown.add(look.objgen)
            ahead.append(look.get("/Resources"))
    while ahead:
        resources = ahead.pop()
        if not isinstance(resources, pikepdf.Dictionary) or resources.is_indirect and resources.objgen in lists:
            continue
        lists.add(resources.objgen)
        fonts = resources.get("/Font")
        ahead += [font.get("/Resources") for font in (fonts.values() if isinstance(fonts, pikepdf.Dictionary) else ())
                  if isinstance(font, pikepdf.Dictionary) and font.get("/Subtype") == "/Type3"]
        for kind, _name, value in _entries(resources):
            drawing = _drawing(kind, value)
            if drawing.objgen not in shown:
                shown.add(drawing.objgen)
                ahead.append(drawing.get("/Resources"))
    return shown


def _empty(pdf, numbers):
    for number in numbers:
        thing = pdf.get_object(number)
        if isinstance(thing, pikepdf.Stream):
            for key in [key for key in thing.keys() if key not in ("/Type", "/Subtype", "/Length")]:
                del thing[key]
            thing.write(b"")


def _own_lists(pdf, pages, lists):
    """Pages that go by the list of the part of the document they are in get
    it as their own, when it matters; there it goes."""
    nodes, changed = {}, False
    for page in pages:
        if "/Resources" in page:
            continue
        node = page.get("/Parent")
        for _ in range(64):
            if node is None or "/Resources" in node:
                break
            node = node.get("/Parent")
        if node is None or "/Resources" not in node:
            continue
        if node.objgen not in nodes:
            nodes[node.objgen] = node, pdf.make_indirect(node.Resources), lists.of(node.Resources)[2]
        if nodes[node.objgen][2]:
            page.Resources = nodes[node.objgen][1]
            changed = True
    for node, _resources, matters in nodes.values():
        if matters:
            del node["/Resources"]
    return changed
