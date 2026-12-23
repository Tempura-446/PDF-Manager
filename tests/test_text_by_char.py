# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Text with places: the letter at index i of what is read is the one whose
box pdfium has at i. In the text pdfium gives in one piece some letters are
left out (some programs write spaces as the control character 3), and then
everything after them was looked up in the wrong place: redacting a number
blacked out the words before it. Also: words broken over two lines."""
import pikepdf
import pypdfium2 as pdfium
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from pdfmanager import core, formdetect, redact

LINES = ("This is the public part of a letter that any one may read",
         "Account number 4929-1234 belongs to Jane Doe who lives here",
         "Nothing else is secret")


@pytest.fixture
def odd(tmp_path):
    """A page whose spaces are read as the control character 3."""
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def "
            b"1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfrange <21> <7E> <0021> endbfrange "
            b"1 beginbfchar <20> <0003> endbfchar endcmap end end")
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    page = pdf.pages[0]
    font = pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica,
                              ToUnicode=pdf.make_stream(cmap))
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=pdf.make_indirect(font)))
    shown = " 0 -30 Td ".join(f"({line}) Tj" for line in LINES)
    page.Contents = pdf.make_stream(f"BT /F1 12 Tf 72 700 Td {shown} ET 0 0 m 0 -1 l".encode())
    pdf.save(tmp_path / "odd.pdf")
    return tmp_path / "odd.pdf"


def _text(path):
    doc = pdfium.PdfDocument(str(path))
    try:
        return core.text_by_char(doc[0].get_textpage()).replace("\x03", " ")
    finally:
        doc.close()


def test_one_letter_for_each_of_pdfiums(odd):
    textpage = pdfium.PdfDocument(str(odd))[0].get_textpage()
    text = core.text_by_char(textpage)
    assert len(textpage.get_text_range()) < len(text) == textpage.count_chars()
    at = text.index("4929-1234")
    left, bottom, right, top = textpage.get_charbox(at)
    assert textpage.get_text_bounded(left + 1, bottom, right - 1, top).strip() == "4"
    assert _text(odd).split("\r\n") == list(LINES)


@pytest.mark.parametrize("term", ["4929-1234", "Jane Doe", "JaneDoe"])
def test_what_was_searched_for_is_what_is_redacted(odd, tmp_path, term):
    out = tmp_path / "out.pdf"
    report = redact.redact(odd, out, terms=[term])
    assert dict(report) == {1: 1} and not report.pictures and report.proof["status"] == "verified_clean"
    left = _text(out)
    gone = "4929-1234" if term[0] == "4" else "Jane Doe"
    assert gone not in left and all(w in left for w in "Account number belongs to who lives here".split())
    assert ("Jane Doe" if gone[0] == "4" else "4929-1234") in left


BROKEN = ("The patient, Mr. Christopher Alexan-", "der, was seen on Monday. The number is 4929-", "1234, for a well-", "known singer.")


@pytest.fixture
def broken(tmp_path):
    c = canvas.Canvas(str(tmp_path / "broken.pdf"), pagesize=letter)
    c.setFont("Helvetica", 12)
    for i, line in enumerate(BROKEN):
        c.drawString(72, 700 - 15 * i, line)
    c.save()
    return tmp_path / "broken.pdf"


@pytest.mark.parametrize("options, parts", [
    ({"terms": ["Alexander"]}, ("Alexan", "der, was")),
    ({"terms": ["christopher alexander"], "whole_words": True}, ("Christopher", "Alexan")),
    ({"terms": ["4929-1234"]}, ("4929", "1234")),
    ({"patterns": [r"\b\d{4}-\d{4}\b"]}, ("4929", "1234")),
    ({"terms": ["well-known"]}, ("well", "known")),
])
def test_words_broken_over_two_lines_are_redacted(broken, tmp_path, options, parts):
    out = tmp_path / "out.pdf"
    assert redact.check_redacted(broken, **options)["status"] == "findings_detected"
    report = redact.redact(broken, out, **options)
    assert dict(report) == {1: 2}  # (a box on each line)
    assert report.proof["status"] == "verified_clean"
    left = _text(out)
    assert not any(part in left for part in parts) and "patient" in left and "singer" in left


def test_an_ordinary_page_is_read_one_way(tmp_path):
    from pdfmanager.redactcontent import page_texts

    c = canvas.Canvas(str(tmp_path / "a.pdf"), pagesize=letter)
    c.drawString(72, 700, "A well-known name - and")
    c.drawString(72, 680, "another line")
    c.save()
    [(text, index)] = page_texts(pdfium.PdfDocument(str(tmp_path / "a.pdf"))[0].get_textpage())
    assert text == "A well-known name - and\r\nanother line" and list(index) == list(range(len(text)))


def test_fields_are_named_after_the_words_beside_them(tmp_path, odd):
    with pikepdf.open(odd) as pdf:
        page = pdf.pages[0]
        page.Contents = pdf.make_stream(
            b"BT /F1 12 Tf 72 740 Td (A line of text with many spaces in it) Tj ET "
            b"BT /F1 12 Tf 72 700 Td (First name) Tj ET 150 698 m 400 698 l S "
            b"BT /F1 12 Tf 72 660 Td (Town or city) Tj ET 150 658 m 400 658 l S")
        pdf.save(tmp_path / "form.pdf")
    assert [f["name"] for f in formdetect.detect(tmp_path / "form.pdf")[1]] == ["First name", "Town or city"]


def test_words_keep_their_place_in_word(odd):
    """(PDF to Word reads letters and their places the same way.)"""
    from pdfmanager import layout

    source = open(layout.__file__, encoding="utf-8").read()
    assert "text = core.text_by_char(textpage)" in source
    textpage = pdfium.PdfDocument(str(odd))[0].get_textpage()

    class Straight:
        vector = staticmethod(lambda x, y: (x, y))
        point = staticmethod(lambda x, y: (x, y))
        box = staticmethod(lambda x0, y0, x1, y1: (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    chars = layout._chars(textpage, Straight)
    assert "".join(c.text for c in chars) == "".join(LINES).replace(" ", "")
