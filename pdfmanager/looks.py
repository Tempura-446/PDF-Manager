# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Does a page still look the same after a tool rewrote the file?

Tools that shouldn't change how pages look (Compress, Repair, Sanitize,
PDF/A, ...) draw every page small before and after, and compare them square
by square (8 points a side). What re-encoding a picture or a slightly
different font does to a square stays far below what counts here; a picture
gone black, a word gone missing or an empty page is far above it. Measured on
1,044 pages of real files that came out right: never more than one square
over the limit.
"""

import contextlib
import filecmp
import functools
import logging
import shutil
import tempfile
import threading
from pathlib import Path

from pdfmanager import engines, progress, workers
from pdfmanager.errors import PdfManagerError

SCALE = 0.5     # pixels per point the pages are drawn with
SQUARE = 4      # pixels
VISIBLE = 45    # grey levels (of 255) a square changes by to be seen as changed
SQUARES = 3     # that many of them: the page changed

_busy = threading.local()  # a tool that uses another checks once, at the end


class Drawing:
    """Draws the pages of a file small, for workers.py; with ``after``, the
    pages of a second one too, to say which look different."""

    def __init__(self, path, password=None, after=None, lost_only=False, soft=False):
        self.docs, self.how = [], (lost_only, soft)
        try:
            self.docs.append(_opened(path, password))
            if after is not None:
                self.docs.append(_opened(after))
        except BaseException:
            self.close()
            raise

    def close(self):
        with engines.PDFIUM_LOCK:
            for doc in self.docs:
                doc.close()

    def _page(self, doc, number):
        """The colours of a page's squares; None for a page that can't be drawn."""
        progress.check()
        try:
            with engines.PDFIUM_LOCK:  # a page at a time: the reader draws in between
                page = doc[number]
                try:
                    scale = engines.render_scale(page, SCALE)
                    image = page.render(scale=scale, may_draw_forms=True).to_numpy().copy()
                finally:
                    page.close()
        except Exception as exc:
            logging.getLogger("zpdf").debug("looks: page %d: %s", number + 1, exc)
            return None
        return _squares(image)

    def squares(self, numbers):
        return [self._page(self.docs[0], number) for number in numbers]

    def changed(self, numbers):
        """Those of the pages that look different in the second file."""
        before, after = self.docs
        return [number for number in numbers
                if _changed(self._page(before, number), self._page(after, number), *self.how)]


def _opened(path, password=None):
    import pypdfium2 as pdfium

    with engines.PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(path), password=password or None)
        with contextlib.suppress(Exception):  # (what's typed in a form is drawn too)
            doc.init_forms()
    return doc


def _count(path, password=None):
    """How many pages a file has; None when it can't be opened."""
    import pypdfium2 as pdfium

    try:
        doc = _opened(path, password)
    except pdfium.PdfiumError:
        return None
    with engines.PDFIUM_LOCK:
        count = len(doc)
        doc.close()
    return count


def _over_pages(name, numbers, seconds, *args):
    """What Drawing's method ``name`` says about all ``numbers``, in order.
    (It says which page it is at, but the job's bar stays where the tool left it.)"""
    return workers.over(
        workers.how_many(len(numbers), seconds), "pdfmanager.looks:Drawing", args,
        lambda crew: [one for run in crew.map(name, workers.runs(numbers, crew.size), what="checking page", part=(0, 0))
                      for one in run])


def _squares(image):
    import numpy as np

    image = image[:, :, :3] if image.ndim == 3 else image[:, :, None]
    h, w = image.shape[0] // SQUARE, image.shape[1] // SQUARE
    if not h or not w:
        return np.zeros((0, 0, image.shape[2]), dtype=np.uint8)
    image = image[:h * SQUARE, :w * SQUARE].reshape(h, SQUARE, w, SQUARE, -1)
    return image.mean(axis=(1, 3), dtype="float32").round().astype(np.uint8)


def other_letters():
    """Called by a tool that had to put another font in the place of one that
    isn't there. The viewer showed a stand-in of its own, so the letters
    can't be compared stroke by stroke: the pages are held to have as much
    ink in the same places."""
    _busy.soft = True


