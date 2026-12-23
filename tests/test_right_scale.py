# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""The scale of a sheet against the dimensions written on it (static/dimensions.js,
docs/superpowers/specs/2026-12-23-measuring-right-scale-design.md)."""

import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
import sheets

from pdfmanager import gui

HERE = Path(__file__).parent
QUARTER, EIGHTH = '1/4" = 1\'-0"', '1/8" = 1\'-0"'


def node(*args, script=None):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("needs Node.js")
    run = subprocess.run([exe, *([] if script is None else ["--input-type=module", "-e", script]), *map(str, args)], cwd=HERE.parent,
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture(scope="module")
def said(tmp_path_factory):
    folder = tmp_path_factory.mktemp("sheets")
    s = sheets.house(48, None)
    s.text(100, 80, "NOT TO SCALE")
    few = sheets.Sheet()
    few.room(100, 300, 225, 200)
    few.dim(100, 280, 225, "12'-6\"")
    few.text(100, 80, f"SCALE: {QUARTER}")
    made = {
        "right": (sheets.house(), 1), "p97": (sheets.house(), 0.97), "eighth": (sheets.house(96, EIGHTH), 0.944), "tabloid": (sheets.house(), 11 / 17),
        "none": (sheets.house(written=None), 1), "nts": (s, 1), "two": (sheets.house(wrong=(0, 3)), 1), "four": (sheets.house(wrong=(0, 1, 2, 3)), 1),
        "few": (few, 1), "details": (sheets.details(), 1), "untitled": (sheets.details(False), 1), "details94": (sheets.details(), 0.944), "untitled94": (sheets.details(False), 0.944)}
    files = [sheet.save(folder / f"{name}.pdf", scale) for name, (sheet, scale) in made.items()]
    return {k.removesuffix(".pdf"): v for k, v in node(HERE / "rightscale.mjs", *files).items()}


def test_dimensions_confirm_the_scale(said):
    got = said["right"]
    assert (got["scale"], got["used"], got["says"], got["n"], got["views"]) == (None, QUARTER, "agrees", 6, [])


@pytest.mark.parametrize("name, label, ratio", [
    ("p97", f"{QUARTER} at 97%", 48 / 0.97), ("eighth", f"{EIGHTH} at 94.4%", 96 / 0.944), ("tabloid", f"{QUARTER} at 64.7%", 48 * 17 / 11)])
def test_a_sheet_printed_smaller_is_put_right(said, name, label, ratio):
    got = said[name]["scale"]
    assert (got["label"], got["from"], got["sheet"], said[name]["says"]) == (label, 6, label.split(" at ")[0], "agrees")
    assert got["ratio"] == pytest.approx(ratio, rel=1e-5)


def test_a_sheet_without_a_scale_gets_it_from_its_dimensions(said):
    assert [(said[k]["used"], said[k]["scale"]["from"], said[k]["scale"]["sheet"]) for k in ("none", "nts")] == [(QUARTER, 6, None)] * 2


def test_dimensions_that_were_typed_over_do_not_count(said):
    assert (said["two"]["says"], said["two"]["n"], said["two"]["scale"]) == ("agrees", 4, None)
    # Two right against four that say anything: nothing to go by, so nothing is changed.
    assert [(said[k]["says"], said[k]["scale"]) for k in ("four", "few")] == [(None, None)] * 2


@pytest.mark.parametrize("name", ["details", "untitled"])
def test_each_view_has_its_own_scale(said, name):
    views = said[name]["views"]
    assert sorted(v["label"] for v in views) == ["1:100"] * 3 + ["1:20"] * 2
    assert {v["label"] for v in views if v["bbox"][1] < 200} == {"1:20"}
    assert said[name]["used"] == "1:100" and not any(v.get("against") for v in views)


def test_every_view_of_a_smaller_sheet_is_put_right(said):
    got = said["details94"]
    assert got["used"] == "1:100 at 94.4%" and got["scale"]["share"] == pytest.approx(0.944, abs=0.0005)
    assert {(v["label"], round(v["ratio"], 1)) for v in got["views"]} == {("1:100 at 94.4%", 105.9), ("1:20 at 94.4%", 21.2)}


def test_details_without_titles_never_put_the_sheet_wrong(said):
    # In centimetres its 1:20 details would make this a 1:100 sheet at 47%.
    assert said["untitled94"]["scale"] is None or said["untitled94"]["scale"]["share"] == pytest.approx(0.944, abs=0.001)


def test_what_a_dimension_says():
    got = node(script="""
