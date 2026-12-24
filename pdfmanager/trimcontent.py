# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Take what lies outside a page's frame out of the file (Crop, "remove what's
cut off"): the way redaction takes out what lies under a box, turned around.

What shows inside the frame stays as it is. Letters go when less than a third
of them is inside, and drawings and pictures when none of them is; the hidden
part of a picture is blanked. A shape that crosses the frame stays whole.
"""

import io

import pikepdf

from pdfmanager import core, engines, looks, progress
from pdfmanager.redactcontent import (_STROKES, _TEXT_OPS, Scrubber, Unsupported, _bbox, _chars, _hits,
                                      _op, _overlaps, _resource)

FAR = 1e6  # beyond any page
SCALE = 1.0  # pixels per point the kept part is compared with
_SHOWN = _TEXT_OPS | {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "sh", "Do"}


class Trimmer(Scrubber):
    """Removes what lies outside ``frame`` (a page space box) from one page.
    ``ink``: boxes around what is seen of the letters near the frame's edges."""

    def __init__(self, pdf, frame, ink=()):
        x0, y0, x1, y1 = self.frame = tuple(map(float, frame))
        super().__init__(pdf, [(-FAR, -FAR, FAR, y0), (-FAR, y1, FAR, FAR), (-FAR, y0, x0, y1), (x1, y0, FAR, y1)])
        self.ink = ink
        self.slivers = []  # boxes of letters that went although a bit of them showed
        self.left = None   # why a picture is still in the file with its hidden part

    def _boxes(self):
        return b""

    def _goes(self, quad):
        box = _bbox(quad)
        if self._untouched(box):
            return False
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        near = [i for i in self.ink if box[0] <= (i[0] + i[2]) / 2 <= box[2] and box[1] <= (i[1] + i[3]) / 2 <= box[3]]
        if near:  # (a letter's own box is as high as the line: a full stop or an "a" fills little of it)
            box = min(near, key=lambda i: abs(i[0] + i[2] - 2 * x) + abs(i[1] + i[3] - 2 * y))
            quad = [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
        if _hits(quad, [self.frame]):
            return False
        if _overlaps(box, self.frame):
            self.slivers.append(box)
        return True

    def _no_letter_goes(self, low, high):
        return False

    def _untouched(self, box):
        x0, y0, x1, y1 = self.frame
        return box[0] >= x0 and box[1] >= y0 and box[2] <= x1 and box[3] <= y1

    def _picture(self, image, matrix, resources):
        corners = _bbox([(matrix[0] * u + matrix[2] * v + matrix[4], matrix[1] * u + matrix[3] * v + matrix[5])
                         for u in (0, 1) for v in (0, 1)])
        if self._untouched(corners):
            return None
        if not _overlaps(corners, self.frame):
            return "drop"
        # Pixels that show in part stay: the areas begin a pixel further out.
        width, height = (max(1, int(image.get(key) or 1)) for key in ("/Width", "/Height"))
        dx = abs(matrix[0]) / width + abs(matrix[2]) / height
        dy = abs(matrix[1]) / width + abs(matrix[3]) / height
        x0, y0, x1, y1 = self.frame[0] - dx, self.frame[1] - dy, self.frame[2] + dx, self.frame[3] + dy
        try:
            return self.pictures.edit(image, matrix, [(-FAR, -FAR, FAR, y0), (-FAR, y1, FAR, FAR),
                                                      (-FAR, y0, x0, y1), (x1, y0, FAR, y1)], resources)
        except Unsupported as exc:
            self.left = str(exc)
            return None

    def _form(self, form, state, resources):
        bbox, matrix = form.get("/BBox"), form.get("/Matrix")
        if isinstance(bbox, pikepdf.Array) and len(bbox) == 4 and matrix is None:
            x0, y0, x1, y1 = (float(v) for v in bbox)
            points = self._path_points("re", (x0, y0, x1 - x0, y1 - y0), state.ctm)
            if not _overlaps(_bbox(points), self.frame):
                return "drop"
        return super()._form(form, state, resources)

    def _paint_path(self, path, clip, paint, op, state, out, marked):
        """Leave out the parts of a path that are all outside."""
        kept = path
        if op != "n" and path:
            grow = 0.0
            if op in _STROKES:  # (twice the half width: corners stick out)
                grow = state.lw * max(abs(v) for v in state.ctm[:4]) * 1.5
            parts = []
            for item in path:
                if item[2] or not parts:
                    parts.append([])
                parts[-1].append(item)
            kept = []
            for part in parts:
                points = [p for item in part for p in item[1]]
                box = _bbox(points) if points else None
                if box is None or _overlaps((box[0] - grow, box[1] - grow, box[2] + grow, box[3] + grow), self.frame):
                    kept += part
        if len(kept) == len(path):
            out.extend(item[0] for item in path)
            if clip is not None:
                out.append(clip)
            out.append(paint)
            return
        self._touch(marked)
        if kept:
            out.extend(item[0] for item in kept)
            out.append(paint)
        if clip is not None:  # what it clips goes on being clipped
            out.extend(item[0] for item in path)
            out.append(clip)
            out.append(_op([], "n"))


def _ink(path, password, frames):
    """{0-based page: boxes around what is seen of the letters near its frame's edges}."""
    import pypdfium2 as pdfium

    found, doc = {}, None
    try:
        with engines.PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(path), password=password or None)
        for number, (x0, y0, x1, y1) in frames.items():
            with engines.PDFIUM_LOCK:
                page = doc[number]
                textpage = page.get_textpage()
                boxes = [box for _letter, box in _chars(textpage) if box is not None]
                textpage.close()
                page.close()
            found[number] = near = []
            for box in boxes:
                far = 2 * max(box[2] - box[0], box[3] - box[1])
                if box[2] > box[0] and box[3] > box[1] \
                        and box[0] < x1 + far and box[2] > x0 - far and box[1] < y1 + far and box[3] > y0 - far \
                        and not (box[0] > x0 + far and box[2] < x1 - far and box[1] > y0 + far and box[3] < y1 - far):
                    near.append(box)
    except pdfium.PdfiumError:
        return found
    finally:
        if doc is not None:
            with engines.PDFIUM_LOCK:
                doc.close()
    return found


