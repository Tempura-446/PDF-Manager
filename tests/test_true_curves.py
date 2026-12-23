# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Curves stay curves between DXF and PDF (curves.py, cadread.py, dxf.py;
docs/superpowers/specs/2026-12-23-true-curves-design.md)."""

import functools
import math
import random
import re

import pikepdf
import pytest

from pdfmanager import cadread, curves, dxf, viewports

ezdxf = pytest.importorskip("ezdxf")
KAPPA = 0.5522847498307936


def bulged_area(points):
    """The area of a closed polyline [(x, y, bulge)]."""
    total = 0.0
    for (x0, y0, b), (x1, y1, _) in zip(points, points[1:] + points[:1]):
        total += (x0 * y1 - x1 * y0) / 2
        if b:
            sweep, chord = 4 * math.atan(b), math.dist((x0, y0), (x1, y1))
            r = chord / 2 / math.sin(abs(sweep) / 2)
            total += math.copysign(r * r * (abs(sweep) - math.sin(abs(sweep))) / 2, sweep)
    return abs(total)


def back(tmp_path, build, unit=6, scale="1:50", **kwargs):
    """A drawing made by ``build(msp, doc)``, to PDF and back: its entities by kind."""
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = unit
    build(doc.modelspace(), doc)
    doc.saveas(tmp_path / "a.dxf")
    dxf.dxf_to_pdf(tmp_path / "a.dxf", tmp_path / "a.pdf", paper="A1", scale=scale, **kwargs)
    dxf.pdf_to_dxf(tmp_path / "a.pdf", tmp_path / "b.dxf")
    found = {}
    for e in ezdxf.readfile(tmp_path / "b.dxf").modelspace():
        found.setdefault(e.dxftype(), []).append(e)
    return found


@pytest.mark.parametrize("unit, k", [(6, 1.0), (4, 1000.0), (2, 3.280839895)])
def test_circles_arcs_and_ellipses_come_back_as_they_were(tmp_path, unit, k):
    def build(m, _):
        m.add_circle((5 * k, 5 * k), 2 * k)
        m.add_arc((12 * k, 3 * k), 2.5 * k, 350, 80)
        m.add_arc((3 * k, 11 * k), 1.5 * k, 20, 340)
        m.add_ellipse((14 * k, 9 * k), (2 * k, 1 * k), 0.5)
        m.add_ellipse((20 * k, 9 * k), (0, 3 * k), 0.4, 0.5, 4.0)

    found = back(tmp_path, build, unit)
    assert {kind: len(v) for kind, v in found.items()} == {"CIRCLE": 1, "ARC": 2, "ELLIPSE": 2}

    def near(v):
        return pytest.approx(v, rel=5e-5)

    assert found["CIRCLE"][0].dxf.radius == near(2 * k)
    a, b = found["ARC"]
    assert (a.dxf.radius, b.dxf.radius) == (near(2.5 * k), near(1.5 * k))
    assert [(e.dxf.start_angle, e.dxf.end_angle) for e in (a, b)] == [(pytest.approx(350, abs=0.01), pytest.approx(80, abs=0.01)), (pytest.approx(20, abs=0.01), pytest.approx(340, abs=0.01))]
    whole, part = found["ELLIPSE"]
    assert (whole.dxf.major_axis.magnitude, whole.dxf.ratio) == (near(math.hypot(2, 1) * k), pytest.approx(0.5, abs=1e-4))
    assert part.dxf.major_axis.magnitude == pytest.approx(3 * k, rel=1e-4) and part.dxf.ratio == pytest.approx(0.4, abs=1e-4)

    def long(e):
        pts = list(e.flattening(1e-4 * k))
        return sum((q - p).magnitude for p, q in zip(pts, pts[1:]))

    true = ezdxf.new().modelspace().add_ellipse((20 * k, 9 * k), (0, 3 * k), 0.4, 0.5, 4.0)
    assert long(part) == pytest.approx(long(true), rel=2e-4)


def test_the_corners_of_a_polyline_stay_round(tmp_path):
    slot = [(0, 0, 0), (6, 0, 1), (6, 2, 0), (0, 2, 1)]
    room = [(10, 0, 0), (15, 0, 0), (15, 3, math.tan(math.pi / 8)), (14, 4, 0), (10, 4, 0)]
    found = back(tmp_path, lambda m, _: [m.add_lwpolyline(p, format="xyb", close=True) for p in (slot, room)])
    assert list(found) == ["LWPOLYLINE"] and all(e.closed for e in found["LWPOLYLINE"])
    got = [[tuple(p) for p in e.get_points("xyb")] for e in found["LWPOLYLINE"]]
    assert [len(p) for p in got] == [4, 5]
    assert bulged_area(got[0]) == pytest.approx(12 + math.pi, rel=5e-5)
    assert bulged_area(got[1]) == pytest.approx(20 - (1 - math.pi / 4), rel=5e-5)


def test_a_free_curve_comes_back_as_one_spline(tmp_path):
    points = [(0, 0), (3, 2), (6, 0), (9, 3), (12, 1)]
    found = back(tmp_path, lambda m, _: m.add_spline(points))
    assert {k: len(v) for k, v in found.items()} == {"SPLINE": 1}
    new = [p for p in found["SPLINE"][0].flattening(0.001)]
    old = [p for p in ezdxf.new().modelspace().add_spline(points).flattening(0.001)]
    shift = old[0] - new[0]
    assert max(min((n + shift - o).magnitude for o in old) for n in new) < 0.02


def test_blocks_in_blocks_and_mirrored_ones(tmp_path):
    def build(m, doc):
        inner = doc.blocks.new("DOOR")
        inner.add_arc((0, 0), 1, 0, 90)
        inner.add_line((0, 0), (1, 0))
        outer = doc.blocks.new("ROOM")
        outer.add_blockref("DOOR", (5, 0))
        m.add_blockref("ROOM", (0, 0))
        m.add_blockref("DOOR", (10, 5), dxfattribs={"xscale": -1})
        m.add_blockref("DOOR", (20, 5), dxfattribs={"xscale": 2, "yscale": 1})   # no circle any more

    found = back(tmp_path, build)
    assert sorted(round(e.dxf.radius, 3) for e in found["ARC"]) == [1, 1] and len(found["LINE"]) == 3 and len(found["ELLIPSE"]) == 1
    turned = [(round(e.dxf.start_angle) % 360, round(e.dxf.end_angle) % 360) for e in found["ARC"]]
    assert sorted(turned) == [(0, 90), (90, 180)]


def test_hatches_leave_holes_and_patterns_are_lines(tmp_path):
    def build(m, _):
        solid = m.add_hatch(color=1)
        solid.paths.add_polyline_path([(0, 0), (4, 0), (4, 4), (0, 4)], is_closed=True)
        solid.paths.add_polyline_path([(1, 1), (3, 1), (3, 3), (1, 3)], is_closed=True, flags=16)
        lines = m.add_hatch(color=2)
        lines.set_pattern_fill("ANSI31", scale=0.1)
        lines.paths.add_polyline_path([(6, 0), (10, 0), (10, 4), (6, 4)], is_closed=True)

    found = back(tmp_path, build)
    import pypdfium2

    page = pypdfium2.PdfDocument(tmp_path / "a.pdf")[0]
    image, pt = page.render(scale=1).to_pil().convert("L"), 1 / 50 / 0.0254 * 72
    x0, y0 = (page.get_width() - 10 * pt) / 2, (page.get_height() - 4 * pt) / 2

    def at(x, y):
        return image.getpixel((round(x0 + x * pt), round(page.get_height() - y0 - y * pt)))

    assert at(0.5, 0.5) < 200 and at(2, 2) == 255   # filled, with its hole
    assert len(found["LINE"]) > 10 and len(found["HATCH"]) == 1


@pytest.mark.parametrize("plain_sum", [False, True])
def test_dashed_lines_stay_dashed_and_hidden_text_hidden(tmp_path, monkeypatch, plain_sum):
    if plain_sum:  # (as sum() adds up before Python 3.12)
        monkeypatch.setattr("ezdxf.entities.ltype.sum", lambda values: functools.reduce(lambda a, b: a + b, values, 0), raising=False)

    def pattern(linetype):
        dashes = list(linetype.simplified_line_pattern())
        return dashes[:-1] if len(dashes) % 2 else dashes

    def build(m, doc):
        doc.layers.add("AXES", linetype="CENTER")
        m.add_line((0, 0), (10, 0), dxfattribs={"linetype": "DASHED", "ltscale": 0.5})
        m.add_line((0, 1), (10, 1), dxfattribs={"layer": "AXES"})
        m.add_line((0, 2), (10, 2))

    lines = back(tmp_path, build)["LINE"]
    doc = lines[0].doc
    made = [pattern(doc.linetypes.get(e.dxf.linetype)) if e.dxf.linetype.startswith("DASH") else () for e in sorted(lines, key=lambda e: e.dxf.start.y)]
    std = ezdxf.new(setup=True).linetypes
    assert made[0] == pytest.approx([v / 2 for v in pattern(std.get("DASHED"))], abs=1e-4)
    assert made[1] == pytest.approx(pattern(std.get("CENTER")), abs=1e-4) and made[2] == ()

    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(300, 300))
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F=pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica)))
    page.Contents = pdf.make_stream(b"BT /F 10 Tf 20 20 Td (seen) Tj 3 Tr 0 40 Td (not seen) Tj ET")
    pdf.save(tmp_path / "x.pdf")
    dxf.pdf_to_dxf(tmp_path / "x.pdf", tmp_path / "x.dxf")
    made = ezdxf.readfile(tmp_path / "x.dxf")
    assert {e.dxf.text: made.layers.get(e.dxf.layer).is_on() for e in made.modelspace()} == {"seen": True, "not seen": False}


def test_text_goes_where_the_drawing_has_it(tmp_path):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    m = doc.modelspace()
    m.add_line((0, 0), (1000, 600))
    m.add_text("4200", height=50).set_placement((500, 300), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    m.add_mtext("3600", dxfattribs={"char_height": 50, "insert": (200, 300), "attachment_point": 5, "rotation": 90})
    items = [i for e in m for i in cadread.items(e) if i[0] == "text"]
    for item, middle in zip(items, ((500, 300), (200, 300))):
        reach = cadread.reach(item)
        assert [sum(p[k] for p in reach) / 4 for k in (0, 1)] == [pytest.approx(v, abs=1) for v in middle]
    doc.saveas(tmp_path / "t.dxf")
    dxf.dxf_to_pdf(tmp_path / "t.dxf", tmp_path / "t.pdf", paper="A4", scale="1:5")
    import pypdfium2

    text = pypdfium2.PdfDocument(tmp_path / "t.pdf")[0].get_textpage()
    at = text.search("4200").get_next()
    left = text.get_charbox(at[0])
    right = text.get_charbox(at[0] + 3)
    assert left[3] - left[1] == pytest.approx(50 / 5 / 25.4 * 72, rel=0.05)     # as high as it says
    with pikepdf.open(tmp_path / "t.pdf") as pdf:
        assert (left[0] + right[2]) / 2 == pytest.approx(float(pdf.pages[0].mediabox[2]) / 2, abs=1.2)  # (give or take the room round a digit in the PC's own font)


def segments(points):
    return [("L", a, b) for a, b in zip(points, points[1:])]


def test_circles_drawn_as_many_short_lines():
    for n, grid in ((24, 0.0), (72, 0.0), (96, 0.12)):
        dots = [(100 + 40 * math.cos(2 * math.pi * k / n), 90 + 40 * math.sin(2 * math.pi * k / n)) for k in range(n)]
        if grid:
            dots = [(math.floor(x / grid) * grid, math.floor(y / grid) * grid) for x, y in dots]
        [(kind, cx, cy, r)] = curves.shapes(segments([*dots, dots[0]]), True, grid=grid)
        assert kind == "circle" and r == pytest.approx(40, abs=0.001 + grid / 4) and math.dist((cx, cy), (100, 90)) < 0.001 + grid


def test_small_circles_are_circles_too():
    for r in (0.2, 0.9, 3):
        c = [(round(x, 3), round(y, 3)) for q in curves.arc_cubics(50, 60, r, 0.3, 2 * math.pi, math.pi / 2) for x, y in q]
        [shape] = curves.shapes([("C", *c[k:k + 4]) for k in range(0, 16, 4)], True)
        assert shape == ("circle", pytest.approx(50, abs=0.002), pytest.approx(60, abs=0.002), pytest.approx(r, abs=0.002))


def test_what_is_no_circle_stays_what_it_is():
    square = [(0, 0), (50, 0), (50, 50), (0, 50), (0, 0)]
    octagon = [(30 * math.cos(math.pi / 4 * k), 30 * math.sin(math.pi / 4 * k)) for k in range(9)]
    seed = random.Random(4)
    wild = [(seed.uniform(0, 300), seed.uniform(0, 300)) for _ in range(40)]
    for points in (square, octagon, wild):
        [(kind, *_rest)] = curves.shapes(segments(points), points is not wild)
        assert kind == "poly" and all(b == 0 for *_xy, b in _rest[0])
    for _ in range(300):  # any one curve is never a circle, unless it's as good as one
        c = [(seed.uniform(0, 200), seed.uniform(0, 200)) for _ in range(4)]
        [shape] = curves.shapes([("C", *c)])
        if shape[0] == "arc":
            _, cx, cy, r, *_ = shape
            assert max(abs(math.dist(curves.cubic_point(c, t / 20), (cx, cy)) - r) for t in range(21)) < 0.05


def test_a_turned_page_comes_out_upright(tmp_path):
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(600, 400))
    k = 50 * KAPPA
    page.Contents = pdf.make_stream(f"100 100 m 300 100 l S 150 200 m 150 {200 + k} {100 + k} 250 100 250 c S".encode())
    page.Rotate = 90
    pdf.save(tmp_path / "r.pdf")
    dxf.pdf_to_dxf(tmp_path / "r.pdf", tmp_path / "r.dxf")
    line, arc = ezdxf.readfile(tmp_path / "r.dxf").modelspace()
    # Shown turned to the right: what ran to the right runs down.
    assert (line.dxf.start.x, line.dxf.start.y, line.dxf.end.x, line.dxf.end.y) == pytest.approx((100, 500, 100, 300))
    assert arc.dxftype() == "ARC" and (arc.dxf.center.x, arc.dxf.center.y, arc.dxf.radius) == pytest.approx((200, 500, 50), abs=0.02)


def test_the_scale_stored_with_it_is_exact(tmp_path):
    doc = ezdxf.new("R2010")
    doc.header["$LUNITS"], doc.header["$INSUNITS"] = 4, 0    # feet and inches, but the unit isn't said
    doc.modelspace().add_line((0, 0), (480, 0))
    doc.modelspace().add_line((0, 0), (0, 300))
    doc.saveas(tmp_path / "h.dxf")
    said = dxf.dxf_to_pdf(tmp_path / "h.dxf", tmp_path / "h.pdf", paper="Arch D", scale='1/4" = 1\'-0"')
    assert said["units"] == "in"
    assert viewports.stored_scales(tmp_path / "h.pdf")[1][0]["ratio"] == pytest.approx(48)
    with pikepdf.open(tmp_path / "h.pdf") as pdf:
        drawn = pdf.pages[0].Contents.read_bytes().decode()
    x0, x1 = (float(v) for v in re.search(r"([\d.]+) [\d.]+ m ([\d.]+) [\d.]+ l", drawn).groups())
    assert x1 - x0 == pytest.approx(480 * 72 / 48, abs=1e-3)
