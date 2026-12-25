# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Tests for measurement tool, vector snapping, markup polish, quantities, and DXF enhancements."""

import csv
import json
import math
import subprocess
from pathlib import Path

import pytest

from pdfmanager import dxf, markup, quantities

ROOT = Path(__file__).resolve().parent.parent


def _run_node_esm(script: str) -> dict:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Node failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    return json.loads(proc.stdout.strip())


def _blank_pdf(path: Path, width: float = 612, height: float = 792) -> Path:
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=width, height=height)
    with open(path, "wb") as fh:
        w.write(fh)
    return path


def test_snap_dense_cad_intersections_and_filters():
    """Dense CAD (> 80 nearby segments) still snaps to intersections, and snap filters work."""
    out = _run_node_esm("""
import { Geometry } from "./pdfmanager/static/snap.js";
const segs = [];
// 100 background parallel segments inside the same cell around (100, 100)
for (let i = 0; i < 100; i++) {
  segs.push(80, 95 + i * 0.1, 120, 95 + i * 0.1);
}
// Two crossing segments meeting at (100, 100)
segs.push(90, 90, 110, 110);
segs.push(90, 110, 110, 90);
const g = new Geometry(segs);
const cands = g.candidates([100.2, 100.1], 5);
const cross = cands.find((c) => c.kind === "cross" && Math.hypot(c.x - 100, c.y - 100) < 0.01);
const noCross = g.candidates([100.2, 100.1], 5, { enabled: { cross: false, end: false, mid: false, on: false } });
console.log(JSON.stringify({ hasCross: !!cross, filteredCount: noCross.length }));
""")
    assert out["hasCross"] is True
    assert out["filteredCount"] == 0


def test_snap_circle_center_quad_and_curve_end_suppression():
    """Circular Bézier arcs produce center & quadrant snaps and suppress internal tessellation endpoints."""
    out = _run_node_esm("""
import { fromOperatorList } from "./pdfmanager/static/snap.js";
const OPS = { save: 1, restore: 2, transform: 3, paintFormXObjectBegin: 4, paintFormXObjectEnd: 5,
  beginMarkedContentProps: 6, beginMarkedContent: 7, endMarkedContent: 8, constructPath: 9, stroke: 10 };
const cx = 200, cy = 200, r = 50, k = 0.5522847498 * r;
// Standard 4-arc PDF circle
const path = [
  0, cx + r, cy,
  2, cx + r, cy + k, cx + k, cy + r, cx, cy + r,
  2, cx - k, cy + r, cx - r, cy + k, cx - r, cy,
  2, cx - r, cy - k, cx - k, cy - r, cx, cy - r,
  2, cx + k, cy - r, cx + r, cy - k, cx + r, cy,
];
const g = fromOperatorList({ fnArray: [OPS.constructPath], argsArray: [[OPS.stroke, [path]]] }, OPS);
const centerHit = g.snap([201, 199], 6);
const quadHit = g.snap([250.5, 200.2], 6, { enabled: { end: false, cross: false, mid: false, on: false, center: true } });
// Mid-arc point (45 deg): should NOT produce a spurious "end" snap from internal tessellation
const midArc = [cx + r * Math.SQRT1_2, cy + r * Math.SQRT1_2];
const arcEnds = g.candidates(midArc, 4).filter((c) => c.kind === "end");
console.log(JSON.stringify({
  circles: g.circles.length,
  centerKind: centerHit?.kind,
  centerDist: centerHit ? Math.hypot(centerHit.x - cx, centerHit.y - cy) : 999,
  quadKind: quadHit?.kind,
  arcEndCount: arcEnds.length,
}));
""")
    assert out["circles"] == 1
    assert out["centerKind"] == "center"
    assert out["centerDist"] < 0.5
    assert out["quadKind"] == "quad"
    assert out["arcEndCount"] == 0


