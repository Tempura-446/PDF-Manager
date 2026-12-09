# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Phase 3 item 14: Constrained-memory tests for large and high-resolution documents."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time
import tracemalloc
import urllib.request
from pathlib import Path

import pikepdf
from PIL import Image
from pypdf import PdfWriter

from pdfmanager import gui

ROOT = Path(__file__).resolve().parent.parent
RLIMIT_AS_BYTES = 768 * 1024 * 1024


def _run_constrained(code: str, *args: str, timeout: int = 90) -> dict:
    env = os.environ.copy()
    env["OMP_NUM_THREADS"] = "1"
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["MALLOC_ARENA_MAX"] = "2"

    prelude = (
        "import json, sys, time, tracemalloc\n"
        "try:\n"
        "    import resource\n"
        "except ImportError:\n"
        "    resource = None\n"
        f"if sys.platform == 'linux' and resource is not None:\n"
        f"    resource.setrlimit(resource.RLIMIT_AS, ({RLIMIT_AS_BYTES}, {RLIMIT_AS_BYTES}))\n"
        "def _report(extra):\n"
        "    rss_mb = None\n"
        "    if sys.platform == 'linux':\n"
        "        try:\n"
        "            from pathlib import Path\n"
        "            for ln in Path('/proc/self/status').read_text(encoding='utf-8', errors='ignore').splitlines():\n"
        "                if ln.startswith('VmHWM:'):\n"
        "                    rss_mb = int(ln.split()[1]) / 1024.0\n"
        "                    break\n"
        "        except (OSError, ValueError, IndexError):\n"
        "            rss_mb = None\n"
        "    if rss_mb is None:\n"
        "        if resource is None:\n"
        "            rss_mb = 0.0\n"
        "        else:\n"
        "            rss_raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
        "            rss_mb = rss_raw / (1024 * 1024) if sys.platform == 'darwin' else rss_raw / 1024\n"
        "    _, peak_heap = tracemalloc.get_traced_memory()\n"
        "    payload = {'peak_rss_mb': round(rss_mb, 2), 'peak_heap_mb': round(peak_heap / (1024 * 1024), 2), **extra}\n"
        "    print(json.dumps(payload))\n"
        "tracemalloc.start()\n"
        "t0 = time.monotonic()\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", prelude + code, *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, f"constrained child failed (rc={proc.returncode}):\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])


def _make_jpeg_pdf(path: Path, page_count: int) -> Path:
    im = Image.new("RGB", (800, 1000), (110, 175, 225))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    jpg = buf.getvalue()
    with pikepdf.new() as pdf:
        for _ in range(page_count):
            img_obj = pikepdf.Stream(
                pdf,
                jpg,
                Type=pikepdf.Name.XObject,
                Subtype=pikepdf.Name.Image,
                Width=800,
                Height=1000,
                ColorSpace=pikepdf.Name.DeviceRGB,
                BitsPerComponent=8,
                Filter=pikepdf.Name.DCTDecode,
            )
            page = pdf.add_blank_page(page_size=(612, 792))
            page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=img_obj))
            page.Contents = pdf.make_stream(b"q 612 0 0 792 0 0 cm /Im0 Do Q")
        pdf.save(path)
    return path


def test_600_page_document_ops_under_rlimit_as(tmp_path):
    big_pdf = tmp_path / "pages600.pdf"
    writer = PdfWriter()
    for _ in range(600):
        writer.add_blank_page(width=612, height=792)
    with big_pdf.open("wb") as fh:
        writer.write(fh)

    code = """
from pathlib import Path
from pdfmanager import core, engines
src = Path(sys.argv[1])
work = Path(sys.argv[2])
info = core.info(src)
assert info["pages"] == 600
core.extract_text(src)
sel = work / "sel.pdf"
core.select_pages(src, sel, "1-600")
assert core.info(sel)["pages"] == 600
split_dir = work / "splits"
parts = core.split(src, split_dir, every=200)
assert len(parts) == 3
merged = work / "merged.pdf"
core.merge(parts, merged)
assert core.info(merged)["pages"] == 600
with engines.open_pdfium(src) as doc:
    assert len(doc) == 600
    for idx in (0, 300, 599):
        img, _ = doc.render_page(idx, dpi=72)
        assert img.width > 0 and img.height > 0
_report({"elapsed_s": round(time.monotonic() - t0, 2), "pages": 600})
"""
    stats = _run_constrained(code, str(big_pdf), str(tmp_path))
    assert stats["peak_rss_mb"] < 256
    assert stats["peak_heap_mb"] < 80


