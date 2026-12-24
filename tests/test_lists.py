# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Lists: their marks go with their text, are kept as written, and aren't taken for tables."""

import re

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdfmanager import layout, markdown_export, tables, webpage

TEXT = ("These people have been so kind and generous in their support of the work that we have done here",
        "over the years, and we would like to thank every one of them for it in this short report.")


def _pdf(path, rows, size=11):
    """``rows``: lines of (x, text[, font]) pieces, each piece drawn by itself; None leaves a gap."""
    c = canvas.Canvas(str(path), pagesize=letter)
    y = 720
    for row in rows:
        for x, text, *font in row or ():
            c.setFont(font[0] if font else "Helvetica", size)
            c.drawString(x, y, text)
        y -= 15 if row else 9
    c.save()
    return path


def _prose(x=72):
    return [[(x, line)] for line in TEXT]


def _list(marks, texts, gap=18, font=None):
    return [[(72, m, *([font] if font else [])), (72 + gap, t)] for m, t in zip(marks, texts)]


ITEMS = ("Bring the form with you", "Pay the fee at the desk", "Wait for your name")


def _html(path):
    out = path.with_suffix(".html")
    webpage.pdf_to_html(path, out)
    return out.read_text("utf-8")


@pytest.mark.parametrize("marks", [("•", "•", "•"), ("1.", "2.", "3."), ("a)", "b)", "c)"), ("(i)", "(ii)", "(iii)")])
def test_a_list_is_not_a_table(tmp_path, marks):
    path = _pdf(tmp_path / "list.pdf", [*_prose(), None, *_list(marks, ITEMS, 30), None, *_prose()])
    assert tables._scan(path, None, None)[0] == []


def test_a_table_with_short_first_cells_stays_one(tmp_path):
    rows = [[(72, a), (160, b), (260, c)] for a, b, c in (("1.", "Bolts", "120"), ("2.", "Nuts", "80"), ("3.", "Pins", "45"))]
    path = _pdf(tmp_path / "t.pdf", [*_prose(), None, *rows])
    found = tables._scan(path, None, None)[0]
    assert len(found) == 1 and found[0]["rows"][0] == ["1.", "Bolts", "120"]


@pytest.mark.parametrize("mark, read", [("•", "•"), ("7.", "7."), ("2.3", "2.3"), ("(b)", "(b)")])
def test_a_mark_set_apart_is_read_with_its_text(tmp_path, mark, read):
    path = _pdf(tmp_path / "m.pdf", [[(72, mark), (108, ITEMS[0])]])
    with layout.Document(path) as doc:
        assert [line.text for line in doc.page(0).lines] == [f"{read} {ITEMS[0]}"]


def test_marks_beyond_a_ruled_line_or_far_away_stay_apart(tmp_path):
    c = canvas.Canvas(str(tmp_path / "r.pdf"), pagesize=letter)
    c.drawString(72, 700, "1.")
    c.drawString(100, 700, "Ruled off")
    c.line(92, 680, 92, 730)
    c.drawString(72, 600, "2.")
    c.drawString(300, 600, "Far away")
    c.save()
    with layout.Document(tmp_path / "r.pdf") as doc:
        assert sorted(line.text for line in doc.page(0).lines) == ["1.", "2.", "Far away", "Ruled off"]


def test_words_second_level_bullet_is_a_bullet(tmp_path):
    path = _pdf(tmp_path / "o.pdf", [*_prose(), None, *_list("ooo", ITEMS, font="Courier")])
    assert "- Bring the form with you\n- Pay the fee at the desk\n- Wait for your name" in markdown_export.to_markdown_text(path)
    # An "o" that is a word (as in Portuguese) is left alone.
    path = _pdf(tmp_path / "w.pdf", [[(72, "o carro novo")]])
    with layout.Document(path) as doc:
        assert doc.page(0).lines[0].text == "o carro novo"


@pytest.mark.parametrize("marks, opening, shown", [
    (("a)", "b)", "c)"), '<ol type="a">', ("- a) ", "- b) ", "- c) ")),
    (("C.", "D.", "E."), '<ol type="A" start="3">', ("- C. ", "- D. ", "- E. ")),
    (("(i)", "(ii)", "(iii)"), '<ol type="i">', ("- (i) ", "- (ii) ", "- (iii) ")),
    (("4.", "5.", "6."), '<ol start="4">', ("4. ", "5. ", "6. "))])
def test_marks_are_kept_as_written(tmp_path, marks, opening, shown):
    path = _pdf(tmp_path / "k.pdf", [*_prose(), None, *_list(marks, ITEMS), None, *_prose()])
    page = _html(path)
    assert page.count("<ol") == 1 and opening in page and page.count("<li>") == 3
    assert "\n".join(a + b for a, b in zip(shown, ITEMS)) in markdown_export.to_markdown_text(path)


def test_a_skipped_number_is_kept(tmp_path):
    path = _pdf(tmp_path / "s.pdf", [*_prose(), None, *_list(("1.", "2.", "5."), ITEMS)])
    assert re.findall(r"<li[^>]*>", _html(path)) == ["<li>", "<li>", '<li value="5">']


@pytest.mark.parametrize("line", ["(209) 966-3222", "(F) 610-514-5777", "E. Miller, editor", "O. Allen and others"])
def test_what_only_looks_like_a_mark_stays_as_it_is(tmp_path, line):
    path = _pdf(tmp_path / "n.pdf", [*_prose(), None, [(72, line)], None, *_prose()])
    assert line in markdown_export.to_markdown_text(path)
    page = _html(path)
    assert line in page and "<li" not in page


def test_a_number_in_the_middle_of_a_sentence_starts_no_list(tmp_path):
    path = _pdf(tmp_path / "y.pdf", [[(72, "The taxes are shared out at closing on the basis of three hundred and sixty (")],
                                     [(72, "360) days a year and in accordance with local customs, as is usual here.")]])
    assert "<li" not in _html(path)


def test_numbered_headings_whose_text_hangs_under_their_words(tmp_path):
    rows = []
    for n, name in enumerate(("Scope", "Fees", "Term"), 1):
        rows += [[(72, f"{n}.", "Helvetica-Bold"), (100, name, "Helvetica-Bold")], *_prose(100), None]
    text = markdown_export.to_markdown_text(_pdf(tmp_path / "h.pdf", rows, 10))
    assert re.findall(r"^### (.*)$", text, re.M) == ["1. Scope", "2. Fees", "3. Term"]


def test_bullets_in_large_type_are_no_headings(tmp_path):
    c = canvas.Canvas(str(tmp_path / "b.pdf"), pagesize=letter)
    c.setFont("Helvetica", 10)
    for i in range(12):
        c.drawString(72, 720 - 13 * i, TEXT[i % 2])
    c.setFont("Helvetica", 16)
    for i, item in enumerate(ITEMS):
        c.drawString(72, 500 - 22 * i, "• " + item)
    c.save()
    page = _html(tmp_path / "b.pdf")
    assert page.count("<li>") == 3 and "<h" not in page.split("<body")[1]