def test_measure_helpers_concave_slope_circle_and_viewports():
    """labelPoint places labels inside concave L-shapes; slopeInfo, circleMetrics, and scaleAtPoint work."""
    out = _run_node_esm("""
import { centre, inside, labelPoint, slopeInfo, circleMetrics, scaleAtPoint } from "./pdfmanager/static/measure.js";
// Concave L-shape where vertex average falls outside
const lShape = [[0, 0], [100, 0], [100, 20], [20, 20], [20, 100], [0, 100]];
const c = centre(lShape);
const lp = labelPoint(lShape);
const slope = slopeInfo([0, 0], [120, 40]);
const circ = circleMetrics([50, 50], [80, 50]);
const vps = [
  { ratio: 96, units: "ft", label: '1/8" = 1\\'-0"', bbox: [0, 0, 1000, 1000] },
  { ratio: 24, units: "ft", label: '1/2" = 1\\'-0"', bbox: [100, 100, 300, 300] },
];
const inDetail = scaleAtPoint(vps, [150, 150]);
const inMain = scaleAtPoint(vps, [500, 500]);
console.log(JSON.stringify({
  centreInside: inside(c, lShape),
  labelInside: inside(lp, lShape),
  pitch12: slope.pitch12,
  radius: circ.radius,
  diameter: circ.diameter,
  detailRatio: inDetail?.ratio,
  mainRatio: inMain?.ratio,
}));
""")
    assert out["centreInside"] is False
    assert out["labelInside"] is True
    assert math.isclose(out["pitch12"], 4.0, rel_tol=1e-6)
    assert math.isclose(out["radius"], 30.0, rel_tol=1e-6)
    assert math.isclose(out["diameter"], 60.0, rel_tol=1e-6)
    assert out["detailRatio"] == 24
    assert out["mainRatio"] == 96


def test_markup_dash_fill_opacity_roundtrip(tmp_path):
    """Dashed/dotted stroke styles and fill_opacity roundtrip through apply, describe, and change_markup."""
    src = _blank_pdf(tmp_path / "src.pdf")
    out1 = tmp_path / "out1.pdf"
    out2 = tmp_path / "out2.pdf"
    markup.apply(src, out1, [
        {"op": "add", "page": 1, "kind": "rect", "rect": [50, 50, 150, 120], "color": "#1f4fd8", "width": 2,
         "dash": "dashed", "fill_opacity": 0.2},
        {"op": "add", "page": 1, "kind": "polyline", "points": [[200, 50], [260, 80], [300, 50]],
         "color": "#d52b1e", "width": 2, "dash": "dotted"},
    ])
    described = markup.describe_all(out1)[1]
    assert len(described) == 2
    assert described[0]["dash"] == "dashed"
    assert math.isclose(described[0]["fill_opacity"], 0.2, rel_tol=1e-3)
    assert described[1]["dash"] == "dotted"

    # Change rect from dashed/0.2 -> dotted/0.35
    markup.apply(out1, out2, [
        {"op": "change", "page": 1, "id": described[0]["id"], "dash": "dotted", "fill_opacity": 0.35},
    ])
    again = markup.describe_all(out2)[1]
    assert again[0]["dash"] == "dotted"
    assert math.isclose(again[0]["fill_opacity"], 0.35, rel_tol=1e-3)


def test_quantities_circle_count_scale_and_volume_cost(tmp_path):
    """Burned-in circle & count scale are read by quantities.read(); volume & cost columns export cleanly."""
    src = _blank_pdf(tmp_path / "src.pdf")
    burned = tmp_path / "burned.pdf"
    scale = {"ratio": 48, "units": "ft", "label": '1/4" = 1\'-0"'}
    markup.apply(src, burned, [
        {"op": "add", "page": 1, "kind": "measure", "shape": "circle",
         "points": [[200, 200], [236, 200]], "label": "Column", "group": "Structure",
         "value": "R 2' 0\"", "sub": "Ø 4' 0\"", "color": "#2b6cb0", "scale": scale},
        {"op": "add", "page": 1, "kind": "measure", "shape": "count",
         "points": [[100, 100], [150, 100]], "label": "Outlets", "group": "Electrical",
         "value": "2 items", "color": "#c0392b", "scale": scale},
    ])
    # Burned-in circle & count must NOT be returned by describe_all
    assert markup.describe_all(burned) == {}

    items = quantities.read(burned)
    circle_items = [i for i in items if i["kind"] == "Circle"]
    count_items = [i for i in items if i["kind"] == "Count"]
    assert len(circle_items) == 1
    # r = 36pt = 0.5 in paper * 48 = 24 in = 2 ft -> area = pi * 2^2 = 12.5664 sq ft
    assert math.isclose(circle_items[0]["quantity"], math.pi * 4.0, rel_tol=1e-3)
    assert circle_items[0]["unit"] == "sq ft"
    assert len(count_items) == 1
    assert count_items[0]["quantity"] == 2
    assert '1/4"' in count_items[0]["scale"]

    # Optional volume & cost columns from reader rows
    sched = quantities.schedule(extra=[{
        "page": 1, "sheet": "1", "kind": "Area", "group": "Slab", "name": "Garage",
        "quantity": 400.0, "unit": "sq ft", "measured": "400.00 sq ft", "scale": '1/4" = 1\'-0"',
        "depth": 0.5, "volume": 200.0, "volume_unit": "cu ft", "unit_price": 6.5, "cost": 1300.0,
    }])
    csv_out = quantities.write_csv(sched, tmp_path / "takeoff.csv")
    rows = list(csv.reader(csv_out.read_text(encoding="utf-8-sig").splitlines()))
    assert "Volume" in rows[0] and "Cost" in rows[0]
    assert "200.0" in rows[1] and "1300.0" in rows[1]

    xlsx_out = quantities.write_xlsx(sched, tmp_path / "takeoff.xlsx")
    assert xlsx_out.exists() and xlsx_out.stat().st_size > 0


