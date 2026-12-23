# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""PDF → Word that keeps the pages (pdfmanager.wordpage): each page of the PDF
is a page of the Word document, with its text where it was."""

import re
import zipfile
from xml.etree import ElementTree as ET

import pikepdf
import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from pdfmanager import core, docxwrite, office, wordpage

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
PROSE = ("The committee met on Tuesday to look at the plans for the new library and the old town hall. "
         "Most of the members were in favour of keeping the hall as it is and building the library beside it. "
         "The cost of both was put at four million, of which the county has said that it will pay a third.")


def pdf(path, draw, size=(612, 792), **options):
    """A PDF whose pages are drawn by ``draw(canvas)`` (one page) or by each of a list."""
    c = canvas.Canvas(str(path), pagesize=size, **options)
    for one in draw if isinstance(draw, list) else [draw]:
        one(c)
        c.showPage()
    c.save()
    return path


def wrap(c, text, x, y, width, font="Helvetica", size=11, leading=14):
    c.setFont(font, size)
    line = []
    for word in text.split():
        if c.stringWidth(" ".join([*line, word]), font, size) > width:
            c.drawString(x, y, " ".join(line))
            line, y = [], y - leading
        line.append(word)
    c.drawString(x, y, " ".join(line))
    return y - leading


class Docx:
    def __init__(self, path):
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            self.names = z.namelist()
            self.xml = z.read("word/document.xml").decode()
            self.rels = z.read("word/_rels/document.xml.rels").decode()
            self.styles = z.read("word/styles.xml").decode()
        root = ET.fromstring(self.xml)
        self.body = root[0]
        # Each drawing is there once, without the shape that says the same for old programs.
        self.sections = [(int(s.find(W + "pgSz").get(W + "w")), int(s.find(W + "pgSz").get(W + "h")))
                         for s in root.iter(W + "sectPr")]
        self.breaks = sum(1 for _ in root.iter(W + "pageBreakBefore"))
        self.tables = [[[[self.text(p) for p in tc.findall(W + "p")] for tc in tr.findall(W + "tc")]
                        for tr in t.findall(W + "tr")] for t in root.iter(W + "tbl")]

    @property
    def pages(self):
        return len(self.sections) + self.breaks

    @staticmethod
    def text(p):
        out = []
        for r in p.findall(W + "r") + [r for h in p.findall(W + "hyperlink") for r in h]:
            for e in r:
                out.append({W + "t": e.text or "", W + "tab": "\t", W + "br": "\n"}.get(e.tag, ""))
        return "".join(out)

    def paragraphs(self, within=None):
        """[(text, element)] of the paragraphs of the flow that have text, in reading order."""
        found = []

        def walk(node):
            for e in node:
                if e.tag == W + "p":
                    if self.text(e).strip():
                        found.append((self.text(e), e))
                elif e.tag in (W + "tbl", W + "tr", W + "tc"):
                    walk(e)
        walk(within if within is not None else self.body)
        return found

    def texts(self):
        return [t for t, _ in self.paragraphs()]

    def find(self, text):
        (p,) = [p for t, p in self.paragraphs() if text in t]
        return p

    def baselines(self):
        """{text: points from the top of the page} of the one-line paragraphs of a one-page file."""
        y = int(self.body.find(W + "sectPr").find(W + "pgMar").get(W + "top"))
        out = {}
        for e in self.body:
            if e.tag != W + "p":
                break
            if e.find(f"{W}pPr/{W}framePr") is not None:
                continue
            space = e.find(f"{W}pPr/{W}spacing")
            y += int(space.get(W + "before")) + int(space.get(W + "line"))
            out[self.text(e)] = (y - 0.2 * int(space.get(W + "line"))) / 20
        return out


def convert(tmp_path, draw, size=(612, 792), **options):
    src = pdf(tmp_path / "in.pdf", draw, size)
    return Docx(wordpage.convert(src, tmp_path / "out.docx", **options))


def look(p, text):
    """The run properties of the run of ``p`` that has ``text``: {name: value}."""
    (r,) = [r for r in p.iter(W + "r") if text in "".join(t.text or "" for t in r.findall(W + "t"))]
    rpr = r.find(W + "rPr")
    return {e.tag.removeprefix(W): e.get(W + "val") or e.get(W + "ascii") or "" for e in rpr} if rpr is not None else {}


# -- pages and places ----------------------------------------------------------------------------------

def test_every_page_is_a_page_of_the_same_size(tmp_path):
    def page(n):
        return lambda c: c.drawString(72, 700, f"This is page {n} of the file")

    doc = convert(tmp_path, [page(1), page(2), page(3)], size=(595, 842))
    assert doc.pages == 3 and set(doc.sections) == {(11900, 16840)}
    assert doc.texts() == [f"This is page {n} of the file" for n in (1, 2, 3)]


def test_pages_of_different_sizes_keep_them(tmp_path):
    def page(size, text):
        def draw(c):
            c.setPageSize(size)
            c.drawString(40, size[1] - 60, text)
        return draw

    doc = convert(tmp_path, [page((612, 792), "upright one"), page((612, 792), "upright two"),
                             page((792, 612), "wide one"), page((200, 100), "a small ticket")])
    assert doc.sections == [(12240, 15840), (15840, 12240), (4000, 2000)] and doc.pages == 4
    for section in re.findall(r"<w:sectPr>.*?</w:sectPr>", doc.xml):
        size, margins = re.search('w:w="([0-9]+)"', section), re.findall('w:(?:left|right)="([0-9]+)"', section)
        assert sum(map(int, margins)) <= int(size[1]) / 2, "the text of a small page has room"


def test_a_page_word_cannot_hold_is_made_to_fit(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 40)
        c.drawString(300, 1500, "A plan of the whole site")
        c.setLineWidth(10)
        c.line(300, 1000, 2700, 1000)

    doc = convert(tmp_path, draw, size=(3168, 1980))  # twice Word's largest page
    assert doc.sections == [(31680, 19800)]
    p = doc.find("A plan of the whole site")
    assert "40" in (look(p, "A plan").get("sz"), re.search('<w:sz w:val="([0-9]+)"', doc.styles)[1])
    assert doc.baselines()["A plan of the whole site"] == pytest.approx((1980 - 1500) / 2, abs=1)
    (extent,) = [e for e in ET.fromstring(doc.xml).iter(WP + "extent")]
    assert int(extent.get("cx")) == pytest.approx(1200 * 12700, rel=0.01)


def test_lines_are_where_they_were(tmp_path):
    at = {"First line of text": 700, "Second, after a gap": 640, "Third, further on": 610, "At the foot": 40}

    def draw(c):
        for text, y in at.items():
            c.drawString(72, y, text)

    base = convert(tmp_path, draw).baselines()
    for text, y in at.items():
        assert base[text] == pytest.approx(792 - y, abs=0.5), text


def test_text_at_the_very_foot_stays_on_its_page(tmp_path):
    def draw(c):
        for k in range(60):
            c.drawString(72, 780 - 13 * k, f"Line {k} of a page that is full to the last")
        c.drawString(72, 2, "Printed by the office")

    doc = convert(tmp_path, [draw, draw])
    assert doc.pages == 2
    total = int(doc.body.find(W + "sectPr").find(W + "pgMar").get(W + "top"))
    for e in doc.body:
        if e.find(f"{W}pPr/{W}pageBreakBefore") is not None:
            break
        space = e.find(f"{W}pPr/{W}spacing")
        if space is not None and e.find(f"{W}pPr/{W}framePr") is None:
            total += int(space.get(W + "before")) + int(space.get(W + "line"))
    assert total <= 792 * 20


# -- paragraphs ----------------------------------------------------------------------------------------

def test_a_paragraph_is_one_paragraph(tmp_path):
    def draw(c):
        y = wrap(c, PROSE, 72, 700, 460)
        wrap(c, PROSE, 72, y - 12, 460)

    assert convert(tmp_path, draw).texts() == [PROSE, PROSE]


def test_justified_text_is_justified(tmp_path):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    def draw(c):
        p = Paragraph(PROSE, ParagraphStyle("j", fontName="Helvetica", fontSize=11, leading=14, alignment=4))
        p.wrap(400, 400)
        p.drawOn(c, 72, 600)

    p = convert(tmp_path, draw).find("The committee")
    assert p.find(f"{W}pPr/{W}jc").get(W + "val") == "both"


def test_gaps_in_a_line_are_tabs_at_the_same_place(tmp_path):
    def draw(c):
        for k, (name, day, room) in enumerate([("Ann Baker", "Monday", "12"), ("Carl Dale", "Tuesday", "7")]):
            c.drawString(72, 700 - 20 * k, name)
            c.drawString(250, 700 - 20 * k, day)
            c.drawString(400, 700 - 20 * k, room)
        wrap(c, PROSE, 72, 600, 460)

    doc = convert(tmp_path, draw)
    assert doc.tables or "Ann Baker\tMonday\t12" in doc.texts()
    if not doc.tables:
        p = doc.find("Ann Baker")
        tabs = [int(t.get(W + "pos")) / 20 for t in p.iter(W + "tab") if t.get(W + "pos")]
        assert tabs == pytest.approx([250 - 72, 400 - 72], abs=1)


def test_a_line_to_write_on_is_a_tab_with_a_line(tmp_path):
    def draw(c):
        c.drawString(72, 700, "Name:")
        c.line(110, 698, 300, 698)
        c.drawString(320, 700, "Date:")
        c.line(352, 698, 500, 698)

    doc = convert(tmp_path, draw)
    p = doc.find("Name:")
    blanks = [t for t in p.iter(W + "tab") if t.get(W + "leader") == "underscore"]
    assert len(blanks) == 2 and "Date:" in Docx.text(p)
    assert not list(ET.fromstring(doc.xml).iter(WP + "anchor")), "the lines aren't drawn as well"


def test_typed_underscores_keep_the_gaps_between_them(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, 700, "First ____________ Last ____________ ____________")

    p = convert(tmp_path, draw).find("First")
    assert len([t for t in p.iter(W + "tab") if t.get(W + "leader") == "underscore"]) == 3


def test_looks_are_kept(tmp_path):
    def draw(c):
        c.setFont("Helvetica-Bold", 18)
        c.setFillColorRGB(0, 0, 1)
        c.drawString(72, 700, "Yearly report")
        c.setFillColorRGB(0, 0, 0)
        y = wrap(c, PROSE, 72, 660, 460)
        c.setFont("Times-Italic", 11)
        c.drawString(72, y - 20, "As told to the council")
        c.setFont("Courier", 9)
        c.drawString(72, y - 60, "x = 12")

    doc = convert(tmp_path, draw)
    title = look(doc.find("Yearly report"), "Yearly")
    assert title["b"] == "" and title["sz"] == "36" and title["color"] == "0000FF"
    italic = look(doc.find("As told"), "As told")
    assert "i" in italic and "b" not in italic and italic["rFonts"] == "Times New Roman"
    code = look(doc.find("x = 12"), "x = 12")
    assert code["rFonts"] == "Courier New" and code["sz"] == "18"


def test_headings_can_be_found_in_word(tmp_path):
    def draw(c):
        c.setFont("Helvetica-Bold", 20)
        c.drawString(72, 700, "The new library")
        y = wrap(c, PROSE, 72, 670, 460)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(72, y - 20, "What it costs")
        wrap(c, PROSE, 72, y - 45, 460)

    doc = convert(tmp_path, draw)
    style = lambda text: doc.find(text).find(f"{W}pPr/{W}pStyle").get(W + "val")  # noqa: E731
    assert (style("The new library"), style("What it costs")) == ("Heading1", "Heading2")


def test_links_and_note_marks(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, 700, "See the map on our site for the way")
        c.linkURL("https://example.org/map?a=1&b=2", (72, 697, 260, 712))
        c.drawString(72, 660, "The cost is four million")
        c.setFont("Helvetica", 7)
        c.drawString(72 + c.stringWidth("The cost is four million", "Helvetica", 11), 664, "1")

    doc = convert(tmp_path, draw)
    assert "https://example.org/map?a=1&amp;b=2" in doc.rels and "<w:hyperlink " in doc.xml
    assert look(doc.find("four million"), "1")["vertAlign"] == "superscript"


def test_side_by_side_columns_read_one_after_the_other(tmp_path):
    left = PROSE
    right = PROSE.replace("committee", "council").replace("library", "school")

    def draw(c):
        wrap(c, left, 60, 700, 220)
        wrap(c, right, 330, 700, 220)

    assert convert(tmp_path, draw).texts() == [left, right]


def test_justified_text_with_its_first_line_set_in(tmp_path):
    """Its last line can end at the edge too: it isn't text set to the right."""
    def draw(c):
        c.setFont("Helvetica", 11)
        y = 700
        lines = PROSE.split(". ")[0].split() + PROSE.split(". ")[1].split()
        for k in range(4):  # four full lines, the first set in
            words, x = lines[k * 7:k * 7 + 7], 90 if k == 0 else 72
            gap = (285 - x - sum(c.stringWidth(w, "Helvetica", 11) for w in words)) / 6
            for w in words:
                c.drawString(x, y, w)
                x += c.stringWidth(w, "Helvetica", 11) + gap
            y -= 14

    (_, p), = convert(tmp_path, draw).paragraphs()
    jc, ind = p.find(f"{W}pPr/{W}jc"), p.find(f"{W}pPr/{W}ind")
    assert jc is None or jc.get(W + "val") == "both"
    assert int(ind.get(W + "firstLine")) / 20 == pytest.approx(18, abs=1)


