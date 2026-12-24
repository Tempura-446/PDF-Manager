# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Take what lies outside a page's frame out of the file (Crop, "remove what's
cut off"): the way redaction takes out what lies under a box, turned around.

What shows inside the frame stays as it is. Letters go when less than a third
of them is inside, and drawings and pictures when none of them is; the hidden
part of a picture is blanked. A shape that crosses the frame is cut a little
beyond it.
"""

import io
import math

import pikepdf

from pdfmanager import core, engines, looks, progress, redactshapes, resourcelists
from pdfmanager.redactcontent import (_FILL_OF, _STROKE_OF, _STROKES, _TEXT_OPS, Scrubber, Unsupported, _bbox, _chars,
                                      _hits, _n, _num, _op, _overlaps, _resource)
from pdfmanager.redactshapes import SLACK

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
        self.left = None   # why a picture or a drawing is still in the file with its hidden part

    def _boxes(self):
        return b""

    PATTERN = "a pattern with a picture or words crosses the edge"

    def _cannot(self, why):
        self.left = why

    @staticmethod
    def _seen(page):
        return None  # the frame says that

    def _all_goes(self, box):
        return not _overlaps(box, self.frame)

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
        """Leave out the parts of a path that are all outside, and cut those
        that cross the frame a little beyond it."""
        parts = []
        for item in path:
            if item[2] or not parts:
                parts.append([])
            parts[-1].append(item)
        close = op in ("s", "b", "b*") and bool(parts)
        if close:
            op, paint = _CLOSED[op], _op([], _CLOSED[op])
            parts[-1] = [*parts[-1], (_op([], "h"), [], False)]
        painted, clipped = [], []
        if op != "n":
            both = op in _FILL_OF and any(crosses and (state.dash or not _is_closed(part)) for part, crosses in
                                          zip(parts, self._crossing(parts, op, state)))
            for one in (_FILL_OF[op], _STROKE_OF[op]) if both else (op,):  # filled and drawn around: one after the other
                kept = self._kept(parts, one, state)
                painted.append((kept, _op([], one) if both else paint))
        if clip is not None:
            clipped = self._kept(parts, "W", state)
        whole = [[item[0] for item in part] for part in parts]
        if all(kept == whole for kept, _ in painted) and (clip is None or clipped == whole) and len(painted) < 2:
            out.extend(ins for part in whole for ins in part)
            if clip is not None:
                out.append(clip)
            out.append(paint)
            return
        self._touch(marked)
        for kept, how in painted:
            if any(kept):
                out.extend(ins for part in kept for ins in part)
                out.append(how)
        if clip is not None:  # what it clips goes on being clipped
            out.extend(ins for part in clipped for ins in part)
            out.append(clip)
            out.append(_op([], "n"))

    def _reach(self, op, state):
        """The frame and as much around it as a line drawn there can reach into it."""
        grow = 0.5
        if op in _STROKES:  # (twice the half width: corners stick out)
            grow += state.lw * max(abs(v) for v in state.ctm[:4]) * 1.5
        return self.frame[0] - grow, self.frame[1] - grow, self.frame[2] + grow, self.frame[3] + grow

    def _crossing(self, parts, op, state):
        """For each part of a path, whether it is both inside and outside."""
        near = self._reach(op, state)
        far = [v + s for v, s in zip(near, (-SLACK, -SLACK, SLACK, SLACK))]
        for part in parts:
            points = [p for item in part for p in item[1]]
            box = _bbox(points) if points else None
            yield bool(box) and _overlaps(_solid(box), near) and not (
                far[0] <= box[0] and far[1] <= box[1] and box[2] <= far[2] and box[3] <= far[3])

    def _kept(self, parts, op, state):
        """The instructions that draw each part of a path as far as it is needed
        inside the frame ([] for a part all outside). ``op`` "W": a path that clips."""
        near, done = self._reach(op, state), []
        for part, crosses in zip(parts, self._crossing(parts, op, state)):
            whole = [item[0] for item in part]
            points = [p for item in part for p in item[1]]
            if not points or not crosses:
                away = points and not _overlaps(_solid(_bbox(points)), near)
                # (A path that clips everything away goes on doing that.)
                done.append(whole if not away else self._nothing(part[0], state) if op == "W" else [])
            elif op == "W" and redactshapes.rectangle(points) is not None:
                done.append(whole)  # the frame of some picture or column: nothing to be learned from it
            else:
                cut = self._cut(part, op, state, near)
                if cut is None:
                    self.left = "a dashed line crosses the edge" if state.dash and op in _STROKES else "a drawing crosses the edge"
                done.append(whole if cut is None else cut or (self._nothing(part[0], state) if op == "W" else []))
        return done

    @staticmethod
    def _nothing(item, state):
        """An outline that encloses nothing, where a part of a path began."""
        x, y = (item[0].operands[k] for k in (0, 1))
        return [_op([x, y], "m"), _op([x, y], "l"), _op([], "h")]

    def _cut(self, part, op, state, near):
        """What draws the part of a path the same inside ``near``; None when that isn't known."""
        first = part[0][0]
        operator = str(first.operator)
        digits = _digits(state.ctm)
        if operator == "re" and all(p == part[0][1][0] for item in part[1:] for p in item[1]):
            part = part[:1]  # (closed once more, by hand)
        if operator == "re" and len(part) == 1 and not (state.dash and op in _STROKES):
            corners = _both(first, part[0][1])
            found = redactshapes.within(corners[0], [("l", [p]) for p in corners[1:]], True, near)
            if found is None:
                return []
            level = any(abs(a) <= 1e-9 and abs(b) <= 1e-9 for a, b in (state.ctm[1:3], (state.ctm[0], state.ctm[3])))
            if level:  # still a rectangle, which viewers draw sharper than other shapes
                values = [found[0], *(p for _, points in found[1] for p in points)]
                (x0, x1), (y0, y1) = ((min(p[k] for p in values), max(p[k] for p in values)) for k in (2, 3))
                wide, high = (_num(first.operands[k]) for k in (2, 3))
                return [_op([_n(v, digits) for v in (x1 if wide < 0 else x0, y1 if high < 0 else y0,
                                                     x0 - x1 if wide < 0 else x1 - x0, y0 - y1 if high < 0 else y1 - y0)], "re")]
        else:
            if operator != "m":
                return None
            start = here = _both(first, part[0][1])[0]
            steps = []
            closed = _is_closed(part)
            for at, (ins, points, _) in enumerate(part[1:], 2):
                how, to = str(ins.operator), _both(ins, points)
                if how == "h":
                    if at != len(part):
                        return None  # (goes on from its first point: hardly ever seen)
                    break
                if how == "l":
                    steps.append(("l", to))
                else:
                    steps.append(("c", [here, *to] if how == "v" else [to[0], to[1], to[1]] if how == "y" else to))
                here = to[-1]
            if state.dash and op in _STROKES:
                return self._cut_dashed(start, steps, closed, state, near, digits)
            found = redactshapes.within(start, steps, closed or op not in _STROKES, near) if steps else None
            if found is None:
                return []
            if closed or op not in _STROKES:
                again = found[1][-1] == ("l", [found[0]]) and len(found[1]) > 1  # (back to the start, as "h" goes)
                found = found[0], (found[1][:-1] if again else found[1]) + [None] * closed
        return [_op([_n(v, digits) for v in found[0][2:]], "m"),
                *(_op([], "h") if step is None else _op([_n(v, digits) for p in step[1] for v in p[2:]], step[0])
                  for step in (found[1] if operator != "re" else [*found[1], None]))]

    @staticmethod
    def _cut_dashed(start, steps, closed, state, near, digits):
        """A straight dashed line begins a whole number of dashes later, so that
        the ones that show stay where they are."""
        if closed or len(steps) != 1 or steps[0][0] != "l":
            return None
        found = redactshapes.within(start, steps, False, near)
        if found is None:
            return []
        end, (_, (last,)) = steps[0][1][0], found[1][-1]
        length = math.dist(start[2:], end[2:])
        round_ = sum(state.dash) * (2 if len(state.dash) % 2 else 1)
        if round_ > 0 and length > 0:
            begins = math.floor(math.dist(start[2:], found[0][2:]) / round_) * round_
            start = tuple(a + (b - a) * begins / length for a, b in zip(start, end))
        else:
            start = found[0]
        return [_op([_n(v, digits) for v in point[2:]], how) for point, how in ((start, "m"), (last, "l"))]


_CLOSED = {"s": "S", "b": "B", "b*": "B*"}


def _is_closed(part):
    return str(part[-1][0].operator) in ("h", "re")


def _solid(box):
    """A box that has some width and height (a level line has none, and overlaps nothing)."""
    return box[0] - 1e-6, box[1] - 1e-6, box[2] + 1e-6, box[3] + 1e-6


def _digits(ctm):
    """How many decimals a number needs to be exact enough on the page."""
    scale = max(abs(v) for v in ctm[:4])
    return min(max(4, 4 + math.ceil(math.log10(scale))), 6) if scale > 0 else 4


def _both(ins, points):
    """The points of an instruction as (x, y on the page, x, y as written)."""
    written = Scrubber._path_points(str(ins.operator), ins.operands, (1, 0, 0, 1, 0, 0))
    return [(*p, *q) for p, q in zip(points, written)]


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
            theirs, gone = resourcelists.on_lists_of(pdf, frames), set()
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
                gone |= trimmer.gone
                slivers[number] = trimmer.slivers
                if trimmer.left:
                    left[number] = trimmer.left
            resourcelists.only_drawn(pdf, theirs, gone)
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
