# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""What is drawn on a page, and the grids its lines make (for PDF → Word)."""

import pikepdf
import pypdfium2 as pdfium
import pytest

from pdfmanager import drawn, layout


def things(tmp_path, content, rotate=0, size=(300, 400)):
    path = tmp_path / "a.pdf"
    with pikepdf.new() as pdf:
        page = pdf.add_blank_page(page_size=size)
        page.obj.Contents = pdf.make_stream(content.encode())
        if rotate:
            page.obj.Rotate = rotate
        pdf.save(path)
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[0]
        return drawn.read(page, layout.Geometry(layout._shown_box(page), page.get_rotation()))
    finally:
        doc.close()


def near(thing, *box, tol=0.3):
    return all(abs(a - b) <= tol for a, b in zip(thing[:4], box))


def test_lines_boxes_and_art_are_told_apart(tmp_path):
    line, bar, frame, box, curve = things(tmp_path, """
        1 0 0 RG 2 w 50 300 m 250 300 l S
        0 0 1 rg 50 250 200 1.5 re f
        0 G 1 w 50 150 100 50 re S
        0.5 g 160 150 100 50 re f
        1 w 50 50 m 100 90 150 90 200 50 c S""")
    assert isinstance(line, drawn.Stroke) and line.level and near(line, 50, 100, 250, 100)
    assert line.width == pytest.approx(2) and line.color == (255, 0, 0)
    assert isinstance(bar, drawn.Stroke) and near(bar, 50, 149.25, 250, 149.25) and bar.color == (0, 0, 255)
    assert isinstance(frame, drawn.Box) and frame.fill is None and frame.stroke == (0, 0, 0)
    assert near(frame, 50, 200, 150, 250)
    assert isinstance(box, drawn.Box) and box.stroke is None and abs(box.fill[0] - 128) <= 1
    assert isinstance(curve, drawn.Art) and not curve.picture


def test_a_frame_of_two_boxes_and_a_dashed_line(tmp_path):
    frame, dashed = things(tmp_path, """
        0 g 50 50 200 100 re 51 51 198 98 re f*
        [3 2] 0 d 0 G 50 300 m 250 300 l S""")
    assert isinstance(frame, drawn.Box) and frame.stroke == (0, 0, 0) and frame.width == pytest.approx(1)
    assert dashed.dashed


def test_what_is_clipped_away_or_see_through_is_not_there(tmp_path):
    cut, = things(tmp_path, """
        q 0 0 100 400 re W n 0 G 50 300 m 250 300 l S 150 200 m 250 200 l S Q""")
    assert near(cut, 50, 100, 100, 100)


def test_a_turned_page_and_a_drawing_in_a_drawing(tmp_path):
    line, = things(tmp_path, "0 G 1 w 50 300 m 250 300 l S", rotate=90)
    assert not line.level and near(line, 300, 50, 300, 250)


# -- grids ------------------------------------------------------------------------------

def ruled(xs, ys, skip=()):
    """The lines of a grid, but for the pieces ``skip``: ("level" | "upright", edge, k)."""
    out = []
    for i, y in enumerate(ys):
        out += [drawn.Stroke(a, y, b, y, 1, (0, 0, 0)) for k, (a, b) in enumerate(zip(xs, xs[1:]))
                if ("level", i, k) not in skip]
    for i, x in enumerate(xs):
        out += [drawn.Stroke(x, a, x, b, 1, (0, 0, 0)) for k, (a, b) in enumerate(zip(ys, ys[1:]))
                if ("upright", i, k) not in skip]
    return out


def shape(grid):
    return [(c.row, c.col, c.rows, c.cols) for c in grid.cells]


def test_a_grid_has_all_its_cells_and_its_measures():
    things = ruled([50, 150, 200, 300], [100, 120, 160]) + [drawn.Stroke(50, 300, 300, 300, 1, (0, 0, 0))]
    (grid,), used = drawn_grids(things)
    assert grid.xs == [50, 150, 200, 300] and grid.ys == [100, 120, 160]
    assert shape(grid) == [(r, c, 1, 1) for r in range(2) for c in range(3)]
    assert all(set(c.borders) == {"top", "left", "bottom", "right"} for c in grid.cells)
    assert len(used) == len(things) - 1  # not the line below it


def drawn_grids(things, texts=()):
    from pdfmanager import grids

    return grids.find(things, texts)


def test_cells_without_a_line_between_them_are_one():
    things = ruled([0, 100, 200, 300], [0, 20, 40, 60], {("upright", 1, 0), ("level", 1, 2), ("level", 2, 2)})
    (grid,), _ = drawn_grids(things)
    assert shape(grid) == [(0, 0, 1, 2), (0, 2, 3, 1), (1, 0, 1, 1), (1, 1, 1, 1), (2, 0, 1, 1), (2, 1, 1, 1)]


def test_a_grid_open_at_its_sides_and_two_grids_apart():
    open_sides = ruled([50, 150, 250], [100, 120, 140], {("upright", i, k) for i in (0, 2) for k in (0, 1)})
    (grid,), _ = drawn_grids(open_sides)
    assert grid.xs == [50, 150, 250] and len(grid.cells) == 4
    assert set(grid.cells[0].borders) == {"top", "bottom", "right"}
    two, _ = drawn_grids(ruled([0, 50, 100], [0, 20]) + ruled([0, 50, 100], [40, 60]))
    assert len(two) == 2


def test_boxes_drawn_side_by_side_are_a_grid_and_one_box_is_not():
    row = [drawn.Box(20 * k, 0, 20 * k + 20, 20, None, (0, 0, 0), 1) for k in range(5)]
    (grid,), used = drawn_grids(row)
    assert len(grid.cells) == 5 and used == set(range(5))
    assert drawn_grids(row[:1]) == ([], set())


def test_a_chart_and_a_flow_diagram_are_no_grids():
    lines = ruled([0, 200], [0, 20, 40, 60, 80])
    bars = [drawn.Box(20 * k + 5, 80 - 13 * k - 5, 20 * k + 15, 80, (0, 0, 200), None, 0) for k in range(6)]
    assert drawn_grids(lines + bars, [(205, 0, 220, 8)]) == ([], set())
    boxes = [drawn.Box(x, y, x + 60, y + 30, None, (0, 0, 0), 1) for x, y in ((0, 0), (200, 0), (100, 200))]
    joins = [drawn.Stroke(60, 15, 200, 15, 1, (0, 0, 0)), drawn.Stroke(130, 15, 130, 200, 1, (0, 0, 0))]
    assert drawn_grids(boxes + joins) == ([], set())