def test_letters_of_a_font_word_lacks_are_as_wide_as_they_were(tmp_path):
    """Garamond Light Narrow isn't Garamond: its text would run over in Word."""
    def draw(c):
        for k in range(5):
            t = c.beginText(72, 700 - 14 * k)
            t.setFont("Times-Roman", 11)
            t.setHorizScale(75)
            t.textLine(" ".join(PROSE.split()[k * 12:k * 12 + 12]))
            c.drawText(t)

    src = pdf(tmp_path / "in.pdf", draw)
    with pikepdf.open(src, allow_overwriting_input=True) as p:  # a font with narrow letters of its own
        (font,) = [f for f in p.pages[0].Resources.Font.values() if f.BaseFont == "/Times-Roman"]
        from reportlab.pdfbase import pdfmetrics
        widths = pdfmetrics.getFont("Times-Roman").widths
        font.update(pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.TrueType, BaseFont=pikepdf.Name("/Garamond-LightNarrow"),
            FirstChar=32, LastChar=126, Widths=[round(widths[k] * 0.75) for k in range(32, 127)],
            FontDescriptor=p.make_indirect(pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor, FontName=pikepdf.Name("/Garamond-LightNarrow"), Flags=34,
                FontBBox=[0, -200, 1000, 900], ItalicAngle=0, Ascent=800, Descent=-200, CapHeight=700, StemV=80))))
        content = p.pages[0].Contents.read_bytes().replace(b"75 Tz", b"100 Tz")
        p.pages[0].Contents = p.make_stream(content)
        p.save(src)
    doc = Docx(wordpage.convert(src, tmp_path / "out.docx"))
    fonts = set(re.findall('w:ascii="([^"]+)"', doc.xml + doc.styles))
    assert "Garamond" not in fonts and "Times New Roman" in fonts
    scales = {int(w) for w in re.findall('<w:w w:val="([0-9]+)"', doc.xml)}
    assert scales and all(73 <= w <= 77 for w in scales)


