# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""static/linework.js: the lines of a drawing that show, and the circles and
curves they belong to (docs/superpowers/specs/2026-12-23-measuring-right-point-design.md)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HEAD = """
import * as L from "./pdfmanager/static/linework.js";
import { OPS, rect, line, oval, arc, sides, page, pageOf, segs } from "./tests/linework.mjs";
const read = (...steps) => L.segmentsFromOperatorList(page(...steps), OPS, [0, 0, 1000, 1000]);
const say = (v) => console.log(JSON.stringify(v));
"""


def js(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    run = subprocess.run([node, "--input-type=module", "-e", HEAD + script], cwd=ROOT, capture_output=True, text=True,
                         encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_a_line_is_cut_at_the_frame_it_is_drawn_in():
    out = js("""
      const s = read(["save"], ["clip"], ["endPath", rect(100, 100, 200, 100)], line(50, 150, 900, 150), line(0, 0, 90, 90),
        line(100, 100, 300, 100), ["restore"], line(50, 500, 900, 500));
      say({ segs: segs(s), flags: s.flags.map((f) => f & 15) });""")
    # Cut at both sides; one outside is gone; one along the frame's edge stays whole; after the frame ends, whole again.
    assert out["segs"] == [[100, 150, 300, 150], [100, 100, 300, 100], [50, 500, 900, 500]]
    assert out["flags"] == [12, 0, 0]                       # (4: the start is a cut, 8: the end is)


def test_a_frame_of_any_shape_and_frames_within_frames():
    out = js("""
      const s = read(["save"], ["clip"], ["endPath", oval(500, 500, 100)], line(0, 500, 1000, 500),
        ["clip"], ["endPath", rect(500, 0, 500, 1000)], line(0, 560, 1000, 560), ["restore"]);
      const hole = read(["eoClip"], ["endPath", [...rect(100, 100, 300, 300), ...rect(200, 200, 100, 100)]], line(0, 250, 1000, 250));
      say({ round: segs(s), hole: segs(hole) });""")
    assert out["round"][0] == pytest.approx([400, 500, 600, 500], abs=0.02)
    assert out["round"][1] == pytest.approx([500, 560, 580, 560], abs=0.02)
    assert out["hole"] == [[100, 250, 200, 250], [300, 250, 400, 250]]


def test_the_page_and_a_forms_own_frame_cut_too():
    out = js("""
      say({ page: segs(read(line(-50, 10, 50, 10), line(1200, 0, 1200, 50))),
        form: segs(read(["paintFormXObjectBegin", [2, 0, 0, 2, 10, 10], [0, 0, 20, 20]], line(0, 5, 90, 5), ["paintFormXObjectEnd"], line(0, 5, 90, 5))),
        group: segs(read(["beginGroup", { matrix: [2, 0, 0, 2, 10, 10], bbox: [0, 0, 20, 20], smask: null }], ["paintFormXObjectBegin", [2, 0, 0, 2, 10, 10], null],
          line(0, 5, 90, 5), ["paintFormXObjectEnd"], ["endGroup", {}], line(0, 5, 90, 5))),
        mask: segs(read(["beginGroup", { matrix: null, bbox: [0, 0, 900, 900], smask: { subtype: "Luminosity" } }], ["paintFormXObjectBegin", null, null],
          line(0, 5, 90, 5), ["paintFormXObjectEnd"], ["endGroup", {}], line(0, 7, 90, 7))) });""")
    assert out["page"] == [[0, 10, 50, 10]]
    assert out["form"] == [[10, 20, 50, 20], [0, 5, 90, 5]]
    assert out["group"] == [[10, 20, 50, 20], [0, 5, 90, 5]]
    assert out["mask"] == [[0, 7, 90, 7]]                   # what is drawn as a mask isn't on the page


def test_what_cannot_be_seen_is_left_out():
    out = js("""
      const n = (...steps) => segs(read(...steps));
      say({ clear: n(["setGState", [["CA", 0]]], line(0, 5, 90, 5)),
        white: n(["setStrokeRGBColor", "#ffffff"], line(0, 5, 90, 5)),
        whiteOnBlack: n(["fill", rect(0, 0, 1000, 1000)], ["setStrokeRGBColor", "#ffffff"], line(0, 5, 90, 5)).at(-1),
        whiteOnPicture: n(["save"], ["transform", 500, 0, 0, 500, 0, 0], ["paintImageXObject", "img", 9, 9], ["restore"], ["setStrokeRGBColor", "#ffffff"], line(0, 5, 90, 5)),
        whiteBox: n(["setFillRGBColor", "#ffffff"], ["fill", rect(10, 10, 50, 50)]),
        outlined: n(["setFillRGBColor", "#ffffff"], ["fillStroke", rect(10, 10, 50, 50)]).length });""")
    assert out["clear"] == [] and out["white"] == [] and out["whiteBox"] == []
    assert out["whiteOnBlack"] == [0, 5, 90, 5] and out["whiteOnPicture"] == [[0, 5, 90, 5]]
    assert out["outlined"] == 4


def test_a_line_under_a_later_fill_is_hidden_where_it_is_covered():
    out = js("""
      const over = (...first) => read(line(0, 50, 200, 50), ...first, ["fill", rect(80, 40, 40, 20)]);
      const kept = (s) => segs(s).filter((l) => l[1] === 50 && l[3] === 50).sort((a, b) => a[0] - b[0]);
      const s = over(["setFillRGBColor", "#ffffff"]);
      const layer = L.segmentsFromOperatorList(page(line(0, 50, 200, 50), ["beginMarkedContentProps", "OC", { id: "T" }], ["fill", rect(80, 40, 40, 20)], ["endMarkedContent"]), OPS, [0, 0, 1000, 1000]);
      say({ white: kept(s), flags: s.flags.map((f) => f & 15).sort(), seeThrough: kept(over(["setGState", [["ca", 0.5]]])), multiply: kept(over(["setGState", [["BM", "multiply"]]])),
        hatch: kept(over(["setFillColorN", "TilingPattern"])), before: kept(read(["fill", rect(80, 40, 40, 20)], line(0, 50, 200, 50))),
        edge: kept(read(line(80, 50, 120, 50), ["setFillRGBColor", "#ffffff"], ["fill", rect(80, 50, 40, 20)])),
        round: kept(read(line(0, 50, 200, 50), ["setFillRGBColor", "#ffffff"], ["fill", oval(100, 50, 30)])), layer: kept(layer) });""")
    assert out["white"] == [[0, 50, 80, 50], [120, 50, 200, 50]] and out["flags"] == [4, 8]
    whole = [[0, 50, 200, 50]]
    assert out["seeThrough"] == whole and out["multiply"] == whole and out["hatch"] == whole and out["before"] == whole
    assert out["edge"] == [[80, 50, 120, 50]]               # its edge still shows
    assert out["round"][0] == pytest.approx([0, 50, 70, 50], abs=0.02)
    assert out["layer"] == whole                            # (the cover's layer can be switched off)


def test_circles_however_they_are_drawn():
    out = js("""
      const c = (...steps) => read(...steps).circles.map((o) => [o.cx, o.cy, o.r, o.full].map((v) => (typeof v === "number" ? +v.toFixed(4) : v)));
      const apart = []; for (let i = 0; i < 72; i++) { const p = sides(300, 300, 40, 72, i * 5, i * 5 + 5).slice(0, 3), q = sides(300, 300, 40, 72, i * 5 + 5, i * 5 + 10).slice(1, 3); apart.push(line(sides(300, 300, 40, 1, i * 5, i * 5 + 5)[1], sides(300, 300, 40, 1, i * 5, i * 5 + 5)[2], sides(300, 300, 40, 1, i * 5, i * 5 + 5)[4], sides(300, 300, 40, 1, i * 5, i * 5 + 5)[5])); }
      say({ curves: c(oval(200, 200, 50)), small: c(oval(200, 200, 1)), pipe: c(oval(200, 200, 42.52), oval(200, 200, 41.81), oval(200, 200, 41.1)),
        sides: c(sides(200, 200, 50, 72)), apart: c(...apart), door: c(arc(200, 200, 60, 90, 180)), doorSides: c([...line(200, 200, 260, 200).slice(0), ...sides(200, 200, 60, 12, 0, 90)]),
        pieces: c(arc(200, 200, 60, 10, 200, 14)), oval: c(oval(200, 200, 100, 98)), octagon: c(sides(200, 200, 50, 8)), box: c(rect(0, 0, 50, 50)),
        wave: c(line(...Array.from({ length: 60 }, (_, i) => [i * 3, 300 + 20 * Math.sin(i / 6)]).flat())),
        twice: c(["fillStroke", oval(200, 200, 50)], oval(200, 200, 50)).length });""")
    assert out["curves"] == [[200, 200, 50, True]] and out["small"] == [[200, 200, 1, True]]
    assert [round(o[2], 2) for o in out["pipe"]] == [42.52, 41.81, 41.1]
    assert out["sides"] == [[200, 200, 50, True]] and out["apart"] == [[300, 300, 40, True]]
    assert out["door"] == [[200, 200, 60, False]] and out["doorSides"] == [[200, 200, 60, False]]
    assert out["pieces"] == [[200, 200, 60, False]]
    assert out["oval"] == [] and out["octagon"] == [] and out["box"] == [] and out["wave"] == []
    assert out["twice"] <= 2


def test_circles_on_a_coarse_grid():
    """A CAD program's PDF at 600 dpi: every point is a multiple of 0.12 pt."""
    out = js("""
      const s = read(...[30, 90, 200].map((r) => sides(400.03, 400.07, r, 72, 0, 360, 0.12)));
      const t = read(["transform", 0.12, 0, 0, 0.12, 0, 0], ...Array.from({ length: 80 }, (_, i) => line(i * 7, 11, i * 7, 4003)));
      const whole = read(["transform", 0.12, 0, 0, 0.12, 0, 0], ...[30, 90, 200].map((r) => sides(400.03 / 0.12, 400.07 / 0.12, r / 0.12, 72, 0, 360, 1)));
      say({ whole: whole.circles.map((o) => [o.cx, o.cy, o.r]), circles: s.circles.map((o) => [o.cx, o.cy, o.r]), step: t.step, fine: read(...Array.from({ length: 80 }, (_, i) => line(i * 7.1234, 11.4321, i * 7.4321, 400.9876))).step });""")
    for found in (out["circles"], out["whole"]):            # (in points with two decimals; as whole numbers of 0.12 pt)
        assert len(found) == 3
        for (x, y, r), true in zip(found, [30, 90, 200]):
            assert abs(x - 400.03) < 0.04 and abs(y - 400.07) < 0.04 and abs(r - true) < 0.04
    assert out["step"] == pytest.approx(0.12) and out["fine"] < 0.001


def test_an_oval_has_a_center_and_layers_are_kept():
    out = js("""
      const s = read(oval(200, 300, 100, 40));
      const t = L.segmentsFromOperatorList(page(line(0, 0, 9, 0), ["beginMarkedContentProps", "OC", { id: "A" }], line(0, 1, 9, 1), line(0, 2, 9, 2), ["endMarkedContent"], line(0, 3, 9, 3)), OPS);
      say({ centers: s.centers.map((c) => [c.x, c.y]), layers: t.layerOf, contexts: t.contexts.map((c) => c.map((o) => o.id)), none: read(line(0, 0, 9, 0)).contexts });""")
    assert out["centers"] == [pytest.approx([200, 300])]
    assert out["layers"] == [0, 1, 1, 0] and out["contexts"] == [[], ["A"]] and out["none"] is None


def test_a_dense_sheet_with_a_ragged_frame_and_many_covers_is_read_in_time():
    out = js("""
      const ragged = [0, 0, 0]; for (let i = 1; i <= 6000; i++) ragged.push(1, 500 + (400 + 60 * (i % 2)) * Math.cos(i / 6000 * 6.283), 500 + (400 + 60 * (i % 2)) * Math.sin(i / 6000 * 6.283));
      const steps = [["clip"], ["endPath", ragged]];
      for (let i = 0; i < 120000; i++) { const x = (i * 37) % 990, y = (i * 91) % 990; steps.push(line(x, y, x + (i % 9 ? 6 : 400), y + 3)); if (i % 12 === 0) steps.push(["fill", oval(x, y, 9)]); }
      const list = pageOf(steps), t = performance.now(); const s = L.segmentsFromOperatorList(list, OPS, [0, 0, 1000, 1000]);
      say({ ms: performance.now() - t, n: s.length / 4 });""")
    assert out["n"] > 50000
    assert out["ms"] < 6000                                 # (about 1.5 s here)


def test_the_grid_a_plan_was_printed_on():
    """Written as whole numbers under a scale, or as decimals; not a house that happens to stand on quarter inches."""
    out = js("""
      const walls = (at) => Array.from({ length: 60 }, (_, i) => { const x = at(100 + i * 3.4567), y = at(90 + (i * 7.891) % 200); return line(x, y, x, at(y + 23.4), at(x + 17.3), at(y + 23.4)); });
      const on = (g, off = 0) => (v) => +(Math.round((v - off) / g) * g + off).toFixed(2);
      const step = (paths) => +(L.segmentsFromOperatorList(pageOf(paths), OPS, [0, 0, 2000, 2000]).step.toFixed(4));
      const quarter = (scale) => (v) => Math.round(v / (0.25 * 72 / scale)) * (0.25 * 72 / scale);
      say({ dots: [600, 300, 1200, 400].map((n) => step(walls(on(72 / n)))), shifted: step(walls(on(0.12, 0.05))), none: step(walls((v) => v + 1e-5)),
        house: [48, 96, 32].map((n) => step(walls(quarter(n)))), feet: [32, 64].map((n) => step(walls((v) => Math.round(v / (72 / n)) * (72 / n)))) });""")
    assert out["dots"] == [0.12, 0.24, 0.06, 0.18] and out["shifted"] == 0.12
    assert max(out["house"] + out["feet"] + [out["none"]]) < 0.03
