# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""static/snap.js: which point of a drawing a click means, exactly, and
whether another was as likely
(docs/superpowers/specs/2026-12-23-measuring-right-point-design.md)."""

import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HEAD = """
import { fromOperatorList, doubt } from "./pdfmanager/static/snap.js";
import { OPS, rect, line, oval, arc, sides, page } from "./tests/linework.mjs";
const read = (...steps) => fromOperatorList(page(...steps), OPS, [0, 0, 1000, 1000]);
const only = (...kinds) => ({ enabled: Object.fromEntries(["end", "cross", "center", "quad", "mid", "perp", "on"].map((k) => [k, kinds.includes(k)])) });
const at = (h) => h && [h.kind, h.x, h.y];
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


def near(got, kind, x, y, tol=1e-6):
    return got is not None and got[0] == kind and math.hypot(got[1] - x, got[2] - y) <= tol


def test_points_on_a_curve_are_on_the_curve_itself():
    out = js("""
      const g = read(oval(500, 500, 100)), s = read(sides(500, 500, 100, 72)), b = read([0, 0, 0, 2, 0, 300, 400, 300, 400, 0]);
      const a = 27 * Math.PI / 180, p = [500 + 101 * Math.cos(a), 500 + 101 * Math.sin(a)];
      say({ round: at(g.snap(p, 6, only("on"))), sides: at(s.snap(p, 6, only("on"))), curve: at(b.snap([61, 160], 12, only("on"))),
        foot: at(g.snap([571, 571], 6, { from: [900, 900], ...only("perp") })), far: at(g.snap([429, 429], 6, { from: [900, 900], ...only("perp") })),
        cross: at(read(oval(500, 500, 100), line(400, 530, 700, 530)).snap([595, 531], 6, only("cross"))),
        two: at(read(oval(500, 500, 100), oval(560, 500, 100)).snap([530, 595], 6, only("cross"))) });""")
    a = math.radians(27)
    assert near(out["round"], "on", 500 + 100 * math.cos(a), 500 + 100 * math.sin(a), 0.01)
    assert math.hypot(out["round"][1] - 500, out["round"][2] - 500) == pytest.approx(100, abs=1e-6)
    assert math.hypot(out["sides"][1] - 500, out["sides"][2] - 500) == pytest.approx(100, abs=1e-6)
    x, y = out["curve"][1:]                                 # (nearest on the curve: at a right angle to it there)
    t = min((i / 1e5 for i in range(100001)), key=lambda t: math.hypot(1200 * t * t * (1 - t) + 400 * t**3 - 61, 900 * t * (1 - t) - 160))
    assert math.hypot(1200 * t * t * (1 - t) + 400 * t**3 - x, 900 * t * (1 - t) - y) < 0.01
    h = 100 / math.sqrt(2)
    assert near(out["foot"], "perp", 500 + h, 500 + h) and near(out["far"], "perp", 500 - h, 500 - h)
    assert near(out["cross"], "cross", 500 + math.sqrt(100**2 - 30**2), 530)
    assert near(out["two"], "cross", 530, 500 + math.sqrt(100**2 - 30**2))


def test_centers_and_quadrants():
    out = js("""
      const pipe = read(...[42.52, 41.81, 41.1].map((r) => oval(200, 200, r)));
      const door = read(arc(200, 200, 60, 90, 180), line(200, 200, 200, 260));
      say({ pipe: [42.52, 41.81, 41.1].map((r) => at(pipe.snap([200 + r + 0.05, 200], 1))), sides: at(read(sides(300, 300, 34, 72)).snap([301, 302], 6)),
        door: at(door.snap([200.5, 201], 4)), side: door.candidates([259, 200], 6).length, up: at(door.snap([141, 200.5], 4, only("quad"))),
        oval: at(read(oval(300, 300, 90, 40)).snap([301, 299], 5)), cutAway: read(["save"], ["clip"], ["endPath", rect(0, 0, 100, 100)], oval(300, 300, 50), ["restore"]).candidates([300, 300], 9).length,
        joints: read(oval(300, 300, 50)).candidates([300, 350], 5).map((c) => c.kind) });""")
    assert [round(p[1] - 200, 4) for p in out["pipe"]] == [42.52, 41.81, 41.1]
    assert near(out["sides"], "center", 300, 300, 1e-3)
    assert out["door"][0] in ("end", "center") and near([None, *out["door"][1:]], None, 200, 200, 1e-3)
    assert out["side"] == 0                                 # no quadrant where the arc isn't drawn
    assert near(out["up"], "quad", 140, 200, 1e-3)
    assert near(out["oval"], "center", 300, 300, 1e-6) and out["cutAway"] == 0
    assert out["joints"][0] == "quad" and "end" not in out["joints"] and "cross" not in out["joints"]