def test_text_tilted_by_the_page_is_italic(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, 700, "Upright words and")
        c.saveState()
        c.transform(1, 0, 0.21, 1, 72, 660)
        c.drawString(0, 0, "tilted ones")
        c.restoreState()

    doc = convert(tmp_path, draw)
    assert "i" in look(doc.find("tilted"), "tilted") and "i" not in look(doc.find("Upright"), "Upright")


@pytest.mark.parametrize("words, raised", [("For 3", "rd"), ("1", "st")])
def test_a_line_under_words_with_a_raised_part_is_their_underline(tmp_path, words, raised):
    def draw(c):
        c.setFont("Helvetica", 11)
        c.drawString(72, 700, words)
        x = 72 + c.stringWidth(words, "Helvetica", 11)
        c.setFont("Helvetica", 7)
        c.drawString(x, 704, raised)
        x += c.stringWidth(raised, "Helvetica", 7)
        c.setFont("Helvetica", 11)
        c.drawString(x, 700, " Grade Art")
        c.setLineWidth(0.8)
        c.line(72, 698.2, x + c.stringWidth(" Grade Art", "Helvetica", 11), 698.2)

    doc = convert(tmp_path, draw)
    assert doc.texts() == [f"{words}{raised} Grade Art"]
    assert all("u" in look(doc.find("Grade"), t) for t in (words, raised, "Grade"))
    assert "wp:anchor" not in doc.xml  # and isn't drawn as well