def _marks(page):
    """The numbers of the marked parts of a page (of a tagged file) that show something."""
    resources = Scrubber._page_resources(page)
    shown, stack = set(), []
    for ins in pikepdf.parse_content_stream(page):
        inline = isinstance(ins, pikepdf.ContentStreamInlineImage)
        op = "Do" if inline else str(ins.operator)
        if op in ("BDC", "BMC"):
            props = ins.operands[1] if op == "BDC" and len(ins.operands) > 1 else None
            if isinstance(props, pikepdf.Name):
                props = _resource(resources, "/Properties", props)
            stack.append(int(props["/MCID"]) if isinstance(props, pikepdf.Dictionary) and "/MCID" in props else None)
        elif op == "EMC":
            if stack:
                stack.pop()
        elif op in _SHOWN and stack:
            if op == "TJ" and not any(isinstance(item, pikepdf.String) for item in ins.operands[0]):
                continue  # only the room of what went
            shown.update(stack)
    return shown - {None}


def trim(path, password, frames):
    """Remove what lies outside ``frames`` ({0-based page: (x0, y0, x1, y1)})
    from the file at ``path``. Returns (PDF bytes, {page: why something is
    still there}, {page: numbers of the marked parts that are empty now})."""
    left, emptied, slivers = {}, {}, {}
    ink = _ink(path, password, frames)

    def attempt(skip=()):
        left.clear(), emptied.clear(), slivers.clear()
        with core.open_pikepdf(path, password) as pdf:
            for at, (number, frame) in enumerate(sorted(frames.items())):
                progress.report(at, len(frames), "removing what's cut off")
                if number in skip:
                    left[number] = skip[number]
                    continue
                page, trimmer = pdf.pages[number], Trimmer(pdf, frame, ink.get(number, ()))
                contents, resources = page.obj.get("/Contents"), page.obj.get("/Resources")
                try:
                    marks = _marks(page)
                    trimmer.page(page)
                    emptied[number] = marks - _marks(page) if marks else set()
                except (Unsupported, pikepdf.PdfError, ValueError, TypeError, KeyError, IndexError, AttributeError,
                        OverflowError, RecursionError, ZeroDivisionError) as exc:
                    left[number] = str(exc) if isinstance(exc, Unsupported) else "its content couldn't be read"
                    for key, value in (("/Contents", contents), ("/Resources", resources)):
                        if value is not None:
                            page.obj[key] = value
                        elif key in page.obj:
                            del page.obj[key]
                    continue
                slivers[number] = trimmer.slivers
                if trimmer.left:
                    left[number] = trimmer.left
            buffer = io.BytesIO()
            pdf.save(buffer)
        return buffer.getvalue()

    data = attempt()
    other = _look_different(path, password, data, {n: f for n, f in frames.items() if n in slivers}, slivers)
    if other:
        data = attempt({**{n: why for n, why in left.items() if n not in slivers},
                        **dict.fromkeys(other, "without it, the page would look different")})
    return data, dict(left), dict(emptied)


def _look_different(path, password, data, frames, slivers):
    """Those of the pages whose part inside the frame no longer looks the same."""
    import pypdfium2 as pdfium

    found, docs = [], []
    try:
        with engines.PDFIUM_LOCK:
            docs += [pdfium.PdfDocument(str(path), password=password or None), pdfium.PdfDocument(data)]
        for at, (number, frame) in enumerate(sorted(frames.items())):
            progress.report(at, len(frames), "checking the pages")
            with engines.PDFIUM_LOCK:
                before, after = (_inside(doc, number, frame, slivers[number]) for doc in docs)
            if looks._changed(before, after, False):
                found.append(number)
    finally:
        with engines.PDFIUM_LOCK:
            for doc in docs:
                doc.close()
    return found


def _inside(doc, number, frame, slivers):
    page = doc[number]
    try:
        page.set_rotation(0)
        page.set_mediabox(*frame)
        page.set_cropbox(*frame)
        scale = engines.render_scale(page, SCALE)
        image = page.render(scale=scale, may_draw_forms=False, draw_annots=False).to_numpy().copy()
    finally:
        page.close()
    for x0, y0, x1, y1 in slivers:
        rows = slice(max(0, int((frame[3] - y1) * scale) - 2), max(0, int((frame[3] - y0) * scale) + 3))
        image[rows, max(0, int((x0 - frame[0]) * scale) - 2):max(0, int((x1 - frame[0]) * scale) + 3)] = 255
    return looks._squares(image)