def test_the_nearest_point_wins_and_a_better_one_only_when_close():
    out = js("""
      const g = read(line(100, 100, 300, 100), line(160, 100, 160, 300));
      say({ line: g.snap([111, 100.5], 12).kind, end: g.snap([104, 101], 12).kind, middle: g.snap([190, 100.2], 12, only("end", "mid", "on")).kind,
        mid: g.snap([198, 101], 12, only("end", "mid", "on")).kind, foot: g.snap([150.5, 101], 12, { from: [150, 280] }).kind,
        cut: at(read(["save"], ["clip"], ["endPath", rect(0, 0, 250, 400)], line(100, 100, 300, 100), ["restore"]).snap([248, 102], 12)),
        noMid: read(["save"], ["clip"], ["endPath", rect(0, 0, 250, 400)], line(100, 100, 300, 100), ["restore"]).candidates([175, 100], 5).map((c) => c.kind) });""")
    assert out["line"] == "on" and out["end"] == "end"      # 11 away: the line under the pointer is meant
    assert out["middle"] == "on" and out["mid"] == "mid" and out["foot"] == "perp"
    assert near(out["cut"], "cut", 250, 100)
    assert out["noMid"] == ["on"]                           # half of what shows isn't the middle of the line


def test_it_says_when_another_point_was_as_likely():
    out = js("""
      const wall = read(line(100, 100, 300, 100), line(100, 100, 100, 200), line(97.2, 97.2, 300, 97.2), line(97.2, 97.2, 97.2, 200));
      const c = wall.candidates([99, 99], 12), far = wall.candidates([97.2, 97.2], 0.5), on = wall.candidates([200, 99], 12, only("on"));
      const lone = read(line(100, 100, 300, 100), line(100, 100, 100, 200));
      say({ both: doubt(c, 0, 6), zoomedIn: doubt(far, 0, 0.25), on: doubt(on, 0, 6), alone: doubt(lone.candidates([99, 99], 12), 0, 6), none: doubt([], 0, 6),
        twice: doubt(read(line(100, 100, 300, 100), line(100, 100, 300, 100)).candidates([101, 101], 12), 0, 6),
        three: doubt(read(line(0, 10, 100, 10), line(0, 12, 100, 12), line(0, 15, 100, 15)).candidates([99, 12], 12), 0, 6) });""")
    assert out["both"]["n"] == 2 and out["both"]["gap"] == pytest.approx(2.8 * math.sqrt(2))
    assert out["zoomedIn"] is None and out["alone"] is None and out["none"] is None and out["twice"] is None
    assert out["on"]["n"] == 2 and out["on"]["gap"] == pytest.approx(2.8)
    assert out["three"]["n"] == 3 and out["three"]["gap"] == pytest.approx(3)


def test_many_circles_stay_quick():
    out = js("""
      const steps = []; for (let i = 0; i < 16000; i++) steps.push(oval((i % 400) * 2.4 + 5, Math.floor(i / 400) * 6 + 5, 2.3 / 2));
      const list = page(...steps); let t = performance.now(); const g = fromOperatorList(list, OPS); const read_ = performance.now() - t; t = performance.now();
      for (let i = 0; i < 100; i++) g.candidates([300 + i, 50], 10);
      say({ circles: g.circles.length, read: read_, move: (performance.now() - t) / 100 });""")
    assert out["circles"] == 16000 and out["read"] < 5000 and out["move"] < 60


def test_a_cover_on_a_layer_hides_lines_while_the_layer_shows():
    out = js("""
      const layer = { type: "OCG", id: "T" };
      const g = read(line(0, 50, 100, 50), ["beginMarkedContentProps", "OC", layer], ["fill", rect(80, 40, 40, 20)], ["endMarkedContent"], line(0, 60.5, 100, 60.5));
      const there = () => [at(g.snap([100, 50], 4)), at(g.snap([100, 60.5], 4)), at(g.snap([0, 50], 4))].map((h) => !!h);
      const all = there(); g.setVisibility(() => true); const on = there(); g.setVisibility((oc) => oc !== layer); say({ all, on, off: there() });""")
    assert out["all"] == out["on"] == [False, True, True] and out["off"] == [True, True, True]
