# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Measuring along a drawing's curves (static/bends.js; bends.js drives the
reader; docs/superpowers/specs/2026-12-23-true-curves-design.md)."""

import json
import math
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pikepdf
import pytest

from pdfmanager import gui, quantities

HERE = Path(__file__).parent
ROOT = HERE.parent
K = 0.5522847498307936
M = 2.54 / 72          # metres for a point at 1:100
HEAD = """
import { fromOperatorList } from "./pdfmanager/static/snap.js";
import * as B from "./pdfmanager/static/bends.js";
import * as measure from "./pdfmanager/static/measure.js";
import { OPS, rect, line, oval, arc, sides, page } from "./tests/linework.mjs";
const read = (...steps) => fromOperatorList(page(...steps), OPS, [0, 0, 1000, 1000]);
const on = (cx, cy, r, deg) => [cx + r * Math.cos(deg * Math.PI / 180), cy + r * Math.sin(deg * Math.PI / 180)];
const turn = (g, a, b, beside) => +(B.turnOf(B.follow(g, a, b, beside)) * 180 / Math.PI).toFixed(2);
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


def test_lengths_and_areas_of_bent_lines_are_exact():
    out = js("""
      const q = Math.tan(Math.PI / 8), a = [100, 0], b = [0, 100];
      const slot = [[0, 0], [6, 0], [6, 2], [0, 2]], bent = [0, 1, 0, 1], flat = B.flatten(slot, bent, true, Math.PI / 180);
      const inch = { ratio: 72, units: "ft", label: "" };
      say({ circle: B.circleOf(a, b, q), long: B.lengthOf(a, b, q), back: B.circleOf(b, a, -q), middle: B.middle(a, b, q),
        most: B.lengthOf(a, b, -Math.tan(3 * Math.PI / 8)),
        slot: measure.bentArea(slot, bent), turned: measure.bentArea([...slot].reverse(), [0, -1, 0, -1]), bitten: measure.bentArea(slot, [0, -1, 0, 0]),
        around: measure.fitPath(slot, inch, 0, 1, true, bent), path: measure.fitPath(slot, inch, 0, 2, false, [0, 1, 0]),
        area: measure.fitArea(slot, [slot.map(([x, y]) => [1 + x / 4, 0.5 + y / 4])], inch, 0, 1, bent, [null]),
        flat: [measure.polygonArea(flat), measure.perimeter(flat), flat.length, [...new Set(flat.map((p) => p[2]))]] });""")
    near = pytest.approx
    assert out["circle"] == {"cx": near(0, abs=1e-9), "cy": near(0, abs=1e-9), "r": near(100)} and out["back"]["r"] == near(100)
    assert out["back"]["cx"] == near(0, abs=1e-9) and out["middle"] == [near(100 / math.sqrt(2)), near(100 / math.sqrt(2))]
    assert out["long"] == near(50 * math.pi) and out["most"] == near(150 * math.pi)
    assert out["slot"] == near(12 + math.pi) == out["turned"] and out["bitten"] == near(12 - math.pi / 2)
    assert out["around"] == near(12 + 2 * math.pi) and out["path"] == near(2 * (12 + math.pi))
    assert out["area"] == near(12 + math.pi - 0.75)
    assert out["flat"][0] == near(12 + math.pi, rel=1e-4) and out["flat"][1] == near(12 + 2 * math.pi, rel=1e-4)
    assert out["flat"][2] > 300 and out["flat"][3] == [0, 1, 2, 3]


def test_lines_follow_the_circles_that_are_drawn():
    out = js("""
      const c = read(oval(500, 500, 100)), p = (d) => on(500, 500, 100, d);
      const most = read(arc(500, 500, 100, 0, 270, 3)), dashed = read(...[0, 20, 40, 60, 80].map((d) => arc(500, 500, 100, d, d + 13)));
      const foot = read(arc(500, 500, 100, 0, 180, 2), line(400, 500, 600, 500)), many = read(sides(500, 500, 100, 72, 0, 180));
      const walls = read(arc(500, 500, 100, 0, 90), arc(500, 500, 108, 0, 90)), egg = read(oval(500, 500, 100, 60));
      const other = read(line(0, 0, 900, 0), rect(100, 100, 50, 50));
      say({ short: turn(c, p(10), p(100)), clock: turn(c, p(100), p(10)), wide: turn(c, p(0), p(250)),
        on: turn(c, p(120), p(300), [{ cx: 500, cy: 500, r: 100, way: 1 }]), over: turn(c, p(120), p(350), [{ cx: 500, cy: 500, r: 100, way: 1 }]),
        long: turn(most, p(0), p(270)), gap: turn(most, p(20), p(280)), dashed: turn(dashed, p(0), p(93)),
        foot: turn(foot, p(0), p(180)), round: turn(foot, p(0), p(70)), closing: turn(foot, p(180), p(0), [{ cx: 500, cy: 500, r: 100, way: 1 }]),
        many: turn(many, p(30), p(150)), inner: turn(walls, p(0), p(90)), outer: turn(walls, on(500, 500, 108, 90), on(500, 500, 108, 0)),
        across: turn(walls, p(0), on(500, 500, 108, 90)), off: turn(c, p(10), on(500, 500, 100.5, 100)), egg: turn(egg, [600, 500], [500, 560]),
        none: turn(other, [100, 100], [150, 150]), nowhere: turn(null, p(0), p(90)), same: turn(c, p(10), p(10)) });""")
    near = {k: pytest.approx(v, abs=0.05) for k, v in {"short": 90, "clock": -90, "wide": -110, "on": 180, "over": 230, "long": 270, "dashed": 93,
                                                      "round": 70, "many": 120, "inner": 90, "outer": -90}.items()}
    assert {k: out[k] for k in near} == near
    assert [out[k] for k in ("foot", "closing", "across", "off", "egg", "none", "nowhere", "same", "gap")] == [0] * 9


