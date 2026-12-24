# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Scan compression engine: a scanned page as three small pictures.

A scan saved as one JPEG can only shrink by losing resolution, which
blurs its text. Split instead into

- a text shape: 1 bit a pixel at the scan's own resolution, marking the ink;
- a background: the paper with the ink taken out, at low resolution;
- an ink colour picture, at very low resolution: what colour the ink is
  (so a red stamp stays red),

the page is as small and its text stays sharp. This module does the
splitting and knows nothing of PDF; imaging.py puts the layers in the file.
"""
import io
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

# Ink is darker than the paper around it by the larger of these.
INK_MARGIN = 30      # grey levels
INK_SHARE = 0.22     # of the paper's brightness
# An ink pixel needs this many ink pixels among the 8 around it: scanner
# speckle in the text shape costs more than all the text.
NEIGHBOURS = 4
# Photographs: looked for in cells this size. A cell is picture when more
# of it is "ink" than text ever covers, or its paper is dark.
CELL_INCH = 1 / 6
PICTURE_INK = 0.45
PICTURE_DARK = 110
PICTURE_PAGE = 0.60  # more picture than this: not a text scan
MAX_INK = 0.35       # more ink than this: not a text scan
MASK_DPI = 300       # the text shape is no finer than this


@dataclass
class Layers:
    mask: Image.Image         # mode "1", 0 where there is ink
    background: Image.Image   # "L" or "RGB"
    ink: Image.Image          # "L" or "RGB"
    picture_share: float      # of the page taken by photographs, 0 to 1


def _grown(flags, by=1):
    """Boolean array with every true cell spread to its neighbours."""
    padded = np.pad(flags, by)
    out = np.zeros_like(flags)
    h, w = flags.shape
    for dy in range(2 * by + 1):
        for dx in range(2 * by + 1):
            out |= padded[dy:dy + h, dx:dx + w]
    return out


def _neighbours(flags):
    """How many of the 8 pixels around each are set."""
    padded = np.pad(flags.astype(np.uint8), 1)
    h, w = flags.shape
    total = np.zeros((h, w), np.uint8)
    for dy in range(3):
        for dx in range(3):
            if (dy, dx) != (1, 1):
                total += padded[dy:dy + h, dx:dx + w]
    return total


def _block_sums(values, size):
    """Sums (whole numbers) over blocks of ``size`` pixels of a 2-D bool or
    uint8 array whose sides are multiples of it: down the columns first,
    several times faster than both ways at once."""
    h, w = values.shape
    down = values.reshape(h // size, size, w).sum(1, dtype=np.uint16 if size <= 256 else np.uint32)
    return down.reshape(h // size, w // size, size).sum(2, dtype=np.uint32)


def _filled(values, have):
    """``values`` (rows x columns x bands, 0 where not ``have``) with each
    missing cell the mean of those around it, from the known ones outward:
    a ring of cells at a time."""
    rows, cols, bands = values.shape
    wide = cols + 2  # with an empty cell all around
    cells = np.zeros(((rows + 2) * wide, bands), np.float32)
    known, inside = np.zeros((rows + 2, wide), bool), np.zeros((rows + 2, wide), bool)
    cells.reshape(rows + 2, wide, bands)[1:-1, 1:-1] = values
    known[1:-1, 1:-1], inside[1:-1, 1:-1] = have, True
    near = np.zeros_like(known)
    near[1:-1, 1:-1] = _grown(known)[1:-1, 1:-1] & ~have
    known, inside = known.ravel(), inside.ravel()
    around = [dy * wide + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
    ring = np.flatnonzero(near)
    while ring.size:
        total, count = np.zeros((ring.size, bands), np.float32), np.zeros(ring.size, np.float32)
        for step in around:
            total += cells[ring + step]
            count += known[ring + step]
        cells[ring] = total / count[:, None]
        known[ring] = True
        near = np.zeros(known.size, bool)
        for step in around:
            near[ring + step] = True
        ring = np.flatnonzero(near & inside & ~known)
    return cells.reshape(rows + 2, wide, bands)[1:-1, 1:-1]


def _block_mean(pixels, keep, size):
    """The picture (uint8, rows x columns x bands) reduced ``size`` times,
    each block the mean of its pixels where ``keep`` is set; blocks with
    none are filled in from the blocks around them. Worked a band at a
    time in whole numbers: a page is many millions of pixels."""
    h, w = keep.shape
    rows, cols = -(-h // size), -(-w // size)
    bands = pixels.shape[2]
    edge = ((0, rows * size - h), (0, cols * size - w))
    kept = np.pad(keep, edge)
    count = _block_sums(kept, size)
    have = count > 0
    out = np.zeros((rows, cols, bands), np.float32)
    for band in range(bands):
        values = np.where(kept, np.pad(pixels[..., band], edge), 0)
        total = _block_sums(values, size)
        out[..., band] = np.where(have, total / np.maximum(count, 1), 0)
    if not have.any():
        out[:] = pixels.reshape(-1, bands).mean(0)
        have = np.ones_like(have)
    if not have.all():
        out = _filled(out, have)
    out = out.clip(0, 255).astype(np.uint8)
    return Image.fromarray(out[..., 0], "L") if bands == 1 else Image.fromarray(out, "RGB")


def _cell_means(values, size):
    """Mean of ``values`` (2-D, bool or uint8) over cells of ``size`` pixels;
    cells cut off by the edge count what there is of them."""
    h, w = values.shape
    rows, cols = -(-h // size), -(-w // size)
    edge = ((0, rows * size - h), (0, cols * size - w))
    total = _block_sums(np.pad(values, edge), size)
    count = _block_sums(np.pad(np.ones((h, w), bool), edge), size)
    return total / np.maximum(count, 1)


def split(image, dpi, background_dpi, ink_dpi):
    """The layers of a scanned page, or None when it isn't a page of text
    to keep sharp (mostly photograph, nothing dark on it, light on dark).

    ``image`` is the picture ("L", "RGB" or "CMYK") and ``dpi`` the
    resolution it is shown at; ``background_dpi`` and ``ink_dpi`` are the
    resolutions of those two layers."""
    if image.mode == "CMYK":
        from pdfmanager import cmyk

        image = cmyk.to_rgb(image)
    elif image.mode not in ("L", "RGB"):
        image = image.convert("RGB")
    if dpi > MASK_DPI:
        scale = MASK_DPI / dpi
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.LANCZOS, reducing_gap=3.0)
        dpi = MASK_DPI
    grey = image.convert("L")
    if grey.width < 16 or grey.height < 16:
        return None
    # The paper's brightness around each point: the brightest nearby, smoothed.
    small = grey.resize((max(1, grey.width // 8), max(1, grey.height // 8)), Image.BILINEAR)
    paper = small.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(4))
    paper = np.asarray(paper.resize(grey.size, Image.BILINEAR))
    # Ink: darker than the paper by the margin. (In whole numbers: 16 bits hold it.)
    limit = paper.astype(np.int16) - np.maximum(INK_MARGIN, (INK_SHARE * paper).astype(np.int16))
    dark = np.asarray(grey) < limit
    del limit
    # Specks: fewer neighbours than a stroke has. A stroke is thinner on a
    # coarser scan (one pixel at 150 dpi), so the number goes with the
    # resolution; too high and thin strokes and decimal points go too.
    needed = max(1, int(NEIGHBOURS * (dpi / MASK_DPI) ** 2))
    ink = dark & (_neighbours(dark) >= needed)

    cell = max(4, round(dpi * CELL_INCH))
    picture = (_cell_means(ink, cell) > PICTURE_INK) | (_cell_means(paper, cell) < PICTURE_DARK)
    del paper
    picture_share = float(picture.mean())
    if picture_share > PICTURE_PAGE:
        return None
    if picture.any():
        spread = np.repeat(np.repeat(_grown(picture), cell, 0), cell, 1)[:ink.shape[0], :ink.shape[1]]
        ink &= ~spread
    share = float(ink.mean())
    if share == 0 or share > MAX_INK:
        return None

    pixels = np.asarray(image)
    if pixels.ndim == 2:
        pixels = pixels[..., None]
    # The background is the paper: what isn't ink or the soft edge around
    # it. Dark pixels that didn't make it into the text shape and don't
    # touch it (a dropped dot, a hairline) stay in the background: what is
    # dark on the scan is in one layer or the other, never painted over.
    paper_like = ~_grown(ink, 2) | (dark & ~_grown(ink, 1))
    background = _block_mean(pixels, paper_like, max(1, round(dpi / background_dpi)))
    del paper_like, dark
    colour = _block_mean(pixels, ink, max(1, round(dpi / ink_dpi)))
    mask = Image.fromarray(np.where(ink, 0, 255).astype(np.uint8), "L").convert("1", dither=Image.NONE)
    return Layers(mask, background, colour, picture_share)


def _strip(mask):
    """(the Group 4 data of ``mask`` written as a one-strip TIFF, its photometric tag)."""
    buf = io.BytesIO()
    mask.save(buf, "TIFF", compression="group4", tiffinfo={278: mask.height})
    data = buf.getvalue()
    with Image.open(io.BytesIO(data)) as tiff:
        offsets, counts = tiff.tag_v2[273], tiff.tag_v2[279]
        photometric = tiff.tag_v2.get(262)
    if len(offsets) != 1:
        raise ValueError("more than one strip")
    return data[offsets[0]:offsets[0] + counts[0]], photometric


def group4(mask):
    """CCITT Group 4 data of ``mask`` (mode "1", 0 = ink) for a PDF
    /CCITTFaxDecode stencil (/K -1, /BlackIs1 false) that paints the ink.
    None when this Pillow can't write Group 4."""
    try:
        data, photometric = _strip(mask)
        if photometric == 1:
            # Written with 0 as black, so the coder saw the ink as its
            # white: turn the picture over to make the ink the coder's black.
            data, _ = _strip(mask.point(lambda v: 255 - v))
        return data
    except Exception:
        return None
