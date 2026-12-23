# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Image-to-PDF, PDF-to-image rendering, render-scale safety limits, and OCR wrapper."""

import collections
import concurrent.futures
import os
import tempfile
from pathlib import Path

from pypdf import PdfWriter

from pdfmanager import progress
from pdfmanager.engines import (  # noqa: F401
    MAX_RENDER_PIXELS, PDFIUM_LOCK, open_pdfium, render_scale, show_whole_page,
    text_by_char,
)
from pdfmanager.errors import PdfManagerError
from pdfmanager.pageranges import parse_page_ranges
from pdfmanager.core.io import _write, open_pdf
from pdfmanager.core.geometry import parse_paper_size
from pdfmanager.core.stamp import pdf_canvas

# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------

MAX_IMAGE_FRAMES = 500


def images_to_pdf(images, output, size=None, margin=0):
    """Save one or more images as a PDF, one image per page.

    Without ``size`` each page matches its image (at the image's DPI, or 72).
    With ``size`` images are fitted onto that paper size, orientation chosen
    per image, with ``margin`` points of padding."""
    from PIL import Image
    from reportlab.lib.utils import ImageReader

    if not images:
        raise PdfManagerError("no images given")
    if size:
        base_pw, base_ph = parse_paper_size(size)
        if base_pw - 2 * margin <= 0 or base_ph - 2 * margin <= 0:
            raise PdfManagerError("margin is too large for the chosen paper size")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".part", dir=output.parent)
    os.close(fd)
    try:
        c = pdf_canvas(tmp_name)
        total_imgs = len(images)
        for img_idx, img_path in enumerate(images):
            progress.report(img_idx, total_imgs, "image")
            try:
                opened = Image.open(img_path)
            except (OSError, ValueError) as exc:  # not a picture, or a damaged one
                raise PdfManagerError(f"{img_path} is not a picture ({exc})") from None
            with opened as source:
                turn = _jpeg_turn(source)
                # A scanner's TIFF holds a page per frame. A camera's MPO also
                # has several, but they are other views of the same photo.
                frames = 1 if source.format == "MPO" else min(MAX_IMAGE_FRAMES, getattr(source, "n_frames", 1))
                for frame in range(frames):
                    progress.check()
                    if frame:
                        source.seek(frame)
                    # Pillow gives TIFF resolutions as fractions, and emits (1, 1) when
                    # TIFF ResolutionUnit is None; ignore implausible DPI outside [10, 10000].
                    dpi_x, dpi_y = (float(v) if v and 10.0 <= float(v) <= 10000.0 else 72.0
                                    for v in (source.info.get("dpi") or (72, 72))[:2])
                    if turn is None:
                        source.load()
                        im = _page_image(source)
                        pixels = im.size
                    else:  # a JPEG goes in as it is: no quality lost, and many times smaller
                        im = ImageReader(str(img_path))
                        pixels = source.size[::-1] if turn in (90, 270) else source.size
                        if turn in (90, 270):
                            dpi_x, dpi_y = dpi_y, dpi_x
                    iw, ih = pixels[0] * 72 / dpi_x, pixels[1] * 72 / dpi_y
                    if size:
                        pw, ph = parse_paper_size(size)
                        if (iw > ih) != (pw > ph):
                            pw, ph = ph, pw
                        s = min((pw - 2 * margin) / iw, (ph - 2 * margin) / ih)
                        dw, dh = iw * s, ih * s
                        x, y = (pw - dw) / 2, (ph - dh) / 2
                    else:
                        pw, ph = iw + 2 * margin, ih + 2 * margin
                        if max(pw, ph) > 14400.0:
                            scale = 14400.0 / max(pw, ph)
                            pw, ph = pw * scale, ph * scale
                            dw, dh = iw * scale, ih * scale
                            x, y = margin * scale, margin * scale
                        else:
                            dw, dh, x, y = iw, ih, margin, margin
                    c.setPageSize((pw, ph))
                    if turn is None:
                        c.drawImage(ImageReader(im), x, y, width=dw, height=dh)
                    else:
                        _draw_turned(c, im, x, y, dw, dh, turn)
                    c.showPage()
        c.save()
        os.replace(tmp_name, output)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return output


# EXIF orientation -> degrees to turn the stored picture anticlockwise to
# show it upright (the mirrored orientations are left to Pillow).
_EXIF_TURNS = {1: 0, 3: 180, 6: 270, 8: 90}


def _jpeg_turn(source):
    """For a JPEG the PDF can show as it is (RGB or gray; Adobe CMYK
    JPEGs store their colours inverted), how far to turn it to be upright;
    None for any other picture."""
    if source.format != "JPEG" or source.mode not in ("RGB", "L"):
        return None
    return _EXIF_TURNS.get(source.getexif().get(0x0112, 1))