def test_a_new_line_of_pdfium_is_a_space_only_where_letters_are_apart():
    from pdfmanager import layout

    def text(*pieces):  # (letters, size, base), each set against the one before, on "a new line"
        chars, x = [], 72
        for letters, size, base in pieces:
            for k, ch in enumerate(letters):
                c = layout.Char()
                c.text, c.x0, c.x1, c.base, c.size, c.angle, c.raised = ch, x, x + size / 2, base, size, 0, 0
                c.space = layout.BREAK if k == 0 else False
                chars.append(c)
                x += size / 2
        return layout.lines_of(chars)[0].text

    assert text(("1", 10, 100), ("st", 6.5, 96)) == "1st"
    assert text(("$4.00", 10, 100), (")", 10, 100)) == "$4.00)"
    assert text(("a", 6.5, 96), ("School", 10, 100)) == "a School"


def test_letters_outlined_to_look_bold_are_bold(tmp_path):
    def draw(c):
        for y, mode, width in ((700, 2, 0.4), (660, 0, 0.4), (620, 2, 0.02)):
            c.saveState()  # (the way letters are drawn lasts beyond the text)
            c.setLineWidth(width)
            t = c.beginText(72, y)
            t.setFont("Helvetica", 11)
            t.setTextRenderMode(mode)
            t.textLine({700: "Thick", 660: "Plain", 620: "Hairline"}[y])
            c.drawText(t)
            c.restoreState()

    doc = convert(tmp_path, draw)
    assert ["b" in look(doc.find(t), t) for t in ("Thick", "Plain", "Hairline")] == [True, False, False]