def test_dxf_papers_and_arch_eng_scales():
    """DXF supports Arch A/B/C/E, ANSI C/D papers and architectural/engineering scale strings."""
    for name in ("Arch A", "Arch B", "Arch C", "Arch D", "Arch E", "ANSI C", "ANSI D"):
        assert name in dxf.PAPERS
    assert dxf._parse_scale('1/4" = 1\'-0"') == {"ratio": 48.0, "units": "ft"}
    assert dxf._parse_scale('1 1/2" = 1\'') == {"ratio": 8.0, "units": "ft"}
    assert dxf._parse_scale('3/16 in = 1 ft') == {"ratio": 64.0, "units": "ft"}
    assert dxf._parse_scale('1" = 20\'') == {"ratio": 240.0, "units": "ft"}
    assert dxf._parse_scale('1 in = 50 ft') == {"ratio": 600.0, "units": "ft"}
    assert dxf._parse_scale("1:100") == {"ratio": 100.0, "units": "m"}


def test_reader_measure_and_shape_polish_e2e(tmp_path, monkeypatch):
    """Browser E2E: Circle tool, Snap filter popover, and Shapes dash/fill controls render with 0 errors."""
    pytest.importorskip("playwright.sync_api")
    import threading
    import urllib.request
    from playwright.sync_api import sync_playwright
    from pdfmanager import appdata, gui

    monkeypatch.setattr(appdata, "_data_dir", lambda: tmp_path / "zpdf-data")
    shelf = tmp_path / "shelf"
    shelf.mkdir(parents=True, exist_ok=True)
    _blank_pdf(shelf / "plan.pdf")
    srv, url = gui.make_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    req = urllib.request.Request(
        f"{base}/api/library/folder",
        data=json.dumps({"action": "add", "path": str(shelf)}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Pdfm-Token": srv.token},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10):
        pass
    errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)

            page.goto(url, wait_until="domcontentloaded")
            page.locator(".shelf-card").first.wait_for(state="visible", timeout=15000)
            page.locator(".shelf-card").first.click()
            page.wait_for_selector(".rd-scale-btn", timeout=15000)

            # Open Scale bar and verify Circle tool + Snap filter popover
            page.locator(".rd-scale-btn").click()
            page.locator(".rd-scalebar .rd-morebar").click()  # (no room for it in this window)
            circle_btn = page.locator("button[data-measure='circle']")
            circle_btn.wait_for(state="visible", timeout=5000)
            circle_btn.click()
            assert circle_btn.get_attribute("aria-pressed") == "true"

            page.locator(".rd-scalebar .rd-morebar").click()
            snap_btn = page.locator(".rd-morepanel button[aria-haspopup='true']")
            snap_btn.click()
            snap_menu = page.locator(".rd-snapmenu")
            snap_menu.wait_for(state="visible", timeout=5000)
            assert snap_menu.locator("input[type='checkbox']").count() == 8
            # Toggle master snap off and back on
            master_cb = snap_menu.locator(".rd-snapmaster input")
            master_cb.click()
            assert snap_btn.get_attribute("aria-pressed") == "false"
            master_cb.click()
            assert snap_btn.get_attribute("aria-pressed") == "true"

            # Open Annotate -> More tools -> Shapes and verify dash & fill selects
            page.locator("button[title*='Annotate']").first.click()
            page.locator(".rd-annotbar .rd-moretools:not(.rd-morebar)").click()
            page.locator("button[data-mode='SHAPE']").click()
            page.locator(".rd-annotbar .rd-morebar").click()
            dash_sel = page.locator("select[aria-label='Line style']")
            fill_sel = page.locator("select[aria-label='Shape fill']")
            dash_sel.wait_for(state="visible", timeout=5000)
            fill_sel.wait_for(state="visible", timeout=5000)
            dash_sel.select_option("dashed")
            fill_sel.select_option("0.15")
            assert dash_sel.input_value() == "dashed"
            assert fill_sel.input_value() == "0.15"

            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()

    assert errors == [], f"Browser errors: {errors}"