def _draw_turned(c, image, x, y, width, height, turn):
    """Draw ``image`` turned ``turn`` degrees anticlockwise to fill the
    ``width`` x ``height`` box at ``x``, ``y``."""
    c.saveState()
    c.translate(x + (width if turn in (90, 180) else 0), y + (height if turn in (180, 270) else 0))
    c.rotate(turn)
    sw, sh = (height, width) if turn in (90, 270) else (width, height)
    c.drawImage(image, 0, 0, width=sw, height=sh)
    c.restoreState()


def _page_image(im):
    """The picture as it should appear on the page: turned the way the
    camera recorded it, transparent parts on white, and 16-bit scans and
    palettes brought to 8 bits."""
    from PIL import Image, ImageOps

    im = ImageOps.exif_transpose(im) or im
    if im.mode.startswith("I"):  # 16-bit (or wider) grayscale: scale, don't clip
        im = im.convert("I").point(lambda v: v / 256).convert("L")
    elif im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        im = Image.new("RGB", rgba.size, "white")
        im.paste(rgba, mask=rgba.getchannel("A"))
    if im.mode not in ("RGB", "L", "CMYK"):
        im = im.convert("RGB")
    return im


def ocr(path, output, language="eng", force=False, deskew=False, password=None, engine="auto",
        rotate=True, quality=None, report=None, workers=None):
    """Add a searchable, selectable text layer to scanned pages.

    ``engine`` is "auto" (the built-in engine when it is installed, else
    Tesseract), "builtin" (PP-OCR through rapidocr; needs the ``ocr`` extra)
    or "tesseract" (OCRmyPDF and the Tesseract program; the ``tesseract``
    extra). Pages that already have text are left alone unless ``force`` is
    set, in which case they are rasterised and recognised again.
    ``language`` uses Tesseract's codes, joined with '+' for several (e.g.
    "eng+deu"); the built-in engine reads English, most European languages,
    Chinese and Japanese unasked, and fetches a reading model once for
    Russian, Korean, Arabic, Hindi and other scripts (see ocr.script_for).
    ``rotate`` turns sideways and upside-down pages upright.
    ``quality`` is "standard" (built-in), "fast" (quickest: finds text on a
    smaller copy of the page and skips the extra passes, slightly less
    accurate), "best" (larger models, fetched once, slower) or None (use
    the Settings default).
    ``report`` is an optional dict filled with per-page OCR stats and
    unsure-word counts.
    ``workers`` is the number of worker processes for parallel page OCR
    (None sizes the pool automatically to CPU cores and memory; 1 runs
    sequentially)."""
    from pdfmanager import ocr as _ocr  # it uses this module

    return _ocr.run(path, output, language=language, force=force, deskew=deskew,
                    password=password, engine=engine, rotate=rotate, quality=quality,
                    report=report, workers=workers)


def pdf_to_images(path, outdir, dpi=150, fmt="png", pages=None, password=None):
    """Render pages to image files with pypdfium2 (parallel image encoding)."""
    outdir = Path(outdir)
    open_pdf(path, password)  # a plain error for a damaged file or a wrong password

    fmt_lower = str(fmt or "png").strip().lower()
    workers = min(4, max(1, os.cpu_count() or 2))
    max_in_flight = workers * 2

    def _save_image(image, target, shown_dpi):
        if fmt_lower in ("jpg", "jpeg") and image.mode != "RGB":
            image = image.convert("RGB")
        image.save(target, dpi=(shown_dpi, shown_dpi))  # so the pictures keep their size
        return target

    with open_pdfium(path, password) as doc:
        total = len(doc)
        indices = list(parse_page_ranges(pages, total) if pages else range(total))
        outdir.mkdir(parents=True, exist_ok=True)
        width = len(str(max(1, total)))
        written, notes_said = [], []
        if len(indices) <= 1 or workers == 1:
            for n, i in enumerate(indices):
                progress.report(n, len(indices), "page")
                image, scale = doc.render_page(i, dpi=dpi)
                if scale < dpi / 72 and not notes_said:
                    notes_said.append(i)
                    progress.say(f"page {i + 1} is very large: drawn at {scale * 72:.0f} dpi")
                target = outdir / f"{Path(path).stem}_{i + 1:0{width}d}.{fmt}"
                written.append(_save_image(image, target, round(scale * 72, 2)))
            return written

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
        pending = collections.deque()
        try:
            for n, i in enumerate(indices):
                progress.report(n, len(indices), "page")
                image, scale = doc.render_page(i, dpi=dpi)
                if scale < dpi / 72 and not notes_said:
                    notes_said.append(i)
                    progress.say(f"page {i + 1} is very large: drawn at {scale * 72:.0f} dpi")
                target = outdir / f"{Path(path).stem}_{i + 1:0{width}d}.{fmt}"
                pending.append(pool.submit(_save_image, image, target, round(scale * 72, 2)))
                if len(pending) >= max_in_flight:
                    written.append(pending.popleft().result())
            while pending:
                progress.check()
                written.append(pending.popleft().result())
            pool.shutdown(wait=True)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        return written
