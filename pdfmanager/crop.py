# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Crop pages to a frame drawn on them: rotation-aware coordinates, a choice
of pages, and, if asked for, what is cut off removed from the file.

Without that, only what pages show changes (their /CropBox): the rest is
still in the file, for anyone who looks for it or widens the frame again.
"""

import io
import tempfile
from pathlib import Path

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, RectangleObject

from pdfmanager import core, trimcontent
from pdfmanager.core.geometry import _visible_box

HIDDEN = 2 | 32  # the marks (/F) of a comment or form field that isn't seen on a page


class Cropped(list):
    """The numbers of the cropped pages; ``left``: {number: why something
    that was cut off is still in the file}, when it was to be removed."""

    def __init__(self, pages=(), left=None):
        super().__init__(pages)
        self.left = dict(left or {})


def visual_to_media_rect(visual_rect, media_box, rotation=0):
    """Map a visual-space rectangle ``(vx0, vy0, vx1, vy1)`` (bottom-left origin
    in the displayed/rotated orientation, in PDF points) to unrotated PDF
    ``/MediaBox`` coordinates ``(ux0, uy0, ux1, uy1)``, clamped to ``media_box``."""
    mx0, my0, mx1, my1 = (float(v) for v in media_box)
    w, h = mx1 - mx0, my1 - my0
    vx0, vy0, vx1, vy1 = (float(v) for v in visual_rect)
    vx0, vx1 = min(vx0, vx1), max(vx0, vx1)
    vy0, vy1 = min(vy0, vy1), max(vy0, vy1)
    rot = int(rotation or 0) % 360

    def to_unrotated(vx, vy):
        if rot == 90:
            return mx0 + (w - vy), my0 + vx
        if rot == 180:
            return mx0 + (w - vx), my0 + (h - vy)
        if rot == 270:
            return mx0 + vy, my0 + (h - vx)
        return mx0 + vx, my0 + vy

    corners = [to_unrotated(x, y) for x in (vx0, vx1) for y in (vy0, vy1)]
    ux0 = max(mx0, min(mx1, min(p[0] for p in corners)))
    uy0 = max(my0, min(my1, min(p[1] for p in corners)))
    ux1 = max(mx0, min(mx1, max(p[0] for p in corners)))
    uy1 = max(my0, min(my1, max(p[1] for p in corners)))
    if ux1 - ux0 < 4.0 or uy1 - uy0 < 4.0:
        raise core.PdfManagerError("crop rectangle is too small")
    return (round(ux0, 3), round(uy0, 3), round(ux1, 3), round(uy1, 3))


def resolve_scope_pages(total_pages, scope="page", page_num=1, pages_spec=None):
    """Return sorted 1-based page numbers selected by ``scope``."""
    scope = (scope or "page").strip().lower()
    if scope == "all":
        return list(range(1, total_pages + 1))
    if scope == "odd":
        return [p for p in range(1, total_pages + 1) if p % 2 == 1]
    if scope == "even":
        return [p for p in range(1, total_pages + 1) if p % 2 == 0]
    if scope == "range":
        if not pages_spec or not str(pages_spec).strip():
            raise core.PdfManagerError("specify a page range (e.g. 1-3, 5)")
        from pdfmanager import pageranges

        idxs = pageranges.parse_page_ranges(str(pages_spec), total_pages)
        return sorted({i + 1 for i in idxs})
    # default: single page
    n = max(1, min(total_pages, int(page_num or 1)))
    return [n]


def crop_pages(
    input_path,
    output_path,
    rect,
    *,
    scope="page",
    page_num=1,
    pages_spec=None,
    password=None,
    trim_permanently=False,
    turned=0,
):
    """Crop selected pages of ``input_path`` to ``rect`` ``[x0, y0, x1, y1]``,
    in points from the bottom left of a page as it is shown (``turned``: how
    far the view is turned on top of the page's own rotation), and write the
    result to ``output_path``. With ``trim_permanently``, what is cut off is
    removed from the file. Returns the cropped pages (Cropped)."""
    reader = core.open_pdf(input_path, password=password)
    total = len(reader.pages)
    if total == 0:
        raise core.PdfManagerError("document has no pages")
    targets = resolve_scope_pages(total, scope=scope, page_num=page_num, pages_spec=pages_spec)

    writer = core.clone_document(reader)
    for number in targets:
        page = writer.pages[number - 1]
        try:
            frame = visual_to_media_rect(rect, tuple(_visible_box(page)), rotation=(page.rotation or 0) + int(turned or 0))
        except core.PdfManagerError as exc:
            if len(targets) == 1:
                raise
            raise core.PdfManagerError(f"page {number}: {exc} (it is smaller than the page you drew the frame on)") from None
        page.cropbox = RectangleObject(frame)
        for name in ("/TrimBox", "/BleedBox", "/ArtBox"):
            if name in page:
                del page[name]
    if not trim_permanently:
        core._write(writer, output_path)
        return Cropped(targets)
    return Cropped(targets, crop_and_remove(lambda cropped: core._write(writer, cropped), output_path, targets)[1])


def crop_and_remove(crop, output, pages=None):
    """Write to ``output`` what ``crop`` writes to the path it is given,
    without what the pages (numbers; None: all) have outside of what they
    show. Returns (what ``crop`` returned, see remove_outside). Should
    removing fail, no file is left that looks finished and isn't."""
    with tempfile.TemporaryDirectory(prefix="pdfm-crop-") as folder:
        cropped = Path(folder) / "cropped.pdf"
        result = crop(cropped)
        return result, remove_outside(cropped, output, pages)


def remove_outside(path, output, pages=None, password=None):
    """Remove from the file what the pages (numbers; None: all) have outside
    of what they show. Returns {number: why something is still there}."""
    reader = core.open_pdf(path, password)
    numbers = [n - 1 for n in pages] if pages is not None else range(len(reader.pages))
    frames = {n: tuple(map(float, _visible_box(reader.pages[n]))) for n in numbers}
    data, left, emptied = trimcontent.trim(path, password, frames)
    from pdfmanager.redact import _drop_annotations, _prune_fields

    writer = core.clone_document(PdfReader(io.BytesIO(data)))
    widgets = set()
    for number, frame in frames.items():
        page = writer.pages[number]
        x0, y0, x1, y1 = frame
        page.mediabox = page.cropbox = RectangleObject(frame)
        for name in ("/TrimBox", "/BleedBox", "/ArtBox"):
            if name in page:
                del page[name]
        widgets |= _drop_annotations(page, lambda box, annot: not _shows_nothing(box, annot) and (
            box[2] <= x0 or box[0] >= x1 or box[3] <= y0 or box[1] >= y1))
        if number not in left and any(_over_the_edge(ref.get_object(), frame) for ref in page.get("/Annots") or ()):
            left[number] = "a comment or a form field crosses the edge"
    _prune_fields(writer, widgets)
    _forget_descriptions(writer, emptied)
    core._write(writer, output)
    return {number + 1: why for number, why in sorted(left.items())}


def _shows_nothing(box, annot):
    """Whether this is a form field that isn't seen on the page (a signature
    without a picture, a value the form reckons with): where it lies says
    nothing, and the form needs it."""
    return annot.get("/Subtype") == "/Widget" and (
        box[2] <= box[0] or box[3] <= box[1] or bool(int(annot.get("/F", 0)) & HIDDEN))


def _over_the_edge(annot, frame):
    """Whether a comment or form field that stays has a part outside the
    frame (a link shows nothing; the box of a pop-up is where it opens)."""
    if annot.get("/Subtype") in ("/Link", "/Popup"):
        return False
    try:
        x0, y0, x1, y1 = (float(v) for v in annot["/Rect"])
    except (KeyError, TypeError, ValueError):
        return False
    if x0 == x1 or y0 == y1:
        return False
    return min(x0, x1) < frame[0] - 1 or min(y0, y1) < frame[1] - 1 or max(x0, x1) > frame[2] + 1 or max(y0, y1) > frame[3] + 1


def left_words(left):
    """What to tell about ``left`` (see remove_outside); "" for nothing."""
    if not left:
        return ""
    where = "Page" if len(left) == 1 else "Pages"
    return (f"{where} {', '.join(map(str, left))}: something that was cut off is still in the file, out of sight "
            f"({'; '.join(dict.fromkeys(left.values()))}).")


def _forget_descriptions(writer, emptied):
    """In a tagged file, drop the texts that stand for parts of pages that
    are gone (/Alt, /ActualText...). ``emptied``: {0-based page: numbers of
    those parts}."""
    tree = writer._root_object.get("/StructTreeRoot")
    gone = {writer.pages[n].indirect_reference.idnum: marks for n, marks in emptied.items() if marks}
    if tree is None or not gone:
        return

    def number(item):
        return getattr(item.raw_get("/Pg"), "idnum", None) if "/Pg" in item else None

    ahead, seen = [(tree.get_object(), None)], set()
    while ahead:
        node, page = ahead.pop()
        if not isinstance(node, DictionaryObject) or id(node) in seen:
            continue
        seen.add(id(node))
        page = number(node) or page
        kids = node.get("/K")
        kids = kids.get_object() if kids is not None else None
        marks = []
        for kid in kids if isinstance(kids, ArrayObject) else [] if kids is None else [kids]:
            kid = kid.get_object()
            if isinstance(kid, DictionaryObject) and "/MCID" not in kid:
                marks.append(None)  # another element, or a comment or field
                ahead.append((kid, page))
            elif isinstance(kid, DictionaryObject):
                marks.append((number(kid) or page, int(kid["/MCID"])))
            elif isinstance(kid, (int, float)):  # (else nothing: an element that was deleted)
                marks.append((page, int(kid)))
        if marks and all(mark and mark[1] in gone.get(mark[0], ()) for mark in marks):
            for key in ("/ActualText", "/Alt", "/E", "/T"):
                if key in node:
                    del node[key]
