# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Lines of text read whole: justified ones with very wide spaces, and ones that a drawing of two lines crosses."""

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from pdfmanager import layout, tables


def _lines(path, draw):
    c = canvas.Canvas(str(path), pagesize=letter)
    draw(c)
    c.showPage()
    c.save()
    with layout.Document(path) as doc:
        return [line.text for line in doc.page(0).lines]


def _spread(c, x, y, width, words, size=11):
    """Words over the whole width, each drawn by itself, as in a justified line."""
    c.setFont("Times-Roman", size)
    space = (width - sum(stringWidth(w, "Times-Roman", size) for w in words)) / (len(words) - 1)
    for word in words:
        c.drawString(x, y, word)
        x += stringWidth(word, "Times-Roman", size) + space


FULL = "These people have been so kind and generous in their support"


@pytest.mark.parametrize("words, full, width", [
    (["Oceanographic", "Data", "and", "Information"], FULL, 230),
    (["Intergovernmental", "Oceanographic"], "has been so kind and generous in its", 160)])
def test_a_justified_line_of_a_few_long_words_is_one_line(tmp_path, words, full, width):
    def draw(c):
        for x in (72, 330):  # two columns
            for i, line in enumerate((full, " ".join(words), full, full)):
                _spread(c, x, 600 - 14 * i, width, line.split(), 9)
    lines = _lines(tmp_path / "a.pdf", draw)
    assert lines.count(" ".join(words)) == 2 and lines.count(full) == 6 and len(lines) == 8


def test_the_cells_of_a_table_row_stay_apart(tmp_path):
    def draw(c):
        _spread(c, 72, 600, 330, (FULL + " of our work here").split())
        for i, row in enumerate((("Name", "Department", "Year"), ("Anna", "Accounts", "2019"), ("Bo", "Research", "2021"))):
            c.setFont("Times-Roman", 11)
            for x, text in zip((72, 170, 0), row[:2]):
                c.drawString(x, 586 - 14 * i, text)
            c.drawRightString(402, 586 - 14 * i, row[2])
    lines = _lines(tmp_path / "a.pdf", draw)
    assert {"Name", "Department", "Year", "Anna", "Accounts", "2019"} <= set(lines) and len(lines) == 10


def test_two_level_lines_in_one_drawing_are_not_the_sides_of_a_box(tmp_path):
    def draw(c):
        c.setFont("Times-Roman", 11)
        c.drawString(72, 600, "The consortium has ten members, which plan their research together.")
        path = c.beginPath()
        for y in (640, 560):
            path.moveTo(150, y)
            path.lineTo(230, y)
        c.drawPath(path)
    assert _lines(tmp_path / "a.pdf", draw) == ["The consortium has ten members, which plan their research together."]


def test_the_sides_of_a_box_still_keep_its_text_apart(tmp_path):
    def draw(c):
        c.setFont("Times-Roman", 11)
        c.rect(150, 590, 80, 24)
        c.drawString(130, 600, "No.")
        c.drawString(152, 600, "12")
    assert _lines(tmp_path / "a.pdf", draw) == ["No.", "12"]


def test_the_lean_page_for_tables_reads_the_same_letters_and_lines(tmp_path):
    """layout.Plain leaves out what the table search doesn't need; what it does need is the same."""
    import pypdfium2 as pdfium

    def draw(c):
        c.setFont("Helvetica", 11)
        for k, words in enumerate((("Name", "Amount"), ("Bolts", "120"), ("Nuts", "80"))):
            c.drawString(76, 605 - 20 * k, words[0])
            c.drawString(186, 605 - 20 * k, words[1])
        for x in (72, 180, 300):
            c.line(x, 560, x, 620)
        for y in (560, 580, 600, 620):
            c.line(72, y, 300, y)

    path = tmp_path / "t.pdf"
    _lines(path, draw)
    with layout.Document(path, edges=True) as doc:
        page = doc.page(0)
        read = tables._page_tables(tables.Read(page))
    pdf = pdfium.PdfDocument(path)
    sheet = pdf[0]
    plain = layout.Plain(sheet, sheet.get_textpage())
    assert [(c.text, c.x0, c.base) for c in plain.chars] == [(c.text, c.x0, c.base) for c in page.chars]
    assert tables._page_tables(tables.Read(plain)) == read
    assert read[0]["rows"] == [["Name", "Amount"], ["Bolts", "120"], ["Nuts", "80"]]