def _softened(squares):
    """Each square as the mean of itself and its eight neighbours."""
    import numpy as np

    if min(squares.shape[:2]) < 3:
        return squares
    wide = np.pad(squares.astype(np.float32), ((1, 1), (1, 1), (0, 0)), mode="edge")
    total = sum(wide[y:y + squares.shape[0], x:x + squares.shape[1]] for y in range(3) for x in range(3))
    return (total / 9).round().astype(np.int16)


def _changed(before, after, lost_only, soft=False):
    import numpy as np

    if before is None or after is None:
        return False  # nothing to go by
    if any(abs(a - b) > 1 for a, b in zip(before.shape, after.shape)):
        return True
    h, w = min(before.shape[0], after.shape[0]), min(before.shape[1], after.shape[1])
    before, after = before[:h, :w].astype(np.int16), after[:h, :w].astype(np.int16)
    if soft:
        before, after = _softened(before), _softened(after)
    if lost_only:  # what is on the paper: how far each square is from white
        gone = (255 - before).max(axis=2) - (255 - after).max(axis=2)
    else:
        gone = np.abs(before - after).max(axis=2)
    return int((gone > VISIBLE).sum()) >= SQUARES


class Before:
    """How a file's pages look now, to compare a rewritten one with."""

    def __init__(self, path, password=None):
        count = _count(path, password)
        self.pages = _over_pages("squares", range(count), 0.01, str(path), password) if count else []

    def changed(self, after):
        """The pages (0-based) that look different in the file ``after``."""
        count = _count(after)
        if not count:
            return []  # (a file that can't be opened says nothing)
        both = range(min(count, len(self.pages)))
        drawn = _over_pages("squares", both, 0.01, str(after)) if both else []
        return [n for n in both if _changed(self.pages[n], drawn[n], False)] + list(range(count, len(self.pages)))


def changed_pages(before, after, password=None, lost_only=False, soft=False):
    """The pages (0-based) of the file ``after`` that don't look as in
    ``before``. ``lost_only``: only those that lack something they had."""
    old, new = _count(before, password), _count(after)
    if not old or not new:
        return []
    return _over_pages("changed", range(min(old, new)), 0.02, str(before), password, str(after), lost_only, soft) \
        + list(range(new, old))


def pages_text(numbers):
    """ "page 3", "pages 3 and 5", "pages 3, 5, 6 and 12 more" (of 0-based numbers)."""
    shown = [str(n + 1) for n in numbers[:3]]
    if len(numbers) > 3:
        shown.append(f"{len(numbers) - 3} more")
    return ("page " if len(numbers) == 1 else "pages ") + (
        shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1])


def refusal(what, numbers):
    return PdfManagerError(f"{what} would have changed how {pages_text(numbers)} "
                           f"look{'s' if len(numbers) == 1 else ''}, so nothing was saved: "
                           "your file is as it was")


def kept(what, lost_only=False, unless=None):
    """Decorator for a tool, ``tool(path, output, ..., password=None)``, that
    must leave the pages looking as they are: when one doesn't, its output is
    taken away and PdfManagerError says which. ``unless(result, kwargs)``:
    whether the change was asked for (comments taken out)."""
    def wrap(tool):
        @functools.wraps(tool)
        def checked(path, output, *args, **kwargs):
            if getattr(_busy, "on", False):
                return tool(path, output, *args, **kwargs)
            _busy.on, _busy.soft = True, False
            try:
                same = Path(output).exists() and Path(path).exists() and Path(output).samefile(path)
                with tempfile.TemporaryDirectory(prefix="pdfm-look-") as tmp:
                    source = Path(path)
                    if same:  # it writes over its own source
                        source = Path(tmp) / "before.pdf"
                        shutil.copyfile(path, source)
                    result = tool(path, output, *args, **kwargs)
                    if (not Path(output).is_file() or (unless is not None and unless(result, kwargs))
                            or filecmp.cmp(source, output, shallow=False)):
                        return result
                    numbers = changed_pages(source, output, kwargs.get("password"), lost_only,
                                            soft=_busy.soft)
                    if numbers:
                        if same:
                            shutil.copyfile(source, output)
                        else:
                            Path(output).unlink(missing_ok=True)
                        raise refusal(what, numbers)
                    return result
            finally:
                _busy.on = False
        return checked
    return wrap