def test_60_vs_10_page_jpeg_compress_and_merge_under_rlimit_as(tmp_path):
    small_pdf = _make_jpeg_pdf(tmp_path / "img10.pdf", 10)
    large_pdf = _make_jpeg_pdf(tmp_path / "img60.pdf", 60)

    code = """
from pathlib import Path
from pdfmanager import core
src = Path(sys.argv[1])
work = Path(sys.argv[2])
comp = work / f"comp_{src.stem}.pdf"
core.compress(src, comp, level="medium")
merged = work / f"merged_{src.stem}.pdf"
core.merge([src, src], merged)
_report({"elapsed_s": round(time.monotonic() - t0, 2), "merged_pages": core.info(merged)["pages"]})
"""
    small_stats = _run_constrained(code, str(small_pdf), str(tmp_path))
    large_stats = _run_constrained(code, str(large_pdf), str(tmp_path))
    assert large_stats["merged_pages"] == 120
    assert small_stats["peak_rss_mb"] < 256
    assert large_stats["peak_rss_mb"] < 256
    assert (large_stats["peak_rss_mb"] - small_stats["peak_rss_mb"]) < 120


def test_giant_poster_render_cap_under_rlimit_as(tmp_path):
    poster = tmp_path / "poster.pdf"
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(14400, 14400))
        pdf.save(poster)

    code = """
from pathlib import Path
from pdfmanager import core, engines
src = Path(sys.argv[1])
work = Path(sys.argv[2])
with engines.open_pdfium(src) as doc:
    img, scale = doc.render_page(0, dpi=150, max_pixels=4_000_000)
core.MAX_RENDER_PIXELS = 4_000_000
written = core.pdf_to_images(src, work / "imgs", dpi=150, fmt="png")
assert len(written) == 1
_report({
    "elapsed_s": round(time.monotonic() - t0, 2),
    "pixels": img.width * img.height,
    "scale": round(scale, 4),
})
"""
    stats = _run_constrained(code, str(poster), str(tmp_path))
    assert stats["pixels"] <= 4_100_000
    assert stats["peak_rss_mb"] < 256


def test_128mb_sparse_pdf_http_range_and_streaming_memory(tmp_path):
    sparse = tmp_path / "sparse128.pdf"
    target_size = 128 * 1024 * 1024
    with sparse.open("wb") as fh:
        fh.write(b"%PDF-1.7\n")
        fh.truncate(target_size)

    srv, url = gui.make_server()
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    base, token = url.split("/#token=")
    key = srv.RequestHandlerClass.opened.add(sparse)

    def _get(extra_headers=None):
        req = urllib.request.Request(
            f"{base}/api/file/{key}",
            headers={"X-Pdfm-Token": token, **(extra_headers or {})},
        )
        return urllib.request.urlopen(req, timeout=60)

    try:
        t0 = time.monotonic()
        with _get({"Range": f"bytes={target_size - 65536}-"}) as res:
            tail = res.read()
        assert res.status == 206 and len(tail) == 65536
        assert time.monotonic() - t0 < 5.0

        tracemalloc.start()
        try:
            got = 0
            with _get() as res:
                while chunk := res.read(1024 * 1024):
                    got += len(chunk)
            _, peak_bytes = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        assert got == target_size
        assert peak_bytes < 24 * 1024 * 1024
    finally:
        srv.shutdown()
        srv.server_close()