def test_a_font_called_nothing_is_known_by_the_name_it_gives_itself(tmp_path):
    """Some programs call every font "CIDFont+F1", bold and with serifs."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("Vera", "Vera.ttf"))  # comes with reportlab

    def draw(c):
        c.setFont("Vera", 11)
        c.drawString(72, 700, "Words in a font of the file")

    src = pdf(tmp_path / "in.pdf", draw)
    with pikepdf.open(src, allow_overwriting_input=True) as p:
        (font,) = [f for f in p.pages[0].Resources.Font.values() if "Vera" in str(f.BaseFont)]
        font.BaseFont = font.FontDescriptor.FontName = pikepdf.Name("/CIDFont+F1")
        font.FontDescriptor.Flags, font.FontDescriptor.StemV = 6, 943
        p.save(src)
    from pdfmanager import layout
    with layout.Document(src) as doc:
        c = doc.page(0).chars[0]
    assert (c.font, c.bold) == (b"BitstreamVeraSans-Roman", False) and "Times" not in c.family


def test_text_drawn_again_and_again_to_look_bold_is_there_once(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 10)
        for shift in (0, 0.3, 0.6, 0.9):
            c.drawString(72 + shift, 700, "Reysin Kittens all in still water")

    assert convert(tmp_path, draw).texts() == ["Reysin Kittens all in still water"]


def test_letters_close_together_are_not_copies():
    from pdfmanager import layout

    chars, x = [], 72
    for glyph, wide in (("s", 5), ("p", 5), ("e", 4.4), ("c", 4.4), ("i", 2.2), ("fi", 5), ("c", 4.4)):
        for ch in glyph:
            c = layout.Char()
            c.text, c.x0, c.x1, c.base, c.size, c.angle, c.hidden, c.space = ch, x, x + wide, 100, 10, 0, False, False
            c.origin = (x, 100)
            chars.append(c)
        x += wide
    assert "".join(c.text for c in layout._dedupe(chars)[0]) == "specific"


@pytest.mark.parametrize("name, weight, bold", [
    ("ABCDEF+Helvetica", 700, False), ("Helvetica-Bold", 400, True), ("NimbusRomNo9L-Medi", 400, True),
    ("NimbusRomNo9L-Regu", 700, False), ("Frutiger-Medium", 400, False), ("Frutiger", 700, True)])
def test_the_name_of_a_common_font_says_whether_it_is_bold(name, weight, bold):
    from pdfmanager import layout

    assert layout.font_look(name, 0, weight)[1] is bold


def test_a_space_narrower_than_usual_is_still_a_space(tmp_path):
    def draw(c):
        c.setFont("Helvetica", 11)
        x = 72
        for word in "The bank vole was the most common prey of all of them".split():
            c.drawString(x, 700, word)
            x += c.stringWidth(word, "Helvetica", 11) + 0.17 * 11

    assert convert(tmp_path, draw).texts() == ["The bank vole was the most common prey of all of them"]


# -- tables --------------------------------------------------------------------------------------------

def grid(c, xs, ys):
    for x in xs:
        c.line(x, ys[0], x, ys[-1])
    for y in ys:
        c.line(xs[0], y, xs[-1], y)


def test_a_table_with_lines_is_a_table(tmp_path):
    def draw(c):
        grid(c, [72, 200, 400], [700, 680, 660, 640])
        for k, (a, b) in enumerate([("Item", "Price"), ("Lamp", "20.00")]):
            c.drawString(76, 686 - 20 * k, a)
            c.drawString(204, 686 - 20 * k, b)

    doc = convert(tmp_path, draw)
    assert doc.tables == [[[["Item"], ["Price"]], [["Lamp"], ["20.00"]], [[""], [""]]]], "with its empty row"
    root = ET.fromstring(doc.xml)
    assert [int(c.get(W + "w")) / 20 for c in root.iter(W + "gridCol")] == pytest.approx([128, 200], abs=1)
    assert not list(root.iter(WP + "anchor")), "its lines are the table's borders"


def test_white_lines_under_black_ones_do_not_hide_them(tmp_path):
    def draw(c):
        c.setStrokeColorRGB(1, 1, 1)
        grid(c, [72, 200, 400], [700, 670, 640, 610])
        c.setStrokeColorRGB(0, 0, 0)
        for y in (670, 640, 610):
            c.line(200, y, 400, y)
        for k, name in enumerate(["Signed", "Date", "Place"]):
            c.drawString(76, 678 - 30 * k, name)

    doc = convert(tmp_path, draw)
    black = re.findall('<w:bottom w:val="single"[^>]*w:color="000000"/>', doc.xml)
    leaders = re.findall('w:leader="underscore"', doc.xml)
    assert len(black) + len(leaders) >= 3 and 'w:color="FFFFFF"' not in doc.xml


def test_prices_in_columns_line_up(tmp_path):
    rows = [("Garden chair with arms", "120.00"), ("Table", "1,240.50"), ("Umbrella", "9.99"), ("Total", "1,370.49")]

    def draw(c):
        wrap(c, PROSE, 72, 740, 460)
        c.setFont("Helvetica", 11)
        for k, (what, price) in enumerate(rows):
            c.drawString(72, 640 - 18 * k, what)
            c.drawRightString(450, 640 - 18 * k, price)

    doc = convert(tmp_path, draw)
    if doc.tables:
        assert [[cell[0] for cell in row] for row in doc.tables[0]] == [list(r) for r in rows]
    else:
        for what, price in rows:
            p = doc.find(price)
            assert Docx.text(p) == f"{what}\t{price}"
            (tab,) = [t for t in p.iter(W + "tab") if t.get(W + "pos")]
            assert tab.get(W + "val") == "right" and int(tab.get(W + "pos")) / 20 == pytest.approx(378, abs=1)


# -- pictures, drawings and text at a place of its own -------------------------------------------------

def test_a_logo_and_a_bar_are_behind_the_text(tmp_path):
    def draw(c):
        c.setFillColorRGB(0, 0.4, 0.2)
        c.rect(0, 740, 612, 30, stroke=0, fill=1)
        c.drawImage(ImageReader(Image.effect_noise((60, 40), 60).convert("RGB")), 450, 640, 90, 60)
        c.setFillColorRGB(1, 1, 1)
        c.drawString(72, 750, "Town Council")
        c.setFillColorRGB(0, 0, 0)
        wrap(c, PROSE, 72, 700, 340)

    doc = convert(tmp_path, draw)
    root = ET.fromstring(doc.xml)
    anchors = [(int(a.find(f"{WP}positionH/{WP}posOffset").text) / 12700,
                int(a.find(f"{WP}positionV/{WP}posOffset").text) / 12700, a) for a in root.iter(WP + "anchor")]
    assert all(a.get("behindDoc") == "1" for _, _, a in anchors)
    bar, logo = sorted(anchors, key=lambda a: a[1])
    assert bar[:2] == pytest.approx((0, 22), abs=1) and logo[:2] == pytest.approx((450, 92), abs=1)
    assert next(bar[2].iter(A + "srgbClr")).get("val") == "006633"
    assert len([n for n in doc.names if n.startswith("word/media/")]) == 1
    assert "Town Council" in " ".join(Docx.text(p) for p in root.iter(W + "p"))


def test_turned_text_and_a_watermark(tmp_path):
    def draw(c):
        c.saveState()
        c.setFillColorRGB(0.85, 0.85, 0.85)
        c.setFont("Helvetica-Bold", 80)
        c.translate(306, 396)
        c.rotate(45)
        c.drawCentredString(0, 0, "DRAFT")
        c.restoreState()
        wrap(c, PROSE, 72, 700, 460)
        c.saveState()
        c.translate(30, 300)
        c.rotate(90)
        c.drawString(0, 0, "Form 12, revised")
        c.restoreState()

    doc = convert(tmp_path, draw)
    assert doc.texts() == [PROSE], "neither is mixed into the text"
    labels = {}
    for anchor in ET.fromstring(doc.xml).iter(WP + "anchor"):
        text = "".join(t.text for t in anchor.iter(W + "t"))
        labels[text] = (anchor.get("behindDoc"), anchor)
    behind, mark = labels["DRAFT"]
    assert behind == "1" and mark.find(f".//{A}prstTxWarp") is not None
    assert int(mark.find(f".//{A}xfrm").get("rot")) / 60000 == pytest.approx(315, abs=1)
    assert next(mark.iter(W + "color")).get(W + "val") == "D9D9D9"
    assert labels["Form 12, revised"][1].find(f".//{WPS}bodyPr").get("vert") == "vert270"


def test_thousands_of_lines_are_one_picture(tmp_path):
    """A map or a plan: Word can't work with a shape for each of its lines."""
    def draw(c):
        c.drawString(72, 750, "Contours of the hill")
        c.setLineWidth(0.3)
        for k in range(5000):
            x, y = 80 + (k * 37) % 440, 100 + (k * 53) % 560
            c.line(x, y, x + 5 + k % 7, y + 3 + k % 11)

    doc = convert(tmp_path, draw)
    assert doc.texts() == ["Contours of the hill"]
    assert len([n for n in doc.names if n.startswith("word/media/")]) == 1
    assert len(list(ET.fromstring(doc.xml).iter(WP + "anchor"))) <= 3


