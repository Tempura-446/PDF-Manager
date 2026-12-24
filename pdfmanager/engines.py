# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Unified, resource-managed boundary over PDF engines (pypdf, pikepdf/qpdf, pypdfium2) and atomic file writes."""

from __future__ import annotations

import contextlib
import io
import math
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from pdfmanager.errors import PdfCorruptError, PdfEngineError, PdfManagerError, PdfPasswordError

# pdfium is not thread-safe: every use of pypdfium2 must hold this lock
# (the GUI server renders thumbnails for several files at once).
PDFIUM_LOCK = threading.Lock()

# The most pixels one page is drawn with: a poster or a drawing sheet of
# several metres would otherwise need gigabytes of memory at 150 dpi.
MAX_RENDER_PIXELS = 60_000_000


_UMASK = os.umask(0o077)  # (can only be read by setting it: once, before there are threads)
os.umask(_UMASK)


def _copy_attributes(old, new):
    """Give the file ``new`` what the file system keeps about ``old`` beside
    its content: Finder tags and comments, a rating, where it came from."""
    if sys.platform == "darwin":
        import ctypes

        COPYFILE_ACL, COPYFILE_XATTR = 1 << 0, 1 << 2
        libc = ctypes.CDLL(None, use_errno=True)
        libc.copyfile.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32)
        libc.copyfile(os.fsencode(old), os.fsencode(new), None, COPYFILE_ACL | COPYFILE_XATTR)
    elif hasattr(os, "listxattr"):
        for name in os.listxattr(old):
            with contextlib.suppress(OSError):  # (some are the system's own)
                os.setxattr(new, name, os.getxattr(old, name))


