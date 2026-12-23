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


# ---- what a review of 3.4.2 found -----------------------------------------------------------------

def _raw(c, operators):
    c._code.append(operators)


def _name_line(c):
    c.drawString(72, 700, "Name:")
    c.line(110, 698, 420, 698)


def _logo():
    from PIL import ImageDraw

    logo = Image.new("RGB", (200, 60), (30, 60, 160))
    ImageDraw.Draw(logo).ellipse((20, 10, 80, 50), fill=(255, 200, 0))
    return ImageReader(logo)


def test_a_scan_with_something_printed_on_it_is_still_a_scan(tmp_path):
    def form(c):
        for i, label in enumerate(("Name:", "Street:", "City:")):
            c.drawString(72, 700 - 30 * i, label)
            c.line(110, 698 - 30 * i, 420, 698 - 30 * i)
    image = ImageReader(pdfium.PdfDocument(str(_page(tmp_path / "f.pdf", form)))[0].render(scale=200 / 72).to_pil())

    def stamped(c):
        c.drawImage(image, 0, 0, 612, 792)
        c.drawString(500, 20, "ABC000123")
        c.rect(495, 14, 80, 18)  # (the stamp has a box)
    found = _found(_page(tmp_path / "s.pdf", stamped), "text")
    assert [sum(_covers(f, 200, 703 - 30 * i) for f in found) for i in range(3)] == [1, 1, 1]


def test_a_scan_in_strips_and_a_photo_behind_text(tmp_path):
    def form(c):
        for i, label in enumerate(("Name:", "Street:", "City:")):
            c.drawString(72, 700 - 30 * i, label)
            c.line(110, 698 - 30 * i, 420, 698 - 30 * i)
    page = pdfium.PdfDocument(str(_page(tmp_path / "f.pdf", form)))[0].render(scale=2).to_pil()

    def strips(c):
        for i in range(8):
            c.drawImage(ImageReader(page.crop((0, i * 198, 1224, (i + 1) * 198))), 0, 792 - 99 * (i + 1), 612, 99)
        c.drawString(500, 20, "Page 1")

    def photo(c):  # (a dark one, with things in it that look like boxes)
        from PIL import ImageDraw

        dark = Image.new("RGB", (612, 792), (70, 90, 60))
        for i in range(4):
            ImageDraw.Draw(dark).rectangle((100, 200 + 60 * i, 400, 230 + 60 * i), fill=(230, 230, 220), outline=(0, 0, 0), width=2)
        c.drawImage(ImageReader(dark), 0, 0, 612, 792)
        c.drawString(200, 700, "Our holiday brochure")
    found = _found(_page(tmp_path / "strips.pdf", strips), "text")
    assert [sum(_covers(f, 200, 703 - 30 * i) for f in found) for i in range(3)] == [1, 1, 1]
    assert _found(_page(tmp_path / "photo.pdf", photo)) == []
    assert formdetect.detect(tmp_path / "photo.pdf", quick=True).get(1, []) == []


def test_dust_on_a_line_and_the_divider_between_two_blanks(tmp_path):
    def dust(c):
        _name_line(c)
        c.rect(250, 702, 1.5, 1.5, stroke=0, fill=1)

    def divider(c):
        _name_line(c)
        c.line(260, 698, 260, 712)
    one = _found(_page(tmp_path / "dust.pdf", dust))
    assert [f["name"] for f in one] == ["Name"] and _covers(one[0], 120, 703) and _covers(one[0], 410, 703)
    two = sorted(_found(_page(tmp_path / "div.pdf", divider)), key=lambda f: f["rect"][0])
    assert len(two) == 2 and two[0]["rect"][2] <= 260 <= two[1]["rect"][0]


@pytest.mark.parametrize("drawn", [
    "90 690 200 20 re S",
    "90 690 200 20 re 91 691 198 18 re f*",                       # one shape with a hole
    "90 690 200 20 re 91 691 m 91 709 l 289 709 l 289 691 l h f",  # the hole drawn the other way round
    "0 g 90 690 200 20 re f 1 g 91 691 198 18 re f 0 g",          # a white box on a black one
])
def test_a_box_is_a_box_however_its_edge_is_drawn(tmp_path, drawn):
    def draw(c):
        c.drawString(50, 695, "Name:")
        _raw(c, drawn)
    found = _found(_page(tmp_path / "a.pdf", draw))
    assert [(f["type"], f["name"]) for f in found] == [("text", "Name")]
    assert _covers(found[0], 95, 700) and _covers(found[0], 285, 700)


def test_no_field_goes_over_a_picture(tmp_path):
    def cell(c):
        c.rect(72, 640, 150, 50)
        c.rect(222, 640, 300, 50)
        c.drawImage(_logo(), 76, 644, 142, 42)
        c.drawString(300, 662, "ACME Ltd application")

    def on_line(c):
        _name_line(c)
        c.drawImage(_logo(), 150, 699, 120, 20)
    assert not any(_covers(f, 147, 665) for f in _found(_page(tmp_path / "cell.pdf", cell)))
    found = _found(_page(tmp_path / "line.pdf", on_line))
    assert found and not any(_covers(f, x, 703) for f in found for x in (155, 210, 265))
    assert any(_covers(f, 350, 703) for f in found)


@pytest.mark.parametrize("how", ["covered", "clipped"])
def test_lines_that_dont_show_get_no_field(tmp_path, how):
    def draw(c):
        c.drawString(72, 700, "Name:")
        if how == "clipped":
            _raw(c, "q 0 0 10 10 re W n 110 698 m 420 698 l S Q")
        else:
            c.line(110, 698, 420, 698)
            c.setFillGray(1)
            c.rect(105, 690, 330, 15, stroke=0, fill=1)
    assert _found(_page(tmp_path / "a.pdf", draw)) == []


