# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""static/measure.js: how finely lengths and areas are shown, and how far off
a measurement may be (docs/superpowers/specs/2026-12-23-measuring-right-point-design.md)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HEAD = """
import * as M from "./pdfmanager/static/measure.js";
const metric = (ratio) => ({ ratio, units: "m", label: "1:" + ratio }), feet = (ratio) => ({ ratio, units: "ft", label: "x" });
const mm = (v, ratio) => v / 25.4 * 72 / ratio, inch = (v, ratio) => v * 72 / ratio;   // a real size on paper, in points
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


def test_automatic_rounding_goes_by_the_scale():
    out = js("""
      const l = (v, r) => M.formatLength(mm(v, r), metric(r)), a = (v, r) => M.formatArea(mm(v, r) ** 2, metric(r));
      say({ full: [l(12.7, 1), l(0.4, 1), l(1500, 1), l(2, 2)], detail: [l(12.7, 5), l(1234.5, 10)], plan: [l(7350, 100), l(999.4, 100), l(99, 100)],
        area: [a(12.7, 1), a(300, 5), a(5566, 100), a(90, 100)], inches: [M.formatLength(inch(150.5, 48), feet(48)), M.formatLength(inch(0.40625, 1), feet(1))] });""")
    assert out["full"] == ["12.70 mm", "0.40 mm", "1.50000 m", "2.00 mm"]
    assert out["detail"] == ["12.7 mm", "1.2345 m"]
    assert out["plan"] == ["7.350 m", "999 mm", "99 mm"]    # as before
    assert out["area"] == ["161.29 mm²", "90000 mm²", "30.980 m²", "0.008 m²"]
    assert out["inches"] == ["12' 6 1/2\"", "13/32\""]      # (to 1/16 on a plan, to 1/64 at full size)


def test_rounding_can_be_chosen():
    out = js("""
      const L = (units, round, v = 7351.27) => M.formatLength(mm(v, 100), metric(100), units, round), F = (units, round) => M.formatLength(inch(150.53, 48), feet(48), units, round);
      say({ metres: [L("auto", "0.1"), L("m", "10"), L("auto", "0.01"), L("mm", "0.1"), L("auto", "10", 123.4), L("mm", "10")],
        feet: [F("auto", "1/64"), F("auto", "1/8"), F("auto", "1"), F("ft", "0.001"), F("ft", "0.1"), F("in", "1/32")],
        said: [M.formatLength(inch(5.28, 1), feet(1), "ftin4"), M.roundings("ftin4", "ft").length], plain: [M.plainNumber(12.7 / 25.4, false, "m", 1), M.plainNumber(12.7 / 25.4, false, "m", 100)],
        ignored: [L("auto", "1/64"), F("auto", "0.1"), L("auto", "nonsense")],
        kinds: [M.roundings("auto", "m"), M.roundings("auto", "ft"), M.roundings("ft", "ft"), M.roundings("mm", "ft")].map((k) => k.map(([id]) => id)) });""")
    assert out["metres"] == ["7.3513 m", "7.35 m", "7.35127 m", "7351.3 mm", "120 mm", "7350 mm"]
    assert out["feet"] == ["12' 6 17/32\"", "12' 6 1/2\"", "12' 7\"", "12.544 ft", "12.5 ft", "150 17/32\""]
    assert out["said"] == ['5 1/4"', 0] and out["plain"] == [[0.0127, "m"], [0.0127, "m"]]
    assert out["ignored"] == ["7.351 m", "12' 6 1/2\"", "7.351 m"]
    assert out["kinds"][0] == ["", "10", "5", "1", "0.1", "0.01"] and out["kinds"][3] == out["kinds"][0]
    assert out["kinds"][1] == ["", "1", "1/2", "1/4", "1/8", "1/16", "1/32", "1/64"] and out["kinds"][2] == ["", "0.1", "0.01", "0.001", "0.0001"]


def test_how_far_off_a_measurement_may_be():
    out = js("""
      const S = metric(100), pt = (v) => mm(v, 100);
      const off = (kind, pts, offs, holes = [], hoff = []) => M.spread(kind, pts, offs, holes, hoff);
      const room = [[0, 0], [pt(4000), 0], [pt(4000), pt(3000)], [0, pt(3000)]];
      say({ line: M.formatOff(off("distance", [[0, 0], [pt(5000), 0]], [pt(100), pt(1)]), S), tiny: M.formatOff(off("distance", [[0, 0], [9, 0]], [pt(0.2), 0]), S),
        path: M.formatOff(off("path", [[0, 0], [pt(5000), 0], [pt(5000), pt(100)]], [0, pt(4), 0]), S),
        area: M.formatOffArea(off("area", room, [pt(100), 0, 0, 0]), S), radius: M.formatOff(off("circle", [[0, 0], [9, 0]], [pt(3), pt(2)]), S),
        angle: off("angle", [[100, 0], [0, 0], [0, 100]], [1, 0, 0]), count: off("count", [[0, 0]], [5]), none: off("distance", [[0, 0], [9, 0]], [null, 1]),
        feet: M.formatOff(inch(3.99, 48), feet(48)) });""")
    assert out["line"] == "±101 mm" and out["tiny"] == ""   # (less than what's shown: nothing to say)
    assert out["path"] == "±8 mm" and out["radius"] == "±5 mm"
    assert out["area"] == "±0.250 m²"                       # half of 100 mm times the corner's diagonal, 5 m
    assert out["angle"] == pytest.approx(0.573, abs=0.001) and out["count"] == 0 and out["none"] is None
    assert out["feet"] == "±4\""


def test_automatic_rounding_is_no_finer_than_the_file():
    """1/4" and 1/8" to a foot from a program that puts its points 1/600 inch apart (0.12 pt)."""
    out = js("""
      const grid = 0.12, on = (v) => Math.round(v / grid) * grid;
      const right = (ratio, round) => {
        let ok = 0, n = 0;
        for (let q = 12; q < 1200; q++) for (let at = 100.005; at < 100.12; at += 0.01) {   // 3 inches to 25 feet, every quarter inch
          const real = q / 4 / ratio * 72, sheet = feet(ratio); n++;
          if (M.formatLength(on(at + real) - on(at), sheet, "auto", round) === M.formatLength(real, sheet, "auto", round)) ok++;
        }
        return ok / n;
      };
      const auto = (units, sheet, ratio, grid) => M.automatic(units, sheet, ratio, grid);
      say({ feet: [auto("auto", "ft", 48, 0), auto("auto", "ft", 48, grid), auto("auto", "ft", 96, grid), auto("auto", "ft", 96, 0.24), auto("auto", "ft", 1, grid), auto("auto", "ft", 480, 0.24)],
        rest: [auto("ft", "ft", 96, grid), auto("ft", "ft", 480, 0.24), auto("auto", "m", 100, 0), auto("auto", "m", 100, grid), auto("auto", "m", 50, grid), auto("auto", "m", 1, grid), auto("ftin4", "ft", 96, grid)],
        right: [right(48, "1/16"), right(48, auto("auto", "ft", 48, grid)), right(96, "1/16"), right(96, auto("auto", "ft", 96, grid))],
        five: [M.formatLength(mm(7352.4, 100), metric(100), "auto", "5"), M.formatLength(mm(117, 100), metric(100), "auto", "5")] });""")
    assert out["feet"] == ["1/16", "1/8", "1/4", "1/2", "1/64", "1"]
    assert out["rest"] == ["0.01", "0.1", "1", "10", "5", "0.1", ""]
    assert out["right"][0] < 0.75 and out["right"][2] < 0.45          # what sixteenths gave
    assert out["right"][1] > 0.95 and out["right"][3] > 0.95
    assert out["five"] == ["7.350 m", "115 mm"]
