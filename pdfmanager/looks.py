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

from pdfmanager import engines, progress
from pdfmanager.errors import PdfManagerError

SCALE = 0.5     # pixels per point the pages are drawn with
SQUARE = 4      # pixels
VISIBLE = 45    # grey levels (of 255) a square changes by to be seen as changed
SQUARES = 3     # that many of them: the page changed

_busy = threading.local()  # a tool that uses another checks once, at the end


def _pages(path, password=None):
    """The colours of each page's squares, page by page (None for a page
    that can't be drawn); nothing at all for a file that can't be opened."""
    import pypdfium2 as pdfium

    with engines.PDFIUM_LOCK:
        try:
            doc = pdfium.PdfDocument(str(path), password=password or None)
        except pdfium.PdfiumError:
            return
        with contextlib.suppress(Exception):  # (what's typed in a form is drawn too)
            doc.init_forms()
        count = len(doc)
    try:
        for number in range(count):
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
                yield None
                continue
            yield _squares(image)
    finally:
        with engines.PDFIUM_LOCK:
            doc.close()


def _squares(image):
    import numpy as np

    image = image[:, :, :3] if image.ndim == 3 else image[:, :, None]
    h, w = image.shape[0] // SQUARE, image.shape[1] // SQUARE
    if not h or not w:
        return np.zeros((0, 0, image.shape[2]), dtype=np.int16)
    image = image[:h * SQUARE, :w * SQUARE].reshape(h, SQUARE, w, SQUARE, -1)
    return image.mean(axis=(1, 3), dtype="float32").round().astype(np.int16)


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
    before, after = before[:h, :w], after[:h, :w]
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
        self.pages = list(_pages(path, password))

    def changed(self, after, password=None, lost_only=False, soft=False):
        """The pages (0-based) that look different in the file ``after``.
        ``lost_only``: only those that lack something they had."""
        numbers, count = [], 0
        for number, page in enumerate(_pages(after, password)):
            count += 1
            if number < len(self.pages) and _changed(self.pages[number], page, lost_only, soft):
                numbers.append(number)
        if count:  # (a file that can't be opened says nothing)
            numbers += range(count, len(self.pages))
        return numbers


def changed_pages(before, after, password=None, lost_only=False, soft=False):
    """The pages (0-based) of the file ``after`` that don't look as in ``before``."""
    return Before(before, password).changed(after, lost_only=lost_only, soft=soft)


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