import { writtenLength } from "./pdfmanager/static/dimensions.js";
const of = (t) => { const v = writtenLength(t); return v && [Math.round(v.inches * 1000) / 1000, v.units, !!v.bare]; };
console.log(JSON.stringify(["12'-6\\"", "12' - 6 1/2\\"", "12'-6½”", "8'", "9\\"", "3/4\\"", "1 1/2\\"", "12.5'", "3.6 m", "3600 mm", "36 cm", "3600", "3.500", "12'-14\\"", "007", "ROOM 12", "7", "15' - 0\\" TYP."].map(of)));
""")
    assert got == [[150, "ft", False], [150.5, "ft", False], [150.5, "ft", False], [96, "ft", False], [9, "ft", False], [0.75, "ft", False],
                   [1.5, "ft", False], [150, "ft", False], [141.732, "m", False], [141.732, "m", False], [14.173, "m", False], [141.732, "m", True],
                   [137.795, "m", True], None, None, None, None, [180, "ft", False]]


def test_ways_to_write_a_scale():
    got = node(script="""
import { findScale } from "./pdfmanager/static/measure.js";
const of = ([t, alone]) => findScale(t, !!alone)?.label ?? null;
console.log(JSON.stringify([["SCALE 1/4\\":1'-0\\""], ["1\\" = 20'-0\\""], ["Scale 1:1"], ["SCALE 2:1"], ["Scale: 1:2.5"], ["Maßstab 1:50"], ["M 1:50"], ["ÉCHELLE 1:100"],
  ["1:20"], ["1:20", 1], ["1:12", 1], ["2:15 pm to 1:20 pm"], ["11\\" = 20'"], ["1\\" = 10'-6\\""]].map(of)));
""")
    assert got == [QUARTER, "1\" = 20'", "1:1", "2:1", "1:2.5", "1:50", "1:50", "1:100", None, "1:20", None, None, None, None]


def test_the_reader_measures_at_the_scale_the_dimensions_give(tmp_path):
    exe = shutil.which("node")
    if not exe or subprocess.run([exe, "-e", "require('playwright')"], capture_output=True, cwd=tmp_path).returncode:
        pytest.skip("needs Node.js with Playwright")
    srv, url = gui.make_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        add = srv.RequestHandlerClass.opened.add
        files = [sheets.house().save(tmp_path / "right.pdf"), sheets.house().save(tmp_path / "small.pdf", 0.97), sheets.details().save(tmp_path / "views.pdf"),
                 sheets.house().save(tmp_path / "hand.pdf", 0.5)]
        run = subprocess.run([exe, str(HERE / "rightscale.js"), url, *(add(f) for f in files)], capture_output=True, text=True, encoding="utf-8", timeout=240)
    finally:
        srv.shutdown()
        srv.server_close()
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert not out["errors"], out["errors"]
    assert out["right"] == {"button": QUARTER, "check": "Checked: 6 dimensions", "kind": "agrees", "use": "", "toast": "", "rows": [["12' 6\""]]}
    small = out["small"]
    assert (small["button"], small["check"], small["rows"]) == (f"{QUARTER} at 97%", "From 6 dimensions", [["12' 6\""]])
    assert "97% of that size" in small["toast"] and small["picked"].endswith("(from its dimensions)")
    assert out["views"]["rows"] == [["4.200 m", "at 1:100"], ["600 mm", "at 1:20"]] and "1:20" in out["views"]["toast"]
    # A scale set by hand stays until the user takes the other one.
    hand = out["hand"]
    assert (hand["button"], hand["check"], hand["use"]) == (QUARTER, "6 dimensions say otherwise", "Use 1:96")
    assert out["used"]["button"] == f"{QUARTER} at 50%" and out["used"]["rows"] == [["12' 6\""]] and not out["used"]["use"]
