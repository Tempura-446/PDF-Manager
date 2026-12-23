# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Make Fillable on what real forms look like: tick boxes known only by their
shape, short blanks, dotted rules on scans, tables with label cells."""

import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from pdfmanager import formdetect


def _page(path, draw):
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica", 11)
    draw(c)
    c.showPage()
    c.save()
    return path


def _scan(path):
    """The same page as a picture only, as a scanner makes it."""
    page = pdfium.PdfDocument(str(path))[0]
    image = page.render(scale=200 / 72).to_pil().convert("L")
    out = path.with_name("scan-" + path.name)
    image.save(out, resolution=200)
    return out


def _found(path, *types):
    return [f for f in formdetect.detect(path).get(1, []) if not types or f["type"] in types]


def _covers(field, x, y):
    x0, y0, x1, y1 = field["rect"]
    return x0 <= x <= x1 and y0 <= y <= y1


def test_symbol_font_boxes_are_ticks_whatever_their_code(tmp_path):
    def draw(c):
        for i, name in enumerate(("Heating", "Cooling", "Power")):
            c.setFont("ZapfDingbats", 12)
            c.setLineWidth(0.5)
            # A solid square to go by its code, but only its outline is drawn.
            c.drawString(72 + i * 120, 600, "\u25a0", mode=1)
            c.setFont("Helvetica", 11)
            c.drawString(88 + i * 120, 600, name)
    ticks = _found(_page(tmp_path / "a.pdf", draw), "checkbox")
    assert [t["name"] for t in ticks] == ["Heating", "Cooling", "Power"]


@pytest.mark.parametrize("scanned", [False, True])
def test_drawn_circles_are_choices(tmp_path, scanned):
    def draw(c):
        c.drawString(72, 600, "Insured?")
        c.circle(150, 604, 6)
        c.drawString(162, 600, "Yes")
        c.circle(210, 604, 6)
        c.drawString(222, 600, "No")
    path = _page(tmp_path / "a.pdf", draw)
    found = _found(_scan(path) if scanned else path, "radio")
    assert len(found) == 2
    assert _covers(found[0], 150, 604) and _covers(found[1], 210, 604)
    if not scanned:
        assert [f["value"] for f in found] == ["Yes", "No"]


def test_letters_on_a_scan_are_not_tick_boxes(tmp_path):
    def draw(c):
        c.setFont("Helvetica-Bold", 20)
        c.drawString(72, 700, "REGISTRATION FORM FOR DOGS")
        c.setFont("Helvetica", 14)
        c.drawString(72, 660, "PO BOX 1209, Check the Order of Chapter 8 DECK")
        c.setFont("Times-Roman", 16)
        c.drawString(72, 630, "Chief Officer Declaration COMMON BOOK")
    assert _found(_scan(_page(tmp_path / "a.pdf", draw))) == []


def test_the_inside_of_a_large_letter_is_not_a_field(tmp_path):
    # Narrow round letters drawn as shapes: which font a system has decides
    # whether real ones look like this (on Windows they did).
    def draw(c):
        c.setLineWidth(1.8)
        for i in range(4):
            c.roundRect(72 + i * 16, 600, 8, 13, 2.5)
            c.line(84 + i * 16, 600, 84 + i * 16, 613)
    assert _found(_scan(_page(tmp_path / "a.pdf", draw))) == []


@pytest.mark.parametrize("scanned", [False, True])
def test_short_blanks_beside_text(tmp_path, scanned):
    def draw(c):
        c.drawString(72, 600, "Date:")
        for x0, x1 in ((104, 124), (130, 150), (156, 186)):
            c.line(x0, 598, x1, 598)
        c.drawString(125.5, 600, "/")
        c.drawString(151.5, 600, "/")
        c.line(300, 400, 320, 400)  # a stray stroke
        c.drawString(72, 500, "Open 9 \u2014 5 every day")
    path = _page(tmp_path / "a.pdf", draw)
    found = _found(_scan(path) if scanned else path, "text")
    assert len(found) == 3
    assert all(_covers(f, x, 603) for f, x in zip(found, (114, 140, 171)))


def test_scanned_dotted_rules_and_long_labelled_lines(tmp_path):
    def draw(c):
        c.drawString(72, 700, "Name:")
        c.line(108, 698, 550, 698)  # over 70% of the page, with a label
        c.drawString(72, 650, "Street")
        c.setDash(0.8, 2)
        c.line(108, 648, 400, 648)
        c.setDash()
        c.line(60, 600, 552, 600)  # a divider
        c.drawString(72, 560, "Ordinary words in a sentence that go on and on along the page.")
    found = _found(_scan(_page(tmp_path / "a.pdf", draw)))
    assert len(found) == 2
    assert _covers(found[0], 300, 703) and _covers(found[1], 250, 653)


def test_label_cells_and_figures_in_a_table_are_not_fields(tmp_path):
    def draw(c):
        for i, label in enumerate(("Applicant", "Address")):
            y = 600 - i * 40
            c.rect(72, y, 150, 40)
            c.rect(222, y, 300, 40)
            c.drawString(76, y + 28, label)
        c.rect(72, 400, 150, 40)
        c.drawCentredString(147, 416, "$175.00")
        c.rect(300, 400, 150, 20)
        c.drawString(304, 406, "$")
    found = _found(_page(tmp_path / "a.pdf", draw))
    assert [f["name"] for f in found[:2]] == ["Applicant", "Address"]
    assert len(found) == 3
    assert _covers(found[2], 400, 410) and found[2]["rect"][0] > 308


def test_boxes_with_digit_marks_and_tinted_boxes_with_a_question(tmp_path):
    def draw(c):
        c.drawString(72, 625, "Licence number")
        c.rect(72, 600, 180, 20)
        for k in range(1, 9):
            c.line(72 + 20 * k, 600, 72 + 20 * k, 607)
        c.setFillGray(0.92)
        c.rect(72, 400, 400, 120, stroke=0, fill=1)
        c.setFillGray(0)
        c.drawString(80, 503, "What is the story you want to tell?")
    found = _found(_page(tmp_path / "a.pdf", draw))
    assert [f["type"] for f in found] == ["text", "multiline"]
    assert found[0]["rect"][2] - found[0]["rect"][0] > 170
    assert found[1]["rect"][3] < 503 and _covers(found[1], 270, 440)


def test_ruled_lines_with_captions_under_them_on_a_scan(tmp_path):
    def draw(c):
        for i, caption in enumerate(("Company", "Street", "Contact person")):
            c.setFont("Helvetica", 11)
            c.line(72, 600 - i * 26, 540, 600 - i * 26)
            c.setFont("Helvetica", 6)
            c.drawString(73, 593 - i * 26, caption)
    found = _found(_scan(_page(tmp_path / "a.pdf", draw)), "text")
    assert len(found) == 3
    assert all(_covers(f, 300, 604 - i * 26) for i, f in enumerate(found))


def test_tick_boxes_with_a_drop_shadow_on_a_scan(tmp_path):
    def draw(c):
        for x in (72, 172):
            c.setFillGray(0)
            c.rect(x + 1.6, 598.4, 10, 10, stroke=0, fill=1)
            c.setFillGray(1)
            c.rect(x, 600, 10, 10, stroke=1, fill=1)
            c.setFillGray(0)
            c.drawString(x + 18, 601, "Choice")
    found = _found(_scan(_page(tmp_path / "a.pdf", draw)))
    assert [f["type"] for f in found] == ["checkbox", "checkbox"]


# -- found in review after 3.4.1 -------------------------------------------------------------

def _grid(c, widths, rows, x=72, y=600, height=24):
    """A ruled table; ``rows`` are the texts of its cells."""
    edges = [x]
    for w in widths:
        edges.append(edges[-1] + w)
    for i in range(len(rows) + 1):
        c.line(x, y - i * height, edges[-1], y - i * height)
    for e in edges:
        c.line(e, y, e, y - len(rows) * height)
    for i, row in enumerate(rows):
        for e, text in zip(edges, row):
            c.drawString(e + 4, y - i * height - 15, text)


def test_labels_over_a_page_sized_background_are_not_fields(tmp_path):
    def draw(c):
        c.drawImage(ImageReader(Image.new("RGB", (306, 396), (250, 250, 245))), 0, 0, 612, 792)
        _grid(c, [120, 200], [("Name", ""), ("Street", ""), ("Phone", "")])
    path = _page(tmp_path / "a.pdf", draw)
    assert [f["name"] for f in _found(path)] == ["Name", "Street", "Phone"]
    quick = formdetect.detect(path, quick=True).get(1, [])
    assert [f["name"] for f in quick] == ["Name", "Street", "Phone"]


def test_the_space_above_a_table_of_many_columns_is_not_a_field(tmp_path):
    head = ("Item", "Size", "Unit", "Cost", "Total")
    path = _page(tmp_path / "a.pdf", lambda c: _grid(c, [60] * 5, [head, ("abc",) * 5]))
    assert _found(path) == []


def test_a_label_cell_names_its_field_in_reading_order(tmp_path):
    path = _page(tmp_path / "a.pdf", lambda c: _grid(c, [120, 200], [("Zip code", ""), ("Emergency contact", "")]))
    assert [f["name"] for f in _found(path)] == ["Zip code", "Emergency contact"]


def test_short_values_in_a_filled_table_are_not_the_start_of_a_blank(tmp_path):
    path = _page(tmp_path / "a.pdf", lambda c: _grid(c, [80] * 3, [("1.", "No", "12")] * 4))
    assert _found(path) == []
    path = _page(tmp_path / "b.pdf", lambda c: _grid(c, [80, 80], [("Rent", "$"), ("Food", "$")]))
    assert len(_found(path)) == 2


def test_a_box_with_room_of_its_own_keeps_its_field_beside_an_empty_one(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 7)
        _grid(c, [200, 200], [("", "")], height=50)
        c.drawString(75, 591, "Address")
        c.setFont("Helvetica", 10)
        _grid(c, [240, 120], [("Name:", "")], y=500)
    names = [f["name"] for f in _found(_page(tmp_path / "a.pdf", draw))]
    assert len(names) == 4 and "Address" in names and "Name" in names


def test_the_parts_of_a_split_date_are_not_whole_dates(tmp_path):
    def draw(c):
        c.drawString(72, 600, "Date:")
        for i, x in enumerate((104, 131, 158)):
            c.line(x, 598, x + 20, 598)
            if i < 2:
                c.drawString(x + 22, 600, "/")
        c.drawString(72, 560, "Date:")
        c.line(104, 558, 204, 558)
    found = _found(_page(tmp_path / "a.pdf", draw))
    assert [f.get("format") for f in found] == [None, None, None, "date"]


@pytest.mark.parametrize("size", [8, 10, 12])
def test_underscore_dates_get_a_field_for_each_part(tmp_path, size):
    def draw(c):
        c.setFont("Helvetica", size)
        c.drawString(72, 600, "Date: __/__/____")
    assert len(_found(_page(tmp_path / "a.pdf", draw))) == 3
