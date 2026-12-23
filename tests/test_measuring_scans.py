# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Measuring on scanned drawings: their lines read from the picture
(scanlines.py) and paper that is longer one way than the other (scans.js
drives the reader; docs/superpowers/specs/2026-12-23-measuring-scans-design.md)."""

import io
import json
import math
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pikepdf
import pytest
import sheets
from PIL import Image, ImageDraw, ImageFilter
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

from pdfmanager import core, gui, markup, quantities, scanlines, viewports

np = pytest.importorskip("numpy")
HERE = Path(__file__).parent
QUARTER = '1/4" = 1\'-0"'
# The corners of the first room of sheets.house(), and its size on paper.
ROOM = [(100, 300), (325, 300), (325, 516), (100, 516)]


def ends(lines):
    return [((x0, y0), (x1, y1)) for x0, y0, x1, y1 in zip(*[iter(lines)] * 4)]


def nearest(lines, a, b):
    """How far the ends of the line nearest a-b are from them."""
    return min(min(max(math.dist(p, a), math.dist(q, b)), max(math.dist(p, b), math.dist(q, a))) for p, q in ends(lines))


@pytest.mark.parametrize("tilt, rotate, dpi", [(0, 0, 200), (0.6, 90, 200), (-1.4, 0, 150), (8, 0, 300)])
def test_the_lines_of_a_scan_are_where_they_were_drawn(tmp_path, tilt, rotate, dpi):
    to = sheets.house().scan(tmp_path / "s.pdf", dpi, tilt, rotate=rotate)
    found = scanlines.lines_of(tmp_path / "s.pdf", 1)
    assert found["scan"] and found["off"] == pytest.approx(0.25 * 72 / dpi, rel=0.01)
    off = [nearest(found["lines"], to(*a), to(*b)) for a, b in zip(ROOM, ROOM[1:] + ROOM[:1])]
    assert max(off) < 0.3 * 72 / dpi, off     # (0.3 pixels at the worst corner)
    # No strokes of letters: next to nothing by the title.
    x, y = to(180, 84)
    assert not [1 for p, q in ends(found["lines"]) if math.dist(p, (x, y)) < 40 and math.dist(q, (x, y)) < 40]


def picture(draw, size=(1000, 800), paper=235):
    """Drawn four times as big and made smaller, as grey values."""
    big = Image.new("L", (size[0] * 4, size[1] * 4), paper)
    draw(ImageDraw.Draw(big))
    return np.asarray(big.resize(size, Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(0.6)))


def bar(pen, x0, y0, x1, y1, ink=30):
    pen.rectangle([x0 * 4, y0 * 4, x1 * 4 - 1, y1 * 4 - 1], fill=ink)


def flat(lines, y, off=1.0):
    return [sorted((a, c)) for a, b, c, d in lines if abs(b - y) < off and abs(d - y) < off]


def test_walls_dashes_and_light_on_dark():
    def plan(pen, ink=30):
        bar(pen, 100, 100, 900, 120, ink)          # a filled wall, 0.1 inch thick
        for x in range(100, 900, 24):
            bar(pen, x, 300, x + 15, 303, ink)     # a dashed line
        bar(pen, 100, 500, 900, 503, ink)          # a line and one that ends on it
        bar(pen, 400, 503, 403, 700, ink)
        for x in range(100, 400, 26):              # letters in a row: as much gap as line
            bar(pen, x, 600, x + 11, 603, ink)

    for lines in (scanlines.find(picture(plan), 200), scanlines.find(picture(lambda pen: plan(pen, 230), paper=70), 200)):
        for y, x0, x1 in ((100, 100, 900), (120, 100, 900), (301.5, 100, 907), (501.5, 100, 900)):
            (line,) = flat(lines.tolist(), y, 0.2)
            assert line == [pytest.approx(x0, abs=1.6), pytest.approx(x1, abs=1.6)], y
        assert not flat(lines.tolist(), 110, 5) and not flat(lines.tolist(), 601.5)
        (post,) = [v for v in lines.tolist() if abs(v[0] - 401.5) < 1 and abs(v[2] - 401.5) < 1]
        assert min(post[1], post[3]) == pytest.approx(501.5, abs=0.1)   # it goes on to the middle of the line


def test_an_extension_line_that_runs_on_into_a_dashed_one():
    def plan(pen):
        bar(pen, 300, 100, 302, 200)               # the extension line
        for y in range(212, 700, 16):              # and small dashes further on
            bar(pen, 300, y, 302, y + 7)
        bar(pen, 200, 150, 600, 152)

    lines = scanlines.find(picture(plan), 200).tolist()
    up = [sorted((b, d)) for a, b, c, d in lines if abs(a - 301) < 0.5 and abs(c - 301) < 0.5]
    assert min(b for b, _d in up) == pytest.approx(100, abs=1) and max(d for _b, d in up) >= 199
    assert flat(lines, 151, 0.2) == [[pytest.approx(200, abs=1.6), pytest.approx(600, abs=1.6)]]


def test_only_one_thread_uses_pdfium(tmp_path):
    """(PDFium can't be used by two at once: it waits for the lock.)"""
    sheets.house().scan(tmp_path / "s.pdf", dpi=100)
    done = []
    worker = threading.Thread(target=lambda: done.append(scanlines.lines_of(tmp_path / "s.pdf", 1)), daemon=True)
    with core.PDFIUM_LOCK:
        worker.start()
        worker.join(0.5)
        assert not done
    worker.join(30)
    assert done[0]["lines"]


def test_a_scan_in_strips(tmp_path):
    """Scanners often store a page as many low pictures."""
    to = sheets.house().scan(tmp_path / "s.pdf")
    with pikepdf.open(tmp_path / "s.pdf") as pdf:
        page = pdf.pages[0]
        whole = Image.open(io.BytesIO(page.Resources.XObject.P.read_raw_bytes()))
        (_, _, across, up), ops, names = [float(v) for v in page.MediaBox], [], {}
        for k, top in enumerate(range(0, whole.height, 128)):
            part = whole.crop((0, top, whole.width, min(whole.height, top + 128)))
            names[f"/S{k}"] = pdf.make_stream(part.tobytes(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=part.width, Height=part.height,
                                              ColorSpace=pikepdf.Name.DeviceGray, BitsPerComponent=8)
            low = up - (top + part.height) * up / whole.height
            ops.append(f"q {across} 0 0 {part.height * up / whole.height:.4f} 0 {low:.4f} cm /S{k} Do Q")
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(names))
        page.Contents = pdf.make_stream("\n".join(ops).encode())
        pdf.save(tmp_path / "strips.pdf")
    found = scanlines.lines_of(tmp_path / "strips.pdf", 1)
    off = [nearest(found["lines"], to(*a), to(*b)) for a, b in zip(ROOM, ROOM[1:] + ROOM[:1])]
    assert found["scan"] and max(off) < 0.15, off
    # And the reader sees that it is one.
    got = js("""
      const OPS = { constructPath: 91, paintImageXObject: 85, transform: 12, save: 10, restore: 11 }, fnArray = [], argsArray = [];
      const add = (fn, args) => { fnArray.push(fn); argsArray.push(args); };
      for (let k = 0; k < 10; k++) { add(10, null); add(12, [1000, 0, 0, 70, 0, k * 70]); add(85, ["a", 1, 1]); add(11, null); }
      say(fromOperatorList({ fnArray, argsArray }, OPS, [0, 0, 1000, 700]).picture);""")
    assert got == pytest.approx(1)


def test_pages_that_are_no_scan(tmp_path):
    assert len(scanlines.find(np.full((400, 400), 240, np.uint8), 200)) == 0
    sheets.house().save(tmp_path / "drawn.pdf")
    assert scanlines.lines_of(tmp_path / "drawn.pdf", 1) == {"scan": False, "lines": [], "off": 0}
    assert scanlines.lines_of(tmp_path / "drawn.pdf", 9) == {"scan": False, "lines": [], "off": 0}
    sheets.house().scan(tmp_path / "coarse.pdf", dpi=60)
    assert scanlines.lines_of(tmp_path / "coarse.pdf", 1) == {"scan": True, "lines": [], "off": 0}


HEAD = """
import { withScan, fromOperatorList, Geometry } from "./pdfmanager/static/snap.js";
import * as D from "./pdfmanager/static/dimensions.js";
import * as measure from "./pdfmanager/static/measure.js";
const say = (v) => console.log(JSON.stringify(v));
"""


def js(script):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("needs Node.js")
    run = subprocess.run([exe, "--input-type=module", "-e", HEAD + script], cwd=HERE.parent, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_two_known_lengths_give_both_directions():
    out = js("""
      const two = measure.scaleOfTwo([100, 0, 200], [0, 100, 202]), lean = measure.scaleOfTwo([100, 3, Math.hypot(200, 6.06)], [-2, 100, Math.hypot(4, 202)]);
      say({ two, lean, same: measure.scaleOfTwo([100, 0, 200], [100, 40, 220]), not: measure.scaleOfTwo([100, 10, 5], [10, 100, 900]),
        even: measure.evened([[1, 2], [3, 4]], { tall: 1.5 }), plain: measure.evened([[1, 2]], { ratio: 48 }) });""")
    for got in (out["two"], out["lean"]):
        assert got == {"ratio": pytest.approx(144), "tall": pytest.approx(1.01)}
    assert out["same"] is None and out["not"] is None
    assert out["even"] == [[1, 3], [3, 6]] and out["plain"] == [[1, 2]]


@pytest.mark.parametrize("stretch, tall", [((1.0, 1.0), None), ((1.0, 1.012), 1 / 1.012), ((1.008, 0.995), 1.008 / 0.995)])
def test_written_dimensions_show_the_stretch(tmp_path, stretch, tall):
    sheet = sheets.house()
    to = sheet.scan(tmp_path / "s.pdf", tilt=0.7, stretch=stretch)
    found = scanlines.lines_of(tmp_path / "s.pdf", 1)
    texts = []
    for x, y, text, size, up in sheet.texts:
        wide = sum(0.556 if c.isdigit() else 0.3 for c in text) * size
        x, y = to(*((x - size / 3, y + wide / 2) if up else (x + wide / 2, y + size / 3)))
        texts.append({"str": text, "at": [x, y], "dir": [0, 1] if up else [1, 0], "w": wide, "h": size})
    got = js(f"""
      const g = await withScan(new Geometry(Object.assign([], {{ centers: [], curves: [] }})), {json.dumps(found)});
      const c = D.checkSheet({json.dumps(texts)}, g, [0, 0, 1000, 700], measure.findScale({json.dumps(QUARTER)}), {{ step: g.step }});
      say({{ tilt: g.tilt * 180 / Math.PI, scale: c.scale, says: D.judge(c.dims, c.scale || measure.findScale({json.dumps(QUARTER)}), c.options), views: c.views }});""")
    assert got["tilt"] == pytest.approx(0.7, abs=0.03) and got["says"]["says"] == "agrees" and got["says"]["n"] == 6 and got["views"] == []
    if tall is None:
        assert got["scale"] is None
        return
    assert got["scale"]["tall"] == pytest.approx(tall, abs=0.0008)
    assert got["scale"]["ratio"] == pytest.approx(48 / stretch[0], rel=0.0008) and "stretched" in got["scale"]["label"]


def test_the_pdf_keeps_both_directions(tmp_path):
    """/Y and /CYX: the schedule, the reader and other programs work with them."""
    writer = PdfWriter()
    writer.add_blank_page(800, 600)
    writer.write(tmp_path / "in.pdf")
    scale = {"ratio": 144, "units": "ft", "label": "Set from two dimensions", "tall": 1.05}
    base = {"op": "add", "page": 1, "kind": "measure", "color": "#1f4fd8", "scale": scale, "value": "x"}
    markup.apply(tmp_path / "in.pdf", tmp_path / "out.pdf", [
        {**base, "shape": "distance", "points": [[100, 100], [100, 172]]}, {**base, "shape": "distance", "points": [[100, 100], [172, 100]]},
        {**base, "shape": "area", "points": [[100, 100], [172, 100], [172, 172], [100, 172]], "holes": [[[110, 110], [146, 110], [146, 146], [110, 146]]]}])
    up, across, area = quantities.read(tmp_path / "out.pdf")
    assert (up["quantity"], across["quantity"]) == (pytest.approx(12.6), pytest.approx(12))
    assert area["quantity"] == pytest.approx(12 * 12.6 - 6 * 6.3) and area["perimeter"] == pytest.approx(2 * (12 + 12.6))
    page = PdfReader(tmp_path / "out.pdf").pages[0]
    measure = page["/Annots"][0].get_object()["/Measure"].get_object()
    assert float(measure["/CYX"]) == 1 and float(measure["/Y"][0]["/C"]) == pytest.approx(float(measure["/X"][0]["/C"]) * 1.05)
    assert markup._scale_of(measure) == {"ratio": pytest.approx(144), "units": "ft", "label": "Set from two dimensions", "tall": pytest.approx(1.05)}
    assert viewports.taller({"/X": measure["/X"]}) == {} and viewports.stretch("nan") is None and viewports.stretch(5) is None
    # A page's own viewport as well.
    with pikepdf.open(tmp_path / "in.pdf") as pdf:
        fmt = lambda c: pikepdf.Array([pikepdf.Dictionary(Type=pikepdf.Name.NumberFormat, U="ft", C=c)])  # noqa: E731
        pdf.pages[0].VP = pikepdf.Array([pikepdf.Dictionary(Type=pikepdf.Name.Viewport, BBox=[0, 0, 800, 600], Measure=pikepdf.Dictionary(
            Type=pikepdf.Name.Measure, Subtype=pikepdf.Name.RL, R="1 in = 12 ft", X=fmt(1 / 6), Y=fmt(1.02 / 6)))])
        pdf.save(tmp_path / "vp.pdf")
    assert viewports.stored_scales(tmp_path / "vp.pdf")[1][0]["tall"] == pytest.approx(1.02, abs=1e-5)


@pytest.fixture(scope="module")
def reader(tmp_path_factory):
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("needs Node.js with Playwright")
    folder = tmp_path_factory.mktemp("scans")
    server, url = gui.make_server()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        to = sheets.house().scan(folder / "plain.pdf", tilt=0.6, stretch=(1.0, 1.012), words=False)
        sheets.house().scan(folder / "read.pdf", tilt=0.6, stretch=(1.0, 1.012))
        for name, twin in (("plain.pdf", "first.pdf"), ("read.pdf", "twin.pdf")):   # (as if made in the same second)
            with pikepdf.open(folder / name) as pdf:
                if "/ID" in pdf.trailer:
                    del pdf.trailer["/ID"]
                pdf.save(folder / twin, static_id=True)
        ids = [server.RequestHandlerClass.opened.add(folder / name) for name in ("first.pdf", "twin.pdf")]
        points = json.dumps([list(to(*p)) for p in ROOM])
        run = subprocess.run([node, str(HERE / "scans.js"), url, points, *ids, *([os.environ["ZPDF_SHOTS"]] if os.environ.get("ZPDF_SHOTS") else [])],
                             capture_output=True, text=True, encoding="utf-8", timeout=240)
    finally:
        server.shutdown()
        server.server_close()
    assert run.stdout.strip(), run.stderr
    out = json.loads(run.stdout)
    assert out["errors"] == []
    return out


def test_a_stretched_scan_measures_right_both_ways(reader):
    # Clicks near the corners land on them; from one dimension alone the other way is 1.2% off.
    assert reader["scan"] and max(reader["off"]) < 0.2
    assert "the other way too" in reader["one"]["toast"]
    assert reader["one"]["rows"] == ["12' 6\"", "12' 1 3/4\""]
    assert "longer one way than the other" in reader["asks"] and "across" in reader["both"]["button"]
    assert reader["both"]["rows"] == ["12' 6\"", "12' 0\""]
    assert reader["both"]["area"] == "150.00 sq ft"
    assert reader["kept"] == reader["both"]["button"]     # still there when the document is opened again


def test_a_scale_is_not_taken_from_another_scan(reader):
    """Two files made in the same second have the same identifier, and aren't the same document."""
    assert reader["same"] and "≈" not in reader["read"]["button"]


def test_recognised_dimensions_put_a_scan_right_by_themselves(reader):
    got = reader["read"]
    assert QUARTER in got["button"] and "stretched 1.2%" in got["button"] and "stretched" in got["toast"] and got["check"] == "From 6 dimensions"
    assert got["rows"] == ["12' 6\"", "12' 0\""] and "scan" in got["note"]