# -- text that doesn't show, and text that is hard to read ---------------------------------------------

def test_covered_text_does_not_show_in_word_either(tmp_path):
    def draw(c):
        y = wrap(c, PROSE, 72, 700, 460)
        c.drawString(72, y - 40, "Old price 45.00")
        c.setFillColorRGB(1, 1, 1)
        c.rect(60, y - 50, 300, 30, stroke=0, fill=1)

    doc = convert(tmp_path, draw)
    (run,) = [r for r in ET.fromstring(doc.xml).iter(W + "r")
              if "Old price" in "".join(t.text or "" for t in r.findall(W + "t"))]
    assert run.find(f"{W}rPr/{W}vanish") is not None


def test_a_scan_with_recognised_text_keeps_the_text_that_flows(tmp_path, monkeypatch):
    def draw(c):
        c.drawImage(ImageReader(Image.new("RGB", (600, 800), "white")), 0, 0, 612, 792)
        t = c.beginText(72, 700)
        t.setTextRenderMode(3)
        for line in ["Text that was recognised", "on a scanned page"]:
            t.textLine(line)
        c.drawText(t)

    src = pdf(tmp_path / "scan.pdf", draw)
    with pytest.raises(wordpage.Scanned):
        wordpage.convert(src, tmp_path / "scan.docx")
    monkeypatch.setattr(office, "has_word", lambda: False)
    notes = []
    out, engine = office.pdf_to_word(src, tmp_path / "scan.docx", notes=notes)
    assert engine == "basic" and out.exists() and not notes