def test_the_accuracy_counts_the_curves():
    out = js("""
      const half = [[0, 0], [100, 0]], sq = [[0, 0], [100, 0], [100, 100], [0, 100]], off = [1, 1, 1, 1];
      say([measure.spread("path", half, [1, 1]), measure.spread("path", half, [1, 1], [], [], [1]),
        measure.spread("area", sq, off), measure.spread("area", sq, off, [], [], [1, 0, 0, 0]), measure.spread("path", sq, off, [], [], null)]);""")
    assert out[0] == 2 and out[1] == pytest.approx(math.pi) and out[3] > out[2] and out[4] == 6


def drawing(folder):
    """A room with one round corner (radius 50) and a round column (radius 40)."""
    k, c = 50 * K, 40 * K
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(500, 400))
    page.Contents = pdf.make_stream((
        f"0.5 w 100 100 m 300 100 l {300 + k} 100 350 {150 - k} 350 150 c 350 300 l 100 300 l h S "
        f"240 200 m 240 {200 + c} {200 + c} 240 200 240 c {200 - c} 240 160 {200 + c} 160 200 c "
        f"160 {200 - c} {200 - c} 160 200 160 c {200 + c} 160 240 {200 - c} 240 200 c S").encode())
    path = folder / "room.pdf"
    pdf.save(path)
    return path


def test_path_and_area_go_along_the_curves(tmp_path):
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True, cwd=tmp_path).returncode:
        pytest.skip("needs Node.js with Playwright")
    srv, url = gui.make_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ident = srv.RequestHandlerClass.opened.add(drawing(tmp_path))
        shots = os.environ.get("ZPDF_SHOTS")
        run = subprocess.run([node, str(HERE / "bends.js"), url, ident] + ([shots] if shots else []), capture_output=True, text=True, encoding="utf-8", timeout=240)
    finally:
        srv.shutdown()
        srv.server_close()
    if run.returncode and "Executable doesn't exist" in run.stderr:
        pytest.skip("Playwright's browser isn't installed")
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert not out["errors"], out["errors"]

    def metres(text):
        return float(text.split()[0].replace(",", ""))

    quarter = math.tan(math.pi / 8)
    assert out["hover"][-1].startswith("R 1.76")                     # 50 pt at 1:100: its radius, before the click
    assert [round(b, 4) for b in out["path"]["arcs"]] == [round(quarter, 4)] and out["path"]["drawn"] == 1
    assert metres(out["path"]["value"]) == pytest.approx((350 + 25 * math.pi) * M, abs=0.0011)
    assert out["button"] == "false" and out["straight"]["arcs"] == []
    assert metres(out["straight"]["value"]) == pytest.approx((200 + 50 * math.sqrt(2)) * M, abs=0.0011)

    room = 250 * 200 - (2500 - 625 * math.pi)
    assert metres(out["room"]["value"]) == pytest.approx(room * M * M, abs=0.011)
    assert len(out["less"]["arcs"]) == 5 and metres(out["less"]["value"]) == pytest.approx((room - 1600 * math.pi) * M * M, abs=0.011)

    assert len(out["dragged"]["arcs"]) == 4 and out["undone"] == {k: v for k, v in out["less"].items() if k != "value"}
    assert len(out["moved"]["arcs"]) == 5 and out["moved"]["value"] == out["less"]["value"] and out["moved"]["pts"] != out["less"]["pts"]
    assert len(out["split"]["pts"]) == 6 and len(out["split"]["arcs"]) == 6 and out["split"]["value"] == out["less"]["value"]
    assert len(out["joined"]["pts"]) == 5 and len(out["joined"]["arcs"]) == 5 and out["joined"]["value"] == out["less"]["value"]
    assert out["back"] is True

    kinds = [k for k, *_ in out["pdf"]]
    assert kinds.count("PolyLine") == 2 and kinds.count("Polygon") == 1
    corners = next(v for k, v, _ in out["pdf"] if k == "Polygon")
    points = list(zip(corners[::2], corners[1::2]))
    assert len(points) > 90 and abs(quantities._area(points)) == pytest.approx(room, rel=2e-5)
