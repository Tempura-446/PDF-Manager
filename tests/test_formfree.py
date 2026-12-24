# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Make Fillable: what a scanned form shows only faintly is found as well, and
charts, contents lists and filled tables get no fields."""

import random

import pypdfium2 as pdfium
import pytest
from PIL import Image
from test_formmarks import _covers, _found, _grid, _page, _scan

from pdfmanager import formdetect


# -- places to fill in that show only faintly ------------------------------------------

def test_a_scan_that_lies_askew_gives_the_fields_of_the_straight_page(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 11)
        c.setLineWidth(0.5)
        for i, name in enumerate(("Full name:", "Address:", "Telephone:", "Occupation:")):
            c.drawString(72, 680 - 40 * i, name)
            c.line(150, 678 - 40 * i, 520, 678 - 40 * i)
        _grid(c, [230, 230], [("", "")], y=440, height=40)
        c.drawString(76, 426, "Employer")
        c.drawString(306, 426, "Department")
        for i in range(8):
            c.drawString(72, 340 - 16 * i, "I confirm that what is written above is true and complete, as far as I know.")
    straight = _scan(_page(tmp_path / "a.pdf", draw))
    page = pdfium.PdfDocument(str(straight))[0]
    picture = page.render(scale=200 / 72).to_pil().convert("L")
    for angle in (0.6, -2.2):
        picture.rotate(angle, fillcolor=255, resample=Image.BICUBIC).save(tmp_path / "b.pdf", resolution=200)
        found = _found(tmp_path / "b.pdf")
        assert len(found) == len(_found(straight)) == 6
        turned = {round(f["rect"][2] - f["rect"][0]) for f in found if f["rect"][1] > 540}
        assert min(turned) >= 360  # each line as one field, from end to end


def test_pale_lines_on_a_scan(tmp_path):
    def draw(c):
        c.setStrokeGray(0.88)
        c.setLineWidth(0.7)
        for i, name in enumerate(("Name", "Street", "City")):
            c.drawString(72, 600 - 40 * i, name)
            c.line(130, 598 - 40 * i, 400, 598 - 40 * i)
    found = _found(_scan(_page(tmp_path / "a.pdf", draw)), "text")
    assert len(found) == 3 and all(_covers(f, 260, 603 - 40 * i) for i, f in enumerate(found))


def test_tinted_and_white_boxes_without_lines_on_a_scan(tmp_path):
    def draw(c):
        c.setFillGray(0.88)
        c.rect(150, 595, 250, 20, stroke=0, fill=1)      # tinted, on white paper
        c.rect(60, 440, 480, 90, stroke=0, fill=1)       # a tinted panel
        c.setFillGray(1)
        c.rect(150, 480, 250, 20, stroke=0, fill=1)      # with a white box in it
        c.setFillGray(0)
        c.drawString(72, 601, "Full name")
        c.drawString(72, 486, "Telephone")
    found = _found(_scan(_page(tmp_path / "a.pdf", draw)), "text")
    assert len(found) == 2 and _covers(found[0], 275, 605) and _covers(found[1], 275, 490)


@pytest.mark.parametrize("ground, slot", [(0.85, 1), (1, 0.85)])
def test_slots_for_letters_are_one_field(tmp_path, ground, slot):
    def draw(c):
        c.setFillGray(ground)
        c.rect(60, 560, 480, 60, stroke=0, fill=1)
        c.setFillGray(slot)
        for i in range(8):
            c.rect(150 + 16 * i, 580, 13, 18, stroke=0, fill=1)
        c.setFillGray(0)
        c.drawString(72, 585, "Postcode")
    found = _found(_scan(_page(tmp_path / "a.pdf", draw)))
    assert len(found) == 1 and _covers(found[0], 156, 589) and _covers(found[0], 268, 589)


def test_tinted_tick_boxes_without_an_outline(tmp_path):
    def draw(c):
        for i, name in enumerate(("Rent", "Own", "Other")):
            c.setFillGray(0.85)
            c.rect(72 + 90 * i, 600, 10, 10, stroke=0, fill=1)
            c.setFillGray(0)
            c.drawString(88 + 90 * i, 601, name)
    assert len(_found(_scan(_page(tmp_path / "a.pdf", draw)), "checkbox")) == 3


def test_two_labels_in_one_cell_of_a_form(tmp_path):
    def draw(c):
        c.rect(72, 600, 460, 22)
        c.drawString(76, 607, "Address:")
        c.drawString(330, 607, "City:")
    path = _page(tmp_path / "a.pdf", draw)
    for one in (path, _scan(path)):
        found = sorted(_found(one), key=lambda f: f["rect"][0])
        assert len(found) == 2, one.name
        assert _covers(found[0], 220, 611) and found[0]["rect"][2] < 331 and _covers(found[1], 450, 611)


def test_the_rows_of_a_form_divided_each_in_its_own_way(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 9)
        for i, (widths, row) in enumerate((([460], ["Owner name"]), ([260, 200], ["Home address", "Postcode"]),
                                           ([150, 150, 160], ["Birth date", "Mobile", "Home phone"]),
                                           ([230, 230], ["Employer", "Position"]),
                                           ([120, 340], ["Income", "Other income"]))):
            _grid(c, widths, [row], y=600 - 22 * i, height=22)
    found = _found(_page(tmp_path / "a.pdf", draw))
    assert [f["name"] for f in found][:3] == ["Owner name", "Home address", "Postcode"] and len(found) == 10


def test_the_same_print_in_every_cell_of_a_column_is_for_the_amounts(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 9)
        for i in range(5):
            y = 600 - 20 * i
            c.rect(72, y, 260, 20)
            c.rect(332, y, 120, 20)
            c.drawString(76, y + 6, f"Expense of kind {i + 1}")
            c.drawRightString(448, y + 6, ".00")
    found = _found(_page(tmp_path / "a.pdf", draw))
    assert len(found) == 5 and all(f["rect"][0] >= 331 and f["rect"][2] <= 437 for f in found)


# -- what isn't there to be filled in --------------------------------------------------

def test_the_grid_of_a_chart_is_no_form(tmp_path):
    def draw(c):
        _grid(c, [60] * 6, [[""] * 6] * 6)
        rnd = random.Random(3)
        path = c.beginPath()
        path.moveTo(72, 500)
        for i in range(1, 37):
            path.lineTo(72 + 10 * i, 540 + rnd.uniform(-45, 45))
        c.drawPath(path)
    assert _found(_page(tmp_path / "a.pdf", draw)) == []
    assert len(_found(_page(tmp_path / "b.pdf", lambda c: _grid(c, [60] * 6, [[""] * 6] * 6)))) == 36


def test_gaps_in_a_filled_table_are_no_fields_and_rows_for_more_are(tmp_path):
    rows = [(f"Item {i}", f"{i * 7}.50", f"{i * 3}", f"{i}%") for i in range(1, 11)]
    rows[3], rows[6] = ("Item 4", "", "12", "4%"), ("Item 7", "49.50", "", "")
    assert _found(_page(tmp_path / "a.pdf", lambda c: _grid(c, [120, 90, 90, 90], rows))) == []
    more = rows[:3] + [("", "", "", "")] * 3
    assert len(_found(_page(tmp_path / "b.pdf", lambda c: _grid(c, [120, 90, 90, 90], more)))) == 12


def test_dot_leaders_of_a_contents_list_lead_to_its_page_numbers(tmp_path):
    def contents(c):
        for i in range(5):
            c.drawString(72, 600 - 20 * i, f"Chapter {i + 1} " + "." * 116)
            c.drawRightString(500, 600 - 20 * i, str(11 * i + 3))
    path = _page(tmp_path / "a.pdf", contents)
    assert _found(path) == []
    assert formdetect.detect(path, quick=True) == {}

    def form(c):
        for i in range(5):
            c.drawString(72, 600 - 20 * i, f"Question {i + 1} " + "." * 90)
    assert len(_found(_page(tmp_path / "b.pdf", form))) == 5


def test_a_heading_whose_neighbour_wraps_has_no_place_of_its_own(tmp_path):
    def draw(c):
        c.setFont("Helvetica-Bold", 10)
        for x, w in ((72, 110), (182, 90), (272, 90)):
            c.rect(x, 560, w, 50)
        c.drawString(76, 598, "Classification")
        c.drawString(186, 598, "Hourly rate")
        for i, part in enumerate(("Monday to", "Friday,", "7am to", "7pm")):
            c.drawString(276, 599 - 11.5 * i, part)
        c.setFont("Helvetica", 10)
        _grid(c, [110, 90, 90], [(f"Level {i}", f"${i}9.50", f"${i}3.10") for i in range(1, 5)], y=536)
    assert _found(_page(tmp_path / "a.pdf", draw)) == []


def test_a_cell_tinted_in_two_pieces_is_one_cell(tmp_path):
    # As Word writes a tinted cell: the line of text, and the rest under it.
    def draw(c):
        c.setFillGray(0.85)
        for x, w in ((72, 150), (222, 150)):
            c.rect(x, 586, w, 14, stroke=0, fill=1)
            c.rect(x, 560, w, 26, stroke=0, fill=1)
        c.setFillGray(0)
        for x in (72, 222, 372):
            c.line(x, 560, x, 600)
        c.line(72, 600, 372, 600)
        c.line(72, 560, 372, 560)
        c.drawString(76, 589, "Classification")
        for i, part in enumerate(("Overtime after the", "first three hours", "of a day")):
            c.drawString(226, 589 - 12 * i, part)
    assert _found(_page(tmp_path / "a.pdf", draw)) == []


def test_the_rules_of_a_table_without_upright_lines(tmp_path):
    def table(c):
        for i, row in enumerate((("Variable", "Mean", "Count"), ("Age", "41.2", "415"), ("Income", "18.8", "415"))):
            for x, text in zip((72, 260, 420), row):
                c.drawString(x, 600 - 30 * i, text)
            c.line(72, 596 - 30 * i, 500, 596 - 30 * i)
    assert _found(_page(tmp_path / "a.pdf", table)) == []

    def form(c):
        for i in range(5):
            c.line(72, 596 - 30 * i, 500, 596 - 30 * i)
        for x, text in zip((72, 260, 420), ("Name:", "Age:", "City:")):
            c.drawString(x, 600, text)
    assert len(_found(_page(tmp_path / "b.pdf", form))) >= 5


def test_the_line_over_a_footnote(tmp_path):
    def draw(c):
        c.line(72, 120, 216, 120)
        c.setFont("Helvetica", 8)
        c.drawString(72, 108, "1 See the report of the year before.")
    assert _found(_page(tmp_path / "a.pdf", draw)) == []

    def signed(c):
        c.line(72, 120, 216, 120)
        c.drawString(72, 106, "Signature")
    assert len(_found(_page(tmp_path / "b.pdf", signed))) == 1


@pytest.mark.parametrize("ground", ["dark", "photo"])
def test_no_field_on_a_dark_or_uneven_ground_of_a_scan(tmp_path, ground):
    from reportlab.lib.utils import ImageReader

    def draw(c):
        if ground == "dark":
            c.setFillGray(0.3)
            c.rect(72, 500, 400, 60, stroke=0, fill=1)
        else:
            noise = Image.effect_noise((200, 60), 120).resize((400, 120), Image.BICUBIC)
            c.drawImage(ImageReader(noise), 72, 500, 400, 60)
        c.setStrokeGray(0)
        c.rect(120, 515, 200, 25)
    assert _found(_scan(_page(tmp_path / "a.pdf", draw))) == []
