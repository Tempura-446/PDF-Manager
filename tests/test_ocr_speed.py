# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""OCR speed: table cells read without the detector, and the Fast quality
(docs/superpowers/plans/2026-12-19-ocr-speed.md)."""
from PIL import Image, ImageDraw

import ocrpages
from pdfmanager import ocrtables
from pdfmanager.ocr.engines import Line
from pdfmanager.textlayer import Word


def _counter(result):
    calls = []

    def fn(crop):
        calls.append(crop.size)
        return result

    return fn, calls


def _inside(quad, box, slack=1):
    return all(box[0] - slack <= x <= box[2] + slack and box[1] - slack <= y <= box[3] + slack for x, y in quad)


def _cell_texts(lines, table):
    """{(row, col): [text, ...]} for the lines whose centre falls in a cell."""
    out = {}
    for line in lines:
        cx = sum(p[0] for p in line.quad) / 4
        cy = sum(p[1] for p in line.quad) / 4
        for r, row in enumerate(table["cells"]):
            for c, box in enumerate(row):
                if box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
                    out.setdefault((r, c), []).append(line.text)
    return out


def test_one_line_cells_are_read_without_the_detector():
    image = ocrpages.ruled_table()[0]
    table = ocrtables.detect_ruled_tables(image)[0]
    read_crop, crop_calls = _counter([])
    read_line, line_calls = _counter(("X", 0.99))
    lines = ocrtables.refine_tables(image, [], read_crop_fn=read_crop, read_line_fn=read_line)
    assert crop_calls == []
    assert line_calls, "the inked cells are read"
    texts = _cell_texts(lines, table)
    assert len(texts) == len(line_calls)
    assert all(v == ["X"] for v in texts.values())
    for line in lines:
        assert any(_inside(line.quad, box) for row in table["cells"] for box in row)


def test_unsure_line_reads_fall_back_to_the_full_read():
    image = ocrpages.ruled_table()[0]
    read_crop, crop_calls = _counter([])
    read_line, line_calls = _counter(("X", 0.5))
    ocrtables.refine_tables(image, [], read_crop_fn=read_crop, read_line_fn=read_line, max_cell_retries=999)
    assert line_calls and len(crop_calls) == len(line_calls)


def _grid(rows, cols, texts, size=(1400, 900)):
    """A white page with a ruled grid at the given rule positions and
    ``texts``: {(row, col): [line, ...]} drawn in each cell."""
    image = Image.new("L", size, 255)
    draw = ImageDraw.Draw(image)
    for y in rows:
        draw.rectangle((cols[0], y, cols[-1], y + 3), fill=0)
    for x in cols:
        draw.rectangle((x, rows[0], x + 3, rows[-1] + 3), fill=0)
    font = ocrpages._font(36)
    for (r, c), cell_lines in texts.items():
        for k, text in enumerate(cell_lines):
            draw.text((cols[c] + 20, rows[r] + 14 + 52 * k), text, font=font, fill=0)
    return image


def test_two_line_cells_keep_the_full_read():
    rows, cols = [100, 220, 380], [100, 700, 1300]
    image = _grid(rows, cols, {(0, 0): ["Name"], (0, 1): ["Address"],
                               (1, 0): ["Ann Lee"], (1, 1): ["12 High Street", "Leeds"]})
    page_line = Line("Name", [(120, 114), (240, 114), (240, 154), (120, 154)], 0.3,
                     [Word("Name", [(120, 114), (240, 114), (240, 154), (120, 154)], 0.3)])
    read_crop, crop_calls = _counter([])
    read_line, line_calls = _counter(("X", 0.99))
    ocrtables.refine_tables(image, [page_line], read_crop_fn=read_crop, read_line_fn=read_line)
    assert len(crop_calls) == 1  # the address cell: two lines
    assert len(line_calls) == 3


def test_slivers_are_not_reread():
    rows, cols = [100, 200, 210, 330], [100, 700, 1300]  # a 10 px band between double rules
    image = _grid(rows, cols, {(0, 0): ["Item"], (0, 1): ["Qty"], (2, 0): ["Pens"], (2, 1): ["4"]})
    table = ocrtables.detect_ruled_tables(image)[0]
    band = [r for r in range(len(table["rows"]) - 1) if table["rows"][r + 1] - table["rows"][r] < 20]
    read_crop, crop_calls = _counter([])
    read_line, line_calls = _counter(("X", 0.99))
    lines = ocrtables.refine_tables(image, [], read_crop_fn=read_crop, read_line_fn=read_line)
    texts = _cell_texts(lines, table)
    assert not any(r in band for r, _c in texts)
    assert crop_calls == [] and len(line_calls) == 4


def test_a_specked_empty_cell_is_not_read_twice():
    rows, cols = [100, 200, 300], [100, 700, 1300]
    image = _grid(rows, cols, {(0, 0): ["Item"], (0, 1): ["Qty"], (1, 0): ["Subtotal"]})
    draw = ImageDraw.Draw(image)
    for k in range(12):  # scanner speckle in the empty cell
        draw.point((900 + 7 * k, 250 + (k % 3)), fill=0)
    read_crop, crop_calls = _counter([])

    def read_line(crop):
        return ("|", 0.6) if crop.width < 200 else ("X", 0.99)

    ocrtables.refine_tables(image, [], read_crop_fn=read_crop, read_line_fn=read_line)
    assert crop_calls == []