def test_chinese_and_arabic_are_kept(tmp_path):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))

    def draw(c):
        c.setFont("STSong-Light", 14)
        c.drawString(72, 700, "图书馆的新计划")
        c.setFont("Helvetica", 11)
        c.drawString(72, 660, "The plan for the library")

    doc = convert(tmp_path, draw)
    assert doc.texts() == ["图书馆的新计划", "The plan for the library"]


def lettered(path, lines, letters):
    """A PDF with ``lines`` [(x, y, text)] as they look on the page, left to right. A
    font has no Hebrew here: other letters stand for ``letters`` {code: text}."""
    pdf(path, lambda c: [c.drawString(x, y, text) for x, y, text in lines])
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /H def 1 begincodespacerange "
            f"<00> <FF> endcodespacerange {len(letters)} beginbfchar "
            + " ".join(f"<{ord(k):02X}> <{v.encode('utf-16-be').hex()}>" for k, v in letters.items())
            + " endbfchar endcmap CMapName currentdict /CMap defineresource pop end end")
    with pikepdf.open(path, allow_overwriting_input=True) as p:
        for font in p.pages[0].Resources.Font.values():
            font.ToUnicode = p.make_stream(cmap.encode())
        p.save(path)
    return path


HEBREW = {**{chr(97 + k): chr(0x5D0 + k) for k in range(26)}, **{c: c for c in " 0123456789.,:()ACLTME"}}


def test_text_read_from_the_right(tmp_path):
    """"cba" on the page is alef, bet, gimel, read from the right; figures and Latin words
    in it keep their order, and Word is told which way the paragraph goes."""
    src = lettered(tmp_path / "in.pdf", [(300, 700, ".fed ACME ihg 4,500 cba"), (72, 600, "ACME LTD")], HEBREW)
    abc, defe, ghi = "\u05d0\u05d1\u05d2", "\u05d3\u05d4\u05d5", "\u05d6\u05d7\u05d8"
    doc = Docx(wordpage.convert(src, tmp_path / "out.docx"))
    assert doc.texts() == [f"{abc} 4,500 {ghi} ACME {defe}.", "ACME LTD"]
    p = doc.find("4,500")
    assert p.find(f"{W}pPr/{W}bidi") is not None and doc.find("LTD").find(f"{W}pPr/{W}bidi") is None
    assert "rtl" in look(p, abc) and "rtl" not in look(p, "ACME")
    ind = p.find(f"{W}pPr/{W}ind")
    margin = int(doc.body.find(W + "sectPr").find(W + "pgMar").get(W + "right"))
    width = canvas.Canvas("x").stringWidth(".fed ACME ihg 4,500 cba", "Helvetica", 12)
    assert (margin + int(ind.get(W + "left"))) / 20 == pytest.approx(612 - 300 - width, abs=1), "from the right"