def atomic_write_file(target, write_fn, *, suffix=".part", reject_symlink=False, replace_fn=os.replace) -> Path:
    """Write via a temporary sibling file and atomically swap into ``target``.

    A file that was there keeps its permissions and its tags, and stays whole
    until the new one is safely on the disk. Cleans up the temporary file on
    any error or cancellation.
    """
    out = Path(target)
    if reject_symlink and out.is_symlink():
        raise PdfManagerError("invalid target path")
    if out.is_dir():
        raise PdfManagerError(f"{out} is a folder; give the name of the PDF to write")
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    place = Path(os.path.realpath(out)) if out.is_symlink() else out  # (the link stays a link)
    # (A name of its own: one made from a long file name would be too long.)
    fd, tmp_name = tempfile.mkstemp(prefix=".zpdf-", suffix=suffix, dir=place.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            write_fn(fh)
            if place.exists():
                fh.flush()
                os.fsync(fh.fileno())
        with contextlib.suppress(OSError):
            if place.exists():
                shutil.copymode(place, tmp_name)
                _copy_attributes(place, tmp_name)
            else:
                os.chmod(tmp_name, 0o666 & ~_UMASK)  # (mkstemp's is for this user alone)
        replace_fn(tmp_name, place)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return out


def atomic_write_bytes(target, data: bytes, *, suffix=".part", reject_symlink=False, replace_fn=os.replace) -> Path:
    """Atomically write ``data`` to ``target`` via a sibling temp file."""
    return atomic_write_file(
        target,
        lambda fh: fh.write(data),
        suffix=suffix,
        reject_symlink=reject_symlink,
        replace_fn=replace_fn,
    )


def open_pikepdf(path, password=None, **kwargs):
    """Open a PDF with pikepdf without triggering a UserWarning when a
    password is supplied for an unencrypted file."""
    import pikepdf

    try:
        return pikepdf.open(str(path), **kwargs)
    except pikepdf.PasswordError:
        if not password:
            raise
        return pikepdf.open(str(path), password=password, **kwargs)


def keep_size(pdf):
    """Before qpdf (pikepdf) saves a file whose trailer was lost and rebuilt:
    qpdf only fills in /Size when the trailer has one, and pypdf can't copy
    a file without it."""
    if "/Size" not in pdf.trailer:
        pdf.trailer.Size = 0  # (qpdf writes the right number)
    return pdf


def _read_fonts_once():
    """Have pypdf read each font of an open document once: for every page it
    reads all of the page's fonts again, which with large character tables
    takes far longer than the text itself. (Only for documents that are
    read; in one that is written a font can change.)"""
    try:
        from pypdf._page import Font
        original = Font.from_font_resource.__func__
    except (ImportError, AttributeError):  # another version of pypdf: the usual speed
        return
    if getattr(original, "_pdfm_once", False):
        return

    def once(cls, font, *args, **kwargs):
        ref = getattr(font, "indirect_reference", None)
        reader = getattr(ref, "pdf", None)
        if args or kwargs or not isinstance(reader, PdfReader):
            return original(cls, font, *args, **kwargs)
        known = reader.__dict__.setdefault("_pdfm_fonts", {})
        key = (ref.idnum, ref.generation)
        if key not in known:
            known[key] = original(cls, font)
        return known[key]

    once._pdfm_once = True
    Font.from_font_resource = classmethod(once)


_read_fonts_once()


def _mended(path, password):
    """A reader on a copy of ``path`` mended by qpdf (as Repair does), for a
    file pypdf can't open: one cut short, or whose cross-reference table is
    damaged or missing. Viewers open such files, so the tools do too. None
    when qpdf can't make sense of it either."""
    try:
        with open_pikepdf(path, password) as pdf:
            if not len(pdf.pages):
                return None
            buf = io.BytesIO()
            keep_size(pdf).save(buf)  # (decrypted: the tools protect their results again)
        reader = PdfReader(buf)
        len(reader.pages)
        return reader
    except Exception:  # noqa: BLE001 (any failure means it can't be mended here)
        return None


def open_pdf(path, password=None):
    """Open ``path`` with ``pypdf.PdfReader``, falling back to qpdf mending for broken trailers/xrefs."""
    try:
        reader = PdfReader(str(path))
    except NotImplementedError:
        # Encrypted in a way a password doesn't open: for people's certificates.
        from pdfmanager import forpeople

        if forpeople.is_for_people(path):
            raise PdfPasswordError(f"{path} {forpeople.NOT_READABLE}") from None
        raise PdfPasswordError(f"{path} is protected in a way ZPDF can't open") from None
    except (PyPdfError, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        reader = _mended(path, password)
        if reader is None:
            raise PdfCorruptError(f"{path} is not a readable PDF ({exc})") from None
    if reader.is_encrypted:
        # A file with only an owner password (printing or copying restricted)
        # opens with an empty password, also when a password meant for another
        # file of the batch was given.
        for candidate in dict.fromkeys([password or "", ""]):
            try:
                ok = reader.decrypt(candidate)
            except (PyPdfError, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
                raise PdfCorruptError(f"{path} has a damaged encryption header ({exc})") from None
            if ok:
                break
        else:
            if password is None:
                raise PdfPasswordError(f"{path} is encrypted; supply a password")
            raise PdfPasswordError(f"wrong password for {path}")
    try:
        len(reader.pages)
    except (PyPdfError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        mended = _mended(path, password)
        if mended is not None:
            return mended
        raise PdfCorruptError(f"{path} is not a readable PDF ({exc})") from None
    return reader


def open_pypdf(path, password=None, *, raw=False):
    """Open ``path`` with ``pypdf.PdfReader``.

    When ``raw=False`` (default), uses ``open_pdf`` (falling back to qpdf
    mending when a broken xref/trailer can be recovered). When ``raw=True``, reads
    the raw file directly with ``strict=False`` and requires ``/Size`` in the trailer.
    """
    if not raw:
        open_fn = getattr(sys.modules.get("pdfmanager.core"), "open_pdf", open_pdf)
        return open_fn(path, password)

    try:
        reader = PdfReader(str(path), strict=False)
        if "/Size" not in reader.trailer:
            raise PdfCorruptError(f"{path} has no valid PDF trailer (/Size missing)")
        if reader.is_encrypted:
            for candidate in dict.fromkeys([password or "", ""]):
                if reader.decrypt(candidate):
                    break
            else:
                if password is None:
                    raise PdfPasswordError(f"{path} is encrypted; supply a password")
                raise PdfPasswordError(f"wrong password for {path}")
        len(reader.pages)
        return reader
    except (PdfCorruptError, PdfPasswordError):
        raise
    except (PyPdfError, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        raise PdfCorruptError(f"{path} is not a readable PDF ({exc})") from exc


def is_raw_pypdf_readable(path, password=None) -> bool:
    """Return True when raw ``path`` opens cleanly with pypdf without xref reconstruction."""
    try:
        open_pypdf(path, password, raw=True)
        return True
    except (PdfCorruptError, PdfPasswordError, OSError):
        return False


@contextlib.contextmanager
def open_qpdf(path, password=None, **kwargs):
    """Context manager opening ``path`` with pikepdf (qpdf) and mapping errors cleanly."""
    import pikepdf

    opener = getattr(sys.modules.get("pdfmanager.core"), "open_pikepdf", open_pikepdf)
    try:
        pdf = opener(path, password, **kwargs)
    except pikepdf.PasswordError:
        if password is None:
            raise PdfPasswordError(f"{path} is encrypted; supply a password") from None
        raise PdfPasswordError(f"wrong password for {path}") from None
    except pikepdf.PdfError as exc:
        raise PdfCorruptError(f"{path} is damaged ({exc})") from None
    try:
        yield pdf
    finally:
        pdf.close()


def text_by_char(textpage):
    """The page's text with exactly one character for each of pdfium's, so
    that ``text[i]`` is the one whose box or font has index ``i``. The text
    pdfium gives in one piece can leave some out (those with no Unicode
    value) and joins the two halves of others, which shifts all that follow."""
    text, count = textpage.get_text_range(), textpage.count_chars()
    if len(text) == count:
        return text
    import pypdfium2.raw as raw

    codes = [raw.FPDFText_GetUnicode(textpage.raw, i) for i in range(count)]
    out = []
    for i, code in enumerate(codes):
        after = codes[i + 1] if i + 1 < count else 0
        if 0xD800 <= code < 0xDC00 <= after < 0xE000:
            code = 0x10000 + ((code - 0xD800) << 10) + (after - 0xDC00)
        elif 0xD800 <= code < 0xE000 or code > 0x10FFFF:
            code = 0  # (the second half, or nothing at all)
        elif 0x93 <= code <= 0x97:
            code = ord(bytes([code]).decode("cp1252"))  # (quotes and dashes of Windows, left out as control characters)
        out.append(chr(code))
    return "".join(out)


def show_whole_page(page):
    """A pdfium ``page`` whose crop box lies outside its media box has no
    size at all; such a page is shown whole (as pdf.js and Acrobat do)."""
    width, height = page.get_size()
    if width < 1 or height < 1:
        x0, y0, x1, y1 = page.get_mediabox()
        if abs(x1 - x0) >= 1 and abs(y1 - y0) >= 1:
            page.set_cropbox(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    return page


def render_scale(page, scale, limit=None):
    """``scale`` for drawing the pdfium ``page``, made smaller if the page
    would come out with more than MAX_RENDER_PIXELS pixels."""
    limit = limit or getattr(sys.modules.get("pdfmanager.core"), "MAX_RENDER_PIXELS", MAX_RENDER_PIXELS)
    w, h = show_whole_page(page).get_size()
    area = max(1.0, abs(w * h))
    if area * scale * scale > limit:
        scale = math.sqrt(limit / area)
    return scale


class PdfiumDocument:
    """Thread-locked wrapper around an open ``pypdfium2.PdfDocument``."""

    def __init__(self, doc, path, page_count: int):
        self._doc = doc
        self.path = path
        self._page_count = page_count

    def __len__(self) -> int:
        return self._page_count

    def page_size(self, index: int) -> tuple[float, float]:
        import pypdfium2 as pdfium

        lock = getattr(sys.modules.get("pdfmanager.core"), "PDFIUM_LOCK", PDFIUM_LOCK)
        show_fn = getattr(sys.modules.get("pdfmanager.core"), "show_whole_page", show_whole_page)
        with lock:
            page = None
            try:
                page = show_fn(self._doc[index])
                w, h = page.get_size()
                return float(w), float(h)
            except pdfium.PdfiumError as exc:
                raise PdfEngineError(f"{self.path} page {index + 1} can't be rendered ({exc})") from None
            finally:
                if page is not None:
                    page.close()

    def render_page(self, index: int, dpi: float = 150.0, *, max_pixels: int | None = None):
        import pypdfium2 as pdfium

        lock = getattr(sys.modules.get("pdfmanager.core"), "PDFIUM_LOCK", PDFIUM_LOCK)
        show_fn = getattr(sys.modules.get("pdfmanager.core"), "show_whole_page", show_whole_page)
        scale_fn = getattr(sys.modules.get("pdfmanager.core"), "render_scale", render_scale)
        with lock:
            page = None
            try:
                page = show_fn(self._doc[index])
                scale = scale_fn(page, dpi / 72, limit=max_pixels)
                image = page.render(scale=scale).to_pil()
                return image, scale
            except pdfium.PdfiumError as exc:
                raise PdfEngineError(f"{self.path} page {index + 1} can't be rendered ({exc})") from None
            finally:
                if page is not None:
                    page.close()

    def extract_page_text(self, index: int) -> str:
        import pypdfium2 as pdfium

        lock = getattr(sys.modules.get("pdfmanager.core"), "PDFIUM_LOCK", PDFIUM_LOCK)
        show_fn = getattr(sys.modules.get("pdfmanager.core"), "show_whole_page", show_whole_page)
        with lock:
            page = None
            textpage = None
            try:
                page = show_fn(self._doc[index])
                textpage = page.get_textpage()
                return textpage.get_text_range() or ""
            except pdfium.PdfiumError as exc:
                raise PdfEngineError(f"{self.path} page {index + 1} text extraction failed ({exc})") from None
            finally:
                if textpage is not None:
                    textpage.close()
                if page is not None:
                    page.close()


@contextlib.contextmanager
def open_pdfium(path, password=None):
    """Context manager opening a PDF via pypdfium2 under ``PDFIUM_LOCK``."""
    import pypdfium2 as pdfium

    lock = getattr(sys.modules.get("pdfmanager.core"), "PDFIUM_LOCK", PDFIUM_LOCK)
    with lock:
        try:
            doc = pdfium.PdfDocument(str(path), password=password)
        except pdfium.PdfiumError as exc:
            msg = str(exc)
            if "password" in msg.lower():
                raise PdfPasswordError(f"{path} can't be rendered ({msg})") from None
            raise PdfEngineError(f"{path} can't be rendered ({msg})") from None
        try:
            count = len(doc)
        except Exception:
            doc.close()
            raise
    wrapper = PdfiumDocument(doc, path=path, page_count=count)
    try:
        yield wrapper
    finally:
        with lock:
            doc.close()
