# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Redaction over drawings (redactshapes.py): tinted rows, backgrounds and
frames are cut out exactly, so the page stays text; what the check at the
end reports; pages in a file that no reader shows."""

import io
import random

import numpy as np
import pikepdf
import pypdfium2 as pdfium
import pytest
from pikepdf import Array, Dictionary, Name

from pdfmanager import archive, cli, redact, redactcontent, redactshapes


def _pdf(path, content, pages=1):
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica,
                                        Encoding=Name.WinAnsiEncoding))
    for number in range(1, pages + 1):
        pdf.add_blank_page(page_size=(300, 300))
        page = pdf.pages[-1]
        page.Resources = Dictionary(Font=Dictionary(F=font))
        page.Contents = pdf.make_stream(content.replace("NUMBER", str(number)).encode())
    pdf.save(path)
    return path


def _drawn(path, scale=2):
    doc = pdfium.PdfDocument(path)
    try:
        return np.asarray(doc[0].render(scale=scale).to_pil().convert("RGB"), dtype=int)
    finally:
        doc.close()


def _text(path):
    doc = pdfium.PdfDocument(path)
    try:
        return doc[0].get_textpage().get_text_range()
    finally:
        doc.close()


def _points(path):
    """Every point of the drawings on the first page, as shown on it."""
    found, stack, ctm = [], [], redactcontent.IDENTITY
    with pikepdf.open(path) as pdf:
        for ins in pikepdf.parse_content_stream(pdf.pages[0]):
            op = str(ins.operator)
            if op == "q":
                stack.append(ctm)
            elif op == "Q":
                ctm = stack.pop()
            elif op == "cm":
                ctm = redactcontent._mul(tuple(map(float, ins.operands)), ctm)
            elif op in ("m", "l", "re", "c"):
                found += [(op, *p) for p in redactcontent.Scrubber._path_points(op, ins.operands, ctm)]
    return found


def _under(points, boxes):
    """Those strictly under one of the boxes (the black boxes themselves only touch their own)."""
    return [p for p in points if any(x0 + 0.02 < p[1] < x1 - 0.02 and y0 + 0.02 < p[2] < y1 - 0.02
                                     for x0, y0, x1, y1 in boxes)]


def _same_beside(before, after, boxes):
    """Whether both look the same but for the boxes (and lines a pixel wide: edges fall between two)."""
    a, b, beside = _drawn(before), _drawn(after), np.ones((600, 600), dtype=bool)
    for x0, y0, x1, y1 in boxes:
        beside[max(0, int(600 - 2 * y1) - 3):int(600 - 2 * y0) + 4, max(0, int(2 * x0) - 3):int(2 * x1) + 4] = False
    off = (np.abs(a - b).max(axis=2) > 40) & beside
    return not (off[1:, 1:] & off[:-1, 1:] & off[1:, :-1] & off[:-1, :-1]).sum() > 2


TABLE = """1 1 1 rg 0 0 300 300 re f 0.9 0.9 0.6 rg 20 190 260 20 re f* 0 0 0 RG 0.5 w 20 190 260 20 re S
0 0 0 rg BT /F 11 Tf 30 196 Td (Account of Alexandra Miller, London) Tj ET"""


def test_a_word_on_a_tinted_row_goes_and_the_page_stays_text(tmp_path):
    path, out = _pdf(tmp_path / "t.pdf", TABLE), tmp_path / "o.pdf"
    report = redact.redact(path, out, terms=["Alexandra"])
    assert report == {1: 1} and report.pictures == {} and report.proof["clean"], report.proof
    words = _text(out)
    assert "Alexandra" not in words and "Account of" in words and "Miller, London" in words
    boxes = [entry["box"] for entry in report.redaction_log]
    assert _same_beside(path, out, boxes) and _under(_points(out), boxes) == []
    with pikepdf.open(out) as pdf:  # the frame around the row is as it was
        assert b"20 190 260 20 re\nS" in pdf.pages[0].Contents.read_bytes()


BAR = {"re": "40 100 160 30 re", "turned": "200 130 -160 -30 re",
       "corners": "40 100 m 40 130 l 200 130 l 200 100 l h", "open": "200 100 m 40 100 l 40 130 l 200 130 l"}


@pytest.mark.parametrize("paint", ["f", "f*", "B", "b*"])
@pytest.mark.parametrize("shape", BAR)
@pytest.mark.parametrize("matrix", ["1 0 0 1 0 0", "0.5 0 0 0.5 0 0", "0 1 -1 0 300 0", "300 0 0 300 0 0"])
def test_where_a_bar_ends_under_the_box_cant_be_found(tmp_path, paint, shape, matrix):
    unit = {"0.5": 2, "300": 1 / 300}.get(matrix.split()[0], 1)
    drawing = " ".join(f"{float(v) * unit:.6f}" if v.lstrip("-").isdigit() else v for v in BAR[shape].split())
    path = _pdf(tmp_path / "b.pdf", f"q {matrix} cm 0 0.4 0.8 rg 0.8 0 0 RG {2 * unit:.5f} w {drawing} {paint} Q")
    box = (150, 90, 230, 140) if matrix != "0 1 -1 0 300 0" else (160, 150, 210, 230)  # over the bar's end
    data, failed, _ = redactcontent.remove(path, None, {0: [box]})
    assert failed == {}
    (tmp_path / "o.pdf").write_bytes(data)
    points = _points(tmp_path / "o.pdf")
    assert _under(points, [box]) == [] and _same_beside(path, tmp_path / "o.pdf", [box])
    end = 1 if matrix != "0 1 -1 0 300 0" else 2
    assert max(p[end] for p in points if p[0] != "re") <= box[end - 1] + 0.01


def test_a_shape_that_isnt_plain_still_makes_the_page_a_picture(tmp_path):
    for drawing in ("40 100 m 120 160 l 200 100 l h f", "40 100 m 80 200 160 200 200 100 c f", "40 100 m 200 130 l S",
                    "40 100 160 30 re W f"):
        path = _pdf(tmp_path / "s.pdf", "0 0.4 0.8 rg 1 w " + drawing)
        assert redactcontent.remove(path, None, {0: [(110, 90, 150, 140)]})[1] == {0: "a drawing crosses a redacted area"}


def test_a_frame_is_cut_only_where_its_middle_is_under_the_box(tmp_path):
    path = _pdf(tmp_path / "f.pdf", "4 w 40 100 160 60 re S")
    for box, cut in (((60, 110, 120, 150), False), ((60, 101, 120, 150), False), ((60, 99, 120, 150), True)):
        data, failed, _ = redactcontent.remove(path, None, {0: [box]})
        (tmp_path / "o.pdf").write_bytes(data)
        assert failed == {}
        assert (("l", 60, 100) in {(p[0], round(p[1]), round(p[2])) for p in _points(tmp_path / "o.pdf")}) == cut


def test_the_line_that_closes_a_shape_stays(tmp_path):
    """"b*" closes its last shape: that goes on when another shape before it is cut."""
    path = _pdf(tmp_path / "c.pdf", "0.8 1 0.3 rg 0.8 0 0 RG 3 w 20 20 60 60 re 120 120 m 120 200 l 220 200 l 220 120 l b*")
    data, failed, _ = redactcontent.remove(path, None, {0: [(60, 40, 100, 60)]})
    (tmp_path / "o.pdf").write_bytes(data)
    assert failed == {} and _same_beside(path, tmp_path / "o.pdf", [(60, 40, 100, 60)])


@pytest.mark.parametrize("seed", range(40))
def test_any_rectangles_and_boxes(tmp_path, seed):
    rnd = random.Random(seed)
    boxes = [(x, y, x + rnd.uniform(3, 60), y + rnd.uniform(3, 25))
             for x, y in ((rnd.uniform(10, 250), rnd.uniform(10, 250)) for _ in range(rnd.choice([1, 2, 5, 20])))]
    drawing = []
    for _ in range(3):
        drawing.append(f"{rnd.random():.2f} {rnd.random():.2f} {rnd.random():.2f} rg {rnd.choice([1, 3])} w")
        drawing += ["{:.1f} {:.1f} {:.1f} {:.1f} re".format(*(rnd.uniform(5, 200) for _ in range(4))) for _ in range(rnd.choice([1, 2]))]
        drawing.append(rnd.choice(["f", "f*", "S", "s", "B", "b*"]))
    path = _pdf(tmp_path / "r.pdf", "\n".join(drawing))
    data, failed, _ = redactcontent.remove(path, None, {0: boxes})
    (tmp_path / "o.pdf").write_bytes(data)
    points = [p for p in _points(tmp_path / "o.pdf") if p[0] != "re"]
    assert failed == {} and _under(points, boxes) == [] and _same_beside(path, tmp_path / "o.pdf", boxes)


def test_outlines_run_the_way_the_rectangle_did():
    square = [(0, 0), (10, 0), (10, 10), (0, 10)]
    for points, sign in ((square, 1), (square[::-1], -1)):
        outer, hole = sorted(redactshapes.rectangle_outside(points, [(4, 4, 6, 6)]), key=lambda o: -abs(redactshapes._signed(o)))
        assert redactshapes._signed(outer) == 200 * sign and redactshapes._signed(hole) == -8 * sign
    assert redactshapes.rectangle_outside(square, [(-1, -1, 11, 11)]) == []


# -- the check at the end --------------------------------------------------------------------------------------

def test_the_neighbours_of_a_removed_word_are_no_finding(tmp_path):
    path = _pdf(tmp_path / "n.pdf", "BT /F 12 Tf 20 200 Td (other mother Theory gathered rfthey) Tj ET")
    report = redact.redact(path, tmp_path / "o.pdf", terms=["the"])
    assert report == {1: 5} and report.proof["clean"], report.proof["found"]


def test_a_letter_left_under_a_box_is_a_finding(tmp_path):
    path = _pdf(tmp_path / "l.pdf", "BT /F 12 Tf 20 200 Td (Alexandra) Tj ET")
    proof = redact.check_redacted(path, ["Miller"], areas={0: [(18, 195, 50, 212)]})
    assert not proof["clean"] and proof["found"][0]["what"].startswith("Alex")


def test_the_licence_inside_a_font_is_no_finding(tmp_path):
    path = _pdf(tmp_path / "a.pdf", "BT /F 12 Tf 20 200 Td (The contract of Miller) Tj ET")
    words = b"WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE"
    for start, clean in ((b"\x00\x01\x00\x00\x00\x09", True), (b"OTTO\x00\x09", True), (b"true\x00\x09", True),
                         (b"%!PS-AdobeFont-1.0", True), (b"note: ", False), (b"true: ", False), (b"OTTO said ", False)):
        with pikepdf.open(path) as pdf:
            pdf.pages[0].Resources.Font.F.FontDescriptor = pdf.make_indirect(
                Dictionary(Type=Name.FontDescriptor, FontFile2=pdf.make_stream(start + words)))
            pdf.save(tmp_path / "b.pdf")
        assert redact.redact(tmp_path / "b.pdf", tmp_path / "o.pdf", terms=["contract"]).proof["clean"] == clean


# -- pages nobody sees ------------------------------------------------------------------------------------------

@pytest.fixture
def cut_out(tmp_path):
    """Three pages, of which another program took out the second: an article still leads to it."""
    path = _pdf(tmp_path / "whole.pdf", "BT /F 12 Tf 20 200 Td (Page NUMBER is about Miller) Tj ET", pages=3)
    with pikepdf.open(path) as pdf:
        thread = pdf.make_indirect(Dictionary(Type=Name.Thread))
        beads = [pdf.make_indirect(Dictionary(Type=Name.Bead, T=thread, P=page.obj, R=Array([10, 10, 290, 290])))
                 for page in pdf.pages]
        for k, (bead, page) in enumerate(zip(beads, list(pdf.pages))):
            bead.N, bead.V, page.obj.B = beads[(k + 1) % 3], beads[k - 1], Array([bead])
        thread.F = beads[0]
        pdf.Root.Threads = Array([thread])
        del pdf.Root.Pages.Kids[1]
        pdf.Root.Pages.Count = 2
        pdf.save(tmp_path / "cut.pdf")
    assert b"Page 2" in _inside(tmp_path / "cut.pdf")
    return tmp_path / "cut.pdf"


def _inside(path):
    with pikepdf.open(path) as pdf:
        return b"\n".join(o.read_bytes() for o in pdf.objects if isinstance(o, pikepdf.Stream))


@pytest.mark.parametrize("term, method, found", [("Miller", "remove", 2), ("Miller", "image", 2), ("nothing", "remove", 0)])
def test_redacting_leaves_out_pages_that_no_reader_shows(tmp_path, cut_out, term, method, found):
    out = tmp_path / "o.pdf"
    report = redact.redact(cut_out, out, terms=[term], method=method)
    assert len(report) == found and report.unseen == 1
    assert b"Page 2" not in _inside(out) and len(pdfium.PdfDocument(out)) == 2
    assert not found or report.proof["clean"], report.proof


def test_removing_hidden_data_leaves_them_out_too(tmp_path, cut_out, capsys):
    out = tmp_path / "o.pdf"
    assert archive.sanitize(cut_out, out)["pages"] == 1
    assert b"Page 2" not in _inside(out) and "Page 3" in pdfium.PdfDocument(out)[1].get_textpage().get_text_range()
    assert archive.sanitize(out, tmp_path / "again.pdf")["pages"] == 0
    assert cli.main(["redact", str(cut_out), "-o", str(out), "-t", "Miller"]) in (0, None)
    assert "left out 1 page(s) in the file that no reader shows" in capsys.readouterr().out


def test_other_pages_and_links_stay(tmp_path):
    path = _pdf(tmp_path / "p.pdf", "BT /F 12 Tf 20 200 Td (Page NUMBER) Tj ET", pages=3)
    with pikepdf.open(path) as pdf:
        pdf.pages[0].Annots = Array([pdf.make_indirect(Dictionary(
            Type=Name.Annot, Subtype=Name.Link, Rect=[20, 190, 90, 215], Dest=Array([pdf.pages[2].obj, Name.Fit])))])
        data = io.BytesIO()
        pdf.save(data)
    path.write_bytes(data.getvalue())
    assert archive.sanitize(path, tmp_path / "o.pdf")["pages"] == 0
    with pikepdf.open(tmp_path / "o.pdf") as pdf:
        assert pdf.pages[0].Annots[0].Dest[0].objgen == pdf.pages[2].objgen