def test_arabic_letters_joined_in_one_shape_are_in_order():
    """pdfium gives them in the order they are read in or turned round, as the font has it."""
    from pdfmanager import layout

    def line(*glyphs):  # as they are read: each further left
        chars, x = [], 300
        for glyph in glyphs:
            x -= 8
            for ch in glyph:
                c = layout.Char()
                c.text, c.x0, c.x1, c.base, c.size, c.angle, c.space, c.raised = ch, x, x + 8, 100, 12, 0, False, 0
                chars.append(c)
        return layout.lines_of(layout.as_set(chars))[0].text

    house = "\u0627\u0644\u0645\u0646\u0632\u0644"  # al-manzil, lam and meem in one shape
    assert line("\u0627", "\u0644\u0645", "\u0646", "\u0632", "\u0644") == house
    assert line("\u0627", "\u0645\u0644", "\u0646", "\u0632", "\u0644") == house


def test_markdown_and_html_read_from_the_right_too(tmp_path):
    from pdfmanager import layout

    src = lettered(tmp_path / "in.pdf", [(300, 700, ")cb( 12 fed cba"), (300, 680, "ihg")], HEBREW)
    with layout.Document(src) as doc:
        first, second = [line.text for line in doc.page(0).lines]
    assert first == "\u05d0\u05d1\u05d2 \u05d3\u05d4\u05d5 12 (\u05d1\u05d2)" and second == "\u05d6\u05d7\u05d8"


# -- files with something wrong ------------------------------------------------------------------------

def test_empty_pages_stay_and_an_empty_file_converts(tmp_path):
    def words(c):
        c.drawString(72, 700, "Words on this page")

    doc = convert(tmp_path, [words, lambda c: None, words])
    assert doc.pages == 3 and doc.texts() == ["Words on this page"] * 2
    assert convert(tmp_path, lambda c: None).pages == 1


def test_a_locked_file_needs_its_password(tmp_path):
    src = pdf(tmp_path / "in.pdf", lambda c: c.drawString(72, 700, "For your eyes only"))
    with pikepdf.open(src) as p:
        p.save(tmp_path / "locked.pdf", encryption=pikepdf.Encryption(user="open", owner="own"))
    with pytest.raises(core.PdfManagerError):
        wordpage.convert(tmp_path / "locked.pdf", tmp_path / "out.docx")
    assert not (tmp_path / "out.docx").exists()
    out = wordpage.convert(tmp_path / "locked.pdf", tmp_path / "out.docx", password="open")
    assert Docx(out).texts() == ["For your eyes only"]


def test_a_failure_falls_back_to_text_that_flows_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(office, "has_word", lambda: False)
    monkeypatch.setattr(wordpage, "read", lambda *a, **k: 1 / 0)
    src = pdf(tmp_path / "in.pdf", lambda c: wrap(c, PROSE, 72, 700, 460))
    notes = []
    out, engine = office.pdf_to_word(src, tmp_path / "out.docx", notes=notes)
    assert engine == "basic" and out.stat().st_size > 1000 and "without its layout" in notes[0]


def test_only_some_pages(tmp_path):
    draws = [lambda c, n=n: c.drawString(72, 700, f"This is page {n}") for n in range(1, 6)]
    doc = convert(tmp_path, draws, pages="2,4-5")
    assert doc.texts() == ["This is page 2", "This is page 4", "This is page 5"] and doc.pages == 3


# -- the writer ----------------------------------------------------------------------------------------

def test_the_writer_leaves_nothing_behind_when_it_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(docxwrite.os, "replace", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        docxwrite.write([docxwrite.Sheet(612, 792)], tmp_path / "a.docx")
    assert not list(tmp_path.iterdir())


def test_letters_xml_cannot_hold_are_left_out(tmp_path):
    sheet = docxwrite.Sheet(612, 792, [docxwrite.Para([docxwrite.Run("a\x00b\x0b <&> \ud800c", docxwrite.Look())])])
    assert Docx(docxwrite.write([sheet], tmp_path / "a.docx", title="x\x01y <b>")).texts() == ["ab <&> c"]


def test_the_app_says_why_a_scan_lost_its_layout(tmp_path, monkeypatch):
    from pdfmanager import gui

    def draw(c):
        c.drawImage(ImageReader(Image.new("RGB", (60, 80), "white")), 0, 0, 612, 792)
        t = c.beginText(72, 700)
        t.setTextRenderMode(3)
        t.textLine("Text that was recognised on a scanned page")
        c.drawText(t)

    monkeypatch.setattr(office, "has_word", lambda: False)
    work, notes = tmp_path / "work", []
    work.mkdir()
    gui.run_operation("to-word", [pdf(tmp_path / "scan.pdf", draw)], {}, work=work, notes=notes)
    assert notes == ["scan.pdf is a scan with recognised text, so its text was converted without its layout."]