def test_the_edge_of_a_shaded_box_shows(tmp_path):
    """(A line has only to be darker than one side of it.)"""
    def draw(c):
        c.setFillGray(0.85)
        c.rect(72, 700, 300, 16, stroke=0, fill=1)
        c.setFillGray(0)
        c.drawString(150, 704, "Business name")
        c.setStrokeGray(0.85)
        c.rect(72, 680, 300, 20)
    assert [f["name"] for f in _found(_page(tmp_path / "a.pdf", draw))] == ["Business name"]


def _dated(path, label, after="", size=letter):
    c = canvas.Canvas(str(path), pagesize=size)
    c.setFont("Helvetica", 10)
    c.drawString(72, 700, label)
    x = 80 + c.stringWidth(label, "Helvetica", 10)
    c.line(x, 698, x + 130, 698)
    c.drawString(x + 136, 700, after)
    c.save()
    [field] = _found(path)
    return field["type"], field.get("date")


@pytest.mark.parametrize("label, after, expected", [
    ("Date:", "", "mm/dd/yyyy"),
    ("Start date:", "", "mm/dd/yyyy"),
    ("Date:", "(DD/MM/YYYY)", "dd/mm/yyyy"),   # it says so itself, after the line
    ("Date (dd.mm.yy):", "", "dd.mm.yy"),
    ("Date (YYYY-MM-DD):", "", "yyyy-mm-dd"),
    ("Date:", "Start (DD/MM/YYYY):", "mm/dd/yyyy"),  # (that is about the next blank)
    ("Date de naissance:", "", None),          # day first, most likely: any text is taken
    ("Is your address up to date?", "", None),
    ("Date and place:", "", None),
    ("Place and date of birth:", "", None),
    ("What is your date of birth?", "", "mm/dd/yyyy"),
    ("Update:", "", None),
])
def test_dates_are_asked_for_in_the_order_of_the_form(tmp_path, label, after, expected):
    assert _dated(tmp_path / "a.pdf", label, after) == ("text", expected)


def test_a_date_on_a4_paper_is_not_made_american(tmp_path):
    from reportlab.lib.pagesizes import A4

    assert _dated(tmp_path / "a.pdf", "Date:", size=A4) == ("text", None)
    assert _dated(tmp_path / "b.pdf", "Date (mm/dd/yyyy):", size=A4) == ("text", "mm/dd/yyyy")


@pytest.mark.parametrize("label, kind", [("Signature:", "signature"), ("Signed:", "signature"), ("Date signed:", "text"),
                                         ("Signature date:", "text"), ("Signature and date:", "signature")])
def test_a_date_next_to_a_signature_is_not_one(tmp_path, label, kind):
    assert _dated(tmp_path / "a.pdf", label)[0] == kind


def test_rows_of_touching_tick_boxes_and_of_boxes_for_letters(tmp_path):
    def ticks(c):
        for row in range(3):
            c.drawString(72, 600 - 30 * row, f"Question {row + 1}")
            for k in range(3):
                c.rect(300 + 14 * k, 596 - 30 * row, 14, 14)
        c.setFont("Helvetica", 6)
        for k, answer in enumerate(("Yes", "No", "N/A")):
            c.drawString(301 + 14 * k, 614, answer)

    def letters(c):
        for row, (label, count) in enumerate((("Zip", 5), ("SSN", 9), ("Phone", 9))):
            c.drawString(72, 600 - 20 * row, label)
            for k in range(count):
                c.rect(120 + 14 * k, 596 - 20 * row, 14, 14)
    found = _found(_page(tmp_path / "ticks.pdf", ticks))
    assert len(found) == 9 and {f["type"] for f in found} == {"checkbox"}
    assert [(f["type"], f["name"]) for f in _found(_page(tmp_path / "letters.pdf", letters))] == [
        ("text", "Zip"), ("text", "SSN"), ("text", "Phone")]


def test_boxes_for_a_date_over_two_rows_are_not_ticks(tmp_path):
    def draw(c):
        for row, label in enumerate(("From", "To")):
            c.setFont("Helvetica", 11)
            c.drawString(72, 600 - 22 * row, label)
            for k in range(8):
                c.rect(120 + 14 * k, 596 - 22 * row, 14, 14)
        c.setFont("Helvetica", 7)
        for k, mark in enumerate("DDMMYYYY"):
            c.drawString(124.5 + 14 * k, 613, mark)
    assert [(f["type"], f["name"]) for f in _found(_page(tmp_path / "a.pdf", draw))] == [("text", "From"), ("text", "To")]


def test_a_line_too_thin_to_show_in_a_small_picture_is_kept():
    """(A border drawn through a clip thinner than a pixel, by a word processor.)"""
    import numpy as np

    line = (100.0, 20.0, 180.0, 1.0, 99.5, 100.5)
    small, big = np.full((200, 200), 255, np.uint8), np.full((400, 400), 255, np.uint8)

    def look(arr, closer):
        return formdetect._visible_lines([line], [], arr, 1.0, closer)[0]
    assert look(small, lambda: big) == []          # it's nowhere
    assert look(small, lambda: None) == [line]     # too large a page to look closer: not given up
    big[200, 40:360] = 0
    assert look(small, lambda: big) == [line]
    small[100, 20:180] = 0
    assert look(small, lambda: pytest.fail("no need to look closer")) == [line]
    small[100, 60:180] = 255                       # what shows of it, painted over from there
    big[200, 120:360] = 255
    assert look(small, lambda: big) == [(100.0, 20.0, 60.0, 1.0, 99.5, 100.5)]
